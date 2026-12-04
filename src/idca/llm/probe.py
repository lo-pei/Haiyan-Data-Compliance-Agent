"""OpenAI 兼容端点（含私有化 vLLM）的部署自检工具。

只做部署冒烟需要的两件事：读模型列表，以及用与生产一致的语义通道
（semantic-v4 Prompt）对真实规则跑一次单规则判定。CLI 见
``scripts/check_vllm_endpoint.py``；测试用 ``httpx.MockTransport`` 与
假客户端注入，不依赖网络与 GPU。
"""

from __future__ import annotations

import httpx

from idca.llm.base import LLMClient
from idca.llm.semantic import SemanticChannel, SemanticVerdict
from idca.rules.dsl import Rule


def fetch_models(
    base_url: str,
    api_key: str = "",
    *,
    timeout: float = 10.0,
    transport: httpx.BaseTransport | None = None,
) -> list[str]:
    """GET ``{base_url}/models``，返回模型 id 列表。

    网络与 HTTP 错误按 httpx 异常向上抛出；返回体不符合 OpenAI 约定
    （缺少 ``data`` 列表）时抛 ``ValueError``。
    """
    url = f"{base_url.rstrip('/')}/models"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    with httpx.Client(timeout=timeout, transport=transport) as client:
        response = client.get(url, headers=headers)
        response.raise_for_status()
        data = response.json()

    items = data.get("data") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError("模型列表返回结构不符合 OpenAI 约定（缺少 data 列表）")
    return [str(item.get("id", "")) for item in items if isinstance(item, dict)]


def first_semantic_rule(rules: list[Rule]) -> Rule | None:
    """返回第一条带语义检查项的规则；部署冒烟只需要一条。"""
    for rule in rules:
        if rule.semantic:
            return rule
    return None


async def probe_semantic(
    client: LLMClient, rule: Rule, text: str
) -> list[SemanticVerdict]:
    """单规则语义判定：走生产同款 SemanticChannel（semantic-v4 Prompt）。

    判定结果 0 条或 1 条都算链路通；模型调用与输出解析失败抛 ``LLMError``。
    """
    channel = SemanticChannel(client, max_rules=1, batch_size=1)
    return await channel.evaluate([rule], text)