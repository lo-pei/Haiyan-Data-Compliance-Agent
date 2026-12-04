from conftest import auth_header
from test_remediation import TASK_PATH, _payload

from idca.domains.compliance.remediation import MAX_APPROVERS
from idca.platform.config import get_settings

APPROVERS_PATH = "/api/v1/settings/remediation-approvers"


async def _read(client, token: str) -> dict:
    response = await client.get(APPROVERS_PATH, headers=auth_header(token))
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _write(client, token: str, payload: dict):
    return await client.put(
        APPROVERS_PATH, json=payload, headers=auth_header(token)
    )


async def _clear(client, token: str) -> None:
    response = await _write(client, token, {"by_severity": None})
    assert response.status_code == 200, response.text


async def _create(client, token: str, severity: str) -> dict:
    created = await client.post(
        TASK_PATH,
        json=_payload(severity=severity),
        headers=auth_header(token),
    )
    assert created.status_code == 201, created.text
    return created.json()["data"]


async def test_unconfigured_tenant_follows_global(client, tokens):
    data = await _read(client, tokens["outsider"])
    assert data["by_severity"] is None
    assert set(data["effective_by_severity"]) == {"high", "medium", "low"}
    # 默认部署配置未启用自动会签，生效值三档均为空
    for severity in ("high", "medium", "low"):
        assert data["effective_by_severity"][severity] == []
        assert data["global_by_severity"][severity] == []
    assert data["max_approvers"] == MAX_APPROVERS
    assert data["updated_at"] is None


async def test_update_persists_and_normalizes(client, tokens):
    try:
        response = await _write(
            client,
            tokens["admin"],
            {
                "by_severity": {
                    "high": [" Admin@IDCA.local ", "admin@idca.local", "", "  "],
                    "medium": [],
                    "low": ["owner@idca.local"],
                }
            },
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        # 去空、去重、小写；空列表不落库，未出现的档位不自动带出
        assert data["by_severity"] == {
            "high": ["admin@idca.local"],
            "low": ["owner@idca.local"],
        }
        assert data["effective_by_severity"]["medium"] == []
        assert data["updated_by"] == "admin@idca.local"
        assert data["updated_at"] is not None

        again = await _read(client, tokens["reviewer"])
        assert again["by_severity"] == {
            "high": ["admin@idca.local"],
            "low": ["owner@idca.local"],
        }
    finally:
        await _clear(client, tokens["admin"])


async def test_override_is_tenant_scoped(client, tokens):
    try:
        await _write(
            client, tokens["admin"], {"by_severity": {"high": ["a@idca.local"]}}
        )
        other = await _read(client, tokens["outsider"])
        assert other["by_severity"] is None
    finally:
        await _clear(client, tokens["admin"])


async def test_tenant_override_wins_and_missing_severity_does_not_fall_back(
    client, tokens, monkeypatch
):
    monkeypatch.setattr(
        get_settings(),
        "remediation_approvers_by_severity",
        '{"high": ["global@idca.local"], "medium": ["global-med@idca.local"]}',
    )
    try:
        await _write(
            client,
            tokens["admin"],
            {"by_severity": {"high": ["Tenant@IDCA.local"]}},
        )
        high = await _create(client, tokens["reviewer"], "high")
        assert high["approvers"] == ["tenant@idca.local"]
        # 整表替换：租户没配置的 medium 不回落全局
        medium = await _create(client, tokens["reviewer"], "medium")
        assert medium["approvers"] == []
    finally:
        await _clear(client, tokens["admin"])


async def test_empty_map_disables_auto_approvers(client, tokens, monkeypatch):
    monkeypatch.setattr(
        get_settings(),
        "remediation_approvers_by_severity",
        '{"high": ["global@idca.local"]}',
    )
    try:
        response = await _write(client, tokens["admin"], {"by_severity": {}})
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        # 显式空对象：覆盖存在但不带出任何人
        assert data["by_severity"] == {}
        assert data["effective_by_severity"]["high"] == []
        created = await _create(client, tokens["reviewer"], "high")
        assert created["approvers"] == []
    finally:
        await _clear(client, tokens["admin"])


async def test_clear_override_restores_global_on_create(
    client, tokens, monkeypatch
):
    monkeypatch.setattr(
        get_settings(),
        "remediation_approvers_by_severity",
        '{"high": ["global@idca.local"]}',
    )
    await _write(
        client, tokens["admin"], {"by_severity": {"high": ["tenant@idca.local"]}}
    )
    await _clear(client, tokens["admin"])
    data = await _read(client, tokens["admin"])
    assert data["by_severity"] is None
    assert data["effective_by_severity"]["high"] == ["global@idca.local"]
    created = await _create(client, tokens["reviewer"], "high")
    assert created["approvers"] == ["global@idca.local"]


async def test_invalid_payload_rejected(client, tokens):
    unknown = await _write(
        client, tokens["admin"], {"by_severity": {"critical": ["a@idca.local"]}}
    )
    assert unknown.status_code == 422, unknown.text
    too_many = await _write(
        client,
        tokens["admin"],
        {
            "by_severity": {
                "high": [
                    f"user{index}@idca.local" for index in range(MAX_APPROVERS + 1)
                ]
            }
        },
    )
    assert too_many.status_code == 422, too_many.text


async def test_update_requires_settings_write(client, tokens):
    for key in ("reviewer", "auditor", "outsider"):
        response = await _write(
            client, tokens[key], {"by_severity": {"high": ["a@idca.local"]}}
        )
        assert response.status_code == 403, f"{key}: {response.text}"


async def test_update_writes_audit(client, tokens):
    try:
        await _write(
            client,
            tokens["admin"],
            {"by_severity": {"high": ["a@idca.local"], "low": ["b@idca.local"]}},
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
            if item["detail"].get("section") == "remediation_approvers"
        ]
        assert matched
        assert matched[0]["detail"]["overridden"] is True
        assert matched[0]["detail"]["counts"] == {"high": 1, "low": 1}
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
            if item["detail"].get("section") == "remediation_approvers"
        ][0]
        assert latest["detail"]["overridden"] is False
        assert latest["detail"]["counts"] == {}
    finally:
        await _clear(client, tokens["admin"])