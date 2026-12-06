"""开放接口请求级审计：逐请求落库、查询接口、留存清理与开关。"""

from datetime import UTC, datetime, timedelta

from conftest import TENANT_A, TENANT_B, auth_header
from sqlalchemy import func, select

from idca.domains.open_api.request_log import purge_requests
from idca.domains.open_api.service import ApiKeyService
from idca.platform.config import get_settings
from idca.platform.models import OpenApiRequestLog

OPEN_STATS = "/open/v1/stats"


async def _make_key(session, tenant_id: str = TENANT_A, **kwargs):
    # 测试会连打多次，默认关掉限流，避免 429 干扰断言
    kwargs.setdefault("rate_limit_qps", 0)
    kwargs.setdefault("daily_quota", 0)
    key, raw = await ApiKeyService(session).create(
        tenant_id=tenant_id, name="请求审计测试", **kwargs
    )
    return key, raw


async def test_successful_call_is_logged_and_queryable(client, tokens, session):
    key, raw = await _make_key(session)
    response = await client.get(OPEN_STATS, headers={"X-API-Key": raw})
    assert response.status_code == 200, response.text
    trace_id = response.headers["X-Trace-Id"]

    listed = await client.get(
        "/api/v1/open-api-request-logs",
        params={"api_key_id": key.id},
        headers=auth_header(tokens["auditor"]),
    )
    assert listed.status_code == 200, listed.text
    page = listed.json()["data"]
    assert page["total"] == 1
    item = page["items"][0]
    assert item["key_id"] == key.id
    assert item["tenant_id"] == TENANT_A
    assert item["method"] == "GET"
    assert item["path"] == OPEN_STATS
    assert item["status_code"] == 200
    assert item["trace_id"] == trace_id
    assert item["duration_ms"] >= 0
    assert item["ip"] == "127.0.0.1"

    # 查询行为本身必须留痕
    audit = await client.get(
        "/api/v1/audit-logs",
        params={"event": "open_api_request_logs_read"},
        headers=auth_header(tokens["auditor"]),
    )
    assert audit.status_code == 200
    assert audit.json()["data"]["total"] >= 1


async def test_unauthorized_attempt_is_logged_without_key(client, session):
    response = await client.get(OPEN_STATS, headers={"X-API-Key": "idca_sk_bogus"})
    assert response.status_code == 401
    trace_id = response.headers["X-Trace-Id"]

    row = await session.scalar(
        select(OpenApiRequestLog).where(OpenApiRequestLog.trace_id == trace_id)
    )
    assert row is not None
    # 鉴权失败：无租户与 Key 归属，但仍保留方法、路径与状态便于排查
    assert row.tenant_id == ""
    assert row.key_id == ""
    assert row.method == "GET"
    assert row.path == OPEN_STATS
    assert row.status_code == 401


async def test_rate_limited_request_logged_with_key(client, session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "open_api_rate_limit_qps", 1)
    monkeypatch.setattr(settings, "open_api_daily_quota", 0)
    # 显式 NULL 覆盖：走全局 1 QPS，验证 429 也能归属到具体 Key
    key, raw = await _make_key(session, rate_limit_qps=None, daily_quota=None)
    headers = {"X-API-Key": raw}

    assert (await client.get(OPEN_STATS, headers=headers)).status_code == 200
    limited = await client.get(OPEN_STATS, headers=headers)
    assert limited.status_code == 429

    rows = (
        await session.scalars(
            select(OpenApiRequestLog)
            .where(OpenApiRequestLog.key_id == key.id)
            .order_by(OpenApiRequestLog.created_at.desc(), OpenApiRequestLog.id.desc())
        )
    ).all()
    # 429 也归属到具体 Key（鉴权通过、被限流拦下）
    assert [row.status_code for row in rows] == [429, 200]


async def test_query_filters_pagination_and_tenant_isolation(client, tokens, session):
    key, raw = await _make_key(session)
    headers = {"X-API-Key": raw}
    for _ in range(3):
        assert (await client.get(OPEN_STATS, headers=headers)).status_code == 200

    # 无 audit:read 的账号不可查询
    denied = await client.get(
        "/api/v1/open-api-request-logs", headers=auth_header(tokens["reviewer"])
    )
    assert denied.status_code == 403

    page1 = await client.get(
        "/api/v1/open-api-request-logs",
        params={"api_key_id": key.id, "limit": 2, "offset": 0},
        headers=auth_header(tokens["auditor"]),
    )
    data1 = page1.json()["data"]
    assert data1["total"] == 3
    assert len(data1["items"]) == 2

    page2 = await client.get(
        "/api/v1/open-api-request-logs",
        params={"api_key_id": key.id, "limit": 2, "offset": 2},
        headers=auth_header(tokens["auditor"]),
    )
    data2 = page2.json()["data"]
    assert len(data2["items"]) == 1
    # 两页按时间倒序且不重叠
    ids = {item["id"] for item in data1["items"]} | {
        item["id"] for item in data2["items"]
    }
    assert len(ids) == 3

    # 状态码过滤：本 Key 没有 500，返回空
    filtered = await client.get(
        "/api/v1/open-api-request-logs",
        params={"api_key_id": key.id, "status_code": 500},
        headers=auth_header(tokens["auditor"]),
    )
    assert filtered.json()["data"]["total"] == 0

    # 跨租户隔离：B 租户 Key 的流水对 A 租户审计员不可见
    key_b, raw_b = await _make_key(session, tenant_id=TENANT_B)
    assert (
        await client.get(OPEN_STATS, headers={"X-API-Key": raw_b})
    ).status_code == 200
    listed_b = await client.get(
        "/api/v1/open-api-request-logs",
        params={"api_key_id": key_b.id},
        headers=auth_header(tokens["auditor"]),
    )
    assert listed_b.json()["data"]["total"] == 0
    # 但库内确有该行，且归属 B 租户
    row = await session.scalar(
        select(OpenApiRequestLog).where(OpenApiRequestLog.key_id == key_b.id)
    )
    assert row is not None
    assert row.tenant_id == TENANT_B


async def test_logging_can_be_disabled(client, session, monkeypatch):
    monkeypatch.setattr(get_settings(), "open_api_request_log_enabled", False)
    _, raw = await _make_key(session)
    response = await client.get(OPEN_STATS, headers={"X-API-Key": raw})
    assert response.status_code == 200
    trace_id = response.headers["X-Trace-Id"]

    row = await session.scalar(
        select(OpenApiRequestLog).where(OpenApiRequestLog.trace_id == trace_id)
    )
    assert row is None


async def test_purge_removes_only_expired_rows(session):
    now = datetime.now(UTC)
    entries = [
        ("purge-old-1", now - timedelta(days=40)),
        ("purge-old-2", now - timedelta(days=31)),
        ("purge-new-1", now - timedelta(days=1)),
    ]
    for trace_id, created_at in entries:
        session.add(
            OpenApiRequestLog(
                tenant_id=TENANT_A,
                key_id="purge-key",
                method="GET",
                path=OPEN_STATS,
                status_code=200,
                trace_id=trace_id,
                created_at=created_at,
            )
        )
    await session.commit()

    # 预演只统计不删除
    assert await purge_requests(session, days=30, dry_run=True) >= 2
    kept = await session.scalar(
        select(func.count())
        .select_from(OpenApiRequestLog)
        .where(OpenApiRequestLog.key_id == "purge-key")
    )
    assert kept == 3

    deleted = await purge_requests(session, days=30)
    assert deleted >= 2
    survivors = (
        await session.scalars(
            select(OpenApiRequestLog).where(OpenApiRequestLog.key_id == "purge-key")
        )
    ).all()
    assert {row.trace_id for row in survivors} == {"purge-new-1"}

    # days<=0 视为不清理
    assert await purge_requests(session, days=0) == 0


async def test_export_csv_filters_and_audit(client, tokens, session):
    key, raw = await _make_key(session)
    headers = {"X-API-Key": raw}
    for _ in range(2):
        assert (await client.get(OPEN_STATS, headers=headers)).status_code == 200

    exported = await client.get(
        "/api/v1/open-api-request-logs/export",
        params={"api_key_id": key.id},
        headers=auth_header(tokens["auditor"]),
    )
    assert exported.status_code == 200, exported.text
    assert exported.headers["content-type"].startswith("text/csv")
    # 带 BOM 的 UTF-8：Excel 直接打开不乱码
    assert exported.content.startswith(b"\xef\xbb\xbf")
    lines = [line for line in exported.content.decode("utf-8-sig").splitlines() if line]
    assert lines[0].split(",")[0] == "时间"
    assert len(lines) == 3  # 表头 + 2 条流水
    assert OPEN_STATS in lines[1] and "200" in lines[1]

    # 状态码过滤生效：本 Key 没有 500，导出只剩表头
    empty = await client.get(
        "/api/v1/open-api-request-logs/export",
        params={"api_key_id": key.id, "status_code": 500},
        headers=auth_header(tokens["auditor"]),
    )
    empty_lines = [line for line in empty.content.decode("utf-8-sig").splitlines() if line]
    assert len(empty_lines) == 1

    # 导出行为本身必须留痕
    audit = await client.get(
        "/api/v1/audit-logs",
        params={"event": "open_api_request_logs_exported"},
        headers=auth_header(tokens["auditor"]),
    )
    assert audit.json()["data"]["total"] >= 1


async def test_export_requires_permission_and_tenant_isolation(client, tokens, session):
    # 无 audit:read 的账号不可导出
    denied = await client.get(
        "/api/v1/open-api-request-logs/export",
        headers=auth_header(tokens["reviewer"]),
    )
    assert denied.status_code == 403

    # 跨租户：B 租户 Key 的流水不出现在 A 租户审计员的导出结果里
    key_b, raw_b = await _make_key(session, tenant_id=TENANT_B)
    assert (
        await client.get(OPEN_STATS, headers={"X-API-Key": raw_b})
    ).status_code == 200
    exported = await client.get(
        "/api/v1/open-api-request-logs/export",
        params={"api_key_id": key_b.id},
        headers=auth_header(tokens["auditor"]),
    )
    lines = [line for line in exported.content.decode("utf-8-sig").splitlines() if line]
    assert len(lines) == 1