"""受限子 agent（CR-369）。

对齐 Claude Agent SDK 的 subagents：独立消息上下文、独立 system prompt /
工具白名单，结果只回摘要给主 agent，避免把检索过程与长上下文灌进主对话。

v1 内置 `law_researcher`（法规检索，只允许 `search_law_articles`）与
`workspace_analyst`（工作区概览，只允许 `workspace_overview`），都不能调用
子 agent 派遣工具（防递归）、不能使用 MCP 或任何写工具。只有在模型规划器可用
时才会暴露为主模型的工具（`delegate_law_research` / `delegate_workspace_analysis`）。
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from idca.domains.assistant.hooks import HookContext, dispatch_hooks
from idca.domains.assistant.tools import (
    TOOL_SPECS,
    ToolContext,
    ToolOutcome,
    ToolSpec,
    execute_tool,
    openai_tool_definitions,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SubagentSpec:
    name: str
    title: str
    description: str
    system_prompt: str
    allowed_tools: tuple[str, ...]
    max_turns: int = 2
    max_output_chars: int = 3000
    timeout_seconds: float = 45.0
    # 子 agent 自己的工具调用预算（通过 hook_state.tool_budget 覆盖全局上限）
    max_tool_calls: int = 6


SUBAGENT_SPECS: dict[str, SubagentSpec] = {
    "law_researcher": SubagentSpec(
        name="law_researcher",
        title="法规检索子 agent",
        description="在独立上下文中检索内置法规条文并返回带条号的摘要。",
        system_prompt=(
            "你是 IDCA 的法规检索子 agent。只能使用 search_law_articles 工具检索"
            "《个人信息保护法》《数据安全法》《网络安全法》条文。\n"
            "用简洁中文回答，必须注明法律名称与条号；不得编造工具没有返回的内容。"
            "工具没有命中时如实说明。你无法读取用户工作区、无法执行任何写入。"
            "最终只输出给主 agent 的摘要，不要寒暄。"
        ),
        allowed_tools=("search_law_articles",),
        max_turns=3,
        max_output_chars=3000,
        timeout_seconds=45.0,
        max_tool_calls=6,
    ),
    "workspace_analyst": SubagentSpec(
        name="workspace_analyst",
        title="工作区分析子 agent",
        description="在独立上下文中读取当前租户工作区概览，总结合规进展与下一步建议。",
        system_prompt=(
            "你是 IDCA 的工作区分析子 agent。只能使用 workspace_overview 工具"
            "读取当前租户的文档数、审查状态分布与最近审查（只读聚合）。\n"
            "用简洁中文总结合规进展、待处理风险与建议的下一步；不得编造工具没有"
            "返回的数字或记录。你无法写入、删除或访问本租户之外的数据。"
            "最终只输出给主 agent 的摘要，不要寒暄。"
        ),
        allowed_tools=("workspace_overview",),
        max_turns=2,
        max_output_chars=2000,
        timeout_seconds=30.0,
        max_tool_calls=3,
    ),
}


class DelegateLawResearchArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=2, max_length=500, description="要检索的法规问题或关键词")
    focus: str = Field(default="", max_length=200, description="可选：希望重点关注的方面")


class DelegateWorkspaceAnalysisArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(
        min_length=2, max_length=500, description="想了解的工作区进展或问题"
    )


async def run_subagent(
    spec: SubagentSpec,
    prompt: str,
    *,
    session: Any,
    parent_ctx: ToolContext,
    client: Any,
    allowed_tools: tuple[str, ...] | None = None,
) -> ToolOutcome:
    """在隔离消息上下文中运行子 agent，返回摘要型 ToolOutcome。"""
    names = allowed_tools if allowed_tools is not None else spec.allowed_tools
    sub_specs = {name: TOOL_SPECS[name] for name in names if name in TOOL_SPECS}
    if not sub_specs:
        return ToolOutcome(
            ok=False, code="subagent_no_tools", summary="子 agent 没有可用工具"
        )
    sub_ctx = dataclasses.replace(
        parent_ctx,
        subagent_depth=parent_ctx.subagent_depth + 1,
        hook_state={"tool_calls": 0, "tool_budget": spec.max_tool_calls},
        run_id=parent_ctx.run_id,
        model_client=client,
    )
    try:
        await dispatch_hooks(
            "SubagentStart",
            HookContext(
                event="SubagentStart",
                tenant_id=parent_ctx.tenant_id,
                user_id=parent_ctx.user_id,
                run_id=parent_ctx.run_id,
                permission_profile=parent_ctx.permission_profile,
                state=sub_ctx.hook_state,
                detail={
                    "agent": spec.name,
                    "allowed_tools": list(names),
                    "max_turns": spec.max_turns,
                },
            ),
        )
    except Exception:
        logger.warning("subagent start hook failed", exc_info=True)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": spec.system_prompt},
        {"role": "user", "content": prompt[:2000]},
    ]
    tool_logs: list[dict[str, Any]] = []
    final_text = ""
    turns = 0
    try:
        for turn in range(1, max(1, spec.max_turns) + 1):
            turns = turn
            message = await client.complete_chat(
                messages, tools=openai_tool_definitions(sub_specs)
            )
            if not isinstance(message, dict):
                raise ValueError("subagent message is not an object")
            content = message.get("content")
            text = content.strip() if isinstance(content, str) else ""
            tool_calls = message.get("tool_calls")
            if not isinstance(tool_calls, list):
                tool_calls = []
            if not tool_calls:
                final_text = text
                break
            messages.append(
                {"role": "assistant", "content": content or None, "tool_calls": tool_calls}
            )
            for call in tool_calls:
                if not isinstance(call, dict):
                    continue
                function = call.get("function") or {}
                name = str(function.get("name") or "")
                raw_args = function.get("arguments") or "{}"
                try:
                    parsed = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except (json.JSONDecodeError, TypeError):
                    parsed = {}
                args = parsed if isinstance(parsed, dict) else {}
                call_id = str(call.get("id") or f"toolu_{uuid.uuid4().hex[:16]}")
                outcome = await execute_tool(
                    session, sub_ctx, name, args, specs=sub_specs
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": json.dumps(
                            {
                                "ok": outcome.ok,
                                "summary": outcome.summary,
                                "data": outcome.data,
                            },
                            ensure_ascii=False,
                        ),
                    }
                )
                tool_logs.append(
                    {"name": name, "ok": outcome.ok, "code": outcome.code}
                )
        if not final_text:
            raise ValueError("subagent returned no final text")
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.warning("assistant subagent failed: %s", spec.name, exc_info=True)
        return ToolOutcome(
            ok=False, code="subagent_failed", summary="子 agent 未能完成本次任务"
        )

    final_text = final_text[: spec.max_output_chars]
    try:
        await dispatch_hooks(
            "SubagentStop",
            HookContext(
                event="SubagentStop",
                tenant_id=parent_ctx.tenant_id,
                user_id=parent_ctx.user_id,
                run_id=parent_ctx.run_id,
                permission_profile=parent_ctx.permission_profile,
                state=sub_ctx.hook_state,
                detail={
                    "agent": spec.name,
                    "turns": turns,
                    "tool_calls": len(tool_logs),
                },
            ),
        )
    except Exception:
        logger.warning("subagent stop hook failed", exc_info=True)
    return ToolOutcome(
        ok=True,
        summary=f"子 agent「{spec.title}」摘要：{final_text}",
        data={
            "subagent": spec.name,
            "turns": turns,
            "tool_calls": tool_logs,
            "final_chars": len(final_text),
        },
    )


async def _delegate_law_research(
    session: Any, ctx: ToolContext, args: BaseModel
) -> ToolOutcome:
    assert isinstance(args, DelegateLawResearchArgs)
    if ctx.model_client is None:
        return ToolOutcome(
            ok=False,
            code="model_unavailable",
            summary="当前运行未启用模型规划器，无法派遣子 agent",
        )
    if ctx.subagent_depth >= 1:
        return ToolOutcome(
            ok=False, code="subagent_depth_exceeded", summary="子 agent 不允许再派遣子 agent"
        )
    spec = SUBAGENT_SPECS["law_researcher"]
    prompt = args.query
    if args.focus.strip():
        prompt = f"{args.query}\n重点关注：{args.focus.strip()}"
    try:
        return await asyncio.wait_for(
            run_subagent(spec, prompt, session=session, parent_ctx=ctx, client=ctx.model_client),
            timeout=spec.timeout_seconds,
        )
    except TimeoutError:
        return ToolOutcome(ok=False, code="subagent_timeout", summary="子 agent 执行超时")


async def _delegate_workspace_analysis(
    session: Any, ctx: ToolContext, args: BaseModel
) -> ToolOutcome:
    assert isinstance(args, DelegateWorkspaceAnalysisArgs)
    if ctx.model_client is None:
        return ToolOutcome(
            ok=False,
            code="model_unavailable",
            summary="当前运行未启用模型规划器，无法派遣子 agent",
        )
    if ctx.subagent_depth >= 1:
        return ToolOutcome(
            ok=False, code="subagent_depth_exceeded", summary="子 agent 不允许再派遣子 agent"
        )
    spec = SUBAGENT_SPECS["workspace_analyst"]
    try:
        return await asyncio.wait_for(
            run_subagent(
                spec,
                args.question,
                session=session,
                parent_ctx=ctx,
                client=ctx.model_client,
            ),
            timeout=spec.timeout_seconds,
        )
    except TimeoutError:
        return ToolOutcome(ok=False, code="subagent_timeout", summary="子 agent 执行超时")


DELEGATE_TOOL_SPEC = ToolSpec(
    name="delegate_law_research",
    title="派遣法规检索子 agent",
    description=(
        "在独立上下文中派遣法规检索子 agent（只能检索内置法规条文），"
        "只返回带条号的摘要。适合需要多次法规检索的问题；一般简单问题直接调用 search_law_articles。"
    ),
    args_model=DelegateLawResearchArgs,
    handler=_delegate_law_research,
    permission="law:read",
    read_only=True,
    timeout_seconds=50.0,
)


DELEGATE_WORKSPACE_TOOL_SPEC = ToolSpec(
    name="delegate_workspace_analysis",
    title="派遣工作区分析子 agent",
    description=(
        "在独立上下文中派遣工作区分析子 agent，只读取当前租户的文档数、审查状态"
        "与最近审查并返回摘要。适合需要归纳当前合规进展的问题。"
    ),
    args_model=DelegateWorkspaceAnalysisArgs,
    handler=_delegate_workspace_analysis,
    permission="review:read",
    read_only=True,
    timeout_seconds=35.0,
)


def subagent_tool_specs(enabled: bool) -> dict[str, Any]:
    """模型规划器可用的子 agent 派遣工具集合（关闭时为空）。"""
    if not enabled:
        return {}
    specs = (DELEGATE_TOOL_SPEC, DELEGATE_WORKSPACE_TOOL_SPEC)
    return {spec.name: spec for spec in specs}


def describe_subagents() -> list[dict[str, Any]]:
    return [
        {
            "name": spec.name,
            "title": spec.title,
            "description": spec.description,
            "allowed_tools": list(spec.allowed_tools),
            "max_turns": spec.max_turns,
            "max_tool_calls": spec.max_tool_calls,
        }
        for spec in SUBAGENT_SPECS.values()
    ]
