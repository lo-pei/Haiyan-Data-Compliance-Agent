"""开放接口按 Key 限流：QPS 滑动窗口、每日配额、429 语义与限流配置接口。"""

import pytest
from conftest import TENANT_A, auth_header
from sqlalchemy import select

from idca.domains.open_api import ratelimit
from idca.domains.open_api.service import ApiKeyService
from idca.platform.config import get_settings
from idca.platform.models import ApiKeyUsage

OPEN_STATS = "/open/v1/stats"


@pytest.fixture(autouse=True)
def _fresh_qps_windows():
    ratelimit.reset_qps_windows()
    yield
    ratelimit.reset_qps_windows()


async def _make_key(session, tenant_id: str = TENANT_A, **kwargs):
    key, raw = await ApiKeyService(session).create(
        tenant_id=tenant_id, name="限流测试", **kwargs
    )
    return key, raw


def test_qps_window_slides_and_recovers():
    ratelimit.reset_qps_windows()
    assert ratelimit.consume_qps("k1", 2, now=0.0) == (True, 1)
    assert ratelimit.consume_qps("k1", 2, now=0.5) == (True, 0)
    assert ratelimit.consume_qps("k1", 2, now=0.9) == (False, 0)
    # 窗口滑过 0.0 与 0.5：1.6 时两条时间戳都已过期，重新放行
    assert ratelimit.consume_qps("k1", 2, now=1.6) == (True, 1)
    # 不同 Key 互相独立；limit=0 关闭
    assert ratelimit.consume_qps("k2", 2, now=1.6) == (True, 1)
    assert ratelimit.consume_qps("k3", 0) == (True, 0)


async def test_qps_limit_returns_429_with_headers(client, session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "open_api_rate_limit_qps", 2)
    monkeypatch.setattr(settings, "open_api_daily_quota", 0)
    _, raw = await _make_key(session)
    headers = {"X-API-Key": raw}

    first = await client.get(OPEN_STATS, headers=headers)
    assert first.status_code == 200, first.text
    assert first.headers["X-RateLimit-Limit"] == "2"
    assert first.headers["X-RateLimit-Remaining"] == "1"
    # 每日配额关闭时不出现配额头
    assert "X-Quota-Limit" not in first.headers

    second = await client.get(OPEN_STATS, headers=headers)
    assert second.status_code == 200
    assert second.headers["X-RateLimit-Remaining"] == "0"

    third = await client.get(OPEN_STATS, headers=headers)
    assert third.status_code == 429
    body = third.json()
    assert body["code"] == 1010
    assert "过于频繁" in body["message"]
    assert body["trace_id"]
    assert third.headers["Retry-After"] == "1"


async def test_daily_quota_enforced_and_persisted(client, session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "open_api_rate_limit_qps", 0)
    monkeypatch.setattr(settings, "open_api_daily_quota", 2)
    key, raw = await _make_key(session)
    headers = {"X-API-Key": raw}

    first = await client.get(OPEN_STATS, headers=headers)
    assert first.status_code == 200, first.text
    assert first.headers["X-Quota-Limit"] == "2"
    assert first.headers["X-Quota-Remaining"] == "1"
    # QPS 关闭时不出现速率头
    assert "X-RateLimit-Limit" not in first.headers

    second = await client.get(OPEN_STATS, headers=headers)
    assert second.status_code == 200
    assert second.headers["X-Quota-Remaining"] == "0"

    third = await client.get(OPEN_STATS, headers=headers)
    assert third.status_code == 429
    assert "配额" in third.json()["message"]
    retry_after = int(third.headers["Retry-After"])
    assert 1 <= retry_after <= 86401

    # 只有放行的两次落库；被拒的第三次不计入
    used = await session.scalar(
        select(ApiKeyUsage.count).where(
            ApiKeyUsage.key_id == key.id, ApiKeyUsage.day == ratelimit.utc_day()
        )
    )
    assert used == 2


async def test_key_level_override_beats_global_and_zero_disables(
    client, session, monkeypatch
):
    settings = get_settings()
    monkeypatch.setattr(settings, "open_api_rate_limit_qps", 1)
    monkeypatch.setattr(settings, "open_api_daily_quota", 1)

    _, strict_raw = await _make_key(session)  # 全局口径：1 QPS + 每日 1 次
    _, open_raw = await _make_key(session, rate_limit_qps=0, daily_quota=0)
    _, wide_raw = await _make_key(session, rate_limit_qps=2, daily_quota=5)

    # 全局口径：第二个请求即 429
    assert (
        await client.get(OPEN_STATS, headers={"X-API-Key": strict_raw})
    ).status_code == 200
    assert (
        await client.get(OPEN_STATS, headers={"X-API-Key": strict_raw})
    ).status_code == 429

    # 显式 0：两类限制都关闭，连打三次全放行且无限额头
    for _ in range(3):
        response = await client.get(OPEN_STATS, headers={"X-API-Key": open_raw})
        assert response.status_code == 200
        assert "X-RateLimit-Limit" not in response.headers
        assert "X-Quota-Limit" not in response.headers

    # 覆盖 2 QPS：前两个放行（若按全局 1 会拦第二个），第三个 429
    assert (
        await client.get(OPEN_STATS, headers={"X-API-Key": wide_raw})
    ).status_code == 200
    assert (
        await client.get(OPEN_STATS, headers={"X-API-Key": wide_raw})
    ).status_code == 200
    assert (
        await client.get(OPEN_STATS, headers={"X-API-Key": wide_raw})
    ).status_code == 429


async def test_limits_update_endpoint(client, tokens):
    created = (
        await client.post(
            "/api/v1/api-keys",
            json={"name": "限流配置", "rate_limit_qps": 3},
            headers=auth_header(tokens["admin"]),
        )
    ).json()["data"]
    assert created["rate_limit_qps"] == 3
    assert created["daily_quota"] is None

    updated = await client.post(
        f"/api/v1/api-keys/{created['id']}/limits",
        json={"daily_quota": 3},
        headers=auth_header(tokens["admin"]),
    )
    assert updated.status_code == 200, updated.text
    data = updated.json()["data"]
    assert data["daily_quota"] == 3
    # 只更新出现的字段：未传的 rate_limit_qps 保持原值
    assert data["rate_limit_qps"] == 3

    # 显式 null 回落全局配置
    cleared = await client.post(
        f"/api/v1/api-keys/{created['id']}/limits",
        json={"daily_quota": None, "rate_limit_qps": None},
        headers=auth_header(tokens["admin"]),
    )
    assert cleared.json()["data"]["daily_quota"] is None
    assert cleared.json()["data"]["rate_limit_qps"] is None

    empty = await client.post(
        f"/api/v1/api-keys/{created['id']}/limits",
        json={},
        headers=auth_header(tokens["admin"]),
    )
    assert empty.status_code == 400

    denied = await client.post(
        f"/api/v1/api-keys/{created['id']}/limits",
        json={"daily_quota": 1},
        headers=auth_header(tokens["reviewer"]),
    )
    assert denied.status_code == 403

    # 已吊销的 Key 不允许再调整限流
    await client.post(
        f"/api/v1/api-keys/{created['id']}/revoke", headers=auth_header(tokens["admin"])
    )
    revoked = await client.post(
        f"/api/v1/api-keys/{created['id']}/limits",
        json={"daily_quota": 1},
        headers=auth_header(tokens["admin"]),
    )
    assert revoked.status_code == 400