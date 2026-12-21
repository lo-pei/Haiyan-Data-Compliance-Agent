"""账号资料扩展（邮箱 / 手机号 / 微信 / 头像）与每日优化额度接口（CR-356）。"""

import base64

from conftest import TENANT_A, auth_header

from idca.platform.audit import list_audit_logs

ME = "/api/v1/auth/me"
AVATAR = "/api/v1/auth/me/avatar"


def _data_url(raw: bytes, mime: str = "image/png") -> str:
    return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")


async def test_profile_fields_update(client, tokens, session):
    headers = auth_header(tokens["reviewer"])
    try:
        updated = await client.patch(
            ME,
            json={
                "display_name": "合规专员小李",
                "email": "reviewer-new@idca.local",
                "phone": " 13800000000 ",
                "wechat": " wx_li ",
            },
            headers=headers,
        )
        assert updated.status_code == 200, updated.text
        data = updated.json()["data"]
        assert data["display_name"] == "合规专员小李"
        assert data["email"] == "reviewer-new@idca.local"
        assert data["phone"] == "13800000000"
        assert data["wechat"] == "wx_li"

        me = await client.get(ME, headers=headers)
        assert me.json()["data"]["email"] == "reviewer-new@idca.local"
        assert me.json()["data"]["phone"] == "13800000000"

        # 邮箱格式非法 / 已被其他账号占用
        bad = await client.patch(ME, json={"email": "not-an-email"}, headers=headers)
        assert bad.status_code == 422
        assert "邮箱格式不正确" in bad.json()["message"]
        taken = await client.patch(
            ME, json={"email": "admin@idca.local"}, headers=headers
        )
        assert taken.status_code == 422
        assert "已被其他账号使用" in taken.json()["message"]

        # 只传部分字段：其它字段不动
        partial = await client.patch(ME, json={"phone": ""}, headers=headers)
        assert partial.status_code == 200
        assert partial.json()["data"]["phone"] == ""
        assert partial.json()["data"]["wechat"] == "wx_li"
        assert partial.json()["data"]["email"] == "reviewer-new@idca.local"
        assert partial.json()["data"]["display_name"] == "合规专员小李"
    finally:
        restored = await client.patch(
            ME,
            json={
                "display_name": "reviewer",
                "email": "reviewer@idca.local",
                "phone": "",
                "wechat": "",
            },
            headers=headers,
        )
        assert restored.status_code == 200, restored.text

    events, total = await list_audit_logs(
        session, TENANT_A, event="profile_updated", limit=50
    )
    assert total >= 1
    assert any((event.detail or {}).get("email_changed") for event in events)
    # 审计不记手机号 / 微信正文
    assert "wx_li" not in str([event.detail for event in events])


async def test_avatar_upload_and_clear(client, tokens, session):
    headers = auth_header(tokens["reviewer"])
    png = _data_url(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
    try:
        saved = await client.put(AVATAR, json={"avatar": png}, headers=headers)
        assert saved.status_code == 200, saved.text
        assert saved.json()["data"]["avatar"] == png
        me = await client.get(ME, headers=headers)
        assert me.json()["data"]["avatar"] == png

        # 不支持的格式
        bad_type = await client.put(
            AVATAR,
            json={
                "avatar": "data:text/plain;base64,"
                + base64.b64encode(b"x").decode("ascii")
            },
            headers=headers,
        )
        assert bad_type.status_code == 422
        assert "头像格式不支持" in bad_type.json()["message"]

        # 非法 base64
        bad_b64 = await client.put(
            AVATAR, json={"avatar": "data:image/png;base64,@@@"}, headers=headers
        )
        assert bad_b64.status_code == 422

        # 解码后超过 200KB
        too_big = _data_url(b"a" * (200 * 1024 + 1))
        big = await client.put(AVATAR, json={"avatar": too_big}, headers=headers)
        assert big.status_code == 422
        assert "上限 200 KB" in big.json()["message"]

        cleared = await client.delete(AVATAR, headers=headers)
        assert cleared.status_code == 200
        assert cleared.json()["data"]["avatar"] == ""
    finally:
        await client.delete(AVATAR, headers=headers)

    events, total = await list_audit_logs(
        session, TENANT_A, event="profile_updated", limit=50
    )
    assert total >= 1
    assert any("avatar_chars" in (event.detail or {}) for event in events)
    assert any((event.detail or {}).get("avatar_cleared") for event in events)
    # 审计不记头像正文
    assert png not in str([event.detail for event in events])


async def test_avatar_requires_login(client):
    assert (await client.put(AVATAR, json={"avatar": "x"})).status_code == 401
    assert (await client.delete(AVATAR)).status_code == 401
    assert (await client.get("/api/v1/auth/me/quota")).status_code == 401