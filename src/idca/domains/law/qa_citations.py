"""法规问答的引用快照对比：问答时 retrieved 条文与现行 LawArticle 对比、basis 原句核验。

问答时落库的 `LawQaRecord.result["retrieved"]` 是当时的 LawArticleRead 快照，
`result["basis"]` 是模型给出的引用（条号、法规名、条文 id、原句与理由）。
本模块只读这些快照与现行语料，便于事后复核引用是否仍与现行条文一致；
不修改问答记录，也不回写快照。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import LawArticle, LawQaRecord

# 顶层对比状态
STATUS_SAME = "same"
STATUS_CHANGED = "changed"
STATUS_SNAPSHOT_MISSING = "snapshot_missing"
# 单条条文对比状态：现行语料中查不到该条文
ITEM_STATUS_CURRENT_UNAVAILABLE = "current_unavailable"

# 逐字段比较的顺序即 changes 列表顺序。
COMPARE_FIELDS: tuple[str, ...] = (
    "content",
    "topic",
    "corpus_version",
    "effective_date",
    "source_url",
)

MESSAGE_SAME = "问答时条文快照与现行语料一致"
MESSAGE_SNAPSHOT_MISSING = "未保存问答时条文快照，无法与现行语料对比"
CURRENT_AVAILABLE_MESSAGE = "现行语料中存在对应条文。"
CURRENT_UNAVAILABLE_MESSAGE = "现行语料中未找到对应条文，无法比对。"

NOTE_QUOTE_VERIFIED = "引用原句可在问答时条文快照中核对"
NOTE_QUOTE_REWRITTEN = "未能在快照原文中逐字匹配，可能为改写"
NOTE_QUOTE_EMPTY = "引用未提供原句，无法逐字核对"
NOTE_SNAPSHOT_MISSING = "未找到对应条文快照"


def _text(value: Any) -> str:
    """对比字段归一为字符串：None 记为空串，其余按 str 输出（不吞掉数字 0）。"""
    return "" if value is None else str(value)


def _identifier(value: Any) -> str:
    """标识类字段（法规代码、条号、条文 id）去掉首尾空白后再用于匹配与输出。"""
    return _text(value).strip()


def _retrieved_snapshots(result: Any) -> list[dict]:
    """从 result.retrieved 提取有效条文快照，保持原顺序；畸形项跳过。

    有效快照至少要能定位现行条文：law_code 与 article_no 均非空。旧记录没有
    retrieved、retrieved 不是列表或没有一条有效条文时返回空列表（snapshot_missing）。
    """
    if not isinstance(result, dict):
        return []
    raw = result.get("retrieved")
    if not isinstance(raw, list):
        return []
    snapshots: list[dict] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        law_code = _identifier(entry.get("law_code"))
        article_no = _identifier(entry.get("article_no"))
        if not law_code or not article_no:
            continue
        # 落库的 LawArticleRead 用 id 表示条文 id；同时兼容 article_id 形状
        article_id = _identifier(entry.get("article_id")) or _identifier(entry.get("id"))
        snapshots.append(
            {
                "article_id": article_id,
                "law_code": law_code,
                "law_name": _text(entry.get("law_name")),
                "article_no": article_no,
                "topic": _text(entry.get("topic")),
                "content": _text(entry.get("content")),
                "corpus_version": _text(entry.get("corpus_version")),
                "effective_date": _text(entry.get("effective_date")),
                "source_url": _text(entry.get("source_url")),
            }
        )
    return snapshots


def _basis_entries(result: Any) -> list[dict]:
    """从 result.basis 提取模型引用，保持原顺序；非对象或完全空白的条目跳过。"""
    if not isinstance(result, dict):
        return []
    raw = result.get("basis")
    if not isinstance(raw, list):
        return []
    entries: list[dict] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        normalized = {
            "article_no": _identifier(entry.get("article_no")),
            "law_name": _text(entry.get("law_name")),
            "article_id": _identifier(entry.get("article_id")),
            "quote": _text(entry.get("quote")),
            "reason": _text(entry.get("reason")),
        }
        if any(normalized.values()):
            entries.append(normalized)
    return entries


def _matching_snapshot(entry: dict, snapshots: list[dict]) -> dict | None:
    """在问答时 retrieved 快照里找引用对应的条文：优先 article_id，其次 article_no。"""
    article_id = entry["article_id"]
    if article_id:
        for snapshot in snapshots:
            if snapshot["article_id"] == article_id:
                return snapshot
    article_no = entry["article_no"]
    if article_no:
        for snapshot in snapshots:
            if snapshot["article_no"] == article_no:
                return snapshot
    return None


def _basis_check(entry: dict, snapshots: list[dict]) -> dict:
    """核验一条 basis 引文：只依据问答时 retrieved 快照，不回查现行语料。"""
    matched = _matching_snapshot(entry, snapshots)
    quote = entry["quote"]
    found = matched is not None
    snapshot_article_no = matched["article_no"] if matched is not None else ""
    quote_verified: bool | None
    if matched is None:
        quote_verified = None
        note = NOTE_SNAPSHOT_MISSING
    else:
        stripped = quote.strip()
        if not stripped:
            quote_verified = None
            note = NOTE_QUOTE_EMPTY
        elif stripped in matched["content"]:
            quote_verified = True
            note = NOTE_QUOTE_VERIFIED
        else:
            quote_verified = False
            note = NOTE_QUOTE_REWRITTEN
    return {
        "article_no": entry["article_no"],
        "law_name": entry["law_name"],
        "article_id": entry["article_id"],
        "quote": quote,
        "reason": entry["reason"],
        "snapshot_found": found,
        "snapshot_article_no": snapshot_article_no,
        "quote_verified": quote_verified,
        "note": note,
    }


async def _current_articles(
    session: AsyncSession, snapshots: list[dict]
) -> dict[tuple[str, str], LawArticle]:
    """按 law_code+article_no 取现行 LawArticle，一次查完所有涉及法规。"""
    codes = {snapshot["law_code"] for snapshot in snapshots}
    rows = await session.scalars(select(LawArticle).where(LawArticle.law_code.in_(codes)))
    current: dict[tuple[str, str], LawArticle] = {}
    for row in rows:
        key = (_identifier(row.law_code), _identifier(row.article_no))
        current[key] = row
    return current


def _current_read(row: LawArticle | None) -> dict:
    if row is None:
        return {
            "available": False,
            "article_id": "",
            "content": "",
            "topic": "",
            "corpus_version": "",
            "effective_date": "",
            "source_url": "",
            "message": CURRENT_UNAVAILABLE_MESSAGE,
        }
    return {
        "available": True,
        "article_id": _identifier(row.id),
        "content": _text(row.content),
        "topic": _text(row.topic),
        "corpus_version": _text(row.corpus_version),
        "effective_date": _text(row.effective_date),
        "source_url": _text(row.source_url),
        "message": CURRENT_AVAILABLE_MESSAGE,
    }


def _diff_item(snapshot: dict, current: dict) -> dict:
    changed: bool | None
    changes: list[str]
    if not current["available"]:
        changed = None
        changes = []
        status = ITEM_STATUS_CURRENT_UNAVAILABLE
    else:
        changes = [
            field for field in COMPARE_FIELDS if snapshot[field] != current[field]
        ]
        changed = bool(changes)
        status = STATUS_CHANGED if changes else STATUS_SAME
    return {
        "law_code": snapshot["law_code"],
        "law_name": snapshot["law_name"],
        "article_no": snapshot["article_no"],
        "snapshot": snapshot,
        "current": current,
        "changed": changed,
        "status": status,
        "changes": changes,
    }


async def citation_snapshot(
    session: AsyncSession,
    record: LawQaRecord,
    *,
    record_id: str | None = None,
) -> dict:
    """生成问答记录的引用快照对比结果。

    只读：不修改 record / LawArticle，也不写审计。`record_id` 由调用方传入路径 id，
    缺省时回落当前记录 id。返回结构对应 `LawQaCitationSnapshotRead`。
    """
    result = record.result
    snapshots = _retrieved_snapshots(result)
    basis = [_basis_check(entry, snapshots) for entry in _basis_entries(result)]
    response_record_id = record_id or record.id

    if not snapshots:
        return {
            "record_id": response_record_id,
            "snapshot_available": False,
            "status": STATUS_SNAPSHOT_MISSING,
            "total": 0,
            "changed_count": 0,
            "unavailable_count": 0,
            "items": [],
            "basis": basis,
            "message": MESSAGE_SNAPSHOT_MISSING,
        }

    current_by_key = await _current_articles(session, snapshots)
    items: list[dict] = []
    changed_count = 0
    unavailable_count = 0
    for snapshot in snapshots:
        row = current_by_key.get((snapshot["law_code"], snapshot["article_no"]))
        item = _diff_item(snapshot, _current_read(row))
        items.append(item)
        if item["status"] == STATUS_CHANGED:
            changed_count += 1
        elif item["status"] == ITEM_STATUS_CURRENT_UNAVAILABLE:
            unavailable_count += 1

    if changed_count or unavailable_count:
        status = STATUS_CHANGED
        message = (
            "问答时条文快照与现行语料存在差异："
            f"{changed_count} 条已变化，{unavailable_count} 条现行语料缺失"
        )
    else:
        status = STATUS_SAME
        message = MESSAGE_SAME
    return {
        "record_id": response_record_id,
        "snapshot_available": True,
        "status": status,
        "total": len(items),
        "changed_count": changed_count,
        "unavailable_count": unavailable_count,
        "items": items,
        "basis": basis,
        "message": message,
    }
