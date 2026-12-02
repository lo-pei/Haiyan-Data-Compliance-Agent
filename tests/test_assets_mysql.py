"""MySQL 连接器集成用例：需要设置 IDCA_TEST_MYSQL_URL（CI 的 mysql 任务提供）。"""

import os

import pytest
from conftest import auth_header
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from idca.domains.assets.connectors import resolve_dsn

pytestmark = pytest.mark.skipif(
    not os.environ.get("IDCA_TEST_MYSQL_URL"),
    reason="需要 IDCA_TEST_MYSQL_URL 指向 MySQL",
)


async def test_mysql_connector_sync(client, tokens):
    engine = create_async_engine(resolve_dsn("mysql", {"dsn_env": "IDCA_TEST_MYSQL_URL"}))
    try:
        async with engine.begin() as connection:
            await connection.execute(text("DROP TABLE IF EXISTS connector_users"))
            await connection.execute(
                text(
                    "CREATE TABLE connector_users ("
                    "id INT PRIMARY KEY, id_card VARCHAR(32), "
                    "phone VARCHAR(32), note VARCHAR(64))"
                )
            )
            await connection.execute(
                text(
                    "INSERT INTO connector_users (id, id_card, phone, note) "
                    "VALUES (1, '110101199001011234', '13800138000', '测试备注')"
                )
            )

        created = await client.post(
            "/api/v1/assets/sources",
            json={
                "name": "CI MySQL 库",
                "kind": "mysql",
                "config": {
                    "dsn_env": "IDCA_TEST_MYSQL_URL",
                    "max_tables": 20,
                    "sample_rows": 3,
                },
            },
            headers=auth_header(tokens["admin"]),
        )
        assert created.status_code == 201, created.text
        source_id = created.json()["data"]["id"]

        test = await client.post(
            f"/api/v1/assets/sources/{source_id}/test",
            headers=auth_header(tokens["admin"]),
        )
        assert test.status_code == 200, test.text

        synced = await client.post(
            f"/api/v1/assets/sources/{source_id}/sync",
            headers=auth_header(tokens["admin"]),
        )
        assert synced.status_code == 200, synced.text
        result = synced.json()["data"]
        assert result["assets_created"] == 1
        assert result["fields_created"] == 4
        assert result["sensitive_fields"] >= 1

        detail = await client.get(
            f"/api/v1/assets/sources/{source_id}", headers=auth_header(tokens["admin"])
        )
        fields = {
            field["name"]: field
            for asset in detail.json()["data"]["assets"]
            for field in asset["fields"]
        }
        assert fields["id_card"]["classification"]["level"] == "sensitive"
        assert fields["phone"]["classification"]["level"] == "personal"
    finally:
        async with engine.begin() as connection:
            await connection.execute(text("DROP TABLE IF EXISTS connector_users"))
        await engine.dispose()
