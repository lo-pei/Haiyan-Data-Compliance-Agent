from conftest import auth_header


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
