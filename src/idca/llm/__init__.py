"""模型接入层：统一客户端抽象与工厂。"""

from idca.llm.base import LLMClient
from idca.llm.law_qa import PROMPT_VERSION as LAW_QA_PROMPT_VERSION
from idca.llm.law_qa import LawAnswer, LawCitation, LawQaChannel
from idca.llm.openai_compat import LLMError, OpenAICompatClient
from idca.llm.product_reviewer import PROMPT_VERSION as PRODUCT_REVIEWER_PROMPT_VERSION
from idca.llm.product_reviewer import ProductReviewerChannel, ReviewerNote
from idca.llm.prompt_optimizer import PROMPT_VERSION as PROMPT_OPTIMIZE_PROMPT_VERSION
from idca.llm.prompt_optimizer import OptimizeResult, PromptOptimizerChannel
from idca.llm.semantic import SemanticChannel, SemanticVerdict


def build_llm_client(model: str | None = None) -> LLMClient | None:
    """按配置构建客户端；未启用或缺密钥时返回 None，调用方据此降级。"""
    from idca.platform.config import get_settings

    settings = get_settings()
    if not settings.llm_enabled or not settings.llm_api_key:
        return None
    return OpenAICompatClient(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=(model or "").strip() or settings.llm_model,
        timeout=settings.llm_timeout_seconds,
    )


def build_semantic_channel() -> SemanticChannel | None:
    from idca.platform.config import get_settings

    client = build_llm_client()
    if client is None:
        return None
    settings = get_settings()
    return SemanticChannel(
        client,
        max_rules=settings.semantic_max_rules,
        batch_size=settings.semantic_batch_size,
        doc_chars=settings.semantic_doc_chars,
    )


def build_reviewer_channel() -> ProductReviewerChannel | None:
    """独立复核通道：默认关闭；模型/端点留空时回落主 LLM 配置。"""
    from idca.platform.config import get_settings

    settings = get_settings()
    if not settings.reviewer_enabled:
        return None
    api_key = settings.reviewer_api_key or settings.llm_api_key
    if not api_key:
        return None
    client = OpenAICompatClient(
        base_url=settings.reviewer_base_url or settings.llm_base_url,
        api_key=api_key,
        model=settings.reviewer_model or settings.llm_model,
        timeout=settings.reviewer_timeout_seconds,
    )
    return ProductReviewerChannel(client, max_notes=settings.reviewer_max_notes)


def build_prompt_optimizer() -> PromptOptimizerChannel | None:
    """提示词优化通道：主 LLM 未启用/无密钥时返回 None（调用方降级为模板引擎）。"""
    from idca.platform.config import get_settings

    client = build_llm_client()
    if client is None:
        return None
    settings = get_settings()
    return PromptOptimizerChannel(
        client, max_output_chars=settings.prompt_optimize_max_output_chars
    )


__all__ = [
    "LAW_QA_PROMPT_VERSION",
    "PRODUCT_REVIEWER_PROMPT_VERSION",
    "PROMPT_OPTIMIZE_PROMPT_VERSION",
    "LawAnswer",
    "LawCitation",
    "LawQaChannel",
    "LLMClient",
    "LLMError",
    "OpenAICompatClient",
    "OptimizeResult",
    "ProductReviewerChannel",
    "PromptOptimizerChannel",
    "ReviewerNote",
    "SemanticChannel",
    "SemanticVerdict",
    "build_llm_client",
    "build_prompt_optimizer",
    "build_reviewer_channel",
    "build_semantic_channel",
]

