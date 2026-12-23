"""对话助手 v2（CR-369）：服务端运行配置、会话持久化、MCP、hooks 与子 agent。"""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from conftest import TENANT_A, auth_header
from pydantic import BaseModel
from sqlalchemy import select, update

import idca.platform.config as config_module
from idca.domains.assistant import mcp as assistant_mcp
from idca.domains.assistant import runtime as assistant_runtime
from idca.domains.assistant.contracts import AssistantMessageIn, AssistantRunRequest
from idca.domains.assistant.hooks import (
    HookResult,
    register_hook,
    unregister_hook,
)
from idca.domains.assistant.preferences import (
    mcp_connector_options,
    model_catalog,
    options_payload,
    resolve_model_selection,
    validate_preferences_payload,
)
from idca.domains.assistant.sessions import purge_sessions
from idca.domains.assistant.subagents import (
    SUBAGENT_SPECS,
    run_subagent,
    subagent_tool_specs,
)
from idca.domains.assistant.tools import (
    RemoteToolSpec,
    ToolContext,
    ToolOutcome,
    ToolSpec,
    execute_tool,
)
from idca.platform.audit import AuditContext
from idca.platform.db import get_session_factory
from idca.platform.models import (
    AssistantRun,
    AssistantRunEvent,
    AssistantSession,
    AuditLog,
)

RUNS = "/api/v1/assistant/runs"
PREFS = "/api/v1/assistant/preferences"


@pytest.fixture(autouse=True)
def _fast_runtime(monkeypatch):
    monkeypatch.setattr(assistant_runtime, "_PHASE_PAUSE_SECONDS", 0.0)
    monkeypatch.setattr(assistant_runtime, "_CHUNK_PAUSE_SECONDS", 0.0)


def _events(response) -> list[dict]:
    events: list[dict] = []
    for line in response.text.splitlines():
        if line.startswith("data:"):
            events.append(json.loads(line[len("data:") :].strip()))
    return events


def _blocks(events: list[dict], event_type: str) -> list[dict]:
    return [
        block
        for event in events
        if event.get("type") == event_type
        for block in event["message"]["content"]
    ]


async def _reset_prefs(client, headers) -> None:
    await client.put(
        PREFS,
        json={"permission_mode": "view", "model_id": "auto", "mcp_connectors": []},
        headers=headers,
    )


async def test_options_are_server_authoritative_and_preferences_validated(client, tokens):
    headers = auth_header(tokens["reviewer"])
    response = await client.get("/api/v1/assistant/options", headers=headers)
    assert response.status_code == 200, response.text
    options = response.json()["data"]
    assert [item["id"] for item in options["permission_modes"]] == [
        "view",
        "workspace",
        "full",
        "auto_review",
    ]
    assert {"auto", "local"} <= {item["id"] for item in options["models"]}
    # 默认未配置 MCP：前端只能看到「未配置」，不会假装已连接
    assert options["mcp_connectors"]
    assert all(item["configured"] is False for item in options["mcp_connectors"])
    assert all(item["available"] is False for item in options["mcp_connectors"])
    assert "PreToolUse" in options["features"]["hooks"]
    assert any(item["name"] == "law_researcher" for item in options["features"]["subagents"])

    try:
        saved = await client.put(
            PREFS,
            json={"permission_mode": "workspace", "model_id": "local", "mcp_connectors": []},
            headers=headers,
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["data"]["permission_mode"] == "workspace"
        assert saved.json()["data"]["model_id"] == "local"
        roundtrip = await client.get(PREFS, headers=headers)
        assert roundtrip.json()["data"]["model_id"] == "local"

        bad_model = await client.put(
            PREFS,
            json={"permission_mode": "view", "model_id": "not-in-catalog", "mcp_connectors": []},
            headers=headers,
        )
        assert bad_model.status_code == 422
        bad_connector = await client.put(
            PREFS,
            json={
                "permission_mode": "view",
                "model_id": "auto",
                "mcp_connectors": ["pkulaw"],
            },
            headers=headers,
        )
        assert bad_connector.status_code == 422
        bad_mode = await client.put(
            PREFS,
            json={"permission_mode": "root", "model_id": "auto", "mcp_connectors": []},
            headers=headers,
        )
        assert bad_mode.status_code == 422

        async with get_session_factory()() as db:
            rows = list(
                await db.scalars(
                    select(AuditLog)
                    .where(
                        AuditLog.tenant_id == TENANT_A,
                        AuditLog.event == "assistant_preferences_updated",
                    )
                    .order_by(AuditLog.created_at.desc())
                )
            )
        assert rows
        detail = rows[0].detail
        assert detail["model_id"] == "local"
        assert detail["permission_mode"] == "workspace"
    finally:
        await _reset_prefs(client, headers)


async def test_server_sessions_persist_resume_fork_and_events(client, tokens):
    headers = auth_header(tokens["reviewer"])
    sid = f"sess-{uuid4().hex[:10]}"
    try:
        # 该用例验证会话持久化/分叉，固定本地规划器，避免外部 LLM 影响断言。
        await client.put(
            PREFS,
            json={"permission_mode": "view", "model_id": "local", "mcp_connectors": []},
            headers=headers,
        )
        first = await client.post(
            RUNS, json={"text": "你好", "session_id": sid}, headers=headers
        )
        assert first.status_code == 200, first.text
        events = _events(first)
        assert events[0]["session_id"] == sid
        result = events[-1]
        assert result["type"] == "result" and result["run_id"]
        run_id = result["run_id"]

        listed = (await client.get("/api/v1/assistant/sessions", headers=headers)).json()["data"]
        assert any(item["id"] == sid and item["message_count"] == 1 for item in listed["items"])
        detail = (
            await client.get(f"/api/v1/assistant/sessions/{sid}", headers=headers)
        ).json()["data"]
        assert detail["messages"][0]["role"] == "user"
        assert detail["messages"][0]["text"] == "你好"
        assistant = detail["messages"][1]
        assert assistant["reply"]["body"].startswith("可以换个说法再描述一次")
        assert any(step["kind"] == "tool" for step in assistant["trace"])

        # 只发 text：服务端用持久化历史 + 新消息继续会话
        second = await client.post(
            RUNS,
            json={"text": "请检索个人信息保护法第十七条", "session_id": sid},
            headers=headers,
        )
        assert second.status_code == 200, second.text
        detail2 = (
            await client.get(f"/api/v1/assistant/sessions/{sid}", headers=headers)
        ).json()["data"]
        assert len(detail2["messages"]) == 4
        assert detail2["messages"][2]["text"] == "请检索个人信息保护法第十七条"

        # run 元数据 + 事件回放
        run = (await client.get(f"/api/v1/assistant/runs/{run_id}", headers=headers)).json()["data"]
        assert run["status"] == "completed" and run["engine"] == "local"
        stored_events = (
            await client.get(f"/api/v1/assistant/runs/{run_id}/events", headers=headers)
        ).json()["data"]
        assert stored_events[0]["seq"] == 1
        assert stored_events[0]["payload"]["type"] == "system"
        assert stored_events[-1]["payload"]["type"] == "result"

        # 同租户其他用户 / 其他租户不可读（统一 404）
        assert (
            await client.get(
                f"/api/v1/assistant/sessions/{sid}", headers=auth_header(tokens["auditor"])
            )
        ).status_code == 404
        assert (
            await client.get(
                f"/api/v1/assistant/runs/{run_id}", headers=auth_header(tokens["outsider"])
            )
        ).status_code == 404

        forked = await client.post(
            f"/api/v1/assistant/sessions/{sid}/fork",
            json={"title": "法规检索副本"},
            headers=headers,
        )
        assert forked.status_code == 200, forked.text
        fork_data = forked.json()["data"]
        assert fork_data["forked_from_id"] == sid
        assert len(fork_data["messages"]) == len(detail2["messages"])
        assert fork_data["title"] == "法规检索副本"

        deleted = await client.delete(
            f"/api/v1/assistant/sessions/{fork_data['id']}", headers=headers
        )
        assert deleted.status_code == 200
        assert (
            await client.get(
                f"/api/v1/assistant/sessions/{fork_data['id']}", headers=headers
            )
        ).status_code == 404
    finally:
        await _reset_prefs(client, headers)
        await client.delete(f"/api/v1/assistant/sessions/{sid}", headers=headers)


async def test_permission_profile_is_snapshotted_into_run(client, tokens):
    headers = auth_header(tokens["reviewer"])
    sid = f"sess-{uuid4().hex[:10]}"
    try:
        saved = await client.put(
            PREFS,
            json={"permission_mode": "full", "model_id": "auto", "mcp_connectors": []},
            headers=headers,
        )
        assert saved.status_code == 200, saved.text
        response = await client.post(
            RUNS, json={"text": "你好", "session_id": sid}, headers=headers
        )
        events = _events(response)
        assert events[0]["permission_profile"] == "full"
        # 当前没有写工具：有效能力仍标记为只读
        assert events[0]["permission_mode"] == "read_only"
        result = events[-1]
        assert result["permission_profile"] == "full"
        async with get_session_factory()() as db:
            run = await db.scalar(
                select(AssistantRun).where(AssistantRun.id == result["run_id"])
            )
            assert run is not None and run.permission_profile == "full"
            assert run.status == "completed"
            assert run.reply and run.reply["body"]
            assert isinstance(run.trace, list)
            assert not any(
                "正在让模型规划第" in str(step.get("text") or "")
                for step in run.trace
            )
    finally:
        await _reset_prefs(client, headers)
        await client.delete(f"/api/v1/assistant/sessions/{sid}", headers=headers)


async def test_hooks_mode_gate_budget_and_custom_deny(client, session, monkeypatch):
    class _EmptyArgs(BaseModel):
        pass

    async def write_handler(_session, _ctx, _args):
        return ToolOutcome(ok=True, summary="wrote")

    write_spec = ToolSpec(
        name="write_test",
        title="写工具（测试）",
        description="仅测试用",
        args_model=_EmptyArgs,
        handler=write_handler,
        permission=None,
        read_only=False,
    )
    view_ctx = ToolContext(
        tenant_id=TENANT_A,
        user_id="u",
        user_email="u@test.local",
        permissions=frozenset({"review:read"}),
        permission_profile="view",
        hook_state={},
    )
    denied = await execute_tool(
        session, view_ctx, "write_test", {}, specs={"write_test": write_spec}
    )
    assert denied.ok is False
    assert "权限档位" in denied.summary

    full_ctx = ToolContext(
        tenant_id=TENANT_A,
        user_id="u",
        user_email="u@test.local",
        permissions=frozenset({"review:read"}),
        permission_profile="full",
        hook_state={},
    )
    allowed = await execute_tool(
        session, full_ctx, "write_test", {}, specs={"write_test": write_spec}
    )
    assert allowed.ok is True

    # 自定义 PreToolUse hook 可拒绝并在 tool_result 中给出原因
    register_hook(
        "PreToolUse",
        "test.deny_overview",
        lambda ctx: HookResult(decision="deny", code="test_denied", reason="测试拒绝"),
    )
    try:
        ctx = ToolContext(
            tenant_id=TENANT_A,
            user_id="u",
            user_email="u@test.local",
            permissions=frozenset({"review:read"}),
            permission_profile="view",
            hook_state={},
        )
        outcome = await execute_tool(session, ctx, "workspace_overview", {})
        assert outcome.code == "test_denied"
        assert outcome.summary == "测试拒绝"
    finally:
        unregister_hook("PreToolUse", "test.deny_overview")

    # 预算 hook：同一运行内最多 1 次工具调用
    monkeypatch.setattr(
        config_module,
        "get_settings",
        lambda: SimpleNamespace(
            assistant_max_tool_calls=1, assistant_tool_result_max_chars=4000
        ),
    )
    ctx = ToolContext(
        tenant_id=TENANT_A,
        user_id="u",
        user_email="u@test.local",
        permissions=frozenset({"review:read"}),
        permission_profile="view",
        hook_state={},
    )
    assert (await execute_tool(session, ctx, "workspace_overview", {})).ok is True
    second = await execute_tool(session, ctx, "workspace_overview", {})
    assert second.code == "budget_exceeded"


async def test_post_tool_hook_truncates_result(client, session, monkeypatch):
    monkeypatch.setattr(
        config_module,
        "get_settings",
        lambda: SimpleNamespace(
            assistant_max_tool_calls=8, assistant_tool_result_max_chars=20
        ),
    )
    ctx = ToolContext(
        tenant_id=TENANT_A,
        user_id="u",
        user_email="u@test.local",
        permissions=frozenset({"review:read"}),
        permission_profile="view",
        hook_state={},
    )
    outcome = await execute_tool(session, ctx, "workspace_overview", {})
    assert outcome.ok
    assert outcome.summary.endswith("已截断）")
    assert len(outcome.summary) <= 20 + len("…（已截断）")


def test_model_catalog_only_lists_real_options():
    disabled = SimpleNamespace(
        assistant_llm_enabled=False,
        llm_enabled=True,
        llm_api_key="k",
        llm_model="my-model",
    )
    catalog = model_catalog(disabled)
    assert [item["id"] for item in catalog] == ["auto", "local", "my-model"]
    assert catalog[2]["available"] is False
    enabled = SimpleNamespace(
        assistant_llm_enabled=True,
        llm_enabled=True,
        llm_api_key="k",
        llm_model="my-model",
    )
    assert model_catalog(enabled)[2]["available"] is True
    assert validate_preferences_payload(
        permission_mode="root", model_id="my-model", mcp_connectors=["nope"]
    )


def test_model_catalog_test_aliases_route_to_primary_llm():
    settings = SimpleNamespace(
        assistant_llm_enabled=True,
        llm_enabled=True,
        llm_api_key="k",
        llm_model="deepseek-flash",
        llm_extra_models="deepseek-v4-pro",
        llm_test_aliases=True,
    )
    catalog = {item["id"]: item for item in model_catalog(settings)}
    for model_id in (
        "glm-5.4",
        "glm-5.3",
        "glm-5.3-flash",
        "k3.1-pro",
        "k3.2-flash",
        "minimax-m4",
        "qwen4-max",
        "minimax-m4-highspeed",
        "kimi-k3",
    ):
        assert catalog[model_id]["available"] is True
    assert resolve_model_selection("glm-5.4", settings) == ("llm", "deepseek-flash")
    assert resolve_model_selection("deepseek-v4-pro", settings) == (
        "llm",
        "deepseek-v4-pro",
    )


def test_mcp_config_requires_https_and_known_permission():
    base = {
        "id": "demo",
        "url": "https://mcp.example.test/mcp",
        "permission": "law:read",
    }
    insecure = SimpleNamespace(
        assistant_mcp_enabled=True,
        assistant_mcp_servers=[{**base, "url": "http://mcp.example.test/mcp"}],
    )
    assert assistant_mcp.load_mcp_servers(insecure) == []
    bad_permission = SimpleNamespace(
        assistant_mcp_enabled=True,
        assistant_mcp_servers=[{**base, "permission": "root:all"}],
    )
    assert assistant_mcp.load_mcp_servers(bad_permission) == []
    good = SimpleNamespace(
        assistant_mcp_enabled=True, assistant_mcp_servers=[base]
    )
    servers = assistant_mcp.load_mcp_servers(good)
    assert len(servers) == 1 and servers[0].enabled
    # 全局开关关闭时即便是合法服务器也不可用
    disabled = SimpleNamespace(
        assistant_mcp_enabled=False, assistant_mcp_servers=[base]
    )
    assert assistant_mcp.load_mcp_servers(disabled)[0].enabled is False


def _mcp_transport(record: list[dict]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        record.append(payload)
        method = payload.get("method")
        if method == "initialize":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "demo", "version": "1"},
                    },
                },
                headers={"Mcp-Session-Id": "mcp-session-1"},
            )
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "tools/list":
            body = {
                "jsonrpc": "2.0",
                "id": payload["id"],
                "result": {
                    "tools": [
                        {
                            "name": "echo",
                            "description": "回显文本",
                            "inputSchema": {
                                "type": "object",
                                "properties": {"text": {"type": "string"}},
                                "required": ["text"],
                            },
                            "annotations": {"readOnlyHint": True},
                        },
                        {
                            "name": "write_thing",
                            "description": "写入工具",
                            "annotations": {"readOnlyHint": False},
                        },
                    ]
                },
            }
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=(
                    "event: message\ndata: " + json.dumps(body) + "\n\n"
                ).encode(),
            )
        if method == "tools/call":
            name = payload["params"]["name"]
            args = payload["params"]["arguments"]
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "content": [{"type": "text", "text": f"echo:{args.get('text', '')}"}],
                        "isError": name != "echo",
                    },
                },
            )
        return httpx.Response(400, json={"error": "unknown method"})

    return httpx.MockTransport(handler)


async def test_mcp_discovery_call_and_permission_gate():
    record: list[dict] = []
    transport = _mcp_transport(record)
    server = assistant_mcp.McpServerConfig(
        id="demo",
        name="Demo MCP",
        url="https://mcp.example.test/mcp",
        connector="demo",
        permission="law:read",
        read_only=True,
        enabled=True,
        allow_private_networks=True,
    )
    discovery = await assistant_mcp.discover_server(server, transport=transport)
    assert discovery.error == ""
    # readOnlyHint=false 的工具不暴露
    assert [tool.name for tool in discovery.tools] == ["echo"]
    assert any(item.get("method") == "initialize" for item in record)

    specs = assistant_mcp.build_mcp_tool_specs(
        [discovery], transport=transport, max_tools=5, max_result_chars=80
    )
    assert list(specs) == ["mcp__demo__echo"]
    spec = specs["mcp__demo__echo"]
    assert isinstance(spec, RemoteToolSpec)
    assert spec.read_only is True and spec.permission == "law:read"

    ctx = ToolContext(
        tenant_id=TENANT_A,
        user_id="u",
        user_email="u@x",
        permissions=frozenset({"law:read"}),
        permission_profile="view",
    )
    outcome = await execute_tool(None, ctx, spec.name, {"text": "hi"}, specs=specs)
    assert outcome.ok is True, outcome
    assert outcome.summary == "echo:hi"
    assert outcome.data["server"] == "demo"

    denied_ctx = ToolContext(
        tenant_id=TENANT_A, user_id="u", user_email="u@x", permissions=frozenset()
    )
    denied = await execute_tool(None, denied_ctx, spec.name, {"text": "hi"}, specs=specs)
    assert denied.code == "permission_denied"

    bad = await execute_tool(None, ctx, spec.name, {}, specs=specs)
    assert bad.code == "invalid_arguments"


class _FakeAgentClient:
    def __init__(self, replies: list[object], model: str = "fake-model") -> None:
        self.replies = list(replies)
        self.calls: list[dict] = []
        self.model = model

    async def complete_chat(self, messages, *, tools=None):
        self.calls.append({"messages": [dict(item) for item in messages], "tools": tools})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


async def test_model_loop_uses_discovered_mcp_tool(client, monkeypatch):
    transport = _mcp_transport([])
    server_setting = {
        "id": "demo",
        "name": "Demo MCP",
        "url": "https://mcp.example.test/mcp",
        "permission": "law:read",
        "read_only": True,
        "enabled": True,
        "allow_private_networks": True,
    }
    settings = SimpleNamespace(
        assistant_llm_enabled=True,
        assistant_max_turns=3,
        assistant_max_tool_calls=8,
        assistant_tool_result_max_chars=4000,
        assistant_mcp_enabled=True,
        assistant_mcp_servers=[server_setting],
        assistant_mcp_max_tools=5,
        assistant_subagent_enabled=False,
        assistant_run_event_limit=200,
        llm_model="fake-model",
    )
    fake = _FakeAgentClient(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_mcp",
                        "type": "function",
                        "function": {"name": "mcp__demo__echo", "arguments": '{"text":"hi"}'},
                    }
                ],
            },
            {"role": "assistant", "content": "根据 MCP 返回，hi 已回显。"},
        ]
    )
    monkeypatch.setattr(assistant_runtime, "get_settings", lambda: settings)
    monkeypatch.setattr(assistant_runtime, "build_llm_client", lambda: fake)
    payload = AssistantRunRequest(
        messages=[AssistantMessageIn(role="user", text="请用 echo 回显 hi")],
        session_id="s-mcp-test",
    )
    principal = assistant_runtime.AgentPrincipal(
        tenant_id=TENANT_A,
        user_id="u",
        user_email="u@x",
        permissions=frozenset({"law:read"}),
    )
    events = [
        event
        async for event in assistant_runtime.stream_assistant_run(
            payload,
            principal,
            AuditContext(),
            context=assistant_runtime.RunContext(
                run_id="run-mcp-test",
                session_id="s-mcp-test",
                permission_profile="view",
                model_id="auto",
                mcp_connectors=("demo",),
                mcp_transport=transport,
            ),
        )
    ]
    init = events[0]
    assert init["mcp_servers"][0]["connected"] is True
    assert init["mcp_servers"][0]["tools"] == 1
    assert "mcp__demo__echo" in init["tools"]
    tool_uses = [block for block in _blocks(events, "assistant") if block["type"] == "tool_use"]
    assert tool_uses[0]["name"] == "mcp__demo__echo"
    tool_results = _blocks(events, "user")
    assert tool_results[0]["is_error"] is False
    assert tool_results[0]["content"] == "echo:hi"
    assert events[-1]["reply"]["body"] == "根据 MCP 返回，hi 已回显。"
    fed_back = fake.calls[1]["messages"][-1]
    assert fed_back["role"] == "tool"
    assert "echo:hi" in fed_back["content"]


async def test_subagent_uses_isolated_context_and_restricted_tools(client, session):
    class _SubFake:
        model = "fake-model"

        def __init__(self) -> None:
            self.calls: list[dict] = []
            self.replies = [
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "sub_call",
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

        async def complete_chat(self, messages, *, tools=None):
            self.calls.append({"messages": [dict(item) for item in messages], "tools": tools})
            return self.replies.pop(0)

    fake = _SubFake()
    ctx = ToolContext(
        tenant_id=TENANT_A,
        user_id="u",
        user_email="u@x",
        permissions=frozenset({"law:read"}),
        permission_profile="view",
        hook_state={},
        model_client=fake,
    )
    outcome = await run_subagent(
        SUBAGENT_SPECS["law_researcher"],
        "个人信息保护法第十七条",
        session=session,
        parent_ctx=ctx,
        client=fake,
    )
    assert outcome.ok is True
    assert "子 agent" in outcome.summary and "第十七条" in outcome.summary
    first_tools = {tool["function"]["name"] for tool in fake.calls[0]["tools"]}
    assert first_tools == {"search_law_articles"}
    assert fake.calls[0]["messages"][0]["role"] == "system"
    assert fake.calls[0]["messages"][0]["content"] != assistant_runtime._MODEL_SYSTEM_PROMPT
    assert fake.calls[1]["messages"][-1]["role"] == "tool"
    assert subagent_tool_specs(True)["delegate_law_research"].read_only is True
    assert subagent_tool_specs(False) == {}


async def test_model_loop_exposes_and_runs_subagent(client, monkeypatch):
    settings = SimpleNamespace(
        assistant_llm_enabled=True,
        assistant_max_turns=5,
        assistant_max_tool_calls=8,
        assistant_tool_result_max_chars=4000,
        assistant_mcp_enabled=False,
        assistant_mcp_servers=[],
        assistant_mcp_max_tools=5,
        assistant_subagent_enabled=True,
        assistant_run_event_limit=200,
        llm_model="fake-model",
    )
    fake = _FakeAgentClient(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "delegate_1",
                        "type": "function",
                        "function": {
                            "name": "delegate_law_research",
                            "arguments": '{"query":"个人信息保护法第十七条"}',
                        },
                    }
                ],
            },
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "sub_call",
                        "type": "function",
                        "function": {
                            "name": "search_law_articles",
                            "arguments": '{"query":"个人信息保护法第十七条","limit":1}',
                        },
                    }
                ],
            },
            {"role": "assistant", "content": "子摘要：第十七条要求处理前告知。"},
            {"role": "assistant", "content": "主回复：详见子 agent 摘要。"},
        ]
    )
    monkeypatch.setattr(assistant_runtime, "get_settings", lambda: settings)
    monkeypatch.setattr(assistant_runtime, "build_llm_client", lambda: fake)
    payload = AssistantRunRequest(
        messages=[AssistantMessageIn(role="user", text="个人信息保护法第十七条怎么说")],
        session_id="s-sub-test",
    )
    principal = assistant_runtime.AgentPrincipal(
        tenant_id=TENANT_A,
        user_id="u",
        user_email="u@x",
        permissions=frozenset({"law:read"}),
    )
    events = [
        event
        async for event in assistant_runtime.stream_assistant_run(
            payload,
            principal,
            AuditContext(),
            context=assistant_runtime.RunContext(
                run_id="run-sub-test",
                session_id="s-sub-test",
                permission_profile="view",
                model_id="auto",
            ),
        )
    ]
    assert "delegate_law_research" in events[0]["tools"]
    tool_uses = [block for block in _blocks(events, "assistant") if block["type"] == "tool_use"]
    assert tool_uses[0]["name"] == "delegate_law_research"
    result = _blocks(events, "user")[0]
    assert result["is_error"] is False
    assert "子 agent" in result["content"]
    assert events[-1]["reply"]["body"] == "主回复：详见子 agent 摘要。"
    main_tools = {tool["function"]["name"] for tool in fake.calls[0]["tools"]}
    assert "delegate_law_research" in main_tools
    sub_tools = {tool["function"]["name"] for tool in fake.calls[1]["tools"]}
    assert sub_tools == {"search_law_articles"}


async def test_purge_sessions_removes_expired_only_and_audits(client, tokens):
    headers = auth_header(tokens["reviewer"])
    sid = f"sess-{uuid4().hex[:10]}"
    created = await client.post(
        RUNS, json={"text": "你好", "session_id": sid}, headers=headers
    )
    assert created.status_code == 200, created.text
    run_id = _events(created)[-1]["run_id"]
    async with get_session_factory()() as db:
        await db.execute(
            update(AssistantSession)
            .where(AssistantSession.id == sid)
            .values(updated_at=datetime.now(UTC) - timedelta(days=10))
        )
        await db.commit()
    async with get_session_factory()() as db:
        assert (
            await db.scalar(
                select(AssistantRunEvent).where(AssistantRunEvent.run_id == run_id)
            )
        ) is not None
        dry = await purge_sessions(db, days=1, dry_run=True)
        assert dry["deleted"] >= 1
        report = await purge_sessions(db, days=1)
        assert report["deleted"] >= 1
        assert (
            await db.scalar(select(AssistantSession).where(AssistantSession.id == sid))
        ) is None
        assert (
            await db.scalar(
                select(AssistantRun).where(AssistantRun.session_id == sid)
            )
        ) is None
        assert (
            await db.scalar(
                select(AssistantRunEvent).where(AssistantRunEvent.run_id == run_id)
            )
        ) is None
        audit = await db.scalar(
            select(AuditLog).where(
                AuditLog.tenant_id == TENANT_A,
                AuditLog.event == "assistant_sessions_purged",
            )
        )
        assert audit is not None


async def test_cancel_orphan_running_run_marks_cancelled(client, tokens):
    headers = auth_header(tokens["reviewer"])
    sid = f"sess-{uuid4().hex[:10]}"
    try:
        first = await client.post(
            RUNS, json={"text": "你好", "session_id": sid}, headers=headers
        )
        assert first.status_code == 200, first.text
        me = (await client.get("/api/v1/auth/me", headers=headers)).json()["data"]
        run_id = f"run_{uuid4().hex[:12]}"
        async with get_session_factory()() as db:
            db.add(
                AssistantRun(
                    id=run_id,
                    session_id=sid,
                    tenant_id=TENANT_A,
                    user_id=me["id"],
                    status="running",
                    permission_profile="view",
                    user_text="尚未完成的运行",
                    trace=[],
                    created_at=datetime.now(UTC),
                )
            )
            await db.commit()
        cancelled = await client.post(
            f"/api/v1/assistant/runs/{run_id}/cancel", headers=headers
        )
        assert cancelled.status_code == 200, cancelled.text
        assert cancelled.json()["data"] == {"cancelled": True, "status": "cancelled"}
        detail = (
            await client.get(f"/api/v1/assistant/runs/{run_id}", headers=headers)
        ).json()["data"]
        assert detail["status"] == "cancelled"
        assert detail["error"] == "本次运行已取消。"
        again = await client.post(
            f"/api/v1/assistant/runs/{run_id}/cancel", headers=headers
        )
        assert again.json()["data"] == {"cancelled": False, "status": "cancelled"}
        session_detail = (
            await client.get(f"/api/v1/assistant/sessions/{sid}", headers=headers)
        ).json()["data"]
        assert session_detail["messages"][-1]["error"] == "本次运行已取消。"
    finally:
        await client.delete(f"/api/v1/assistant/sessions/{sid}", headers=headers)


def test_mcp_connector_options_do_not_claim_unconfigured_servers():
    settings = SimpleNamespace(
        assistant_mcp_enabled=True,
        assistant_llm_enabled=False,
        llm_enabled=False,
        llm_api_key="",
        llm_model="test-model",
        assistant_mcp_servers=[
            {
                "id": "pkulaw",
                "url": "https://mcp.example.test/mcp",
                "permission": "law:read",
                "enabled": True,
            }
        ],
    )
    options = mcp_connector_options(settings)
    by_id = {item["id"]: item for item in options}
    assert by_id["pkulaw"]["configured"] is True and by_id["pkulaw"]["available"] is True
    assert by_id["qcc"]["configured"] is False and by_id["qcc"]["available"] is False
    assert options_payload(settings)["mcp_connectors"] == options
