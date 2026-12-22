"""知识库 RAG 通道：只依据检索片段作答，引用必须能在对应片段原文中核验。

与 `law_qa` 的引用治理口径一致：`ref` 必须在有效片段范围内，`quote` 归一化
空白后必须是对应片段 `content` 的连续子串；无法核验的引用一律丢弃，全部无效
时由路由层回退为原文摘录式回答。本模块不依赖数据库与 FastAPI，便于单测。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from idca.llm.base import LLMClient

PROMPT_PATH = Path(__file__).parent / "prompts" / "knowledge_rag_v1.md"
PROMPT_VERSION = "knowledge-rag-v1"

# 系统提示约 700 字，用户消息硬上限 5000 字 → 总上下文控制在 ~6000 字内
MAX_USER_CHARS = 5000
MAX_PASSAGE_CHARS = 800
MAX_ANSWER_CHARS = 6000
MAX_QUESTION_CHARS = 1000

_WS_RE = re.compile(r"\s+")
# 回答正文里的引用标注：只认纯数字方括号 `[1]`；排除转义 `\[1\]` 与 Markdown 链接
# `[1](url)`（数字后紧跟半角左括号）。`[x]`、`[ 1 ]`、`[1.]` 等都不算标注。
_ANSWER_REF_RE = re.compile(r"(?<!\\)\[(\d+)\](?!\()")


def normalize_ws(text: str) -> str:
    """压缩空白：连续空白折叠为单个空格并去首尾（用于引用核验）。"""

    return _WS_RE.sub(" ", text or "").strip()


def verify_quote(quote: Any, content: str) -> bool:
    """`quote` 归一化空白后是否为 `content` 原文的连续子串。"""

    if not isinstance(quote, str):
        return False
    normalized = normalize_ws(quote)
    if not normalized:
        return False
    return normalized in normalize_ws(content)


def extract_answer_refs(answer: str) -> list[int]:
    """提取回答正文里的全部 `[n]` 标注（出现顺序，保留重复）。

    只认纯数字方括号；`[x]`、Markdown 链接 `[1](url)`、转义 `\\[1\\]` 均忽略。
    """

    if not isinstance(answer, str) or not answer:
        return []
    return [int(match.group(1)) for match in _ANSWER_REF_RE.finditer(answer)]


def _get(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


@dataclass(slots=True)
class RagCitation:
    """已通过核验的模型引用：`ref` 为 1-based 片段编号，`chunk_index` 为 hits 下标。"""

    ref: int
    quote: str
    chunk_index: int


@dataclass(slots=True)
class RagAnswer:
    """通道返回：`answer=None` 表示输出不可用，由路由层摘录式回退。"""

    answer: str | None = None
    citations: list[RagCitation] = field(default_factory=list)
    insufficient: bool = False
    error: str = ""


def verify_citations(raw: Any, hits: Sequence[Any]) -> list[RagCitation]:
    """独立引用核验：逐条校验 ref 范围与 quote 连续性，丢弃伪造 / 越界 / 重复引用。"""

    if not isinstance(raw, (list, tuple)):
        return []
    contents = [str(_get(hit, "content", "") or "") for hit in hits]
    verified: list[RagCitation] = []
    seen: set[tuple[int, str]] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        ref = item.get("ref")
        if isinstance(ref, bool) or not isinstance(ref, int):
            continue
        if ref < 1 or ref > len(contents):
            continue
        quote = item.get("quote")
        if not isinstance(quote, str):
            continue
        quote = quote.strip()
        if not verify_quote(quote, contents[ref - 1]):
            continue
        key = (ref, normalize_ws(quote))
        if key in seen:
            continue
        seen.add(key)
        verified.append(RagCitation(ref=ref, quote=quote, chunk_index=ref - 1))
    return verified


def build_user_message(
    question: str, hits: Sequence[Any], max_chars: int = MAX_USER_CHARS
) -> str:
    """拼装用户消息：问题 + 带编号的检索片段（标题 / 路径 / heading / 内容）。

    整个用户消息硬上限 `max_chars`（默认 5000 字）；片段过长时按预算截断并标注
    「后文略」，避免超出模型上下文。
    """

    ask = (question or "").strip()[:MAX_QUESTION_CHARS]
    header = f"## 问题\n{ask}\n\n## 检索片段\n"
    footer = "\n请只依据以上片段回答，并按系统提示输出严格 JSON。"
    hits = list(hits)
    budget = max(300, max_chars - len(header) - len(footer))
    count = max(1, len(hits))
    # 每段预算：先扣除标题 / 路径 / 编号等元信息约 120 字
    per_passage = min(MAX_PASSAGE_CHARS, max(160, budget // count - 120))
    blocks: list[str] = []
    for index, hit in enumerate(hits, start=1):
        title = str(_get(hit, "note_title", "") or "")
        folder = str(_get(hit, "folder", "") or "")
        heading = str(_get(hit, "heading", "") or "")
        content = str(_get(hit, "content", "") or "")
        truncated = len(content) > per_passage
        body = content[:per_passage]
        if truncated:
            body += "…（后文略）"
        path = folder or "根目录"
        if heading:
            path = f"{path} / {heading}"
        blocks.append(f"[{index}] 标题：{title}\n路径：{path}\n内容：\n{body}\n\n")
    body_text = "".join(blocks)
    allowed = max_chars - len(header) - len(footer)
    if len(body_text) > allowed:
        body_text = body_text[: max(0, allowed - 1)] + "…"
    return header + body_text + footer


class KnowledgeRagChannel:
    """把问题与检索片段交给模型，返回结构化且经核验的答案。"""

    def __init__(self, client: LLMClient) -> None:
        self.client = client

    async def ask(self, question: str, hits: Sequence[Any]) -> RagAnswer:
        system = PROMPT_PATH.read_text(encoding="utf-8")
        user = build_user_message(question, hits)
        payload = await self.client.complete_json(system, user)
        return self.parse(payload, hits)

    @staticmethod
    def parse(payload: Any, hits: Sequence[Any]) -> RagAnswer:
        """解析模型输出并核验引用；不可用时返回 `answer=None` 与 error 原因。

        `insufficient=true` 是模型的正常拒答结论：保留可核验引用（可为空），不要求
        正文带标注。正常作答（`insufficient=false`）必须「有据可查」：

        - 回答正文必须至少有一个 `[n]` 标注，否则 error="模型回答未标注引用"；
        - 正文里每个 `[n]` 都必须对应一条已核验引用（ref=n），否则
          error="模型回答引用了未核验的片段"——悬空标注不允许保留，由路由回退摘录式。
        """

        if not isinstance(payload, Mapping):
            return RagAnswer(error="模型输出无法解析")
        raw_answer = payload.get("answer")
        answer = raw_answer.strip() if isinstance(raw_answer, str) else ""
        if len(answer) > MAX_ANSWER_CHARS:
            answer = answer[:MAX_ANSWER_CHARS]
        insufficient = payload.get("insufficient") is True
        verified = verify_citations(payload.get("citations"), hits)
        citations = [
            RagCitation(ref=item.ref, quote=item.quote, chunk_index=item.chunk_index)
            for item in verified
        ]
        if insufficient:
            # 拒答也是模型的正常结论：保留可核验引用（可为空），answer 空时由路由层补默认文案
            return RagAnswer(
                answer=answer or None,
                citations=citations,
                insufficient=True,
                error="",
            )
        if not answer:
            return RagAnswer(error="模型输出无法解析")
        markers = extract_answer_refs(answer)
        if not markers:
            return RagAnswer(error="模型回答未标注引用")
        verified_refs = {item.ref for item in citations}
        if any(ref not in verified_refs for ref in markers):
            return RagAnswer(error="模型回答引用了未核验的片段")
        if not citations:  # pragma: no cover - 上面的标注校验已保证 citations 非空
            return RagAnswer(error="模型未给出可核验的引用")
        return RagAnswer(
            answer=answer,
            citations=citations,
            insufficient=False,
            error="",
        )
