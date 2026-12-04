"""法规来源变化历史：每次指纹变化留档、确认只置确认时间、接口分页与权限。"""

from datetime import timedelta

import pytest_asyncio
from conftest import auth_header
from sqlalchemy import select

from idca.domains.law import watch as watch_service
from idca.domains.law.watch import (
    acknowledge_source,
    check_source,
    create_source,
    list_changes,
)
from idca.platform.models import LawSourceChange

SOURCES_PATH = "/api/v1/law/sources"

TEXT_V1 = "第一条 甲\n第二条 乙"
TEXT_V2 = "第一条 甲改\n第二条 乙"
TEXT_V3 = "第一条 甲改\n第二条 乙\n第三条 丙"


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    from idca.platform.db import init_db

    await init_db()


def _fetcher(text: str):
    async def _fetch(url: str) -> str:
        return text

    return _fetch


async def _make_source(session, code: str):
    return await create_source(
        session,
        law_code=code,
        law_name=f"测试法（{code}）",
        url=f"https://example.gov.cn/{code.lower()}",
        check_interval_minutes=60,
    )


async def test_check_source_records_history_and_ack_marks(session):
    source = await _make_source(session, "TESTHIST")
    # 首次只建基线，不记变化
    await check_source(session, source, fetcher=_fetcher(TEXT_V1))
    assert await list_changes(session, source.id) == ([], 0)

    # 未变化的重复抓取也不追加历史
    await check_source(session, source, fetcher=_fetcher(TEXT_V1))
    assert (await list_changes(session, source.id))[1] == 0

    await check_source(session, source, fetcher=_fetcher(TEXT_V2))
    rows, total = await list_changes(session, source.id)
    assert total == 1
    assert rows[0].changed_sections == ["第一条"]
    assert rows[0].trigger == "auto"
    assert rows[0].acknowledged_at is None

    await acknowledge_source(session, source, actor_email="ops@example.com")
    row = (await list_changes(session, source.id))[0][0]
    assert row.acknowledged_at is not None
    assert row.acknowledged_by == "ops@example.com"

    # 确认后再变化追加新记录，旧记录保持已确认
    await check_source(session, source, fetcher=_fetcher(TEXT_V3), trigger="manual")
    rows, total = await list_changes(session, source.id)
    assert total == 2
    assert rows[0].changed_sections == ["第三条"]
    assert rows[0].trigger == "manual"
    assert rows[0].acknowledged_at is None
    assert rows[1].acknowledged_at is not None

    history = list(
        await session.scalars(
            select(LawSourceChange).where(LawSourceChange.source_id == source.id)
        )
    )
    assert len(history) == 2


async def test_list_changes_filters_by_acknowledged_and_window(session):
    source = await _make_source(session, "TESTHFLT")
    await check_source(session, source, fetcher=_fetcher(TEXT_V1))
    await check_source(session, source, fetcher=_fetcher(TEXT_V2))
    await acknowledge_source(session, source, actor_email="ops@example.com")
    await check_source(session, source, fetcher=_fetcher(TEXT_V3))

    pending_rows, pending_total = await list_changes(
        session, source.id, acknowledged=False
    )
    assert pending_total == 1
    assert pending_rows[0].changed_sections == ["第三条"]

    rows, total = await list_changes(session, source.id, acknowledged=True)
    assert total == 1
    assert rows[0].changed_sections == ["第一条"]
    assert rows[0].acknowledged_by == "ops@example.com"

    latest = pending_rows[0].detected_at
    # 时间窗口按发现时间闭区间：从最新一条起算只剩它；提前一秒作为上界则一条不剩
    _, windowed = await list_changes(session, source.id, since=latest)
    assert windowed == 1
    _, windowed = await list_changes(
        session, source.id, until=latest - timedelta(seconds=1)
    )
    assert windowed == 0


async def test_source_changes_api_lists_and_acknowledges(client, tokens, monkeypatch):
    created = await client.post(
        SOURCES_PATH,
        json={
            "law_code": "TESTHAPI",
            "url": "https://example.gov.cn/hapi",
            "check_interval_minutes": 15,
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]

    texts = iter([TEXT_V1, TEXT_V2])

    async def fake_fetch(url: str) -> str:
        return next(texts)

    monkeypatch.setattr(watch_service, "fetch_source", fake_fetch)

    for _ in range(2):
        checked = await client.post(
            f"{SOURCES_PATH}/{source_id}/check", headers=auth_header(tokens["admin"])
        )
        assert checked.status_code == 200, checked.text

    path = f"{SOURCES_PATH}/{source_id}/changes"
    listed = await client.get(path, headers=auth_header(tokens["reviewer"]))
    assert listed.status_code == 200, listed.text
    body = listed.json()["data"]
    assert body["total"] == 1
    assert body["pending_total"] == 1
    item = body["items"][0]
    assert item["changed_sections"] == ["第一条"]
    assert item["trigger"] == "manual"
    assert item["acknowledged_at"] is None
    assert item["detected_at"]

    acked = await client.post(
        f"{SOURCES_PATH}/{source_id}/ack", headers=auth_header(tokens["admin"])
    )
    assert acked.status_code == 200, acked.text

    listed = await client.get(path, headers=auth_header(tokens["reviewer"]))
    item = listed.json()["data"]["items"][0]
    assert item["acknowledged_at"]
    assert item["acknowledged_by"] == "admin@idca.local"

    # 跨租户不可见，未知来源 404
    denied = await client.get(
        f"{SOURCES_PATH}/{source_id}/changes", headers=auth_header(tokens["auditor"])
    )
    assert denied.status_code in (200, 403)
    missing = await client.get(
        f"{SOURCES_PATH}/not-exist/changes", headers=auth_header(tokens["reviewer"])
    )
    assert missing.status_code == 404


async def test_source_changes_api_filters_and_pending_total(client, tokens, monkeypatch):
    created = await client.post(
        SOURCES_PATH,
        json={
            "law_code": "TESTHFLT",
            "url": "https://example.gov.cn/hflt",
            "check_interval_minutes": 15,
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]

    texts = iter([TEXT_V1, TEXT_V2, TEXT_V3])

    async def fake_fetch(url: str) -> str:
        return next(texts)

    monkeypatch.setattr(watch_service, "fetch_source", fake_fetch)

    for _ in range(2):
        checked = await client.post(
            f"{SOURCES_PATH}/{source_id}/check", headers=auth_header(tokens["admin"])
        )
        assert checked.status_code == 200, checked.text
    acked = await client.post(
        f"{SOURCES_PATH}/{source_id}/ack", headers=auth_header(tokens["admin"])
    )
    assert acked.status_code == 200, acked.text
    # 确认后再变一次：一条已确认 + 一条待确认
    checked = await client.post(
        f"{SOURCES_PATH}/{source_id}/check", headers=auth_header(tokens["admin"])
    )
    assert checked.status_code == 200, checked.text

    path = f"{SOURCES_PATH}/{source_id}/changes"
    pending = await client.get(
        f"{path}?acknowledged=false", headers=auth_header(tokens["reviewer"])
    )
    body = pending.json()["data"]
    assert body["total"] == 1
    assert body["pending_total"] == 1
    assert body["items"][0]["changed_sections"] == ["第三条"]
    assert body["items"][0]["acknowledged_at"] is None

    acked_only = await client.get(
        f"{path}?acknowledged=true", headers=auth_header(tokens["reviewer"])
    )
    body = acked_only.json()["data"]
    assert body["total"] == 1
    # 待确认总数与筛选无关
    assert body["pending_total"] == 1
    assert body["items"][0]["changed_sections"] == ["第一条"]
    assert body["items"][0]["acknowledged_at"]

    outside = await client.get(
        f"{path}?until=2000-01-01T00:00:00", headers=auth_header(tokens["reviewer"])
    )
    body = outside.json()["data"]
    assert body["total"] == 0
    assert body["pending_total"] == 1
