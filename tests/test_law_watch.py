from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from conftest import auth_header
from sqlalchemy import select

from idca.domains.law import updates
from idca.domains.law import watch as watch_service
from idca.domains.law.service import import_corpus
from idca.domains.law.updates import get_update
from idca.domains.law.watch import (
    acknowledge_source,
    build_section_diff,
    check_source,
    content_hash,
    create_source,
    is_due,
    maybe_draft_corpus_update,
    normalize_source_text,
    run_due_sources,
    update_source,
)
from idca.platform.config import get_settings
from idca.platform.models import LawSourceChange, LawSourceWatch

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
    assert item.section_texts == {}
    assert item.status == "ok"
    assert item.check_interval_minutes == 120

    with pytest.raises(ValueError, match="http"):
        await update_source(session, item, url="file:///etc/passwd")


def test_build_section_diff_produces_inline_segments():
    previous = {
        "第一条": "第一条 条文甲（旧版）。",
        "第二条": "第二条 条文乙。",
        "第三条": "第三条 条文丙。",
    }
    current = {
        "第一条": "第一条 条文甲（新版）。",
        "第二条": "第二条 条文乙。",
        "第四条": "第四条 条文丁。",
    }
    diff = build_section_diff(previous, current, ["第一条", "第三条", "第四条"])
    sections = {row["article_no"]: row for row in diff["sections"]}
    assert sections["第一条"]["status"] == "updated"
    segments = sections["第一条"]["segments"]
    # 逐字 diff：两侧都有增删片段，且各自拼回原文
    assert any(seg["op"] == "delete" for seg in segments)
    assert any(seg["op"] == "insert" for seg in segments)
    new_side = "".join(seg["text"] for seg in segments if seg["op"] != "delete")
    old_side = "".join(seg["text"] for seg in segments if seg["op"] != "insert")
    assert new_side == current["第一条"]
    assert old_side == previous["第一条"]
    assert "旧版" in old_side and "新版" in new_side
    assert sections["第三条"]["status"] == "removed"
    assert sections["第四条"]["status"] == "added"
    assert diff["truncated"] is False
    # 没有旧快照时返回空字典（页面显示「无逐字差异」）
    assert build_section_diff({}, current, ["第一条"]) == {}


def test_build_section_diff_adds_item_alignment_for_updated_sections():
    # 来源快照是折叠空白后的整段文本（没有换行），项标记直接跟在款后
    previous = {
        "第一条": (
            "第一条 为了规范个人信息处理活动，制定本法。"
            "（一）处理目的明确、合理。"
            "（二）取得个人同意。"
        )
    }
    current = {
        "第一条": (
            "第一条 为了规范个人信息处理活动，制定本法。"
            "（一）处理目的应当明确、合理。"
            "（二）取得个人同意。"
        )
    }
    diff = build_section_diff(previous, current, ["第一条"])
    section = diff["sections"][0]
    assert section["status"] == "updated"
    structured = section["structured"]
    assert structured["summary"] == {
        "paragraphs_old": 1,
        "paragraphs_new": 1,
        "items_old": 2,
        "items_new": 2,
        "added": 0,
        "removed": 0,
        "updated": 1,
    }
    assert structured["truncated"] is False
    assert len(structured["changes"]) == 1
    change = structured["changes"][0]
    assert change["kind"] == "item"
    assert change["type"] == "updated"
    assert change["old_label"] == change["new_label"] == "（一）"
    # 两侧文本来自同一行内的项，不含相邻项的正文
    assert change["old"].startswith("（一）处理目的明确")
    assert "应当明确" in change["new"]
    assert "（二）" not in change["old"]
    assert "structured_truncated" not in diff

    # 新增/删除条号没有对齐可比，不附结构化差异
    moved = build_section_diff(
        {"第一条": "第一条 甲。"}, {"第二条": "第二条 乙。"}, ["第一条", "第二条"]
    )
    assert all("structured" not in row for row in moved["sections"])


def test_build_section_diff_caps_structured_changes_per_section():
    old_text = "第一条 总则。\n" + "\n".join(
        f"旧款第{index}段：处理活动应当遵守规定。" for index in range(30)
    )
    new_text = "第一条 总则。\n" + "\n".join(
        f"新款第{index}段：处理活动应当严格遵守规定。" for index in range(30)
    )
    diff = build_section_diff({"第一条": old_text}, {"第一条": new_text}, ["第一条"])
    structured = diff["sections"][0]["structured"]
    # 摘要按全量变化计数，明细只保留上限条数并标记截断
    assert structured["summary"]["updated"] == 30
    assert structured["truncated"] is True
    assert len(structured["changes"]) == watch_service.SOURCE_STRUCTURED_MAX_CHANGES


def test_build_section_diff_trims_structured_payload_by_budget():
    numerals = "一二三四五六七八九十"
    previous: dict[str, str] = {}
    current: dict[str, str] = {}
    labels: list[str] = []
    for numeral in numerals:
        label = f"第{numeral}条"
        labels.append(label)
        previous[label] = f"{label} " + "旧" * 600
        current[label] = f"{label} " + "新" * 600
    diff = build_section_diff(previous, current, labels)
    # 结构化总载荷超预算：从后往前摘除结构化数据，逐字差异保留全部条号
    assert diff["structured_truncated"] is True
    assert len(diff["sections"]) == len(labels)
    kept = [row for row in diff["sections"] if "structured" in row]
    assert 0 < len(kept) < len(labels)
    # 排在前面的条号优先保留
    assert "structured" in diff["sections"][0]


async def test_check_source_stores_snapshot_and_section_diff(session):
    item = await _make_source(session, "TESTDIFFA", "https://example.gov.cn/diff-a")
    await check_source(session, item, fetcher=_fetcher("第一条 条文甲。 第二条 条文乙。"))
    await session.refresh(item)
    assert set(item.section_texts or {}) == {"第一条", "第二条"}

    changed = await check_source(
        session, item, fetcher=_fetcher("第一条 条文甲（修订）。 第二条 条文乙。")
    )
    assert changed["changed"] is True
    row = await session.scalar(
        select(LawSourceChange)
        .where(LawSourceChange.source_id == item.id)
        .order_by(LawSourceChange.detected_at.desc(), LawSourceChange.id.desc())
    )
    assert row is not None
    diff = row.diff
    assert diff["sections"][0]["article_no"] == "第一条"
    assert diff["sections"][0]["status"] == "updated"
    new_text = "".join(
        seg["text"] for seg in diff["sections"][0]["segments"] if seg["op"] != "delete"
    )
    assert new_text == "第一条 条文甲（修订）。"


async def test_change_diff_empty_without_previous_snapshot(session):
    item = await _make_source(session, "TESTDIFFB", "https://example.gov.cn/diff-b")
    await check_source(session, item, fetcher=_fetcher("第一条 条文甲。"))
    # 模拟升级前已存在的来源：有指纹但没有正文快照
    item.section_texts = {}
    await session.commit()
    changed = await check_source(
        session, item, fetcher=_fetcher("第一条 条文甲（修订）。")
    )
    assert changed["changed"] is True
    row = await session.scalar(
        select(LawSourceChange)
        .where(LawSourceChange.source_id == item.id)
        .order_by(LawSourceChange.detected_at.desc(), LawSourceChange.id.desc())
    )
    assert row is not None
    assert row.diff == {}
    # 变化本身照常入库：条号与指纹不受快照缺失影响
    assert row.changed_sections == ["第一条"]


async def test_section_snapshot_respects_size_limit(session, monkeypatch):
    monkeypatch.setattr(watch_service, "SECTION_SNAPSHOT_MAX_CHARS", 5)
    item = await _make_source(session, "TESTDIFFC", "https://example.gov.cn/diff-c")
    await check_source(session, item, fetcher=_fetcher("第一条 条文甲。"))
    # 超限不存正文：整页快照留空，下次变化没有逐字差异可看
    assert item.section_texts == {}
    changed = await check_source(
        session, item, fetcher=_fetcher("第一条 条文甲（修订）。")
    )
    assert changed["changed"] is True
    row = await session.scalar(
        select(LawSourceChange)
        .where(LawSourceChange.source_id == item.id)
        .order_by(LawSourceChange.detected_at.desc(), LawSourceChange.id.desc())
    )
    assert row is not None
    assert row.diff == {}


async def test_run_due_sources_checks_without_network(session):
    item = await _make_source(session, "TESTWATCHD", "https://example.gov.cn/wd")
    # 套件共用一个库，全局批量受 CHECK_BATCH_LIMIT 截断；限定到本用例的来源避免顺序影响
    summary = await run_due_sources(
        force=True, source_id=item.id, fetcher=_fetcher("第一条 正文")
    )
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

    history = await client.get(
        f"{SOURCES_PATH}/{source_id}/changes", headers=auth_header(tokens["reviewer"])
    )
    assert history.status_code == 200, history.text
    entries = history.json()["data"]["items"]
    assert entries and entries[0]["diff"]["sections"][0]["article_no"] == "第一条"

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


async def test_auto_draft_creates_pending_update_and_dedupes(session, monkeypatch):
    monkeypatch.setattr(get_settings(), "law_watch_auto_draft", True)
    await import_corpus(
        session,
        _corpus(
            "TESTDRAFT",
            "2026.12.1",
            [("第一条", "目的", "条文甲。"), ("第二条", "范围", "条文乙。")],
        ),
    )
    item = await _make_source(session, "TESTDRAFT", "https://example.gov.cn/draft")
    await check_source(session, item, fetcher=_fetcher("第一条 条文甲。 第二条 条文乙。"))
    changed = await check_source(
        session, item, fetcher=_fetcher("第一条 条文甲（修订）。 第二条 条文乙。")
    )
    assert changed["changed"] is True

    update_id = await maybe_draft_corpus_update(session, item, changed)
    assert update_id
    await session.refresh(item)
    assert item.draft_update_id == update_id

    update = await get_update(session, update_id)
    assert update is not None
    # 只建单不应用，等待人工核对
    assert update.status == "pending"
    assert update.payload["articles"][0]["topic"] == "目的"
    assert update.payload["articles"][0]["text"] == "条文甲（修订）。"
    assert [entry["article_no"] for entry in update.diff["updated"]] == ["第一条"]

    # 同一变化重复调用不再建单
    assert await maybe_draft_corpus_update(session, item, changed) == ""


async def test_auto_draft_skips_disabled_missing_corpus_and_unstructured(
    session, monkeypatch
):
    monkeypatch.setattr(get_settings(), "law_watch_auto_draft", False)
    item = await _make_source(session, "TESTDRAFTOFF", "https://example.gov.cn/draft-off")
    await check_source(session, item, fetcher=_fetcher("第一条 正文"))
    changed = await check_source(session, item, fetcher=_fetcher("第一条 正文（修订）"))
    assert changed["changed"] is True
    # 开关关闭：不建单
    assert await maybe_draft_corpus_update(session, item, changed) == ""

    # 开关打开但库里没有该法规语料：不建单
    monkeypatch.setattr(get_settings(), "law_watch_auto_draft", True)
    assert await maybe_draft_corpus_update(session, item, changed) == ""

    # 页面切不出条文标题（整页变化）：不建单
    await import_corpus(
        session, _corpus("TESTDRAFTNOSEG", "2026.12.1", [("第一条", "目的", "条文甲。")])
    )
    plain = await _make_source(
        session, "TESTDRAFTNOSEG", "https://example.gov.cn/draft-noseg"
    )
    await check_source(session, plain, fetcher=_fetcher("整页正文"))
    plain_changed = await check_source(session, plain, fetcher=_fetcher("整页正文（修订）"))
    assert plain_changed["changed"] is True
    assert plain_changed["changed_sections"] == []
    assert await maybe_draft_corpus_update(session, plain, plain_changed) == ""


async def test_run_due_sources_drafts_update_after_change(session, monkeypatch):
    monkeypatch.setattr(get_settings(), "law_watch_auto_draft", True)
    await import_corpus(
        session, _corpus("TESTDRAFTRUN", "2026.12.1", [("第一条", "目的", "条文甲。")])
    )
    item = await _make_source(session, "TESTDRAFTRUN", "https://example.gov.cn/draft-run")
    await check_source(session, item, fetcher=_fetcher("第一条 条文甲。"))

    summary = await run_due_sources(
        force=True,
        source_id=item.id,
        fetcher=_fetcher("第一条 条文甲（修订）。"),
    )
    assert summary["changed"] == 1
    assert summary["drafted"] == 1
    await session.refresh(item)
    assert item.draft_update_id


async def test_auto_draft_merges_pending_update_across_sources(session, monkeypatch):
    monkeypatch.setattr(get_settings(), "law_watch_auto_draft", True)
    await import_corpus(
        session,
        _corpus(
            "TESTDRAFTMERGE",
            "2026.12.1",
            [
                ("第一条", "目的", "条文甲。"),
                ("第二条", "范围", "条文乙。"),
                ("第三条", "责任", "条文丙。"),
            ],
        ),
    )
    base = "第一条 条文甲。 第二条 条文乙。 第三条 条文丙。"
    first = await _make_source(
        session, "TESTDRAFTMERGE", "https://example.gov.cn/merge-a"
    )
    second = await _make_source(
        session, "TESTDRAFTMERGE", "https://example.gov.cn/merge-b"
    )
    await check_source(session, first, fetcher=_fetcher(base))
    await check_source(session, second, fetcher=_fetcher(base))

    first_changed = await check_source(
        session,
        first,
        fetcher=_fetcher("第一条 条文甲（修订）。 第二条 条文乙。 第三条 条文丙。"),
    )
    first_update_id = await maybe_draft_corpus_update(session, first, first_changed)
    assert first_update_id

    second_changed = await check_source(
        session,
        second,
        fetcher=_fetcher("第一条 条文甲。 第二条 条文乙（修订）。 第三条 条文丙。"),
    )
    merged_id = await maybe_draft_corpus_update(session, second, second_changed)
    # 两个来源并入同一张待审草稿，而不是各建一张
    assert merged_id == first_update_id
    await session.refresh(second)
    assert second.draft_update_id == first_update_id

    update = await get_update(session, first_update_id)
    texts = {row["article_no"]: row["text"] for row in update.payload["articles"]}
    assert texts["第一条"] == "条文甲（修订）。"
    assert texts["第二条"] == "条文乙（修订）。"
    assert {entry["article_no"] for entry in update.diff["updated"]} == {
        "第一条",
        "第二条",
    }
    assert {entry["source_id"] for entry in update.payload["watch_sources"]} == {
        first.id,
        second.id,
    }
    assert second.url in update.note
    # 第二个来源页还没同步第一条的修订属于「尚未同步」，不算冲突
    assert "不一致" not in update.note
    _, total = await updates.list_updates(
        session, status="pending", law_code="TESTDRAFTMERGE"
    )
    assert total == 1


async def test_auto_draft_merge_conflict_keeps_first_text(session, monkeypatch):
    monkeypatch.setattr(get_settings(), "law_watch_auto_draft", True)
    await import_corpus(
        session,
        _corpus("TESTDRAFTCLASH", "2026.12.1", [("第一条", "目的", "条文甲。")]),
    )
    first = await _make_source(
        session, "TESTDRAFTCLASH", "https://example.gov.cn/clash-a"
    )
    second = await _make_source(
        session, "TESTDRAFTCLASH", "https://example.gov.cn/clash-b"
    )
    await check_source(session, first, fetcher=_fetcher("第一条 条文甲。"))
    await check_source(session, second, fetcher=_fetcher("第一条 条文甲。"))

    first_changed = await check_source(
        session, first, fetcher=_fetcher("第一条 条文甲（甲版）。")
    )
    update_id = await maybe_draft_corpus_update(session, first, first_changed)
    assert update_id

    second_changed = await check_source(
        session, second, fetcher=_fetcher("第一条 条文甲（乙版）。")
    )
    assert await maybe_draft_corpus_update(session, second, second_changed) == update_id

    update = await get_update(session, update_id)
    # 先到先得：先入草稿的正文不被后来的来源静默覆盖，冲突条号写进备注
    assert update.payload["articles"][0]["text"] == "条文甲（甲版）。"
    assert "第一条" in update.note
    assert "不一致" in update.note


async def test_auto_draft_does_not_merge_into_human_update(session, monkeypatch):
    monkeypatch.setattr(get_settings(), "law_watch_auto_draft", True)
    await import_corpus(
        session,
        _corpus("TESTDRAFTHUMAN", "2026.12.1", [("第一条", "目的", "条文甲。")]),
    )
    human = await updates.create_update(
        session,
        _corpus("TESTDRAFTHUMAN", "2026.12.2", [("第一条", "目的", "条文甲（人工版）。")]),
        note="人工提交",
        created_by="admin@idca.local",
    )
    item = await _make_source(
        session, "TESTDRAFTHUMAN", "https://example.gov.cn/draft-human"
    )
    await check_source(session, item, fetcher=_fetcher("第一条 条文甲。"))
    changed = await check_source(
        session, item, fetcher=_fetcher("第一条 条文甲（来源版）。")
    )
    draft_id = await maybe_draft_corpus_update(session, item, changed)
    # 人工更新单不参与合并：自动建单另起一张，人工单内容原样保留
    assert draft_id
    assert draft_id != human.id
    await session.refresh(human)
    assert human.payload["articles"][0]["text"] == "条文甲（人工版）。"
    assert human.status == "pending"
