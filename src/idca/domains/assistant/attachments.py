"""已附带文件的本地原文检索（P0-2b）。

只允许检索**本次运行附带**的文档：文档 ID 由服务端运行上下文（而不是工具参数）
提供，读取时始终带当前租户条件；仅使用已解析（status="parsed"）且 char_count>0
的文件片段（segments）。命中内容为原文的连续摘录，不调用生成模型。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.knowledge.markdown import (
    ChunkHit,
    ChunkRecord,
    extract_excerpt,
    query_terms,
    retrieve_chunks,
)
from idca.platform.errors import InvalidPayloadError
from idca.platform.models import Document, Segment

# 同一问题在多个附带文件上的得分可能差距很大：仅保留最佳命中分达到全局最高分
# 该比例的文件（避免同名但不相关的文件仅凭通用词进入引用）；limit 仍是总命中上限。
RELATIVE_SCORE_THRESHOLD = 0.5
SHORT_SHA_CHARS = 8


@dataclass(frozen=True)
class AttachedSegment:
    index: int
    heading: str
    text: str
    char_start: int
    char_end: int


@dataclass(frozen=True)
class AttachedDocument:
    id: str
    filename: str
    sha256: str
    char_count: int
    segments: tuple[AttachedSegment, ...] = ()


@dataclass(frozen=True)
class AttachmentSearchResult:
    ok: bool
    summary: str
    data: dict[str, Any] = field(default_factory=dict)
    code: str = ""


def _join_names(names: Sequence[str], limit: int = 3) -> str:
    shown = [str(name or "未命名文件") for name in names[:limit]]
    text = "、".join(f"《{name}》" for name in shown)
    if len(names) > limit:
        text += f" 等 {len(names)} 份"
    return text


async def validate_attached_documents(
    session: AsyncSession,
    *,
    tenant_id: str,
    document_ids: Sequence[str],
) -> tuple[str, ...]:
    """运行前校验：仅接受当前租户、已解析且有正文文本的文件；保持传入顺序。

    错误信息不区分「不存在」与「属于其它租户」，避免泄露跨租户文件是否存在。
    """
    ids = [str(item) for item in (document_ids or ())]
    if not ids:
        return ()
    rows = (
        await session.execute(
            select(
                Document.id,
                Document.filename,
                Document.status,
                Document.char_count,
            ).where(Document.id.in_(ids), Document.tenant_id == tenant_id)
        )
    ).all()
    by_id = {row.id: row for row in rows}
    missing = [doc_id for doc_id in ids if doc_id not in by_id]
    if missing:
        raise InvalidPayloadError(
            "所选文件不存在或无权访问，请重新选择当前租户下的已解析文件"
        )
    unfinished = [
        by_id[doc_id].filename
        for doc_id in ids
        if by_id[doc_id].status != "parsed"
    ]
    if unfinished:
        raise InvalidPayloadError(
            "所选文件尚未解析完成，暂不能用于问答：" + _join_names(unfinished)
        )
    empty = [
        by_id[doc_id].filename
        for doc_id in ids
        if int(by_id[doc_id].char_count or 0) <= 0
    ]
    if empty:
        raise InvalidPayloadError(
            "所选文件没有可检索的文本内容，暂不能用于问答：" + _join_names(empty)
        )
    return tuple(ids)


def format_hit_reference(hit: Mapping[str, Any]) -> str:
    """把命中格式化为带文件名、版本指纹、段落序号/标题与原文摘录的引用行。"""
    version = str(hit.get("sha256_short") or "")[:SHORT_SHA_CHARS] or "无指纹"
    heading = str(hit.get("heading") or "").strip() or "（无标题）"
    filename = str(hit.get("filename") or "").strip() or "未命名文件"
    segment_index = int(hit.get("segment_index") or 0)
    quote = str(hit.get("quote") or "")
    return (
        f"· 文件《{filename}》（版本 {version}）第 {segment_index} 段（0 开始）"
        f" · 标题：{heading}：{quote}"
    )


def attachment_screening_note(data: Mapping[str, Any]) -> str:
    ratio = float(data.get("threshold_ratio", RELATIVE_SCORE_THRESHOLD) or 0)
    excluded = int(data.get("excluded_below_threshold_count", 0) or 0)
    truncated = int(data.get("truncated_document_count", 0) or 0)
    note = f"相关度筛选：已启用（仅保留相关度不低于最高分 {ratio:.0%} 的文件）"
    if excluded:
        note += f"，{excluded} 份低相关文件未列入引用"
    else:
        note += "，本次命中文件均达到阈值、无文件被剔除"
    if truncated:
        note += f"；另有 {truncated} 份达到阈值的文件因展示条数上限未列入"
    return note + "。"


def _empty_data(document_count: int) -> dict[str, Any]:
    return {
        "engine": "local_extractive",
        "generated_by_model": False,
        "total_documents": document_count,
        "searched_documents": document_count,
        "matched_segment_count": 0,
        "matched_document_count": 0,
        "cited_document_count": 0,
        "excluded_below_threshold_count": 0,
        "truncated_document_count": 0,
        "threshold_applied": True,
        "threshold_ratio": RELATIVE_SCORE_THRESHOLD,
        "score_threshold": 0.0,
        "relative_score_filtered": False,
        "hits": [],
        "total": 0,
    }


def _search_loaded_documents(
    documents: Sequence[AttachedDocument], *, query: str, limit: int
) -> AttachmentSearchResult:
    limit = max(1, min(int(limit), 5))
    terms = query_terms(query)
    records: list[ChunkRecord] = []
    meta: dict[str, tuple[AttachedDocument, AttachedSegment]] = {}
    for document in documents:
        for segment in document.segments:
            if not segment.text.strip():
                continue
            key = f"{document.id}:{segment.index}"
            meta[key] = (document, segment)
            records.append(
                ChunkRecord(
                    chunk_id=key,
                    note_id=document.id,
                    note_title=document.filename,
                    heading=segment.heading,
                    content=segment.text,
                    chunk_index=segment.index,
                )
            )

    data = _empty_data(len(documents))
    raw_hits: list[ChunkHit] = (
        retrieve_chunks(records, query, limit=len(records))
        if records and terms
        else []
    )
    if not raw_hits:
        summary = (
            f"未在已附带的 {len(documents)} 份已解析文件中找到相关原文段落。"
            "不会编造内容；可换用更贴近原文的关键词重试。"
        )
        return AttachmentSearchResult(ok=True, summary=summary, data=data)

    # retrieve_chunks 的排序是 score 倒序，并在同分时按文件名/段落下标稳定排序；
    # 因此同一文档的首条命中即其最佳命中，可直接用于跨文档相对阈值。
    by_doc: dict[str, list[ChunkHit]] = {}
    for hit in raw_hits:
        by_doc.setdefault(hit.note_id, []).append(hit)
    doc_by_id = {document.id: document for document in documents}
    best_by_doc = {doc_id: items[0].score for doc_id, items in by_doc.items()}
    top_score = max(best_by_doc.values())
    threshold = top_score * RELATIVE_SCORE_THRESHOLD
    eligible = [
        doc_id for doc_id in by_doc if best_by_doc[doc_id] + 1e-9 >= threshold
    ]
    excluded = len(by_doc) - len(eligible)
    eligible.sort(
        key=lambda doc_id: (
            -best_by_doc[doc_id],
            doc_by_id[doc_id].filename.casefold(),
            doc_id,
        )
    )
    selected_docs = eligible[:limit]
    truncated = len(eligible) - len(selected_docs)

    # 达到阈值的文件先各取一条最佳命中，保证同分/同名的不同版本都能被引用；
    # 剩余名额再按分数从高到低补齐，总命中数始终不超过 limit。
    picked: list[ChunkHit] = [by_doc[doc_id][0] for doc_id in selected_docs]
    remaining = [
        hit for doc_id in selected_docs for hit in by_doc[doc_id][1:]
    ]
    remaining.sort(
        key=lambda hit: (
            -hit.score,
            hit.note_title.casefold(),
            hit.chunk_index,
            hit.note_id,
        )
    )
    picked.extend(remaining[: max(0, limit - len(picked))])
    picked.sort(
        key=lambda hit: (
            -hit.score,
            hit.note_title.casefold(),
            hit.chunk_index,
            hit.note_id,
        )
    )

    hits: list[dict[str, Any]] = []
    for hit in picked:
        document, segment = meta[hit.chunk_id]
        text = segment.text
        quote = extract_excerpt(text, terms)
        char_start = text.find(quote) if quote else -1
        if char_start < 0:
            quote = text
            char_start = 0
        sha256 = document.sha256 or ""
        hits.append(
            {
                "document_id": document.id,
                "filename": document.filename,
                "sha256": sha256,
                "sha256_short": sha256[:SHORT_SHA_CHARS],
                "char_count": document.char_count,
                "segment_index": segment.index,
                "heading": segment.heading,
                "quote": quote,
                # char_start/char_end 是 quote 在所属 segment.text 内的 0 基半开区间；
                # segment_char_start/segment_char_end 保留 Segment 指向原文的偏移。
                "char_start": char_start,
                "char_end": char_start + len(quote),
                "char_range_scope": "segment_text",
                "segment_char_start": segment.char_start,
                "segment_char_end": segment.char_end,
                "score": float(hit.score),
            }
        )

    cited_docs = len({hit["document_id"] for hit in hits})
    data.update(
        {
            "matched_segment_count": len(raw_hits),
            "matched_document_count": len(by_doc),
            "cited_document_count": cited_docs,
            "excluded_below_threshold_count": excluded,
            "truncated_document_count": truncated,
            "score_threshold": round(threshold, 6),
            "relative_score_filtered": excluded > 0,
            "hits": hits,
            "total": len(raw_hits),
        }
    )
    summary = "\n".join(
        [
            "本地原文摘录（未调用生成模型）",
            (
                f"在附带的 {len(documents)} 份已解析文件中检索原文："
                f"初筛命中 {len(raw_hits)} 个候选段落、涉及 {len(by_doc)} 份文件；"
                + attachment_screening_note(data)
                + f"共展示 {len(hits)} 条原文摘录。"
            ),
            *[format_hit_reference(hit) for hit in hits],
            "以上均为附带文件原文的连续摘录，未经生成模型改写；未调用生成模型。",
        ]
    )
    return AttachmentSearchResult(ok=True, summary=summary, data=data)


async def search_attached_documents(
    session: AsyncSession,
    *,
    tenant_id: str,
    document_ids: Sequence[str],
    query: str,
    limit: int = 3,
) -> AttachmentSearchResult:
    """在当前租户内检索本次运行附带文件的原文片段（只读，本地摘录）。"""
    ids = list(dict.fromkeys(str(item) for item in (document_ids or ())))
    if not ids:
        return AttachmentSearchResult(
            ok=False,
            code="no_attached_documents",
            summary=(
                "本次运行未附带任何已解析文件，无法检索附件原文。"
                "请先在首页选择已解析文件后再提问。"
            ),
            data=_empty_data(0),
        )

    doc_rows = (
        await session.execute(
            select(
                Document.id,
                Document.filename,
                Document.sha256,
                Document.status,
                Document.char_count,
            ).where(Document.id.in_(ids), Document.tenant_id == tenant_id)
        )
    ).all()
    by_id = {row.id: row for row in doc_rows}
    missing = [doc_id for doc_id in ids if doc_id not in by_id]
    if missing:
        return AttachmentSearchResult(
            ok=False,
            code="attachments_unavailable",
            summary=(
                f"本次附带的 {len(ids)} 份文件中有 {len(missing)} 份已不存在或无权访问，"
                "未能检索原文。请重新选择首页的已解析文件后再试。"
            ),
            data={
                **_empty_data(0),
                "unavailable_document_ids": missing,
            },
        )
    invalid = [
        doc_id
        for doc_id in ids
        if by_id[doc_id].status != "parsed"
        or int(by_id[doc_id].char_count or 0) <= 0
    ]
    if invalid:
        names = [by_id[doc_id].filename for doc_id in invalid]
        return AttachmentSearchResult(
            ok=False,
            code="attachments_unavailable",
            summary=(
                "本次附带的文件已不再处于已解析状态或没有可检索文本："
                + _join_names(names)
                + "。未能检索原文，请重新选择首页的已解析文件后再试。"
            ),
            data={
                **_empty_data(0),
                "unavailable_document_ids": invalid,
            },
        )

    seg_rows = (
        await session.execute(
            select(
                Segment.document_id,
                Segment.index,
                Segment.heading,
                Segment.text,
                Segment.char_start,
                Segment.char_end,
            )
            .where(
                Segment.document_id.in_(ids),
                Segment.tenant_id == tenant_id,
            )
            .order_by(Segment.document_id, Segment.index)
        )
    ).all()
    segments_by_doc: dict[str, list[AttachedSegment]] = {doc_id: [] for doc_id in ids}
    for row in seg_rows:
        bucket = segments_by_doc.get(row.document_id)
        if bucket is None:
            continue
        bucket.append(
            AttachedSegment(
                index=int(row.index),
                heading=str(row.heading or ""),
                text=str(row.text or ""),
                char_start=int(row.char_start or 0),
                char_end=int(row.char_end or 0),
            )
        )
    documents = [
        AttachedDocument(
            id=by_id[doc_id].id,
            filename=str(by_id[doc_id].filename or ""),
            sha256=str(by_id[doc_id].sha256 or ""),
            char_count=int(by_id[doc_id].char_count or 0),
            segments=tuple(segments_by_doc.get(doc_id, ())),
        )
        for doc_id in ids
    ]
    return _search_loaded_documents(documents, query=query, limit=limit)
