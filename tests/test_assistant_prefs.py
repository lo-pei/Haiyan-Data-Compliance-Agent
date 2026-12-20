"""账号级助手偏好：读写、长度校验、按用户隔离与审计（CR-352）。"""

from conftest import TENANT_A, auth_header

from idca.platform.audit import list_audit_logs

PREFS = "/api/v1/auth/me/preferences"
EMPTY = {"persona_prompt": "", "personality": "", "behavior_style": ""}


async def test_prefs_roundtrip_and_clear(client, tokens):
    headers = auth_header(tokens["reviewer"])
    initial = await client.get(PREFS, headers=headers)
    assert initial.status_code == 200, initial.text
    assert initial.json()["data"] == EMPTY

    saved = await client.put(
        PREFS,
        json={
            "persona_prompt": "  你是严谨的企业合规专员，回答先给结论再列依据  ",
            "personality": "细致、审慎",
            "behavior_style": "简洁直答",
        },
        headers=headers,
    )
    assert saved.status_code == 200, saved.text
    data = saved.json()["data"]
    # 首尾空白在入库前去掉
    assert data["persona_prompt"] == "你是严谨的企业合规专员，回答先给结论再列依据"
    assert data["personality"] == "细致、审慎"
    assert data["behavior_style"] == "简洁直答"

    again = await client.get(PREFS, headers=headers)
    assert again.status_code == 200
    assert again.json()["data"] == data

    # 再次保存整表覆盖；空串表示清空
    cleared = await client.put(PREFS, json=EMPTY, headers=headers)
    assert cleared.status_code == 200
    assert cleared.json()["data"] == EMPTY
    after = await client.get(PREFS, headers=headers)
    assert after.json()["data"] == EMPTY


async def test_prefs_isolated_per_user(client, tokens):
    reviewer = auth_header(tokens["reviewer"])
    try:
        saved = await client.put(
            PREFS,
            json={
                "persona_prompt": "审慎的合规专员",
                "personality": "",
                "behavior_style": "",
            },
            headers=reviewer,
        )
        assert saved.status_code == 200, saved.text
        mine = await client.get(PREFS, headers=reviewer)
        assert mine.json()["data"]["persona_prompt"] == "审慎的合规专员"

        # 同租户其他用户、其他租户用户都读不到这份偏好
        other = await client.get(PREFS, headers=auth_header(tokens["admin"]))
        assert other.status_code == 200
        assert other.json()["data"] == EMPTY
        outsider = await client.get(PREFS, headers=auth_header(tokens["outsider"]))
        assert outsider.status_code == 200
        assert outsider.json()["data"] == EMPTY
    finally:
        await client.put(PREFS, json=EMPTY, headers=reviewer)


async def test_prefs_length_validation(client, tokens):
    headers = auth_header(tokens["reviewer"])
    assert (
        await client.put(PREFS, json={"persona_prompt": "字" * 501}, headers=headers)
    ).status_code == 422
    assert (
        await client.put(PREFS, json={"personality": "字" * 201}, headers=headers)
    ).status_code == 422
    assert (
        await client.put(PREFS, json={"behavior_style": "字" * 201}, headers=headers)
    ).status_code == 422

    # 上限边界值放行（500 / 200 / 200）
    ok = await client.put(
        PREFS,
        json={
            "persona_prompt": "字" * 500,
            "personality": "字" * 200,
            "behavior_style": "字" * 200,
        },
        headers=headers,
    )
    assert ok.status_code == 200, ok.text
    assert len(ok.json()["data"]["persona_prompt"]) == 500

    # 复原为空，避免污染其他用例
    await client.put(PREFS, json=EMPTY, headers=headers)


async def test_prefs_requires_login(client):
    assert (await client.get(PREFS)).status_code == 401
    assert (
        await client.put(PREFS, json={"persona_prompt": "x"})
    ).status_code == 401


async def test_prefs_update_audited_without_content(client, tokens, session):
    headers = auth_header(tokens["auditor"])
    secret = "角色设定-不应进审计正文"
    try:
        saved = await client.put(
            PREFS,
            json={"persona_prompt": secret, "personality": "冷静", "behavior_style": ""},
            headers=headers,
        )
        assert saved.status_code == 200, saved.text

        events, total = await list_audit_logs(
            session, TENANT_A, event="assistant_prefs.update", limit=20
        )
        assert total >= 1
        latest = events[0]
        detail = latest.detail or {}
        assert detail.get("persona_chars") == len(secret)
        assert detail.get("personality_chars") == 2
        assert detail.get("behavior_style_chars") == 0
        # 只记字数，不记偏好正文
        assert secret not in str(detail)
    finally:
        await client.put(PREFS, json=EMPTY, headers=headers)