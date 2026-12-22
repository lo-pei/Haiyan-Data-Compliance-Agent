import asyncio
import json
import re
from collections.abc import AsyncIterator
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
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout
        self._transport = transport
        # 最近一次调用的 usage（OpenAI 标准字段）；供 agent runtime 汇总成本/上下文用量
        self.last_usage: dict[str, Any] | None = None
        self.supports_streaming = True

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

        async with httpx.AsyncClient(
            timeout=self.timeout, transport=self._transport
        ) as client:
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
        async with httpx.AsyncClient(
            timeout=self.timeout, transport=self._transport
        ) as client:
            response = await client.post(
                f"{self.base_url}/chat/completions", json=payload, headers=headers
            )
            if response.status_code >= 400:
                raise LLMError(f"模型调用失败：HTTP {response.status_code}")
            data = response.json()
        usage = data.get("usage")
        self.last_usage = usage if isinstance(usage, dict) else None
        try:
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("模型返回结构不符合 Chat Completions 约定") from exc
        if not isinstance(message, dict):
            raise LLMError("模型返回的 message 不是对象")
        return message

    async def stream_chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        cancel_event: Any = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """真正的 Chat Completions 流式调用（CR-371）。

        逐块产出 ``{"type":"text","text":...}`` / ``{"type":"reasoning","text":...}``，
        最后产出 ``{"type":"done","message": assistant_message, "usage": ...}``。
        调用完成后 ``self.last_usage`` 也保存最近一次 usage。上游若不支持流式
        （返回 application/json），会自动按普通响应解析并产出一次 done。
        """
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": 0,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream, application/json",
        }
        self.last_usage = None
        content_parts: list[str] = []
        tool_buffers: dict[int, dict[str, Any]] = {}
        finish_reason = ""
        usage: dict[str, Any] | None = None

        async with httpx.AsyncClient(
            timeout=self.timeout, transport=self._transport
        ) as client:
            async with client.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                json=payload,
                headers=headers,
            ) as response:
                if response.status_code >= 400:
                    raise LLMError(f"模型调用失败：HTTP {response.status_code}")
                content_type = (
                    response.headers.get("content-type", "").split(";")[0].strip().lower()
                )
                if content_type != "text/event-stream":
                    raw = await response.aread()
                    try:
                        data = json.loads(raw.decode("utf-8", errors="replace"))
                        message = data["choices"][0]["message"]
                    except (json.JSONDecodeError, KeyError, IndexError, TypeError) as exc:
                        raise LLMError("模型返回结构不符合 Chat Completions 约定") from exc
                    usage_value = data.get("usage")
                    self.last_usage = (
                        usage_value if isinstance(usage_value, dict) else None
                    )
                    yield {
                        "type": "done",
                        "message": message,
                        "usage": self.last_usage,
                        "finish_reason": "",
                    }
                    return

                async for raw_line in response.aiter_lines():
                    if cancel_event is not None and cancel_event.is_set():
                        raise asyncio.CancelledError
                    line = raw_line.strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data_text = line[5:].strip()
                    if data_text == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_text)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(chunk, dict):
                        continue
                    chunk_usage = chunk.get("usage")
                    if isinstance(chunk_usage, dict):
                        usage = chunk_usage
                    for choice in chunk.get("choices") or []:
                        if not isinstance(choice, dict):
                            continue
                        if choice.get("finish_reason"):
                            finish_reason = str(choice["finish_reason"])
                        delta = choice.get("delta") or {}
                        if not isinstance(delta, dict):
                            continue
                        text = delta.get("content")
                        if isinstance(text, str) and text:
                            content_parts.append(text)
                            yield {"type": "text", "text": text}
                        reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                        if isinstance(reasoning, str) and reasoning:
                            yield {"type": "reasoning", "text": reasoning}
                        tool_calls = delta.get("tool_calls")
                        if isinstance(tool_calls, list):
                            for raw_call in tool_calls:
                                if not isinstance(raw_call, dict):
                                    continue
                                index = int(raw_call.get("index") or 0)
                                buffer = tool_buffers.setdefault(
                                    index,
                                    {
                                        "id": "",
                                        "type": "function",
                                        "function": {"name": "", "arguments": ""},
                                    },
                                )
                                if raw_call.get("id"):
                                    buffer["id"] = str(raw_call["id"])
                                if raw_call.get("type"):
                                    buffer["type"] = str(raw_call["type"])
                                function = raw_call.get("function") or {}
                                if isinstance(function, dict):
                                    if function.get("name"):
                                        buffer["function"]["name"] += str(
                                            function["name"]
                                        )
                                    if function.get("arguments"):
                                        buffer["function"]["arguments"] += str(
                                            function["arguments"]
                                        )

        message: dict[str, Any] = {"role": "assistant"}
        content = "".join(content_parts)
        if content:
            message["content"] = content
        else:
            message["content"] = None if tool_buffers else ""
        if tool_buffers:
            message["tool_calls"] = [
                tool_buffers[index] for index in sorted(tool_buffers)
            ]
        self.last_usage = usage if isinstance(usage, dict) else None
        yield {
            "type": "done",
            "message": message,
            "usage": self.last_usage,
            "finish_reason": finish_reason,
        }
