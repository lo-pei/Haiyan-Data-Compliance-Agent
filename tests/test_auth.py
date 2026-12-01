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


async def test_auditor_cannot_upload(client, tokens):
    response = await client.post(
        "/api/v1/documents",
        files={"file": ("a.txt", b"content", "text/plain")},
        headers=auth_header(tokens["auditor"]),
    )
    assert response.status_code == 403
    assert response.json()["code"] == 1005
