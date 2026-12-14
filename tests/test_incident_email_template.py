"""安全事件通知邮件模板：设置读写、占位符校验与通知渲染（CR-20261214-299）。"""

from datetime import UTC, datetime

from conftest import TENANT_A, auth_header

from idca.platform.audit import list_audit_logs
from idca.platform.config import get_settings

TEMPLATE_PATH = "/api/v1/settings/incident-email-template"
INCIDENT_PATH = "/api/v1/incidents"


async def _read(client, token: str) -> dict:
    response = await client.get(TEMPLATE_PATH, headers=auth_header(token))
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _write(client, token: str, payload: dict):
    return await client.put(TEMPLATE_PATH, json=payload, headers=auth_header(token))


async def _create_incident(client, tokens) -> str:
    response = await client.post(
        INCIDENT_PATH,
        json={
            "title": "模板渲染事件",
            "discovered_at": datetime.now(UTC).isoformat(),
            "categories": ["账号信息"],
            "affected_count": 150,
            "severity": "medium",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def test_default_template_and_permissions(client, tokens):
    data = await _read(client, tokens["reviewer"])
    assert data["template"] is None
    assert "{{title}}" in data["effective"]["subject"]
    assert "{{affected_count}}" in data["effective"]["body"]
    assert data["defaults"] == data["effective"]
    assert "affected_count" in data["placeholders"]
    assert data["max_subject_length"] == 200
    assert data["max_body_length"] == 4000

    forbidden = await _write(
        client,
        tokens["reviewer"],
        {"template": {"subject": "x", "body": "y"}},
    )
    assert forbidden.status_code == 403


async def test_update_validate_clear_and_notify(client, tokens, session, monkeypatch):
    template = {
        "subject": "【自定义】{{title}}（{{severity}}）",
        "body": (
            "事件 {{title}} 影响 {{affected_count}} 人，类别 {{categories}}；"
            "单花括号 {按原文保留}。"
        ),
    }
    updated = await _write(client, tokens["admin"], {"template": template})
    assert updated.status_code == 200, updated.text
    data = updated.json()["data"]
    assert data["template"] == template
    assert data["effective"] == template

    rows, total = await list_audit_logs(
        session, TENANT_A, event="settings_updated", limit=10
    )
    assert total >= 1
    assert any(
        row.detail.get("section") == "incident_email_template" for row in rows
    )

    # 未知占位符 422，且不覆盖已保存模板
    unknown = await _write(
        client,
        tokens["admin"],
        {"template": {"subject": "x {{unknown}}", "body": "y"}},
    )
    assert unknown.status_code == 422
    assert "未知占位符" in unknown.json()["message"]

    # 通知使用租户模板渲染
    settings = get_settings()
    monkeypatch.setattr(settings, "incident_alert_webhook_url", "")
    monkeypatch.setattr(settings, "incident_alert_recipients", "ops@example.com")
    captured: dict[str, str] = {}

    async def fake_email(targets, subject, body):
        captured["subject"] = subject
        captured["body"] = body
        return True, ""

    monkeypatch.setattr("idca.platform.email.send_email", fake_email)
    incident_id = await _create_incident(client, tokens)
    sent = await client.post(
        f"{INCIDENT_PATH}/{incident_id}/notify",
        headers=auth_header(tokens["reviewer"]),
    )
    assert sent.status_code == 200, sent.text
    assert captured["subject"] == "【自定义】模板渲染事件（中危）"
    assert "影响 150 人" in captured["body"]
    assert "账号信息" in captured["body"]
    assert "{按原文保留}" in captured["body"]

    # 清除覆盖后回落内置默认
    cleared = await _write(client, tokens["admin"], {"template": None})
    assert cleared.status_code == 200, cleared.text
    cleared_data = cleared.json()["data"]
    assert cleared_data["template"] is None
    assert "{{title}}" in cleared_data["effective"]["subject"]


async def test_template_test_send(client, tokens, session, monkeypatch):
    template = {
        "subject": "测试：{{title}}",
        "body": "样例正文：{{affected_count}} 人 / {{categories}}",
    }
    saved = await _write(client, tokens["admin"], {"template": template})
    assert saved.status_code == 200, saved.text

    captured: dict[str, object] = {}

    async def fake_email(targets, subject, body):
        captured["targets"] = targets
        captured["subject"] = subject
        captured["body"] = body
        return True, ""

    monkeypatch.setattr("idca.platform.email.send_email", fake_email)
    response = await client.post(
        f"{TEMPLATE_PATH}/test",
        json={"to": "verify@example.com"},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["delivered"] is True
    assert data["error"] == ""
    assert captured["targets"] == ["verify@example.com"]
    assert captured["subject"] == "测试：模板测试事件"
    assert "150 人" in captured["body"]
    assert "账号信息、联系方式" in captured["body"]

    rows, total = await list_audit_logs(
        session, TENANT_A, event="incident_template_test_sent", limit=5
    )
    assert total >= 1
    assert rows[0].detail["to"] == "verify@example.com"
    assert rows[0].detail["delivered"] is True

    bad = await client.post(
        f"{TEMPLATE_PATH}/test",
        json={"to": "not-an-email"},
        headers=auth_header(tokens["admin"]),
    )
    assert bad.status_code == 422
    forbidden = await client.post(
        f"{TEMPLATE_PATH}/test",
        json={"to": "verify@example.com"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert forbidden.status_code == 403

    # 清理覆盖，避免影响后续使用事件通知的用例
    cleared = await _write(client, tokens["admin"], {"template": None})
    assert cleared.status_code == 200, cleared.text


async def test_template_preview(client, tokens):
    """预览用草稿渲染固定样例事件：不保存、不发送，未知占位符与空值 422。"""
    cleared = await _write(client, tokens["admin"], {"template": None})
    assert cleared.status_code == 200, cleared.text

    response = await client.post(
        f"{TEMPLATE_PATH}/preview",
        json={
            "subject": "预览：{{title}}（{{severity}}）",
            "body": "{{affected_count}} 人 / {{categories}}；单花括号 {按原文保留}。",
        },
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["subject"] == "预览：模板测试事件（高危）"
    assert "150 人" in data["body"]
    assert "账号信息、联系方式" in data["body"]
    assert "{按原文保留}" in data["body"]
    # 预览不落库：读取仍是未覆盖状态
    assert (await _read(client, tokens["admin"]))["template"] is None

    unknown = await client.post(
        f"{TEMPLATE_PATH}/preview",
        json={"subject": "x {{unknown}}", "body": "y"},
        headers=auth_header(tokens["admin"]),
    )
    assert unknown.status_code == 422
    assert "未知占位符" in unknown.json()["message"]

    empty = await client.post(
        f"{TEMPLATE_PATH}/preview",
        json={"subject": "", "body": "y"},
        headers=auth_header(tokens["admin"]),
    )
    assert empty.status_code == 422

    forbidden = await client.post(
        f"{TEMPLATE_PATH}/preview",
        json={"subject": "x", "body": "y"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert forbidden.status_code == 403
