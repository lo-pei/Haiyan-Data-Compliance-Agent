"""对话助手运行编排：准备运行、持久化 SSE 事件 / trace / 结果、取消登记（CR-369）。

路由层只做鉴权与参数装配；真正把「一次运行」落成数据库记录的逻辑在这里，
这样 SSE 生成器被客户端断开时也能在 finally 里收尾。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.assistant.contracts import AssistantRunRequest
from idca.domains.assistant.mcp_registry import load_tenant_mcp_servers
from idca.domains.assistant.preferences import (
    DEFAULT_MODEL_ID,
    DEFAULT_PERMISSION_MODE,
    PERMISSION_MODE_IDS,
    build_run_config,
    get_preferences,
)
from idca.domains.assistant.sessions import (
    acquire_session_lock,
    add_run_events,
    create_run,
    finalize_run,
    get_or_create_session,
    load_history_messages,
    new_run_id,
    release_session_lock,
    renew_session_lock,
)
from idca.domains.assistant.skills import enabled_skills_for_runtime
from idca.domains.assistant.usage import record_usage
from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory, set_tenant_context
from idca.platform.errors import AssistantRunConflictError

logger = logging.getLogger(__name__)

# 进程内运行登记：取消端点通过它通知正在流式输出的生成器。
# 多副本部署下仅能取消命中同一副本的运行（后续可上移为共享队列/取消表）。
_ACTIVE_RUNS: dict[str, asyncio.Event] = {}


def register_active_run(run_id: str) -> asyncio.Event:
    event = asyncio.Event()
    _ACTIVE_RUNS[run_id] = event
    return event


def unregister_active_run(run_id: str) -> None:
    _ACTIVE_RUNS.pop(run_id, None)


def request_cancel(run_id: str) -> bool:
    event = _ACTIVE_RUNS.get(run_id)
    if event is None:
        return False
    event.set()
    return True


def is_run_active(run_id: str) -> bool:
    return run_id in _ACTIVE_RUNS


@dataclass
class PreparedRun:
    run_id: str
    session_id: str
    payload: AssistantRunRequest
    permission_profile: str
    model_id: str
    mcp_connectors: tuple[str, ...]
    mcp_transport: Any = None
    skills: tuple[dict[str, Any], ...] = ()
    tool_content_guard: bool = True
    hook_state: dict[str, Any] = field(default_factory=dict)


async def prepare_run(
    session: AsyncSession,
    *,
    payload: AssistantRunRequest,
    principal: Any,
    mcp_transport: Any = None,
) -> PreparedRun:
    """解析服务端会话历史 + 读数服务端运行配置 + 落一条 running 运行。"""
    prefs = await get_preferences(session, principal.user_id)
    permission_mode = (
        prefs.permission_mode
        if prefs is not None and prefs.permission_mode in PERMISSION_MODE_IDS
        else DEFAULT_PERMISSION_MODE
    )
    model_id = (prefs.model_id if prefs is not None else DEFAULT_MODEL_ID) or DEFAULT_MODEL_ID
    requested_connectors = list(prefs.mcp_connectors or []) if prefs is not None else []
    tenant_mcp_servers = await load_tenant_mcp_servers(session, principal.tenant_id)
    from idca.domains.user_ui_preferences import get_ui_preferences

    ui_prefs = await get_ui_preferences(session, principal.user_id)
    tool_content_guard = True if ui_prefs is None else bool(ui_prefs.tool_content_guard)
    config = build_run_config(
        permission_mode=permission_mode,
        model_id=model_id,
        mcp_connectors=requested_connectors,
        tenant_servers=tenant_mcp_servers,
    )
    skills = tuple(
        await enabled_skills_for_runtime(session, principal.tenant_id, principal.user_id)
    )

    session_row = await get_or_create_session(
        session,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        session_id=payload.session_id,
        project=payload.project,
    )
    # 抢锁的 commit 会使 ORM 对象过期；先取好后续要用的字段。
    session_id = session_row.id
    session_project = payload.project or session_row.project

    # 会话级互斥（CR-371）：同一会话同时只允许一个运行，避免两个标签页
    # 同时读写历史造成消息交错。条件 UPDATE 抢锁，失败转 409。
    run_id = new_run_id()
    locked = await acquire_session_lock(
        session,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        session_id=session_id,
        run_id=run_id,
    )
    if not locked:
        raise AssistantRunConflictError()
    try:
        if payload.text is not None:
            history = await load_history_messages(
                session, session_id=session_id, new_text=payload.text
            )
            resolved = AssistantRunRequest(
                messages=history,
                session_id=session_id,
                project=session_project,
            )
        else:
            resolved = payload.model_copy(update={"session_id": session_id})

        user_text = resolved.messages[-1].text.strip()  # type: ignore[union-attr]
        run = await create_run(
            session,
            session_id=session_id,
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
            user_text=user_text,
            permission_profile=config.permission_mode,
            run_id=run_id,
        )
    except Exception:
        await release_session_lock(session, session_id=session_id, run_id=run_id)
        raise
    return PreparedRun(
        run_id=run.id,
        session_id=session_id,
        payload=resolved,
        permission_profile=config.permission_mode,
        model_id=config.model_id,
        mcp_connectors=config.mcp_connectors,
        mcp_transport=mcp_transport,
        tool_content_guard=tool_content_guard,
        skills=skills,
    )


def _fold_trace(
    trace: list[dict[str, Any]], event: dict[str, Any], counter: dict[str, int]
) -> list[dict[str, Any]]:
    """把 SDK 形状事件折算成前端 Message.trace（与前端累积逻辑同构）。"""
    event_type = event.get("type")
    if event_type == "assistant":
        for block in (event.get("message") or {}).get("content") or []:
            if not isinstance(block, dict):
                continue
            block_type = block.get("type")
            if block_type == "thinking" and block.get("thinking"):
                counter["think"] = counter.get("think", 0) + 1
                trace.append(
                    {
                        "id": f"think-{counter['think']}",
                        "kind": "thinking",
                        "text": block["thinking"],
                    }
                )
            elif block_type == "tool_use" and block.get("name"):
                counter["tool"] = counter.get("tool", 0) + 1
                trace.append(
                    {
                        "id": block.get("id") or f"tool-{counter['tool']}",
                        "kind": "tool",
                        "name": block.get("name"),
                        "title": block.get("title") or block.get("name"),
                        "input": json.dumps(block.get("input") or {}, ensure_ascii=False)[:180],
                        "status": "running",
                    }
                )
    elif event_type == "user":
        for block in (event.get("message") or {}).get("content") or []:
            if not isinstance(block, dict) or block.get("type") != "tool_result":
                continue
            tool_id = block.get("tool_use_id")
            for step in trace:
                if step.get("id") == tool_id:
                    step["status"] = "error" if block.get("is_error") else "done"
                    step["summary"] = block.get("content") or ""
                    break
    return trace


def _cancelled_result(run_id: str, session_id: str, started: float) -> dict[str, Any]:
    import time

    return {
        "type": "result",
        "subtype": "cancelled",
        "is_error": True,
        "run_id": run_id,
        "session_id": session_id,
        "duration_ms": int((time.perf_counter() - started) * 1000),
        "num_turns": 0,
        "errors": ["本次运行已取消"],
        "reply": None,
    }


async def _persist_run(
    *,
    prepared: PreparedRun,
    principal: Any,
    audit_ctx: AuditContext,
    trace: list[dict[str, Any]],
    events: list[tuple[int, dict[str, Any]]],
    result: dict[str, Any] | None,
    status: str | None = None,
) -> None:
    settings = get_settings()
    if result is not None:
        is_error = bool(result.get("is_error"))
        subtype = str(result.get("subtype") or "")
        if status is None:
            status = (
                "cancelled"
                if subtype == "cancelled"
                else ("failed" if is_error else "completed")
            )
        errors = result.get("errors") or []
        error_message = str(errors[0]) if errors else ""
        if is_error and not error_message:
            error_message = "助手服务暂时不可用，请稍后重试"
    else:
        status = status or "failed"
        error_message = "助手没有返回结果，请稍后重试"
    try:
        async with get_session_factory()() as db:
            await set_tenant_context(db, principal.tenant_id)
            if events:
                await add_run_events(
                    db,
                    run_id=prepared.run_id,
                    tenant_id=principal.tenant_id,
                    events=[item for item in events[: int(settings.assistant_run_event_limit)]],
                )
            await finalize_run(
                db,
                run_id=prepared.run_id,
                tenant_id=principal.tenant_id,
                status=status,
                engine=str((result or {}).get("engine") or ""),
                model=str((result or {}).get("model") or ""),
                intent=str((result or {}).get("intent") or ""),
                num_turns=int((result or {}).get("num_turns") or 0),
                duration_ms=int((result or {}).get("duration_ms") or 0),
                reply=(
                    (result or {}).get("reply")
                    if isinstance((result or {}).get("reply"), dict)
                    else None
                ),
                trace=trace,
                error_message=error_message,
                usage=(
                    (result or {}).get("usage")
                    if isinstance((result or {}).get("usage"), dict)
                    else None
                ),
            )
            if status == "cancelled":
                await record_audit(
                    db,
                    event="assistant_run_cancelled",
                    context=audit_ctx,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.user_id,
                    actor_email=principal.user_email,
                    detail={"run_id": prepared.run_id, "engine": (result or {}).get("engine", "")},
                )
            try:
                await record_usage(
                    db,
                    tenant_id=principal.tenant_id,
                    user_id=principal.user_id,
                    usage=(result or {}).get("usage"),
                    runs=1,
                    tool_calls=len((result or {}).get("tool_calls") or []),
                )
            except Exception:
                logger.warning(
                    "assistant usage record failed: %s",
                    prepared.run_id,
                    exc_info=True,
                )
    except Exception:
        logger.warning("assistant run persist failed: %s", prepared.run_id, exc_info=True)


async def recorded_stream(
    prepared: PreparedRun,
    principal: Any,
    audit_ctx: AuditContext,
) -> AsyncIterator[dict[str, Any]]:
    """包装运行时事件流：逐条发送的同时累积 trace，结束后落库。"""
    from idca.domains.assistant import runtime

    cancel_event = register_active_run(prepared.run_id)
    trace: list[dict[str, Any]] = []
    counter: dict[str, int] = {}
    stored_events: list[tuple[int, dict[str, Any]]] = []
    result: dict[str, Any] | None = None
    seq = 0
    import time

    started = time.perf_counter()
    last_lease_check = time.monotonic()
    context = runtime.RunContext(
        run_id=prepared.run_id,
        session_id=prepared.session_id,
        permission_profile=prepared.permission_profile,
        model_id=prepared.model_id,
        mcp_connectors=prepared.mcp_connectors,
        mcp_transport=prepared.mcp_transport,
        skills=prepared.skills,
        tool_content_guard=prepared.tool_content_guard,
        cancel_event=cancel_event,
        hook_state=prepared.hook_state,
    )
    persisted = False
    try:
        async for event in runtime.stream_assistant_run(
            prepared.payload, principal, audit_ctx, context=context
        ):
            seq += 1
            _fold_trace(trace, event, counter)
            stored_events.append((seq, event))
            if event.get("type") == "result":
                result = event
            yield event
            if time.monotonic() - last_lease_check >= 30:
                last_lease_check = time.monotonic()
                try:
                    async with get_session_factory()() as heartbeat:
                        await set_tenant_context(heartbeat, principal.tenant_id)
                        await renew_session_lock(
                            heartbeat,
                            session_id=prepared.session_id,
                            run_id=prepared.run_id,
                        )
                except Exception:
                    logger.warning(
                        "assistant session lease renew failed: %s",
                        prepared.run_id,
                        exc_info=True,
                    )
        if result is None:
            result = {
                "type": "result",
                "subtype": "error_during_execution",
                "is_error": True,
                "run_id": prepared.run_id,
                "session_id": prepared.session_id,
                "errors": ["助手没有返回结果，请稍后重试"],
                "reply": None,
            }
            yield result
        await _persist_run(
            prepared=prepared,
            principal=principal,
            audit_ctx=audit_ctx,
            trace=trace,
            events=stored_events,
            result=result,
        )
        persisted = True
    except asyncio.CancelledError:
        if cancel_event.is_set():
            # 用户在本次连接内点了「停止」：补发一条 cancelled 结果并正常收尾。
            result = _cancelled_result(prepared.run_id, prepared.session_id, started)
            seq += 1
            stored_events.append((seq, result))
            yield result
            await _persist_run(
                prepared=prepared,
                principal=principal,
                audit_ctx=audit_ctx,
                trace=trace,
                events=stored_events,
                result=result,
                status="cancelled",
            )
            persisted = True
        else:
            # 客户端断开 / 服务停机：尽力把 running 收尾为 cancelled。
            with contextlib.suppress(Exception):
                await asyncio.shield(
                    _persist_run(
                        prepared=prepared,
                        principal=principal,
                        audit_ctx=audit_ctx,
                        trace=trace,
                        events=stored_events,
                        result=None,
                        status="cancelled",
                    )
                )
            persisted = True
            raise
    except Exception:
        logger.exception("assistant recorded stream failed: %s", prepared.run_id)
        if not persisted:
            await _persist_run(
                prepared=prepared,
                principal=principal,
                audit_ctx=audit_ctx,
                trace=trace,
                events=stored_events,
                result=result,
                status="failed",
            )
            persisted = True
        raise
    finally:
        if not persisted:
            # GeneratorExit / 其它 BaseException（如 aclose）：不能在这里可靠
            # await，后台任务尽力把 running 收尾为 cancelled。
            asyncio.create_task(
                _persist_run(
                    prepared=prepared,
                    principal=principal,
                    audit_ctx=audit_ctx,
                    trace=trace,
                    events=stored_events,
                    result=None,
                    status="cancelled",
                )
            )
        unregister_active_run(prepared.run_id)
