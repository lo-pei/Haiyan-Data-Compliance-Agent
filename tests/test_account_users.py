"""账号能力：修改密码、资料更新、管理员用户管理（CR-331）。"""

from conftest import TENANT_A, auth_header

from idca.platform.audit import list_audit_logs

AUTH = "/api/v1/auth"
USERS = "/api/v1/users"


async def _login(client, email: str, password: str):
    return await client.post(
        f"{AUTH}/login", json={"email": email, "password": password}
    )


async def test_change_password_flow(client, tokens, session):
    headers = auth_header(tokens["reviewer"])
    wrong = await client.post(
        f"{AUTH}/change-password",
        json={"current_password": "bad-password", "new_password": "NewPass#12345"},
        headers=headers,
    )
    assert wrong.status_code == 422
    assert "当前密码不正确" in wrong.json()["message"]

    short = await client.post(
        f"{AUTH}/change-password",
        json={"current_password": "Reviewer#12345", "new_password": "short"},
        headers=headers,
    )
    assert short.status_code == 422
    assert "至少 8 位" in short.json()["message"]

    same = await client.post(
        f"{AUTH}/change-password",
        json={
            "current_password": "Reviewer#12345",
            "new_password": "Reviewer#12345",
        },
        headers=headers,
    )
    assert same.status_code == 422

    changed = await client.post(
        f"{AUTH}/change-password",
        json={
            "current_password": "Reviewer#12345",
            "new_password": "Reviewer#67890",
        },
        headers=headers,
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["data"]["changed"] is True

    try:
        # 旧密码失效、新密码可登录
        old = await _login(client, "reviewer@idca.local", "Reviewer#12345")
        assert old.status_code == 401
        relogin = await _login(client, "reviewer@idca.local", "Reviewer#67890")
        assert relogin.status_code == 200, relogin.text
    finally:
        # 改回原密码，避免污染其它用例
        new_token = (
            await _login(client, "reviewer@idca.local", "Reviewer#67890")
        ).json()["data"]["access_token"]
        restored = await client.post(
            f"{AUTH}/change-password",
            json={
                "current_password": "Reviewer#67890",
                "new_password": "Reviewer#12345",
            },
            headers=auth_header(new_token),
        )
        assert restored.status_code == 200, restored.text

    events, total = await list_audit_logs(
        session, TENANT_A, event="password_changed", limit=10
    )
    assert total >= 2
    assert events


async def test_profile_update(client, tokens, session):
    headers = auth_header(tokens["reviewer"])
    blank = await client.patch(f"{AUTH}/me", json={"display_name": "   "}, headers=headers)
    assert blank.status_code == 422

    updated = await client.patch(
        f"{AUTH}/me", json={"display_name": "  合规专员小王  "}, headers=headers
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["display_name"] == "合规专员小王"
    me = await client.get(f"{AUTH}/me", headers=headers)
    assert me.json()["data"]["display_name"] == "合规专员小王"

    # 恢复原显示名
    back = await client.patch(f"{AUTH}/me", json={"display_name": "reviewer"}, headers=headers)
    assert back.status_code == 200, back.text

    _, total = await list_audit_logs(session, TENANT_A, event="profile_updated", limit=5)
    assert total >= 2


async def test_admin_user_management(client, tokens, session):
    admin = auth_header(tokens["admin"])
    # 权限：普通角色 403
    assert (await client.get(USERS, headers=auth_header(tokens["reviewer"]))).status_code == 403
    assert (await client.get(USERS, headers=auth_header(tokens["auditor"]))).status_code == 403

    roles = await client.get(f"{USERS}/roles", headers=admin)
    assert roles.status_code == 200, roles.text
    codes = [item["code"] for item in roles.json()["data"]]
    assert "tenant_admin" in codes and "reviewer" in codes

    listed = await client.get(USERS, headers=admin)
    assert listed.status_code == 200, listed.text
    body = listed.json()["data"]
    emails = [item["email"] for item in body["items"]]
    assert "admin@idca.local" in emails and "reviewer@idca.local" in emails
    # 租户隔离：看不到另一个租户的用户
    assert "outsider@idca.local" not in emails

    email = "acct-new@idca.local"
    created = await client.post(
        USERS,
        json={
            "email": email,
            "display_name": "新同事",
            "password": "NewUser#12345",
            "role_codes": ["reviewer", "auditor"],
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    user = created.json()["data"]
    assert set(user["roles"]) == {"reviewer", "auditor"}
    assert user["role_names"] and user["is_active"] is True
    assert user["is_locked"] is False
    user_id = user["id"]

    # 重复邮箱 / 弱密码 / 未知角色
    dup = await client.post(
        USERS,
        json={"email": email, "password": "Another#12345", "role_codes": ["reviewer"]},
        headers=admin,
    )
    assert dup.status_code == 422
    weak = await client.post(
        USERS,
        json={
            "email": "acct-weak@idca.local",
            "password": "123",
            "role_codes": ["reviewer"],
        },
        headers=admin,
    )
    assert weak.status_code == 422
    unknown = await client.post(
        USERS,
        json={
            "email": "acct-unknown@idca.local",
            "password": "Unknown#12345",
            "role_codes": ["nope"],
        },
        headers=admin,
    )
    assert unknown.status_code == 422

    # 新用户可以登录
    assert (await _login(client, email, "NewUser#12345")).status_code == 200

    # 修改：显示名 + 角色 + 停用
    updated = await client.patch(
        f"{USERS}/{user_id}",
        json={"display_name": "改名同事", "role_codes": ["auditor"], "is_active": False},
        headers=admin,
    )
    assert updated.status_code == 200, updated.text
    data = updated.json()["data"]
    assert data["display_name"] == "改名同事"
    assert data["roles"] == ["auditor"]
    assert data["is_active"] is False

    # 停用后不能登录
    assert (await _login(client, email, "NewUser#12345")).status_code == 401

    # 重新启用并重置密码
    enabled = await client.patch(
        f"{USERS}/{user_id}", json={"is_active": True}, headers=admin
    )
    assert enabled.status_code == 200
    reset = await client.post(
        f"{USERS}/{user_id}/reset-password",
        json={"new_password": "Reset#123456"},
        headers=admin,
    )
    assert reset.status_code == 200, reset.text
    assert (await _login(client, email, "Reset#123456")).status_code == 200

    # 管理员不能停用自己 / 改自己的角色
    me = (await client.get(f"{AUTH}/me", headers=admin)).json()["data"]
    self_off = await client.patch(
        f"{USERS}/{me['id']}", json={"is_active": False}, headers=admin
    )
    assert self_off.status_code == 422
    assert "不能停用当前登录的账号" in self_off.json()["message"]
    self_role = await client.patch(
        f"{USERS}/{me['id']}", json={"role_codes": ["auditor"]}, headers=admin
    )
    assert self_role.status_code == 422

    # 权限：另一个租户的普通用户无权访问
    forbidden = await client.patch(
        f"{USERS}/{user_id}",
        json={"display_name": "越权"},
        headers=auth_header(tokens["outsider"]),
    )
    assert forbidden.status_code == 403

    for event in ("user_created", "user_updated", "user_password_reset"):
        _, total = await list_audit_logs(session, TENANT_A, event=event, limit=5)
        assert total >= 1, f"缺少审计事件 {event}"


async def test_reset_password_unlocks_locked_account(client, tokens):
    admin = auth_header(tokens["admin"])
    email = "acct-lock@idca.local"
    created = await client.post(
        USERS,
        json={
            "email": email,
            "password": "Locked#12345",
            "role_codes": ["reviewer"],
        },
        headers=admin,
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["data"]["id"]

    for _ in range(5):
        failed = await _login(client, email, "wrong-password")
        assert failed.status_code == 401
    locked = await _login(client, email, "Locked#12345")
    assert locked.status_code == 401
    assert "锁定" in locked.json()["message"]

    listed = await client.get(
        USERS, params={"keyword": email}, headers=admin
    )
    row = next(item for item in listed.json()["data"]["items"] if item["id"] == user_id)
    assert row["is_locked"] is True

    reset = await client.post(
        f"{USERS}/{user_id}/reset-password",
        json={"new_password": "Unlock#12345"},
        headers=admin,
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["data"]["is_locked"] is False
    assert (await _login(client, email, "Unlock#12345")).status_code == 200