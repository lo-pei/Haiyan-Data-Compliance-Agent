from conftest import auth_header
from test_remediation_reopen import _close, _create, _transition

from idca.platform.config import get_settings

SETTINGS_PATH = "/api/v1/settings/remediation-reopen"


async def _read(client, token: str) -> dict:
    response = await client.get(SETTINGS_PATH, headers=auth_header(token))
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _write(client, token: str, limit):
    return await client.put(
        SETTINGS_PATH, json={"limit": limit}, headers=auth_header(token)
    )


async def _clear(client, token: str) -> None:
    response = await _write(client, token, None)
    assert response.status_code == 200, response.text


async def _stats(client, tokens) -> dict:
    response = await client.get(
        "/api/v1/remediation/tasks/stats", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_settings_default_uses_global(client, tokens):
    data = await _read(client, tokens["reviewer"])
    settings = get_settings()
    assert data["limit"] is None
    assert data["effective_limit"] == settings.remediation_reopen_limit
    assert data["global_limit"] == settings.remediation_reopen_limit


async def test_settings_update_persist_and_clear(client, tokens):
    try:
        response = await _write(client, tokens["admin"], 2)
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["limit"] == 2
        assert data["effective_limit"] == 2
        assert data["updated_by"] == "admin@idca.local"
        assert data["updated_at"] is not None

        again = await _read(client, tokens["reviewer"])
        assert again["limit"] == 2
        assert again["effective_limit"] == 2
    finally:
        await _clear(client, tokens["admin"])
    cleared = await _read(client, tokens["admin"])
    assert cleared["limit"] is None
    assert cleared["effective_limit"] == get_settings().remediation_reopen_limit


async def test_settings_invalid_values_rejected(client, tokens):
    negative = await _write(client, tokens["admin"], -1)
    assert negative.status_code == 422
    oversized = await _write(client, tokens["admin"], 101)
    assert oversized.status_code == 422


async def test_settings_update_requires_permission(client, tokens):
    for key in ("reviewer", "auditor", "outsider"):
        response = await _write(client, tokens[key], 1)
        assert response.status_code == 403, f"{key}: {response.text}"


async def test_settings_update_writes_audit(client, tokens):
    try:
        await _write(client, tokens["admin"], 3)
        response = await client.get(
            "/api/v1/audit-logs",
            headers=auth_header(tokens["admin"]),
            params={"event": "settings_updated", "limit": 20},
        )
        items = response.json()["data"]["items"]
        matched = [
            item
            for item in items
            if item["detail"].get("section") == "remediation_reopen"
        ]
        assert matched
        assert matched[0]["detail"]["limit"] == 3
        assert matched[0]["detail"]["overridden"] is True
        assert matched[0]["actor_email"] == "admin@idca.local"
    finally:
        await _clear(client, tokens["admin"])


async def test_tenant_override_is_scoped(client, tokens):
    try:
        await _write(client, tokens["admin"], 2)
        other = await _read(client, tokens["outsider"])
        assert other["limit"] is None
        assert other["effective_limit"] == get_settings().remediation_reopen_limit
    finally:
        await _clear(client, tokens["admin"])


async def test_default_unlimited_counts_reopen(client, tokens):
    """默认全局 0 不限制：重开次数逐次累计，统计条同步。"""
    before = await _stats(client, tokens)
    task_id = await _create(client, tokens)
    await _close(client, tokens, task_id)
    first = await _transition(client, tokens, task_id, "reopen", "第一次重开")
    assert first.status_code == 200, first.text
    assert first.json()["data"]["reopen_count"] == 1

    await _close(client, tokens, task_id)
    second = await _transition(client, tokens, task_id, "reopen", "第二次重开")
    assert second.status_code == 200, second.text
    assert second.json()["data"]["reopen_count"] == 2

    stats = await _stats(client, tokens)
    assert stats["reopened"] - before["reopened"] == 1
    assert stats["reopen_total"] - before["reopen_total"] == 2


async def test_tenant_limit_blocks_reopen(client, tokens):
    try:
        await _write(client, tokens["admin"], 1)
        task_id = await _create(client, tokens)
        await _close(client, tokens, task_id)
        first = await _transition(client, tokens, task_id, "reopen", "第一次重开")
        assert first.status_code == 200, first.text

        await _close(client, tokens, task_id)
        blocked = await _transition(client, tokens, task_id, "reopen", "第二次重开")
        assert blocked.status_code == 422
        assert "重开次数已达上限 1 次" in blocked.json()["message"]

        detail = await client.get(
            f"/api/v1/remediation/tasks/{task_id}",
            headers=auth_header(tokens["reviewer"]),
        )
        data = detail.json()["data"]
        assert data["status"] == "closed"
        assert data["reopen_count"] == 1
    finally:
        await _clear(client, tokens["admin"])


async def test_tenant_zero_disables_global_limit(client, tokens, monkeypatch):
    """租户覆盖为 0 时不限制，即使全局配置了上限。"""
    monkeypatch.setattr(get_settings(), "remediation_reopen_limit", 1)
    try:
        await _write(client, tokens["admin"], 0)
        task_id = await _create(client, tokens)
        await _close(client, tokens, task_id)
        first = await _transition(client, tokens, task_id, "reopen", "第一次重开")
        assert first.status_code == 200, first.text

        await _close(client, tokens, task_id)
        second = await _transition(client, tokens, task_id, "reopen", "第二次重开")
        assert second.status_code == 200, second.text
        assert second.json()["data"]["reopen_count"] == 2
    finally:
        await _clear(client, tokens["admin"])


async def test_global_limit_applies_without_override(client, tokens, monkeypatch):
    """未配置租户覆盖时回落全局上限。"""
    monkeypatch.setattr(get_settings(), "remediation_reopen_limit", 1)
    task_id = await _create(client, tokens)
    await _close(client, tokens, task_id)
    first = await _transition(client, tokens, task_id, "reopen", "第一次重开")
    assert first.status_code == 200, first.text

    await _close(client, tokens, task_id)
    blocked = await _transition(client, tokens, task_id, "reopen", "第二次重开")
    assert blocked.status_code == 422
    assert "重开次数已达上限 1 次" in blocked.json()["message"]