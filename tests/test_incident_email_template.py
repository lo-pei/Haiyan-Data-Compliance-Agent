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
    assert "{title}" in data["effective"]["subject"]
    assert "{affected_count}" in data["effective"]["body"]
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
        "subject": "【自定义】{title}（{severity}）",
        "body": "事件 {title} 影响 {affected_count} 人，类别 {categories}。",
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

    # 未知占位符与格式错误均 422，且不覆盖已保存模板
    unknown = await _write(
        client,
        tokens["admin"],
        {"template": {"subject": "x {unknown}", "body": "y"}},
    )
    assert unknown.status_code == 422
    assert "未知占位符" in unknown.json()["message"]
    malformed = await _write(
        client,
        tokens["admin"],
        {"template": {"subject": "x {", "body": "y"}},
    )
    assert malformed.status_code == 422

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

    # 清除覆盖后回落内置默认
    cleared = await _write(client, tokens["admin"], {"template": None})
    assert cleared.status_code == 200, cleared.text
    cleared_data = cleared.json()["data"]
    assert cleared_data["template"] is None
    assert "{title}" in cleared_data["effective"]["subject"]
