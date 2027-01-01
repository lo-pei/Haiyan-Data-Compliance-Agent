"""本地知识库问答记录（迁移 0098）：持久化快照 / 历史列表 / 实时对比 / 删除 / 导出 / 留存清理。

覆盖：
- ask 自动保存记录并返回 record_id：answered / insufficient / 无引用都保存，
  citations 快照字段（index/note_id/note_title/folder/heading/quote/score/chunk_index、
  note_sha256、note_char_count）正确，引用数量受 top_k 限制，原 ask 行为不变；
- 列表：仅本人 tenant+user、跨用户 / 跨租户隔离、base_id 过滤、时间倒序、
  limit/offset/total、参数校验；
- 详情：未变 same；改正文（保留 note_id）→ content / quote 变化且 quote_present 正确；
  改标题 frontmatter（保留 id）→ title 变化；改章节标题 → heading 变化；
  重命名 / 删除笔记 → note_missing；删除分知识库 / 目录不可用 → base_missing；
  无引用 → no_citations；快照字段不随当前笔记变化；changes 固定顺序；只读不写审计不改文件；
- 删除：本人硬删除、他人 / 跨租户 404、审计只记元数据（无问答原文）、再取 404、total 减少；
- 导出：Markdown / JSON 附件响应（记录标识、引用快照原文与指纹、不读当前笔记不做实时对比）、
  无引用记录、删除分知识库后仍可导出；审计 `knowledge_qa_record_exported` 只记元数据；
  他人 / 跨租户 / 不存在 404、未认证 401、非法格式 422；
- 留存清理：`purge_qa_records` dry-run 只按租户统计、按 created_at 删除过期记录、保留近期记录、
  按租户写 `knowledge_qa_records_purged` 审计（只记保留天数与条数，无问答原文）、
  `days <= 0` 抛 ValueError；
- 迁移：head 升至 0102、0097→0098 升级与降级回 0097、SQLite 结构 / 默认值 / 索引 / 无外键、
  PostgreSQL 离线 DDL。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from conftest import TENANT_A, TENANT_B, auth_header
from sqlalchemy import delete, select

from idca.domains.knowledge.qa_retention import purge_qa_records
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory, init_db
from idca.platform.models import (
    AuditLog,
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeLocalBase,
    KnowledgeNote,
    KnowledgeNoteRevision,
    KnowledgeQaRecord,
    User,
)

WS = "/api/v1/knowledge/workspace"
LOCAL_REASON = "本地知识库仅在本机检索，不调用云端模型"

REVIEWER_EMAIL = "reviewer@idca.local"
ADMIN_EMAIL = "admin@idca.local"
OUTSIDER_EMAIL = "outsider@idca.local"

_USER_IDS: dict[str, str] = {}


# ---------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def ws_root(tmp_path, monkeypatch):
    """每个用例独立的 IDCA_KNOWLEDGE_ROOT（tmp_path/knowledge），并清 get_settings 缓存。"""

    root = tmp_path / "knowledge"
    monkeypatch.setenv("IDCA_KNOWLEDGE_ROOT", str(root))
    get_settings.cache_clear()
    yield root
    get_settings.cache_clear()


async def _reset_knowledge_state() -> None:
    await init_db()
    async with get_session_factory()() as db:
        for model in (
            KnowledgeQaRecord,
            KnowledgeChunk,
            KnowledgeNoteRevision,
            KnowledgeNote,
            KnowledgeBase,
            KnowledgeLocalBase,
        ):
            await db.execute(delete(model))
        await db.commit()


@pytest_asyncio.fixture(autouse=True)
async def _clean_knowledge_tables():
    await _reset_knowledge_state()
    yield
    await _reset_knowledge_state()


def _h(token: str) -> dict[str, str]:
    return auth_header(token)


def _uniq(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8]}"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _parse_dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None, value
    assert parsed.utcoffset().total_seconds() == 0, value
    return parsed


async def _user_id(email: str) -> str:
    if email not in _USER_IDS:
        async with get_session_factory()() as db:
            value = await db.scalar(select(User.id).where(User.email == email))
            assert value, email
            _USER_IDS[email] = str(value)
    return _USER_IDS[email]


async def _account_dir(root: Path, email: str, tenant_id: str = TENANT_A) -> Path:
    return root / tenant_id / await _user_id(email)


async def _get_bases(client, token: str) -> list[dict]:
    response = await client.get(f"{WS}/bases", headers=_h(token))
    assert response.status_code == 200, response.text
    return response.json()["data"]["items"]


async def _create_base(client, token: str, name: str | None = None) -> dict:
    response = await client.post(
        f"{WS}/bases",
        json={"name": name or _uniq("分库"), "description": "", "sync_enabled": False},
        headers=_h(token),
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _create_note(client, token: str, base_id: str, **fields) -> dict:
    response = await client.post(
        f"{WS}/bases/{base_id}/notes", json=fields, headers=_h(token)
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _ask(client, token: str, base_id: str, question: str, top_k: int = 5):
    return await client.post(
        f"{WS}/bases/{base_id}/ask",
        json={"question": question, "top_k": top_k},
        headers=_h(token),
    )


async def _ask_ok(
    client, token: str, base_id: str, question: str, top_k: int = 5
) -> dict:
    response = await _ask(client, token, base_id, question, top_k)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["record_id"], "ask 必须返回 record_id"
    return data


async def _list_records(client, token: str, **params) -> dict:
    response = await client.get(f"{WS}/qa-records", params=params, headers=_h(token))
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _get_record_resp(client, token: str, record_id: str):
    return await client.get(f"{WS}/qa-records/{record_id}", headers=_h(token))


async def _get_record(client, token: str, record_id: str) -> dict:
    response = await _get_record_resp(client, token, record_id)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _audit_rows(*, tenant_id: str = TENANT_A) -> list[AuditLog]:
    async with get_session_factory()() as db:
        rows = list(
            await db.scalars(
                select(AuditLog)
                .where(AuditLog.tenant_id == tenant_id)
                .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
            )
        )
    return rows


async def _audit_for_base(base_id: str, *, tenant_id: str = TENANT_A) -> list[AuditLog]:
    return [
        row for row in await _audit_rows(tenant_id=tenant_id)
        if (row.detail or {}).get("base_id") == base_id
    ]


async def _load_record_row(record_id: str) -> KnowledgeQaRecord | None:
    async with get_session_factory()() as db:
        return await db.scalar(
            select(KnowledgeQaRecord).where(KnowledgeQaRecord.id == record_id)
        )


async def _mutate_record_citations(record_id: str, mutate) -> None:
    async with get_session_factory()() as db:
        row = await db.scalar(
            select(KnowledgeQaRecord).where(KnowledgeQaRecord.id == record_id)
        )
        assert row is not None
        citations = [dict(item) for item in (row.citations or [])]
        mutate(citations)
        row.citations = citations
        await db.commit()


async def _seed_qa_record(
    *,
    tenant_id: str,
    user_id: str,
    created_at: datetime,
    question: str,
    answer: str = "留存测试回答原文",
) -> str:
    """直接落一条问答记录，便于精确控制租户 / 用户与创建时间。"""

    record_id = str(uuid4())
    async with get_session_factory()() as db:
        db.add(
            KnowledgeQaRecord(
                id=record_id,
                tenant_id=tenant_id,
                user_id=user_id,
                base_id="base-retention",
                base_name="留存测试库",
                question=question,
                answer=answer,
                status="answered",
                engine="local-extractive",
                model="",
                prompt_version="local-rag-v1",
                degraded_reason=LOCAL_REASON,
                top_k=3,
                retrieved_count=0,
                citations=[],
                created_at=created_at,
            )
        )
        await db.commit()
    return record_id


# ---------------------------------------------------------------------------
# 1. ask 自动保存 + 引用快照字段
# ---------------------------------------------------------------------------


async def test_ask_persists_record_and_citation_snapshot(ws_root, client, tokens):
    token = tokens["reviewer"]
    base = await _create_base(client, token, name=_uniq("问答快照库"))
    title = "数据出境合规指引"
    folder = "法规"
    content = (
        "# 适用条件\n\n"
        "数据出境需要满足以下条件：通过安全评估并进行标准合同备案。\n\n"
        "其他说明。"
    )
    note = await _create_note(
        client, token, base["id"], title=title, folder=folder, content=content
    )
    assert note["content"] == content

    question = "数据出境需要满足哪些条件？"
    answer = await _ask_ok(client, token, base["id"], question, top_k=1)
    record_id = answer["record_id"]
    # 原 ask 行为与字段保持不变（仅新增 record_id）
    assert answer["question"] == question
    assert answer["status"] == "answered"
    assert answer["engine"] == "local-extractive"
    assert answer["model"] == ""
    assert answer["prompt_version"] == "local-rag-v1"
    assert answer["degraded_reason"] == LOCAL_REASON
    assert 1 <= len(answer["citations"]) <= 1  # top_k=1 限制引用数量
    assert answer["retrieved_count"] >= len(answer["citations"])
    assert "原文摘录" in answer["answer"] or title in answer["answer"]
    citation = answer["citations"][0]
    assert citation["note_id"] == note["id"]
    assert citation["note_title"] == title
    assert citation["folder"] == folder
    assert citation["heading"] == "适用条件"
    assert citation["quote"] and citation["quote"] in content
    assert [item["index"] for item in answer["citations"]] == [1]

    # 自动保存了一条记录
    listed = await _list_records(client, token)
    assert listed["total"] == 1
    assert len(listed["items"]) == 1
    summary = listed["items"][0]
    assert summary["id"] == record_id
    assert summary["base_id"] == base["id"]
    assert summary["base_name"] == base["name"]
    assert summary["question"] == question
    assert summary["status"] == "answered"
    assert summary["engine"] == "local-extractive"
    assert summary["model"] == ""
    assert summary["prompt_version"] == "local-rag-v1"
    assert summary["degraded_reason"] == LOCAL_REASON
    assert summary["retrieved_count"] == answer["retrieved_count"]
    assert summary["top_k"] == 1
    assert summary["citation_count"] == 1
    assert "answer" not in summary and "citations" not in summary
    created = _parse_dt(summary["created_at"])

    # 详情：引用快照字段与 note_sha256 / note_char_count 正确，当前对比 same
    detail = await _get_record(client, token, record_id)
    assert detail["id"] == record_id
    assert detail["answer"] == answer["answer"]
    assert detail["citation_count"] == 1
    assert len(detail["citations"]) == 1
    assert detail["changed_count"] == 0
    assert detail["missing_count"] == 0
    assert detail["comparison_status"] == "same"
    assert "一致" in detail["comparison_message"]
    assert _parse_dt(detail["created_at"]) == created
    snapshot = detail["citations"][0]
    for key in (
        "index",
        "note_id",
        "note_title",
        "folder",
        "heading",
        "quote",
        "score",
        "chunk_index",
    ):
        assert snapshot[key] == citation[key], key
    assert snapshot["note_sha256"] == _sha256(content)
    assert snapshot["note_char_count"] == len(content)
    assert snapshot["status"] == "same"
    assert snapshot["changes"] == []
    current = snapshot["current"]
    assert current["available"] is True
    assert current["note_title"] == title
    assert current["folder"] == folder
    assert current["note_sha256"] == _sha256(content)
    assert current["note_char_count"] == len(content)
    assert current["quote_present"] is True
    assert current["message"]

    # insufficient 同样保存（无引用）
    miss_question = "量子纠缠与火星殖民的预算"
    miss = await _ask_ok(client, token, base["id"], miss_question, top_k=3)
    miss_id = miss["record_id"]
    assert miss_id != record_id
    assert miss["status"] == "insufficient"
    assert miss["citations"] == [] and miss["retrieved_count"] == 0
    assert miss["engine"] == "local-extractive"
    assert miss["prompt_version"] == "local-rag-v1"
    assert miss["degraded_reason"] == LOCAL_REASON
    assert "没有找到" in miss["answer"]
    listed = await _list_records(client, token)
    assert listed["total"] == 2
    assert {item["id"] for item in listed["items"]} == {record_id, miss_id}
    miss_detail = await _get_record(client, token, miss_id)
    assert miss_detail["status"] == "insufficient"
    assert miss_detail["question"] == miss_question
    assert miss_detail["answer"] == miss["answer"]
    assert miss_detail["citations"] == []
    assert miss_detail["citation_count"] == 0
    assert miss_detail["changed_count"] == 0
    assert miss_detail["missing_count"] == 0
    assert miss_detail["comparison_status"] == "no_citations"
    assert miss_detail["comparison_message"] == "本次问答未产生引用快照"

    # 空知识库（无笔记）问答也保存：insufficient + 无引用
    empty_base = await _create_base(client, token, name=_uniq("空库"))
    empty = await _ask_ok(client, token, empty_base["id"], "任意问题", top_k=1)
    assert empty["status"] == "insufficient" and empty["citations"] == []
    listed = await _list_records(client, token)
    assert listed["total"] == 3
    filtered = await _list_records(client, token, base_id=empty_base["id"])
    assert filtered["total"] == 1
    assert filtered["items"][0]["id"] == empty["record_id"]
    assert filtered["items"][0]["base_id"] == empty_base["id"]

    # 分知识库不存在：404 且不保存记录
    missing_before = len((await _list_records(client, token, limit=50))["items"])
    missing = await _ask(
        client, token, str(uuid4()), "数据出境需要满足哪些条件？", top_k=1
    )
    assert missing.status_code == 404, missing.text
    assert missing.json()["code"] == 2001
    assert (
        len((await _list_records(client, token, limit=50))["items"]) == missing_before
    )

    # 审计：knowledge_question_answered 增加 record_id，且不含问题 / 回答原文
    rows = [
        row for row in await _audit_for_base(base["id"])
        if row.event == "knowledge_question_answered"
    ]
    assert len(rows) == 2
    by_record = {row.detail["record_id"]: row.detail for row in rows}
    assert set(by_record) == {record_id, miss_id}
    answered_detail = by_record[record_id]
    assert answered_detail["local"] is True
    assert answered_detail["base_id"] == base["id"]
    assert answered_detail["question_chars"] == len(question)
    assert answered_detail["top_k"] == 1
    assert answered_detail["status"] == "answered"
    assert answered_detail["citations"] == [note["id"]]
    serialized = json.dumps(answered_detail, ensure_ascii=False)
    assert question not in serialized
    assert citation["quote"] not in serialized
    assert answer["answer"] not in serialized
    assert "answer" not in answered_detail
    assert "question" not in answered_detail


# ---------------------------------------------------------------------------
# 2. 列表：仅本人、隔离、过滤、排序、分页、参数校验
# ---------------------------------------------------------------------------


async def test_list_isolation_filters_pagination_and_ordering(ws_root, client, tokens):
    reviewer = tokens["reviewer"]
    admin = tokens["admin"]
    outsider = tokens["outsider"]
    content = "# 适用条件\n\n数据出境需要满足以下条件：通过安全评估并进行标准合同备案。"

    base1 = await _create_base(client, reviewer, name=_uniq("列表库一"))
    base2 = await _create_base(client, reviewer, name=_uniq("列表库二"))
    await _create_note(
        client, reviewer, base1["id"], title="库一笔记", content=content
    )
    await _create_note(
        client, reviewer, base2["id"], title="库二笔记", content=content
    )
    r1 = (await _ask_ok(client, reviewer, base1["id"], "数据出境需要满足哪些条件？"))[
        "record_id"
    ]
    r2 = (await _ask_ok(client, reviewer, base1["id"], "安全评估和标准合同备案？"))[
        "record_id"
    ]
    r3 = (await _ask_ok(client, reviewer, base2["id"], "数据出境安全评估？"))[
        "record_id"
    ]

    # 其他用户各自的记录（用于隔离验证）
    admin_base = await _create_base(client, admin, name=_uniq("管理员库"))
    await _create_note(
        client, admin, admin_base["id"], title="管理员笔记", content=content
    )
    admin_record = (
        await _ask_ok(client, admin, admin_base["id"], "数据出境需要满足哪些条件？")
    )["record_id"]
    outsider_base = await _create_base(client, outsider, name=_uniq("外部库"))
    await _create_note(
        client, outsider, outsider_base["id"], title="外部笔记", content=content
    )
    outsider_record = (
        await _ask_ok(client, outsider, outsider_base["id"], "数据出境需要满足哪些条件？")
    )["record_id"]

    # 仅本人记录；排序 created_at desc, id desc
    listed = await _list_records(client, reviewer)
    assert listed["total"] == 3
    assert [item["id"] for item in listed["items"]] == [r3, r2, r1]
    keys = [
        (_parse_dt(item["created_at"]), item["id"]) for item in listed["items"]
    ]
    assert keys == sorted(keys, reverse=True)
    for item in listed["items"]:
        assert item["base_id"] in {base1["id"], base2["id"]}
        _parse_dt(item["created_at"])

    # base_id 过滤
    only1 = await _list_records(client, reviewer, base_id=base1["id"])
    assert only1["total"] == 2
    assert [item["id"] for item in only1["items"]] == [r2, r1]
    assert all(item["base_id"] == base1["id"] for item in only1["items"])
    only2 = await _list_records(client, reviewer, base_id=base2["id"])
    assert only2["total"] == 1 and only2["items"][0]["id"] == r3
    unknown = await _list_records(client, reviewer, base_id=str(uuid4()))
    assert unknown == {"items": [], "total": 0}
    assert (await _list_records(client, reviewer, base_id=""))["total"] == 3

    # limit / offset / total
    page = await _list_records(client, reviewer, limit=1)
    assert page["total"] == 3 and [i["id"] for i in page["items"]] == [r3]
    page = await _list_records(client, reviewer, limit=1, offset=1)
    assert page["total"] == 3 and [i["id"] for i in page["items"]] == [r2]
    page = await _list_records(client, reviewer, limit=1, offset=2)
    assert page["total"] == 3 and [i["id"] for i in page["items"]] == [r1]
    page = await _list_records(client, reviewer, limit=1, offset=3)
    assert page["total"] == 3 and page["items"] == []
    page = await _list_records(client, reviewer, limit=50, offset=0)
    assert page["total"] == 3 and len(page["items"]) == 3

    # 参数校验
    for bad_params in (
        {"limit": 0},
        {"limit": 51},
        {"offset": -1},
        {"limit": "x"},
        {"offset": "x"},
    ):
        bad = await client.get(
            f"{WS}/qa-records", params=bad_params, headers=_h(reviewer)
        )
        assert bad.status_code == 422, bad_params

    # 用户 / 租户隔离：列表互不可见
    admin_list = await _list_records(client, admin)
    assert admin_list["total"] == 1
    assert [i["id"] for i in admin_list["items"]] == [admin_record]
    outsider_list = await _list_records(client, outsider)
    assert outsider_list["total"] == 1
    assert [i["id"] for i in outsider_list["items"]] == [outsider_record]
    reviewer_ids = {i["id"] for i in (await _list_records(client, reviewer))["items"]}
    assert outsider_record not in reviewer_ids

    # 他人 / 跨租户访问详情与删除：404，且原记录不被删除
    for attacker in (admin, outsider):
        detail_r = await _get_record_resp(client, attacker, r1)
        assert detail_r.status_code == 404, detail_r.text
        assert detail_r.json()["code"] == 2001
        delete_r = await client.delete(f"{WS}/qa-records/{r1}", headers=_h(attacker))
        assert delete_r.status_code == 404, delete_r.text
        assert delete_r.json()["code"] == 2001
    assert (await _get_record_resp(client, reviewer, r1)).status_code == 200
    for other_record in (admin_record, outsider_record):
        cross = await _get_record_resp(client, reviewer, other_record)
        assert cross.status_code == 404, cross.text
        cross_delete = await client.delete(
            f"{WS}/qa-records/{other_record}", headers=_h(reviewer)
        )
        assert cross_delete.status_code == 404
        assert (await _get_record_resp(client, reviewer, other_record)).status_code == 404

    # 未登录：401 且不泄露知识库根路径
    client.cookies.clear()
    for method, url, body in (
        ("get", f"{WS}/qa-records", None),
        ("get", f"{WS}/qa-records/{r1}", None),
        ("delete", f"{WS}/qa-records/{r1}", None),
    ):
        response = await client.request(method.upper(), url, json=body)
        assert response.status_code == 401, (method, url, response.status_code)
        assert str(ws_root) not in response.text
        assert response.json()["data"] is None


# ---------------------------------------------------------------------------
# 3. 详情：实时对比（same / changed / note_missing / base_missing / no_citations）
# ---------------------------------------------------------------------------


async def test_detail_content_and_quote_changes_preserve_snapshot(
    ws_root, client, tokens, monkeypatch
):
    token = tokens["reviewer"]
    account = await _account_dir(ws_root, REVIEWER_EMAIL)
    base = await _create_base(client, token, name=_uniq("内容对比库"))
    content = (
        "# 适用条件\n\n"
        "数据出境需要满足以下条件：通过安全评估并进行标准合同备案。\n\n"
        "其他说明。"
    )
    note = await _create_note(
        client, token, base["id"], title="数据出境合规指引", content=content
    )
    answer = await _ask_ok(client, token, base["id"], "数据出境需要满足哪些条件？")
    record_id = answer["record_id"]
    initial = await _get_record(client, token, record_id)
    assert initial["comparison_status"] == "same"
    n = len(initial["citations"])
    assert n >= 1
    original = initial["citations"][0]
    old_quote = original["quote"]
    assert old_quote and old_quote in content
    old_sha = original["note_sha256"] == _sha256(content)
    assert old_sha and original["note_char_count"] == len(content)

    # 读取详情不写审计、不改笔记文件、不改记录引用快照
    file_path = account / base["dir_name"] / "数据出境合规指引.md"
    assert file_path.is_file()
    audits_before = len(await _audit_for_base(base["id"]))
    file_before = file_path.read_bytes()
    row_before = await _load_record_row(record_id)
    assert row_before is not None
    citations_before = json.loads(json.dumps(row_before.citations, ensure_ascii=False))
    detail_again = await _get_record(client, token, record_id)
    assert detail_again == initial
    assert len(await _audit_for_base(base["id"])) == audits_before
    assert file_path.read_bytes() == file_before
    row_after = await _load_record_row(record_id)
    assert row_after is not None
    assert row_after.citations == citations_before

    # 修改正文（保留 note_id）：quote 不再出现 → content + quote 变化
    content2 = "# 适用条件\n\n更新后的正文：出境活动应当依法接受监管。"
    updated = await client.put(
        f"{WS}/bases/{base['id']}/notes/{note['id']}",
        json={"content": content2},
        headers=_h(token),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["id"] == note["id"]  # 正文修改 id 不变
    assert updated.json()["data"]["content"] == content2

    after_content = await _get_record(client, token, record_id)
    assert after_content["comparison_status"] == "changed"
    assert after_content["changed_count"] == n
    assert after_content["missing_count"] == 0
    assert "条引用变化" in after_content["comparison_message"]
    assert "0 条当前不可用" in after_content["comparison_message"]
    for item in after_content["citations"]:
        # 快照字段保持问答时原值，不被当前笔记覆盖
        assert item["note_sha256"] == original["note_sha256"]
        assert item["note_char_count"] == original["note_char_count"]
        assert item["quote"] == old_quote
        assert item["note_title"] == original["note_title"]
        assert item["folder"] == original["folder"]
        assert item["heading"] == original["heading"]
        assert item["status"] == "changed"
        assert item["changes"] == ["content", "quote"]
        current = item["current"]
        assert current["available"] is True
        assert current["note_title"] == "数据出境合规指引"
        assert current["folder"] == ""
        assert current["note_sha256"] == _sha256(content2)
        assert current["note_char_count"] == len(content2)
        assert current["quote_present"] is False
        assert current["message"] == "原句已不在当前笔记中"

    # 再改为包含旧引文的正文：content 变化但 quote_present=True
    content3 = f"# 适用条件\n\n{old_quote}\n\n补充。"
    updated = await client.put(
        f"{WS}/bases/{base['id']}/notes/{note['id']}",
        json={"content": content3},
        headers=_h(token),
    )
    assert updated.status_code == 200, updated.text
    after_quote = await _get_record(client, token, record_id)
    assert after_quote["comparison_status"] == "changed"
    assert after_quote["changed_count"] == n
    assert after_quote["missing_count"] == 0
    for item in after_quote["citations"]:
        assert item["quote"] == old_quote
        assert item["note_sha256"] == original["note_sha256"]
        assert item["changes"] == ["content"]
        current = item["current"]
        assert current["available"] is True
        assert current["quote_present"] is True
        assert current["note_sha256"] == _sha256(content3)
        assert current["note_char_count"] == len(content3)
        assert current["message"] == "正文或元数据已变化"

    # 未变化的快照（旧 note_sha256）仍保持原值
    row = await _load_record_row(record_id)
    assert row is not None
    assert row.citations == citations_before


async def test_detail_title_and_heading_changes_keep_note_id(ws_root, client, tokens):
    token = tokens["reviewer"]
    account = await _account_dir(ws_root, REVIEWER_EMAIL)
    base = await _create_base(client, token, name=_uniq("标题对比库"))
    body = "# 章节\n\n数据出境需要满足以下条件：通过安全评估。"
    note = await _create_note(
        client, token, base["id"], title="快照标题", content=body
    )
    answer = await _ask_ok(client, token, base["id"], "数据出境需要满足哪些条件？")
    record_id = answer["record_id"]
    initial = await _get_record(client, token, record_id)
    assert initial["comparison_status"] == "same"
    original = initial["citations"][0]
    assert original["note_title"] == "快照标题"
    assert original["heading"] == "章节"
    assert original["quote"] in body

    file_path = account / base["dir_name"] / "快照标题.md"
    assert file_path.is_file()
    assert file_path.read_text(encoding="utf-8") == body

    # 仅改 frontmatter title（文件名不变 → note_id 不变）
    file_path.write_text(
        "---\ntitle: 新标题\n---\n\n" + body, encoding="utf-8"
    )
    note_after = await client.get(
        f"{WS}/bases/{base['id']}/notes/{note['id']}", headers=_h(token)
    )
    assert note_after.status_code == 200, note_after.text
    assert note_after.json()["data"]["id"] == note["id"]
    assert note_after.json()["data"]["title"] == "新标题"

    after_title = await _get_record(client, token, record_id)
    assert after_title["comparison_status"] == "changed"
    assert after_title["changed_count"] == 1
    assert after_title["missing_count"] == 0
    item = after_title["citations"][0]
    assert item["note_title"] == "快照标题"  # 快照不变
    assert item["heading"] == "章节"
    assert item["note_sha256"] == original["note_sha256"]
    assert item["changes"] == ["title"]
    assert item["status"] == "changed"
    current = item["current"]
    assert current["available"] is True
    assert current["note_title"] == "新标题"
    assert current["quote_present"] is True
    assert current["message"] == "正文或元数据已变化"

    # 同时改章节标题与正文（保留 frontmatter title、文件名 → note_id 仍不变）
    new_body = "# 新章节\n\n数据出境需要满足以下条件：通过安全评估。"
    file_path.write_text(
        "---\ntitle: 新标题\n---\n\n" + new_body, encoding="utf-8"
    )
    after_heading = await _get_record(client, token, record_id)
    item = after_heading["citations"][0]
    assert item["note_sha256"] == original["note_sha256"]
    assert item["note_title"] == "快照标题"
    assert item["heading"] == "章节"
    # 固定顺序：content / title / folder / heading / quote；quote 仍在当前笔记中
    assert item["changes"] == ["content", "title", "heading"]
    assert item["status"] == "changed"
    current = item["current"]
    assert current["available"] is True
    assert current["note_title"] == "新标题"
    assert current["note_sha256"] == _sha256(new_body)
    assert current["note_char_count"] == len(new_body)
    assert current["quote_present"] is True
    assert item["changes"].index("content") < item["changes"].index("title")
    assert item["changes"].index("title") < item["changes"].index("heading")


async def test_detail_changes_order_uses_stored_snapshot(ws_root, client, tokens):
    token = tokens["reviewer"]
    base = await _create_base(client, token, name=_uniq("顺序对比库"))
    content = "# 原章节\n\n数据出境需要满足以下条件：通过安全评估。"
    note = await _create_note(
        client,
        token,
        base["id"],
        title="字段顺序笔记",
        folder="原目录",
        content=content,
    )
    answer = await _ask_ok(client, token, base["id"], "数据出境需要满足哪些条件？")
    record_id = answer["record_id"]
    initial = await _get_record(client, token, record_id)
    assert initial["comparison_status"] == "same"
    assert initial["citations"][0]["note_id"] == note["id"]
    assert initial["citations"][0]["folder"] == "原目录"

    # 直接改写落库快照：模拟旧快照与当前笔记五项都不同，验证顺序与快照不被覆盖
    def _mutate(citations: list[dict]) -> None:
        citations[0]["note_sha256"] = "0" * 64
        citations[0]["note_title"] = "旧标题-快照"
        citations[0]["folder"] = "旧目录-快照"
        citations[0]["heading"] = "旧章节-快照"
        citations[0]["quote"] = "不存在的旧引文-快照"
        citations[0]["note_char_count"] = 1

    await _mutate_record_citations(record_id, _mutate)
    detail = await _get_record(client, token, record_id)
    assert detail["comparison_status"] == "changed"
    assert detail["changed_count"] == 1
    assert detail["missing_count"] == 0
    item = detail["citations"][0]
    # 快照字段原样返回，绝不使用当前笔记覆盖
    assert item["note_sha256"] == "0" * 64
    assert item["note_title"] == "旧标题-快照"
    assert item["folder"] == "旧目录-快照"
    assert item["heading"] == "旧章节-快照"
    assert item["quote"] == "不存在的旧引文-快照"
    assert item["note_char_count"] == 1
    assert item["changes"] == ["content", "title", "folder", "heading", "quote"]
    assert item["status"] == "changed"
    current = item["current"]
    assert current["available"] is True
    assert current["note_title"] == "字段顺序笔记"
    assert current["folder"] == "原目录"
    assert current["note_sha256"] == _sha256(content)
    assert current["note_char_count"] == len(content)
    assert current["quote_present"] is False
    assert current["message"] == "原句已不在当前笔记中"
    # 对比后落库快照保持不变
    row = await _load_record_row(record_id)
    assert row is not None
    assert row.citations[0]["quote"] == "不存在的旧引文-快照"
    assert row.citations[0]["note_sha256"] == "0" * 64


async def test_detail_heading_stable_when_chunk_index_shifts(ws_root, client, tokens):
    token = tokens["reviewer"]
    base = await _create_base(client, token, name=_uniq("分块漂移库"))
    quote_body = "数据出境需要满足以下条件：通过安全评估并进行标准合同备案。"
    content = f"# 甲章节\n\n{'甲' * 850}\n\n# 乙章节\n\n{quote_body}"
    note = await _create_note(
        client, token, base["id"], title="多章节笔记", content=content
    )
    answer = await _ask_ok(client, token, base["id"], "数据出境需要满足哪些条件？")
    record_id = answer["record_id"]
    assert len(answer["citations"]) == 1
    citation = answer["citations"][0]
    assert citation["heading"] == "乙章节"
    assert citation["chunk_index"] == 2  # 甲章节 2 块之后
    initial = await _get_record(client, token, record_id)
    assert initial["comparison_status"] == "same"
    original = initial["citations"][0]

    # 加长甲章节使后面的乙章节块序号从 2 漂移到 3；原句与标题均未变
    content2 = f"# 甲章节\n\n{'乙' * 2000}\n\n# 乙章节\n\n{quote_body}"
    updated = await client.put(
        f"{WS}/bases/{base['id']}/notes/{note['id']}",
        json={"content": content2},
        headers=_h(token),
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["id"] == note["id"]

    detail = await _get_record(client, token, record_id)
    assert detail["comparison_status"] == "changed"
    assert detail["changed_count"] == 1
    assert detail["missing_count"] == 0
    item = detail["citations"][0]
    assert item["chunk_index"] == 2  # 快照仍保留问答时的块序号
    assert item["heading"] == "乙章节"
    assert item["note_sha256"] == original["note_sha256"]
    # 正文整体 sha 变化 → content；包含原句的当前分块标题仍为「乙章节」→ 不报 heading
    assert item["changes"] == ["content"]
    current = item["current"]
    assert current["available"] is True
    assert current["quote_present"] is True
    assert current["note_sha256"] == _sha256(content2)
    assert current["note_char_count"] == len(content2)
    assert current["message"] == "正文或元数据已变化"


async def test_detail_note_missing_after_rename_and_delete(ws_root, client, tokens):
    token = tokens["reviewer"]
    base = await _create_base(client, token, name=_uniq("缺笔记库"))
    body = "# 章节\n\n数据出境需要满足以下条件：通过安全评估。"
    note = await _create_note(
        client, token, base["id"], title="待重命名笔记", content=body
    )
    answer = await _ask_ok(client, token, base["id"], "数据出境需要满足哪些条件？")
    record_id = answer["record_id"]
    initial = await _get_record(client, token, record_id)
    assert initial["comparison_status"] == "same"
    original = initial["citations"][0]
    n = len(initial["citations"])

    # 重命名 → 文件改名 → note_id 变化 → 旧快照找不到当前笔记
    renamed = await client.put(
        f"{WS}/bases/{base['id']}/notes/{note['id']}",
        json={"title": "改名后的笔记"},
        headers=_h(token),
    )
    assert renamed.status_code == 200, renamed.text
    renamed_note = renamed.json()["data"]
    assert renamed_note["id"] != note["id"]
    assert renamed_note["title"] == "改名后的笔记"

    detail = await _get_record(client, token, record_id)
    assert detail["comparison_status"] == "changed"
    assert detail["changed_count"] == 0
    assert detail["missing_count"] == n
    assert "0 条引用变化" in detail["comparison_message"]
    assert f"{n} 条当前不可用" in detail["comparison_message"]
    for item in detail["citations"]:
        assert item["status"] == "note_missing"
        assert item["changes"] == []
        assert item["quote"] == original["quote"]
        assert item["note_sha256"] == original["note_sha256"]
        assert item["note_title"] == original["note_title"]
        assert item["folder"] == original["folder"]
        assert item["heading"] == original["heading"]
        current = item["current"]
        assert current["available"] is False
        assert current["note_title"] == ""
        assert current["folder"] == ""
        assert current["note_sha256"] == ""
        assert current["note_char_count"] == 0
        assert current["quote_present"] is None
        assert "未找到" in current["message"]

    # 删除改名后的笔记：仍是 note_missing，且不消耗 / 修改快照
    deleted = await client.delete(
        f"{WS}/bases/{base['id']}/notes/{renamed_note['id']}", headers=_h(token)
    )
    assert deleted.status_code == 200, deleted.text
    after_delete = await _get_record(client, token, record_id)
    assert after_delete["citations"] == detail["citations"]
    assert after_delete["missing_count"] == n
    row = await _load_record_row(record_id)
    assert row is not None
    assert row.citations[0]["note_sha256"] == original["note_sha256"]


async def test_detail_base_missing_after_delete_or_directory_unavailable(
    ws_root, client, tokens
):
    token = tokens["reviewer"]
    account = await _account_dir(ws_root, REVIEWER_EMAIL)
    content = "# 适用条件\n\n数据出境需要满足以下条件：通过安全评估。"

    # 1) 删除分知识库（登记行与目录移除到 .trash）→ base_missing，历史仍可读
    base1 = await _create_base(client, token, name=_uniq("删除分库"))
    await _create_note(client, token, base1["id"], title="删除分库笔记", content=content)
    r1 = (
        await _ask_ok(client, token, base1["id"], "数据出境需要满足哪些条件？")
    )["record_id"]
    initial = await _get_record(client, token, r1)
    assert initial["comparison_status"] == "same"
    original = initial["citations"][0]
    n = len(initial["citations"])
    deleted_base = await client.delete(f"{WS}/bases/{base1['id']}", headers=_h(token))
    assert deleted_base.status_code == 200, deleted_base.text

    listed = await _list_records(client, token, base_id=base1["id"])
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == r1
    assert listed["items"][0]["base_name"] == base1["name"]

    detail = await _get_record(client, token, r1)
    assert detail["comparison_status"] == "changed"
    assert detail["changed_count"] == 0
    assert detail["missing_count"] == n
    assert f"{n} 条当前不可用" in detail["comparison_message"]
    for item in detail["citations"]:
        assert item["status"] == "base_missing"
        assert item["changes"] == []
        assert item["quote"] == original["quote"]
        assert item["note_sha256"] == original["note_sha256"]
        assert item["note_title"] == original["note_title"]
        current = item["current"]
        assert current["available"] is False
        assert current["note_title"] == ""
        assert current["folder"] == ""
        assert current["note_sha256"] == ""
        assert current["note_char_count"] == 0
        assert current["quote_present"] is None
        assert "不可用" in current["message"]
    row = await _load_record_row(r1)
    assert row is not None
    assert row.citations[0]["note_sha256"] == original["note_sha256"]

    # 2) 登记行仍在但目录不可用 → base_missing；详情只读，不重建目录
    base2 = await _create_base(client, token, name=_uniq("目录缺失库"))
    await _create_note(client, token, base2["id"], title="目录缺失笔记", content=content)
    r2 = (
        await _ask_ok(client, token, base2["id"], "数据出境需要满足哪些条件？")
    )["record_id"]
    base_dir = account / base2["dir_name"]
    assert base_dir.is_dir()
    shutil.rmtree(base_dir)
    assert not base_dir.exists()

    detail2 = await _get_record(client, token, r2)
    assert detail2["comparison_status"] == "changed"
    assert detail2["missing_count"] == len(detail2["citations"]) >= 1
    assert detail2["changed_count"] == 0
    assert all(
        item["status"] == "base_missing" and item["changes"] == []
        for item in detail2["citations"]
    )
    assert all(
        item["current"]["available"] is False
        and item["current"]["quote_present"] is None
        for item in detail2["citations"]
    )
    assert not base_dir.exists(), "读取问答详情不应重建 / 创建分知识库目录"


async def test_detail_no_citations_survives_base_removal(ws_root, client, tokens):
    token = tokens["reviewer"]
    base = await _create_base(client, token, name=_uniq("无引用库"))
    await _create_note(
        client,
        token,
        base["id"],
        title="无关笔记",
        content="# 其他\n\n这里是完全无关的普通内容。",
    )
    record_id = (
        await _ask_ok(client, token, base["id"], "量子纠缠与火星殖民的预算", top_k=3)
    )["record_id"]
    detail = await _get_record(client, token, record_id)
    assert detail["comparison_status"] == "no_citations"
    assert detail["comparison_message"] == "本次问答未产生引用快照"
    assert detail["citations"] == []
    assert detail["citation_count"] == 0
    assert detail["changed_count"] == 0
    assert detail["missing_count"] == 0

    # 删除分知识库后：无引用的记录仍可读，状态仍为 no_citations（没有引用可标记缺失）
    deleted = await client.delete(f"{WS}/bases/{base['id']}", headers=_h(token))
    assert deleted.status_code == 200, deleted.text
    again = await _get_record(client, token, record_id)
    assert again["comparison_status"] == "no_citations"
    assert again["comparison_message"] == "本次问答未产生引用快照"
    assert again["citations"] == []
    assert again["missing_count"] == 0
    listed = await _list_records(client, token, base_id=base["id"])
    assert listed["total"] == 1 and listed["items"][0]["id"] == record_id


# ---------------------------------------------------------------------------
# 4. 删除 + 审计（无问答原文）
# ---------------------------------------------------------------------------


async def test_delete_record_isolation_audit_and_list_total(ws_root, client, tokens):
    token = tokens["reviewer"]
    admin = tokens["admin"]
    outsider = tokens["outsider"]
    base = await _create_base(client, token, name=_uniq("删除库"))
    question_marker = "问题原文标记-QUESTION-7c2d"
    answer_marker = "回答原文标记-ANSWER-9f3a"
    quote_marker = "引文标记-QUOTE-4b6e"
    content = (
        "# 适用条件\n\n"
        f"数据出境需要满足以下条件：通过安全评估。{quote_marker} {answer_marker}"
    )
    await _create_note(client, token, base["id"], title="删除测试笔记", content=content)
    question = f"数据出境需要满足哪些条件？ {question_marker}"
    answer = await _ask_ok(client, token, base["id"], question, top_k=3)
    r1 = answer["record_id"]
    assert question_marker not in answer["answer"]
    assert quote_marker in answer["answer"] or answer_marker in answer["answer"]
    r2 = (
        await _ask_ok(client, token, base["id"], "数据出境安全评估？", top_k=3)
    )["record_id"]

    # ask 审计：带 record_id，无问题 / 回答原文
    ask_rows = [
        row for row in await _audit_for_base(base["id"])
        if row.event == "knowledge_question_answered"
    ]
    assert len(ask_rows) == 2
    ask_by_record = {row.detail["record_id"]: row.detail for row in ask_rows}
    assert set(ask_by_record) == {r1, r2}
    first_ask = ask_by_record[r1]
    assert first_ask["question_chars"] == len(question)
    ask_serialized = json.dumps(first_ask, ensure_ascii=False)
    for marker in (question_marker, answer_marker, quote_marker, question, answer["answer"]):
        assert marker not in ask_serialized

    # 读取列表 / 详情不写审计
    before_read = len(await _audit_rows())
    await _list_records(client, token)
    await _get_record(client, token, r1)
    assert len(await _audit_rows()) == before_read

    # 他人 / 跨租户不能删除
    for attacker in (admin, outsider):
        forbidden = await client.delete(f"{WS}/qa-records/{r1}", headers=_h(attacker))
        assert forbidden.status_code == 404, forbidden.text
        assert forbidden.json()["code"] == 2001
    assert (await _get_record_resp(client, token, r1)).status_code == 200
    assert (await _list_records(client, token))["total"] == 2

    # 本人删除：硬删除，返回 {deleted, record_id}
    deleted = await client.delete(f"{WS}/qa-records/{r1}", headers=_h(token))
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["data"] == {"deleted": True, "record_id": r1}
    assert await _load_record_row(r1) is None
    listed = await _list_records(client, token)
    assert listed["total"] == 1
    assert [item["id"] for item in listed["items"]] == [r2]
    assert (await _get_record_resp(client, token, r1)).status_code == 404
    again = await client.delete(f"{WS}/qa-records/{r1}", headers=_h(token))
    assert again.status_code == 404, again.text
    assert again.json()["code"] == 2001

    # 删除审计：knowledge_qa_record_deleted，只记 record_id / base_id / citation_count
    delete_rows = [
        row for row in await _audit_rows()
        if row.event == "knowledge_qa_record_deleted"
    ]
    assert len(delete_rows) == 1
    row = delete_rows[0]
    assert row.tenant_id == TENANT_A
    assert row.actor_email == REVIEWER_EMAIL
    detail = row.detail or {}
    assert detail["record_id"] == r1
    assert detail["base_id"] == base["id"]
    assert detail["citation_count"] == len(answer["citations"])
    assert set(detail) - {"trace_id"} == {"record_id", "base_id", "citation_count"}
    serialized = json.dumps(detail, ensure_ascii=False)
    for marker in (
        question_marker,
        answer_marker,
        quote_marker,
        question,
        answer["answer"],
        content,
    ):
        assert marker not in serialized
    assert "question" not in detail and "answer" not in detail


# ---------------------------------------------------------------------------
# 5. 导出（Markdown / JSON）与留存清理
# ---------------------------------------------------------------------------


async def test_export_record_markdown_json_and_audit(ws_root, client, tokens):
    token = tokens["reviewer"]
    base = await _create_base(client, token, name=_uniq("导出库"))
    title = "导出快照笔记"
    folder = "法规"
    quote_marker = "引文标记-EXPORT-3d91"
    question_marker = "问题标记-EXPORT-8a4c"
    content = (
        "# 适用条件\n\n"
        f"数据出境需要满足以下条件：通过安全评估。{quote_marker}\n"
    )
    note = await _create_note(
        client, token, base["id"], title=title, folder=folder, content=content
    )
    question = f"数据出境需要满足哪些条件？ {question_marker}"
    answer = await _ask_ok(client, token, base["id"], question, top_k=2)
    record_id = answer["record_id"]
    citation = answer["citations"][0]
    assert citation["note_id"] == note["id"]

    # Markdown 导出：附件响应 + 保存时的回答与引用快照原文，不做实时对比
    md = await client.get(f"{WS}/qa-records/{record_id}/export", headers=_h(token))
    assert md.status_code == 200, md.text
    assert md.headers["content-type"].startswith("text/markdown")
    disposition = md.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert "filename*=UTF-8''" in disposition
    assert disposition.endswith(".md")
    text = md.text
    assert "# 知识库问答记录" in text
    assert f"- 记录编号：{record_id}" in text
    assert base["name"] in text
    assert "## 问题" in text and question in text
    assert "## 回答" in text and answer["answer"] in text
    assert "## 引用快照（问答时保存，不随当前笔记变化）" in text
    assert f"### 1. {title}" in text
    assert folder in text
    assert citation["quote"] in text
    assert "笔记指纹（SHA-256）" in text and _sha256(content) in text
    assert "不包含当前笔记的实时对比结果" in text
    assert "与当前笔记一致" not in text
    assert "当前标题" not in text

    # JSON 导出：字段与引用快照结构固定
    js = await client.get(
        f"{WS}/qa-records/{record_id}/export?format=json", headers=_h(token)
    )
    assert js.status_code == 200, js.text
    assert js.headers["content-type"].startswith("application/json")
    assert js.headers["content-disposition"].endswith(".json")
    payload = js.json()
    assert set(payload) == {
        "id",
        "base_id",
        "base_name",
        "question",
        "answer",
        "status",
        "engine",
        "model",
        "prompt_version",
        "degraded_reason",
        "top_k",
        "retrieved_count",
        "created_at",
        "citations",
    }
    assert payload["id"] == record_id
    assert payload["base_id"] == base["id"]
    assert payload["base_name"] == base["name"]
    assert payload["question"] == question
    assert payload["answer"] == answer["answer"]
    assert payload["status"] == "answered"
    assert payload["engine"] == "local-extractive"
    assert payload["model"] == ""
    assert payload["prompt_version"] == "local-rag-v1"
    assert payload["degraded_reason"] == LOCAL_REASON
    assert payload["top_k"] == 2
    assert payload["retrieved_count"] == answer["retrieved_count"]
    assert _parse_dt(payload["created_at"])
    assert len(payload["citations"]) == len(answer["citations"])
    first = payload["citations"][0]
    assert set(first) == {
        "index",
        "note_id",
        "note_title",
        "folder",
        "heading",
        "quote",
        "score",
        "chunk_index",
        "note_sha256",
        "note_char_count",
    }
    assert first["note_id"] == note["id"]
    assert first["note_title"] == title
    assert first["folder"] == folder
    assert first["quote"] == citation["quote"]
    assert first["note_sha256"] == _sha256(content)
    assert first["note_char_count"] == len(content)
    assert isinstance(first["score"], float)

    # 导出审计：只记元数据，不含问题 / 回答 / 引文原文
    export_rows = [
        row for row in await _audit_rows() if row.event == "knowledge_qa_record_exported"
    ]
    assert [row.detail["format"] for row in export_rows] == ["md", "json"]
    for row in export_rows:
        assert row.tenant_id == TENANT_A
        assert row.actor_email == REVIEWER_EMAIL
        detail = row.detail or {}
        assert set(detail) - {"trace_id"} == {
            "record_id",
            "base_id",
            "status",
            "format",
            "citation_count",
        }
        assert detail["record_id"] == record_id
        assert detail["base_id"] == base["id"]
        assert detail["status"] == "answered"
        assert detail["citation_count"] == len(answer["citations"])
        serialized = json.dumps(detail, ensure_ascii=False)
        for marker in (question_marker, quote_marker, question, answer["answer"]):
            assert marker not in serialized

    # 他人 / 跨租户 / 不存在 404、未认证 401、非法格式 422，均不写导出审计
    for attacker in (tokens["admin"], tokens["outsider"]):
        denied = await client.get(
            f"{WS}/qa-records/{record_id}/export", headers=_h(attacker)
        )
        assert denied.status_code == 404, denied.text
        assert denied.json()["code"] == 2001
    for suffix in ("", "?format=json"):
        missing = await client.get(
            f"{WS}/qa-records/{uuid4().hex}{suffix}", headers=_h(token)
        )
        assert missing.status_code == 404, missing.text
    client.cookies.clear()  # tokens fixture 登录时写入浏览器 Cookie，先清掉再验证无凭证
    unauth = await client.get(f"{WS}/qa-records/{record_id}/export")
    assert unauth.status_code == 401, unauth.text
    bad_format = await client.get(
        f"{WS}/qa-records/{record_id}/export?format=pdf", headers=_h(token)
    )
    assert bad_format.status_code == 422, bad_format.text
    assert (
        len(
            [
                row
                for row in await _audit_rows()
                if row.event == "knowledge_qa_record_exported"
            ]
        )
        == 2
    )

    # 无引用的问答同样可导出：Markdown 显式说明无快照，JSON citations 为空
    miss = await _ask_ok(client, token, base["id"], "量子纠缠与火星殖民的预算", top_k=3)
    miss_id = miss["record_id"]
    miss_md = await client.get(f"{WS}/qa-records/{miss_id}/export", headers=_h(token))
    assert miss_md.status_code == 200, miss_md.text
    assert "本次问答没有保存引用快照。" in miss_md.text
    miss_js = await client.get(
        f"{WS}/qa-records/{miss_id}/export?format=json", headers=_h(token)
    )
    assert miss_js.status_code == 200, miss_js.text
    miss_payload = miss_js.json()
    assert miss_payload["status"] == "insufficient"
    assert miss_payload["citations"] == []

    # 删除分知识库后仍可导出原记录的保存快照（导出不读取当前笔记）
    deleted_base = await client.delete(f"{WS}/bases/{base['id']}", headers=_h(token))
    assert deleted_base.status_code == 200, deleted_base.text
    after_removal = await client.get(
        f"{WS}/qa-records/{record_id}/export?format=json", headers=_h(token)
    )
    assert after_removal.status_code == 200, after_removal.text
    exported_after = after_removal.json()
    assert exported_after["question"] == question
    assert exported_after["citations"][0]["quote"] == citation["quote"]


async def test_purge_qa_records_dry_run_retention_and_audit(
    ws_root, client, tokens, session
):
    now = datetime.now(UTC)
    old = now - timedelta(days=300)
    recent = now - timedelta(days=30)
    old_a1 = await _seed_qa_record(
        tenant_id=TENANT_A,
        user_id="user-old-a1",
        created_at=old,
        question="旧问题标记-OLD-A1",
    )
    old_a2 = await _seed_qa_record(
        tenant_id=TENANT_A,
        user_id="user-old-a2",
        created_at=old,
        question="旧问题标记-OLD-A2",
    )
    old_b = await _seed_qa_record(
        tenant_id=TENANT_B,
        user_id="user-old-b",
        created_at=old,
        question="旧问题标记-OLD-B",
    )
    keep_a = await _seed_qa_record(
        tenant_id=TENANT_A,
        user_id="user-old-a1",
        created_at=recent,
        question="保留问题标记-NEW-A",
    )
    keep_b = await _seed_qa_record(
        tenant_id=TENANT_B,
        user_id="user-old-b",
        created_at=recent,
        question="保留问题标记-NEW-B",
    )

    # dry-run：只按租户统计，不删除也不写审计
    preview = await purge_qa_records(session, days=180, dry_run=True)
    assert preview.deleted == 3
    assert preview.tenants == {TENANT_A: 2, TENANT_B: 1}
    for record_id in (old_a1, old_a2, old_b, keep_a, keep_b):
        assert await _load_record_row(record_id) is not None
    assert not [
        row for row in await _audit_rows() if row.event == "knowledge_qa_records_purged"
    ]
    assert not [
        row
        for row in await _audit_rows(tenant_id=TENANT_B)
        if row.event == "knowledge_qa_records_purged"
    ]

    # 实际清理：过期记录删除、近期记录保留、按租户写审计（无问答原文）
    report = await purge_qa_records(session, days=180)
    assert report.deleted == 3
    assert report.tenants == {TENANT_A: 2, TENANT_B: 1}
    for record_id in (old_a1, old_a2, old_b):
        assert await _load_record_row(record_id) is None
    for record_id in (keep_a, keep_b):
        assert await _load_record_row(record_id) is not None

    rows_a = [
        row
        for row in await _audit_rows(tenant_id=TENANT_A)
        if row.event == "knowledge_qa_records_purged"
    ]
    rows_b = [
        row
        for row in await _audit_rows(tenant_id=TENANT_B)
        if row.event == "knowledge_qa_records_purged"
    ]
    assert len(rows_a) == 1 and len(rows_b) == 1
    assert rows_a[0].actor_email == "ops-script"
    assert rows_b[0].actor_email == "ops-script"
    assert rows_a[0].detail == {"retention_days": 180, "deleted": 2}
    assert rows_b[0].detail == {"retention_days": 180, "deleted": 1}
    serialized = json.dumps(rows_a[0].detail, ensure_ascii=False)
    assert "旧问题标记" not in serialized
    assert "留存测试回答原文" not in serialized

    # 再次清理：没有新命中、不重复写审计
    again = await purge_qa_records(session, days=180)
    assert again.deleted == 0 and again.tenants == {}
    for tenant_id in (TENANT_A, TENANT_B):
        assert (
            len(
                [
                    row
                    for row in await _audit_rows(tenant_id=tenant_id)
                    if row.event == "knowledge_qa_records_purged"
                ]
            )
            == 1
        )

    # 保留天数必须为正
    for days in (0, -1):
        with pytest.raises(ValueError):
            await purge_qa_records(session, days=days)
    assert await _load_record_row(keep_a) is not None
    assert await _load_record_row(keep_b) is not None


async def test_delete_all_qa_records_scope_isolation_and_audit(
    ws_root, client, tokens
):
    token = tokens["reviewer"]
    outsider = tokens["outsider"]
    content = "# 适用条件\n\n数据出境需要满足以下条件：通过安全评估。"
    base1 = await _create_base(client, token, name=_uniq("批量删除库A"))
    base2 = await _create_base(client, token, name=_uniq("批量删除库B"))
    await _create_note(client, token, base1["id"], title="A 笔记", content=content)
    await _create_note(client, token, base2["id"], title="B 笔记", content=content)
    a1 = (await _ask_ok(client, token, base1["id"], "数据出境需要什么条件？", top_k=2))[
        "record_id"
    ]
    a2 = (await _ask_ok(client, token, base1["id"], "安全评估怎么走？", top_k=2))[
        "record_id"
    ]
    b1 = (await _ask_ok(client, token, base2["id"], "标准合同怎么备案？", top_k=2))[
        "record_id"
    ]
    # 另一租户的记录：跨租户删除全部不得命中
    other_base = await _create_base(client, outsider, name=_uniq("外部库"))
    await _create_note(client, outsider, other_base["id"], title="外部笔记", content=content)
    other_id = (
        await _ask_ok(client, outsider, other_base["id"], "数据出境需要什么条件？", top_k=2)
    )["record_id"]

    # 未认证 401
    client.cookies.clear()
    unauthorized = await client.delete(f"{WS}/qa-records")
    assert unauthorized.status_code == 401, unauthorized.text

    # 按分知识库删除：只删 base1 的 2 条
    scoped = await client.delete(
        f"{WS}/qa-records", params={"base_id": base1["id"]}, headers=_h(token)
    )
    assert scoped.status_code == 200, scoped.text
    assert scoped.json()["data"] == {"deleted": 2, "base_id": base1["id"]}
    assert await _load_record_row(a1) is None
    assert await _load_record_row(a2) is None
    assert await _load_record_row(b1) is not None
    assert await _load_record_row(other_id) is not None
    assert (await _list_records(client, token, base_id=base1["id"]))["total"] == 0
    assert (await _list_records(client, token, base_id=base2["id"]))["total"] == 1

    # 跨租户：outsider 删除全部只删自己那 1 条，不碰 reviewer / TENANT_A
    other_deleted = await client.delete(f"{WS}/qa-records", headers=_h(outsider))
    assert other_deleted.status_code == 200, other_deleted.text
    assert other_deleted.json()["data"] == {"deleted": 1, "base_id": ""}
    assert await _load_record_row(other_id) is None
    assert await _load_record_row(b1) is not None

    # 本人删除全部：剩 1 条被删，再删 0 条
    everything = await client.delete(f"{WS}/qa-records", headers=_h(token))
    assert everything.status_code == 200, everything.text
    assert everything.json()["data"] == {"deleted": 1, "base_id": ""}
    assert await _load_record_row(b1) is None
    assert (
        await _list_records(client, token)
    )["total"] == 0
    again = await client.delete(f"{WS}/qa-records", headers=_h(token))
    assert again.status_code == 200, again.text
    assert again.json()["data"] == {"deleted": 0, "base_id": ""}

    # 审计：按租户各一条，只记范围与条数，不含问答原文
    scoped_rows = [
        row
        for row in await _audit_rows()
        if row.event == "knowledge_qa_records_deleted"
        and (row.detail or {}).get("scope") == "base"
    ]
    assert len(scoped_rows) == 1
    assert scoped_rows[0].tenant_id == TENANT_A
    assert scoped_rows[0].actor_email == REVIEWER_EMAIL
    assert set(scoped_rows[0].detail) - {"trace_id"} == {"scope", "base_id", "deleted"}
    assert scoped_rows[0].detail["base_id"] == base1["id"]
    assert scoped_rows[0].detail["deleted"] == 2

    all_rows_a = [
        row
        for row in await _audit_rows()
        if row.event == "knowledge_qa_records_deleted"
        and (row.detail or {}).get("scope") == "all"
    ]
    all_rows_b = [
        row
        for row in await _audit_rows(tenant_id=TENANT_B)
        if row.event == "knowledge_qa_records_deleted"
    ]
    # reviewer 删两次（第二次 0 条）：两次都写审计，条数如实记录
    assert sorted(row.detail["deleted"] for row in all_rows_a) == [0, 1]
    assert len(all_rows_b) == 1
    assert all_rows_b[0].detail["deleted"] == 1
    serialized = json.dumps([row.detail for row in all_rows_a], ensure_ascii=False)
    assert "数据出境" not in serialized
    assert "标准合同" not in serialized


# ---------------------------------------------------------------------------
# 6. 迁移 0098：head / 链 / SQLite 升级降级 / PostgreSQL 离线 DDL
# ---------------------------------------------------------------------------


def _alembic(root: Path, database_url: str, *args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["IDCA_DATABASE_URL"] = database_url
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def test_migration_head_is_0102_and_chain():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ["0102_revision_check_amendments"]
    head = script.get_revision("0102_revision_check_amendments")
    assert head is not None
    assert head.down_revision == "0101_tenant_time_indexes"
    tenant_time = script.get_revision("0101_tenant_time_indexes")
    assert tenant_time is not None
    assert tenant_time.down_revision == "0100_index_hygiene"
    hygiene = script.get_revision("0100_index_hygiene")
    assert hygiene is not None
    assert hygiene.down_revision == "0099_revision_finding_dispositions"
    dispositions = script.get_revision("0099_revision_finding_dispositions")
    assert dispositions is not None
    assert dispositions.down_revision == "0098_knowledge_qa_records"
    qa_feature = script.get_revision("0098_knowledge_qa_records")
    assert qa_feature is not None
    assert qa_feature.down_revision == "0097_law_impact_notices"
    parent = script.get_revision("0097_law_impact_notices")
    assert parent is not None
    assert parent.down_revision == "0096_revision_confirmations"
    chain = []
    revision = head
    while revision is not None:
        chain.append(revision.revision)
        revision = (
            script.get_revision(revision.down_revision)
            if revision.down_revision
            else None
        )
    assert chain[:11] == [
        "0102_revision_check_amendments",
        "0101_tenant_time_indexes",
        "0100_index_hygiene",
        "0099_revision_finding_dispositions",
        "0098_knowledge_qa_records",
        "0097_law_impact_notices",
        "0096_revision_confirmations",
        "0095_revision_checks",
        "0094_report_snapshots",
        "0093_review_citation_snapshot",
        "0092_data_integrity",
    ]


def test_migration_0098_upgrade_downgrade_roundtrip(tmp_path):
    root = Path(__file__).resolve().parents[1]
    db_file = tmp_path / "knowledge-qa-records-migrate.db"
    url = f"sqlite+aiosqlite:///{db_file.as_posix()}"

    # 先升到父版本 0097：问答记录表尚不存在
    parent = _alembic(root, url, "upgrade", "0097_law_impact_notices")
    assert parent.returncode == 0, parent.stderr + parent.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0097_law_impact_notices",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master where name='knowledge_qa_records'"
            ).fetchone()
            is None
        )
        assert (
            conn.execute(
                "select name from sqlite_master where name='law_impact_notices'"
            ).fetchone()
            is not None
        )

    # 0097 → head（0098 → 0099 → 0100 → 0101）
    upgraded = _alembic(root, url, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr + upgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0102_revision_check_amendments",)
        ]
        info = conn.execute("pragma table_info(knowledge_qa_records)").fetchall()
        assert {row[1]: row[2] for row in info} == {
            "id": "VARCHAR(36)",
            "tenant_id": "VARCHAR(36)",
            "user_id": "VARCHAR(36)",
            "base_id": "VARCHAR(36)",
            "base_name": "VARCHAR(120)",
            "question": "TEXT",
            "answer": "TEXT",
            "status": "VARCHAR(20)",
            "engine": "VARCHAR(40)",
            "model": "VARCHAR(120)",
            "prompt_version": "VARCHAR(40)",
            "degraded_reason": "TEXT",
            "top_k": "INTEGER",
            "retrieved_count": "INTEGER",
            "citations": "JSON",
            "created_at": "DATETIME",
        }
        not_null = {row[1]: row[3] for row in info}
        assert all(not_null.values()), not_null
        defaults = {row[1]: row[4] for row in info}
        assert defaults["base_name"] == "''"
        assert defaults["answer"] == "''"
        assert defaults["status"] == "'answered'"
        assert defaults["engine"] == "''"
        assert defaults["model"] == "''"
        assert defaults["prompt_version"] == "''"
        assert defaults["degraded_reason"] == "''"
        assert defaults["top_k"] == "'5'"
        assert defaults["retrieved_count"] == "'0'"
        assert defaults["citations"] == "'[]'"
        assert "CURRENT_TIMESTAMP" in (defaults["created_at"] or "").upper()
        assert defaults["question"] is None
        assert defaults["id"] is None

        indexes = {
            row[0]
            for row in conn.execute(
                "select name from sqlite_master where type='index' "
                "and tbl_name='knowledge_qa_records'"
            )
        }
        assert {
            "ix_knowledge_qa_records_tenant_id",
            "ix_knowledge_qa_records_user_id",
            "ix_knowledge_qa_records_base_id",
            "ix_knowledge_qa_records_owner_created",
            "ix_knowledge_qa_records_owner_base_created",
        } <= indexes
        composite = {}
        for name in (
            "ix_knowledge_qa_records_owner_created",
            "ix_knowledge_qa_records_owner_base_created",
        ):
            composite[name] = tuple(
                item[2]
                for item in conn.execute(f"pragma index_info('{name}')")
            )
        assert composite["ix_knowledge_qa_records_owner_created"] == (
            "tenant_id",
            "user_id",
            "created_at",
        )
        assert composite["ix_knowledge_qa_records_owner_base_created"] == (
            "tenant_id",
            "user_id",
            "base_id",
            "created_at",
        )
        # 不对本地分知识库建外键（分知识库删除后历史仍应可读）
        assert conn.execute("pragma foreign_key_list(knowledge_qa_records)").fetchall() == []

        # server_default 真实生效（只写必填列即可落库）
        conn.execute(
            "insert into knowledge_qa_records "
            "(id, tenant_id, user_id, base_id, question) values (?, ?, ?, ?, ?)",
            ("qa-1", "tenant-1", "user-1", "base-1", "问题原文"),
        )
        conn.commit()
        legacy = conn.execute(
            "select base_name, answer, status, engine, model, prompt_version, "
            "degraded_reason, top_k, retrieved_count, citations, created_at "
            "from knowledge_qa_records where id='qa-1'"
        ).fetchone()
        assert legacy[:10] == (
            "",
            "",
            "answered",
            "",
            "",
            "",
            "",
            5,
            0,
            "[]",
        )
        assert legacy[10]

        # JSON 列可存引用快照列表
        citations = [{"index": 1, "note_id": "local:b:p", "note_sha256": "a" * 64}]
        conn.execute(
            "insert into knowledge_qa_records "
            "(id, tenant_id, user_id, base_id, base_name, question, answer, status, "
            "engine, model, prompt_version, degraded_reason, top_k, retrieved_count, "
            "citations) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "qa-2",
                "tenant-1",
                "user-1",
                "base-1",
                "分库",
                "问题",
                "回答",
                "answered",
                "local-extractive",
                "",
                "local-rag-v1",
                LOCAL_REASON,
                3,
                2,
                json.dumps(citations, ensure_ascii=False),
            ),
        )
        conn.commit()
        stored = conn.execute(
            "select citations from knowledge_qa_records where id='qa-2'"
        ).fetchone()
        assert json.loads(stored[0]) == citations

    # 降级回 0097：只删除问答记录表及其索引，0097 的复查提示表保留
    downgraded = _alembic(root, url, "downgrade", "0097_law_impact_notices")
    assert downgraded.returncode == 0, downgraded.stderr + downgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0097_law_impact_notices",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master where name='knowledge_qa_records'"
            ).fetchone()
            is None
        )
        assert (
            conn.execute(
                "select name from sqlite_master where type='index' "
                "and name like 'ix_knowledge_qa_records%'"
            ).fetchall()
            == []
        )
        assert (
            conn.execute(
                "select name from sqlite_master where name='law_impact_notices'"
            ).fetchone()
            is not None
        )

    # 再次升级到 head（0098 → 0099 → 0100 → 0101）
    reupgraded = _alembic(root, url, "upgrade", "head")
    assert reupgraded.returncode == 0, reupgraded.stderr + reupgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0102_revision_check_amendments",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master where name='knowledge_qa_records'"
            ).fetchone()
            is not None
        )
        assert conn.execute(
            "select count(*) from knowledge_qa_records"
        ).fetchone() == (0,)


def test_migration_0098_renders_postgres_ddl_offline():
    """离线生成 PostgreSQL DDL：验证 JSON / 默认值 / 索引与无外键兼容。"""
    root = Path(__file__).resolve().parents[1]
    postgres_url = "postgresql+asyncpg://idca:idca@127.0.0.1:5432/idca"
    upgraded = _alembic(
        root,
        postgres_url,
        "upgrade",
        "0097_law_impact_notices:0098_knowledge_qa_records",
        "--sql",
    )
    if upgraded.returncode != 0 and "asyncpg" in (upgraded.stderr or ""):
        pytest.skip("未安装 asyncpg，跳过离线 PostgreSQL DDL 渲染")
    assert upgraded.returncode == 0, upgraded.stderr + upgraded.stdout
    ddl = upgraded.stdout
    assert "CREATE TABLE knowledge_qa_records" in ddl
    assert "id VARCHAR(36) NOT NULL" in ddl
    assert "base_name VARCHAR(120) DEFAULT '' NOT NULL" in ddl
    assert "question TEXT NOT NULL" in ddl
    assert "answer TEXT DEFAULT '' NOT NULL" in ddl
    assert "status VARCHAR(20) DEFAULT 'answered' NOT NULL" in ddl
    assert "degraded_reason TEXT DEFAULT '' NOT NULL" in ddl
    assert "citations JSON DEFAULT '[]' NOT NULL" in ddl
    assert "created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in ddl
    assert "FOREIGN KEY" not in ddl
    for name in (
        "ix_knowledge_qa_records_tenant_id",
        "ix_knowledge_qa_records_user_id",
        "ix_knowledge_qa_records_base_id",
        "ix_knowledge_qa_records_owner_created",
        "ix_knowledge_qa_records_owner_base_created",
    ):
        assert f"CREATE INDEX {name}" in ddl, name

    downgraded = _alembic(
        root,
        postgres_url,
        "downgrade",
        "0098_knowledge_qa_records:0097_law_impact_notices",
        "--sql",
    )
    assert downgraded.returncode == 0, downgraded.stderr + downgraded.stdout
    assert "DROP TABLE knowledge_qa_records" in downgraded.stdout
    for name in (
        "ix_knowledge_qa_records_owner_base_created",
        "ix_knowledge_qa_records_owner_created",
        "ix_knowledge_qa_records_base_id",
        "ix_knowledge_qa_records_user_id",
        "ix_knowledge_qa_records_tenant_id",
    ):
        assert f"DROP INDEX {name}" in downgraded.stdout, name
