"""语义通道：把规则转化为「是否实质违反」的判断问题，批量交给模型。"""

from dataclasses import dataclass
from pathlib import Path

from idca.llm.base import LLMClient
from idca.rules.dsl import Rule

PROMPT_PATH = Path(__file__).parent / "prompts" / "semantic_review_v4.md"
PROMPT_VERSION = "semantic-v4"


@dataclass(slots=True)
class SemanticVerdict:
    rule_id: str
    violated: bool
    confidence: float
    reason: str
    quote: str


class SemanticChannel:
    def __init__(
        self,
        client: LLMClient,
        max_rules: int = 8,
        batch_size: int = 4,
        doc_chars: int = 8000,
    ) -> None:
        self.client = client
        self.max_rules = max_rules
        self.batch_size = max(1, batch_size)
        self.doc_chars = doc_chars
        # 审查执行时把这组快照写进审查记录，保证「哪版 Prompt、哪个模型」可追溯
        self.model = getattr(client, "model", "") or ""
        self.prompt_version = PROMPT_VERSION

    async def evaluate(self, rules: list[Rule], text: str) -> list[SemanticVerdict]:
        candidates = [rule for rule in rules if rule.semantic][: self.max_rules]
        if not candidates:
            return []

        excerpt = text[: self.doc_chars]
        verdicts: list[SemanticVerdict] = []
        for start in range(0, len(candidates), self.batch_size):
            batch = candidates[start : start + self.batch_size]
            verdicts.extend(await self._run_batch(batch, excerpt))
        return verdicts

    async def _run_batch(self, batch: list[Rule], text: str) -> list[SemanticVerdict]:
        system = PROMPT_PATH.read_text(encoding="utf-8")
        user = self._build_user(batch, text)
        payload = await self.client.complete_json(system, user)
        return self._parse(payload, {rule.id for rule in batch}, text)

    @staticmethod
    def _build_user(batch: list[Rule], text: str) -> str:
        lines = ["## 待审文档", "", text, "", "## 检查项"]
        for rule in batch:
            lines.append(f"- {rule.id}：{rule.semantic}")
        lines += ["", "请按规定 JSON 格式输出判断结果。"]
        return "\n".join(lines)

    @staticmethod
    def _parse(payload: dict, allowed: set[str], text: str) -> list[SemanticVerdict]:
        items = payload.get("verdicts") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            return []

        verdicts: list[SemanticVerdict] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            rule_id = str(item.get("rule_id", "")).strip()
            if rule_id not in allowed:
                continue

            quote = str(item.get("quote") or "").strip()
            if quote and quote not in text:
                # 引用必须能在原文定位，否则丢弃，避免编造证据
                quote = ""

            try:
                confidence = float(item.get("confidence", 0.0))
            except (TypeError, ValueError):
                confidence = 0.0

            verdicts.append(
                SemanticVerdict(
                    rule_id=rule_id,
                    violated=bool(item.get("violated")),
                    confidence=max(0.0, min(1.0, confidence)),
                    reason=str(item.get("reason") or "")[:500],
                    quote=quote,
                )
            )
        return verdicts
