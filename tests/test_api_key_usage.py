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