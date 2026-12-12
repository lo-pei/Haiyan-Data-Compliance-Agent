"""通知投递记录与失败重试：落库、退避、上限、dry-run 与整改/法规联动。"""

from datetime import UTC, datetime, timedelta

import pytest_asyncio
from conftest import TENANT_A, auth_header
from sqlalchemy import select

from idca.domains.compliance.remediation_watch import run_remediation_watch
from idca.domains.law import alerts as law_alerts
from idca.domains.law import watch as watch_service
from idca.platform.alert_delivery import (
    MAX_ATTEMPTS,
    RETRY_MAX_SECONDS,
    list_due,
    mark_attempt,
    record_delivery,
    retry_delay_seconds,
    retry_due,
    retry_one,
)
from idca.platform.config import get_settings
from idca.platform.models import AlertDelivery

TASK_PATH = "/api/v1/remediation/tasks"


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    from idca.platform.db import init_db

    await init_db()


def test_retry_delay_doubles_and_caps():
    assert retry_delay_seconds(0) == 0
    assert retry_delay_seconds(1) == 300
    assert retry_delay_seconds(2) == 600
    assert retry_delay_seconds(3) == 1200
    assert retry_delay_seconds(20) == RETRY_MAX_SECONDS


def test_retry_delay_jitter_is_deterministic_and_bounded():
    for seed in ("a", "b", "c"):
        first = retry_delay_seconds(2, jitter_ratio=0.1, seed=seed)
        again = retry_delay_seconds(2, jitter_ratio=0.1, seed=seed)
        assert first == again
        assert 540 <= first <= 660

    # 未失败不抖动；抖动后仍为正数且不突破封顶
    assert retry_delay_seconds(0, jitter_ratio=0.3, seed="x") == 0
    capped = retry_delay_seconds(20, jitter_ratio=0.3, seed="x")
    assert 0 < capped <= RETRY_MAX_SECONDS

    # 不同记录得到不同的重试时刻，避免同一时刻集中重投
    spread = {
        retry_delay_seconds(1, jitter_ratio=0.1, seed=f"src-{i}") for i in range(8)
    }
    assert len(spread) > 1


async def test_record_delivery_jitter_applied_to_next_attempt(session, monkeypatch):
    monkeypatch.setattr(get_settings(), "alert_delivery_retry_jitter_ratio", 0.1)
    now = datetime(2099, 12, 4, 12, 0, tzinfo=UTC)
    row = await record_delivery(
        session,
        tenant_id=TENANT_A,
        event="unit_jitter",
        target="https://hook.example.com/jitter",
        payload={"event": "unit_jitter"},
        delivered=False,
        related_id="unit-jitter",
        now=now,
    )
    next_at = row.next_attempt_at
    if next_at.tzinfo is None:
        next_at = next_at.replace(tzinfo=UTC)
    assert 270 <= (next_at - now).total_seconds() <= 330

    await mark_attempt(session, row, delivered=False, error="仍然失败", now=now)
    await session.refresh(row)
    assert row.attempts == 2
    retry_at = row.next_attempt_at
    if retry_at.tzinfo is None:
        retry_at = retry_at.replace(tzinfo=UTC)
    assert 540 <= (retry_at - now).total_seconds() <= 660


async def test_record_delivery_success_and_failure(session, monkeypatch):
    monkeypatch.setattr(get_settings(), "alert_delivery_retry_jitter_ratio", 0.0)
    # 固定远期时间：失败行的 next_attempt_at = now + 300s 永不因真实时间流逝变成
    # 「到期」行，避免污染同进程共享测试库里的 list_due/retry_due 用例
    now = datetime(2099, 12, 4, 12, 0, tzinfo=UTC)
    sent = await record_delivery(
        session,
        tenant_id=TENANT_A,
        event="unit_sent",
        target="https://hook.example.com/a",
        payload={"event": "unit_sent", "value": 1},
        delivered=True,
        related_id="unit-sent",
        now=now,
    )
    assert sent.status == "sent"
    assert sent.attempts == 1
    assert sent.next_attempt_at is None
    assert sent.payload_digest

    failed = await record_delivery(
        session,
        tenant_id=TENANT_A,
        event="unit_failed",
        target="https://hook.example.com/b",
        payload={"event": "unit_failed"},
        delivered=False,
        related_id="unit-failed",
        now=now,
    )
    assert failed.status == "failed"
    assert failed.next_attempt_at is not None
    next_at = failed.next_attempt_at
    if next_at.tzinfo is None:
        next_at = next_at.replace(tzinfo=UTC)
    assert next_at == now + timedelta(seconds=300)


async def test_retry_due_resends_and_stops(session):
    past = datetime.now(UTC) - timedelta(hours=2)
    row = await record_delivery(
        session,
        tenant_id=TENANT_A,
        event="unit_retry",
        target="https://hook.example.com/retry",
        payload={"event": "unit_retry", "value": "x"},
        delivered=False,
        related_id="unit-retry",
        now=past,
    )

    due = await list_due(session, limit=100)
    assert row.id in {item.id for item in due}

    calls: list[tuple[str, dict]] = []

    async def fake_sender(target: str, payload: dict) -> tuple[bool, str]:
        calls.append((target, payload))
        return True, ""

    report = await retry_due(session, limit=100, sender=fake_sender)
    assert report["attempted"] >= 1
    assert report["succeeded"] >= 1
    # 测试库在进程内跨用例共享，可能有其它到期行排在前面：按目标地址断言，
    # 不假设自己的记录一定是 calls[0]
    retried = {target: payload for target, payload in calls}
    assert "https://hook.example.com/retry" in retried
    assert retried["https://hook.example.com/retry"]["value"] == "x"

    await session.refresh(row)
    assert row.status == "sent"
    assert row.attempts == 2
    assert row.next_attempt_at is None


async def test_retry_one_dispatches_email_channel(session, monkeypatch):
    from idca.platform import email as email_channel

    monkeypatch.setattr(get_settings(), "smtp_host", "smtp.example.com")
    captured: list[tuple[list[str], str, str]] = []

    async def fake_send(
        recipients: list[str], subject: str, body: str
    ) -> tuple[bool, str]:
        captured.append((recipients, subject, body))
        return True, ""

    monkeypatch.setattr(email_channel, "send_email", fake_send)
    row = await record_delivery(
        session,
        tenant_id=TENANT_A,
        event="unit_email",
        target="a@x.com, b@x.com",
        payload={"event": "unit_email", "title": "提醒"},
        delivered=False,
        channel="email",
        now=datetime.now(UTC) - timedelta(hours=2),
    )

    updated = await retry_one(session, row)
    assert updated.status == "sent"
    assert captured == [
        (
            ["a@x.com", "b@x.com"],
            "[IDCA] unit_email：提醒",
            '{\n  "event": "unit_email",\n  "title": "提醒"\n}',
        )
    ]


async def test_retry_due_dry_run_does_not_send(session):
    past = datetime.now(UTC) - timedelta(hours=2)
    row = await record_delivery(
        session,
        tenant_id=TENANT_A,
        event="unit_dry",
        target="https://hook.example.com/dry",
        payload={"event": "unit_dry"},
        delivered=False,
        related_id="unit-dry",
        now=past,
    )

    async def boom(target: str, payload: dict) -> tuple[bool, str]:
        raise AssertionError("dry-run 不应发送")

    report = await retry_due(session, limit=100, dry_run=True, sender=boom)
    assert report["due"] >= 1
    assert report["attempted"] == 0
    await session.refresh(row)
    assert row.status == "failed"
    assert row.attempts == 1


async def test_attempt_cap_stops_auto_retry(session):
    now = datetime.now(UTC)
    row = await record_delivery(
        session,
        tenant_id=TENANT_A,
        event="unit_cap",
        target="https://hook.example.com/cap",
        payload={"event": "unit_cap"},
        delivered=False,
        related_id="unit-cap",
        now=now - timedelta(hours=3),
    )
    row.attempts = MAX_ATTEMPTS - 1
    await session.commit()

    await mark_attempt(session, row, delivered=False, error="仍然失败", now=now)
    assert row.attempts == MAX_ATTEMPTS
    assert row.status == "failed"
    assert row.next_attempt_at is None
    assert row.last_error == "仍然失败"

    due = await list_due(session, limit=100, now=now + timedelta(days=30))
    assert row.id not in {item.id for item in due}


async def test_remediation_notify_failure_records_delivery(
    client, tokens, session, monkeypatch
):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "remediation_alert_webhook_url", "https://hook.example.com/remediation"
    )

    created = await client.post(
        TASK_PATH,
        json={
            "title": "投递失败留痕",
            "source": "manual",
            "severity": "high",
            "due_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
        },
        headers=auth_header(tokens["reviewer"]),
    )
    task_id = created.json()["data"]["id"]

    from idca.domains.compliance import remediation_alerts

    async def failing_send(payload: dict) -> bool:
        return False

    monkeypatch.setattr(remediation_alerts, "send_alert", failing_send)
    await run_remediation_watch(reminder_hours=24)

    rows = list(
        await session.scalars(
            select(AlertDelivery).where(AlertDelivery.related_id == task_id)
        )
    )
    assert len(rows) == 1
    delivery = rows[0]
    assert delivery.event == "remediation_task_escalated"
    assert delivery.status == "failed"
    assert delivery.attempts == 1
    assert delivery.next_attempt_at is not None
    assert delivery.target == "https://hook.example.com/remediation"
    assert delivery.tenant_id == TENANT_A


async def _boom(url: str) -> str:
    raise RuntimeError("连接超时")


async def test_law_alert_records_delivery(session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "law_watch_alert_webhook_url", "https://hook.example.com/law"
    )
    monkeypatch.setattr(settings, "law_watch_alert_threshold", 2)

    source = await watch_service.create_source(
        session,
        law_code="TESTDELIVERY",
        law_name="测试投递法",
        url="https://example.gov.cn/delivery",
        check_interval_minutes=60,
    )

    async def ok_send(payload: dict) -> bool:
        return True

    monkeypatch.setattr(law_alerts, "send_alert", ok_send)
    source_id = source.id
    for _ in range(2):
        await watch_service.run_due_sources(
            force=True, source_id=source_id, fetcher=_boom
        )

    rows = list(
        await session.scalars(
            select(AlertDelivery).where(AlertDelivery.related_id == source_id)
        )
    )
    assert len(rows) == 1
    assert rows[0].event == "law_source_failed"
    assert rows[0].status == "sent"
    assert rows[0].next_attempt_at is None
