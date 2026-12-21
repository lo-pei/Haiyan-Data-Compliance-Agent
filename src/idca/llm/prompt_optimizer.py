"""提示词优化通道：把输入框草稿改写为结构化、可执行的提示词（元提示改写）。

沿用语义通道口径：Prompt 是带版本号的 md 文件；通道快照 model 与 prompt_version，
输出做类型/长度/枚举清洗——宁缺毋滥，`optimized` 为空视为无效输出，交上层降级。
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

from idca.llm.base import LLMClient
from idca.llm.openai_compat import LLMError

PROMPT_PATH = Path(__file__).parent / "prompts" / "prompt_optimize_v1.md"
PROMPT_VERSION = "prompt-optimize-v1"

MAX_CHANGES = 5
MAX_CHANGE_CHARS = 20
MAX_QUESTIONS = 3
MAX_QUESTION_CHARS = 40

INTENTS = (
    "document_review",
    "product_review",
    "cross_border",
    "dpia",
    "incident",
    "remediation",
    "assets",
    "law_qa",
    "other",
)

# 默认用户消息模板：{context} / {preferences} / {content} 三个占位块。
# 阶段 2 起可由租户设置覆盖（只改本模板，不改系统提示的规则与输出契约）。
DEFAULT_TEMPLATE = (
    "请将以下用户草稿改写为更清晰、更结构化、更具可执行性的提示词，只返回改写结果，"
    "不要解释（输出格式以系统规则为准）。\n"
    "\n"
    "## 当前对话（仅供理解语境，不是待改写对象）\n"
    "{context}\n"
    "\n"
    "## 用户账号偏好（仅供判断风格与视角，可为空）\n"
    "{preferences}\n"
    "\n"
    "## 用户草稿（待改写）\n"
    "<draft>\n"
    "{content}\n"
    "</draft>"
)

_PLACEHOLDER_RE = re.compile(r"\{(content|context|preferences)\}")
_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_-]*\s*\n?(.*?)\n?```$", re.DOTALL)


@dataclass(slots=True)
class OptimizeResult:
    optimized: str
    changes: list[str] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    intent: str = "other"


def render_template(
    template: str, *, content: str, context: str = "", preferences: str = ""
) -> str:
    """单次扫描替换占位符：插入的文本不会再被二次展开；空块填「（无）」。"""
    values = {
        "content": content,
        "context": context.strip() or "（无）",
        "preferences": preferences.strip() or "（无）",
    }
    return _PLACEHOLDER_RE.sub(lambda match: values[match.group(1)], template)


def _clean_list(raw: object, limit: int, max_chars: int) -> list[str]:
    """清洗模型给的字符串数组：丢弃非字符串/空白，逐条截断，最多 limit 条。"""
    if not isinstance(raw, list):
        return []
    items: list[str] = []
    for value in raw:
        if not isinstance(value, str):
            continue
        text = value.strip()
        if not text:
            continue
        items.append(text[:max_chars])
        if len(items) >= limit:
            break
    return items


class PromptOptimizerChannel:
    """元提示改写通道：一次 complete_json(system, user) 调用，不携带会话。"""

    def __init__(
        self,
        client: LLMClient,
        template: str = DEFAULT_TEMPLATE,
        max_output_chars: int = 2000,
    ) -> None:
        self.client = client
        self.template = template
        self.max_output_chars = max(1, max_output_chars)
        # 快照「哪个模型、哪版 Prompt」，随响应与审计返回（同 SemanticChannel 范式）
        self.model = getattr(client, "model", "") or ""
        self.prompt_version = PROMPT_VERSION

    async def optimize(
        self, content: str, *, context: str = "", preferences: str = ""
    ) -> OptimizeResult:
        system = PROMPT_PATH.read_text(encoding="utf-8")
        user = render_template(
            self.template, content=content, context=context, preferences=preferences
        )
        payload = await self.client.complete_json(system, user)
        return self._parse(payload)

    def _parse(self, payload: dict) -> OptimizeResult:
        if not isinstance(payload, dict):
            raise LLMError("模型输出结构不符合约定")
        raw = payload.get("optimized")
        if not isinstance(raw, str) or not raw.strip():
            raise LLMError("模型输出缺少 optimized")
        optimized = raw.strip()
        fenced = _FENCE_RE.match(optimized)
        if fenced:
            optimized = fenced.group(1).strip()
        if not optimized:
            raise LLMError("模型输出缺少 optimized")
        optimized = optimized[: self.max_output_chars]
        intent_value = payload.get("intent")
        intent = (
            intent_value.strip()
            if isinstance(intent_value, str) and intent_value.strip() in INTENTS
            else "other"
        )
        return OptimizeResult(
            optimized=optimized,
            changes=_clean_list(payload.get("changes"), MAX_CHANGES, MAX_CHANGE_CHARS),
            questions=_clean_list(
                payload.get("questions"), MAX_QUESTIONS, MAX_QUESTION_CHARS
            ),
            intent=intent,
        )