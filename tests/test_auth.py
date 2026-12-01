import uuid

from conftest import TENANT_A, auth_header
from sqlalchemy import select

from idca.platform.models import AuditLog

LOCK_PASSWORD = "Lock#12345"


async def _audit_rows(session, **filters) -> list[AuditLog]:
    stmt = select(AuditLog)
    for key, value in filters.items():
        stmt = stmt.where(getattr(AuditLog, key) == value)
    return list((await session.scalars(stmt)).all())


async def _new_account(session) -> str:
    """锁定用例专用账号：每个用例独立邮箱，避免污染 conftest 预置账号。"""
    from idca.domains.auth.service import AuthService

    email = f"lock-{uuid.uuid4().hex[:10]}@idca.local"
    await AuthService(session).create_user(
        tenant_id=TENANT_A,
        email=email,
        password=LOCK_PASSWORD,
        role_codes=("reviewer",),
    )
    return email


async def test_login_success(client):
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@idca.local", "password": "Reviewer#12345"},
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["token_type"] == "bearer"
    assert data["access_token"]
    assert data["user"]["roles"] == ["reviewer"]


async def test_login_wrong_password(client):
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@idca.local", "password": "wrong"},
    )
    assert response.status_code == 401
    assert response.json()["code"] == 1004


async def test_me_requires_token(client):
    response = await client.get("/api/v1/auth/me")
    assert response.status_code == 401


async def test_me_returns_profile(client, tokens):
    response = await client.get("/api/v1/auth/me", headers=auth_header(tokens["reviewer"]))
    assert response.status_code == 200
    assert response.json()["data"]["email"] == "reviewer@idca.local"


async def test_login_sets_http_only_cookies(client):
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@idca.local", "password": "Reviewer#12345"},
    )
    cookies = response.headers.get_list("set-cookie")
    access = next((item for item in cookies if item.startswith("idca_access=")), "")
    refresh = next((item for item in cookies if item.startswith("idca_refresh=")), "")
    assert "HttpOnly" in access and "Path=/" in access
    # 刷新令牌只在 /auth 下发送，减少暴露面
    assert "HttpOnly" in refresh and "Path=/api/v1/auth" in refresh


async def test_cookie_authenticates_without_header(client):
    await client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@idca.local", "password": "Reviewer#12345"},
    )
    response = await client.get("/api/v1/auth/me")
    assert response.status_code == 200
    assert response.json()["data"]["email"] == "reviewer@idca.local"


async def test_refresh_renews_access_cookie(client):
    await client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@idca.local", "password": "Reviewer#12345"},
    )
    response = await client.post("/api/v1/auth/refresh")
    assert response.status_code == 200
    assert response.json()["data"]["user"]["email"] == "reviewer@idca.local"
    cookies = response.headers.get_list("set-cookie")
    assert any(item.startswith("idca_access=") for item in cookies)

    follow = await client.get("/api/v1/auth/me")
    assert follow.status_code == 200


async def test_refresh_rejects_access_token(client):
    await client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@idca.local", "password": "Reviewer#12345"},
    )
    access = client.cookies.get("idca_access")
    client.cookies.set("idca_refresh", access)
    response = await client.post("/api/v1/auth/refresh")
    assert response.status_code == 401


async def test_logout_clears_session(client):
    await client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@idca.local", "password": "Reviewer#12345"},
    )
    logout = await client.post("/api/v1/auth/logout")
    assert logout.status_code == 200

    response = await client.get("/api/v1/auth/me")
    assert response.status_code == 401


async def test_auditor_cannot_upload(client, tokens):
    response = await client.post(
        "/api/v1/documents",
        files={"file": ("a.txt", b"content", "text/plain")},
        headers=auth_header(tokens["auditor"]),
    )
    assert response.status_code == 403
    assert response.json()["code"] == 1005


async def test_login_locks_after_max_failures(client, session):
    email = await _new_account(session)
    for _ in range(5):
        response = await client.post(
            "/api/v1/auth/login", json={"email": email, "password": "wrong"}
        )
        assert response.status_code == 401

    # 锁定期内即使密码正确也拒绝，并给出明确剩余时间
    response = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": LOCK_PASSWORD}
    )
    assert response.status_code == 401
    assert "锁定" in response.json()["message"]


async def test_successful_login_resets_failure_count(client, session):
    email = await _new_account(session)
    for _ in range(3):
        await client.post("/api/v1/auth/login", json={"email": email, "password": "wrong"})

    ok = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": LOCK_PASSWORD}
    )
    assert ok.status_code == 200

    # 计数已清零：再失败 4 次仍不触发锁定
    for _ in range(4):
        await client.post("/api/v1/auth/login", json={"email": email, "password": "wrong"})
    again = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": LOCK_PASSWORD}
    )
    assert again.status_code == 200


async def test_logout_revokes_refresh_token(client):
    await client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@idca.local", "password": "Reviewer#12345"},
    )
    refresh_token = client.cookies.get("idca_refresh")
    assert refresh_token

    assert (await client.post("/api/v1/auth/logout")).status_code == 200

    # 登出只清了 Cookie，把旧刷新令牌塞回去也必须失效
    client.cookies.set("idca_refresh", refresh_token)
    response = await client.post("/api/v1/auth/refresh")
    assert response.status_code == 401


async def test_refresh_rotation_rejects_replay(client):
    await client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@idca.local", "password": "Reviewer#12345"},
    )
    old_refresh = client.cookies.get("idca_refresh")

    renewed = await client.post("/api/v1/auth/refresh")
    assert renewed.status_code == 200
    new_refresh = client.cookies.get("idca_refresh")
    assert new_refresh and new_refresh != old_refresh

    client.cookies.set("idca_refresh", old_refresh)
    replay = await client.post("/api/v1/auth/refresh")
    assert replay.status_code == 401


async def test_login_success_writes_audit(client, session):
    email = await _new_account(session)
    response = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": LOCK_PASSWORD}
    )
    assert response.status_code == 200
    user_id = response.json()["data"]["user"]["id"]

    rows = await _audit_rows(session, actor_email=email)
    assert [row.event for row in rows] == ["login_success"]
    assert rows[0].actor_id == user_id
    assert rows[0].tenant_id == TENANT_A
    # 审计要能回答「谁、从哪、哪次请求」，缺一项事后就查不动
    assert rows[0].user_agent
    assert rows[0].detail["trace_id"]


async def test_lockout_writes_audit(client, session):
    email = await _new_account(session)
    for _ in range(5):
        await client.post("/api/v1/auth/login", json={"email": email, "password": "wrong"})
    # 锁定期内密码正确也拒绝，这次尝试同样要留痕
    await client.post(
        "/api/v1/auth/login", json={"email": email, "password": LOCK_PASSWORD}
    )

    rows = await _audit_rows(session, actor_email=email)
    events = [row.event for row in rows]
    assert events.count("login_failed") == 6
    assert events.count("account_locked") == 1
    assert any(row.detail.get("reason") == "locked" for row in rows)


async def test_logout_writes_audit(client, session):
    email = await _new_account(session)
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": LOCK_PASSWORD}
    )
    user_id = login.json()["data"]["user"]["id"]

    assert (await client.post("/api/v1/auth/logout")).status_code == 200

    rows = await _audit_rows(session, actor_id=user_id)
    events = {row.event for row in rows}
    assert {"login_success", "token_revoked", "logout"} <= events


async def test_refresh_rotation_writes_audit(client, session):
    email = await _new_account(session)
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": LOCK_PASSWORD}
    )
    user_id = login.json()["data"]["user"]["id"]

    assert (await client.post("/api/v1/auth/refresh")).status_code == 200

    rows = await _audit_rows(session, actor_id=user_id)
    revoked = [row for row in rows if row.event == "token_revoked"]
    assert any(row.detail.get("reason") == "rotation" for row in revoked)
