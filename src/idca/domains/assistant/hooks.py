"""助手生命周期 hooks（CR-369）。

对齐 Claude Agent SDK 的 hooks 思路：在宿主进程内、不占用模型上下文的
确定性回调。支持的事件：

- ``UserPromptSubmit``：用户消息进入运行前（如拒绝 / 记录）
- ``PreToolUse``：工具参数校验后、执行前（权限档位闸门、工具调用预算）
- ``PostToolUse``：工具执行后（如截断过长结果）
- ``Stop``：一次运行结束
- ``SubagentStart``：子 agent 开始执行
- ``SubagentStop``：子 agent 结束

Hook 返回 ``HookResult(decision="deny", ...)`` 即可拒绝本次工具调用；拒绝会
像普通工具错误一样以 ``is_error=true`` 的 tool_result 回填给模型，而不是
中断整条 SSE 连接。
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

HOOK_EVENTS = (
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "Stop",
    "SubagentStart",
    "SubagentStop",
)


@dataclass(frozen=True)
class HookContext:
    event: str
    tenant_id: str = ""
    user_id: str = ""
    run_id: str = ""
    tool_name: str = ""
    tool_input: dict[str, Any] = field(default_factory=dict)
    read_only: bool = True
    permission_profile: str = "view"
    tool_outcome: Any = None
    # 同一次运行内共享的可变状态（工具调用计数等）
    state: dict[str, Any] = field(default_factory=dict)
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class HookResult:
    decision: str = "allow"  # allow / deny
    reason: str = ""
    code: str = ""
    input_override: dict[str, Any] | None = None
    outcome_overrides: dict[str, Any] = field(default_factory=dict)


HookFn = Callable[[HookContext], "HookResult | Awaitable[HookResult]"]
HookMatcher = Callable[[HookContext], bool]


@dataclass(frozen=True)
class HookSpec:
    name: str
    fn: HookFn
    matcher: HookMatcher | None = None
    timeout_seconds: float | None = None


# 事件 → [HookSpec]；名称用于 describe_hooks / 测试中卸载。
HOOKS: dict[str, list[HookSpec]] = {event: [] for event in HOOK_EVENTS}


def register_hook(
    event: str,
    name: str,
    fn: HookFn,
    *,
    matcher: HookMatcher | None = None,
    timeout_seconds: float | None = None,
) -> None:
    """注册 hook；同名覆盖。matcher 只对匹配的上下文执行；timeout 仅约束 async hook。"""
    if event not in HOOKS:
        raise ValueError(f"未知的 hook 事件：{event}")
    if timeout_seconds is not None and timeout_seconds <= 0:
        raise ValueError("hook timeout_seconds 必须大于 0")
    items = [spec for spec in HOOKS[event] if spec.name != name]
    items.append(
        HookSpec(
            name=name,
            fn=fn,
            matcher=matcher,
            timeout_seconds=timeout_seconds,
        )
    )
    HOOKS[event] = items


def unregister_hook(event: str, name: str) -> None:
    if event in HOOKS:
        HOOKS[event] = [spec for spec in HOOKS[event] if spec.name != name]


async def dispatch_hooks(event: str, context: HookContext) -> HookResult:
    """按注册顺序执行，遇到 deny 立即停止；后者可以覆盖 input / outcome。

    - matcher 不匹配的 hook 直接跳过；
    - async hook 受 `IDCA_ASSISTANT_HOOK_TIMEOUT_SECONDS`（默认 2s）或注册时
      指定的 timeout 约束；超时/抛异常只记日志并跳过，不拖垮主流程（权限码
      闸门仍在 hooks 之后独立执行，安全边界不依赖自定义 hook）。
    """
    from idca.platform.config import get_settings

    default_timeout = float(
        getattr(get_settings(), "assistant_hook_timeout_seconds", 2.0)
    )
    result = HookResult()
    for spec in list(HOOKS.get(event, [])):
        if spec.matcher is not None:
            try:
                if not spec.matcher(context):
                    continue
            except Exception:
                logger.warning(
                    "assistant hook matcher failed: %s/%s",
                    event,
                    spec.name,
                    exc_info=True,
                )
                continue
        try:
            outcome = spec.fn(context)
            if inspect.isawaitable(outcome):
                timeout = (
                    spec.timeout_seconds
                    if spec.timeout_seconds is not None
                    else default_timeout
                )
                try:
                    outcome = await asyncio.wait_for(outcome, timeout=timeout)
                except TimeoutError:
                    logger.warning(
                        "assistant hook timed out: %s/%s after %.3fs",
                        event,
                        spec.name,
                        timeout,
                    )
                    continue
        except asyncio.CancelledError:
            raise
        except Exception:  # hook 自身故障不能拖垮主流程，记录后跳过
            logger.warning(
                "assistant hook failed: %s/%s", event, spec.name, exc_info=True
            )
            continue
        if not isinstance(outcome, HookResult):
            continue
        if outcome.input_override is not None:
            result = HookResult(
                decision=result.decision,
                reason=result.reason,
                code=result.code,
                input_override=outcome.input_override,
                outcome_overrides=result.outcome_overrides,
            )
        if outcome.outcome_overrides:
            merged = {**result.outcome_overrides, **outcome.outcome_overrides}
            result = HookResult(
                decision=result.decision,
                reason=result.reason,
                code=result.code,
                input_override=result.input_override,
                outcome_overrides=merged,
            )
        if outcome.decision == "deny":
            result = HookResult(
                decision="deny",
                reason=outcome.reason,
                code=outcome.code,
                input_override=result.input_override,
                outcome_overrides=result.outcome_overrides,
            )
            break
    return result


def _builtin_mode_gate(ctx: HookContext) -> HookResult:
    if ctx.read_only:
        return HookResult()
    if ctx.permission_profile in {"view", "auto_review"}:
        return HookResult(
            decision="deny",
            code="permission_denied",
            reason="当前权限档位不允许写入类工具",
        )
    if ctx.permission_profile not in {"workspace", "full"}:
        return HookResult(
            decision="deny", code="permission_denied", reason="未知的权限档位"
        )
    return HookResult()


def _builtin_tool_budget(ctx: HookContext) -> HookResult:
    from idca.platform.config import get_settings

    override = ctx.state.get("tool_budget")
    limit = (
        int(override)
        if override is not None
        else int(getattr(get_settings(), "assistant_max_tool_calls", 8))
    )
    used = int(ctx.state.get("tool_calls", 0)) + 1
    if used > limit:
        return HookResult(
            decision="deny",
            code="budget_exceeded",
            reason=f"本次运行的工具调用已达上限（{limit} 次）",
        )
    ctx.state["tool_calls"] = used
    return HookResult()


def _builtin_result_limit(ctx: HookContext) -> HookResult:
    from idca.platform.config import get_settings

    limit = int(getattr(get_settings(), "assistant_tool_result_max_chars", 4000))
    outcome = ctx.tool_outcome
    summary = getattr(outcome, "summary", "") or ""
    if len(summary) <= limit:
        return HookResult()
    return HookResult(
        outcome_overrides={"summary": summary[:limit] + "…（已截断）"}
    )


def _register_builtins() -> None:
    register_hook("PreToolUse", "builtin.mode_gate", _builtin_mode_gate)
    register_hook("PreToolUse", "builtin.tool_budget", _builtin_tool_budget)
    register_hook("PostToolUse", "builtin.result_limit", _builtin_result_limit)


_register_builtins()


def describe_hooks() -> dict[str, list[str]]:
    """给 /assistant/options 的只读描述（不暴露回调地址）。"""
    return {event: [spec.name for spec in items] for event, items in HOOKS.items()}
