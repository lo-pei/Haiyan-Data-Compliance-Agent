"""对话助手（CR-376）：hooks matcher / 超时 + 逐工具审计。"""

import asyncio
import time
from uuid import uuid4

from conftest import TENANT_A
from sqlalchemy import select

from idca.domains.assistant.hooks import HookResult, register_hook, unregister_hook
from idca.domains.assistant.tools import ToolContext, execute_tool
from idca.platform.audit import AuditContext
from idca.platform.db import get_session_factory
from idca.platform.models import AuditLog


def _ctx(run_id: str = "", **overrides) -> ToolContext:
    values = {
        "tenant_id": TENANT_A,
        "user_id": "hook-user",
        "user_email": "hook@test.local",
        "permissions": frozenset({"review:read"}),
        "permission_profile": "view",
        "run_id": run_id,
        "hook_state": {},
    }
    values.update(overrides)
    return ToolContext(**values)


async def test_hook_matcher_skips_non_matching_context(client, session):
    register_hook(
        "PreToolUse",
        "test.match_deny",
        lambda _ctx: HookResult(decision="deny", code="matched_deny", reason="拦了"),
        matcher=lambda ctx: ctx.tool_name == "workspace_overview",
    )
    try:
        denied = await execute_tool(session, _ctx(), "workspace_overview", {})
        assert denied.code == "matched_deny"
    finally:
        unregister_hook("PreToolUse", "test.match_deny")

    register_hook(
        "PreToolUse",
        "test.match_offer",
        lambda _ctx: HookResult(decision="deny", code="should_not_match", reason="x"),
        matcher=lambda ctx: ctx.tool_name == "some_other_tool",
    )
    try:
        allowed = await execute_tool(session, _ctx(), "workspace_overview", {})
        assert allowed.ok is True
    finally:
        unregister_hook("PreToolUse", "test.match_offer")


async def test_async_hook_timeout_is_skipped_without_blocking_run(client, session):
    async def slow_hook(_ctx):
        await asyncio.sleep(10)
        return HookResult(decision="deny", code="too_late", reason="不应到达")

    register_hook(
        "PreToolUse", "test.slow_hook", slow_hook, timeout_seconds=0.05
    )
    started = time.monotonic()
    try:
        outcome = await execute_tool(session, _ctx(), "workspace_overview", {})
    finally:
        unregister_hook("PreToolUse", "test.slow_hook")
    assert outcome.ok is True
    assert time.monotonic() - started < 2.0


async def test_tool_calls_write_metadata_audit(client):
    run_id = f"run-audit-{uuid4().hex[:8]}"
    context = AuditContext(ip="203.0.113.5", user_agent="audit-test-ua", trace_id="trace-audit")
    ctx = _ctx(run_id=run_id, audit_context=context)
    async with get_session_factory()() as db:
        first = await execute_tool(db, ctx, "workspace_overview", {})
        assert first.ok is True
        missing = await execute_tool(db, ctx, "no_such_tool", {})
        assert missing.code == "unknown_tool"
    async with get_session_factory()() as db:
        rows = list(
            await db.scalars(
                select(AuditLog)
                .where(
                    AuditLog.tenant_id == TENANT_A,
                    AuditLog.event == "assistant_tool_called",
                )
                .order_by(AuditLog.created_at.asc())
            )
        )
    matched = [
        row for row in rows if (row.detail or {}).get("run_id") == run_id
    ]
    assert len(matched) == 2
    first_detail = matched[0].detail
    assert first_detail["tool"] == "workspace_overview"
    assert first_detail["ok"] is True
    assert first_detail["read_only"] is True
    assert first_detail["permission_profile"] == "view"
    assert isinstance(first_detail["duration_ms"], int)
    assert first_detail["trace_id"] == "trace-audit"
    assert matched[0].actor_email == "hook@test.local"
    assert matched[0].ip == "203.0.113.5"
    assert matched[1].detail["tool"] == "no_such_tool"
    assert matched[1].detail["ok"] is False
    assert matched[1].detail["code"] == "unknown_tool"
    # 审计只记元数据，不记工具参数 / 结果正文
    assert "summary" not in first_detail and "data" not in first_detail
    assert "input" not in first_detail
