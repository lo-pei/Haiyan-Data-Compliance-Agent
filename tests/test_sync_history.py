import sqlite3

from conftest import TENANT_B, auth_header

from idca.domains.assets.service import AssetService
from idca.platform.errors import NotFoundError


def _sqlite_source(path) -> None:
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE customers (id INTEGER, id_card TEXT, phone TEXT)")
    connection.execute("INSERT INTO customers VALUES (1, '110101199001011234', '13800138000')")
    connection.commit()
    connection.close()


async def _create_sqlite_source(client, token: str, name: str) -> str:
    response = await client.post(
        "/api/v1/assets/sources",
        json={
            "name": name,
            "kind": "sqlite",
            "config": {"dsn_env": "IDCA_TEST_HISTORY_DSN", "max_tables": 5},
        },
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def _sync(client, token: str, source_id: str, *, full: bool = False):
    query = "?full=true" if full else ""
    return await client.post(
        f"/api/v1/assets/sources/{source_id}/sync{query}",
        headers=auth_header(token),
    )


async def _history(client, token: str, source_id: str, limit: int = 5) -> dict:
    response = await client.get(
        f"/api/v1/assets/sources/{source_id}/syncs",
        params={"limit": limit},
        headers=auth_header(token),
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_failed_sync_records_history_alert_and_audit(
    client, tokens, tmp_path, monkeypatch
):
    database = tmp_path / "history.db"
    _sqlite_source(database)
    source_id = await _create_sqlite_source(client, tokens["admin"], "同步历史库")
    # DSN 环境变量缺失：连接失败要落历史、累加失败次数并写审计
    monkeypatch.delenv("IDCA_TEST_HISTORY_DSN", raising=False)
    failed = await _sync(client, tokens["admin"], source_id)
    assert failed.status_code >= 400, failed.text

    page = await _history(client, tokens["admin"], source_id)
    assert page["total"] == 1
    first = page["items"][0]
    assert first["ok"] is False
    assert first["trigger"] == "manual"
    assert first["error"]
    assert first["duration_ms"] >= 0

    alerts = await client.get(
        "/api/v1/assets/sync-alerts",
        params={"min_failures": 1},
        headers=auth_header(tokens["admin"]),
    )
    assert alerts.status_code == 200, alerts.text
    items = {item["source_id"]: item for item in alerts.json()["data"]}
    assert source_id in items
    assert items[source_id]["consecutive_failures"] == 1

    audit = await client.get(
        "/api/v1/audit-logs",
        params={"event": "data_source_sync_failed", "limit": 50},
        headers=auth_header(tokens["admin"]),
    )
    assert audit.status_code == 200, audit.text
    assert any(
        item["detail"].get("source_id") == source_id
        for item in audit.json()["data"]["items"]
    )


async def test_success_resets_failures_and_appends_history(
    client, tokens, tmp_path, monkeypatch
):
    database = tmp_path / "history-ok.db"
    _sqlite_source(database)
    source_id = await _create_sqlite_source(client, tokens["admin"], "同步历史恢复库")
    monkeypatch.delenv("IDCA_TEST_HISTORY_DSN", raising=False)
    assert (await _sync(client, tokens["admin"], source_id)).status_code >= 400

    monkeypatch.setenv("IDCA_TEST_HISTORY_DSN", f"sqlite:///{database.as_posix()}")
    ok = await _sync(client, tokens["admin"], source_id, full=True)
    assert ok.status_code == 200, ok.text

    page = await _history(client, tokens["admin"], source_id)
    assert page["total"] == 2
    latest, previous = page["items"]
    assert latest["ok"] is True
    assert latest["full"] is True
    assert latest["counts"]["fields_created"] == 3
    assert previous["ok"] is False

    alerts = await client.get(
        "/api/v1/assets/sync-alerts", headers=auth_header(tokens["admin"])
    )
    assert alerts.status_code == 200, alerts.text
    assert all(item["source_id"] != source_id for item in alerts.json()["data"])

    detail = await client.get(
        f"/api/v1/assets/sources/{source_id}", headers=auth_header(tokens["admin"])
    )
    assert detail.json()["data"]["source"]["consecutive_failures"] == 0
    assert detail.json()["data"]["source"]["status"] == "ready"


async def test_history_is_tenant_scoped(client, tokens, session, tmp_path, monkeypatch):
    database = tmp_path / "history-tenant.db"
    _sqlite_source(database)
    source_id = await _create_sqlite_source(client, tokens["admin"], "跨租户历史库")

    # 合规专员无 asset:read，接口层直接 403
    outsider = await client.get(
        f"/api/v1/assets/sources/{source_id}/syncs",
        headers=auth_header(tokens["outsider"]),
    )
    assert outsider.status_code == 403
    # 服务层按租户过滤：其它租户拿不到该源的历史
    try:
        await AssetService(session).list_syncs(TENANT_B, source_id)
    except NotFoundError:
        pass
    else:
        raise AssertionError("跨租户读取同步历史应报不存在")
    assert (
        await client.get(
            "/api/v1/assets/sync-alerts", headers=auth_header(tokens["auditor"])
        )
    ).status_code == 200
