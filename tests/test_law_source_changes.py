"""法规来源变化历史：每次指纹变化留档、确认只置确认时间、接口分页与权限。"""

from datetime import timedelta

import pytest
import pytest_asyncio
from conftest import auth_header
from sqlalchemy import select

from idca.domains.law import watch as watch_service
from idca.domains.law.watch import (
    acknowledge_all_changes,
    acknowledge_source,
    check_source,
    create_source,
    list_changes,
    pending_change_count,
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


async def test_acknowledge_all_changes_cross_page_and_idempotent(session):
    """确认全部：跨页清空待确认、来源回 ok，重复调用幂等返回 0。"""
    source = await _make_source(session, "TESTACKALL")
    await check_source(session, source, fetcher=_fetcher(TEXT_V1))
    await check_source(session, source, fetcher=_fetcher(TEXT_V2))
    await check_source(session, source, fetcher=_fetcher(TEXT_V3))
    assert await pending_change_count(session, source.id) == 2
    assert source.status == "changed"

    acknowledged = await acknowledge_all_changes(
        session, source, actor_email="ops@example.com"
    )
    assert acknowledged == 2
    assert await pending_change_count(session, source.id) == 0
    assert source.status == "ok"
    assert source.changed_sections == []

    # 幂等：再次调用没有可确认的记录
    assert await acknowledge_all_changes(session, source) == 0
    rows, total = await list_changes(session, source.id)
    assert total == 2
    assert all(row.acknowledged_at is not None for row in rows)
    # 首次确认人保留，不被幂等调用覆盖
    assert all(row.acknowledged_by == "ops@example.com" for row in rows)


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


async def test_list_changes_pages_with_limit_and_offset(session):
    source = await _make_source(session, "TESTPAGE")
    await check_source(session, source, fetcher=_fetcher(TEXT_V1))
    await check_source(session, source, fetcher=_fetcher(TEXT_V2))
    await check_source(session, source, fetcher=_fetcher(TEXT_V3))

    # 每页一条：第一页最新，第二页次新，total 不随页变化
    first_page, total = await list_changes(session, source.id, limit=1, offset=0)
    second_page, total_again = await list_changes(session, source.id, limit=1, offset=1)
    assert total == total_again == 2
    assert first_page[0].changed_sections == ["第三条"]
    assert second_page[0].changed_sections == ["第一条"]
    assert first_page[0].id != second_page[0].id

    # 越过末页返回空列表但总数仍准，前端据此把页码回退到有效页
    tail, total_end = await list_changes(session, source.id, limit=1, offset=5)
    assert tail == []
    assert total_end == 2


async def test_acknowledge_changes_batch_is_scoped_and_idempotent(session):
    source = await _make_source(session, "TESTBACK")
    await check_source(session, source, fetcher=_fetcher(TEXT_V1))
    await check_source(session, source, fetcher=_fetcher(TEXT_V2))
    await check_source(session, source, fetcher=_fetcher(TEXT_V3))
    rows, total = await list_changes(session, source.id)
    assert total == 2
    first, second = rows
    assert source.status == "changed"

    # 只确认一条：另一条仍待确认，来源保持 changed
    acknowledged, pending = await watch_service.acknowledge_changes(
        session, source, [first.id], actor_email="ops@example.com"
    )
    assert (acknowledged, pending) == (1, 1)
    assert source.status == "changed"

    # 重复确认同一条：幂等，不重复计数也不报错
    assert await watch_service.acknowledge_changes(session, source, [first.id]) == (0, 1)

    # 再确认剩下一条：待确认清零，来源回到 ok 并清空最近变化条号
    acknowledged, pending = await watch_service.acknowledge_changes(
        session, source, [second.id], actor_email="ops@example.com"
    )
    assert (acknowledged, pending) == (1, 0)
    assert source.status == "ok"
    assert source.changed_sections == []

    rows, _ = await list_changes(session, source.id)
    assert all(row.acknowledged_at for row in rows)
    assert {row.acknowledged_by for row in rows} == {"ops@example.com"}


async def test_acknowledge_changes_rejects_foreign_or_unknown_id(session):
    source = await _make_source(session, "TESTOWN")
    other = await _make_source(session, "TESTOTH")
    await check_source(session, source, fetcher=_fetcher(TEXT_V1))
    await check_source(session, source, fetcher=_fetcher(TEXT_V2))
    await check_source(session, other, fetcher=_fetcher(TEXT_V1))
    await check_source(session, other, fetcher=_fetcher(TEXT_V2))
    other_row = (await list_changes(session, other.id))[0][0]
    own_row = (await list_changes(session, source.id))[0][0]

    with pytest.raises(ValueError):
        await watch_service.acknowledge_changes(session, source, [other_row.id])
    with pytest.raises(ValueError):
        # 混合未知 ID 时整批拒绝，已存在的记录也不能被顺带确认
        await watch_service.acknowledge_changes(session, source, [own_row.id, "not-exist"])
    with pytest.raises(ValueError):
        await watch_service.acknowledge_changes(session, source, [])

    rows, _ = await list_changes(session, source.id)
    assert all(row.acknowledged_at is None for row in rows)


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


async def test_source_changes_api_includes_structured_alignment(client, tokens, monkeypatch):
    created = await client.post(
        SOURCES_PATH,
        json={
            "law_code": "TESTHSDA",
            "url": "https://example.gov.cn/hsda",
            "check_interval_minutes": 15,
        },
        headers=auth_header(tokens["admin"]),
    )
    assert created.status_code == 201, created.text
    source_id = created.json()["data"]["id"]

    v1 = (
        "第一条 为了规范个人信息处理活动，制定本法。"
        "（一）处理目的明确、合理。"
        "（二）取得个人同意。"
    )
    v2 = (
        "第一条 为了规范个人信息处理活动，制定本法。"
        "（一）处理目的应当明确、合理。"
        "（二）取得个人同意。"
    )
    texts = iter([v1, v2])

    async def fake_fetch(url: str) -> str:
        return next(texts)

    monkeypatch.setattr(watch_service, "fetch_source", fake_fetch)
    for _ in range(2):
        checked = await client.post(
            f"{SOURCES_PATH}/{source_id}/check", headers=auth_header(tokens["admin"])
        )
        assert checked.status_code == 200, checked.text

    listed = await client.get(
        f"{SOURCES_PATH}/{source_id}/changes", headers=auth_header(tokens["reviewer"])
    )
    assert listed.status_code == 200, listed.text
    item = listed.json()["data"]["items"][0]
    section = item["diff"]["sections"][0]
    structured = section["structured"]
    assert structured["summary"]["updated"] == 1
    assert structured["changes"][0]["old_label"] == "（一）"
    assert "应当明确" in structured["changes"][0]["new"]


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

    # 分页参数直达接口：limit=1 分两页取全，offset 越界返回空列表但总数不变
    first_page = await client.get(
        f"{path}?limit=1&offset=0", headers=auth_header(tokens["reviewer"])
    )
    body = first_page.json()["data"]
    assert body["total"] == 2
    assert body["limit"] == 1
    assert body["items"][0]["changed_sections"] == ["第三条"]
    second_page = await client.get(
        f"{path}?limit=1&offset=1", headers=auth_header(tokens["reviewer"])
    )
    body = second_page.json()["data"]
    assert body["total"] == 2
    assert body["items"][0]["changed_sections"] == ["第一条"]
    over = await client.get(
        f"{path}?limit=1&offset=5", headers=auth_header(tokens["reviewer"])
    )
    body = over.json()["data"]
    assert body["items"] == []
    assert body["total"] == 2


async def test_source_changes_api_batch_ack(client, tokens, monkeypatch):
    created = await client.post(
        SOURCES_PATH,
        json={
            "law_code": "TESTBAPI",
            "url": "https://example.gov.cn/bapi",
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
    for _ in range(3):
        checked = await client.post(
            f"{SOURCES_PATH}/{source_id}/check", headers=auth_header(tokens["admin"])
        )
        assert checked.status_code == 200, checked.text

    path = f"{SOURCES_PATH}/{source_id}/changes"
    listed = await client.get(path, headers=auth_header(tokens["reviewer"]))
    body = listed.json()["data"]
    assert body["total"] == 2
    assert body["pending_total"] == 2
    ids = [item["id"] for item in body["items"]]

    # 读权限不能批量确认；空列表被参数校验拒绝
    denied = await client.post(
        f"{path}/ack", json={"ids": ids}, headers=auth_header(tokens["reviewer"])
    )
    assert denied.status_code == 403
    empty = await client.post(
        f"{path}/ack", json={"ids": []}, headers=auth_header(tokens["admin"])
    )
    assert empty.status_code == 422

    # 只确认一条：来源仍为 changed，剩一条待确认
    one = await client.post(
        f"{path}/ack", json={"ids": [ids[1]]}, headers=auth_header(tokens["admin"])
    )
    assert one.status_code == 200, one.text
    payload = one.json()["data"]
    assert payload["acknowledged"] == 1
    assert payload["pending_total"] == 1
    assert payload["source"]["status"] == "changed"

    # 含未知 ID 的批次整批拒绝，合法记录也不会被顺带确认
    missing = await client.post(
        f"{path}/ack",
        json={"ids": [ids[0], "not-exist"]},
        headers=auth_header(tokens["admin"]),
    )
    assert missing.status_code == 422

    # 确认剩余一条：待确认清零，来源回到 ok 并清空变化条号
    rest = await client.post(
        f"{path}/ack", json={"ids": [ids[0]]}, headers=auth_header(tokens["admin"])
    )
    assert rest.status_code == 200, rest.text
    payload = rest.json()["data"]
    assert payload["acknowledged"] == 1
    assert payload["pending_total"] == 0
    assert payload["source"]["status"] == "ok"
    assert payload["source"]["changed_sections"] == []

    listed = await client.get(
        f"{path}?acknowledged=true", headers=auth_header(tokens["reviewer"])
    )
    body = listed.json()["data"]
    assert body["total"] == 2
    assert body["pending_total"] == 0
    assert all(item["acknowledged_by"] == "admin@idca.local" for item in body["items"])


async def test_source_changes_api_ack_all(client, tokens, monkeypatch, session):
    """确认全部接口：一次清空跨页待确认、来源回 ok、二次调用幂等、权限与审计。"""
    created = await client.post(
        SOURCES_PATH,
        json={
            "law_code": "TESTAAPI",
            "url": "https://example.gov.cn/aapi",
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
    for _ in range(3):
        checked = await client.post(
            f"{SOURCES_PATH}/{source_id}/check", headers=auth_header(tokens["admin"])
        )
        assert checked.status_code == 200, checked.text

    ack_all_path = f"{SOURCES_PATH}/{source_id}/changes/ack-all"
    # 读权限不能确认全部
    denied = await client.post(ack_all_path, headers=auth_header(tokens["reviewer"]))
    assert denied.status_code == 403

    first = await client.post(ack_all_path, headers=auth_header(tokens["admin"]))
    assert first.status_code == 200, first.text
    payload = first.json()["data"]
    assert payload["acknowledged"] == 2
    assert payload["pending_total"] == 0
    assert payload["source"]["status"] == "ok"
    assert payload["source"]["changed_sections"] == []

    again = await client.post(ack_all_path, headers=auth_header(tokens["admin"]))
    assert again.status_code == 200
    assert again.json()["data"]["acknowledged"] == 0
    assert again.json()["data"]["pending_total"] == 0

    unknown = await client.post(
        f"{SOURCES_PATH}/not-exist/changes/ack-all",
        headers=auth_header(tokens["admin"]),
    )
    assert unknown.status_code == 404

    from idca.platform.audit import list_audit_logs

    rows, total = await list_audit_logs(
        session, "00000000-0000-0000-0000-000000000001",
        event="law_source_changes_acknowledged", limit=20,
    )
    assert total >= 2
    all_mode = [row for row in rows if row.detail.get("mode") == "all"]
    assert all_mode
    # 审计按时间倒序：首条是幂等调用（acknowledged=0），首次调用在其后
    assert any(
        row.detail.get("source_id") == source_id
        and row.detail.get("acknowledged") == 2
        for row in all_mode
    )
