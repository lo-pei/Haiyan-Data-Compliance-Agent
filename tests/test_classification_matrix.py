"""分级矩阵模板：注册表、租户切换、导入与全量同步生效。"""

import sqlite3

from conftest import auth_header

from idca.knowledge.classification import (
    DEFAULT_MATRIX_ID,
    MATRIX_IDS,
    available_matrices,
    classify_field,
    matrix_info,
    normalize_matrix_id,
)

CSV = """asset,field,type,comment,sample
customers,device_id,string,,
customers,credit_score,string,征信评分,
customers,id_card,string,,
""".encode()


def test_builtin_matrix_templates_are_distinct():
    templates = available_matrices()
    assert [item["id"] for item in templates] == list(MATRIX_IDS)
    for item in templates:
        assert item["rule_count"] > 0
        assert item["version"]
        assert item["standard"]
    assert matrix_info("gb43697")["name"] == "数据分类分级（GB/T 43697-2024）"
    assert normalize_matrix_id("fancy") == DEFAULT_MATRIX_ID

    # 模板差异：设备标识、征信信息只在对应模板命中
    assert classify_field("device_id", matrix_id="gb43697").level == "personal"
    assert classify_field("device_id").level == "unknown"
    assert (
        classify_field("credit_score", "征信评分", matrix_id="finance-jrt0197").level
        == "sensitive"
    )
    assert classify_field("credit_score", "征信评分").level == "unknown"
    # 共用规则在各模板都生效（样例优先）
    assert (
        classify_field(
            "misc", samples=["110101199001011234"], matrix_id="finance-jrt0197"
        ).level
        == "sensitive"
    )


async def _read(client, token: str) -> dict:
    response = await client.get(
        "/api/v1/settings/classification", headers=auth_header(token)
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _write(client, token: str, matrix: str):
    return await client.put(
        "/api/v1/settings/classification",
        json={"matrix": matrix},
        headers=auth_header(token),
    )


async def test_classification_settings_switch_and_audit(client, tokens):
    default = await _read(client, tokens["admin"])
    assert default["matrix"] == DEFAULT_MATRIX_ID
    assert len(default["templates"]) == 3

    invalid = await _write(client, tokens["admin"], "fancy")
    assert invalid.status_code == 400
    assert "fancy" in invalid.json()["message"]

    for key in ("reviewer", "auditor", "outsider"):
        response = await _write(client, tokens[key], "gb43697")
        assert response.status_code == 403, f"{key}: {response.text}"

    try:
        switched = await _write(client, tokens["admin"], "gb43697")
        assert switched.status_code == 200, switched.text
        data = switched.json()["data"]
        assert data["matrix"] == "gb43697"
        assert data["standard"] == "GB/T 43697-2024"
        assert data["version"] == "2026.12.02"
        assert data["updated_by"] == "admin@idca.local"

        again = await _read(client, tokens["auditor"])
        assert again["matrix"] == "gb43697"

        stats = await client.get(
            "/api/v1/assets/stats", headers=auth_header(tokens["admin"])
        )
        assert stats.status_code == 200, stats.text
        stats_data = stats.json()["data"]
        assert stats_data["matrix_id"] == "gb43697"
        assert stats_data["matrix_name"] == data["name"]

        audit = await client.get(
            "/api/v1/audit-logs",
            params={"event": "classification_matrix_updated", "limit": 20},
            headers=auth_header(tokens["admin"]),
        )
        items = audit.json()["data"]["items"]
        matched = [
            item for item in items if item["detail"].get("matrix") == "gb43697"
        ]
        assert matched
        assert matched[0]["detail"]["previous"] == DEFAULT_MATRIX_ID
        assert matched[0]["actor_email"] == "admin@idca.local"
    finally:
        reset = await _write(client, tokens["admin"], DEFAULT_MATRIX_ID)
        assert reset.status_code == 200, reset.text


async def test_import_uses_tenant_matrix(client, tokens):
    created = await client.post(
        "/api/v1/assets/sources",
        json={"name": "矩阵切换库", "kind": "csv"},
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]

    async def import_and_read() -> dict[str, dict]:
        response = await client.post(
            f"/api/v1/assets/sources/{source_id}/import",
            files={"file": ("fields.csv", CSV, "text/csv")},
            headers=auth_header(tokens["admin"]),
        )
        assert response.status_code == 200, response.text
        detail = await client.get(
            f"/api/v1/assets/sources/{source_id}",
            headers=auth_header(tokens["admin"]),
        )
        return {
            field["name"]: field["classification"]
            for asset in detail.json()["data"]["assets"]
            for field in asset["fields"]
        }

    try:
        assert (await _write(client, tokens["admin"], "gb43697")).status_code == 200
        fields = await import_and_read()
        assert fields["device_id"]["level"] == "personal"
        assert fields["device_id"]["rule_id"] == "GB-DEVICE"
        assert fields["credit_score"]["level"] == "unknown"
        assert fields["id_card"]["level"] == "sensitive"

        assert (
            await _write(client, tokens["admin"], "finance-jrt0197")
        ).status_code == 200
        fields = await import_and_read()
        assert fields["credit_score"]["level"] == "sensitive"
        assert fields["credit_score"]["rule_id"] == "JR-CREDIT"
        assert fields["device_id"]["level"] == "unknown"
    finally:
        await _write(client, tokens["admin"], DEFAULT_MATRIX_ID)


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


async def test_full_sync_reclassifies_with_new_matrix(
    client, tokens, tmp_path, monkeypatch
):
    database = tmp_path / "matrix.db"
    _sqlite_source(database)
    monkeypatch.setenv("IDCA_TEST_MATRIX_DSN", f"sqlite:///{database.as_posix()}")
    created = await client.post(
        "/api/v1/assets/sources",
        json={
            "name": "矩阵全量同步库",
            "kind": "sqlite",
            "config": {
                "dsn_env": "IDCA_TEST_MATRIX_DSN",
                "max_tables": 10,
                "sample_rows": 1,
            },
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]

    async def sync(full: bool = False) -> dict:
        response = await client.post(
            f"/api/v1/assets/sources/{source_id}/sync",
            params={"full": "true"} if full else None,
            headers=auth_header(tokens["admin"]),
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]

    async def fields() -> dict[str, dict]:
        detail = await client.get(
            f"/api/v1/assets/sources/{source_id}",
            headers=auth_header(tokens["admin"]),
        )
        return {
            field["name"]: field["classification"]
            for asset in detail.json()["data"]["assets"]
            for field in asset["fields"]
        }

    try:
        first = await sync()
        assert first["tables_skipped"] == 0
        before = await fields()
        assert before["device_id"]["level"] == "unknown"
        assert before["credit_score"]["level"] == "unknown"

        assert (await _write(client, tokens["admin"], "gb43697")).status_code == 200
        # 增量同步跳过未变表，已有字段保持不变
        skipped = await sync()
        assert skipped["tables_skipped"] == 1
        assert (await fields())["device_id"]["level"] == "unknown"

        # 全量同步忽略指纹，按新矩阵重新识别
        refreshed = await sync(full=True)
        assert refreshed["tables_skipped"] == 0
        after = await fields()
        assert after["device_id"]["level"] == "personal"
        assert after["device_id"]["rule_id"] == "GB-DEVICE"

        assert (
            await _write(client, tokens["admin"], "finance-jrt0197")
        ).status_code == 200
        await sync(full=True)
        finance = await fields()
        assert finance["credit_score"]["level"] == "sensitive"
        assert finance["credit_score"]["rule_id"] == "JR-CREDIT"
    finally:
        await _write(client, tokens["admin"], DEFAULT_MATRIX_ID)


CUSTOM_CSV = """asset,field,type,comment,sample
customers,phone,string,,13800138000
customers,emp_no,string,员工工号,
""".encode()

CUSTOM_RULES = [
    {
        "id": "phone-internal",
        "name": "手机号按内部处理",
        "category": "联系方式",
        "level": "internal",
        "regex": "^138",
        "keywords": ["手机"],
    },
    {
        "id": "emp-no",
        "name": "内部工号",
        "category": "员工信息",
        "level": "internal",
        "keywords": ["工号"],
    },
]


async def test_custom_rules_override_builtin_and_record_matrix(client, tokens):
    created = await client.post(
        "/api/v1/assets/sources",
        json={"name": "自定义规则库", "kind": "csv"},
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]

    async def read_fields() -> dict[str, dict]:
        detail = await client.get(
            f"/api/v1/assets/sources/{source_id}",
            headers=auth_header(tokens["admin"]),
        )
        assert detail.status_code == 200, detail.text
        return {
            field["name"]: field["classification"]
            for asset in detail.json()["data"]["assets"]
            for field in asset["fields"]
        }

    try:
        saved = await client.put(
            "/api/v1/settings/classification",
            json={"matrix": DEFAULT_MATRIX_ID, "custom_rules": CUSTOM_RULES},
            headers=auth_header(tokens["admin"]),
        )
        assert saved.status_code == 200, saved.text
        data = saved.json()["data"]
        assert [rule["id"] for rule in data["custom_rules"]] == [
            "phone-internal",
            "emp-no",
        ]

        imported = await client.post(
            f"/api/v1/assets/sources/{source_id}/import",
            files={"file": ("fields.csv", CUSTOM_CSV, "text/csv")},
            headers=auth_header(tokens["admin"]),
        )
        assert imported.status_code == 200, imported.text

        fields = await read_fields()
        # 样例命中自定义正则：内置矩阵会判敏感，自定义规则优先判内部
        assert fields["phone"]["level"] == "internal"
        assert fields["phone"]["rule_id"] == "custom:phone-internal"
        assert fields["phone"]["category"] == "联系方式"
        assert fields["phone"]["matrix_id"] == DEFAULT_MATRIX_ID
        assert fields["phone"]["matrix_version"] == "2026.12.01"
        # 字段名命中自定义关键词
        assert fields["emp_no"]["level"] == "internal"
        assert fields["emp_no"]["rule_id"] == "custom:emp-no"

        # 不传 custom_rules 只切矩阵时，原规则保留
        switched = await client.put(
            "/api/v1/settings/classification",
            json={"matrix": "gb43697"},
            headers=auth_header(tokens["admin"]),
        )
        assert switched.status_code == 200, switched.text
        assert len(switched.json()["data"]["custom_rules"]) == 2

        # 清空数组表示删除全部自定义规则
        cleared = await client.put(
            "/api/v1/settings/classification",
            json={"matrix": DEFAULT_MATRIX_ID, "custom_rules": []},
            headers=auth_header(tokens["admin"]),
        )
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["data"]["custom_rules"] == []

        export = await client.get(
            "/api/v1/assets/fields/export",
            params={"format": "csv", "source_id": source_id},
            headers=auth_header(tokens["admin"]),
        )
        assert export.status_code == 200, export.text
        assert "分级矩阵" in export.text.splitlines()[0]
        assert "矩阵版本" in export.text.splitlines()[0]
    finally:
        await client.put(
            "/api/v1/settings/classification",
            json={"matrix": DEFAULT_MATRIX_ID, "custom_rules": []},
            headers=auth_header(tokens["admin"]),
        )


async def test_custom_rule_validation(client, tokens):
    base_rule = {
        "id": "rule-ok",
        "category": "自定义",
        "level": "internal",
        "keywords": ["工号"],
    }
    invalid_payloads = [
        {"custom_rules": [{**base_rule, "level": "secret"}]},
        {"custom_rules": [{**base_rule, "regex": "", "keywords": []}]},
        {"custom_rules": [{**base_rule, "id": "bad id"}]},
        {"custom_rules": [{**base_rule, "regex": "(["}]},
        {"custom_rules": [base_rule, base_rule]},
        {"custom_rules": [base_rule] * 21},
    ]
    for payload in invalid_payloads:
        response = await client.put(
            "/api/v1/settings/classification",
            json={"matrix": DEFAULT_MATRIX_ID, **payload},
            headers=auth_header(tokens["admin"]),
        )
        assert response.status_code == 422, f"{payload}: {response.text}"

