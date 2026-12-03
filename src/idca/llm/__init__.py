"""模型接入层：统一客户端抽象与工厂。"""

from idca.llm.base import LLMClient
from idca.llm.law_qa import PROMPT_VERSION as LAW_QA_PROMPT_VERSION
from idca.llm.law_qa import LawAnswer, LawCitation, LawQaChannel
from idca.llm.openai_compat import LLMError, OpenAICompatClient
from idca.llm.semantic import SemanticChannel, SemanticVerdict


def build_llm_client() -> LLMClient | None:
    """按配置构建客户端；未启用或缺密钥时返回 None，调用方据此降级。"""
    from idca.platform.config import get_settings

    settings = get_settings()
    if not settings.llm_enabled or not settings.llm_api_key:
        return None
    return OpenAICompatClient(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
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


__all__ = [
    "LAW_QA_PROMPT_VERSION",
    "LawAnswer",
    "LawCitation",
    "LawQaChannel",
    "LLMClient",
    "LLMError",
    "OpenAICompatClient",
    "SemanticChannel",
    "SemanticVerdict",
    "build_llm_client",
    "build_semantic_channel",
]

