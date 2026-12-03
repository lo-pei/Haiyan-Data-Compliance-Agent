"""法规来源抓取失败：退避计算与 Webhook 告警。"""

from datetime import UTC, datetime, timedelta

import pytest_asyncio
from conftest import auth_header

from idca.domains.law import alerts as law_alerts
from idca.domains.law import watch as watch_service
from idca.domains.law.watch import (
    is_due,
    next_attempt_at,
    retry_delay_minutes,
    run_due_sources,
)
from idca.platform.config import get_settings
from idca.platform.models import LawSourceWatch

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


def test_next_attempt_and_is_due_follow_backoff():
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

    listed = await client.get(SOURCES_PATH, headers=auth_header(tokens["reviewer"]))
    assert listed.status_code == 200
    item = {row["id"]: row for row in listed.json()["data"]["items"]}[source_id]
    assert item["consecutive_failures"] == 2
    # 失败两次后按 15 分钟 × 2^(2-1) 退避，下次检查时间由服务端计算
    assert item["next_attempt_at"]
