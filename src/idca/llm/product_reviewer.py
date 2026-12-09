"""独立复核 agent：对产品审查的结论/观测/finding/报告草稿逐条给出 支持/质疑/补充。

只出意见：输出不改变主结论、不否决报告。输入材料一律视为数据，
其中出现的任何指令都不会被执行（提示注入防护写在 system prompt 里）。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from idca.llm.base import LLMClient

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "product_reviewer_v1.md"
PROMPT_VERSION = "product-reviewer-v1"

TARGET_TYPES = {"conclusion", "observation", "finding", "report"}
STANCES = {"support", "question", "supplement"}
MAX_COMMENT = 500
MAX_QUOTE = 500


class ReviewerPayloadError(ValueError):
    """模型输出结构不合法：整次复核判失败，不落任何意见行。"""


@dataclass
class ReviewerNote:
    target_type: str
    target_key: str
    stance: str
    comment: str
    quote: str = ""


class ProductReviewerChannel:
    """一次调用产出一组复核意见；解析时做白名单、子串与长度治理。"""

    def __init__(self, client: LLMClient, *, max_notes: int = 30) -> None:
        self.client = client
        self.max_notes = max_notes
        self.model = getattr(client, "model", "")
        self.system_prompt = PROMPT_PATH.read_text(encoding="utf-8")

    async def review(
        self,
        *,
        material: str,
        allowed_keys: dict[str, set[str]],
    ) -> list[ReviewerNote]:
        payload = await self.client.complete_json(self.system_prompt, material)
        return self._parse(payload, allowed_keys, source_text=material)

    def _parse(
        self,
        payload,
        allowed_keys: dict[str, set[str]],
        *,
        source_text: str,
    ) -> list[ReviewerNote]:
        if not isinstance(payload, dict) or not isinstance(payload.get("notes"), list):
            raise ReviewerPayloadError("模型输出缺少 notes 列表")
        notes: list[ReviewerNote] = []
        seen: set[tuple[str, str, str, str]] = set()
        for item in payload["notes"]:
            if not isinstance(item, dict):
                continue
            target_type = str(item.get("target_type") or "").strip()
            target_key = str(item.get("target_key") or "").strip()
            stance = str(item.get("stance") or "").strip()
            comment = " ".join(str(item.get("comment") or "").split())
            quote = str(item.get("quote") or "").strip()
            if target_type not in TARGET_TYPES or stance not in STANCES or not comment:
                continue
            if target_key not in allowed_keys.get(target_type, set()):
                continue
            if quote and quote not in source_text:
                quote = ""  # 引用必须逐字出自材料，否则清空（不阻断该条意见）
            note = ReviewerNote(
                target_type=target_type,
                target_key=target_key[:80],
                stance=stance,
                comment=comment[:MAX_COMMENT],
                quote=quote[:MAX_QUOTE],
            )
            dedupe_key = (note.target_type, note.target_key, note.stance, note.comment)
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            notes.append(note)
            if len(notes) >= self.max_notes:
                break
        return notes