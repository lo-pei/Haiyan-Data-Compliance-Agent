"""API Key 列表的当日用量可见性，及 api_key_usage 表的留存清理。"""

from datetime import UTC, datetime, timedelta

import pytest
from conftest import TENANT_A, TENANT_B, auth_header
from sqlalchemy import func, select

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
        tenant_id=tenant_id, name="用量测试", **kwargs
    )
    return key, raw


async def _list_keys(client, token: str) -> dict[str, dict]:
    response = await client.get("/api/v1/api-keys", headers=auth_header(token))
    assert response.status_code == 200, response.text
    return {row["id"]: row for row in response.json()["data"]}


async def test_list_shows_today_usage_and_effective_limit(
    client, tokens, session, monkeypatch
):
    settings = get_settings()
    monkeypatch.setattr(settings, "open_api_rate_limit_qps", 0)
    monkeypatch.setattr(settings, "open_api_daily_quota", 1234)
    inherited, raw = await _make_key(session)
    overridden, _ = await _make_key(session, daily_quota=7)
    disabled, _ = await _make_key(session, daily_quota=0)

    for _ in range(2):
        response = await client.get(OPEN_STATS, headers={"X-API-Key": raw})
        assert response.status_code == 200, response.text

    rows = await _list_keys(client, tokens["admin"])
    # 无覆盖的 Key 回落到全局生效值 1234；覆盖 7 生效；覆盖 0 表示不限制
    assert rows[inherited.id]["usage_today"] == 2
    assert rows[inherited.id]["daily_limit"] == 1234
    assert rows[overridden.id]["usage_today"] == 0
    assert rows[overridden.id]["daily_limit"] == 7
    assert rows[disabled.id]["daily_limit"] == 0


async def test_list_scoped_to_tenant_and_keeps_revoked_usage(
    client, tokens, session, monkeypatch
):
    monkeypatch.setattr(get_settings(), "open_api_rate_limit_qps", 0)
    other_tenant, other_raw = await _make_key(session, tenant_id=TENANT_B)
    response = await client.get(OPEN_STATS, headers={"X-API-Key": other_raw})
    assert response.status_code == 200, response.text

    own, own_raw = await _make_key(session)
    response = await client.get(OPEN_STATS, headers={"X-API-Key": own_raw})
    assert response.status_code == 200, response.text
    revoke = await client.post(
        f"/api/v1/api-keys/{own.id}/revoke", headers=auth_header(tokens["admin"])
    )
    assert revoke.status_code == 200, revoke.text

    rows = await _list_keys(client, tokens["admin"])
    # 他租户的 Key 与其用量不出现在本租户列表里
    assert other_tenant.id not in rows
    # 吊销后仍保留在列表，且当日用量可追溯
    assert rows[own.id]["usage_today"] == 1
    assert rows[own.id]["revoked_at"]


async def test_usage_history_zero_fills_window(client, tokens, session):
    key, _ = await _make_key(session)
    today = datetime.now(UTC).date()
    entries = {
        today.isoformat(): 5,
        (today - timedelta(days=1)).isoformat(): 3,
        (today - timedelta(days=10)).isoformat(): 2,
        (today - timedelta(days=40)).isoformat(): 9,
    }
    for day, count in entries.items():
        session.add(ApiKeyUsage(key_id=key.id, day=day, count=count))
    await session.commit()

    response = await client.get(
        f"/api/v1/api-keys/{key.id}/usage-history",
        params={"days": 7},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    points = response.json()["data"]
    # 窗口内逐日连续、升序，今日在末尾；窗口外的 10 天前与 40 天前不计入
    assert len(points) == 7
    days = [point["day"] for point in points]
    assert days == sorted(days)
    assert days[-1] == today.isoformat()
    by_day = {point["day"]: point["count"] for point in points}
    assert by_day[today.isoformat()] == 5
    assert by_day[(today - timedelta(days=1)).isoformat()] == 3
    assert sum(by_day.values()) == 8

    # days=1 只回今日；越界（>90）与 0 均为 422
    one = await client.get(
        f"/api/v1/api-keys/{key.id}/usage-history",
        params={"days": 1},
        headers=auth_header(tokens["admin"]),
    )
    assert [point["count"] for point in one.json()["data"]] == [5]
    for invalid in (0, 91):
        bad = await client.get(
            f"/api/v1/api-keys/{key.id}/usage-history",
            params={"days": invalid},
            headers=auth_header(tokens["admin"]),
        )
        assert bad.status_code == 422


async def test_usage_history_tenant_isolation_and_permission(client, tokens, session):
    other, _ = await _make_key(session, tenant_id=TENANT_B)
    # 无 apikey:manage 的账号不可读
    denied = await client.get(
        f"/api/v1/api-keys/{other.id}/usage-history",
        headers=auth_header(tokens["reviewer"]),
    )
    assert denied.status_code == 403
    # 跨租户与不存在的 Key 一律 404，不泄露存在性
    cross = await client.get(
        f"/api/v1/api-keys/{other.id}/usage-history",
        headers=auth_header(tokens["admin"]),
    )
    assert cross.status_code == 404
    missing = await client.get(
        "/api/v1/api-keys/not-exist/usage-history",
        headers=auth_header(tokens["admin"]),
    )
    assert missing.status_code == 404


async def test_purge_removes_only_expired_usage_rows(session):
    today = ratelimit.utc_day()
    old_day = (datetime.now(UTC) - timedelta(days=40)).date().isoformat()
    older_day = (datetime.now(UTC) - timedelta(days=31)).date().isoformat()
    for key_id, day in [
        ("usage-old-1", old_day),
        ("usage-old-2", older_day),
        ("usage-new-1", today),
    ]:
        session.add(ApiKeyUsage(key_id=key_id, day=day, count=3))
    await session.commit()

    async def _count_all() -> int:
        return int(
            await session.scalar(
                select(func.count())
                .select_from(ApiKeyUsage)
                .where(ApiKeyUsage.key_id.like("usage-%"))
            )
            or 0
        )

    assert await ratelimit.purge_usage(session, days=30, dry_run=True) >= 2
    assert await _count_all() == 3  # 预演不删除

    assert await ratelimit.purge_usage(session, days=30) >= 2
    survivors = await session.scalars(
        select(ApiKeyUsage).where(ApiKeyUsage.key_id.like("usage-%"))
    )
    assert {row.key_id for row in survivors} == {"usage-new-1"}
    # days<=0 视为长期保留，不清理
    assert await ratelimit.purge_usage(session, days=0) == 0