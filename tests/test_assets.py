"""数据资产分类分级：识别器、连接器与接口。"""

import io
import sqlite3
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from conftest import TENANT_A, TENANT_B, auth_header
from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import create_async_engine

from idca.domains.assets.connectors import ConnectorError, resolve_dsn
from idca.domains.assets.masking import mask_value
from idca.domains.assets.scheduler import run_due_sources
from idca.knowledge.classification import classify_field
from idca.platform.audit import list_audit_logs
from idca.platform.models import DataAsset, DataField, DataSource

CSV = """asset,field,type,comment,sample
users,id_card,string,身份证号,110101199001011234
users,phone,string,手机号,13800138000
users,password,string,登录密码,abc123
orders,order_no,string,订单编号,SO20261202
users,misc,string,其他说明,hello
""".encode()


def test_classifier_prefers_sample_and_keywords():
    assert classify_field("id_card", samples=["110101199001011234"]).level == "sensitive"
    assert classify_field("phone", samples=["13800138000"]).level == "personal"
    assert classify_field("password", comment="登录密码").level == "sensitive"
    assert classify_field("order_no", comment="订单编号").level == "internal"
    assert classify_field("misc").level == "unknown"


def test_mask_value_keeps_type_hints():
    assert mask_value("110101199001011234") == "110***********1234"
    assert mask_value("13800138000") == "138****8000"
    assert mask_value("zhangsan@example.com") == "zh***@example.com"
    assert mask_value("张三") == "张*"
    assert mask_value("北京市朝阳区某街道1号") == "北京*******1号"
    assert mask_value("") == ""


async def _source(client, token: str, name: str = "CRM 业务库") -> str:
    response = await client.post(
        "/api/v1/assets/sources",
        json={"name": name, "description": "客户关系库", "kind": "csv"},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def _import(client, token: str, source_id: str):
    return await client.post(
        f"/api/v1/assets/sources/{source_id}/import",
        files={"file": ("fields.csv", CSV, "text/csv")},
        headers=auth_header(token),
    )


async def test_import_and_classify_fields(client, tokens):
    source_id = await _source(client, tokens["admin"])
    response = await _import(client, tokens["admin"], source_id)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["assets_created"] == 2
    assert data["fields_created"] == 5
    assert data["sensitive_fields"] == 2
    assert data["skipped_rows"] == 0

    detail = await client.get(
        f"/api/v1/assets/sources/{source_id}", headers=auth_header(tokens["admin"])
    )
    assert detail.status_code == 200, detail.text
    payload = detail.json()["data"]
    assert payload["source"]["asset_count"] == 2
    assert payload["source"]["field_count"] == 5
    fields = {
        field["name"]: field
        for asset in payload["assets"]
        for field in asset["fields"]
    }
    assert fields["id_card"]["classification"]["level"] == "sensitive"
    assert fields["id_card"]["classification"]["level_label"] == "敏感个人信息"
    assert fields["phone"]["classification"]["level"] == "personal"
    assert fields["password"]["classification"]["source"] == "rule"
    assert fields["misc"]["classification"]["level"] == "unknown"
    # 样例入库前已脱敏，识别仍基于原始值
    assert fields["id_card"]["sample"] == "110***********1234"
    assert fields["phone"]["sample"] == "138****8000"
    assert fields["misc"]["sample"] == "h****"

    sensitive = await client.get(
        "/api/v1/assets/fields",
        params={"level": "sensitive"},
        headers=auth_header(tokens["admin"]),
    )
    assert sensitive.status_code == 200, sensitive.text
    assert sensitive.json()["data"]["total"] == 2


async def test_manual_reclassification_survives_reimport(client, tokens):
    source_id = await _source(client, tokens["admin"], "复评库")
    assert (await _import(client, tokens["admin"], source_id)).status_code == 200

    detail = await client.get(
        f"/api/v1/assets/sources/{source_id}", headers=auth_header(tokens["admin"])
    )
    field = next(
        item
        for asset in detail.json()["data"]["assets"]
        for item in asset["fields"]
        if item["name"] == "id_card"
    )
    response = await client.patch(
        f"/api/v1/assets/fields/{field['id']}",
        json={"level": "internal", "category": "内部编号"},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    classification = response.json()["data"]["classification"]
    assert classification["level"] == "internal"
    assert classification["source"] == "manual"
    assert classification["status"] == "confirmed"
    assert classification["reviewed_by"] == "admin@idca.local"

    # 重新导入不得覆盖人工确认结果
    assert (await _import(client, tokens["admin"], source_id)).status_code == 200
    detail = await client.get(
        f"/api/v1/assets/sources/{source_id}", headers=auth_header(tokens["admin"])
    )
    again = next(
        item
        for asset in detail.json()["data"]["assets"]
        for item in asset["fields"]
        if item["name"] == "id_card"
    )
    assert again["classification"]["level"] == "internal"
    assert again["classification"]["status"] == "confirmed"


async def test_stats_counts_levels(client, tokens):
    source_id = await _source(client, tokens["admin"], "统计库")
    assert (await _import(client, tokens["admin"], source_id)).status_code == 200
    response = await client.get("/api/v1/assets/stats", headers=auth_header(tokens["admin"]))
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["sources"] >= 1
    assert data["assets"] >= 2
    assert data["fields"] >= 5
    assert data["by_level"]["sensitive"] >= 2
    assert data["unknown_fields"] >= 1
    assert data["matrix_version"]


async def test_asset_permissions(client, tokens):
    source_id = await _source(client, tokens["admin"])
    # 合规专员没有 asset 权限
    assert (
        await client.get("/api/v1/assets/sources", headers=auth_header(tokens["reviewer"]))
    ).status_code == 403
    # 审计员只读
    read = await client.get(
        "/api/v1/assets/sources", headers=auth_header(tokens["auditor"])
    )
    assert read.status_code == 200, read.text
    write = await client.post(
        "/api/v1/assets/sources",
        json={"name": "越权库", "kind": "csv"},
        headers=auth_header(tokens["auditor"]),
    )
    assert write.status_code == 403
    import_response = await client.post(
        f"/api/v1/assets/sources/{source_id}/import",
        files={"file": ("fields.csv", CSV, "text/csv")},
        headers=auth_header(tokens["auditor"]),
    )
    assert import_response.status_code == 403


async def test_import_writes_audit(client, tokens):
    source_id = await _source(client, tokens["admin"], "审计库")
    assert (await _import(client, tokens["admin"], source_id)).status_code == 200
    for event in ("data_source_created", "data_fields_imported"):
        response = await client.get(
            "/api/v1/audit-logs",
            params={"event": event, "limit": 50},
            headers=auth_header(tokens["admin"]),
        )
        assert response.status_code == 200, response.text
        items = response.json()["data"]["items"]
        assert any(
            item["detail"].get("source_id") == source_id for item in items
        ), f"缺少审计事件 {event}"


def test_connector_dsn_normalization(monkeypatch):
    monkeypatch.setenv("IDCA_TEST_PG_DSN", "postgresql://user:pass@db:5432/idca")
    assert resolve_dsn("postgresql", {"dsn_env": "IDCA_TEST_PG_DSN"}).startswith(
        "postgresql+asyncpg://"
    )
    monkeypatch.setenv("IDCA_TEST_SQLITE_DSN", "sqlite:///./var/demo.db")
    assert resolve_dsn("sqlite", {"dsn_env": "IDCA_TEST_SQLITE_DSN"}).startswith(
        "sqlite+aiosqlite:///"
    )
    monkeypatch.setenv("IDCA_TEST_MYSQL_DSN", "mysql://user:pass@db:3306/idca")
    mysql_dsn = resolve_dsn("mysql", {"dsn_env": "IDCA_TEST_MYSQL_DSN"})
    assert mysql_dsn.startswith("mysql+aiomysql://")
    # 驱动可加载即可，不在这里发起连接
    assert create_async_engine(mysql_dsn).dialect.name == "mysql"
    monkeypatch.delenv("IDCA_TEST_MISSING_DSN", raising=False)
    try:
        resolve_dsn("postgresql", {"dsn_env": "IDCA_TEST_MISSING_DSN"})
    except ConnectorError:
        pass
    else:
        raise AssertionError("缺失环境变量应报错")


def _sqlite_source(path) -> None:
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE customers ("
        "id INTEGER, name TEXT, id_card TEXT, phone TEXT, note TEXT)"
    )
    connection.execute(
        "INSERT INTO customers VALUES "
        "(1, '张三', '110101199001011234', '13800138000', '普通备注')"
    )
    connection.execute("CREATE TABLE orders (id INTEGER, order_no TEXT, amount REAL)")
    connection.execute("INSERT INTO orders VALUES (1, 'SO20261202', 12.5)")
    connection.commit()
    connection.close()


async def test_sqlite_connector_sync_and_data_map(client, tokens, tmp_path, monkeypatch):
    database = tmp_path / "source.db"
    _sqlite_source(database)
    monkeypatch.setenv(
        "IDCA_TEST_CONNECTOR_DSN", f"sqlite:///{database.as_posix()}"
    )
    created = await client.post(
        "/api/v1/assets/sources",
        json={
            "name": "本地业务库",
            "kind": "sqlite",
            "config": {
                "dsn_env": "IDCA_TEST_CONNECTOR_DSN",
                "max_tables": 10,
                "sample_rows": 2,
            },
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]
    assert created.json()["data"]["kind"] == "sqlite"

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
    assert result["assets_created"] == 2
    assert result["fields_created"] == 8
    assert result["sensitive_fields"] >= 1
    assert result["last_synced_at"] is not None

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
    assert detail.json()["data"]["source"]["status"] == "ready"

    data_map = await client.get(
        "/api/v1/assets/map", headers=auth_header(tokens["admin"])
    )
    assert data_map.status_code == 200, data_map.text
    entry = next(
        item
        for item in data_map.json()["data"]["sources"]
        if item["id"] == source_id
    )
    assert entry["field_count"] == 8
    assert {asset["name"] for asset in entry["assets"]} == {"customers", "orders"}
    customers = next(asset for asset in entry["assets"] if asset["name"] == "customers")
    assert customers["by_level"]["sensitive"] == 1
    assert customers["sensitive_ratio"] > 0

    audit = await client.get(
        "/api/v1/audit-logs",
        params={"event": "data_source_synced", "limit": 20},
        headers=auth_header(tokens["admin"]),
    )
    items = audit.json()["data"]["items"]
    assert any(item["detail"].get("source_id") == source_id for item in items)


async def test_connector_missing_env_marks_error(client, tokens, monkeypatch):
    monkeypatch.delenv("IDCA_TEST_MISSING_DSN", raising=False)
    created = await client.post(
        "/api/v1/assets/sources",
        json={
            "name": "缺配置库",
            "kind": "postgresql",
            "config": {"dsn_env": "IDCA_TEST_MISSING_DSN"},
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]

    synced = await client.post(
        f"/api/v1/assets/sources/{source_id}/sync",
        headers=auth_header(tokens["admin"]),
    )
    assert synced.status_code == 400
    assert "IDCA_TEST_MISSING_DSN" in synced.json()["message"]

    detail = await client.get(
        f"/api/v1/assets/sources/{source_id}", headers=auth_header(tokens["admin"])
    )
    assert detail.json()["data"]["source"]["status"] == "error"


async def test_connector_config_validation(client, tokens):
    response = await client.post(
        "/api/v1/assets/sources",
        json={"name": "空配置库", "kind": "postgresql", "config": {"dsn_env": ""}},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 400
    assert "dsn_env" in response.json()["message"]

    invalid = await client.post(
        "/api/v1/assets/sources",
        json={
            "name": "非法环境变量",
            "kind": "postgresql",
            "config": {"dsn_env": "lower-case"},
        },
        headers=auth_header(tokens["admin"]),
    )
    assert invalid.status_code == 400


async def test_batch_reclassification(client, tokens):
    source_id = await _source(client, tokens["admin"], "批量复核库")
    assert (await _import(client, tokens["admin"], source_id)).status_code == 200
    detail = await client.get(
        f"/api/v1/assets/sources/{source_id}", headers=auth_header(tokens["admin"])
    )
    fields = {
        field["name"]: field
        for asset in detail.json()["data"]["assets"]
        for field in asset["fields"]
    }
    target_ids = [fields["id_card"]["id"], fields["misc"]["id"]]

    response = await client.post(
        "/api/v1/assets/fields/decisions",
        json={"field_ids": target_ids, "level": "internal", "category": "内部编号"},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["updated"] == 2

    again = await client.get(
        f"/api/v1/assets/sources/{source_id}", headers=auth_header(tokens["admin"])
    )
    updated = {
        field["id"]: field
        for asset in again.json()["data"]["assets"]
        for field in asset["fields"]
    }
    for field_id in target_ids:
        classification = updated[field_id]["classification"]
        assert classification["level"] == "internal"
        assert classification["category"] == "内部编号"
        assert classification["source"] == "manual"
        assert classification["status"] == "confirmed"
        assert classification["reviewed_by"] == "admin@idca.local"

    # 重新导入不会覆盖批量确认结果
    assert (await _import(client, tokens["admin"], source_id)).status_code == 200
    after = await client.get(
        f"/api/v1/assets/sources/{source_id}", headers=auth_header(tokens["admin"])
    )
    after_fields = {
        field["id"]: field
        for asset in after.json()["data"]["assets"]
        for field in asset["fields"]
    }
    assert after_fields[target_ids[0]]["classification"]["level"] == "internal"

    audit = await client.get(
        "/api/v1/audit-logs",
        params={"event": "data_fields_reclassified_batch", "limit": 20},
        headers=auth_header(tokens["admin"]),
    )
    items = audit.json()["data"]["items"]
    assert any(item["detail"].get("updated") == 2 for item in items)


async def test_batch_reclassification_rejects_foreign_field(client, session, tokens):
    source = DataSource(tenant_id=TENANT_B, name="他人库", kind="manual")
    session.add(source)
    await session.flush()
    asset = DataAsset(tenant_id=TENANT_B, source_id=source.id, name="他人表")
    session.add(asset)
    await session.flush()
    field = DataField(tenant_id=TENANT_B, asset_id=asset.id, name="foreign_field")
    session.add(field)
    await session.commit()

    own_source = await _source(client, tokens["admin"], "越权校验库")
    assert (await _import(client, tokens["admin"], own_source)).status_code == 200
    own = await client.get(
        f"/api/v1/assets/sources/{own_source}", headers=auth_header(tokens["admin"])
    )
    own_field_id = own.json()["data"]["assets"][0]["fields"][0]["id"]

    response = await client.post(
        "/api/v1/assets/fields/decisions",
        json={"field_ids": [own_field_id, field.id], "level": "public"},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 404

    # 整批拒绝：自己的字段也不能被改
    check = await client.get(
        f"/api/v1/assets/sources/{own_source}", headers=auth_header(tokens["admin"])
    )
    still = check.json()["data"]["assets"][0]["fields"][0]["classification"]
    assert still["source"] == "rule"
    assert still["status"] == "auto"

    too_many = await client.post(
        "/api/v1/assets/fields/decisions",
        json={"field_ids": [str(uuid4()) for _ in range(101)], "level": "public"},
        headers=auth_header(tokens["admin"]),
    )
    assert too_many.status_code == 422


async def test_export_fields_csv(client, tokens):
    source_id = await _source(client, tokens["admin"], "导出台账库")
    assert (await _import(client, tokens["admin"], source_id)).status_code == 200

    response = await client.get(
        "/api/v1/assets/fields/export",
        params={"level": "unknown", "source_id": source_id},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    text = response.text
    assert text.startswith("\ufeff")
    lines = text.lstrip("\ufeff").splitlines()
    assert lines[0].startswith("数据源,资产,字段")
    assert any(",misc," in line and "待确认" in line for line in lines[1:])
    assert all("待确认" in line for line in lines[1:])

    audit = await client.get(
        "/api/v1/audit-logs",
        params={"event": "data_fields_exported", "limit": 20},
        headers=auth_header(tokens["admin"]),
    )
    items = audit.json()["data"]["items"]
    assert any(item["detail"].get("source_id") == source_id for item in items)

    forbidden = await client.get(
        "/api/v1/assets/fields/export", headers=auth_header(tokens["reviewer"])
    )
    assert forbidden.status_code == 403


async def test_field_pagination_and_map_fields(client, tokens):
    source_id = await _source(client, tokens["admin"], "分页与热力库")
    assert (await _import(client, tokens["admin"], source_id)).status_code == 200

    first = await client.get(
        "/api/v1/assets/fields",
        params={"source_id": source_id, "limit": 2, "offset": 0},
        headers=auth_header(tokens["admin"]),
    )
    assert first.status_code == 200, first.text
    assert first.json()["data"]["total"] == 5
    assert len(first.json()["data"]["items"]) == 2

    last = await client.get(
        "/api/v1/assets/fields",
        params={"source_id": source_id, "limit": 2, "offset": 4},
        headers=auth_header(tokens["admin"]),
    )
    assert len(last.json()["data"]["items"]) == 1

    detail = await client.get(
        f"/api/v1/assets/sources/{source_id}", headers=auth_header(tokens["admin"])
    )
    users = next(
        asset for asset in detail.json()["data"]["assets"] if asset["name"] == "users"
    )
    filtered = await client.get(
        "/api/v1/assets/fields",
        params={"asset_id": users["id"], "limit": 20},
        headers=auth_header(tokens["admin"]),
    )
    body = filtered.json()["data"]
    assert body["total"] == 4
    assert all(item["asset_name"] == "users" for item in body["items"])

    exported = await client.get(
        "/api/v1/assets/fields/export",
        params={"asset_id": users["id"]},
        headers=auth_header(tokens["admin"]),
    )
    lines = exported.text.lstrip("\ufeff").splitlines()
    assert len(lines) == 5
    assert all(",users," in line for line in lines[1:])

    data_map = await client.get(
        "/api/v1/assets/map", headers=auth_header(tokens["admin"])
    )
    entry = next(
        item for item in data_map.json()["data"]["sources"] if item["id"] == source_id
    )
    heat_asset = next(asset for asset in entry["assets"] if asset["name"] == "users")
    assert len(heat_asset["fields"]) == 4
    assert {field["level"] for field in heat_asset["fields"]} >= {"sensitive", "personal"}
    assert data_map.json()["data"]["fields_truncated"] is False


async def test_incremental_sync_skips_and_prunes(client, tokens, tmp_path, monkeypatch):
    database = tmp_path / "incremental.db"
    _sqlite_source(database)
    monkeypatch.setenv(
        "IDCA_TEST_INCREMENTAL_DSN", f"sqlite:///{database.as_posix()}"
    )
    created = await client.post(
        "/api/v1/assets/sources",
        json={
            "name": "增量同步库",
            "kind": "sqlite",
            "config": {
                "dsn_env": "IDCA_TEST_INCREMENTAL_DSN",
                "max_tables": 10,
                "sample_rows": 2,
            },
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]

    async def sync() -> dict:
        response = await client.post(
            f"/api/v1/assets/sources/{source_id}/sync",
            headers=auth_header(tokens["admin"]),
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]

    first = await sync()
    assert first["fields_created"] == 8
    assert first["tables_skipped"] == 0
    assert first["trigger"] == "manual"

    # 结构未变：两张表都跳过采样与写入
    second = await sync()
    assert second["tables_skipped"] == 2
    assert second["assets_created"] == 0
    assert second["fields_created"] == 0
    assert second["fields_updated"] == 0

    def execute(statement: str) -> None:
        connection = sqlite3.connect(database)
        connection.execute(statement)
        connection.commit()
        connection.close()

    # 新增列只让 customers 变化，orders 仍跳过
    execute("ALTER TABLE customers ADD COLUMN email TEXT")
    third = await sync()
    assert third["fields_created"] == 1
    assert third["tables_skipped"] == 1

    # 删除列：该表已不存在的字段连带分级一起清理
    execute("ALTER TABLE customers DROP COLUMN note")
    fourth = await sync()
    assert fourth["fields_removed"] == 1
    assert fourth["tables_skipped"] == 1

    # 远端删表：资产与字段一并清理
    execute("DROP TABLE orders")
    fifth = await sync()
    assert fifth["assets_removed"] == 1
    assert fifth["fields_removed"] == 3
    assert fifth["tables_skipped"] == 1

    detail = await client.get(
        f"/api/v1/assets/sources/{source_id}", headers=auth_header(tokens["admin"])
    )
    payload = detail.json()["data"]
    assert [asset["name"] for asset in payload["assets"]] == ["customers"]
    assert payload["source"]["field_count"] == 5


async def test_scheduled_sync_due_and_audit(client, tokens, session, tmp_path, monkeypatch):
    database = tmp_path / "scheduled.db"
    _sqlite_source(database)
    monkeypatch.setenv("IDCA_TEST_SCHEDULED_DSN", f"sqlite:///{database.as_posix()}")
    created = await client.post(
        "/api/v1/assets/sources",
        json={
            "name": "定时同步库",
            "kind": "sqlite",
            "config": {
                "dsn_env": "IDCA_TEST_SCHEDULED_DSN",
                "max_tables": 10,
                "sample_rows": 1,
                "sync_interval_minutes": 1,
            },
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]
    assert created.json()["data"]["config"]["sync_interval_minutes"] == 1

    # 从未尝试过的源立即到期
    assert await run_due_sources() == 1
    detail = await client.get(
        f"/api/v1/assets/sources/{source_id}", headers=auth_header(tokens["admin"])
    )
    source = detail.json()["data"]["source"]
    assert source["status"] == "ready"
    assert source["last_synced_at"] is not None
    assert source["last_attempt_at"] is not None

    # 刚同步过：未到下一间隔，不再执行
    assert await run_due_sources() == 0

    # 回拨上次尝试时刻后重新到期
    record = await session.get(DataSource, source_id)
    record.last_attempt_at = datetime.now(UTC) - timedelta(minutes=2)
    await session.commit()
    assert await run_due_sources() == 1

    audit = await client.get(
        "/api/v1/audit-logs",
        params={"event": "data_source_synced", "limit": 20},
        headers=auth_header(tokens["admin"]),
    )
    items = audit.json()["data"]["items"]
    assert any(
        item["detail"].get("source_id") == source_id
        and item["detail"].get("trigger") == "auto"
        for item in items
    )


async def test_export_data_map(client, tokens, session):
    source_id = await _source(client, tokens["admin"], "地图导出库")
    assert (await _import(client, tokens["admin"], source_id)).status_code == 200

    exported = await client.get(
        "/api/v1/assets/map/export", headers=auth_header(tokens["admin"])
    )
    assert exported.status_code == 200, exported.text
    assert exported.headers["content-type"].startswith("text/csv")
    lines = exported.text.lstrip("\ufeff").splitlines()
    assert lines[0].startswith("数据源,数据源类型,资产,字段数")
    assert any("地图导出库" in line for line in lines[1:])

    excel = await client.get(
        "/api/v1/assets/map/export",
        params={"format": "xlsx"},
        headers=auth_header(tokens["admin"]),
    )
    assert excel.status_code == 200
    assert excel.content[:2] == b"PK"
    sheet = load_workbook(io.BytesIO(excel.content))["数据地图"]
    header = [cell.value for cell in sheet[1]]
    assert header == [
        "数据源",
        "数据源类型",
        "资产",
        "字段数",
        "公开",
        "内部",
        "个人",
        "敏感",
        "未知",
        "敏感占比",
    ]

    field_export = await client.get(
        "/api/v1/assets/map/export",
        params={"granularity": "field", "keyword": "phone"},
        headers=auth_header(tokens["admin"]),
    )
    assert field_export.status_code == 200, field_export.text
    field_lines = field_export.text.lstrip("\ufeff").splitlines()
    assert field_lines[0].startswith("数据源,资产,字段,类型")
    assert len(field_lines) >= 2
    assert any("地图导出库" in line and "phone" in line for line in field_lines[1:])
    # 字段明细只导出名称命中关键字的字段
    assert all("phone" in line for line in field_lines[1:])

    field_excel = await client.get(
        "/api/v1/assets/map/export",
        params={"granularity": "field", "format": "xlsx", "keyword": "phone"},
        headers=auth_header(tokens["admin"]),
    )
    assert field_excel.status_code == 200
    field_sheet = load_workbook(io.BytesIO(field_excel.content))["数据地图字段明细"]
    assert field_sheet.max_row >= 2
    assert field_sheet.cell(row=1, column=1).value == "数据源"
    assert all(
        "phone" in str(field_sheet.cell(row=index, column=3).value)
        for index in range(2, field_sheet.max_row + 1)
    )

    rows, total = await list_audit_logs(
        session, TENANT_A, event="data_map_exported", limit=10
    )
    assert total >= 4
    assert {row.detail["format"] for row in rows} >= {"csv", "xlsx"}
    assert any(
        row.detail.get("granularity") == "field"
        and row.detail.get("keyword") == "phone"
        and row.detail.get("fields", 0) >= 1
        for row in rows
    )


async def test_export_fields_excel(client, tokens):
    source_id = await _source(client, tokens["admin"], "Excel 台账库")
    assert (await _import(client, tokens["admin"], source_id)).status_code == 200

    response = await client.get(
        "/api/v1/assets/fields/export",
        params={"format": "xlsx", "source_id": source_id},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    workbook = load_workbook(io.BytesIO(response.content))
    sheet = workbook["分级台账"]
    header = [cell.value for cell in sheet[1]]
    assert header[:3] == ["数据源", "资产", "字段"]
    rows = [
        [cell.value for cell in row]
        for row in sheet.iter_rows(min_row=2)
    ]
    misc = next(row for row in rows if row[2] == "misc")
    assert misc[6] == "待确认"
    assert misc[5] == "h****"
    assert sheet.freeze_panes == "A2"

    audit = await client.get(
        "/api/v1/audit-logs",
        params={"event": "data_fields_exported", "limit": 20},
        headers=auth_header(tokens["admin"]),
    )
    items = audit.json()["data"]["items"]
    assert any(
        item["detail"].get("source_id") == source_id
        and item["detail"].get("format") == "xlsx"
        for item in items
    )
