"""整改转派通知：转派时告知新责任人，仅调整期限不通知，失败留痕可重投。"""

from conftest import TENANT_A, auth_header
from sqlalchemy import select

from idca.domains.compliance import remediation_alerts
from idca.platform import email as email_channel
from idca.platform.audit import list_audit_logs
from idca.platform.config import get_settings
from idca.platform.models import AlertDelivery

TASK_PATH = "/api/v1/remediation/tasks"


def _payload(**overrides) -> dict:
    base = {
        "title": "转派通知",
        "source": "manual",
        "severity": "high",
        "owner_email": "old@idca.local",
        "due_at": "2026-12-20T10:00:00+08:00",
    }
    base.update(overrides)
    return base


async def _create(client, tokens, **overrides) -> str:
    response = await client.post(
        TASK_PATH, json=_payload(**overrides), headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def _patch(client, tokens, task_id: str, **body) -> dict:
    response = await client.patch(
        f"{TASK_PATH}/{task_id}", json=body, headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _deliveries(session, task_id: str) -> list[AlertDelivery]:
    return list(
        await session.scalars(
            select(AlertDelivery).where(AlertDelivery.related_id == task_id)
        )
    )


async def _notify_audits(session, task_id: str, event: str) -> list:
    rows, _ = await list_audit_logs(session, TENANT_A, event=event, limit=50)
    return [row for row in rows if row.detail.get("task_id") == task_id]


async def test_transfer_notifies_new_owner_via_webhook(client, tokens, session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "remediation_alert_webhook_url", "https://hook.example.com/remediation"
    )
    monkeypatch.setattr(settings, "remediation_alert_recipients", "lead@idca.local")
    task_id = await _create(client, tokens)

    sent: list[dict] = []

    async def fake_send(payload: dict) -> bool:
        sent.append(payload)
        return True

    monkeypatch.setattr(remediation_alerts, "send_alert", fake_send)

    data = await _patch(client, tokens, task_id, owner_email="new@idca.local", note="转交")
    assert data["owner_email"] == "new@idca.local"

    assert len(sent) == 1
    payload = sent[0]
    assert payload["event"] == "remediation_task_transferred"
    assert payload["previous_owner"] == "old@idca.local"
    assert payload["actor_email"] == "reviewer@idca.local"
    assert payload["owner_email"] == "new@idca.local"
    assert payload["recipients"] == ["lead@idca.local"]
    assert payload["task_id"] == task_id

    rows = await _deliveries(session, task_id)
    assert len(rows) == 1
    assert rows[0].channel == "webhook"
    assert rows[0].status == "sent"
    assert rows[0].event == "remediation_task_transferred"
    assert rows[0].target == "https://hook.example.com/remediation"

    audits = await _notify_audits(session, task_id, "remediation_task_notified")
    assert audits
    assert audits[0].detail["notify_event"] == "remediation_task_transferred"
    assert audits[0].detail["channels"] == {"webhook": True}
    assert audits[0].detail["previous_owner"] == "old@idca.local"
    assert audits[0].actor_email == "reviewer@idca.local"


async def test_due_only_or_same_owner_change_does_not_notify(client, tokens, session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "remediation_alert_webhook_url", "https://hook.example.com/remediation"
    )
    task_id = await _create(client, tokens)

    sent: list[dict] = []

    async def fake_send(payload: dict) -> bool:
        sent.append(payload)
        return True

    monkeypatch.setattr(remediation_alerts, "send_alert", fake_send)

    await _patch(client, tokens, task_id, due_at="2026-12-28T18:00:00+08:00")
    # 显式传回原责任人（配合期限调整构成有效变更）也不应触发转派通知
    await _patch(
        client,
        tokens,
        task_id,
        owner_email="old@idca.local",
        due_at="2026-12-29T18:00:00+08:00",
    )

    assert sent == []
    assert await _deliveries(session, task_id) == []
    assert await _notify_audits(session, task_id, "remediation_task_notified") == []
    assert await _notify_audits(session, task_id, "remediation_task_notify_failed") == []


async def test_transfer_email_goes_to_new_owner_not_configured_recipients(
    client, tokens, session, monkeypatch
):
    settings = get_settings()
    monkeypatch.setattr(settings, "remediation_alert_webhook_url", "")
    monkeypatch.setattr(settings, "remediation_alert_recipients", "lead@idca.local")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_from", "idca@idca.local")
    task_id = await _create(client, tokens)

    sent: list[tuple[list[str], str, str]] = []

    def fake_sync(recipients: list[str], subject: str, body: str) -> None:
        sent.append((recipients, subject, body))

    monkeypatch.setattr(email_channel, "_send_sync", fake_sync)

    await _patch(client, tokens, task_id, owner_email="new@idca.local")

    assert len(sent) == 1
    recipients, subject, body = sent[0]
    assert recipients == ["new@idca.local"]
    assert subject.startswith("[IDCA] remediation_task_transferred")
    assert task_id in body
    assert "old@idca.local" in body

    rows = await _deliveries(session, task_id)
    assert len(rows) == 1
    assert rows[0].channel == "email"
    assert rows[0].status == "sent"
    assert rows[0].target == "new@idca.local"
    assert rows[0].next_attempt_at is None

    audits = await _notify_audits(session, task_id, "remediation_task_notified")
    assert audits
    assert audits[0].detail["channels"] == {"email": True}
    assert audits[0].detail["email_recipients"] == ["new@idca.local"]


async def test_transfer_both_channels_recorded(client, tokens, session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "remediation_alert_webhook_url", "https://hook.example.com/remediation"
    )
    monkeypatch.setattr(settings, "remediation_alert_recipients", "")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_from", "idca@idca.local")
    task_id = await _create(client, tokens)

    async def fake_send(payload: dict) -> bool:
        return True

    def fake_sync(recipients: list[str], subject: str, body: str) -> None:
        return None

    monkeypatch.setattr(remediation_alerts, "send_alert", fake_send)
    monkeypatch.setattr(email_channel, "_send_sync", fake_sync)

    await _patch(client, tokens, task_id, owner_email="new@idca.local")

    rows = await _deliveries(session, task_id)
    assert {row.channel for row in rows} == {"webhook", "email"}
    assert all(row.status == "sent" for row in rows)

    audits = await _notify_audits(session, task_id, "remediation_task_notified")
    assert audits
    assert audits[0].detail["channels"] == {"webhook": True, "email": True}


async def test_notify_failure_keeps_transfer_and_records_failed_delivery(
    client, tokens, session, monkeypatch
):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "remediation_alert_webhook_url", "https://hook.example.com/remediation"
    )
    task_id = await _create(client, tokens)

    async def failing_send(payload: dict) -> bool:
        return False

    monkeypatch.setattr(remediation_alerts, "send_alert", failing_send)

    data = await _patch(client, tokens, task_id, owner_email="new@idca.local")
    # 通知失败不影响转派本身
    assert data["owner_email"] == "new@idca.local"

    rows = await _deliveries(session, task_id)
    assert len(rows) == 1
    assert rows[0].channel == "webhook"
    assert rows[0].status == "failed"
    assert rows[0].next_attempt_at is not None

    failed = await _notify_audits(session, task_id, "remediation_task_notify_failed")
    assert failed
    assert failed[0].detail["notify_event"] == "remediation_task_transferred"
    assert failed[0].detail["channels"] == {"webhook": False}


async def test_no_channel_configured_stays_silent(client, tokens, session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "remediation_alert_webhook_url", "")
    monkeypatch.setattr(settings, "smtp_host", "")
    task_id = await _create(client, tokens)

    data = await _patch(client, tokens, task_id, owner_email="new@idca.local")
    assert data["owner_email"] == "new@idca.local"

    assert await _deliveries(session, task_id) == []
    assert await _notify_audits(session, task_id, "remediation_task_notified") == []
    assert await _notify_audits(session, task_id, "remediation_task_notify_failed") == []