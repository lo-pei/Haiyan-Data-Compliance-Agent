"""PostgreSQL 连接器集成用例：需要设置 IDCA_TEST_POSTGRES_URL（CI 的 rls 任务提供）。"""

import os

import pytest
from conftest import auth_header

pytestmark = pytest.mark.skipif(
    not os.environ.get("IDCA_TEST_POSTGRES_URL"),
    reason="需要 IDCA_TEST_POSTGRES_URL 指向 PostgreSQL",
)


async def test_postgres_connector_sync(client, tokens):
    import asyncpg

    dsn = os.environ["IDCA_TEST_POSTGRES_URL"].replace(
        "postgresql+asyncpg://", "postgresql://"
    )
    connection = await asyncpg.connect(dsn)
    try:
        await connection.execute("DROP SCHEMA IF EXISTS connector_test CASCADE")
        await connection.execute("CREATE SCHEMA connector_test")
        await connection.execute(
            "CREATE TABLE connector_test.users ("
            "id serial PRIMARY KEY, id_card text, phone text, note text)"
        )
        await connection.execute(
            "INSERT INTO connector_test.users (id_card, phone, note) "
            "VALUES ('110101199001011234', '13800138000', '测试备注')"
        )
    finally:
        await connection.close()

    try:
        created = await client.post(
            "/api/v1/assets/sources",
            json={
                "name": "CI 业务库",
                "kind": "postgresql",
                "config": {
                    "dsn_env": "IDCA_TEST_POSTGRES_URL",
                    "schema": "connector_test",
                    "max_tables": 20,
                    "sample_rows": 3,
                },
            },
            headers=auth_header(tokens["admin"]),
        )
        assert created.status_code == 201, created.text
        source_id = created.json()["data"]["id"]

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
        connection = await asyncpg.connect(dsn)
        try:
            await connection.execute("DROP SCHEMA IF EXISTS connector_test CASCADE")
        finally:
            await connection.close()
