#!/usr/bin/env python3
"""IDCA Phase 5 加载性能基线：可复现的 HTTP 基准脚本。

对运行中的 IDCA 服务做只读测量，输出可复核的原始样本与汇总，供 Phase 5 评估
“法规库冷加载 / 跨库检索 / 打开笔记详情 / 常用只读单端点”的本机基线。正式测量由
负责人执行；脚本本身不访问数据库、不写业务数据、不启停服务。

口径与实现要点：
- 仅依赖 ``httpx`` 与标准库。
- 认证优先级：``--token``（默认 env ``IDCA_BENCH_TOKEN``）> ``--token-file``
  （默认 env ``IDCA_BENCH_TOKEN_FILE``）> 登录（``--email``/``--password``，默认
  env ``IDCA_BENCH_EMAIL`` / ``IDCA_BENCH_PASSWORD``；``POST /api/v1/auth/login``
  读取 ``data.access_token``）。token 文件内容去除首尾空白。
- 任何输出、错误与 JSON 都不包含 token、密码、邮箱、笔记正文、摘录或搜索片段；
  ``base_id`` / ``note_id`` / 标题可保留以便复测。
- 每个分组先跑 ``--warmup`` 次（不计入），再跑 ``--runs`` 次；计时用
  ``time.perf_counter``，围绕完整 HTTP 请求或整组异步 fan-out（含读取响应体与
  JSON 解析），毫秒保留 3 位小数。
- P95 用 nearest-rank：排序后取下标 ``ceil(0.95*n)-1``（0 起），即
  ``sorted_ms[ceil(0.95*n)-1]``；每组 summary 同时记录 ``p95_index``。
- 任何非 2xx、JSON 解析错误或响应结构不符都会抛清晰错误并以退出码 1 结束。
- ``--json-out`` 只在全部测量成功后原子写入（临时文件 + ``os.replace``）；失败时
  不写该文件（不产生半成品，也不覆盖已有文件），而把含 ``error`` 字段的完整错误
  报告 JSON 输出到 stderr。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

SCHEMA = "idca-loading-baseline/1"
LAW_BASE_PREFIX = "法条查询 · "
CHINA_BASE_NAME = "法条查询 · 中国"
DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_RUNS = 7
DEFAULT_WARMUP = 1
DEFAULT_TIMEOUT_S = 120.0
DEFAULT_SEARCH_QUERY = "个人信息"
DEFAULT_SEARCH_LIMIT = 30
SEARCH_MODE = "phrase"
BASES_PATH = "/api/v1/knowledge/workspace/bases"
LOGIN_PATH = "/api/v1/auth/login"
HEALTH_PATH = "/healthz"
ENV_TOKEN = "IDCA_BENCH_TOKEN"
ENV_TOKEN_FILE = "IDCA_BENCH_TOKEN_FILE"
ENV_EMAIL = "IDCA_BENCH_EMAIL"
ENV_PASSWORD = "IDCA_BENCH_PASSWORD"
MS_DIGITS = 3
P95_METHOD = "nearest-rank"
P95_RULE = "sorted_ms[ceil(0.95*n)-1]（0 起下标）"
CAVEAT = "P95 nearest-rank；本机实测不代表通用性能"


class BenchmarkError(RuntimeError):
    """基准执行失败。``message`` 为可展示的清晰错误，``report`` 为完整错误报告。"""

    def __init__(self, message: str, *, report: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.report = report


@dataclass
class AuthSettings:
    """解析后的认证设置；token/邮箱/密码不进入 repr，避免被意外打印。"""

    source: str  # "token" | "token_file" | "login"
    token: str = field(default="", repr=False)
    email: str = field(default="", repr=False)
    password: str = field(default="", repr=False)


@dataclass(frozen=True)
class BaseInfo:
    base_id: str
    name: str
    note_count: int = 0


@dataclass(frozen=True)
class SingleEndpoint:
    key: str
    path: str
    params: dict[str, str | int] | None
    kind: str  # "health" | "law_catalog" | "page" | "bases"
    auth: bool = True


# 顺序即 dataset.single_endpoint_keys 与 measurements.single_endpoints 的顺序，
# 与 task-32 列出的端点顺序一致。
SINGLE_ENDPOINTS: tuple[SingleEndpoint, ...] = (
    SingleEndpoint("healthz", HEALTH_PATH, None, "health", auth=False),
    SingleEndpoint("law_laws", "/api/v1/law/laws", None, "law_catalog"),
    SingleEndpoint("law_articles", "/api/v1/law/articles", {"limit": 20, "offset": 0}, "page"),
    SingleEndpoint(
        "law_articles_search",
        "/api/v1/law/articles",
        {"q": "个人信息", "limit": 20, "offset": 0},
        "page",
    ),
    SingleEndpoint("workbench_continue", "/api/v1/workbench/continue", None, "page"),
    SingleEndpoint(
        "law_impact_notices",
        "/api/v1/law/impact-notices",
        {"scope": "active", "limit": 20},
        "page",
    ),
    SingleEndpoint("law_updates", "/api/v1/law/updates", {"limit": 5}, "page"),
    SingleEndpoint("law_sources", "/api/v1/law/sources", {"limit": 20}, "page"),
    SingleEndpoint("law_qa_records", "/api/v1/law/qa-records", {"limit": 20, "offset": 0}, "page"),
    SingleEndpoint("workspace_bases", BASES_PATH, None, "bases"),
)

Step = Callable[[], Awaitable[tuple[int, dict[str, Any]]]]


# ---------------------------------------------------------------------------
# 时间、统计、脱敏与环境信息
# ---------------------------------------------------------------------------


def utc_now_iso() -> str:
    """本机当前 UTC 时间（ISO 8601，秒精度，Z 结尾）。"""

    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _elapsed_ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000.0, MS_DIGITS)


def nearest_rank_index(n: int) -> int:
    """nearest-rank P95 的 0 起下标：``ceil(0.95*n)-1``（整数运算避免浮点误差）。"""

    if n < 1:
        raise ValueError("样本数必须 >= 1")
    rank = (95 * n + 99) // 100  # ceil(0.95*n) = ceil(95*n/100)
    return max(0, min(n - 1, rank - 1))


def summarize_samples(samples_ms: Sequence[float]) -> dict[str, Any]:
    """由原始毫秒样本计算 summary：n/min/median/p95/max 与 p95 下标。

    P95 为 nearest-rank（不插值）；median 为偶数样本时的中间两值均值。
    样本本身已保留 3 位小数，summary 取值与样本列表自洽。
    """

    if not samples_ms:
        raise ValueError("至少需要一个计时样本")
    ordered = sorted(float(value) for value in samples_ms)
    n = len(ordered)
    index = nearest_rank_index(n)
    if n % 2:
        median = ordered[n // 2]
    else:
        median = (ordered[n // 2 - 1] + ordered[n // 2]) / 2.0
    return {
        "n": n,
        "min": round(ordered[0], MS_DIGITS),
        "median": round(median, MS_DIGITS),
        "p95": round(ordered[index], MS_DIGITS),
        "max": round(ordered[-1], MS_DIGITS),
        "p95_index": index,
    }


def redact_secrets(text: str, secrets: Iterable[str]) -> str:
    """把已知敏感值替换为 ``***``；空值忽略，长值优先，避免子串残留。"""

    cleaned = text
    unique = {secret for secret in secrets if secret}
    for secret in sorted(unique, key=len, reverse=True):
        cleaned = cleaned.replace(secret, "***")
    return cleaned


def redact_value(value: Any, secrets: Iterable[str]) -> Any:
    """递归脱敏 JSON 值中的字符串（用于错误报告落屏前兜底）。"""

    secret_list = [secret for secret in secrets if secret]
    if isinstance(value, str):
        return redact_secrets(value, secret_list)
    if isinstance(value, list):
        return [redact_value(item, secret_list) for item in value]
    if isinstance(value, dict):
        return {key: redact_value(item, secret_list) for key, item in value.items()}
    return value


def collect_environment(captured_at: str) -> dict[str, Any]:
    """采集本机环境信息（仅静态信息与 UTC 时间，不含用户名/主机名/账号）。"""

    return {
        "platform": platform.platform(),
        "os": f"{platform.system()} {platform.release()}".strip(),
        "os_version": platform.version(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_logical": os.cpu_count(),
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "captured_at": captured_at,
    }


# ---------------------------------------------------------------------------
# CLI 与认证
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """构造参数解析器；帮助文本绝不回显环境变量中的 token/邮箱/密码。"""

    parser = argparse.ArgumentParser(
        prog="benchmark_loading_baseline.py",
        description="IDCA Phase 5 加载性能基线：对运行中的服务做只读 HTTP 基准（不读取数据库）。",
        epilog=f"口径：{CAVEAT}。认证优先级：--token > --token-file > 登录。",
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"服务地址（默认 {DEFAULT_BASE_URL}）",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=DEFAULT_RUNS,
        help=f"每个分组的计时次数（默认 {DEFAULT_RUNS}；必须 >= 1）",
    )
    parser.add_argument(
        "--warmup",
        type=int,
        default=DEFAULT_WARMUP,
        help=f"每个分组计时前的预热次数（默认 {DEFAULT_WARMUP}；不计入；必须 >= 0）",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_S,
        help=f"单请求超时秒数（默认 {DEFAULT_TIMEOUT_S:g}）",
    )
    parser.add_argument(
        "--search-query",
        default=DEFAULT_SEARCH_QUERY,
        help=f"跨库检索关键词（默认 {DEFAULT_SEARCH_QUERY}）",
    )
    parser.add_argument(
        "--search-limit",
        type=int,
        default=DEFAULT_SEARCH_LIMIT,
        help=f"每库检索 limit（默认 {DEFAULT_SEARCH_LIMIT}）",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        metavar="PATH",
        help="全部测量成功后写入完整 JSON 的路径；目录不存在会自动创建",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get(ENV_TOKEN),
        help=f"Bearer token；默认读取环境变量 {ENV_TOKEN}（不会回显或落盘）",
    )
    parser.add_argument(
        "--token-file",
        default=os.environ.get(ENV_TOKEN_FILE),
        metavar="PATH",
        help=(f"从文件读取 token（去除首尾空白）；默认读取环境变量 {ENV_TOKEN_FILE}"),
    )
    parser.add_argument(
        "--email",
        default=os.environ.get(ENV_EMAIL),
        help=f"登录邮箱；默认读取环境变量 {ENV_EMAIL}（不会输出或落盘）",
    )
    parser.add_argument(
        "--password",
        default=os.environ.get(ENV_PASSWORD),
        help=f"登录密码；默认读取环境变量 {ENV_PASSWORD}（不会输出或落盘）",
    )
    return parser


def validate_args(args: argparse.Namespace) -> list[str]:
    """返回参数问题列表（空列表表示合法）。"""

    problems: list[str] = []
    if args.runs < 1:
        problems.append("--runs 必须 >= 1")
    if args.warmup < 0:
        problems.append("--warmup 必须 >= 0")
    if not (args.timeout > 0):
        problems.append("--timeout 必须 > 0")
    if args.search_limit < 1:
        problems.append("--search-limit 必须 >= 1")
    if not isinstance(args.search_query, str) or not args.search_query.strip():
        problems.append("--search-query 不能为空")
    return problems


def normalize_base_url(raw: str) -> str:
    """校验并规范化 base_url（允许反代路径前缀，禁止查询串/片段/用户信息）。"""

    value = (raw or "").strip().rstrip("/")
    try:
        parsed = httpx.URL(value)
    except httpx.InvalidURL as exc:
        raise ValueError("--base-url 必须是 http(s)://host[:port] 形式") from exc
    if parsed.scheme not in ("http", "https") or not parsed.host:
        raise ValueError("--base-url 必须是 http(s)://host[:port] 形式")
    if parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise ValueError("--base-url 不能包含查询串、片段或用户信息")
    return value


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """解析并校验 CLI 参数；非法参数走 argparse 的退出码 2。"""

    parser = build_parser()
    args = parser.parse_args(argv)
    problems = validate_args(args)
    if problems:
        parser.error("；".join(problems))
    try:
        args.base_url = normalize_base_url(args.base_url)
    except ValueError as exc:
        parser.error(str(exc))
    return args


def resolve_credentials(args: argparse.Namespace) -> AuthSettings:
    """按 token > token-file > email/password 登录 的优先级解析认证（纯本地）。"""

    token = (args.token or "").strip()
    if token:
        return AuthSettings(source="token", token=token)
    if args.token_file:
        path = Path(args.token_file)
        try:
            content = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise BenchmarkError(
                f"无法读取 token 文件：{path}（{exc.__class__.__name__}）"
            ) from exc
        file_token = content.strip()
        if not file_token:
            raise BenchmarkError(f"token 文件为空：{path}")
        return AuthSettings(source="token_file", token=file_token)
    email = (args.email or "").strip()
    password = args.password or ""
    if email and password:
        return AuthSettings(source="login", email=email, password=password)
    if email or password:
        raise BenchmarkError(
            f"登录认证需要同时提供 --email 与 --password（或环境变量 {ENV_EMAIL} / {ENV_PASSWORD}）"
        )
    raise BenchmarkError(
        "缺少认证信息：请提供 --token、--token-file 或 --email 与 --password"
        f"（或环境变量 {ENV_TOKEN} / {ENV_TOKEN_FILE} / {ENV_EMAIL} / {ENV_PASSWORD}）"
    )


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# 响应结构校验（只提取报告需要的字段，不保留正文/摘录/片段/账号信息）
# ---------------------------------------------------------------------------


def _envelope_data(payload: Any, label: str) -> Any:
    if not isinstance(payload, dict):
        raise BenchmarkError(f"{label} 响应结构不符：顶层不是 JSON 对象")
    code = payload.get("code", 0)
    if code not in (0, None):
        raise BenchmarkError(f"{label} 响应结构不符：code 非 0")
    if "data" not in payload:
        raise BenchmarkError(f"{label} 响应结构不符：缺少 data")
    return payload["data"]


def _item_list(data: Any, label: str) -> list[Any]:
    if not isinstance(data, dict):
        raise BenchmarkError(f"{label} 响应结构不符：data 不是对象")
    items = data.get("items")
    if not isinstance(items, list):
        raise BenchmarkError(f"{label} 响应结构不符：缺少 data.items 列表")
    return items


def parse_health(payload: Any, label: str) -> dict[str, str]:
    data = _envelope_data(payload, label)
    if not isinstance(data, dict):
        raise BenchmarkError(f"{label} 响应结构不符：data 不是对象")
    health: dict[str, str] = {}
    for key in ("status", "version", "env", "edition"):
        value = data.get(key)
        if not isinstance(value, str):
            raise BenchmarkError(f"{label} 响应结构不符：data.{key} 缺失或不是字符串")
        health[key] = value
    return health


def parse_login_token(payload: Any) -> str:
    data = _envelope_data(payload, "登录响应")
    if not isinstance(data, dict):
        raise BenchmarkError("登录响应结构不符：data 不是对象")
    token = data.get("access_token")
    if not isinstance(token, str) or not token.strip():
        raise BenchmarkError("登录响应结构不符：缺少 data.access_token")
    return token.strip()


def parse_bases(payload: Any, label: str) -> list[BaseInfo]:
    data = _envelope_data(payload, label)
    items = _item_list(data, label)
    if not items:
        raise BenchmarkError(f"{label} 响应结构不符：bases 为空")
    bases: list[BaseInfo] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise BenchmarkError(f"{label} 响应结构不符：bases[{index}] 不是对象")
        base_id = item.get("id")
        name = item.get("name")
        note_count = item.get("note_count", 0)
        if not isinstance(base_id, str) or not base_id:
            raise BenchmarkError(f"{label} 响应结构不符：bases[{index}].id 缺失")
        if not isinstance(name, str):
            raise BenchmarkError(f"{label} 响应结构不符：bases[{index}].name 缺失")
        if not isinstance(note_count, int) or isinstance(note_count, bool):
            raise BenchmarkError(f"{label} 响应结构不符：bases[{index}].note_count 不是整数")
        bases.append(BaseInfo(base_id=base_id, name=name, note_count=note_count))
    return bases


def select_law_bases(bases: Sequence[BaseInfo], label: str = "bases") -> list[BaseInfo]:
    law_bases = [base for base in bases if base.name.startswith(LAW_BASE_PREFIX)]
    if not law_bases:
        raise BenchmarkError(
            f"{label} 响应结构不符：未找到名称以 {LAW_BASE_PREFIX!r} 开头的法规分库"
        )
    return law_bases


def parse_notes(payload: Any, label: str) -> list[dict[str, str]]:
    """返回 ``[{"id", "title"}]``（仅必要字段；不回传 excerpt 等正文派生内容）。"""

    data = _envelope_data(payload, label)
    items = _item_list(data, label)
    notes: list[dict[str, str]] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise BenchmarkError(f"{label} 响应结构不符：items[{index}] 不是对象")
        note_id = item.get("id")
        title = item.get("title", "")
        if not isinstance(note_id, str) or not note_id:
            raise BenchmarkError(f"{label} 响应结构不符：items[{index}].id 缺失")
        if not isinstance(title, str):
            raise BenchmarkError(f"{label} 响应结构不符：items[{index}].title 不是字符串")
        notes.append({"id": note_id, "title": title})
    return notes


def parse_search(payload: Any, label: str) -> tuple[int, int]:
    """返回 ``(实际返回 items 数, data.total)``；items 可能被 per-base 上限截断。"""

    data = _envelope_data(payload, label)
    items = _item_list(data, label)
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise BenchmarkError(f"{label} 响应结构不符：items[{index}] 不是对象")
        note_id = item.get("note_id")
        if not isinstance(note_id, str) or not note_id:
            raise BenchmarkError(f"{label} 响应结构不符：items[{index}].note_id 缺失")
    total = data.get("total", len(items))
    if not isinstance(total, int) or isinstance(total, bool) or total < 0:
        raise BenchmarkError(f"{label} 响应结构不符：data.total 不是非负整数")
    return len(items), total


def parse_note_detail(payload: Any, label: str) -> dict[str, str]:
    """校验详情结构并只返回 ``note_id``/``title``；正文仅校验类型，绝不保留。"""

    data = _envelope_data(payload, label)
    if not isinstance(data, dict):
        raise BenchmarkError(f"{label} 响应结构不符：data 不是对象")
    note_id = data.get("id")
    title = data.get("title", "")
    content = data.get("content")
    if not isinstance(note_id, str) or not note_id:
        raise BenchmarkError(f"{label} 响应结构不符：data.id 缺失")
    if not isinstance(title, str):
        raise BenchmarkError(f"{label} 响应结构不符：data.title 不是字符串")
    if not isinstance(content, str):
        raise BenchmarkError(f"{label} 响应结构不符：data.content 不是字符串")
    return {"note_id": note_id, "title": title}


def parse_page(payload: Any, label: str) -> tuple[int, int | None]:
    data = _envelope_data(payload, label)
    items = _item_list(data, label)
    total = data.get("total") if isinstance(data, dict) else None
    if total is not None and (not isinstance(total, int) or isinstance(total, bool) or total < 0):
        raise BenchmarkError(f"{label} 响应结构不符：data.total 不是非负整数")
    return len(items), total


def parse_law_catalog(payload: Any, label: str) -> int:
    data = _envelope_data(payload, label)
    if not isinstance(data, list):
        raise BenchmarkError(f"{label} 响应结构不符：data 不是列表")
    return len(data)


def validate_single_payload(endpoint: SingleEndpoint, payload: Any, label: str) -> dict[str, Any]:
    if endpoint.kind == "health":
        parse_health(payload, label)
        return {}
    if endpoint.kind == "law_catalog":
        return {"items": parse_law_catalog(payload, label)}
    if endpoint.kind == "page":
        items, total = parse_page(payload, label)
        detail: dict[str, Any] = {"items": items}
        if total is not None:
            detail["total"] = total
        return detail
    if endpoint.kind == "bases":
        all_bases = parse_bases(payload, label)
        law_bases = select_law_bases(all_bases, label)
        return {"items": len(all_bases), "law_base_count": len(law_bases)}
    raise BenchmarkError(f"{label} 配置错误：未知的端点类型 {endpoint.kind!r}")


# ---------------------------------------------------------------------------
# HTTP 请求与测量
# ---------------------------------------------------------------------------


async def request_json(
    client: httpx.AsyncClient,
    method: str,
    path: str,
    *,
    base_url: str,
    label: str,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
) -> tuple[httpx.Response, Any]:
    """发请求并解析 JSON；错误信息只含标签、方法、路径与状态，不含请求/响应内容。"""

    url = f"{base_url}{path}"
    try:
        response = await client.request(method, url, params=params, headers=headers, json=json_body)
    except httpx.TimeoutException as exc:
        raise BenchmarkError(f"{label} 请求超时：{method} {path}") from exc
    except httpx.HTTPError as exc:
        raise BenchmarkError(
            f"{label} 请求失败：{exc.__class__.__name__}（{method} {path}）"
        ) from exc
    if not response.is_success:
        raise BenchmarkError(f"{label} 返回非 2xx：HTTP {response.status_code}（{method} {path}）")
    try:
        payload = response.json()
    except ValueError as exc:
        raise BenchmarkError(f"{label} 响应不是合法 JSON（{method} {path}）") from exc
    return response, payload


async def fetch_health(client: httpx.AsyncClient, base_url: str) -> dict[str, str]:
    _, payload = await request_json(
        client, "GET", HEALTH_PATH, base_url=base_url, label="healthz 探测"
    )
    return parse_health(payload, "healthz 探测")


async def login(client: httpx.AsyncClient, base_url: str, email: str, password: str) -> str:
    _, payload = await request_json(
        client,
        "POST",
        LOGIN_PATH,
        base_url=base_url,
        label="登录",
        json_body={"email": email, "password": password},
    )
    return parse_login_token(payload)


async def sample_series(
    step: Step, *, runs: int, warmup: int
) -> tuple[list[float], list[int], list[dict[str, Any]]]:
    """先跑 ``warmup`` 次不计入，再计时 ``runs`` 次，返回原始毫秒、字节与细项。"""

    for _ in range(warmup):
        await step()
    samples_ms: list[float] = []
    bytes_samples: list[int] = []
    details: list[dict[str, Any]] = []
    for _ in range(runs):
        started = time.perf_counter()
        nbytes, detail = await step()
        samples_ms.append(_elapsed_ms(started))
        bytes_samples.append(nbytes)
        details.append(detail)
    return samples_ms, bytes_samples, details


def _base_path(base_id: str) -> str:
    return f"{BASES_PATH}/{quote(base_id, safe='')}"


def _note_path(base_id: str, note_id: str) -> str:
    return f"{_base_path(base_id)}/notes/{quote(note_id, safe='')}"


async def measure_library_load(
    client: httpx.AsyncClient,
    base_url: str,
    token: str,
    *,
    runs: int,
    warmup: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """法规库冷加载：bases → 对每个法规分库并发 notes。

    返回 (measurement, snapshot)；snapshot 取自首个迭代（预热或首个计时），
    含 all_bases / law_bases / candidates，供 dataset、search 与 detail 复用。
    """

    captured: list[dict[str, Any]] = []

    async def step() -> tuple[int, dict[str, Any]]:
        headers = auth_headers(token)
        started = time.perf_counter()
        bases_response, bases_payload = await request_json(
            client,
            "GET",
            BASES_PATH,
            base_url=base_url,
            headers=headers,
            label="law_library_load.bases",
        )
        bases_ms = _elapsed_ms(started)
        all_bases = parse_bases(bases_payload, "law_library_load.bases")
        law_bases = select_law_bases(all_bases, "law_library_load.bases")

        async def fetch_notes(base: BaseInfo) -> dict[str, Any]:
            label = f"law_library_load.notes[{base.name}]"
            note_started = time.perf_counter()
            response, payload = await request_json(
                client,
                "GET",
                f"{_base_path(base.base_id)}/notes",
                base_url=base_url,
                headers=headers,
                label=label,
            )
            ms = _elapsed_ms(note_started)
            notes = parse_notes(payload, label)
            return {
                "base_id": base.base_id,
                "name": base.name,
                "ms": ms,
                "bytes": len(response.content),
                "notes_actual": len(notes),
                "note_count_reported": base.note_count,
                "notes": notes,
            }

        notes_started = time.perf_counter()
        results = await asyncio.gather(*(fetch_notes(base) for base in law_bases))
        notes_parallel_ms = _elapsed_ms(notes_started)
        if not captured:
            captured.append(
                {
                    "all_bases": all_bases,
                    "law_bases": law_bases,
                    "candidates": [
                        {
                            "base_id": result["base_id"],
                            "base_name": result["name"],
                            "notes": result["notes"],
                        }
                        for result in results
                    ],
                }
            )
        detail = {
            "bases_ms": bases_ms,
            "notes_parallel_ms": notes_parallel_ms,
            "base_count": len(law_bases),
            "notes_actual_total": sum(result["notes_actual"] for result in results),
            "note_count_reported_sum": sum(base.note_count for base in law_bases),
            "bases": [
                {
                    "base_id": result["base_id"],
                    "name": result["name"],
                    "ms": result["ms"],
                    "bytes": result["bytes"],
                    "notes_actual": result["notes_actual"],
                    "note_count_reported": result["note_count_reported"],
                }
                for result in results
            ],
        }
        total_bytes = len(bases_response.content) + sum(result["bytes"] for result in results)
        return total_bytes, detail

    samples_ms, bytes_samples, details = await sample_series(step, runs=runs, warmup=warmup)
    run_entries = [
        {"total_ms": samples_ms[index], "bytes": bytes_samples[index], **detail}
        for index, detail in enumerate(details)
    ]
    measurement: dict[str, Any] = {
        "status": "ok",
        "n": runs,
        "samples_ms": samples_ms,
        "first_ms": samples_ms[0],
        "summary": summarize_samples(samples_ms),
        "bytes": bytes_samples[0],
        "bytes_samples": bytes_samples,
        "first": run_entries[0],
        "runs": run_entries,
    }
    return measurement, captured[0]


async def measure_library_search(
    client: httpx.AsyncClient,
    base_url: str,
    token: str,
    law_bases: Sequence[BaseInfo],
    *,
    query: str,
    limit: int,
    runs: int,
    warmup: int,
) -> dict[str, Any]:
    """跨法库检索：对每个法规分库并发 GET search（q/limit/mode 由 httpx 编码）。"""

    async def step() -> tuple[int, dict[str, Any]]:
        headers = auth_headers(token)

        async def fetch_search(base: BaseInfo) -> dict[str, Any]:
            label = f"law_library_search[{base.name}]"
            search_started = time.perf_counter()
            response, payload = await request_json(
                client,
                "GET",
                f"{_base_path(base.base_id)}/search",
                base_url=base_url,
                headers=headers,
                params={"q": query, "limit": limit, "mode": SEARCH_MODE},
                label=label,
            )
            ms = _elapsed_ms(search_started)
            returned_items, reported_total = parse_search(payload, label)
            return {
                "base_id": base.base_id,
                "name": base.name,
                "ms": ms,
                "bytes": len(response.content),
                "returned_items": returned_items,
                "reported_total": reported_total,
            }

        results = await asyncio.gather(*(fetch_search(base) for base in law_bases))
        detail = {
            "base_count": len(law_bases),
            "returned_items_total": sum(result["returned_items"] for result in results),
            "reported_total_sum": sum(result["reported_total"] for result in results),
            "bases": [
                {
                    "base_id": result["base_id"],
                    "name": result["name"],
                    "ms": result["ms"],
                    "bytes": result["bytes"],
                    "returned_items": result["returned_items"],
                    "reported_total": result["reported_total"],
                }
                for result in results
            ],
        }
        return sum(result["bytes"] for result in results), detail

    samples_ms, bytes_samples, details = await sample_series(step, runs=runs, warmup=warmup)
    run_entries = [
        {"total_ms": samples_ms[index], "bytes": bytes_samples[index], **detail}
        for index, detail in enumerate(details)
    ]
    return {
        "status": "ok",
        "n": runs,
        "samples_ms": samples_ms,
        "first_ms": samples_ms[0],
        "summary": summarize_samples(samples_ms),
        "bytes": bytes_samples[0],
        "bytes_samples": bytes_samples,
        "first": run_entries[0],
        "runs": run_entries,
    }


def select_detail_target(candidates: Sequence[dict[str, Any]]) -> dict[str, str]:
    """优先取 ``法条查询 · 中国`` 分库的第一个笔记；否则取第一个有笔记的法规分库。"""

    with_notes = [item for item in candidates if item.get("notes")]
    if not with_notes:
        raise BenchmarkError("law_note_detail：法规分库均无笔记，无法选择详情样本")
    chosen = next(
        (item for item in with_notes if item["base_name"] == CHINA_BASE_NAME),
        with_notes[0],
    )
    first_note = chosen["notes"][0]
    return {
        "base_id": chosen["base_id"],
        "base_name": chosen["base_name"],
        "note_id": first_note["id"],
        "title": first_note["title"],
    }


async def measure_note_detail(
    client: httpx.AsyncClient,
    base_url: str,
    token: str,
    target: dict[str, str],
    *,
    runs: int,
    warmup: int,
) -> dict[str, Any]:
    """打开笔记详情：只记录耗时、状态、字节、id 与标题；正文只校验不保留。"""

    base_id = target["base_id"]
    note_id = target["note_id"]
    path = _note_path(base_id, note_id)
    label = "law_note_detail"

    async def step() -> tuple[int, dict[str, Any]]:
        response, payload = await request_json(
            client,
            "GET",
            path,
            base_url=base_url,
            headers=auth_headers(token),
            label=label,
        )
        info = parse_note_detail(payload, label)
        if info["note_id"] != note_id:
            raise BenchmarkError(f"{label} 响应结构不符：返回的 data.id 与请求不一致")
        return len(response.content), {
            "http_status": response.status_code,
            "title": info["title"],
        }

    samples_ms, bytes_samples, details = await sample_series(step, runs=runs, warmup=warmup)
    return {
        "status": "ok",
        "http_status": details[0]["http_status"],
        "n": runs,
        "samples_ms": samples_ms,
        "first_ms": samples_ms[0],
        "summary": summarize_samples(samples_ms),
        "bytes": bytes_samples[0],
        "bytes_samples": bytes_samples,
        "base_id": base_id,
        "base_name": target["base_name"],
        "note_id": note_id,
        "title": details[0]["title"],
    }


async def measure_single_endpoints(
    client: httpx.AsyncClient,
    base_url: str,
    token: str,
    *,
    runs: int,
    warmup: int,
) -> dict[str, dict[str, Any]]:
    """逐个测量只读单端点；key 顺序与 SINGLE_ENDPOINTS 一致。"""

    measurements: dict[str, dict[str, Any]] = {}
    for endpoint in SINGLE_ENDPOINTS:
        label = f"single_endpoints.{endpoint.key}"
        headers = auth_headers(token) if endpoint.auth else None

        async def step(
            endpoint: SingleEndpoint = endpoint,
            label: str = label,
            headers: dict[str, str] | None = headers,
        ) -> tuple[int, dict[str, Any]]:
            response, payload = await request_json(
                client,
                "GET",
                endpoint.path,
                base_url=base_url,
                headers=headers,
                params=endpoint.params,
                label=label,
            )
            detail = validate_single_payload(endpoint, payload, label)
            detail["http_status"] = response.status_code
            return len(response.content), detail

        samples_ms, bytes_samples, details = await sample_series(step, runs=runs, warmup=warmup)
        first = details[0]
        measurement: dict[str, Any] = {
            "status": "ok",
            "http_status": first["http_status"],
            "n": runs,
            "samples_ms": samples_ms,
            "first_ms": samples_ms[0],
            "summary": summarize_samples(samples_ms),
            "bytes": bytes_samples[0],
            "bytes_samples": bytes_samples,
        }
        for key, value in first.items():
            if key != "http_status":
                measurement[key] = value
        measurements[endpoint.key] = measurement
    return measurements


# ---------------------------------------------------------------------------
# 报告、写入与渲染
# ---------------------------------------------------------------------------


def describe_params(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "runs": args.runs,
        "warmup": args.warmup,
        "timeout_s": args.timeout,
        "search_query": args.search_query,
        "search_limit": args.search_limit,
        "search_mode": SEARCH_MODE,
        "p95_method": P95_METHOD,
        "p95_rule": P95_RULE,
        "ms_digits": MS_DIGITS,
        "caveat": CAVEAT,
    }


def build_error_report(
    *,
    base_url: str,
    generated_at: str,
    environment: dict[str, Any],
    service_health: dict[str, str] | None,
    params: dict[str, Any],
    message: str,
) -> dict[str, Any]:
    """完整错误报告：status=error、error 字段、空 dataset/measurements（无半成品）。"""

    return {
        "schema": SCHEMA,
        "status": "error",
        "generated_at": generated_at,
        "base_url": base_url,
        "environment": environment,
        "service_health": service_health,
        "params": params,
        "dataset": {},
        "measurements": {},
        "error": {"type": "BenchmarkError", "message": message},
    }


def write_report(report: dict[str, Any], path: Path | str) -> Path:
    """原子写入 UTF-8 JSON（ensure_ascii=False、indent=2）；失败抛 BenchmarkError。"""

    target = Path(path)
    text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    tmp_name: str | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
        )
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_name, target)
        tmp_name = None
    except OSError as exc:
        raise BenchmarkError(f"写入 JSON 输出失败：{target}（{exc.__class__.__name__}）") from exc
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return target


def _format_row(label: str, measurement: dict[str, Any]) -> str:
    summary = measurement["summary"]
    return (
        f"{label:<40}{summary['n']:>4}"
        f"{summary['min']:>10.3f}{summary['median']:>10.3f}{summary['p95']:>10.3f}"
        f"{summary['max']:>10.3f}{measurement['first_ms']:>10.3f}"
    )


def render_text_report(report: dict[str, Any], *, json_path: Path | None = None) -> str:
    """渲染 stdout 摘要（表格 + 首轮明细 + 口径提示）。"""

    health = report.get("service_health") or {}
    environment = report["environment"]
    dataset = report["dataset"]
    params = report["params"]
    measurements = report["measurements"]
    lines: list[str] = []
    lines.append(f"IDCA Phase 5 加载性能基线（{report['schema']}）")
    lines.append(f"base_url: {report['base_url']}")
    lines.append(
        f"service_health: version={health.get('version', '?')} env={health.get('env', '?')} "
        f"edition={health.get('edition', '?')} status={health.get('status', '?')}"
    )
    lines.append(
        f"environment: {environment.get('platform', '?')} | "
        f"Python {environment.get('python_version', '?')} | "
        f"CPU 逻辑核 {environment.get('cpu_logical')} | "
        f"processor={environment.get('processor', '')} | "
        f"UTC {environment.get('captured_at', '?')}"
    )
    lines.append(
        f"法规分库: {dataset['law_base_count']} 个（共 {dataset['all_base_count']} 个 bases）；"
        f"notes 实际 {dataset['law_notes_actual_total']} 条，"
        f"note_count 合计 {dataset['law_base_note_count_sum']}"
    )
    lines.append(
        f"search: q={dataset['search']['query']} limit={dataset['search']['limit']} "
        f"mode={dataset['search']['mode']}"
    )
    lines.append(
        f"params: runs={params['runs']} warmup={params['warmup']} timeout_s={params['timeout_s']:g}"
    )
    lines.append("")
    header = (
        f"{'group':<40}{'n':>4}{'min':>10}{'median':>10}{'p95':>10}{'max':>10}{'first':>10}  (ms)"
    )
    lines.append(header)
    lines.append("-" * len(header))
    for key in ("law_library_load", "law_library_search", "law_note_detail"):
        lines.append(_format_row(key, measurements[key]))
    for key, measurement in measurements["single_endpoints"].items():
        lines.append(_format_row(f"single_endpoints.{key}", measurement))
    lines.append("")
    lines.append("明细（首轮计时）:")

    load = measurements["law_library_load"]
    load_first = load["first"]
    lines.append(
        f"  law_library_load: total={load['first_ms']:.3f} ms, "
        f"bases={load_first['bases_ms']:.3f} ms, "
        f"notes 并行={load_first['notes_parallel_ms']:.3f} ms, "
        f"bases 数={load_first['base_count']}, "
        f"notes 实际={load_first['notes_actual_total']}, "
        f"note_count 合计={load_first['note_count_reported_sum']}, "
        f"响应字节={load['bytes']}"
    )
    for base in load_first["bases"]:
        lines.append(
            f"    - {base['name']}: {base['ms']:.3f} ms, "
            f"notes 实际={base['notes_actual']}, "
            f"note_count={base['note_count_reported']}, bytes={base['bytes']}"
        )

    search = measurements["law_library_search"]
    search_first = search["first"]
    lines.append(
        f"  law_library_search: total={search['first_ms']:.3f} ms, "
        f"返回命中={search_first['returned_items_total']}, "
        f"data.total 合计={search_first['reported_total_sum']}, "
        f"响应字节={search['bytes']}"
    )
    for base in search_first["bases"]:
        lines.append(
            f"    - {base['name']}: {base['ms']:.3f} ms, "
            f"返回命中={base['returned_items']}, "
            f"data.total={base['reported_total']}, bytes={base['bytes']}"
        )

    detail = measurements["law_note_detail"]
    lines.append(
        f"  law_note_detail: base={detail['base_name']}, note_id={detail['note_id']}, "
        f"title={detail['title']}"
    )
    if json_path is not None:
        lines.append(f"JSON: {json_path}")
    else:
        lines.append("JSON: （未写文件；使用 --json-out PATH 可保存完整结果）")
    lines.append(f"口径：{CAVEAT}（P95 取排序后下标 ceil(0.95*n)-1，0 起；毫秒保留 3 位小数）。")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------


async def run_benchmark(
    args: argparse.Namespace,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """执行全部测量并返回成功报告；任何失败抛 BenchmarkError（带错误报告）。"""

    base_url = str(args.base_url).rstrip("/")
    generated_at = utc_now_iso()
    environment = collect_environment(generated_at)
    params = describe_params(args)
    state: dict[str, Any] = {"service_health": None, "secrets": []}

    def error_report(message: str) -> dict[str, Any]:
        return build_error_report(
            base_url=base_url,
            generated_at=generated_at,
            environment=environment,
            service_health=state["service_health"],
            params=params,
            message=message,
        )

    try:
        problems = validate_args(args)
        if problems:
            raise BenchmarkError("参数无效：" + "；".join(problems))
        try:
            base_url = normalize_base_url(args.base_url)
        except ValueError as exc:
            raise BenchmarkError(str(exc)) from exc
        credentials = resolve_credentials(args)
        secrets_list = [credentials.token, credentials.password, credentials.email]
        state["secrets"] = secrets_list

        async with httpx.AsyncClient(timeout=args.timeout, transport=transport) as client:
            health = await fetch_health(client, base_url)
            state["service_health"] = health
            token = credentials.token
            if credentials.source == "login":
                token = await login(client, base_url, credentials.email, credentials.password)
                secrets_list.append(token)
                # 登录响应会带 Set-Cookie；脚本统一用 Bearer，无需保留会话 Cookie。
                # 清空后 /healthz 等无 Authorization 的请求也不会携带 Cookie 凭据。
                client.cookies.clear()

            load_measurement, snapshot = await measure_library_load(
                client, base_url, token, runs=args.runs, warmup=args.warmup
            )
            law_bases: list[BaseInfo] = snapshot["law_bases"]
            all_bases: list[BaseInfo] = snapshot["all_bases"]
            target = select_detail_target(snapshot["candidates"])
            search_measurement = await measure_library_search(
                client,
                base_url,
                token,
                law_bases,
                query=args.search_query,
                limit=args.search_limit,
                runs=args.runs,
                warmup=args.warmup,
            )
            detail_measurement = await measure_note_detail(
                client, base_url, token, target, runs=args.runs, warmup=args.warmup
            )
            single_measurements = await measure_single_endpoints(
                client, base_url, token, runs=args.runs, warmup=args.warmup
            )

        load_first = load_measurement["first"]
        reported_sum = load_first["note_count_reported_sum"]
        actual_total = load_first["notes_actual_total"]
        dataset = {
            "all_base_count": len(all_bases),
            "law_base_count": len(law_bases),
            "law_base_names": [base.name for base in law_bases],
            "law_base_ids": [base.base_id for base in law_bases],
            "law_base_note_count_sum": reported_sum,
            "law_notes_actual_total": actual_total,
            "law_notes_extra_vs_note_count": actual_total - reported_sum,
            "notes_note": (
                "notes 实际数为 notes 接口返回条数合计；note_count 为 /bases 上报值；"
                "差额可能为使用说明等非法规笔记，仅记录，不判错。"
            ),
            "note_detail": {
                "base_id": detail_measurement["base_id"],
                "base_name": detail_measurement["base_name"],
                "note_id": detail_measurement["note_id"],
                "title": detail_measurement["title"],
                "selection": (
                    "取 `法条查询 · 中国` 分库 notes 第一个笔记；"
                    "若该库不存在或无笔记，则取第一个有笔记的法规分库。"
                ),
            },
            "search": {
                "query": args.search_query,
                "limit": args.search_limit,
                "mode": SEARCH_MODE,
                "base_count": len(law_bases),
            },
            "single_endpoint_keys": [endpoint.key for endpoint in SINGLE_ENDPOINTS],
            "single_endpoint_specs": [
                {
                    "key": endpoint.key,
                    "path": endpoint.path,
                    "params": endpoint.params,
                    "auth": endpoint.auth,
                }
                for endpoint in SINGLE_ENDPOINTS
            ],
        }
        return {
            "schema": SCHEMA,
            "status": "ok",
            "generated_at": generated_at,
            "base_url": base_url,
            "environment": environment,
            "service_health": health,
            "params": params,
            "dataset": dataset,
            "measurements": {
                "law_library_load": load_measurement,
                "law_library_search": search_measurement,
                "law_note_detail": detail_measurement,
                "single_endpoints": single_measurements,
            },
        }
    except BenchmarkError as exc:
        message = redact_secrets(exc.message, state["secrets"])
        raise BenchmarkError(message, report=error_report(message)) from exc
    except Exception as exc:
        message = redact_secrets(f"未预期错误：{exc.__class__.__name__}: {exc}", state["secrets"])
        raise BenchmarkError(message, report=error_report(message)) from exc


def main(
    argv: Sequence[str] | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    """CLI 入口：成功 0，测量/写入失败 1，参数错误 2（argparse）。"""

    args = parse_args(argv)
    secrets = [args.token or "", args.password or "", args.email or ""]

    def emit_failure(message: str, error_report: dict[str, Any]) -> int:
        print(f"错误：{message}", file=sys.stderr)
        # 失败时不写 --json-out（不产生/不覆盖文件）；完整错误报告打到 stderr。
        print(
            "错误报告(JSON)："
            + json.dumps(redact_value(error_report, secrets), ensure_ascii=False),
            file=sys.stderr,
        )
        return 1

    try:
        report = asyncio.run(run_benchmark(args, transport=transport))
    except BenchmarkError as exc:
        message = redact_secrets(exc.message, secrets)
        if exc.report is not None:
            error_report = exc.report
        else:
            stamp = utc_now_iso()
            error_report = build_error_report(
                base_url=args.base_url,
                generated_at=stamp,
                environment=collect_environment(stamp),
                service_health=None,
                params=describe_params(args),
                message=message,
            )
        return emit_failure(message, error_report)
    except Exception as exc:  # 兜底：run_benchmark 内的异常已转成 BenchmarkError
        message = redact_secrets(f"未预期错误：{exc.__class__.__name__}: {exc}", secrets)
        print(f"错误：{message}", file=sys.stderr)
        return 1

    try:
        if args.json_out is not None:
            write_report(report, args.json_out)
    except BenchmarkError as exc:
        message = redact_secrets(exc.message, secrets)
        stamp = utc_now_iso()
        return emit_failure(
            message,
            build_error_report(
                base_url=report["base_url"],
                generated_at=stamp,
                environment=collect_environment(stamp),
                service_health=report.get("service_health"),
                params=report["params"],
                message=message,
            ),
        )

    print(
        render_text_report(report, json_path=args.json_out if args.json_out is not None else None)
    )
    return 0


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


if __name__ == "__main__":
    _configure_stdio()
    sys.exit(main())
