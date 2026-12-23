"""对话助手（CR-371）：真流式 + usage、会话运行锁、启动回收。"""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from conftest import TENANT_A, auth_header
from sqlalchemy import select

from idca.domains.assistant import runtime as assistant_runtime
from idca.domains.assistant.contracts import AssistantMessageIn, AssistantRunRequest
from idca.domains.assistant.sessions import recover_stale_assistant_runs
from idca.llm import OpenAICompatClient
from idca.platform.audit import AuditContext
from idca.platform.db import get_session_factory
from idca.platform.models import AssistantRun, AssistantSession

RUNS = "/api/v1/assistant/runs"


@pytest.fixture(autouse=True)
def _fast_runtime(monkeypatch):
    monkeypatch.setattr(assistant_runtime, "_PHASE_PAUSE_SECONDS", 0.0)
    monkeypatch.setattr(assistant_runtime, "_CHUNK_PAUSE_SECONDS", 0.0)


def _events(response) -> list[dict]:
    return [
        json.loads(line[5:].strip())
        for line in response.text.splitlines()
        if line.startswith("data:")
    ]


def _streaming_response(chunks: list[dict]) -> httpx.Response:
    body = "".join(
        f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n" for chunk in chunks
    ) + "data: [DONE]\n\n"
    return httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        content=body.encode("utf-8"),
    )


async def test_openai_stream_chat_parses_text_tool_calls_and_usage():
    captured: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        captured.append(payload)
        assert payload["stream"] is True
        assert payload["stream_options"] == {"include_usage": True}
        return _streaming_response(
            [
                {"choices": [{"delta": {"content": "你"}}]},
                {"choices": [{"delta": {"content": "好"}}]},
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "workspace_overview",
                                            "arguments": "{",
                                        },
                                    }
                                ]
                            }
                        }
                    ]
                },
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {"index": 0, "function": {"arguments": "}"}}
                                ]
                            },
                            "finish_reason": "tool_calls",
                        }
                    ]
                },
                {
                    "choices": [],
                    "usage": {
                        "prompt_tokens": 12,
                        "completion_tokens": 4,
                        "total_tokens": 16,
                    },
                },
            ]
        )

    client = OpenAICompatClient(
        "https://llm.example.test/v1",
        "test-key",
        "test-model",
        transport=httpx.MockTransport(handler),
    )
    events = [
        event
        async for event in client.stream_chat([{"role": "user", "content": "hi"}])
    ]
    assert "".join(e["text"] for e in events if e["type"] == "text") == "你好"
    done = events[-1]
    assert done["type"] == "done"
    message = done["message"]
    assert message["content"] == "你好"
    assert message["tool_calls"][0]["id"] == "call_1"
    assert message["tool_calls"][0]["function"]["name"] == "workspace_overview"
    assert message["tool_calls"][0]["function"]["arguments"] == "{}"
    assert client.last_usage is not None
    assert client.last_usage["total_tokens"] == 16
    assert captured and captured[0]["model"] == "test-model"


async def test_openai_stream_chat_falls_back_to_json_response():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json={
                "choices": [
                    {"message": {"role": "assistant", "content": "非流式响应"}}
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
            },
        )

    client = OpenAICompatClient(
        "https://llm.example.test/v1",
        "k",
        "m",
        transport=httpx.MockTransport(handler),
    )
    events = [event async for event in client.stream_chat([{"role": "user", "content": "x"}])]
    assert len(events) == 1
    assert events[0]["type"] == "done"
    assert events[0]["message"]["content"] == "非流式响应"
    assert client.last_usage["total_tokens"] == 3


class _StreamingFakeClient:
    model = "stream-model"
    supports_streaming = True

    def __init__(self, turns: list[dict]) -> None:
        self.turns = list(turns)
        self.last_usage: dict | None = None
        self.complete_called = 0
        self.stream_calls = 0

    async def stream_chat(self, messages, *, tools=None, cancel_event=None):
        self.stream_calls += 1
        turn = self.turns.pop(0)
        self.last_usage = turn["usage"]
        for index, text in enumerate(turn["deltas"]):
            if index == 0 and cancel_event is not None and cancel_event.is_set():
                raise RuntimeError("cancel should have been checked")
            yield {"type": "text", "text": text}
        yield {
            "type": "done",
            "message": turn["message"],
            "usage": turn["usage"],
        }

    async def complete_chat(self, messages, *, tools=None):
        self.complete_called += 1
        raise AssertionError("流式可用时不应调用 complete_chat")


async def test_runtime_streams_deltas_and_aggregates_usage(client, monkeypatch):
    fake = _StreamingFakeClient(
        [
            {
                "deltas": ["先查一下"],
                "message": {
                    "role": "assistant",
                    "content": "先查一下",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "workspace_overview", "arguments": "{}"},
                        }
                    ],
                },
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            },
            {
                "deltas": ["结果", "是 0 份文档。"],
                "message": {"role": "assistant", "content": "结果是 0 份文档。"},
                "usage": {"prompt_tokens": 20, "completion_tokens": 3, "total_tokens": 23},
            },
        ]
    )
    settings = SimpleNamespace(
        assistant_llm_enabled=True,
        assistant_llm_stream_enabled=True,
        assistant_max_turns=3,
        assistant_max_tool_calls=8,
        assistant_tool_result_max_chars=4000,
        assistant_mcp_enabled=False,
        assistant_mcp_servers=[],
        assistant_mcp_max_tools=5,
        assistant_subagent_enabled=False,
        assistant_run_event_limit=200,
        llm_model="stream-model",
    )
    monkeypatch.setattr(assistant_runtime, "get_settings", lambda: settings)
    monkeypatch.setattr(assistant_runtime, "build_llm_client", lambda: fake)
    payload = AssistantRunRequest(
        messages=[AssistantMessageIn(role="user", text="看看当前合规进展")],
        session_id="s-stream-test",
    )
    principal = assistant_runtime.AgentPrincipal(
        tenant_id=TENANT_A,
        user_id="u",
        user_email="u@x",
        permissions=frozenset({"review:read"}),
    )
    events = [
        event
        async for event in assistant_runtime.stream_assistant_run(
            payload,
            principal,
            AuditContext(),
            context=assistant_runtime.RunContext(
                run_id="run-stream-test",
                session_id="s-stream-test",
                permission_profile="view",
                model_id="auto",
            ),
        )
    ]
    deltas = [
        event["event"]["delta"]["text"]
        for event in events
        if event.get("type") == "stream_event"
    ]
    assert "".join(deltas) == "先查一下结果是 0 份文档。"
    tool_uses = [
        block
        for event in events
        if event.get("type") == "assistant"
        for block in event["message"]["content"]
        if block["type"] == "tool_use"
    ]
    assert tool_uses and tool_uses[0]["name"] == "workspace_overview"
    result = events[-1]
    assert result["type"] == "result"
    assert result["reply"]["body"] == "结果是 0 份文档。"
    assert result["usage"] == {
        "prompt_tokens": 30,
        "completion_tokens": 5,
        "total_tokens": 35,
        "calls": 2,
    }
    assert fake.complete_called == 0
    assert fake.stream_calls == 2


async def test_session_run_lock_returns_409_and_expired_lock_can_be_taken(client, tokens):
    headers = auth_header(tokens["reviewer"])
    sid = f"sess-{uuid4().hex[:10]}"
    try:
        first = await client.post(
            RUNS, json={"text": "你好", "session_id": sid}, headers=headers
        )
        assert first.status_code == 200, first.text
        async with get_session_factory()() as db:
            row = await db.scalar(
                select(AssistantSession).where(AssistantSession.id == sid)
            )
            assert row is not None and row.active_run_id is None
            row.active_run_id = "run_other_active"
            row.active_run_expires_at = datetime.now(UTC) + timedelta(seconds=600)
            await db.commit()
        conflict = await client.post(
            RUNS, json={"text": "再来一条", "session_id": sid}, headers=headers
        )
        assert conflict.status_code == 409, conflict.text
        assert "已有运行中" in conflict.json()["message"]

        async with get_session_factory()() as db:
            row = await db.scalar(
                select(AssistantSession).where(AssistantSession.id == sid)
            )
            assert row is not None
            row.active_run_expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await db.commit()
        second = await client.post(
            RUNS, json={"text": "再来一条", "session_id": sid}, headers=headers
        )
        assert second.status_code == 200, second.text
        async with get_session_factory()() as db:
            row = await db.scalar(
                select(AssistantSession).where(AssistantSession.id == sid)
            )
            assert row is not None and row.active_run_id is None
        # 新会话选项带来 context_window_tokens（前端上下文环用）
        options = await client.get("/api/v1/assistant/options", headers=headers)
        assert options.json()["data"]["context_window_tokens"] == 1_000_000
    finally:
        await client.delete(f"/api/v1/assistant/sessions/{sid}", headers=headers)


async def test_recover_stale_runs_only_expired_locks(client):
    tenant = f"assist-{uuid4().hex[:10]}"
    now = datetime.now(UTC)
    async with get_session_factory()() as db:
        expired = AssistantSession(
            id=f"sess-{uuid4().hex[:10]}",
            tenant_id=tenant,
            user_id="u",
            title="expired",
            active_run_id="run_expired",
            active_run_expires_at=now - timedelta(seconds=1),
            created_at=now,
            updated_at=now,
        )
        valid = AssistantSession(
            id=f"sess-{uuid4().hex[:10]}",
            tenant_id=tenant,
            user_id="u",
            title="valid",
            active_run_id="run_valid",
            active_run_expires_at=now + timedelta(seconds=600),
            created_at=now,
            updated_at=now,
        )
        db.add_all([expired, valid])
        db.add_all(
            [
                AssistantRun(
                    id="run_expired",
                    session_id=expired.id,
                    tenant_id=tenant,
                    user_id="u",
                    status="running",
                    permission_profile="view",
                    user_text="x",
                    trace=[],
                    created_at=now,
                ),
                AssistantRun(
                    id="run_valid",
                    session_id=valid.id,
                    tenant_id=tenant,
                    user_id="u",
                    status="running",
                    permission_profile="view",
                    user_text="x",
                    trace=[],
                    created_at=now,
                ),
            ]
        )
        await db.commit()
        recovered = await recover_stale_assistant_runs(db, now=now)
        assert recovered >= 1
        expired_run = await db.get(AssistantRun, "run_expired")
        valid_run = await db.get(AssistantRun, "run_valid")
        assert expired_run is not None and expired_run.status == "failed"
        assert expired_run.error_message and "中断" in expired_run.error_message
        assert valid_run is not None and valid_run.status == "running"
        expired_session = await db.get(AssistantSession, expired.id)
        valid_session = await db.get(AssistantSession, valid.id)
        assert expired_session is not None and expired_session.active_run_id is None
        assert valid_session is not None and valid_session.active_run_id == "run_valid"
        # 清理：删除本测试自己的会话（valid 仍在 running，直接删行）
        await db.delete(expired_run)
        await db.delete(valid_run)
        await db.delete(expired_session)
        await db.delete(valid_session)
        await db.commit()
