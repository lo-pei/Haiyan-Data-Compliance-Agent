#!/usr/bin/env python3
"""本地 OpenAI-compatible 桩：仅用于离线验证知识库 `engine=llm` 链路（CR-394）。

**它不是模型，也不代表任何真实模型质量。** 它只做一件事：读取知识库 RAG
`build_user_message()` 拼好的编号片段，把前 3 段原文回显成带 `[n]` 标注的答案，
并从每段开头截取一段连续原文作为 `quote`，从而让真实后端的
`KnowledgeRagChannel.parse`、引用核验、`[n]` 校验、回退与评测 runner 全部走一遍。

用途：本机没有 `IDCA_LLM_API_KEY` 时，验证「配置了模型后」的协议链路与报告形态；
真实模型质量必须在有密钥的环境用真实端点重跑 `run_knowledge_eval.py`。

启动：
    .\\.venv\\Scripts\\python.exe eval/knowledge/local_llm_stub.py --port 8010

把评测后端指向它（独立端口 + 独立库；注意去掉本机代理变量）：
    $env:IDCA_LLM_ENABLED='true'
    $env:IDCA_LLM_BASE_URL='http://127.0.0.1:8010/v1'
    $env:IDCA_LLM_API_KEY='local-eval-stub'
    $env:IDCA_LLM_MODEL='stub-grounded-v1'
"""

from __future__ import annotations

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

_BLOCK_RE = re.compile(
    r"\[(\d+)\] 标题：.*?\n路径：.*?\n内容：\n(.*?)(?=\n\[\d+\] 标题：|\n请只依据以上片段)",
    re.S,
)
_QUESTION_RE = re.compile(r"## 问题\n(.*?)\n\n## 检索片段", re.S)


def parse_user_message(user: str) -> tuple[str, list[str]]:
    """从 `build_user_message()` 输出中拆出问题与各编号片段正文。"""

    question_match = _QUESTION_RE.search(user or "")
    question = question_match.group(1).strip() if question_match else ""
    blocks: list[str] = []
    for match in _BLOCK_RE.finditer(user or ""):
        content = match.group(2).strip()
        if content:
            blocks.append(content)
    return question, blocks


def _quote_from(content: str) -> str:
    """从片段开头取一段连续原文（到首个句号，最多 100 字），保证可核验。"""

    text = content.strip()
    if not text:
        return ""
    sentence_end = text.find("。")
    if 0 < sentence_end <= 120:
        return text[: sentence_end + 1]
    return text[:100]


def build_stub_payload(user: str) -> dict[str, Any]:
    """回显前 3 段原文：带 [n] 标注，quote 逐字取自片段开头。"""

    _, blocks = parse_user_message(user)
    if not blocks:
        return {"answer": "", "citations": [], "insufficient": True}
    parts: list[str] = []
    citations: list[dict[str, Any]] = []
    for index, content in enumerate(blocks[:3], start=1):
        quote = _quote_from(content)
        if not quote:
            continue
        snippet = content[:240].strip()
        parts.append(f"片段[{index}]：{snippet}[{index}]")
        citations.append({"ref": index, "quote": quote})
    if not citations:
        return {"answer": "", "citations": [], "insufficient": True}
    answer = "本地桩回显（仅验证引用与回退链路，不代表模型质量）：\n" + "\n".join(parts)
    return {"answer": answer, "citations": citations, "insufficient": False}


class _Handler(BaseHTTPRequestHandler):
    server_version = "IDCAKnowledgeEvalStub/1.0"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/") in ("/healthz", "/v1/healthz"):
            self._send_json(200, {"status": "ok", "stub": "knowledge-llm-protocol"})
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send_json(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or "0")
            request_body = json.loads(self.rfile.read(length).decode("utf-8"))
            messages = request_body.get("messages") or []
            user = ""
            for message in messages:
                if isinstance(message, dict) and message.get("role") == "user":
                    user = str(message.get("content") or "")
            stub_payload = build_stub_payload(user)
            content = json.dumps(stub_payload, ensure_ascii=False)
            response = {
                "id": "chatcmpl-idca-knowledge-stub",
                "object": "chat.completion",
                "model": str(request_body.get("model") or "stub-grounded-v1"),
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": content},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": len(user),
                    "completion_tokens": len(content),
                    "total_tokens": len(user) + len(content),
                },
            }
            print(
                f"[stub] chat/completions blocks={len(parse_user_message(user)[1])} "
                f"citations={len(stub_payload.get('citations') or [])}",
                flush=True,
            )
            self._send_json(200, response)
        except Exception as exc:  # 桩的异常直接返回 500，方便 runner 暴露
            print(f"[stub] error: {type(exc).__name__}: {exc}", flush=True)
            self._send_json(500, {"error": f"{type(exc).__name__}: {exc}"})


def main() -> int:
    parser = argparse.ArgumentParser(description="知识库 RAG 本地 OpenAI 兼容桩（非模型）")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), _Handler)
    print(
        f"知识库评测本地桩已启动：http://{args.host}:{args.port}/v1/chat/completions "
        "（仅用于协议链路验证，不是模型）",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
