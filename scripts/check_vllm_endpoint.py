#!/usr/bin/env python3
"""vLLM（OpenAI 兼容端点）部署自检。

1. GET {base_url}/models，确认目标模型已在服务端加载；
2. 用内置规则集与 semantic-v4 Prompt 跑一次单规则语义判定，
   验证从平台到推理服务的整条链路。

默认参数取自环境变量，与部署一致：BASE_URL 取 IDCA_LLM_BASE_URL，
API_KEY 取 IDCA_LLM_API_KEY 或 VLLM_API_KEY，MODEL 取 IDCA_LLM_MODEL，
TIMEOUT 取 IDCA_LLM_TIMEOUT_SECONDS。

用法：python scripts/check_vllm_endpoint.py [--base-url ...] [--api-key ...]
      [--model ...] [--rule ...] [--text-file ...] [--timeout ...]
退出码：0 通过；1 端点/模型/语义调用失败；2 参数或规则集错误。
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

import httpx

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from idca.llm.openai_compat import LLMError, OpenAICompatClient
from idca.llm.probe import fetch_models, first_semantic_rule, probe_semantic
from idca.rules.engine import load_rules

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_BASE_URL = "http://127.0.0.1:8001/v1"
DEFAULT_API_KEY = "idca-local-dev"
DEFAULT_MODEL = "idca-14b"
DEFAULT_TIMEOUT = 120.0

SAMPLE_TEXT = """隐私政策（节选）

我们收集您的姓名、手机号与收货地址，用于完成订单配送。
为提供售后服务，您的订单信息将保存至交易完成后三年。
您可以联系客服查询、更正或删除您的个人信息。"""


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="vLLM OpenAI 兼容端点部署自检")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("IDCA_LLM_BASE_URL") or DEFAULT_BASE_URL,
        help="OpenAI 兼容端点（含 /v1）；默认取 IDCA_LLM_BASE_URL",
    )
    parser.add_argument(
        "--api-key",
        default=(
            os.environ.get("IDCA_LLM_API_KEY")
            or os.environ.get("VLLM_API_KEY")
            or DEFAULT_API_KEY
        ),
        help="模型服务密钥；默认取 IDCA_LLM_API_KEY 或 VLLM_API_KEY",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("IDCA_LLM_MODEL") or DEFAULT_MODEL,
        help="服务端模型名（--served-model-name）；默认取 IDCA_LLM_MODEL",
    )
    parser.add_argument("--rule", default=None, help="指定规则 id；默认取第一条语义规则")
    parser.add_argument(
        "--text-file", default=None, help="自检文本文件（UTF-8）；默认用内置隐私政策片段"
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=_env_float("IDCA_LLM_TIMEOUT_SECONDS", DEFAULT_TIMEOUT),
        help="模型调用超时秒数；默认取 IDCA_LLM_TIMEOUT_SECONDS",
    )
    options = parser.parse_args(argv)

    base_url = options.base_url.strip()
    if not base_url:
        print("自检失败：--base-url 不能为空")
        return 2
    if not options.model.strip():
        print("自检失败：--model 不能为空")
        return 2

    if options.text_file:
        text_path = Path(options.text_file)
        if not text_path.is_file():
            print(f"自检失败：文本文件不存在 {text_path}")
            return 2
        text = text_path.read_text(encoding="utf-8")
    else:
        text = SAMPLE_TEXT

    # 1) 模型列表
    try:
        models = fetch_models(base_url, options.api_key)
    except (httpx.HTTPError, ValueError) as exc:
        print(f"自检失败：无法读取模型列表（{base_url}）：{exc}")
        return 1
    print(f"端点模型列表：{models or '（空）'}")
    if options.model not in models:
        print(
            f"自检失败：目标模型 {options.model} 不在列表——"
            "检查 vLLM 的 --served-model-name 与 IDCA_LLM_MODEL 是否一致"
        )
        return 1

    # 2) 规则集
    version, rules = load_rules()
    if options.rule:
        rule = next((item for item in rules if item.id == options.rule), None)
        if rule is None:
            print(f"自检失败：规则集中没有规则 {options.rule}（版本 {version}）")
            return 2
        if not rule.semantic:
            print(f"自检失败：规则 {rule.id} 没有语义检查项，无法验证语义通道")
            return 2
    else:
        rule = first_semantic_rule(rules)
        if rule is None:
            print(f"自检失败：规则集（版本 {version}）里没有带语义检查项的规则")
            return 2
    print(f"规则集版本 {version}，自检规则 {rule.id}（{rule.name}）")

    # 3) 语义链路
    client = OpenAICompatClient(
        base_url=base_url,
        api_key=options.api_key,
        model=options.model,
        timeout=options.timeout,
    )
    try:
        verdicts = asyncio.run(probe_semantic(client, rule, text))
    except LLMError as exc:
        print(f"自检失败：语义调用未通过（{exc}）")
        return 1
    except httpx.HTTPError as exc:
        print(f"自检失败：语义调用网络错误（{exc}）")
        return 1

    if not verdicts:
        print("语义链路通过：模型返回可解析的 JSON（本规则判为未违反）")
        return 0
    for verdict in verdicts:
        flag = "违反" if verdict.violated else "未违反"
        quote = f"，引用「{verdict.quote[:40]}」" if verdict.quote else ""
        print(
            f"语义链路通过：{verdict.rule_id} 判为{flag}"
            f"（confidence={verdict.confidence:.2f}{quote}）"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())