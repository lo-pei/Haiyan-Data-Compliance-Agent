"""整改提醒/升级的 Webhook 通知：配置开关、载荷字段、幂等与失败留痕。"""

from datetime import UTC, datetime, timedelta

from conftest import TENANT_A, auth_header

from idca.domains.compliance import remediation_alerts
from idca.domains.compliance.remediation_watch import run_remediation_watch
from idca.platform.audit import list_audit_logs
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory
from idca.platform.models import RemediationTask

TASK_PATH = "/api/v1/remediation/tasks"


def test_parse_recipients_dedupes_and_trims():
    assert remediation_alerts.parse_recipients(" a@x , b@y;c@z,,a@x ") == [
        "a@x",
        "b@y",
        "c@z",
    ]
    assert remediation_alerts.parse_recipients("") == []


async def test_send_alert_without_webhook_returns_false(monkeypatch):
    monkeypatch.setattr(get_settings(), "remediation_alert_webhook_url", "")
    assert await remediation_alerts.send_alert({"event": "remediation_task_reminded"}) is False


async def _create_task(client, tokens, **overrides) -> str:
    payload = {
        "title": "补充第三方共享的单独同意",
        "source": "review",
        "source_id": "review-001",
        "severity": "high",
        "owner_email": "owner@idca.local",
    }
    payload.update(overrides)
    response = await client.post(
        TASK_PATH, json=payload, headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def test_webhook_disabled_only_writes_audit(client, tokens, session, monkeypatch):
    monkeypatch.setattr(get_settings(), "remediation_alert_webhook_url", "")
    await _create_task(
        client,
        tokens,
        title="未配置通知",
        due_at=(datetime.now(UTC) - timedelta(hours=1)).isoformat(),
    )

    summary = await run_remediation_watch(reminder_hours=24)
    assert summary["escalated"] >= 1
    assert summary["notified"] == 0
    assert summary["notify_failed"] == 0

    _, notified_total = await list_audit_logs(
        session, TENANT_A, event="remediation_task_notified", limit=10
    )
    assert notified_total == 0


async def test_webhook_notifies_reminder_and_escalation_once(
    client, tokens, session, monkeypatch
):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "remediation_alert_webhook_url", "https://hook.example.com/remediation"
    )
    monkeypatch.setattr(
        settings, "remediation_alert_recipients", "lead@idca.local, owner@idca.local"
    )

    soon_id = await _create_task(
        client,
        tokens,
        title="临近到期",
        due_at=(datetime.now(UTC) + timedelta(hours=2)).isoformat(),
    )
    overdue_id = await _create_task(
        client,
        tokens,
        title="已逾期",
        due_at=(datetime.now(UTC) - timedelta(hours=4)).isoformat(),
    )

    sent: list[dict] = []

    async def fake_send(payload: dict) -> bool:
        sent.append(payload)
        return True

    monkeypatch.setattr(remediation_alerts, "send_alert", fake_send)

    summary = await run_remediation_watch(reminder_hours=24)
    assert summary["notified"] == 2
    assert summary["notify_failed"] == 0

    by_task = {item["task_id"]: item for item in sent}
    reminded = by_task[soon_id]
    assert reminded["event"] == "remediation_task_reminded"
    assert reminded["title"] == "临近到期"
    assert reminded["severity"] == "high"
    assert reminded["owner_email"] == "owner@idca.local"
    assert reminded["recipients"] == ["lead@idca.local", "owner@idca.local"]
    assert reminded["hours_left"] > 0
    assert reminded["overdue_hours"] is None
    assert reminded["due_at"]

    escalated = by_task[overdue_id]
    assert escalated["event"] == "remediation_task_escalated"
    assert escalated["overdue_hours"] > 0
    assert escalated["hours_left"] is None

    # 第二轮不再重复提醒/升级，也不再重复推送
    again = await run_remediation_watch(reminder_hours=24)
    assert again["reminded"] == 0
    assert again["escalated"] == 0
    assert again["notified"] == 0
    assert len(sent) == 2

    _, notified_total = await list_audit_logs(
        session, TENANT_A, event="remediation_task_notified", limit=10
    )
    assert notified_total >= 2


async def test_webhook_failure_keeps_task_state_and_records_audit(
    client, tokens, session, monkeypatch
):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "remediation_alert_webhook_url", "https://hook.example.com/remediation"
    )
    monkeypatch.setattr(settings, "remediation_alert_recipients", "")

    task_id = await _create_task(
        client,
        tokens,
        title="推送失败",
        due_at=(datetime.now(UTC) - timedelta(hours=1)).isoformat(),
    )

    async def failing_send(payload: dict) -> bool:
        return False

    monkeypatch.setattr(remediation_alerts, "send_alert", failing_send)

    summary = await run_remediation_watch(reminder_hours=24)
    assert summary["notified"] == 0
    assert summary["notify_failed"] >= 1

    # 任务状态与升级置位不受推送失败影响
    async with get_session_factory()() as db:
        row = await db.get(RemediationTask, task_id)
        assert row.escalated_at is not None
    detail = await client.get(
        f"{TASK_PATH}/{task_id}", headers=auth_header(tokens["reviewer"])
    )
    assert detail.status_code == 200
    assert detail.json()["data"]["status"] == "open"

    rows, failed_total = await list_audit_logs(
        session, TENANT_A, event="remediation_task_notify_failed", limit=10
    )
    assert failed_total >= 1
    assert rows[0].detail["notify_event"] == "remediation_task_escalated"

    # 已置位的任务不会再次推送，也不会重复写失败审计
    again = await run_remediation_watch(reminder_hours=24)
    assert again["notify_failed"] == 0
