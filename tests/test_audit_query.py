import uuid

from conftest import TENANT_A, TENANT_B, auth_header

from idca.domains.auth.service import AuthService
from idca.platform.audit import list_audit_logs, record_audit

AUDIT_PATH = "/api/v1/audit-logs"


async def _tenant_b_admin(session) -> tuple[str, str]:
    """租户 B 的管理员：用于验证跨租户不可见。"""
    email = f"b-admin-{uuid.uuid4().hex[:8]}@idca.local"
    password = "BAdmin#12345"
    await AuthService(session).create_user(
        tenant_id=TENANT_B,
        email=email,
        password=password,
        role_codes=("tenant_admin",),
    )
    return email, password


async def test_admin_can_list_audit_logs(client, tokens):
    response = await client.get(AUDIT_PATH, headers=auth_header(tokens["admin"]))
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] >= 1
    assert data["limit"] == 20
    assert data["offset"] == 0
    assert data["items"]
    first = data["items"][0]
    expected_fields = {
        "id",
        "event",
        "actor_email",
        "actor_id",
        "ip",
        "user_agent",
        "detail",
        "created_at",
    }
    assert expected_fields <= set(first)
    created = [item["created_at"] for item in data["items"]]
    assert created == sorted(created, reverse=True)


async def test_auditor_can_list_audit_logs(client, tokens):
    response = await client.get(AUDIT_PATH, headers=auth_header(tokens["auditor"]))
    assert response.status_code == 200, response.text


async def test_reviewer_forbidden(client, tokens):
    response = await client.get(AUDIT_PATH, headers=auth_header(tokens["reviewer"]))
    assert response.status_code == 403
    assert response.json()["code"] == 1005


async def test_filter_by_event_and_actor(client, tokens):
    response = await client.get(
        AUDIT_PATH,
        headers=auth_header(tokens["admin"]),
        params={"event": "login_success", "actor_email": "admin@idca.local"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["items"]
    for item in data["items"]:
        assert item["event"] == "login_success"
        assert item["actor_email"] == "admin@idca.local"


async def test_filter_by_time_range(client, tokens):
    headers = auth_header(tokens["admin"])
    future = await client.get(AUDIT_PATH, headers=headers, params={"since": "2999-01-01T00:00:00"})
    assert future.status_code == 200, future.text
    assert future.json()["data"]["total"] == 0

    past = await client.get(AUDIT_PATH, headers=headers, params={"since": "2000-01-01T00:00:00"})
    assert past.status_code == 200, past.text
    assert past.json()["data"]["total"] >= 1


async def test_cross_tenant_isolated(client, tokens, session):
    email, password = await _tenant_b_admin(session)
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    token = login.json()["data"]["access_token"]

    response = await client.get(AUDIT_PATH, headers=auth_header(token))
    assert response.status_code == 200, response.text
    items = response.json()["data"]["items"]
    assert items
    # 只应看到租户 B 自己的流水，看不到 conftest 中租户 A 的登录记录
    assert {item["actor_email"] for item in items} <= {email, "outsider@idca.local"}
    assert all(item["actor_email"] != "admin@idca.local" for item in items)


async def test_pagination(client, tokens):
    headers = auth_header(tokens["admin"])
    full = await client.get(AUDIT_PATH, headers=headers)
    total = full.json()["data"]["total"]

    page = await client.get(AUDIT_PATH, headers=headers, params={"limit": 1, "offset": 1})
    assert page.status_code == 200, page.text
    data = page.json()["data"]
    # 每次查询本身会写入一条 audit_logs_read，两次请求之间总数会 +1
    assert data["total"] >= total
    assert len(data["items"]) == min(1, max(data["total"] - 1, 0))


async def test_audit_read_writes_event(client, tokens):
    headers = auth_header(tokens["admin"])
    await client.get(AUDIT_PATH, headers=headers, params={"event": "login_success"})

    response = await client.get(
        AUDIT_PATH,
        headers=headers,
        params={"event": "audit_logs_read", "limit": 10},
    )
    assert response.status_code == 200, response.text
    items = response.json()["data"]["items"]
    assert items, "审计查询未写入流水"
    assert items[0]["actor_email"] == "admin@idca.local"
    assert items[0]["detail"]["event"] == "login_success"
    assert items[0]["detail"]["limit"] == 20
    assert items[0]["detail"]["total"] >= 1


async def test_audit_export_writes_event(client, tokens):
    headers = auth_header(tokens["admin"])
    exported = await client.get(
        "/api/v1/audit-logs/export",
        headers=headers,
        params={"event": "login_success"},
    )
    assert exported.status_code == 200, exported.text

    response = await client.get(
        AUDIT_PATH,
        headers=headers,
        params={"event": "audit_logs_exported", "limit": 10},
    )
    assert response.status_code == 200, response.text
    items = response.json()["data"]["items"]
    assert items, "审计导出未写入流水"
    assert items[0]["detail"]["event"] == "login_success"
    assert items[0]["detail"]["count"] >= 1


async def test_same_second_audit_ordering(session):
    """同一秒内连续写入两条流水，最新一条必须排在最前。

    回归：SQLite 的 CURRENT_TIMESTAMP 只到秒，早前靠随机 UUID 兜底排序，
    「取最新一条审计」的用例会在同一秒内偶发取错。
    """
    email = "order-test@idca.local"
    await record_audit(
        session, event="order_first", tenant_id=TENANT_A, actor_email=email
    )
    await record_audit(
        session, event="order_second", tenant_id=TENANT_A, actor_email=email
    )
    rows, total = await list_audit_logs(
        session, TENANT_A, actor_email=email, limit=10
    )
    assert total == 2
    assert [row.event for row in rows] == ["order_second", "order_first"]


async def test_rejects_invalid_pagination(client, tokens):
    response = await client.get(
        AUDIT_PATH, headers=auth_header(tokens["admin"]), params={"limit": 0}
    )
    assert response.status_code == 422
