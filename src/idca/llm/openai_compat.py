import json
import re
from typing import Any

import httpx


class LLMError(RuntimeError):
    """模型调用或输出解析失败。"""


_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def extract_json(content: str) -> dict:
    """从模型输出中提取 JSON，兼容 ```json 围栏与前后缀说明文字。"""
    text = content.strip()
    fenced = _FENCE_RE.search(text)
    if fenced:
        text = fenced.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMError("模型输出不是合法 JSON") from exc


class OpenAICompatClient:
    """OpenAI 兼容的 Chat Completions 客户端，可用于 DeepSeek、通义、vLLM 等。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 60.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    async def complete_json(self, system: str, user: str) -> dict:
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions", json=payload, headers=headers
            )
            if response.status_code >= 400:
                raise LLMError(f"模型调用失败：HTTP {response.status_code}")
            data = response.json()

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("模型返回结构不符合 Chat Completions 约定") from exc

        return extract_json(content)

    async def complete_chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """普通 Chat Completions（可选 tools），返回 assistant message 原样对象。

        供对话助手的模型规划器使用：调用方负责 agent loop 与工具执行，本方法
        只发一次请求，不解析成 JSON 文本，也不递归。工具参数由调用方校验。
        """
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": 0,
            "messages": messages,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions", json=payload, headers=headers
            )
            if response.status_code >= 400:
                raise LLMError(f"模型调用失败：HTTP {response.status_code}")
            data = response.json()
        try:
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("模型返回结构不符合 Chat Completions 约定") from exc
        if not isinstance(message, dict):
            raise LLMError("模型返回的 message 不是对象")
        return message
