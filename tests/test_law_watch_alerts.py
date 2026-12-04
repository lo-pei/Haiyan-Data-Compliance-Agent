"""法规来源抓取失败：退避计算与 Webhook/邮件告警。"""

from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from conftest import auth_header
from sqlalchemy import select

from idca.domains.law import alerts as law_alerts
from idca.domains.law import updates
from idca.domains.law import watch as watch_service
from idca.domains.law.service import import_corpus
from idca.domains.law.watch import (
    is_due,
    next_attempt_at,
    retry_delay_minutes,
    run_due_sources,
)
from idca.platform import email as email_channel
from idca.platform.config import get_settings
from idca.platform.models import AlertDelivery, LawSourceWatch

SOURCES_PATH = "/api/v1/law/sources"


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    from idca.platform.db import init_db

    await init_db()


def test_retry_delay_doubles_and_caps():
    assert retry_delay_minutes(60, 0, max_minutes=1440) == 60
    assert retry_delay_minutes(60, 1, max_minutes=1440) == 60
    assert retry_delay_minutes(60, 2, max_minutes=1440) == 120
    assert retry_delay_minutes(60, 3, max_minutes=1440) == 240
    assert retry_delay_minutes(60, 20, max_minutes=1440) == 1440
    assert retry_delay_minutes(0, 3, max_minutes=1440) == 0


def test_retry_delay_jitter_is_deterministic_and_bounded():
    assert retry_delay_minutes(60, 3, max_minutes=1440) == 240
    for seed in ("src-a", "src-b", "src-c"):
        first = retry_delay_minutes(60, 3, max_minutes=1440, jitter_ratio=0.1, seed=seed)
        again = retry_delay_minutes(60, 3, max_minutes=1440, jitter_ratio=0.1, seed=seed)
        assert first == again
        assert 216 <= first <= 264

    # 未失败不抖动；失败后也不低于原间隔
    assert retry_delay_minutes(60, 0, max_minutes=1440, jitter_ratio=0.1, seed="x") == 60
    assert retry_delay_minutes(60, 1, max_minutes=1440, jitter_ratio=0.5, seed="x") >= 60

    # 到封顶后自封顶值向下打散：不突破封顶，也不会所有来源都等满上限
    capped = {
        retry_delay_minutes(60, 20, max_minutes=240, jitter_ratio=0.1, seed=f"cap-{i}")
        for i in range(8)
    }
    assert len(capped) > 1
    assert all(216 <= value <= 240 for value in capped)
    # 配置超过上限时按 1/3 夹紧，结果与直接配上限一致
    assert retry_delay_minutes(
        60, 20, max_minutes=240, jitter_ratio=0.5, seed="x"
    ) == retry_delay_minutes(60, 20, max_minutes=240, jitter_ratio=1 / 3, seed="x")

    # 不同来源得到不同的重试时间，避免同一时刻齐发
    spread = {
        retry_delay_minutes(60, 4, max_minutes=1440, jitter_ratio=0.1, seed=f"src-{i}")
        for i in range(8)
    }
    assert len(spread) > 1

    # 开启抖动却不给种子会让所有来源得到同一偏移，直接报错
    with pytest.raises(ValueError):
        retry_delay_minutes(60, 1, max_minutes=1440, jitter_ratio=0.1)


def test_next_attempt_at_jitter_is_stable(monkeypatch):
    monkeypatch.setattr(get_settings(), "law_watch_backoff_jitter_ratio", 0.1)
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    watch = LawSourceWatch(
        id="src-jitter",
        check_interval_minutes=60,
        enabled=True,
        consecutive_failures=3,
        last_checked_at=now - timedelta(minutes=300),
    )
    first = next_attempt_at(watch)
    # 读接口会反复计算，同一来源同一失败次数必须得到同一时间
    assert first == next_attempt_at(watch)
    delay = int((first - watch.last_checked_at).total_seconds() // 60)
    assert 216 <= delay <= 264


def test_next_attempt_and_is_due_follow_backoff(monkeypatch):
    monkeypatch.setattr(get_settings(), "law_watch_backoff_jitter_ratio", 0.0)
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    watch = LawSourceWatch(check_interval_minutes=60, enabled=True, consecutive_failures=0)
    # 从未检查视为立即到期，没有「下次检查时间」
    assert next_attempt_at(watch) is None
    assert is_due(watch, now) is True

    watch.last_checked_at = now - timedelta(minutes=61)
    assert is_due(watch, now) is True

    # 连续失败两次后按 2 倍间隔（120 分钟）退避：已过 61 分钟还需再等 59 分钟
    watch.consecutive_failures = 2
    assert next_attempt_at(watch) == now + timedelta(minutes=59)
    assert is_due(watch, now) is False

    watch.enabled = False
    assert is_due(watch, now) is False
    assert next_attempt_at(watch) is None


def test_should_notify_only_on_threshold_crossing():
    assert law_alerts.should_notify(0, 1, 2) == ""
    assert law_alerts.should_notify(1, 2, 2) == "law_source_failed"
    assert law_alerts.should_notify(2, 3, 2) == ""
    assert law_alerts.should_notify(1, 3, 2) == "law_source_failed"
    assert law_alerts.should_notify(3, 0, 2) == "law_source_recovered"
    assert law_alerts.should_notify(1, 0, 2) == ""


def test_build_payload_contains_source_state():
    source = LawSourceWatch(
        id="src-1",
        law_code="PIPL",
        law_name="个人信息保护法",
        url="https://example.gov.cn/pipl",
        status="error",
        error="远端 502",
        consecutive_failures=2,
        check_interval_minutes=60,
        enabled=True,
    )
    payload = law_alerts.build_payload(
        event="law_source_failed", source=source, previous_failures=1, threshold=2
    )
    assert payload["event"] == "law_source_failed"
    assert payload["source_id"] == "src-1"
    assert payload["law_code"] == "PIPL"
    assert payload["status"] == "error"
    assert payload["consecutive_failures"] == 2
    assert payload["previous_failures"] == 1
    assert payload["threshold"] == 2
    assert "远端 502" in payload["last_error"]
    assert payload["last_checked_at"] is None
    assert payload["occurred_at"]


def test_build_draft_failure_payload_contains_error_summary():
    source = LawSourceWatch(
        id="src-2",
        law_code="PIPL",
        law_name="个人信息保护法",
        url="https://example.gov.cn/pipl",
        content_hash="abc123",
        changed_sections=["第一条", "第二条"],
        check_interval_minutes=60,
        enabled=True,
    )
    payload = law_alerts.build_draft_failure_payload(
        source=source, error="RuntimeError: " + "x" * 600
    )
    assert payload["event"] == "law_source_draft_failed"
    assert payload["source_id"] == "src-2"
    assert payload["changed_sections"] == ["第一条", "第二条"]
    # 错误摘要截断到 500 字符，载荷只带来源信息不带正文
    assert len(payload["error"]) == 500
    assert payload["occurred_at"]


async def test_send_alert_without_webhook_returns_false(monkeypatch):
    monkeypatch.setattr(get_settings(), "law_watch_alert_webhook_url", "")
    assert await law_alerts.send_alert({"event": "law_source_failed"}) is False


async def _boom(url: str) -> str:
    raise RuntimeError("连接超时")


async def _text(url: str) -> str:
    return "第一条 正文"


async def _make_source(session, code: str, url: str):
    return await watch_service.create_source(
        session,
        law_code=code,
        law_name=f"测试法（{code}）",
        url=url,
        check_interval_minutes=60,
    )


async def test_failure_and_recovery_notify_once(session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "law_watch_alert_webhook_url", "https://hook.example.com/law"
    )
    monkeypatch.setattr(settings, "law_watch_alert_threshold", 2)
    source = await _make_source(session, "TESTALERT", "https://example.gov.cn/alert")

    sent: list[dict] = []

    async def fake_send(payload: dict) -> bool:
        sent.append(payload)
        return True

    monkeypatch.setattr(law_alerts, "send_alert", fake_send)

    for _ in range(2):
        await run_due_sources(force=True, source_id=source.id, fetcher=_boom)
    # 首次失败未达阈值，第二次跨过阈值只推一条
    assert [item["event"] for item in sent] == ["law_source_failed"]
    assert sent[0]["consecutive_failures"] == 2
    assert sent[0]["previous_failures"] == 1
    assert "连接超时" in sent[0]["last_error"]

    # 阈值以上继续失败不重复推送
    await run_due_sources(force=True, source_id=source.id, fetcher=_boom)
    assert len(sent) == 1

    await run_due_sources(force=True, source_id=source.id, fetcher=_text)
    assert [item["event"] for item in sent] == [
        "law_source_failed",
        "law_source_recovered",
    ]
    assert sent[1]["consecutive_failures"] == 0

    # 恢复后继续成功不再推送
    await run_due_sources(force=True, source_id=source.id, fetcher=_text)
    assert len(sent) == 2

    await session.refresh(source)
    assert source.consecutive_failures == 0
    assert source.status == "ok"


async def test_source_api_exposes_next_attempt_and_pushes_alert(
    client, tokens, monkeypatch
):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "law_watch_alert_webhook_url", "https://hook.example.com/law"
    )
    monkeypatch.setattr(settings, "law_watch_alert_threshold", 2)

    created = await client.post(
        SOURCES_PATH,
        json={
            "law_code": "TESTWAPI",
            "url": "https://example.gov.cn/wapi",
            "check_interval_minutes": 15,
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]
    assert created.json()["data"]["next_attempt_at"] is None

    sent: list[dict] = []

    async def fake_send(payload: dict) -> bool:
        sent.append(payload)
        return True

    monkeypatch.setattr(law_alerts, "send_alert", fake_send)
    monkeypatch.setattr(watch_service, "fetch_source", _boom)

    for _ in range(2):
        checked = await client.post(
            f"{SOURCES_PATH}/{source_id}/check", headers=auth_header(tokens["admin"])
        )
        assert checked.status_code == 200, checked.text
    assert [item["event"] for item in sent] == ["law_source_failed"]

    # 套件共用一个库，清单默认只回 20 条按创建时间升序；按唯一法规编号过滤再看本用例来源
    listed = await client.get(
        SOURCES_PATH,
        params={"law": "TESTWAPI"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert listed.status_code == 200
    item = {row["id"]: row for row in listed.json()["data"]["items"]}[source_id]
    assert item["consecutive_failures"] == 2
    # 失败两次后按 15 分钟 × 2^(2-1) 退避，下次检查时间由服务端计算
    assert item["next_attempt_at"]


def test_parse_recipients_splits_and_dedupes():
    assert law_alerts.parse_recipients("") == []
    assert law_alerts.parse_recipients(" a@x.com; b@x.com , a@x.com ") == [
        "a@x.com",
        "b@x.com",
    ]


async def _deliveries(session, source_id: str) -> list[AlertDelivery]:
    return list(
        await session.scalars(
            select(AlertDelivery)
            .where(AlertDelivery.related_id == source_id)
            .order_by(AlertDelivery.created_at.asc())
        )
    )


async def _fail_twice(source_id: str) -> None:
    """连续两次抓取失败，跨过默认阈值 2 触发告警。"""
    for _ in range(2):
        await run_due_sources(force=True, source_id=source_id, fetcher=_boom)


async def test_email_only_channel_sends_and_records(session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "law_watch_alert_webhook_url", "")
    monkeypatch.setattr(
        settings,
        "law_watch_alert_recipients",
        "ops@example.com; sec@example.com, ops@example.com",
    )
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "law_watch_alert_threshold", 2)
    source = await _make_source(session, "TESTEMAIL", "https://example.gov.cn/email")

    sent: list[dict] = []

    async def fake_send(recipients, subject, body):
        sent.append({"recipients": list(recipients), "subject": subject, "body": body})
        return True, ""

    monkeypatch.setattr(email_channel, "send_email", fake_send)
    await _fail_twice(source.id)

    # 收件人去重后一次发出，主题带事件名
    assert [item["recipients"] for item in sent] == [
        ["ops@example.com", "sec@example.com"]
    ]
    assert "law_source_failed" in sent[0]["subject"]
    rows = await _deliveries(session, source.id)
    assert [(row.channel, row.status) for row in rows] == [("email", "sent")]
    assert rows[0].target == "ops@example.com, sec@example.com"


async def test_webhook_and_email_record_both_channels(session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "law_watch_alert_webhook_url", "https://hook.example.com/law"
    )
    monkeypatch.setattr(settings, "law_watch_alert_recipients", "ops@example.com")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "law_watch_alert_threshold", 2)
    source = await _make_source(session, "TESTBOTH", "https://example.gov.cn/both")

    hooks: list[dict] = []
    mails: list[list[str]] = []

    async def fake_send(payload: dict) -> bool:
        hooks.append(payload)
        return True

    async def fake_email(recipients, subject, body):
        mails.append(list(recipients))
        return True, ""

    monkeypatch.setattr(law_alerts, "send_alert", fake_send)
    monkeypatch.setattr(email_channel, "send_email", fake_email)
    await _fail_twice(source.id)

    assert len(hooks) == 1
    assert mails == [["ops@example.com"]]
    rows = await _deliveries(session, source.id)
    assert sorted(row.channel for row in rows) == ["email", "webhook"]
    assert all(row.status == "sent" for row in rows)
    targets = {row.channel: row.target for row in rows}
    assert targets["webhook"] == "https://hook.example.com/law"
    assert targets["email"] == "ops@example.com"


async def test_email_failure_leaves_record_for_retry(session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "law_watch_alert_webhook_url", "")
    monkeypatch.setattr(settings, "law_watch_alert_recipients", "ops@example.com")
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "law_watch_alert_threshold", 2)
    source = await _make_source(session, "TESTFAIL", "https://example.gov.cn/fail")

    async def failing_send(recipients, subject, body):
        return False, "550 收件人被拒"

    monkeypatch.setattr(email_channel, "send_email", failing_send)
    await _fail_twice(source.id)

    rows = await _deliveries(session, source.id)
    assert len(rows) == 1
    assert rows[0].channel == "email"
    assert rows[0].status == "failed"
    assert rows[0].attempts == 1
    assert rows[0].next_attempt_at is not None
    assert "550" in rows[0].last_error


async def test_email_skipped_when_smtp_missing(session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "law_watch_alert_webhook_url", "")
    monkeypatch.setattr(settings, "law_watch_alert_recipients", "ops@example.com")
    monkeypatch.setattr(settings, "smtp_host", "")
    monkeypatch.setattr(settings, "law_watch_alert_threshold", 2)
    source = await _make_source(session, "TESTNOSMTP", "https://example.gov.cn/nosmtp")

    # 未配置的通道不发送也不留投递记录
    await _fail_twice(source.id)
    assert await _deliveries(session, source.id) == []


async def _draft_text(url: str) -> str:
    return "第一条 正文（修订）"


def _corpus(code: str, version: str, articles: list[tuple[str, str, str]]) -> dict:
    return {
        "law_code": code,
        "law_name": f"测试法（{code}）",
        "effective_date": "2026-01-01",
        "source_url": "https://example.gov.cn/law",
        "corpus_version": version,
        "articles": [
            {"article_no": no, "topic": topic, "text": text} for no, topic, text in articles
        ],
    }


async def test_auto_draft_failure_alerts_and_records_delivery(session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "law_watch_auto_draft", True)
    monkeypatch.setattr(
        settings, "law_watch_alert_webhook_url", "https://hook.example.com/draft"
    )
    monkeypatch.setattr(settings, "law_watch_alert_recipients", "")
    await import_corpus(
        session,
        _corpus("TESTDRAFTFAIL", "2026.12.1", [("第一条", "目的", "条文甲。")]),
    )
    source = await _make_source(
        session, "TESTDRAFTFAIL", "https://example.gov.cn/draft-fail"
    )
    await watch_service.check_source(session, source, fetcher=_text)
    changed = await watch_service.check_source(session, source, fetcher=_draft_text)
    assert changed["changed"] is True

    async def boom(*args, **kwargs):
        raise RuntimeError("更新单写入冲突")

    monkeypatch.setattr(updates, "create_update", boom)
    hooks: list[dict] = []

    async def fake_send(payload: dict) -> bool:
        hooks.append(payload)
        return True

    monkeypatch.setattr(law_alerts, "send_alert", fake_send)

    assert await watch_service.maybe_draft_corpus_update(session, source, changed) == ""
    # 建单失败不改来源状态，但按告警通道推一次事件并留投递记录
    assert len(hooks) == 1
    assert hooks[0]["event"] == "law_source_draft_failed"
    assert "更新单写入冲突" in hooks[0]["error"]
    assert hooks[0]["source_id"] == source.id
    rows = await _deliveries(session, source.id)
    assert [(row.channel, row.status, row.event) for row in rows] == [
        ("webhook", "sent", "law_source_draft_failed")
    ]
    await session.refresh(source)
    assert source.status == "changed"
    assert source.draft_update_id == ""

