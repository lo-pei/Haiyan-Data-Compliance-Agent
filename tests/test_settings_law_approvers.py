from conftest import auth_header
from test_law_updates import _corpus

from idca.domains.law.updates import (
    MAX_APPROVERS,
    MAX_LAW_APPROVER_CODES,
    normalize_law_code_key,
)

APPROVERS_PATH = "/api/v1/settings/law-approvers"
UPDATES_PATH = "/api/v1/law/updates"


async def _read(client, token: str) -> dict:
    response = await client.get(APPROVERS_PATH, headers=auth_header(token))
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _write(client, token: str, payload: dict):
    return await client.put(
        APPROVERS_PATH, json=payload, headers=auth_header(token)
    )


async def _clear(client, token: str) -> None:
    response = await _write(client, token, {"by_law": None})
    assert response.status_code == 200, response.text


async def _create(client, token: str, code: str, **extra) -> dict:
    payload = _corpus(code, "2026.12.1", [("第一条", "甲", f"{code} 条文。")])
    response = await client.post(
        UPDATES_PATH,
        json={"payload": payload, **extra},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def test_normalize_law_code_key():
    assert normalize_law_code_key(" pipl ") == "PIPL"
    assert normalize_law_code_key("*") == "*"
    assert normalize_law_code_key("law-v2_1") == "LAW-V2_1"
    for bad in ("", "   ", "bad code", "a" * 33, "法"):
        try:
            normalize_law_code_key(bad)
        except ValueError as exc:
            assert "法规代码" in str(exc)
        else:  # pragma: no cover - 出错即测试失败
            raise AssertionError(f"{bad!r} 应被拒绝")


async def test_unconfigured_tenant_has_no_auto_approvers(client, tokens):
    data = await _read(client, tokens["outsider"])
    assert data["by_law"] is None
    assert data["effective_by_law"] == {}
    assert data["max_approvers"] == MAX_APPROVERS
    assert data["max_laws"] == MAX_LAW_APPROVER_CODES
    assert data["updated_at"] is None

    created = await _create(client, tokens["admin"], "TESTLUNCONF")
    assert created["approvers"] == []
    assert created["approval_threshold"] == 1


async def test_update_persists_and_normalizes(client, tokens):
    try:
        response = await _write(
            client,
            tokens["admin"],
            {
                "by_law": {
                    " pipl ": [" Admin@IDCA.local ", "admin@idca.local", "", "  "],
                    "dsl": [],
                    "law-v2": ["lawyer@idca.local"],
                }
            },
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        # 键转大写、去空去重小写；空列表不落库
        assert data["by_law"] == {
            "PIPL": ["admin@idca.local"],
            "LAW-V2": ["lawyer@idca.local"],
        }
        assert data["effective_by_law"]["PIPL"] == ["admin@idca.local"]
        assert data["updated_by"] == "admin@idca.local"
        assert data["updated_at"] is not None

        again = await _read(client, tokens["reviewer"])
        assert again["by_law"] == data["by_law"]
    finally:
        await _clear(client, tokens["admin"])


async def test_exact_code_wins_and_default_group_fallbacks(client, tokens):
    try:
        await _write(
            client,
            tokens["admin"],
            {
                "by_law": {
                    "testlexact": ["pipl-lawyer@idca.local", "lead@idca.local"],
                    "*": ["default@idca.local"],
                }
            },
        )
        exact = await _create(client, tokens["admin"], "TESTLEXACT")
        assert exact["approvers"] == [
            "pipl-lawyer@idca.local",
            "lead@idca.local",
        ]
        # 未填通过人数时默认全部通过
        assert exact["approval_threshold"] == 2

        fallback = await _create(client, tokens["admin"], "TESTLOTHER")
        assert fallback["approvers"] == ["default@idca.local"]
        assert fallback["approval_threshold"] == 1
    finally:
        await _clear(client, tokens["admin"])


async def test_manual_approvers_and_explicit_empty(client, tokens):
    try:
        await _write(
            client,
            tokens["admin"],
            {"by_law": {"TESTLMANUAL": ["auto@idca.local"]}},
        )
        manual = await _create(
            client,
            tokens["admin"],
            "TESTLMANUAL",
            approvers=["Manual@IDCA.local"],
            approval_threshold=1,
        )
        assert manual["approvers"] == ["manual@idca.local"]

        # 显式空列表表示本次不需要会签，不按租户配置带出
        empty = await _create(
            client, tokens["admin"], "TESTLNONE", approvers=[]
        )
        assert empty["approvers"] == []
        assert empty["approval_threshold"] == 1
    finally:
        await _clear(client, tokens["admin"])


async def test_override_is_tenant_scoped_and_clear(client, tokens):
    try:
        await _write(
            client, tokens["admin"], {"by_law": {"*": ["a@idca.local"]}}
        )
        mine = await _read(client, tokens["admin"])
        assert mine["by_law"] == {"*": ["a@idca.local"]}
        other = await _read(client, tokens["outsider"])
        assert other["by_law"] is None
        assert other["effective_by_law"] == {}

        await _clear(client, tokens["admin"])
        after = await _read(client, tokens["admin"])
        assert after["by_law"] is None
        created = await _create(client, tokens["admin"], "TESTLCLEAR")
        assert created["approvers"] == []
    finally:
        await _clear(client, tokens["admin"])


async def test_empty_map_is_explicit_and_persisted(client, tokens):
    try:
        response = await _write(client, tokens["admin"], {"by_law": {}})
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        # 显式空对象：覆盖存在但没有会签人
        assert data["by_law"] == {}
        assert data["effective_by_law"] == {}
        created = await _create(client, tokens["admin"], "TESTLEMPTY")
        assert created["approvers"] == []
    finally:
        await _clear(client, tokens["admin"])


async def test_invalid_payload_rejected(client, tokens):
    await _write(client, tokens["admin"], {"by_law": {"*": ["a@idca.local"]}})
    try:
        bad_key = await _write(
            client, tokens["admin"], {"by_law": {"bad code": ["a@idca.local"]}}
        )
        assert bad_key.status_code == 422, bad_key.text
        too_many_people = await _write(
            client,
            tokens["admin"],
            {
                "by_law": {
                    "PIPL": [
                        f"user{index}@idca.local"
                        for index in range(MAX_APPROVERS + 1)
                    ]
                }
            },
        )
        assert too_many_people.status_code == 422, too_many_people.text
        too_many_codes = await _write(
            client,
            tokens["admin"],
            {
                "by_law": {
                    f"LAW{index}": ["a@idca.local"]
                    for index in range(MAX_LAW_APPROVER_CODES + 1)
                }
            },
        )
        assert too_many_codes.status_code == 422, too_many_codes.text
        wrong_type = await _write(
            client, tokens["admin"], {"by_law": {"PIPL": "a@idca.local"}}
        )
        assert wrong_type.status_code == 422, wrong_type.text

        # 校验失败不落库
        unchanged = await _read(client, tokens["admin"])
        assert unchanged["by_law"] == {"*": ["a@idca.local"]}
    finally:
        await _clear(client, tokens["admin"])


async def test_update_requires_settings_write(client, tokens):
    for key in ("reviewer", "auditor", "outsider"):
        response = await _write(
            client, tokens[key], {"by_law": {"*": ["a@idca.local"]}}
        )
        assert response.status_code == 403, f"{key}: {response.text}"
    # 只读角色仍可读取
    assert (await _read(client, tokens["reviewer"]))["max_approvers"] == MAX_APPROVERS


async def test_update_writes_audit(client, tokens):
    try:
        await _write(
            client,
            tokens["admin"],
            {"by_law": {"PIPL": ["a@idca.local", "b@idca.local"], "*": ["c@idca.local"]}},
        )
        response = await client.get(
            "/api/v1/audit-logs",
            headers=auth_header(tokens["admin"]),
            params={"event": "settings_updated", "limit": 20},
        )
        items = response.json()["data"]["items"]
        matched = [
            item
            for item in items
            if item["detail"].get("section") == "law_approvers"
        ]
        assert matched
        assert matched[0]["detail"]["overridden"] is True
        assert matched[0]["detail"]["counts"] == {"PIPL": 2, "*": 1}
        assert matched[0]["actor_email"] == "admin@idca.local"

        await _clear(client, tokens["admin"])
        again = await client.get(
            "/api/v1/audit-logs",
            headers=auth_header(tokens["admin"]),
            params={"event": "settings_updated", "limit": 20},
        )
        latest = [
            item
            for item in again.json()["data"]["items"]
            if item["detail"].get("section") == "law_approvers"
        ][0]
        assert latest["detail"]["overridden"] is False
        assert latest["detail"]["counts"] == {}
    finally:
        await _clear(client, tokens["admin"])