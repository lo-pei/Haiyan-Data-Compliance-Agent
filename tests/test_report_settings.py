from datetime import datetime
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


async def _completed_review(client, token: str) -> str:
    uploaded = await client.post(
        "/api/v1/documents",
        files={"file": ("branding.txt", POLICY, "text/plain")},
        headers=auth_header(token),
    )
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": uploaded.json()["data"]["id"]},
        headers=auth_header(token),
    )
    review_id = created.json()["data"]["id"]
    await wait_review(client, token, review_id)
    return review_id


async def test_template_branding_overrides_selected_template_only(client, tokens):
    response = await _write(
        client,
        tokens["admin"],
        {
            "report_org_name": "示例科技有限公司",
            "report_title": "通用审查报告",
            "report_confidential": "通用保密声明",
            "default_template": "standard",
            "template_branding": {
                "audit": {
                    "title": "监管举证专用标题",
                    "confidential": "监管报送专用声明",
                }
            },
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    # GET 返回原始覆盖值，页面据此回填
    assert data["template_branding"]["audit"]["title"] == "监管举证专用标题"

    review_id = await _completed_review(client, tokens["reviewer"])

    async def export(template: str) -> str:
        result = await client.get(
            f"/api/v1/reviews/{review_id}/report",
            params={"format": "md", "template": template},
            headers=auth_header(tokens["reviewer"]),
        )
        assert result.status_code == 200, result.text
        return result.text

    audit_text = await export("audit")
    assert "监管举证专用标题" in audit_text
    assert "监管报送专用声明" in audit_text

    standard_text = await export("standard")
    assert "通用审查报告" in standard_text
    assert "通用保密声明" in standard_text
    assert "监管举证专用标题" not in standard_text

    executive_text = await export("executive")
    assert "通用审查报告（管理层摘要）" in executive_text

    # 清空全部覆盖后回到全局默认（同时避免影响其他测试对默认抬头的断言）
    cleared = await _write(
        client,
        tokens["admin"],
        {
            "report_org_name": "",
            "report_title": "",
            "report_confidential": "",
            "default_template": "standard",
            "template_branding": {},
        },
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["template_branding"] == {}
    assert "监管举证专用标题" not in await export("audit")


async def test_invalid_template_branding_key_rejected(client, tokens):
    response = await _write(
        client,
        tokens["admin"],
        {
            "report_org_name": "",
            "report_title": "",
            "report_confidential": "",
            "default_template": "standard",
            "template_branding": {"fancy": {"title": "非法模板", "confidential": ""}},
        },
    )
    assert response.status_code == 422


async def test_report_export_writes_audit(client, tokens):
    review_id = await _completed_review(client, tokens["reviewer"])
    response = await client.get(
        f"/api/v1/reviews/{review_id}/report",
        params={"format": "docx", "template": "standard"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text

    audit = await client.get(
        "/api/v1/audit-logs",
        headers=auth_header(tokens["admin"]),
        params={"event": "report_exported", "limit": 50},
    )
    assert audit.status_code == 200, audit.text
    items = audit.json()["data"]["items"]
    matched = [item for item in items if item["detail"].get("review_id") == review_id]
    assert matched
    assert matched[0]["detail"]["format"] == "docx"
    assert matched[0]["detail"]["template"] == "standard"
    assert matched[0]["actor_email"] == "reviewer@idca.local"


async def test_stats_reports_export_metrics(client, tokens):
    review_id = await _completed_review(client, tokens["reviewer"])
    response = await client.get(
        f"/api/v1/reviews/{review_id}/report",
        params={"format": "md", "template": "audit"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text

    stats = await client.get(
        "/api/v1/reviews/stats", headers=auth_header(tokens["reviewer"])
    )
    assert stats.status_code == 200, stats.text
    data = stats.json()["data"]
    assert data["report_exports_24h"] >= 1
    assert data["report_exports_by_template"]["audit"] >= 1

    # 趋势固定 7 个自然日、升序，最后一天是今天（服务器本地时区）且至少计到本次导出
    trend = data["report_exports_trend"]
    assert len(trend) == 7
    dates = [point["date"] for point in trend]
    assert dates == sorted(dates)
    assert dates[-1] == datetime.now().astimezone().date().isoformat()
    assert trend[-1]["count"] >= 1

    # 阈值默认 0：关闭告警
    assert data["report_export_alert"] == {
        "threshold": 0,
        "count": data["report_exports_24h"],
        "triggered": False,
    }


async def test_export_alert_triggers_at_threshold(client, tokens, monkeypatch):
    review_id = await _completed_review(client, tokens["reviewer"])
    response = await client.get(
        f"/api/v1/reviews/{review_id}/report",
        params={"format": "md"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text

    monkeypatch.setattr(get_settings(), "report_export_alert_threshold", 1)
    stats = await client.get(
        "/api/v1/reviews/stats", headers=auth_header(tokens["reviewer"])
    )
    assert stats.status_code == 200, stats.text
    alert = stats.json()["data"]["report_export_alert"]
    assert alert["threshold"] == 1
    assert alert["count"] >= 1
    assert alert["triggered"] is True
