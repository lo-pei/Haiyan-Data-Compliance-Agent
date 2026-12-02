"""切换矩阵后的全量同步：脚本核心逻辑与审计。"""

import sqlite3

from conftest import TENANT_A, auth_header

from idca.domains.assets.scheduler import full_sync_sources


def _sqlite_source(path) -> None:
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE customers (device_id TEXT, credit_score TEXT, note TEXT)"
    )
    connection.execute(
        "INSERT INTO customers VALUES ('device-001', 'AA', '普通备注')"
    )
    connection.commit()
    connection.close()


async def _fields(client, token: str, source_id: str) -> dict[str, dict]:
    detail = await client.get(
        f"/api/v1/assets/sources/{source_id}", headers=auth_header(token)
    )
    assert detail.status_code == 200, detail.text
    return {
        field["name"]: field["classification"]
        for asset in detail.json()["data"]["assets"]
        for field in asset["fields"]
    }


async def test_full_sync_after_matrix_script(client, tokens, tmp_path, monkeypatch):
    database = tmp_path / "full-sync.db"
    _sqlite_source(database)
    monkeypatch.setenv("IDCA_TEST_FULL_SYNC_DSN", f"sqlite:///{database.as_posix()}")

    created = await client.post(
        "/api/v1/assets/sources",
        json={
            "name": "全量同步脚本库",
            "kind": "sqlite",
            "config": {
                "dsn_env": "IDCA_TEST_FULL_SYNC_DSN",
                "max_tables": 10,
                "sample_rows": 1,
            },
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]

    csv_source = await client.post(
        "/api/v1/assets/sources",
        json={"name": "全量同步脚本 CSV 库", "kind": "csv"},
        headers=auth_header(tokens["admin"]),
    )
    assert csv_source.status_code == 201, csv_source.text
    csv_id = csv_source.json()["data"]["id"]

    # 先用默认模板同步一次，设备标识应为待确认
    first = await client.post(
        f"/api/v1/assets/sources/{source_id}/sync",
        headers=auth_header(tokens["admin"]),
    )
    assert first.status_code == 200, first.text
    before = await _fields(client, tokens["admin"], source_id)
    assert before["device_id"]["level"] == "unknown"

    switched = await client.put(
        "/api/v1/settings/classification",
        json={"matrix": "gb43697"},
        headers=auth_header(tokens["admin"]),
    )
    assert switched.status_code == 200, switched.text

    try:
        # dry-run 只列出清单，不改变分级
        dry = await full_sync_sources(
            tenant_id=TENANT_A, source_id=source_id, dry_run=True
        )
        assert len(dry) == 1
        assert dry[0]["dry_run"] is True
        assert dry[0]["matrix_id"] == "gb43697"
        assert (await _fields(client, tokens["admin"], source_id))["device_id"][
            "level"
        ] == "unknown"

        results = await full_sync_sources(tenant_id=TENANT_A, source_id=source_id)
        assert len(results) == 1
        assert results[0]["ok"] is True
        assert results[0]["counts"]["tables_skipped"] == 0
        after = await _fields(client, tokens["admin"], source_id)
        assert after["device_id"]["level"] == "personal"
        assert after["device_id"]["rule_id"] == "GB-DEVICE"

        audit = await client.get(
            "/api/v1/audit-logs",
            params={"event": "data_source_synced", "limit": 20},
            headers=auth_header(tokens["admin"]),
        )
        items = audit.json()["data"]["items"]
        assert any(
            item["detail"].get("source_id") == source_id
            and item["detail"].get("trigger") == "script"
            and item["detail"].get("full") is True
            for item in items
        )

        # CSV 源无法全量同步，脚本跳过并提示重新导入
        skipped = await full_sync_sources(tenant_id=TENANT_A, source_id=csv_id)
        assert len(skipped) == 1
        assert skipped[0]["skipped"] is True
        assert "重新导入" in skipped[0]["reason"]
    finally:
        reset = await client.put(
            "/api/v1/settings/classification",
            json={"matrix": "pii-35273"},
            headers=auth_header(tokens["admin"]),
        )
        assert reset.status_code == 200, reset.text
