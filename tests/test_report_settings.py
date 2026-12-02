from urllib.parse import unquote

from conftest import auth_header, wait_review

from idca.platform.config import get_settings

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()


async def _read(client, token: str) -> dict:
    response = await client.get("/api/v1/settings/report", headers=auth_header(token))
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _write(client, token: str, payload: dict):
    return await client.put(
        "/api/v1/settings/report", json=payload, headers=auth_header(token)
    )


async def test_unconfigured_tenant_uses_global_defaults(client, tokens):
    data = await _read(client, tokens["outsider"])
    settings = get_settings()
    assert data["report_org_name"] == settings.report_org_name
    assert data["report_title"] == settings.report_title
    assert data["report_confidential"] == settings.report_confidential
    assert data["default_template"] == "standard"
    assert data["updated_at"] is None


async def test_update_persists_and_returns_effective_values(client, tokens):
    payload = {
        "report_org_name": "示例科技有限公司",
        "report_title": "数据合规审查报告（2026 年度）",
        "report_confidential": "仅供内部合规委员会",
        "default_template": "executive",
    }
    response = await _write(client, tokens["admin"], payload)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["report_org_name"] == payload["report_org_name"]
    assert data["default_template"] == "executive"
    assert data["updated_at"] is not None

    again = await _read(client, tokens["reviewer"])
    assert again["report_title"] == payload["report_title"]
    assert again["report_confidential"] == payload["report_confidential"]


async def test_report_uses_tenant_branding_and_default_template(client, tokens):
    await _write(
        client,
        tokens["admin"],
        {
            "report_org_name": "示例科技有限公司",
            "report_title": "数据合规审查报告（2026 年度）",
            "report_confidential": "仅供内部合规委员会",
            "default_template": "executive",
        },
    )
    uploaded = await client.post(
        "/api/v1/documents",
        files={"file": ("settings.txt", POLICY, "text/plain")},
        headers=auth_header(tokens["reviewer"]),
    )
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": uploaded.json()["data"]["id"]},
        headers=auth_header(tokens["reviewer"]),
    )
    review_id = created.json()["data"]["id"]
    await wait_review(client, tokens["reviewer"], review_id)

    # 不传 template：应使用租户默认模板，并带上租户抬头
    response = await client.get(
        f"/api/v1/reviews/{review_id}/report",
        params={"format": "md"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    assert "数据合规审查报告（2026 年度）" in response.text
    assert "仅供内部合规委员会" in response.text
    disposition = unquote(response.headers["content-disposition"])
    assert "管理层摘要" in disposition

    # 显式指定模板时以参数为准
    explicit = await client.get(
        f"/api/v1/reviews/{review_id}/report",
        params={"format": "md", "template": "audit"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert explicit.status_code == 200, explicit.text
    assert "监管举证报告" in unquote(explicit.headers["content-disposition"])


async def test_clear_falls_back_to_global_defaults(client, tokens):
    await _write(
        client,
        tokens["admin"],
        {
            "report_org_name": "临时机构",
            "report_title": "",
            "report_confidential": "",
            "default_template": "standard",
        },
    )
    response = await _write(
        client,
        tokens["admin"],
        {
            "report_org_name": "",
            "report_title": "",
            "report_confidential": "",
            "default_template": "standard",
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    settings = get_settings()
    assert data["report_org_name"] == settings.report_org_name
    assert data["report_title"] == settings.report_title


async def test_update_requires_settings_write(client, tokens):
    payload = {
        "report_org_name": "越权机构",
        "report_title": "",
        "report_confidential": "",
        "default_template": "standard",
    }
    for key in ("reviewer", "auditor", "outsider"):
        response = await _write(client, tokens[key], payload)
        assert response.status_code == 403, f"{key}: {response.text}"


async def test_invalid_template_rejected(client, tokens):
    response = await _write(
        client,
        tokens["admin"],
        {
            "report_org_name": "",
            "report_title": "",
            "report_confidential": "",
            "default_template": "fancy",
        },
    )
    assert response.status_code == 422


async def test_update_writes_audit(client, tokens):
    await _write(
        client,
        tokens["admin"],
        {
            "report_org_name": "审计验证机构",
            "report_title": "审计验证报告",
            "report_confidential": "内部",
            "default_template": "audit",
        },
    )
    response = await client.get(
        "/api/v1/audit-logs",
        headers=auth_header(tokens["admin"]),
        params={"event": "settings_updated", "limit": 20},
    )
    items = response.json()["data"]["items"]
    matched = [
        item for item in items if item["detail"].get("report_org_name") == "审计验证机构"
    ]
    assert matched
    assert matched[0]["detail"]["default_template"] == "audit"
    assert matched[0]["actor_email"] == "admin@idca.local"
