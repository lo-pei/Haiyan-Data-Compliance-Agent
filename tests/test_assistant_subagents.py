"""对话助手（CR-382）：subagent 扩展、SubagentStart hook 与子 agent 工具预算。"""

from conftest import TENANT_A
from sqlalchemy import select

from idca.domains.assistant.hooks import (
    HookContext,
    HookResult,
    register_hook,
    unregister_hook,
)
from idca.domains.assistant.subagents import (
    SUBAGENT_SPECS,
    SubagentSpec,
    describe_subagents,
    run_subagent,
    subagent_tool_specs,
)
from idca.domains.assistant.tools import ToolContext
from idca.platform.db import get_session_factory
from idca.platform.models import AuditLog


def _ctx(run_id: str = "run-sub-test", **overrides) -> ToolContext:
    values = {
        "tenant_id": TENANT_A,
        "user_id": "sub-user",
        "user_email": "sub@test.local",
        "permissions": frozenset({"review:read", "law:read"}),
        "permission_profile": "view",
        "run_id": run_id,
        "hook_state": {},
    }
    values.update(overrides)
    return ToolContext(**values)


class _FakeClient:
    model = "fake-sub-model"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def complete_chat(self, messages, *, tools=None):
        self.calls.append({"messages": [dict(m) for m in messages], "tools": tools})
        return self.replies.pop(0)


def test_registry_exposes_two_read_only_delegates():
    specs = subagent_tool_specs(True)
    assert set(specs) == {
        "delegate_law_research",
        "delegate_workspace_analysis",
    }
    assert all(spec.read_only for spec in specs.values())
    assert specs["delegate_workspace_analysis"].permission == "review:read"
    assert subagent_tool_specs(False) == {}
    names = {item["name"] for item in describe_subagents()}
    assert names == {"law_researcher", "workspace_analyst"}
    assert SUBAGENT_SPECS["workspace_analyst"].allowed_tools == ("workspace_overview",)
    assert SUBAGENT_SPECS["workspace_analyst"].max_tool_calls == 3


async def test_workspace_analyst_uses_only_workspace_overview(client, session):
    fake = _FakeClient(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "ws_call",
                        "type": "function",
                        "function": {"name": "workspace_overview", "arguments": "{}"},
                    }
                ],
            },
            {"role": "assistant", "content": "工作区摘要：当前暂无文档与审查记录。"},
        ]
    )
    outcome = await run_subagent(
        SUBAGENT_SPECS["workspace_analyst"],
        "当前工作区进展如何？",
        session=session,
        parent_ctx=_ctx(),
        client=fake,
    )
    assert outcome.ok is True
    assert outcome.data["subagent"] == "workspace_analyst"
    assert "工作区摘要" in outcome.summary
    first_tools = {tool["function"]["name"] for tool in fake.calls[0]["tools"]}
    assert first_tools == {"workspace_overview"}
    assert fake.calls[0]["messages"][0]["role"] == "system"
    assert fake.calls[0]["messages"][0]["content"] != (
        "你是 IDCA 智能数据合规助手。你只能使用提供的只读工具查看当前租户的数据，"
        "不得编造法条、数字或工具没有返回的信息。"
    )
    assert fake.calls[1]["messages"][-1]["role"] == "tool"


async def test_subagent_start_and_stop_hooks_fire(client, session):
    starts: list[HookContext] = []
    stops: list[HookContext] = []
    register_hook(
        "SubagentStart",
        "test.subagent_start",
        lambda ctx: starts.append(ctx) or HookResult(),
    )
    register_hook(
        "SubagentStop",
        "test.subagent_stop",
        lambda ctx: stops.append(ctx) or HookResult(),
    )
    fake = _FakeClient(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "law_call",
                        "type": "function",
                        "function": {
                            "name": "search_law_articles",
                            "arguments": '{"query":"个人信息保护法第十七条","limit":1}',
                        },
                    }
                ],
            },
            {"role": "assistant", "content": "第十七条要求处理前告知。"},
        ]
    )
    try:
        outcome = await run_subagent(
            SUBAGENT_SPECS["law_researcher"],
            "个人信息保护法第十七条",
            session=session,
            parent_ctx=_ctx(),
            client=fake,
        )
    finally:
        unregister_hook("SubagentStart", "test.subagent_start")
        unregister_hook("SubagentStop", "test.subagent_stop")
    assert outcome.ok is True
    assert starts and starts[0].detail["agent"] == "law_researcher"
    assert starts[0].detail["allowed_tools"] == ["search_law_articles"]
    assert starts[0].state["tool_budget"] == 6
    assert stops and stops[0].detail["agent"] == "law_researcher"
    assert stops[0].detail["tool_calls"] >= 1


async def test_subagent_tool_budget_override_denies_extra_calls(client, session):
    spec = SubagentSpec(
        name="mini",
        title="Mini",
        description="test",
        system_prompt="你是测试子 agent。",
        allowed_tools=("workspace_overview",),
        max_turns=2,
        max_output_chars=200,
        timeout_seconds=10.0,
        max_tool_calls=1,
    )
    fake = _FakeClient(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "c1",
                        "type": "function",
                        "function": {"name": "workspace_overview", "arguments": "{}"},
                    },
                    {
                        "id": "c2",
                        "type": "function",
                        "function": {"name": "workspace_overview", "arguments": "{}"},
                    },
                ],
            },
            {"role": "assistant", "content": "完成"},
        ]
    )
    outcome = await run_subagent(
        spec, "看看工作区", session=session, parent_ctx=_ctx(), client=fake
    )
    assert outcome.ok is True
    logs = outcome.data["tool_calls"]
    assert logs[0]["ok"] is True
    assert logs[1]["ok"] is False
    assert logs[1]["code"] == "budget_exceeded"


async def test_subagent_tool_calls_are_audited_with_parent_run_id(client, session):
    run_id = "run-sub-audit"
    fake = _FakeClient(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "ws_call",
                        "type": "function",
                        "function": {"name": "workspace_overview", "arguments": "{}"},
                    }
                ],
            },
            {"role": "assistant", "content": "完成"},
        ]
    )
    outcome = await run_subagent(
        SUBAGENT_SPECS["workspace_analyst"],
        "看看工作区",
        session=session,
        parent_ctx=_ctx(run_id=run_id),
        client=fake,
    )
    assert outcome.ok is True
    async with get_session_factory()() as db:
        rows = list(
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.tenant_id == TENANT_A,
                    AuditLog.event == "assistant_tool_called",
                )
            )
        )
    matched = [row for row in rows if row.detail.get("run_id") == run_id]
    assert matched and matched[-1].detail["tool"] == "workspace_overview"
