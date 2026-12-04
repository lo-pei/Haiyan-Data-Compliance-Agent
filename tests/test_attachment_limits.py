import types

from conftest import auth_header
from test_remediation_attachments import _create_task, _upload

from idca.platform.config import get_settings


async def _read(client, token: str) -> dict:
    response = await client.get(
        "/api/v1/settings/attachments", headers=auth_header(token)
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _write(client, token: str, payload: dict):
    return await client.put(
        "/api/v1/settings/attachments", json=payload, headers=auth_header(token)
    )


async def _clear(client, token: str) -> None:
    response = await _write(client, token, {"quota_mb": None, "limit": None})
    assert response.status_code == 200, response.text


async def test_unconfigured_tenant_uses_global_limits(client, tokens):
    data = await _read(client, tokens["outsider"])
    settings = get_settings()
    assert data["quota_mb"] is None
    assert data["limit"] is None
    assert data["effective_quota_mb"] == settings.remediation_attachment_quota_mb
    assert data["effective_limit"] == settings.remediation_attachment_limit
    assert data["global_quota_mb"] == settings.remediation_attachment_quota_mb
    assert data["global_limit"] == settings.remediation_attachment_limit
    assert data["updated_at"] is None


async def test_update_persists_and_returns_effective_values(client, tokens):
    try:
        response = await _write(client, tokens["admin"], {"quota_mb": 2, "limit": 3})
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["quota_mb"] == 2
        assert data["limit"] == 3
        assert data["effective_quota_mb"] == 2
        assert data["effective_limit"] == 3
        assert data["updated_by"] == "admin@idca.local"
        assert data["updated_at"] is not None

        again = await _read(client, tokens["reviewer"])
        assert again["quota_mb"] == 2
        assert again["limit"] == 3
    finally:
        await _clear(client, tokens["admin"])


async def test_partial_null_falls_back_per_field(client, tokens):
    try:
        response = await _write(
            client, tokens["admin"], {"quota_mb": 0, "limit": None}
        )
        assert response.status_code == 200, response.text
        data = await _read(client, tokens["admin"])
        settings = get_settings()
        # 0 表示不限制；未覆盖的项单独回落全局配置
        assert data["quota_mb"] == 0
        assert data["effective_quota_mb"] == 0
        assert data["limit"] is None
        assert data["effective_limit"] == settings.remediation_attachment_limit
    finally:
        await _clear(client, tokens["admin"])


async def test_override_is_tenant_scoped(client, tokens):
    try:
        await _write(client, tokens["admin"], {"quota_mb": 2, "limit": 3})
        other = await _read(client, tokens["outsider"])
        assert other["quota_mb"] is None
        assert other["limit"] is None
    finally:
        await _clear(client, tokens["admin"])


async def test_invalid_values_rejected(client, tokens):
    negative = await _write(client, tokens["admin"], {"quota_mb": -1, "limit": None})
    assert negative.status_code == 422
    oversized = await _write(client, tokens["admin"], {"quota_mb": None, "limit": 1001})
    assert oversized.status_code == 422


async def test_update_requires_settings_write(client, tokens):
    for key in ("reviewer", "auditor", "outsider"):
        response = await _write(client, tokens[key], {"quota_mb": 1, "limit": 1})
        assert response.status_code == 403, f"{key}: {response.text}"


async def test_update_writes_audit(client, tokens):
    try:
        await _write(client, tokens["admin"], {"quota_mb": 4, "limit": 5})
        response = await client.get(
            "/api/v1/audit-logs",
            headers=auth_header(tokens["admin"]),
            params={"event": "settings_updated", "limit": 20},
        )
        items = response.json()["data"]["items"]
        matched = [
            item for item in items if item["detail"].get("section") == "attachments"
        ]
        assert matched
        assert matched[0]["detail"]["quota_mb"] == 4
        assert matched[0]["detail"]["limit"] == 5
        assert matched[0]["detail"]["quota_overridden"] is True
        assert matched[0]["actor_email"] == "admin@idca.local"
    finally:
        await _clear(client, tokens["admin"])


async def test_tenant_limit_overrides_global_on_upload(client, tokens, monkeypatch):
    """租户覆盖优先于全局配置：全局不限制时，租户上限 1 仍拒绝第二个附件。"""
    task_id = await _create_task(client, tokens)
    try:
        await _write(client, tokens["admin"], {"quota_mb": 0, "limit": 1})
        monkeypatch.setattr(
            "idca.domains.compliance.remediation.get_settings",
            lambda: types.SimpleNamespace(
                remediation_attachment_quota_mb=0, remediation_attachment_limit=0
            ),
        )
        first = await _upload(client, tokens, task_id, filename="first.txt")
        assert first.status_code == 201, first.text
        second = await _upload(client, tokens, task_id, filename="second.txt")
        assert second.status_code == 422
        assert "单个任务附件已达上限 1 个" in second.json()["message"]
    finally:
        await _clear(client, tokens["admin"])


async def test_clear_override_restores_global_limit(client, tokens, monkeypatch):
    task_id = await _create_task(client, tokens)
    await _write(client, tokens["admin"], {"quota_mb": None, "limit": 1})
    await _clear(client, tokens["admin"])
    monkeypatch.setattr(
        "idca.domains.compliance.remediation.get_settings",
        lambda: types.SimpleNamespace(
            remediation_attachment_quota_mb=0, remediation_attachment_limit=2
        ),
    )
    for name in ("first.txt", "second.txt"):
        uploaded = await _upload(client, tokens, task_id, filename=name)
        assert uploaded.status_code == 201, uploaded.text