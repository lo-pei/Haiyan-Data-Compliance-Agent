"""知识库问答的结果装配：模型引用映射、摘录式回退与无命中兜底。

路由层只负责调用 `build_llm_client()` / `KnowledgeRagChannel`，结果映射集中在这里，
保证引用顺序、`index` 编号与 `degraded_reason` 文案一致。
"""

from __future__ import annotations

from collections.abc import Sequence

from idca.domains.knowledge.contracts import (
    RAG_PROMPT_VERSION,
    KnowledgeAskRead,
    KnowledgeCitationRead,
)
from idca.domains.knowledge.markdown import (
    EXTRACTIVE_PREFIX,
    EXTRACTIVE_QUOTE_LIMIT,
    INSUFFICIENT_DEFAULT_ANSWER,
    NO_HIT_ANSWER,
    ChunkHit,
    extract_excerpt,
)
from idca.llm.knowledge_rag import PROMPT_VERSION, RagAnswer

__all__ = [
    "EXTRACTIVE_PREFIX",
    "INSUFFICIENT_DEFAULT_ANSWER",
    "NO_HIT_ANSWER",
    "build_extractive_answer",
    "extractive_result",
    "llm_citations",
    "llm_result",
    "no_hit_result",
]

EXTRACTIVE_MAX_ITEMS = 3


def _citation(
    index: int, hit: ChunkHit, quote: str
) -> KnowledgeCitationRead:
    return KnowledgeCitationRead(
        index=index,
        note_id=hit.note_id,
        note_title=hit.note_title,
        folder=hit.folder,
        heading=hit.heading,
        quote=quote,
        score=round(float(hit.score), 6),
        chunk_index=hit.chunk_index,
    )


def build_extractive_answer(
    hits: Sequence[ChunkHit],
    terms: Sequence[str] | None = None,
    max_items: int = EXTRACTIVE_MAX_ITEMS,
) -> tuple[str, list[KnowledgeCitationRead]]:
    """摘录式回答：不编造结论，列 top 2–3 条原文摘录，quote 必为 chunk 原文连续子串。"""

    selected = list(hits[: max(1, max_items)])
    if not selected:
        return NO_HIT_ANSWER, []
    query_terms = list(terms or [])
    citations: list[KnowledgeCitationRead] = []
    lines: list[str] = [EXTRACTIVE_PREFIX, ""]
    for index, hit in enumerate(selected, start=1):
        quote = extract_excerpt(hit.content, query_terms, limit=EXTRACTIVE_QUOTE_LIMIT)
        citations.append(_citation(index, hit, quote))
        label = f"《{hit.note_title}》"
        if hit.heading:
            label += f"（{hit.heading}）"
        lines.append(f"{index}. {label}")
        quoted = quote.replace("\n", "\n> ")
        lines.append(f"> {quoted}")
        lines.append("")
    return "\n".join(lines).rstrip(), citations


def no_hit_result(question: str) -> KnowledgeAskRead:
    """检索无命中：明确告知暂不能回答，不调用模型、不返回引用。"""

    return KnowledgeAskRead(
        question=question,
        status="insufficient",
        answer=NO_HIT_ANSWER,
        engine="extractive",
        model="",
        prompt_version=RAG_PROMPT_VERSION,
        citations=[],
        retrieved_count=0,
        degraded_reason="",
    )


def extractive_result(
    question: str,
    hits: Sequence[ChunkHit],
    terms: Sequence[str] | None = None,
    *,
    degraded_reason: str = "",
) -> KnowledgeAskRead:
    """摘录式回退：未启用模型 / 模型失败 / 输出无法核验时使用。"""

    answer, citations = build_extractive_answer(hits, terms)
    return KnowledgeAskRead(
        question=question,
        status="answered" if hits else "insufficient",
        answer=answer,
        engine="extractive",
        model="",
        prompt_version=RAG_PROMPT_VERSION,
        citations=citations,
        retrieved_count=len(hits),
        degraded_reason=degraded_reason,
    )


def llm_citations(
    result: RagAnswer, hits: Sequence[ChunkHit]
) -> list[KnowledgeCitationRead]:
    """把已核验的模型引用映射到 chunk 元数据。

    `index` 取模型的 `ref`（1-based 片段编号），与回答正文里的 `[n]` 标注一一对应；
    即使前面的片段引用无效被丢弃，后面的 `[n]` 仍能定位到正确引用。同一 ref 只保留
    第一条可核验引用，保证 `index` 唯一。
    """

    out: list[KnowledgeCitationRead] = []
    seen_refs: set[int] = set()
    for item in result.citations:
        if item.ref in seen_refs:
            continue
        seen_refs.add(item.ref)
        hit = hits[item.chunk_index]
        out.append(_citation(item.ref, hit, item.quote))
    return out


def llm_result(
    question: str,
    result: RagAnswer,
    hits: Sequence[ChunkHit],
    *,
    model: str,
) -> KnowledgeAskRead:
    """模型正常返回（answered / insufficient）时的响应。"""

    citations = llm_citations(result, hits)
    if result.insufficient:
        return KnowledgeAskRead(
            question=question,
            status="insufficient",
            answer=(result.answer or "").strip() or INSUFFICIENT_DEFAULT_ANSWER,
            engine="llm",
            model=model,
            prompt_version=PROMPT_VERSION,
            citations=citations,
            retrieved_count=len(hits),
            degraded_reason="",
        )
    return KnowledgeAskRead(
        question=question,
        status="answered",
        answer=result.answer or "",
        engine="llm",
        model=model,
        prompt_version=PROMPT_VERSION,
        citations=citations,
        retrieved_count=len(hits),
        degraded_reason="",
    )
