from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from conftest import auth_header

from idca.domains.law import watch as watch_service
from idca.domains.law.watch import (
    acknowledge_source,
    check_source,
    content_hash,
    create_source,
    is_due,
    normalize_source_text,
    run_due_sources,
    update_source,
)
from idca.platform.models import LawSourceWatch

SOURCES_PATH = "/api/v1/law/sources"


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    from idca.platform.db import init_db

    await init_db()


async def _make_source(session, code: str = "TESTWATCH", url: str | None = None):
    return await create_source(
        session,
        law_code=code,
        law_name=f"测试法（{code}）",
        url=url or f"https://example.gov.cn/{code.lower()}",
        check_interval_minutes=60,
    )


def _fetcher(text: str):
    async def _fetch(url: str) -> str:
        return text

    return _fetch


def _boom(message: str = "连接超时"):
    async def _fetch(url: str) -> str:
        raise RuntimeError(message)

    return _fetch


def test_normalize_and_hash_ignore_layout_noise():
    left = "第一条  为了规范…\n\n第二条 处理个人信息"
    right = "第一条 为了规范… 第二条 处理个人信息"
    assert normalize_source_text(left) == normalize_source_text(right)
    assert content_hash(left) == content_hash(right)
    assert content_hash(left) != content_hash("第一条 为了规范…")


def test_is_due_uses_interval_and_enabled():
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    fresh = LawSourceWatch(check_interval_minutes=60, enabled=True)
    assert is_due(fresh, now) is True

    fresh.last_checked_at = now - timedelta(minutes=30)
    assert is_due(fresh, now) is False
    fresh.last_checked_at = now - timedelta(minutes=61)
    assert is_due(fresh, now) is True

    fresh.enabled = False
    assert is_due(fresh, now) is False


async def test_check_source_baseline_change_and_ack(session):
    item = await _make_source(session, "TESTWATCHA")

    first = await check_source(session, item, fetcher=_fetcher("第一条 正文"))
    assert first["first_baseline"] is True
    assert first["changed"] is False
    assert item.status == "ok"
    assert len(item.content_hash) == 64
    assert item.last_checked_at is not None

    # 排版变化不算内容变化
    same = await check_source(session, item, fetcher=_fetcher("第一条\n\n  正文 "))
    assert same["changed"] is False
    assert item.status == "ok"

    changed = await check_source(session, item, fetcher=_fetcher("第一条 正文（修订）"))
    assert changed["changed"] is True
    assert item.status == "changed"
    assert item.last_changed_at is not None

    # 内容稳定后仍保留 changed，等人工确认
    again = await check_source(session, item, fetcher=_fetcher("第一条 正文（修订）"))
    assert again["changed"] is False
    assert item.status == "changed"

    item = await acknowledge_source(session, item)
    assert item.status == "ok"
    with pytest.raises(ValueError, match="没有待确认"):
        await acknowledge_source(session, item)


async def test_check_source_failure_accumulates_and_recovers(session):
    item = await _make_source(session, "TESTWATCHB", "https://example.gov.cn/watchb")

    failed = await check_source(session, item, fetcher=_boom())
    assert failed["status"] == "error"
    assert item.consecutive_failures == 1
    assert "连接超时" in item.error
    # 失败不写入指纹，恢复后仍能与基线比对
    assert item.content_hash == ""

    failed = await check_source(session, item, fetcher=_boom("证书失效"))
    assert item.consecutive_failures == 2
    assert "证书失效" in item.error

    ok = await check_source(session, item, fetcher=_fetcher("第一条 正文"))
    assert ok["status"] == "ok"
    assert item.consecutive_failures == 0
    assert item.error == ""


async def test_update_source_resets_baseline_on_url_change(session):
    item = await _make_source(session, "TESTWATCHC", "https://example.gov.cn/wc")
    await check_source(session, item, fetcher=_fetcher("第一条 正文"))
    assert item.content_hash

    item = await update_source(
        session, item, url="https://example.gov.cn/wc-2", check_interval_minutes=120
    )
    assert item.url.endswith("wc-2")
    assert item.content_hash == ""
    assert item.status == "ok"
    assert item.check_interval_minutes == 120

    with pytest.raises(ValueError, match="http"):
        await update_source(session, item, url="file:///etc/passwd")


async def test_run_due_sources_checks_without_network(session):
    item = await _make_source(session, "TESTWATCHD", "https://example.gov.cn/wd")
    summary = await run_due_sources(force=True, fetcher=_fetcher("第一条 正文"))
    assert summary["checked"] >= 1

    await session.refresh(item)
    assert item.content_hash
    assert item.status == "ok"


async def test_law_source_api_permissions_and_flow(client, tokens, monkeypatch):
    payload = {
        "law_code": "TESTWSRC",
        "law_name": "测试来源法",
        "url": "https://example.gov.cn/wsrc",
        "check_interval_minutes": 60,
    }

    denied = await client.post(
        SOURCES_PATH, json=payload, headers=auth_header(tokens["reviewer"])
    )
    assert denied.status_code == 403
    assert "law:write" in denied.json()["message"]

    created = await client.post(
        SOURCES_PATH, json=payload, headers=auth_header(tokens["admin"])
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert data["status"] == "ok"
    assert data["enabled"] is True
    source_id = data["id"]

    duplicate = await client.post(
        SOURCES_PATH, json=payload, headers=auth_header(tokens["admin"])
    )
    assert duplicate.status_code == 422

    bad_url = await client.post(
        SOURCES_PATH,
        json={**payload, "url": "ftp://example.gov.cn/law"},
        headers=auth_header(tokens["admin"]),
    )
    assert bad_url.status_code == 422

    state = {"text": "第一条 正文"}

    async def fake_fetch(url: str) -> str:
        return state["text"]

    monkeypatch.setattr(watch_service, "fetch_source", fake_fetch)

    first = await client.post(
        f"{SOURCES_PATH}/{source_id}/check", headers=auth_header(tokens["admin"])
    )
    assert first.status_code == 200, first.text
    assert first.json()["data"]["first_baseline"] is True
    assert first.json()["data"]["changed"] is False

    state["text"] = "第一条 正文（修订）"
    changed = await client.post(
        f"{SOURCES_PATH}/{source_id}/check", headers=auth_header(tokens["admin"])
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["data"]["changed"] is True
    assert changed.json()["data"]["source"]["status"] == "changed"

    listed = await client.get(SOURCES_PATH, headers=auth_header(tokens["reviewer"]))
    assert listed.status_code == 200
    assert any(item["id"] == source_id for item in listed.json()["data"]["items"])

    acked = await client.post(
        f"{SOURCES_PATH}/{source_id}/ack", headers=auth_header(tokens["admin"])
    )
    assert acked.status_code == 200, acked.text
    assert acked.json()["data"]["status"] == "ok"

    again = await client.post(
        f"{SOURCES_PATH}/{source_id}/ack", headers=auth_header(tokens["admin"])
    )
    assert again.status_code == 422

    disabled = await client.patch(
        f"{SOURCES_PATH}/{source_id}",
        json={"enabled": False},
        headers=auth_header(tokens["admin"]),
    )
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["data"]["enabled"] is False

    missing = await client.get(
        f"{SOURCES_PATH}/not-exists", headers=auth_header(tokens["admin"])
    )
    assert missing.status_code == 404


async def test_law_source_check_failure_marks_error(client, tokens, monkeypatch):
    created = await client.post(
        SOURCES_PATH,
        json={
            "law_code": "TESTWFAIL",
            "url": "https://example.gov.cn/wfail",
            "check_interval_minutes": 15,
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]

    async def fake_fetch(url: str) -> str:
        raise RuntimeError("远端 502")

    monkeypatch.setattr(watch_service, "fetch_source", fake_fetch)
    failed = await client.post(
        f"{SOURCES_PATH}/{source_id}/check", headers=auth_header(tokens["admin"])
    )
    assert failed.status_code == 200, failed.text
    data = failed.json()["data"]["source"]
    assert data["status"] == "error"
    assert data["consecutive_failures"] == 1
    assert "远端 502" in data["error"]
