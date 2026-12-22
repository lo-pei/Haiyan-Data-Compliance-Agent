"""对话助手（CR-373）：服务端上下文压缩。"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import TENANT_A, auth_header
from sqlalchemy import select

from idca.domains.assistant.compaction import compress_session
from idca.domains.assistant.sessions import load_history_messages
from idca.platform.db import get_session_factory
from idca.platform.models import AssistantRun, AssistantSession, AuditLog

RUNS = "/api/v1/assistant/runs"


@pytest.fixture(autouse=True)
def _fast_runtime(monkeypatch):
    from idca.domains.assistant import runtime as assistant_runtime

    monkeypatch.setattr(assistant_runtime, "_PHASE_PAUSE_SECONDS", 0.0)
    monkeypatch.setattr(assistant_runtime, "_CHUNK_PAUSE_SECONDS", 0.0)


async def _send(client, headers, sid: str, text: str):
    response = await client.post(
        RUNS, json={"text": text, "session_id": sid}, headers=headers
    )
    assert response.status_code == 200, response.text
    return response


async def test_server_side_compression_keeps_recent_and_audits(client, tokens):
    headers = auth_header(tokens["reviewer"])
    sid = f"sess-{uuid4().hex[:10]}"
    try:
        for index in range(4):
            await _send(client, headers, sid, f"压缩测试旧消息{index}")

        compressed = await client.post(
            f"/api/v1/assistant/sessions/{sid}/compress",
            json={"keep_last": 2},
            headers=headers,
        )
        assert compressed.status_code == 200, compressed.text
        data = compressed.json()["data"]
        assert data["compressed"] is True
        assert data["summarized_runs"] == 2
        assert data["kept_runs"] == 2
        assert data["method"] == "deterministic"
        assert data["summary"]
        session = data["session"]
        assert session["history_summary"] == data["summary"]
        assert session["messages"][0]["reply"]["title"] == "上下文已压缩"
        assert len(session["messages"]) == 5  # 摘要 1 + 保留 2 轮 × 2

        async with get_session_factory()() as db:
            rows = list(
                await db.scalars(
                    select(AssistantRun)
                    .where(AssistantRun.session_id == sid)
                    .order_by(AssistantRun.created_at.asc())
                )
            )
            assert len(rows) == 4
            assert [run.compacted for run in rows] == [True, True, False, False]
            summary = await db.scalar(
                select(AssistantSession.history_summary).where(
                    AssistantSession.id == sid
                )
            )
            assert summary and "对话的压缩摘要" in summary
            # 进入模型的历史：摘要 + 最近两轮 + 新用户消息
            history = await load_history_messages(
                db, session_id=sid, new_text="新问题"
            )
            assert history[0].role == "assistant"
            assert "压缩摘要" in history[0].text
            assert len(history) == 6  # 摘要 + 保留 2 轮 × 2 + 新问题
            # 被压缩的旧轮次不再以独立 user 消息进入上下文（只存在于摘要文本里）
            user_texts = [item.text for item in history if item.role == "user"]
            assert "压缩测试旧消息0" not in user_texts
            assert "压缩测试旧消息1" not in user_texts
            assert "压缩测试旧消息2" in user_texts
            assert "压缩测试旧消息3" in user_texts
            assert history[-1].text == "新问题"
            audits = list(
                await db.scalars(
                    select(AuditLog).where(
                        AuditLog.tenant_id == TENANT_A,
                        AuditLog.event == "assistant_session_compressed",
                    )
                )
            )
            detail = next(
                (row.detail for row in audits if row.detail.get("session_id") == sid),
                None,
            )
            assert detail is not None
            assert detail["summarized_runs"] == 2
            assert detail["summary_chars"] > 0
            assert "summary" not in detail

        # 再次压缩（活跃轮次只有 2）不产生新摘要
        noop = await client.post(
            f"/api/v1/assistant/sessions/{sid}/compress",
            json={"keep_last": 2},
            headers=headers,
        )
        assert noop.status_code == 200
        assert noop.json()["data"]["compressed"] is False

        # 压缩后继续对话：历史含摘要，且保留轮次正常累积
        await _send(client, headers, sid, "压缩后的新问题")
        detail_after = (
            await client.get(f"/api/v1/assistant/sessions/{sid}", headers=headers)
        ).json()["data"]
        assert detail_after["messages"][0]["reply"]["title"] == "上下文已压缩"
        assert detail_after["messages"][-2]["text"] == "压缩后的新问题"
    finally:
        await client.delete(f"/api/v1/assistant/sessions/{sid}", headers=headers)


async def test_compression_conflicts_with_active_run(client, tokens):
    headers = auth_header(tokens["reviewer"])
    sid = f"sess-{uuid4().hex[:10]}"
    try:
        for index in range(3):
            await _send(client, headers, sid, f"冲突测试{index}")
        async with get_session_factory()() as db:
            row = await db.scalar(
                select(AssistantSession).where(AssistantSession.id == sid)
            )
            assert row is not None
            row.active_run_id = "run_busy"
            row.active_run_expires_at = datetime.now(UTC) + timedelta(minutes=5)
            await db.commit()
        response = await client.post(
            f"/api/v1/assistant/sessions/{sid}/compress",
            json={"keep_last": 2},
            headers=headers,
        )
        assert response.status_code == 409
        assert "运行中" in response.json()["message"]
    finally:
        async with get_session_factory()() as db:
            row = await db.scalar(
                select(AssistantSession).where(AssistantSession.id == sid)
            )
            if row is not None:
                row.active_run_id = None
                row.active_run_expires_at = None
                await db.commit()
        await client.delete(f"/api/v1/assistant/sessions/{sid}", headers=headers)


async def test_compression_uses_model_summary_when_available(client, tokens):
    headers = auth_header(tokens["reviewer"])
    sid = f"sess-{uuid4().hex[:10]}"
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()["data"]

    class _FakeSummaryClient:
        model = "fake-summary-model"

        def __init__(self) -> None:
            self.last_usage = None

        async def complete_chat(self, messages, *, tools=None):
            self.last_usage = {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "total_tokens": 120,
            }
            return {"role": "assistant", "content": "模型摘要：保留关键结论与待办。"}

    try:
        for index in range(3):
            await _send(client, headers, sid, f"模型压缩测试{index}")
        fake = _FakeSummaryClient()
        async with get_session_factory()() as db:
            result = await compress_session(
                db,
                tenant_id=TENANT_A,
                user_id=me["id"],
                session_id=sid,
                keep_last=2,
                client=fake,
            )
            assert result.compressed is True
            assert result.method == "llm"
            assert result.summary == "模型摘要：保留关键结论与待办。"
            assert result.usage is not None and result.usage["total_tokens"] == 120
            row = await db.scalar(
                select(AssistantSession).where(AssistantSession.id == sid)
            )
            assert row is not None
            assert row.history_summary == "模型摘要：保留关键结论与待办。"
    finally:
        await client.delete(f"/api/v1/assistant/sessions/{sid}", headers=headers)
