"""个人信息删除权：账号注销后清理个人数据、匿名化账号并禁止再次登录。"""

from uuid import uuid4

from sqlalchemy import func, select

from conftest import TENANT_A, auth_header
from idca.domains.assistant.project_folders import find_conversation_folder
from idca.platform.config import get_settings
from idca.platform.models import (
    AssistantRun,
    AssistantSession,
    AuditLog,
    User,
    UserRole,
)


async def test_account_deletion_clears_personal_data_and_disables_login(
    client, tokens, session
):
    admin_headers = auth_header(tokens["admin"])
    email = f"delete-{uuid4().hex[:10]}@example.test"
    password = "Delete#12345"
    created = await client.post(
        "/api/v1/users",
        json={
            "email": email,
            "display_name": "待删除用户",
            "password": password,
            "role_codes": ["reviewer"],
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["data"]["id"]

    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert login.status_code == 200, login.text
    login_data = login.json()["data"]
    token = login_data["access_token"]
    headers = auth_header(token)
    assert login_data["user"]["id"] == user_id

    # 固定本地规划器，避免测试依赖外部模型
    saved_prefs = await client.put(
        "/api/v1/assistant/preferences",
        json={"permission_mode": "view", "model_id": "local", "mcp_connectors": []},
        headers=headers,
    )
    assert saved_prefs.status_code == 200, saved_prefs.text

    session_id = f"del-{uuid4().hex[:10]}"
    run = await client.post(
        "/api/v1/assistant/runs",
        json={"text": "你好", "session_id": session_id},
        headers=headers,
    )
    assert run.status_code == 200, run.text
    settings = get_settings()
    folder = find_conversation_folder(settings, TENANT_A, user_id, session_id)
    assert folder is not None and folder.is_dir()

    # 密码错误 / 确认短语错误均不能删除
    wrong_password = await client.request(
        "DELETE",
        "/api/v1/auth/me",
        json={"password": "Wrong#Pass123", "confirm_text": "删除账号"},
        headers=headers,
    )
    assert wrong_password.status_code in (400, 422)
    wrong_confirm = await client.request(
        "DELETE",
        "/api/v1/auth/me",
        json={"password": password, "confirm_text": "确认"},
        headers=headers,
    )
    assert wrong_confirm.status_code in (400, 422)
    still_there = await client.get("/api/v1/auth/me", headers=headers)
    assert still_there.status_code == 200

    deleted = await client.request(
        "DELETE",
        "/api/v1/auth/me",
        json={"password": password, "confirm_text": "删除账号"},
        headers=headers,
    )
    assert deleted.status_code == 200, deleted.text
    payload = deleted.json()["data"]
    assert payload["deleted"] is True
    assert payload["sessions_deleted"] >= 1
    assert payload["folders_deleted"] >= 1

    # 旧令牌立即失效，旧邮箱密码无法再登录
    assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401
    relogin = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert relogin.status_code in (401, 403)

    session.expire_all()
    row = await session.get(User, user_id)
    assert row is not None
    assert row.is_active is False
    assert row.email.startswith("deleted-") and row.email.endswith("@deleted.invalid")
    assert row.display_name == "已注销用户"
    assert row.avatar == "" and row.phone == "" and row.wechat == ""

    for model in (AssistantSession, AssistantRun, UserRole):
        count = await session.scalar(
            select(func.count()).select_from(model).where(model.user_id == user_id)
        )
        assert count == 0, model.__name__
    assert not folder.exists()

    audit_event = await session.scalar(
        select(AuditLog)
        .where(AuditLog.event == "account_deleted", AuditLog.tenant_id == TENANT_A)
        .order_by(AuditLog.created_at.desc())
    )
    assert audit_event is not None
    assert audit_event.actor_id == "" and audit_event.actor_email == ""
