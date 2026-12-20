"""整改提醒/升级的 Webhook 通知：配置开关、载荷字段、幂等与失败留痕。"""

from datetime import UTC, datetime, timedelta

from conftest import TENANT_A, auth_header
from sqlalchemy import delete, select, update

from idca.domains.compliance import remediation_alerts
from idca.domains.compliance.remediation_watch import (
    claim_escalation,
    claim_reminder,
    run_remediation_watch,
)
from idca.platform import email as email_channel
from idca.platform.audit import list_audit_logs
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory
from idca.platform.models import AlertDelivery, RemediationTask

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
    task_id = await _create_task(
        client,
        tokens,
        title="未配置通知",
        due_at=(datetime.now(UTC) - timedelta(hours=1)).isoformat(),
    )

    summary = await run_remediation_watch(reminder_hours=24)
    assert summary["escalated"] >= 1
    assert summary["notified"] == 0
    assert summary["notify_failed"] == 0

    # 共享测试库中其他用例可能写通知审计，这里只看本任务
    rows, _ = await list_audit_logs(
        session, TENANT_A, event="remediation_task_notified", limit=50
    )
    assert all(row.detail.get("task_id") != task_id for row in rows)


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


def test_email_recipients_prefers_configured_then_owner(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "remediation_alert_recipients", "lead@idca.local;ops@idca.local")
    assert remediation_alerts.email_recipients("owner@idca.local") == [
        "lead@idca.local",
        "ops@idca.local",
    ]
    monkeypatch.setattr(settings, "remediation_alert_recipients", "")
    assert remediation_alerts.email_recipients("owner@idca.local") == ["owner@idca.local"]
    assert remediation_alerts.email_recipients("") == []


async def test_email_channel_notifies_and_records_delivery(
    client, tokens, session, monkeypatch
):
    settings = get_settings()
    monkeypatch.setattr(settings, "remediation_alert_webhook_url", "")
    monkeypatch.setattr(settings, "remediation_alert_recipients", "lead@idca.local")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_from", "idca@idca.local")

    sent: list[tuple[list[str], str, str]] = []

    def fake_sync(recipients: list[str], subject: str, body: str) -> None:
        sent.append((recipients, subject, body))

    monkeypatch.setattr(email_channel, "_send_sync", fake_sync)

    task_id = await _create_task(
        client,
        tokens,
        title="邮件提醒",
        due_at=(datetime.now(UTC) - timedelta(hours=2)).isoformat(),
    )

    summary = await run_remediation_watch(reminder_hours=24)
    assert summary["notified"] >= 1
    assert summary["notify_failed"] == 0
    assert sent
    recipients, subject, body = next(item for item in sent if task_id in item[2])
    assert recipients == ["lead@idca.local"]
    assert subject.startswith("[IDCA] remediation_task_escalated")
    assert task_id in body

    rows = list(
        await session.scalars(
            select(AlertDelivery).where(AlertDelivery.related_id == task_id)
        )
    )
    assert len(rows) == 1
    assert rows[0].channel == "email"
    assert rows[0].status == "sent"
    assert rows[0].target == "lead@idca.local"
    assert rows[0].next_attempt_at is None

    audits, total = await list_audit_logs(
        session, TENANT_A, event="remediation_task_notified", limit=10
    )
    assert total >= 1
    latest = next(
        row
        for row in audits
        if row.detail.get("notify_event") == "remediation_task_escalated"
    )
    assert latest.detail["channels"] == {"email": True}
    assert latest.detail["email_recipients"] == ["lead@idca.local"]


async def test_email_failure_is_recorded_for_retry(client, tokens, session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "remediation_alert_webhook_url", "")
    monkeypatch.setattr(settings, "remediation_alert_recipients", "")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_from", "idca@idca.local")

    def boom(recipients: list[str], subject: str, body: str) -> None:
        raise RuntimeError("连接超时")

    monkeypatch.setattr(email_channel, "_send_sync", boom)

    task_id = await _create_task(
        client,
        tokens,
        title="邮件发送失败",
        owner_email="owner@idca.local",
        due_at=(datetime.now(UTC) - timedelta(hours=1)).isoformat(),
    )
    summary = await run_remediation_watch(reminder_hours=24)
    assert summary["notified"] == 0
    assert summary["notify_failed"] >= 1

    rows = list(
        await session.scalars(
            select(AlertDelivery).where(AlertDelivery.related_id == task_id)
        )
    )
    assert len(rows) == 1
    assert rows[0].channel == "email"
    assert rows[0].status == "failed"
    assert rows[0].target == "owner@idca.local"
    assert "连接超时" in rows[0].last_error
    assert rows[0].next_attempt_at is not None

    failed, total = await list_audit_logs(
        session, TENANT_A, event="remediation_task_notify_failed", limit=10
    )
    assert total >= 1
    latest = next(
        row
        for row in failed
        if row.detail.get("notify_event") == "remediation_task_escalated"
    )
    assert latest.detail["channels"] == {"email": False}


async def test_claim_escalation_is_atomic(client, tokens, session):
    """条件更新领取：同一任务只有第一次领取成功，重复/并发领取不再命中（CR-327）。"""
    task_id = await _create_task(
        client,
        tokens,
        title="升级原子领取",
        due_at=(datetime.now(UTC) - timedelta(hours=1)).isoformat(),
    )
    now = datetime.now(UTC)
    assert await claim_escalation(session, task_id, now) is True
    assert await claim_escalation(session, task_id, now) is False
    async with get_session_factory()() as db:
        row = await db.get(RemediationTask, task_id)
        assert row.escalated_at is not None
        # 清理本用例数据，避免共享测试库按不同文件顺序运行时影响其它用例
        await db.execute(delete(RemediationTask).where(RemediationTask.id == task_id))
        await db.commit()


async def test_claim_reminder_skips_closed_and_escalated(client, tokens, session):
    """已关闭或已升级的任务不能被「提醒」领取（扫描与处理间隙的状态变化不会误通知）。"""
    now = datetime.now(UTC)
    closed_id = await _create_task(
        client,
        tokens,
        title="已关闭-不可领取",
        due_at=(now + timedelta(hours=2)).isoformat(),
    )
    async with get_session_factory()() as db:
        await db.execute(
            update(RemediationTask)
            .where(RemediationTask.id == closed_id)
            .values(status="closed")
        )
        await db.commit()
    assert await claim_reminder(session, closed_id, now) is False
    assert await claim_escalation(session, closed_id, now) is False

    escalated_id = await _create_task(
        client,
        tokens,
        title="已升级-不可再提醒",
        due_at=(now + timedelta(hours=2)).isoformat(),
    )
    assert await claim_escalation(session, escalated_id, now) is True
    assert await claim_reminder(session, escalated_id, now) is False
    # 清理本用例数据（closed 任务会破坏其它用例「closed 筛选为空」的断言）
    async with get_session_factory()() as db:
        await db.execute(
            delete(RemediationTask).where(
                RemediationTask.id.in_([closed_id, escalated_id])
            )
        )
        await db.commit()
