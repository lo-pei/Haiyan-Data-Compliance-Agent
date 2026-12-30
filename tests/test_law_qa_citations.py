"""法规问答引用快照：快照与现行条文对比、basis 原句核验、record_id 回填与只读性。"""

import copy
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from conftest import TENANT_A, TENANT_B, auth_header
from sqlalchemy import delete, func, select

from idca.domains.auth.service import AuthService
from idca.platform.models import AuditLog, LawArticle, LawQaRecord, new_id

ASK_PATH = "/api/v1/law/ask"
RECORD_PATH = "/api/v1/law/qa-records/{record_id}"
CITATIONS_PATH = "/api/v1/law/qa-records/{record_id}/citations"
SESSION_PATH = "/api/v1/law/qa-sessions/{session_id}"

QUOTE_45 = "个人有权向个人信息处理者查阅、复制其个人信息。"
CONTENT_45 = (
    QUOTE_45
    + "个人请求将个人信息转移至其指定的个人信息处理者，符合条件的，应当提供转移的途径。"
)
CONTENT_39 = (
    "向境外提供个人信息的，应当告知境外接收方的名称、联系方式与处理目的，"
    "并取得个人的单独同意。"
)
CONTENT_99 = "本法施行日期与过渡安排。"

SNAPSHOT_KEYS = {
    "article_id",
    "law_code",
    "law_name",
    "article_no",
    "topic",
    "content",
    "corpus_version",
    "effective_date",
    "source_url",
}
CURRENT_KEYS = {
    "available",
    "article_id",
    "content",
    "topic",
    "corpus_version",
    "effective_date",
    "source_url",
    "message",
}
DIFF_KEYS = {
    "law_code",
    "law_name",
    "article_no",
    "snapshot",
    "current",
    "changed",
    "status",
    "changes",
}
BASIS_CHECK_KEYS = {
    "article_no",
    "law_name",
    "article_id",
    "quote",
    "reason",
    "snapshot_found",
    "snapshot_article_no",
    "quote_verified",
    "note",
}
TOP_KEYS = {
    "record_id",
    "snapshot_available",
    "status",
    "total",
    "changed_count",
    "unavailable_count",
    "items",
    "basis",
    "message",
}


@pytest_asyncio.fixture(autouse=True)
async def _cleanup():
    """记录本用例创建的法规代码与问答记录，结束后清理，避免污染共享测试库。"""
    state = {"law_codes": set(), "record_ids": set()}
    yield state
    from idca.platform.db import get_session_factory

    async with get_session_factory()() as db:
        if state["record_ids"]:
            await db.execute(
                delete(LawQaRecord).where(LawQaRecord.id.in_(state["record_ids"]))
            )
        if state["law_codes"]:
            await db.execute(
                delete(LawArticle).where(LawArticle.law_code.in_(state["law_codes"]))
            )
        await db.commit()


def _new_law_code() -> str:
    return f"QC{uuid.uuid4().hex[:10].upper()}"


def _article(
    law_code: str,
    article_no: str,
    content: str,
    *,
    law_name: str = "测试引用法",
    topic: str = "",
    corpus_version: str = "2026.12.1",
    effective_date: str = "2026-01-01",
    source_url: str = "https://example.test/law",
    article_id: str | None = None,
) -> LawArticle:
    return LawArticle(
        id=article_id or new_id(),
        law_code=law_code,
        law_name=law_name,
        article_no=article_no,
        topic=topic,
        content=content,
        corpus_version=corpus_version,
        effective_date=effective_date,
        source_url=source_url,
    )


async def _add_articles(session, state, *articles: LawArticle) -> None:
    session.add_all(articles)
    await session.commit()
    for article in articles:
        state["law_codes"].add(article.law_code)


def _retrieved(article: LawArticle) -> dict:
    """问答时 retrieved 里的一条快照，形状与 LawArticleRead.model_dump 一致（用 id）。"""
    return {
        "id": article.id,
        "law_code": article.law_code,
        "law_name": article.law_name,
        "article_no": article.article_no,
        "topic": article.topic,
        "content": article.content,
        "effective_date": article.effective_date,
        "source_url": article.source_url,
        "corpus_version": article.corpus_version,
    }


def _basis(
    article: LawArticle,
    *,
    quote: str,
    reason: str,
    article_no: str | None = None,
    article_id: str | None = None,
    law_name: str | None = None,
) -> dict:
    return {
        "article_no": article.article_no if article_no is None else article_no,
        "law_name": article.law_name if law_name is None else law_name,
        "article_id": article.id if article_id is None else article_id,
        "quote": quote,
        "reason": reason,
    }


async def _add_record(
    session,
    state,
    *,
    result,
    tenant_id: str = TENANT_A,
    session_id: str = "",
    question: str = "个人信息的查阅权如何行使",
    status: str = "answered",
    created_at: datetime | None = None,
) -> str:
    record_id = new_id()
    record = LawQaRecord(
        id=record_id,
        tenant_id=tenant_id,
        question=question,
        law_code="QC",
        session_id=session_id,
        prompt_version="law-qa-v2",
        status=status,
        conclusion="应在设置页提供查阅与复制入口。" if status == "answered" else "",
        result=result,
        created_by="reviewer@idca.local",
    )
    if created_at is not None:
        record.created_at = created_at
    session.add(record)
    await session.commit()
    state["record_ids"].add(record_id)
    return record_id


async def _get_citations(client, token: str, record_id: str) -> dict:
    response = await client.get(
        CITATIONS_PATH.format(record_id=record_id), headers=auth_header(token)
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _assert_keys(payload: dict, expected: set[str]) -> None:
    assert set(payload) == expected


async def test_unchanged_snapshot_is_same_and_basis_quote_checked(
    client, tokens, session, _cleanup
):
    code = _new_law_code()
    first = _article(code, "第四十五条", CONTENT_45, topic="查阅、复制与可携带权")
    second = _article(code, "第三十九条", CONTENT_39, topic="出境告知与单独同意")
    await _add_articles(session, _cleanup, first, second)
    retrieved = [_retrieved(first), _retrieved(second)]
    result = {
        "status": "answered",
        "conclusion": "应在设置页提供查阅与复制入口。",
        "retrieved": retrieved,
        "basis": [
            _basis(first, quote=QUOTE_45, reason="直接赋予查阅、复制权"),
            _basis(second, quote="个人有权要求处理者立即删除全部个人信息。", reason="出境条件"),
        ],
    }
    record_id = await _add_record(session, _cleanup, result=result)
    token = tokens["reviewer"]

    data = await _get_citations(client, token, record_id)

    _assert_keys(data, TOP_KEYS)
    assert data["record_id"] == record_id
    assert data["snapshot_available"] is True
    assert data["status"] == "same"
    assert data["total"] == 2
    assert data["changed_count"] == 0
    assert data["unavailable_count"] == 0
    assert data["message"] == "问答时条文快照与现行语料一致"
    assert [item["article_no"] for item in data["items"]] == ["第四十五条", "第三十九条"]

    item = data["items"][0]
    _assert_keys(item, DIFF_KEYS)
    _assert_keys(item["snapshot"], SNAPSHOT_KEYS)
    _assert_keys(item["current"], CURRENT_KEYS)
    assert item["law_code"] == code
    assert item["law_name"] == "测试引用法"
    assert item["article_no"] == "第四十五条"
    assert item["snapshot"] == {
        "article_id": first.id,
        "law_code": code,
        "law_name": "测试引用法",
        "article_no": "第四十五条",
        "topic": "查阅、复制与可携带权",
        "content": CONTENT_45,
        "corpus_version": "2026.12.1",
        "effective_date": "2026-01-01",
        "source_url": "https://example.test/law",
    }
    assert item["current"]["available"] is True
    assert item["current"]["article_id"] == first.id
    assert item["current"]["content"] == CONTENT_45
    assert item["current"]["topic"] == "查阅、复制与可携带权"
    assert item["current"]["corpus_version"] == "2026.12.1"
    assert item["current"]["effective_date"] == "2026-01-01"
    assert item["current"]["source_url"] == "https://example.test/law"
    assert item["current"]["message"]
    assert item["changed"] is False
    assert item["status"] == "same"
    assert item["changes"] == []
    assert data["items"][1]["status"] == "same"
    assert data["items"][1]["snapshot"]["article_id"] == second.id

    assert [b["reason"] for b in data["basis"]] == ["直接赋予查阅、复制权", "出境条件"]
    verified, rewritten = data["basis"]
    _assert_keys(verified, BASIS_CHECK_KEYS)
    assert verified["article_no"] == "第四十五条"
    assert verified["law_name"] == "测试引用法"
    assert verified["article_id"] == first.id
    assert verified["quote"] == QUOTE_45
    assert verified["snapshot_found"] is True
    assert verified["snapshot_article_no"] == "第四十五条"
    assert verified["quote_verified"] is True
    assert verified["note"] == "引用原句可在问答时条文快照中核对"
    assert rewritten["snapshot_found"] is True
    assert rewritten["snapshot_article_no"] == "第三十九条"
    assert rewritten["quote_verified"] is False
    assert rewritten["note"] == "未能在快照原文中逐字匹配，可能为改写"


async def test_changed_current_article_reports_fields_in_fixed_order(
    client, tokens, session, _cleanup
):
    code = _new_law_code()
    all_fields = _article(
        code,
        "第一条",
        "原第一条正文。",
        topic="原要点",
        corpus_version="v1",
        effective_date="2026-01-01",
        source_url="https://example.test/v1",
    )
    partial = _article(
        code,
        "第二条",
        "原第二条正文。",
        topic="原第二条要点",
        corpus_version="v1",
        effective_date="2026-01-01",
        source_url="https://example.test/old",
    )
    untouched = _article(code, "第三条", "原第三条正文。", topic="原第三条要点")
    await _add_articles(session, _cleanup, all_fields, partial, untouched)
    result = {
        "retrieved": [_retrieved(all_fields), _retrieved(partial), _retrieved(untouched)],
        "basis": [],
    }
    record_id = await _add_record(session, _cleanup, result=result)

    # 逐项修改现行条文；顺序故意打乱，期望 changes 仍按固定字段顺序输出
    all_fields.source_url = "https://example.test/v2"
    all_fields.effective_date = "2027-01-01"
    all_fields.corpus_version = "v2"
    all_fields.topic = "新要点"
    all_fields.content = "新第一条正文。"
    partial.content = "新第二条正文。"
    partial.source_url = "https://example.test/new"
    await session.commit()

    data = await _get_citations(client, tokens["reviewer"], record_id)

    assert data["status"] == "changed"
    assert data["snapshot_available"] is True
    assert data["total"] == 3
    assert data["changed_count"] == 2
    assert data["unavailable_count"] == 0
    assert data["message"] == "问答时条文快照与现行语料存在差异：2 条已变化，0 条现行语料缺失"
    assert data["basis"] == []

    first, second, third = data["items"]
    assert first["status"] == "changed"
    assert first["changed"] is True
    assert first["changes"] == [
        "content",
        "topic",
        "corpus_version",
        "effective_date",
        "source_url",
    ]
    assert first["snapshot"]["content"] == "原第一条正文。"
    assert first["snapshot"]["topic"] == "原要点"
    assert first["snapshot"]["corpus_version"] == "v1"
    assert first["snapshot"]["effective_date"] == "2026-01-01"
    assert first["snapshot"]["source_url"] == "https://example.test/v1"
    assert first["current"]["available"] is True
    assert first["current"]["article_id"] == all_fields.id
    assert first["current"]["content"] == "新第一条正文。"
    assert first["current"]["topic"] == "新要点"
    assert first["current"]["corpus_version"] == "v2"
    assert first["current"]["effective_date"] == "2027-01-01"
    assert first["current"]["source_url"] == "https://example.test/v2"

    assert second["status"] == "changed"
    assert second["changed"] is True
    assert second["changes"] == ["content", "source_url"]
    assert second["snapshot"]["content"] == "原第二条正文。"
    assert second["current"]["content"] == "新第二条正文。"
    assert second["current"]["source_url"] == "https://example.test/new"

    assert third["status"] == "same"
    assert third["changed"] is False
    assert third["changes"] == []


async def test_deleted_current_article_is_current_unavailable(
    client, tokens, session, _cleanup
):
    code = _new_law_code()
    gone = _article(code, "第十条", "将被删除的条文。")
    kept = _article(code, "第十一条", "仍存在的条文。")
    await _add_articles(session, _cleanup, gone, kept)
    # 另一部法规的同条号条文不能被误配为现行条文
    other = _article(_new_law_code(), "第十条", "其他法规的第十条。")
    await _add_articles(session, _cleanup, other)
    result = {
        "retrieved": [_retrieved(gone), _retrieved(kept)],
        "basis": [_basis(gone, quote="将被删除的条文。", reason="已删条文引用")],
    }
    record_id = await _add_record(session, _cleanup, result=result)
    gone_id = gone.id
    await session.delete(gone)
    await session.commit()

    data = await _get_citations(client, tokens["reviewer"], record_id)

    assert data["status"] == "changed"
    assert data["snapshot_available"] is True
    assert data["total"] == 2
    assert data["changed_count"] == 0
    assert data["unavailable_count"] == 1
    assert data["message"] == "问答时条文快照与现行语料存在差异：0 条已变化，1 条现行语料缺失"

    missing, same = data["items"]
    assert missing["article_no"] == "第十条"
    assert missing["status"] == "current_unavailable"
    assert missing["changed"] is None
    assert missing["changes"] == []
    assert missing["snapshot"]["article_id"] == gone_id
    assert missing["snapshot"]["content"] == "将被删除的条文。"
    _assert_keys(missing["current"], CURRENT_KEYS)
    assert missing["current"]["available"] is False
    assert missing["current"]["article_id"] == ""
    assert missing["current"]["content"] == ""
    assert missing["current"]["topic"] == ""
    assert missing["current"]["corpus_version"] == ""
    assert missing["current"]["effective_date"] == ""
    assert missing["current"]["source_url"] == ""
    assert missing["current"]["message"]
    assert same["status"] == "same"
    assert same["changed"] is False
    # basis 只依据问答时 retrieved 快照：现行条文被删不影响快照内的原句核验
    assert data["basis"][0]["snapshot_found"] is True
    assert data["basis"][0]["quote_verified"] is True


_MISSING_BASIS = [
    {
        "article_no": "第四十五条",
        "law_name": "测试引用法",
        "article_id": "",
        "quote": QUOTE_45,
        "reason": "旧记录引用一",
    },
    {
        "article_no": "第九十九条",
        "law_name": "测试引用法",
        "article_id": "stale-article-id",
        "quote": "另一条引用",
        "reason": "旧记录引用二",
    },
]


def _missing_result(case: str) -> dict:
    if case == "no_retrieved_key":
        return {"conclusion": "旧记录", "basis": copy.deepcopy(_MISSING_BASIS)}
    if case == "empty_retrieved":
        return {"retrieved": [], "basis": copy.deepcopy(_MISSING_BASIS)}
    if case == "retrieved_none":
        return {"retrieved": None, "basis": copy.deepcopy(_MISSING_BASIS)}
    if case == "retrieved_not_list":
        return {"retrieved": "not-a-list", "basis": copy.deepcopy(_MISSING_BASIS)}
    if case == "retrieved_dict":
        return {
            "retrieved": {"law_code": "X", "article_no": "第四十五条"},
            "basis": copy.deepcopy(_MISSING_BASIS),
        }
    if case == "retrieved_malformed_items":
        return {
            "retrieved": [
                None,
                1,
                "bad",
                {"law_code": "ONLYCODE"},
                {"article_no": "ONLYNO"},
                {},
            ],
            "basis": copy.deepcopy(_MISSING_BASIS),
        }
    if case == "missing_both_keys":
        return {}
    if case == "basis_malformed_items":
        return {
            "retrieved": [],
            "basis": copy.deepcopy(_MISSING_BASIS)
            + ["junk", None, 1, {}, {"article_no": "  ", "quote": ""}],
        }
    raise AssertionError(f"未知用例：{case}")


@pytest.mark.parametrize(
    "case",
    [
        "no_retrieved_key",
        "empty_retrieved",
        "retrieved_none",
        "retrieved_not_list",
        "retrieved_dict",
        "retrieved_malformed_items",
        "missing_both_keys",
        "basis_malformed_items",
    ],
)
async def test_snapshot_missing_returns_200_and_keeps_basis_without_snapshot(
    client, tokens, session, _cleanup, case
):
    code = _new_law_code()
    # 现行语料里确实存在第四十五条且包含该原句：basis 仍不得回查现行语料
    current = _article(code, "第四十五条", CONTENT_45)
    await _add_articles(session, _cleanup, current)
    result = _missing_result(case)
    record_id = await _add_record(session, _cleanup, result=result)

    data = await _get_citations(client, tokens["reviewer"], record_id)

    _assert_keys(data, TOP_KEYS)
    assert data["record_id"] == record_id
    assert data["snapshot_available"] is False
    assert data["status"] == "snapshot_missing"
    assert data["total"] == 0
    assert data["changed_count"] == 0
    assert data["unavailable_count"] == 0
    assert data["items"] == []
    assert data["message"] == "未保存问答时条文快照，无法与现行语料对比"
    expected_basis = [] if case == "missing_both_keys" else _MISSING_BASIS
    assert len(data["basis"]) == len(expected_basis)
    for got, expected in zip(data["basis"], expected_basis, strict=True):
        _assert_keys(got, BASIS_CHECK_KEYS)
        assert got["article_no"] == expected["article_no"]
        assert got["law_name"] == expected["law_name"]
        assert got["article_id"] == expected["article_id"]
        assert got["quote"] == expected["quote"]
        assert got["reason"] == expected["reason"]
        assert got["snapshot_found"] is False
        assert got["snapshot_article_no"] == ""
        assert got["quote_verified"] is None
        assert got["note"] == "未找到对应条文快照"


async def test_result_not_a_dict_is_snapshot_missing(client, tokens, session, _cleanup):
    record_id = await _add_record(session, _cleanup, result=["not", "a", "dict"])

    data = await _get_citations(client, tokens["reviewer"], record_id)

    assert data["record_id"] == record_id
    assert data["snapshot_available"] is False
    assert data["status"] == "snapshot_missing"
    assert data["total"] == 0
    assert data["items"] == []
    assert data["basis"] == []
    assert data["message"] == "未保存问答时条文快照，无法与现行语料对比"


async def test_basis_quote_match_mismatch_and_none_branches(
    client, tokens, session, _cleanup
):
    code = _new_law_code()
    first = _article(code, "第四十五条", CONTENT_45, topic="查阅、复制与可携带权")
    second = _article(code, "第三十九条", CONTENT_39, topic="出境告知与单独同意")
    # 未被检索到的现行条文：不能作为 basis 的匹配来源
    not_retrieved = _article(code, "第九十九条", CONTENT_99)
    await _add_articles(session, _cleanup, first, second, not_retrieved)
    result = {
        "retrieved": [_retrieved(first), _retrieved(second)],
        "basis": [
            {
                "article_no": "第四十五条",
                "law_name": "测试引用法",
                "article_id": first.id,
                "quote": f"  {QUOTE_45}  ",
                "reason": "精确命中（允许首尾空白）",
            },
            {
                "article_no": "第四十五条",
                "law_name": "测试引用法",
                "article_id": first.id,
                "quote": "个人有权要求处理者立即删除其个人信息。",
                "reason": "引文被改写",
            },
            {
                "article_no": "第四十五条",
                "law_name": "测试引用法",
                "article_id": first.id,
                "quote": "",
                "reason": "quote 为空",
            },
            {
                "article_no": "第四十五条",
                "law_name": "测试引用法",
                "article_id": first.id,
                "quote": "   ",
                "reason": "quote 仅空白",
            },
            {
                "article_no": "第九十九条",
                "law_name": "测试引用法",
                "article_id": "",
                "quote": CONTENT_99,
                "reason": "未在检索快照中的条号",
            },
            {
                "article_no": "第四十五条",
                "law_name": "测试引用法",
                "article_id": second.id,
                "quote": CONTENT_39,
                "reason": "article_id 优先于 article_no",
            },
            {
                "article_no": "第三十九条",
                "law_name": "测试引用法",
                "article_id": "",
                "quote": CONTENT_39,
                "reason": "article_id 为空按条号回退",
            },
            {
                "article_no": "第三十九条",
                "law_name": "测试引用法",
                "article_id": "unknown-id",
                "quote": CONTENT_39,
                "reason": "article_id 未命中后按条号回退",
            },
            {
                "article_no": "",
                "law_name": "测试引用法",
                "article_id": first.id,
                "quote": QUOTE_45,
                "reason": "无条号但 article_id 可定位",
            },
            {
                "article_no": "",
                "law_name": "测试引用法",
                "article_id": "",
                "quote": "无法定位的引用",
                "reason": "无条号也无 article_id",
            },
        ],
    }
    record_id = await _add_record(session, _cleanup, result=result)

    data = await _get_citations(client, tokens["reviewer"], record_id)

    assert data["status"] == "same"
    assert data["total"] == 2
    # 保持 result.basis 原顺序
    assert [b["reason"] for b in data["basis"]] == [
        "精确命中（允许首尾空白）",
        "引文被改写",
        "quote 为空",
        "quote 仅空白",
        "未在检索快照中的条号",
        "article_id 优先于 article_no",
        "article_id 为空按条号回退",
        "article_id 未命中后按条号回退",
        "无条号但 article_id 可定位",
        "无条号也无 article_id",
    ]
    expected = [
        (True, "第四十五条", True, "引用原句可在问答时条文快照中核对"),
        (True, "第四十五条", False, "未能在快照原文中逐字匹配，可能为改写"),
        (True, "第四十五条", None, "引用未提供原句，无法逐字核对"),
        (True, "第四十五条", None, "引用未提供原句，无法逐字核对"),
        (False, "", None, "未找到对应条文快照"),
        (True, "第三十九条", True, "引用原句可在问答时条文快照中核对"),
        (True, "第三十九条", True, "引用原句可在问答时条文快照中核对"),
        (True, "第三十九条", True, "引用原句可在问答时条文快照中核对"),
        (True, "第四十五条", True, "引用原句可在问答时条文快照中核对"),
        (False, "", None, "未找到对应条文快照"),
    ]
    for got, (found, snapshot_no, verified, note) in zip(
        data["basis"], expected, strict=True
    ):
        assert got["snapshot_found"] is found
        assert got["snapshot_article_no"] == snapshot_no
        assert got["quote_verified"] is verified
        assert got["note"] == note
    # 原句原样返回（仅首尾空白的引文不被改写）
    assert data["basis"][0]["quote"] == f"  {QUOTE_45}  "
    assert data["basis"][0]["article_id"] == first.id
    assert data["basis"][8]["article_no"] == ""
    assert data["basis"][8]["snapshot_article_no"] == "第四十五条"


async def test_record_id_backfilled_in_detail_and_session_without_db_write(
    client, tokens, session, _cleanup
):
    code = _new_law_code()
    article = _article(code, "第四十五条", CONTENT_45)
    await _add_articles(session, _cleanup, article)
    session_id = f"qa-{uuid.uuid4().hex[:12]}"
    base = datetime.now(UTC)
    empty_result = {
        "status": "answered",
        "conclusion": "旧记录甲",
        "record_id": "",
        "retrieved": [_retrieved(article)],
        "basis": [_basis(article, quote=QUOTE_45, reason="引用")],
    }
    kept_result = {
        "status": "answered",
        "conclusion": "旧记录乙",
        "record_id": "kept-record-id",
    }
    missing_key_result = {"status": "answered", "conclusion": "旧记录丙"}
    rid_empty = await _add_record(
        session, _cleanup, result=empty_result, session_id=session_id, created_at=base
    )
    rid_kept = await _add_record(
        session,
        _cleanup,
        result=kept_result,
        session_id=session_id,
        created_at=base + timedelta(seconds=1),
    )
    rid_missing = await _add_record(
        session,
        _cleanup,
        result=missing_key_result,
        session_id=session_id,
        created_at=base + timedelta(seconds=2),
    )
    token = tokens["reviewer"]

    detail = await client.get(
        RECORD_PATH.format(record_id=rid_empty), headers=auth_header(token)
    )
    assert detail.status_code == 200, detail.text
    detail_data = detail.json()["data"]
    assert detail_data["id"] == rid_empty
    assert detail_data["result"]["record_id"] == rid_empty
    assert detail_data["result"]["conclusion"] == "旧记录甲"
    assert detail_data["result"]["retrieved"] == [_retrieved(article)]

    detail_kept = await client.get(
        RECORD_PATH.format(record_id=rid_kept), headers=auth_header(token)
    )
    assert detail_kept.status_code == 200, detail_kept.text
    assert detail_kept.json()["data"]["result"]["record_id"] == "kept-record-id"

    detail_missing = await client.get(
        RECORD_PATH.format(record_id=rid_missing), headers=auth_header(token)
    )
    assert detail_missing.status_code == 200, detail_missing.text
    assert detail_missing.json()["data"]["result"]["record_id"] == rid_missing

    session_resp = await client.get(
        SESSION_PATH.format(session_id=session_id), headers=auth_header(token)
    )
    assert session_resp.status_code == 200, session_resp.text
    session_data = session_resp.json()["data"]
    assert session_data["total"] == 3
    by_id = {item["id"]: item for item in session_data["items"]}
    assert set(by_id) == {rid_empty, rid_kept, rid_missing}
    assert by_id[rid_empty]["result"]["record_id"] == rid_empty
    assert by_id[rid_kept]["result"]["record_id"] == "kept-record-id"
    assert by_id[rid_missing]["result"]["record_id"] == rid_missing
    assert [item["id"] for item in session_data["items"]] == [
        rid_empty,
        rid_kept,
        rid_missing,
    ]

    # 从会话恢复旧记录后，用回填的 record_id 能直接读取引用快照
    restored_id = by_id[rid_empty]["result"]["record_id"]
    restored = await _get_citations(client, token, restored_id)
    assert restored["record_id"] == restored_id
    assert restored["status"] == "same"

    # /citations 的 record_id 用路径 id，不用 result 里已有的值
    kept_citations = await _get_citations(client, token, rid_kept)
    assert kept_citations["record_id"] == rid_kept

    # 仅响应序列化：数据库里的原 JSON 保持不变
    session.expire_all()
    stored = {
        row.id: row.result
        for row in await session.scalars(
            select(LawQaRecord).where(
                LawQaRecord.id.in_([rid_empty, rid_kept, rid_missing])
            )
        )
    }
    assert stored[rid_empty] == empty_result
    assert stored[rid_kept] == kept_result
    assert stored[rid_missing] == missing_key_result


async def test_citations_not_found_cross_tenant_and_permission(
    client, tokens, session, _cleanup
):
    code = _new_law_code()
    article = _article(code, "第四十五条", CONTENT_45)
    await _add_articles(session, _cleanup, article)
    other_tenant_record = await _add_record(
        session,
        _cleanup,
        tenant_id=TENANT_B,
        result={"retrieved": [_retrieved(article)], "basis": []},
    )
    own_record = await _add_record(
        session,
        _cleanup,
        tenant_id=TENANT_A,
        result={"retrieved": [_retrieved(article)], "basis": []},
    )

    missing = await client.get(
        CITATIONS_PATH.format(record_id="missing-record-id"),
        headers=auth_header(tokens["reviewer"]),
    )
    assert missing.status_code == 404
    cross = await client.get(
        CITATIONS_PATH.format(record_id=other_tenant_record),
        headers=auth_header(tokens["reviewer"]),
    )
    assert cross.status_code == 404
    # 不存在与跨租户返回同一口径，不泄露记录是否存在
    assert cross.json()["message"] == missing.json()["message"]
    reverse = await client.get(
        CITATIONS_PATH.format(record_id=own_record),
        headers=auth_header(tokens["outsider"]),
    )
    assert reverse.status_code == 404

    # 租户 B 能读取自己的记录
    own_b = await _get_citations(client, tokens["outsider"], other_tenant_record)
    assert own_b["record_id"] == other_tenant_record
    assert own_b["status"] == "same"

    # 没有 law:read 权限的账号不可访问
    email = f"no-law-read-{uuid.uuid4().hex[:8]}@idca.local"
    password = "Submitter#12345"
    await AuthService(session).create_user(
        tenant_id=TENANT_A, email=email, password=password, role_codes=("submitter",)
    )
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert login.status_code == 200, login.text
    denied = await client.get(
        CITATIONS_PATH.format(record_id=own_record),
        headers=auth_header(login.json()["data"]["access_token"]),
    )
    assert denied.status_code == 403


async def test_citations_is_read_only_idempotent_and_no_audit(
    client, tokens, session, _cleanup
):
    code = _new_law_code()
    article = _article(code, "第四十五条", CONTENT_45)
    await _add_articles(session, _cleanup, article)
    session_id = f"qa-ro-{uuid.uuid4().hex[:10]}"
    result = {
        "status": "answered",
        "conclusion": "只读检查",
        "record_id": "",
        "retrieved": [_retrieved(article)],
        "basis": [_basis(article, quote=QUOTE_45, reason="引用")],
    }
    record_id = await _add_record(
        session, _cleanup, result=result, session_id=session_id
    )
    article_id = article.id
    token = tokens["reviewer"]

    async def _state() -> dict:
        session.expire_all()
        record = await session.get(LawQaRecord, record_id)
        row = await session.get(LawArticle, article_id)
        audits = await session.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.tenant_id == TENANT_A)
        )
        return {
            "record_result": copy.deepcopy(record.result),
            "record_conclusion": record.conclusion,
            "record_feedback": record.feedback,
            "article": (
                row.law_code,
                row.law_name,
                row.article_no,
                row.topic,
                row.content,
                row.corpus_version,
                row.effective_date,
                row.source_url,
            ),
            "audit_count": int(audits or 0),
        }

    before = await _state()
    first = await _get_citations(client, token, record_id)
    second = await _get_citations(client, token, record_id)
    after = await _state()

    assert first["status"] == "same"
    assert first == second
    assert after == before
    assert after["record_result"]["record_id"] == ""

    # 只读接口只开放 GET
    posted = await client.post(
        CITATIONS_PATH.format(record_id=record_id), headers=auth_header(token)
    )
    assert posted.status_code == 405


class _FakeLlm:
    """替身模型：返回一条可核验的条文引用。"""

    async def complete_json(self, system: str, user: str) -> dict:
        assert "第四十五条" in user
        return {
            "refused": False,
            "refuse_reason": "",
            "conclusion": "应提供查阅与复制入口。",
            "basis": [
                {
                    "article_no": "第四十五条",
                    "quote": QUOTE_45,
                    "reason": "直接赋予查阅、复制权。",
                }
            ],
            "conditions": "",
            "exceptions": "",
            "advice": "",
            "confidence": 0.9,
        }


async def test_ask_record_then_citations_end_to_end(
    client, tokens, session, _cleanup, monkeypatch
):
    code = _new_law_code()
    article = _article(code, "第四十五条", CONTENT_45, topic="查阅、复制与可携带权")
    await _add_articles(session, _cleanup, article)
    monkeypatch.setattr("idca.api.routers.law.build_llm_client", lambda: _FakeLlm())
    token = tokens["reviewer"]

    answered = await client.post(
        ASK_PATH,
        json={"question": "个人信息的查阅权如何行使", "law": code},
        headers=auth_header(token),
    )
    assert answered.status_code == 200, answered.text
    asked = answered.json()["data"]
    assert asked["status"] == "answered"
    record_id = asked["record_id"]
    assert record_id
    _cleanup["record_ids"].add(record_id)
    article_id = article.id

    # /ask 落库时 result 先于 record_id 赋值：库内 record_id 为空
    session.expire_all()
    row = await session.get(LawQaRecord, record_id)
    assert (row.result or {}).get("record_id", "") == ""

    detail = await client.get(
        RECORD_PATH.format(record_id=record_id), headers=auth_header(token)
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["result"]["record_id"] == record_id

    citations = await _get_citations(client, token, record_id)
    assert citations["record_id"] == record_id
    assert citations["snapshot_available"] is True
    assert citations["status"] == "same"
    assert citations["total"] == 1
    snapshot_item = citations["items"][0]
    assert snapshot_item["snapshot"]["article_id"] == article_id
    assert snapshot_item["snapshot"]["content"] == CONTENT_45
    assert snapshot_item["current"]["available"] is True
    assert snapshot_item["current"]["article_id"] == article_id
    assert snapshot_item["changed"] is False
    basis = citations["basis"][0]
    assert basis["snapshot_found"] is True
    assert basis["article_id"] == article_id
    assert basis["snapshot_article_no"] == "第四十五条"
    assert basis["quote_verified"] is True
    assert basis["note"] == "引用原句可在问答时条文快照中核对"
