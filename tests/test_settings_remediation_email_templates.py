"""整改通知邮件模板：设置读写、占位符校验、租户隔离与通知路径渲染（CR-171）。"""

from datetime import UTC, datetime, timedelta

from conftest import TENANT_A, auth_header

from idca.domains.compliance import remediation_alerts
from idca.domains.compliance.remediation_watch import run_remediation_watch
from idca.platform import email as email_channel
from idca.platform.audit import list_audit_logs
from idca.platform.config import get_settings
from idca.platform.email import DEFAULT_EMAIL_TEMPLATES, email_content

TEMPLATES_PATH = "/api/v1/settings/remediation-email-templates"
TASK_PATH = "/api/v1/remediation/tasks"
REMINDED = "remediation_task_reminded"
ESCALATED = "remediation_task_escalated"
TRANSFERRED = "remediation_task_transferred"


async def _read(client, token: str) -> dict:
    response = await client.get(TEMPLATES_PATH, headers=auth_header(token))
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _write(client, token: str, payload: dict):
    return await client.put(TEMPLATES_PATH, json=payload, headers=auth_header(token))


async def _clear(client, token: str) -> None:
    response = await _write(client, token, {"templates": None})
    assert response.status_code == 200, response.text


async def _create_task(client, tokens, **overrides) -> str:
    payload = {
        "title": "邮件模板配置",
        "source": "manual",
        "severity": "high",
        "owner_email": "owner@idca.local",
        "due_at": "2026-12-20T10:00:00+08:00",
    }
    payload.update(overrides)
    response = await client.post(
        TASK_PATH, json=payload, headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


def _template(subject: str, body: str) -> dict:
    return {"subject": subject, "body": body}


async def test_unconfigured_tenant_follows_builtin_defaults(client, tokens):
    data = await _read(client, tokens["outsider"])
    assert data["templates"] is None
    assert data["events"] == [REMINDED, ESCALATED, TRANSFERRED]
    assert data["defaults"] == DEFAULT_EMAIL_TEMPLATES
    assert data["effective"] == DEFAULT_EMAIL_TEMPLATES
    assert set(data["placeholders"][REMINDED]) >= {"task_id", "title", "hours_left"}
    assert "overdue_hours" in data["placeholders"][ESCALATED]
    assert "previous_owner" in data["placeholders"][TRANSFERRED]
    assert data["max_subject_length"] == 200
    assert data["max_body_length"] == 4000


async def test_update_persists_partial_override(client, tokens):
    try:
        response = await _write(
            client,
            tokens["admin"],
            {
                "templates": {
                    TRANSFERRED: _template(
                        "[IDCA] 转派 {{task_id}}",
                        "新责任人：{{owner_email}}；原责任人：{{previous_owner}}",
                    )
                }
            },
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["templates"] is not None
        assert set(data["templates"]) == {TRANSFERRED}
        assert data["effective"][TRANSFERRED]["subject"] == "[IDCA] 转派 {{task_id}}"
        # 未列出的事件按内置默认模板合并
        assert data["effective"][REMINDED] == DEFAULT_EMAIL_TEMPLATES[REMINDED]
        assert data["updated_by"] == "admin@idca.local"
        assert data["updated_at"] is not None

        again = await _read(client, tokens["reviewer"])
        assert again["effective"][TRANSFERRED]["body"].startswith("新责任人")
    finally:
        await _clear(client, tokens["admin"])


async def test_override_is_tenant_scoped(client, tokens):
    try:
        await _write(
            client,
            tokens["admin"],
            {"templates": {REMINDED: _template("租户主题 {{title}}", "租户正文 {{task_id}}")}},
        )
        other = await _read(client, tokens["outsider"])
        assert other["templates"] is None
    finally:
        await _clear(client, tokens["admin"])


async def test_invalid_templates_rejected(client, tokens):
    unknown_event = await _write(
        client,
        tokens["admin"],
        {"templates": {"remediation_task_created": _template("a", "b")}},
    )
    assert unknown_event.status_code == 422, unknown_event.text

    unknown_placeholder = await _write(
        client,
        tokens["admin"],
        {"templates": {REMINDED: _template("主题 {{nope}}", "正文 {{task_id}}")}},
    )
    assert unknown_placeholder.status_code == 422, unknown_placeholder.text
    assert "不支持的占位符" in unknown_placeholder.text

    # 事件专有占位符不能跨事件使用：reminded 没有 overdue_hours
    cross_event = await _write(
        client,
        tokens["admin"],
        {"templates": {REMINDED: _template("主题 {{title}}", "正文 {{overdue_hours}}")}},
    )
    assert cross_event.status_code == 422, cross_event.text

    blank = await _write(
        client, tokens["admin"], {"templates": {REMINDED: _template("   ", "正文")}}
    )
    assert blank.status_code == 422, blank.text

    too_long = await _write(
        client, tokens["admin"], {"templates": {REMINDED: _template("x" * 201, "正文")}}
    )
    assert too_long.status_code == 422, too_long.text

    # 校验失败不会落库
    data = await _read(client, tokens["admin"])
    assert data["templates"] is None


async def test_clear_override_falls_back_to_defaults(client, tokens):
    try:
        await _write(
            client,
            tokens["admin"],
            {"templates": {REMINDED: _template("主题 {{title}}", "正文 {{task_id}}")}},
        )
        assert (await _read(client, tokens["admin"]))["templates"] is not None
    finally:
        await _clear(client, tokens["admin"])
    data = await _read(client, tokens["admin"])
    assert data["templates"] is None
    assert data["effective"] == DEFAULT_EMAIL_TEMPLATES


async def test_update_requires_settings_write(client, tokens):
    for key in ("reviewer", "auditor", "outsider"):
        response = await _write(
            client, tokens[key], {"templates": {REMINDED: _template("主题", "正文")}}
        )
        assert response.status_code == 403, f"{key}: {response.text}"
    # 只读角色仍可读取模板
    assert (await _read(client, tokens["reviewer"]))["events"]


async def test_update_writes_audit(client, tokens):
    try:
        await _write(
            client,
            tokens["admin"],
            {
                "templates": {
                    REMINDED: _template("主题", "正文 {{task_id}}"),
                    ESCALATED: _template("主题", "正文 {{task_id}}"),
                }
            },
        )
        response = await client.get(
            "/api/v1/audit-logs",
            headers=auth_header(tokens["admin"]),
            params={"event": "settings_updated", "limit": 20},
        )
        items = response.json()["data"]["items"]
        matched = [
            item
            for item in items
            if item["detail"].get("section") == "remediation_email_templates"
        ]
        assert matched
        assert matched[0]["detail"]["overridden"] is True
        assert matched[0]["detail"]["events"] == [ESCALATED, REMINDED]
        assert matched[0]["actor_email"] == "admin@idca.local"
    finally:
        await _clear(client, tokens["admin"])


def test_email_content_renders_templates_and_defaults():
    payload = remediation_alerts.build_payload(
        event=TRANSFERRED,
        tenant_id="tenant-1",
        task_id="task-1",
        title="数据盘点",
        status="open",
        severity="high",
        owner_email="new@idca.local",
        due_at=None,
        checked_at=datetime.now(UTC),
        recipients=["lead@idca.local"],
        previous_owner="old@idca.local",
        actor_email="admin@idca.local",
    )
    # 未传模板按内置默认渲染：主题与旧版一致，正文为可读中文
    subject, body = email_content(payload)
    assert subject == f"[IDCA] {TRANSFERRED}：数据盘点"
    assert "task-1" in body and "old@idca.local" in body

    custom = {
        TRANSFERRED: {
            "subject": "转派：{{title}}",
            "body": "{{task_id}} -> {{owner_email}}；原：{{previous_owner}}",
        }
    }
    subject, body = email_content(payload, custom)
    assert subject == "转派：数据盘点"
    assert body == "task-1 -> new@idca.local；原：old@idca.local"

    # 非模板化事件仍回落载荷 JSON 正文，与 Webhook 内容一致
    subject, body = email_content({"event": "law_source_failed", "title": "法规来源"})
    assert subject.startswith("[IDCA] law_source_failed")
    assert '"event": "law_source_failed"' in body


async def test_watch_email_uses_tenant_template(client, tokens, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "remediation_alert_webhook_url", "")
    monkeypatch.setattr(settings, "remediation_alert_recipients", "")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_from", "idca@idca.local")

    sent: list[tuple[list[str], str, str]] = []

    def fake_sync(recipients: list[str], subject: str, body: str) -> None:
        sent.append((recipients, subject, body))

    monkeypatch.setattr(email_channel, "_send_sync", fake_sync)
    try:
        # 清掉可能残留的租户接收人配置，确保邮件收件人回落责任人
        await client.put(
            "/api/v1/settings/remediation-alert-recipients",
            json={"by_severity": None},
            headers=auth_header(tokens["admin"]),
        )
        await _write(
            client,
            tokens["admin"],
            {
                "templates": {
                    ESCALATED: _template(
                        "[租户] 逾期：{{title}}",
                        "任务 {{task_id}} 逾期 {{overdue_hours}} 小时，责任人 {{owner_email}}",
                    )
                }
            },
        )
        task_id = await _create_task(
            client,
            tokens,
            title="租户模板升级",
            due_at=(datetime.now(UTC) - timedelta(hours=3)).isoformat(),
        )
        summary = await run_remediation_watch(reminder_hours=24)
        assert summary["escalated"] >= 1

        recipients, subject, body = next(item for item in sent if task_id in item[2])
        assert recipients == ["owner@idca.local"]
        assert subject == "[租户] 逾期：租户模板升级"
        assert f"任务 {task_id} 逾期" in body
        assert "责任人 owner@idca.local" in body
    finally:
        await _clear(client, tokens["admin"])


async def test_transfer_email_uses_tenant_template(client, tokens, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "remediation_alert_webhook_url", "")
    monkeypatch.setattr(settings, "remediation_alert_recipients", "")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_from", "idca@idca.local")

    sent: list[tuple[list[str], str, str]] = []

    def fake_sync(recipients: list[str], subject: str, body: str) -> None:
        sent.append((recipients, subject, body))

    monkeypatch.setattr(email_channel, "_send_sync", fake_sync)
    try:
        await _write(
            client,
            tokens["admin"],
            {
                "templates": {
                    TRANSFERRED: _template(
                        "[租户] 转派 {{title}}",
                        "{{task_id}}：{{previous_owner}} → {{owner_email}}（{{actor_email}}）",
                    )
                }
            },
        )
        task_id = await _create_task(client, tokens, title="租户模板转派")
        response = await client.patch(
            f"{TASK_PATH}/{task_id}",
            json={"owner_email": "new@idca.local"},
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 200, response.text

        recipients, subject, body = next(item for item in sent if task_id in item[2])
        assert recipients == ["new@idca.local"]
        assert subject == "[租户] 转派 租户模板转派"
        assert body == (
            f"{task_id}：owner@idca.local → new@idca.local（reviewer@idca.local）"
        )
    finally:
        await _clear(client, tokens["admin"])


async def test_template_preview_and_test_send(client, tokens, session, monkeypatch):
    """草稿预览按事件渲染样例；测试发送用生效模板并写审计。"""
    await _clear(client, tokens["admin"])

    preview = await client.post(
        f"{TEMPLATES_PATH}/preview",
        json={
            "event": REMINDED,
            "subject": "提醒：{{title}}",
            "body": "任务 {{task_id}} 剩余 {{hours_left}} 小时",
        },
        headers=auth_header(tokens["admin"]),
    )
    assert preview.status_code == 200, preview.text
    data = preview.json()["data"]
    assert data["subject"] == "提醒：样例整改任务"
    assert "11111111-1111-1111-1111-111111111111" in data["body"]
    assert "剩余 24 小时" in data["body"]
    # 预览不落库：读取仍是未覆盖
    assert (await _read(client, tokens["admin"]))["templates"] is None

    unknown = await client.post(
        f"{TEMPLATES_PATH}/preview",
        json={"event": REMINDED, "subject": "x {{unknown}}", "body": "y"},
        headers=auth_header(tokens["admin"]),
    )
    assert unknown.status_code == 422
    assert "不支持的占位符" in unknown.json()["message"]

    bad_event = await client.post(
        f"{TEMPLATES_PATH}/preview",
        json={"event": "not_exists", "subject": "x", "body": "y"},
        headers=auth_header(tokens["admin"]),
    )
    assert bad_event.status_code == 422
    assert "不支持的邮件模板事件" in bad_event.json()["message"]

    empty = await client.post(
        f"{TEMPLATES_PATH}/preview",
        json={"event": REMINDED, "subject": "", "body": "y"},
        headers=auth_header(tokens["admin"]),
    )
    assert empty.status_code == 422

    forbidden = await client.post(
        f"{TEMPLATES_PATH}/preview",
        json={"event": REMINDED, "subject": "x", "body": "y"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert forbidden.status_code == 403

    captured: dict[str, object] = {}

    async def fake_send(targets, subject, body):
        captured["targets"] = targets
        captured["subject"] = subject
        captured["body"] = body
        return True, ""

    monkeypatch.setattr("idca.platform.email.send_email", fake_send)
    sent = await client.post(
        f"{TEMPLATES_PATH}/test",
        json={"event": ESCALATED, "to": "verify@example.com"},
        headers=auth_header(tokens["admin"]),
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["data"]["delivered"] is True
    assert captured["targets"] == ["verify@example.com"]
    assert captured["subject"] == "[IDCA] remediation_task_escalated：样例整改任务"
    assert "逾期小时：6" in captured["body"]

    rows, total = await list_audit_logs(
        session, TENANT_A, event="remediation_template_test_sent", limit=5
    )
    assert total >= 1
    assert rows[0].detail["event"] == ESCALATED
    assert rows[0].detail["to"] == "verify@example.com"
    assert rows[0].detail["delivered"] is True

    bad_to = await client.post(
        f"{TEMPLATES_PATH}/test",
        json={"event": REMINDED, "to": "not-an-email"},
        headers=auth_header(tokens["admin"]),
    )
    assert bad_to.status_code == 422

    bad_test_event = await client.post(
        f"{TEMPLATES_PATH}/test",
        json={"event": "not_exists", "to": "verify@example.com"},
        headers=auth_header(tokens["admin"]),
    )
    assert bad_test_event.status_code == 422

    forbidden_test = await client.post(
        f"{TEMPLATES_PATH}/test",
        json={"event": REMINDED, "to": "verify@example.com"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert forbidden_test.status_code == 403