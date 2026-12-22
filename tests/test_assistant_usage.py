"""对话助手（CR-375）：每分钟限流、每日 token 配额与用量账本。"""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from conftest import TENANT_A, auth_header
from sqlalchemy import delete, select

from idca.domains.assistant import ratelimit
from idca.domains.assistant import runtime as assistant_runtime
from idca.domains.assistant.usage import record_usage, usage_snapshot
from idca.platform.db import get_session_factory
from idca.platform.errors import RateLimitExceededError
from idca.platform.models import AssistantUsageDaily

RUNS = "/api/v1/assistant/runs"


@pytest.fixture(autouse=True)
def _fast_runtime(monkeypatch):
    monkeypatch.setattr(assistant_runtime, "_PHASE_PAUSE_SECONDS", 0.0)
    monkeypatch.setattr(assistant_runtime, "_CHUNK_PAUSE_SECONDS", 0.0)
    ratelimit.reset_windows()
    yield
    ratelimit.reset_windows()


def test_rate_limit_sliding_window():
    ratelimit.check_user_rate_limit("u-rate", 2, now=100.0)
    ratelimit.check_user_rate_limit("u-rate", 2, now=101.0)
    with pytest.raises(RateLimitExceededError) as excinfo:
        ratelimit.check_user_rate_limit("u-rate", 2, now=102.0)
    assert excinfo.value.retry_after == 60
    # 计数器关闭（<= 0）时不限制
    for _ in range(10):
        ratelimit.check_user_rate_limit("u-off", 0, now=102.0)
    # 窗口滚出后可再次放行
    ratelimit.check_user_rate_limit("u-rate", 2, now=162.0)


async def test_run_endpoint_rate_limit_returns_429_with_retry_after(
    client, tokens, monkeypatch
):
    from idca.api.routers import assistant as assistant_router

    monkeypatch.setattr(
        assistant_router,
        "get_settings",
        lambda: SimpleNamespace(
            assistant_rate_limit_per_minute=1, assistant_daily_token_quota=0
        ),
    )
    headers = auth_header(tokens["reviewer"])
    sid = f"sess-{uuid4().hex[:10]}"
    try:
        first = await client.post(
            RUNS, json={"text": "你好", "session_id": sid}, headers=headers
        )
        assert first.status_code == 200, first.text
        second = await client.post(
            RUNS, json={"text": "再来一条", "session_id": sid}, headers=headers
        )
        assert second.status_code == 429, second.text
        assert second.headers.get("retry-after") == "60"
        assert "频繁" in second.json()["message"]
    finally:
        await client.delete(f"/api/v1/assistant/sessions/{sid}", headers=headers)


async def test_daily_token_quota_blocks_run_and_usage_endpoint_reports(
    client, tokens, monkeypatch
):
    from idca.api.routers import assistant as assistant_router

    headers = auth_header(tokens["reviewer"])
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()["data"]
    async with get_session_factory()() as db:
        await record_usage(
            db,
            tenant_id=TENANT_A,
            user_id=me["id"],
            usage={"prompt_tokens": 80, "completion_tokens": 20, "total_tokens": 100},
            runs=1,
        )
    monkeypatch.setattr(
        assistant_router,
        "get_settings",
        lambda: SimpleNamespace(
            assistant_rate_limit_per_minute=0, assistant_daily_token_quota=100
        ),
    )
    sid = f"sess-{uuid4().hex[:10]}"
    try:
        blocked = await client.post(
            RUNS, json={"text": "配额测试", "session_id": sid}, headers=headers
        )
        assert blocked.status_code == 429, blocked.text
        assert "token 配额" in blocked.json()["message"]
        assert int(blocked.headers.get("retry-after", "0")) >= 1
        usage = await client.get("/api/v1/assistant/usage", headers=headers)
        assert usage.status_code == 200
        data = usage.json()["data"]
        assert data["quota_tokens"] == 100
        assert data["total_tokens"] >= 100
        assert data["remaining_tokens"] == 0
        assert data["rate_limit_per_minute"] == 0
    finally:
        async with get_session_factory()() as db:
            await db.execute(
                delete(AssistantUsageDaily).where(
                    AssistantUsageDaily.user_id == me["id"],
                    AssistantUsageDaily.tenant_id == TENANT_A,
                )
            )
            await db.commit()
        await client.delete(f"/api/v1/assistant/sessions/{sid}", headers=headers)


async def test_model_run_records_usage_and_endpoint_accumulates(
    client, tokens, monkeypatch
):
    class _FakeUsageClient:
        model = "fake-usage-model"

        def __init__(self) -> None:
            self.last_usage = None

        async def complete_chat(self, messages, *, tools=None):
            self.last_usage = {
                "prompt_tokens": 11,
                "completion_tokens": 5,
                "total_tokens": 16,
            }
            return {"role": "assistant", "content": "usage 测试回复"}

    settings = SimpleNamespace(
        assistant_llm_enabled=True,
        assistant_llm_stream_enabled=False,
        assistant_max_turns=3,
        assistant_max_tool_calls=8,
        assistant_tool_result_max_chars=4000,
        assistant_mcp_enabled=False,
        assistant_mcp_servers=[],
        assistant_mcp_max_tools=5,
        assistant_subagent_enabled=False,
        assistant_run_event_limit=200,
        llm_model="fake-usage-model",
    )
    monkeypatch.setattr(assistant_runtime, "get_settings", lambda: settings)
    monkeypatch.setattr(assistant_runtime, "build_llm_client", lambda: _FakeUsageClient())
    headers = auth_header(tokens["admin"])
    before = (
        await client.get("/api/v1/assistant/usage", headers=headers)
    ).json()["data"]
    sid = f"sess-{uuid4().hex[:10]}"
    try:
        response = await client.post(
            RUNS, json={"text": "usage 测试", "session_id": sid}, headers=headers
        )
        assert response.status_code == 200, response.text
        events = [
            line for line in response.text.splitlines() if line.startswith("data:")
        ]
        assert events and '"usage"' in events[-1]
        after = (
            await client.get("/api/v1/assistant/usage", headers=headers)
        ).json()["data"]
        assert after["total_tokens"] == before["total_tokens"] + 16
        assert after["prompt_tokens"] == before["prompt_tokens"] + 11
        assert after["completion_tokens"] == before["completion_tokens"] + 5
        assert after["runs"] == before["runs"] + 1
        # 存储的 run 也带 usage
        detail = (
            await client.get(f"/api/v1/assistant/sessions/{sid}", headers=headers)
        ).json()["data"]
        assert detail["messages"][-1]["usage"]["total_tokens"] == 16
    finally:
        await client.delete(f"/api/v1/assistant/sessions/{sid}", headers=headers)


async def test_usage_ledger_accumulates_and_normalizes_total(client):
    tenant = f"usage-{uuid4().hex[:10]}"
    user = f"u-{uuid4().hex[:10]}"
    async with get_session_factory()() as db:
        await record_usage(
            db,
            tenant_id=tenant,
            user_id=user,
            usage={"prompt_tokens": 7, "completion_tokens": 3},
            runs=1,
            tool_calls=2,
        )
        await record_usage(
            db,
            tenant_id=tenant,
            user_id=user,
            usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            runs=1,
            compressions=1,
        )
        snapshot = await usage_snapshot(
            db, tenant_id=tenant, user_id=user, quota=100
        )
        assert snapshot["prompt_tokens"] == 8
        assert snapshot["completion_tokens"] == 4
        assert snapshot["total_tokens"] == 12  # 7+3（缺 total 时补）+2
        assert snapshot["runs"] == 2
        assert snapshot["tool_calls"] == 2
        assert snapshot["compressions"] == 1
        assert snapshot["remaining_tokens"] == 88
        row = await db.scalar(
            select(AssistantUsageDaily).where(
                AssistantUsageDaily.tenant_id == tenant,
                AssistantUsageDaily.user_id == user,
            )
        )
        assert row is not None and row.total_tokens == 12
        await db.delete(row)
        await db.commit()
