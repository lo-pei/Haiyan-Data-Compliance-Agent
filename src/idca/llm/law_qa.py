"""法规问答：以检索到的条文为唯一事实来源，模型只做归纳与引用。

引用治理沿用语义通道的口径：条号必须在检索结果内，`quote` 必须在对应条文原文中
连续出现，否则丢弃——宁可在答案里少给引用，也不允许编造条文。
"""

from dataclasses import dataclass, field
from pathlib import Path

from idca.llm.base import LLMClient
from idca.platform.models import LawArticle

PROMPT_PATH = Path(__file__).parent / "prompts" / "law_qa_v2.md"
PROMPT_VERSION = "law-qa-v2"

MAX_QUOTE_CHARS = 120


@dataclass(slots=True)
class LawCitation:
    article_no: str
    law_name: str
    article_id: str
    quote: str = ""
    reason: str = ""


@dataclass(slots=True)
class LawAnswer:
    conclusion: str = ""
    conditions: str = ""
    exceptions: str = ""
    advice: str = ""
    confidence: float = 0.0
    citations: list[LawCitation] = field(default_factory=list)


class LawQaChannel:
    """把问题与检索到的条文交给模型，返回结构化答案；拒答时返回 None 与原因。"""

    def __init__(self, client: LLMClient) -> None:
        self.client = client

    async def ask(
        self,
        question: str,
        articles: list[LawArticle],
        history: list[dict] | None = None,
    ) -> tuple[LawAnswer | None, str]:
        system = PROMPT_PATH.read_text(encoding="utf-8")
        payload = await self.client.complete_json(
            system, self._build_user(question, articles, history)
        )
        return self._parse(payload, articles)

    @staticmethod
    def _build_user(
        question: str,
        articles: list[LawArticle],
        history: list[dict] | None = None,
    ) -> str:
        lines: list[str] = []
        if history:
            lines += ["## 对话历史", ""]
            for turn in history:
                asked = str(turn.get("question") or "").strip()[:200]
                lines.append(f"问：{asked}")
                if turn.get("status") == "answered":
                    answer = str(turn.get("conclusion") or "").strip()[:300]
                    lines.append(f"答：{answer}")
                else:
                    reason = str(turn.get("refusal_reason") or "").strip()[:120]
                    lines.append(f"答：（拒答）{reason}")
                lines.append("")
        lines += ["## 问题", question.strip(), "", "## 法规条文"]
        for item in articles:
            lines.append(f"### {item.article_no}（{item.law_name}，要点：{item.topic or '无'}）")
            lines.append(item.content.strip())
            lines.append("")
        lines.append("请按系统提示的 JSON 格式输出。")
        return "\n".join(lines)

    @staticmethod
    def _parse(payload: dict, articles: list[LawArticle]) -> tuple[LawAnswer | None, str]:
        if not isinstance(payload, dict):
            return None, "模型输出结构不符合约定"

        if payload.get("refused"):
            reason = str(payload.get("refuse_reason") or "").strip()
            return None, reason or "模型判断现有条文不足以回答该问题"

        index = {item.article_no: item for item in articles}
        citations: list[LawCitation] = []
        seen: set[str] = set()
        for raw in payload.get("basis") or []:
            if not isinstance(raw, dict):
                continue
            article_no = str(raw.get("article_no") or "").strip()
            item = index.get(article_no)
            if item is None or article_no in seen:
                # 引用了检索结果以外的条号，直接丢弃，避免虚构法条
                continue
            seen.add(article_no)
            quote = str(raw.get("quote") or "").strip()[:MAX_QUOTE_CHARS]
            if quote and quote not in item.content:
                quote = ""
            citations.append(
                LawCitation(
                    article_no=article_no,
                    law_name=item.law_name,
                    article_id=item.id,
                    quote=quote,
                    reason=str(raw.get("reason") or "")[:300],
                )
            )

        if not citations:
            return None, "模型未给出可核验的条文引用"

        try:
            confidence = float(payload.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0

        return (
            LawAnswer(
                conclusion=str(payload.get("conclusion") or "")[:800],
                conditions=str(payload.get("conditions") or "")[:600],
                exceptions=str(payload.get("exceptions") or "")[:600],
                advice=str(payload.get("advice") or "")[:800],
                confidence=max(0.0, min(1.0, confidence)),
                citations=citations,
            ),
            "",
        )
