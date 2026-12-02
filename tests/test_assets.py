"""数据资产分类分级：识别器与接口。"""

from conftest import auth_header

from idca.knowledge.classification import classify_field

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
