"""Phase 5 加载性能基线脚本（scripts/benchmark_loading_baseline.py）的单元测试。

全部使用纯函数与 ``httpx.MockTransport``：不访问真实服务，不读取/写入真实
``var/idca.db``，不启动或停止任何进程。

覆盖：P95 nearest-rank（含已知 20 个样本）与 median/min/max、CLI 默认值/参数校验、
认证优先级（token > token-file > 登录）与缺失认证错误、完整 MockTransport
happy-path（bases→notes 并发、search、detail、single endpoints、--json-out 结构、
认证头存在但不落盘）、登录流程、非 2xx/非法 JSON/结构不符/空法规库、失败不写
半成品（也不覆盖已有文件）与写入失败退出 1。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import math
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "benchmark_loading_baseline.py"

ENV_NAMES = (
    "IDCA_BENCH_TOKEN",
    "IDCA_BENCH_TOKEN_FILE",
    "IDCA_BENCH_EMAIL",
    "IDCA_BENCH_PASSWORD",
)
FAKE_TOKEN = "fake-bench-token-SECRET-123"
LOGIN_TOKEN = "login-token-SECRET-789"
EMAIL = "bench-user@example.test"
PASSWORD = "fake-password-SECRET-456"
SESSION_COOKIE = "session-cookie-SECRET-321"
VERSION = "9.9.9-test"
BASES_PATH = "/api/v1/knowledge/workspace/bases"
SECRET_CONTENT = "机密正文内容-不得落盘"
SECRET_EXCERPT = "机密摘录-不得落盘"
SECRET_SNIPPET = "机密片段-不得落盘"
SECRET_ARTICLE_BODY = "机密条文正文-不得落盘"

LAW_NAMES = (
    "法条查询 · 中国",
    "法条查询 · 行政法规",
    "法条查询 · 司法解释",
    "法条查询 · 地方性法规",
    "法条查询 · 部门规章",
    "法条查询 · 行业规范",
    "法条查询 · 国际条约",
    "法条查询 · 国家标准",
    "法条查询 · 指导案例",
    "法条查询 · 其他法规",
)
NON_LAW_NAMES = ("默认知识库", "案例库")
SINGLE_ENDPOINT_KEYS = [
    "healthz",
    "law_laws",
    "law_articles",
    "law_articles_search",
    "workbench_continue",
    "law_impact_notices",
    "law_updates",
    "law_sources",
    "law_qa_records",
    "workspace_bases",
]
ERROR_REPORT_PREFIX = "错误报告(JSON)："


@pytest.fixture(scope="module")
def bench():
    spec = importlib.util.spec_from_file_location("benchmark_loading_baseline_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _clear_bench_env(monkeypatch):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


# ---------------------------------------------------------------------------
# MockTransport 用的假响应数据
# ---------------------------------------------------------------------------


def _base_id(index: int, name: str) -> str:
    if name == "法条查询 · 中国":
        return "base-中国"
    if index == 1:
        return "kb 法规 2"  # 含空格与中文，用于验证 path segment 编码
    return f"base-{index}"


def make_bases() -> list[dict[str, Any]]:
    bases: list[dict[str, Any]] = []
    for index, name in enumerate(LAW_NAMES):
        bases.append(
            {
                "id": _base_id(index, name),
                "name": name,
                "description": "",
                "dir_name": f"dir-{index}",
                "sync_enabled": False,
                "last_synced_at": None,
                "sync_error": "",
                # 上报值 2；实际 notes：中国 3 条、其余 2 条 → 多出 1 条“使用说明”
                "note_count": 2,
                "char_count": 0,
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-01T00:00:00Z",
            }
        )
    for index, name in enumerate(NON_LAW_NAMES):
        bases.append(
            {
                "id": f"other-{index}",
                "name": name,
                "description": "",
                "dir_name": f"other-dir-{index}",
                "sync_enabled": False,
                "last_synced_at": None,
                "sync_error": "",
                "note_count": 0,
                "char_count": 0,
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-01T00:00:00Z",
            }
        )
    return bases


def make_notes(bases: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    notes: dict[str, list[dict[str, Any]]] = {}
    for base in bases:
        notes[base["id"]] = []
        if not base["name"].startswith("法条查询 · "):
            continue
        count = 3 if base["name"] == "法条查询 · 中国" else 2
        for number in range(1, count + 1):
            if base["name"] == "法条查询 · 中国" and number == 1:
                title = "中华人民共和国个人信息保护法"
            else:
                short_name = base["name"].removeprefix("法条查询 · ")
                title = f"{short_name}法规{number}"
            notes[base["id"]].append(
                {
                    "id": f"local:{base['id']}:note-{number}",
                    "kb_id": base["id"],
                    "title": title,
                    "folder": "",
                    "tags": ["法规"],
                    "aliases": [],
                    "excerpt": SECRET_EXCERPT,
                    "char_count": 10,
                    "publish_date": "",
                    "effective_date": "",
                    "links": [],
                    "created_at": "2026-01-01T00:00:00Z",
                    "updated_at": "2026-01-01T00:00:00Z",
                    "version": 1,
                }
            )
    return notes


def make_state(*, bases: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    base_items = make_bases() if bases is None else bases
    return {
        "bases": base_items,
        "notes": make_notes(base_items),
        "requests": [],
        "override": None,
    }


def _envelope(data: Any) -> dict[str, Any]:
    return {"code": 0, "message": "ok", "data": data, "trace_id": "mock-trace"}


def _ok(data: Any) -> httpx.Response:
    return httpx.Response(200, json=_envelope(data))


def _single_response(path: str, request: httpx.Request) -> httpx.Response | None:
    """law/workbench 单端点响应；healthz/bases 在 handler 中单独处理。"""

    if path == "/api/v1/law/laws":
        return _ok(
            [
                {
                    "code": "PIPL",
                    "title": "个人信息保护法",
                    "article_count": 74,
                    "version": "2021",
                }
            ]
        )
    if path == "/api/v1/law/articles":
        return _ok(
            {
                "items": [
                    {
                        "id": "art-1",
                        "law_code": "PIPL",
                        "article_no": "第一条",
                        "content": SECRET_ARTICLE_BODY,
                    }
                ],
                "total": 1,
                "limit": int(request.url.params.get("limit", "20")),
                "offset": int(request.url.params.get("offset", "0")),
            }
        )
    if path == "/api/v1/workbench/continue":
        return _ok(
            {
                "items": [
                    {
                        "kind": "review",
                        "target_id": "r1",
                        "title": "待办",
                        "detail": "",
                        "href": "/reviews/r1",
                        "badge": "",
                        "timestamp": "2026-01-01T00:00:00Z",
                    }
                ]
            }
        )
    if path == "/api/v1/law/impact-notices":
        return _ok({"items": [], "total": 0})
    if path == "/api/v1/law/updates":
        return _ok({"items": [{"id": "upd-1"}], "total": 1})
    if path == "/api/v1/law/sources":
        return _ok({"items": [], "total": 0})
    if path == "/api/v1/law/qa-records":
        return _ok({"items": [], "total": 0})
    return None


def make_handler(
    state: dict[str, Any], *, login_token: str = LOGIN_TOKEN
) -> Callable[[httpx.Request], httpx.Response]:
    """构造 MockTransport 同步 handler；state["override"] 可拦截指定请求造错误。"""

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        override = state.get("override")
        if override is not None:
            replaced = override(request)
            if replaced is not None:
                return replaced
        method = request.method
        path = request.url.path
        if method == "POST" and path == "/api/v1/auth/login":
            return httpx.Response(
                200,
                json=_envelope(
                    {
                        "access_token": login_token,
                        "token_type": "bearer",
                        "expires_in": 3600,
                        "user": {"email": EMAIL, "display_name": "Bench User"},
                    }
                ),
                headers={"set-cookie": f"idca_access={SESSION_COOKIE}; Path=/; HttpOnly"},
            )
        if method == "GET" and path == "/healthz":
            return _ok(
                {
                    "status": "ok",
                    "version": VERSION,
                    "env": "test",
                    "edition": "enterprise",
                }
            )
        if method == "GET" and path == BASES_PATH:
            return _ok(
                {
                    "items": state["bases"],
                    "root": "knowledge",
                    "account_dir": "knowledge/t/u",
                    "storage_mode": "local",
                    "synced_count": 0,
                    "local_count": len(state["bases"]),
                    "default_base_name": "默认知识库",
                }
            )
        if method == "GET" and path.startswith(BASES_PATH + "/"):
            remainder = path[len(BASES_PATH) + 1 :]
            parts = remainder.split("/")
            base_id = parts[0]
            base = next((item for item in state["bases"] if item["id"] == base_id), None)
            if base is None:
                return httpx.Response(
                    404, json={"code": 404, "message": "base not found", "data": None}
                )
            base_notes = state["notes"].get(base_id, [])
            if len(parts) == 2 and parts[1] == "notes":
                return _ok({"items": base_notes, "total": len(base_notes)})
            if len(parts) == 3 and parts[1] == "notes":
                note_id = parts[2]
                note = next((item for item in base_notes if item["id"] == note_id), None)
                if note is None:
                    return httpx.Response(
                        404,
                        json={"code": 404, "message": "note not found", "data": None},
                    )
                return _ok(
                    {
                        **note,
                        "content": SECRET_CONTENT,
                        "extra_frontmatter": "",
                        "backlinks": [],
                    }
                )
            if len(parts) == 2 and parts[1] == "search":
                query = request.url.params.get("q", "")
                limit = int(request.url.params.get("limit", "12"))
                items = [
                    {
                        "note_id": note["id"],
                        "title": note["title"],
                        "folder": "",
                        "tags": ["法规"],
                        "snippet": SECRET_SNIPPET,
                        "score": 30.0,
                        "match_type": "title",
                    }
                    for note in base_notes[:limit]
                ]
                # data.total 故意比实际返回多 1，模拟 per-base 上限/统计口径差异
                reported_total = len(base_notes) + 1 if query else len(base_notes)
                return _ok({"query": query, "items": items, "total": reported_total})
        single = _single_response(path, request)
        if single is not None:
            return single
        return httpx.Response(404, json={"code": 404, "message": "not found", "data": None})

    return handler


def _parse_error_report(stderr: str) -> dict[str, Any]:
    for line in stderr.splitlines():
        if line.startswith(ERROR_REPORT_PREFIX):
            return json.loads(line[len(ERROR_REPORT_PREFIX) :])
    raise AssertionError(f"stderr 中未找到错误报告：{stderr!r}")


@pytest.fixture
def happy_run(bench, tmp_path, capsys):
    state = make_state()
    transport = httpx.MockTransport(make_handler(state))
    out = tmp_path / "nested" / "output" / "loading-baseline.json"
    code = bench.main(
        [
            "--base-url",
            "http://bench.local/",
            "--runs",
            "2",
            "--warmup",
            "1",
            "--json-out",
            str(out),
            "--token",
            FAKE_TOKEN,
        ],
        transport=transport,
    )
    captured = capsys.readouterr()
    raw = out.read_text(encoding="utf-8") if out.exists() else ""
    return SimpleNamespace(
        code=code,
        report=json.loads(raw) if raw else None,
        raw=raw,
        out=out,
        stdout=captured.out,
        stderr=captured.err,
        requests=list(state["requests"]),
        state=state,
    )


# ---------------------------------------------------------------------------
# 统计口径
# ---------------------------------------------------------------------------


def test_summarize_p95_nearest_rank_with_known_20_samples(bench):
    samples = [float(value) for value in range(1, 21)]
    summary = bench.summarize_samples(samples)
    # ceil(0.95*20)-1 = 18（0 起）→ 排序后第 19 个值 19.0；median = (10+11)/2
    assert summary == {
        "n": 20,
        "min": 1.0,
        "median": 10.5,
        "p95": 19.0,
        "max": 20.0,
        "p95_index": 18,
    }


def test_summarize_nearest_rank_edges_and_median(bench):
    assert bench.summarize_samples([4.2]) == {
        "n": 1,
        "min": 4.2,
        "median": 4.2,
        "p95": 4.2,
        "max": 4.2,
        "p95_index": 0,
    }
    assert bench.summarize_samples([3.0, 1.0, 2.0]) == {
        "n": 3,
        "min": 1.0,
        "median": 2.0,
        "p95": 3.0,
        "max": 3.0,
        "p95_index": 2,
    }
    two = bench.summarize_samples([10.0, 2.0])
    assert two["median"] == 6.0
    assert two["p95"] == 10.0
    assert two["p95_index"] == 1
    # 21 个样本：ceil(19.95)=20 → 下标 19（第二大），不是 max
    twenty_one = bench.summarize_samples([float(v) for v in range(1, 22)])
    assert twenty_one["p95_index"] == 19
    assert twenty_one["p95"] == 20.0
    assert twenty_one["max"] == 21.0
    # 100 个样本：ceil(95)=95 → 下标 94
    hundred = bench.summarize_samples([float(v) for v in range(1, 101)])
    assert hundred["p95_index"] == 94
    assert hundred["p95"] == 95.0
    with pytest.raises(ValueError):
        bench.summarize_samples([])


def test_nearest_rank_index_matches_spec_formula(bench):
    for n in range(1, 501):
        assert bench.nearest_rank_index(n) == math.ceil(0.95 * n) - 1
    with pytest.raises(ValueError):
        bench.nearest_rank_index(0)


def test_redact_secrets_and_value(bench):
    text = "token=abc123 password=pw999 email=a@b.test 结束"
    cleaned = bench.redact_secrets(text, ["abc123", "pw999", "a@b.test", ""])
    assert "abc123" not in cleaned
    assert "pw999" not in cleaned
    assert "a@b.test" not in cleaned
    assert cleaned.count("***") == 3
    value = {
        "message": "x abc123",
        "nested": ["pw999", 3],
        "ok": True,
        "none": None,
    }
    assert bench.redact_value(value, ["abc123", "pw999"]) == {
        "message": "x ***",
        "nested": ["***", 3],
        "ok": True,
        "none": None,
    }


# ---------------------------------------------------------------------------
# CLI 与认证
# ---------------------------------------------------------------------------


def test_parse_args_defaults(bench):
    args = bench.parse_args([])
    assert args.base_url == "http://127.0.0.1:8000"
    assert args.runs == 7
    assert args.warmup == 1
    assert args.timeout == 120.0
    assert args.search_query == "个人信息"
    assert args.search_limit == 30
    assert args.json_out is None
    assert args.token is None
    assert args.token_file is None
    assert args.email is None
    assert args.password is None


def test_parse_args_normalizes_base_url_and_rejects_bad_scheme(bench, capsys):
    args = bench.parse_args(["--base-url", "http://127.0.0.1:8000///"])
    assert args.base_url == "http://127.0.0.1:8000"
    args = bench.parse_args(["--base-url", "https://example.test/idca/"])
    assert args.base_url == "https://example.test/idca"
    with pytest.raises(SystemExit) as excinfo:
        bench.parse_args(["--base-url", "ftp://example.test"])
    assert excinfo.value.code == 2
    assert "--base-url" in capsys.readouterr().err


def test_parse_args_reads_auth_env_defaults_and_help_never_echoes_them(bench, monkeypatch):
    monkeypatch.setenv("IDCA_BENCH_TOKEN", "env-token-SECRET")
    monkeypatch.setenv("IDCA_BENCH_TOKEN_FILE", "env-token-file.txt")
    monkeypatch.setenv("IDCA_BENCH_EMAIL", EMAIL)
    monkeypatch.setenv("IDCA_BENCH_PASSWORD", PASSWORD)
    args = bench.parse_args([])
    assert args.token == "env-token-SECRET"
    assert args.token_file == "env-token-file.txt"
    assert args.email == EMAIL
    assert args.password == PASSWORD
    help_text = bench.build_parser().format_help()
    for secret in ("env-token-SECRET", PASSWORD, EMAIL):
        assert secret not in help_text
    assert "--token-file" in help_text
    assert "P95 nearest-rank；本机实测不代表通用性能" in help_text


@pytest.mark.parametrize(
    "argv",
    [
        ["--runs", "0"],
        ["--runs", "-1"],
        ["--warmup", "-1"],
        ["--timeout", "0"],
        ["--timeout", "-1"],
        ["--search-limit", "0"],
        ["--search-query", "   "],
        ["--base-url", "127.0.0.1:8000"],
        ["--base-url", "http://user:pass@example.test"],
        ["--base-url", "http://example.test/?x=1"],
        ["--base-url", "http://example.test/#frag"],
    ],
)
def test_parse_args_rejects_invalid_values(bench, argv, capsys):
    with pytest.raises(SystemExit) as excinfo:
        bench.parse_args(argv)
    assert excinfo.value.code == 2
    captured = capsys.readouterr()
    assert captured.err
    assert "pass@" not in captured.err


def test_resolve_credentials_priority_token_file_login(bench, tmp_path):
    token_file = tmp_path / "token.txt"
    token_file.write_text("\n  file-token-SECRET \n", encoding="utf-8")

    # token > token-file > 登录
    args = bench.parse_args(
        [
            "--token",
            "cli-token-SECRET",
            "--token-file",
            str(token_file),
            "--email",
            EMAIL,
            "--password",
            PASSWORD,
        ]
    )
    creds = bench.resolve_credentials(args)
    assert creds.source == "token"
    assert creds.token == "cli-token-SECRET"
    assert "cli-token-SECRET" not in repr(creds)
    assert PASSWORD not in repr(creds)

    # token 缺失时 token-file 优先于登录；文件内容去首尾空白
    args = bench.parse_args(
        [
            "--token-file",
            str(token_file),
            "--email",
            EMAIL,
            "--password",
            PASSWORD,
        ]
    )
    creds = bench.resolve_credentials(args)
    assert creds.source == "token_file"
    assert creds.token == "file-token-SECRET"
    assert "file-token-SECRET" not in repr(creds)

    # 无 token/token-file 时走登录
    args = bench.parse_args(["--email", EMAIL, "--password", PASSWORD])
    creds = bench.resolve_credentials(args)
    assert creds.source == "login"
    assert creds.email == EMAIL
    assert creds.password == PASSWORD
    assert EMAIL not in repr(creds)
    assert PASSWORD not in repr(creds)


def test_resolve_credentials_missing_or_partial_errors(bench, tmp_path):
    args = bench.parse_args([])
    with pytest.raises(bench.BenchmarkError) as excinfo:
        bench.resolve_credentials(args)
    message = str(excinfo.value)
    assert "缺少认证信息" in message
    assert "--token" in message and "--token-file" in message
    assert "--email" in message and "--password" in message
    assert "IDCA_BENCH_TOKEN" in message and "IDCA_BENCH_EMAIL" in message

    args = bench.parse_args(["--email", EMAIL])
    with pytest.raises(bench.BenchmarkError) as excinfo:
        bench.resolve_credentials(args)
    message = str(excinfo.value)
    assert "同时提供" in message
    assert "--password" in message
    assert PASSWORD not in message

    missing = tmp_path / "missing-token.txt"
    args = bench.parse_args(["--token-file", str(missing)])
    with pytest.raises(bench.BenchmarkError) as excinfo:
        bench.resolve_credentials(args)
    assert "无法读取 token 文件" in str(excinfo.value)
    assert str(missing) in str(excinfo.value)

    empty = tmp_path / "empty-token.txt"
    empty.write_text(" \n\t\n", encoding="utf-8")
    args = bench.parse_args(["--token-file", str(empty)])
    with pytest.raises(bench.BenchmarkError) as excinfo:
        bench.resolve_credentials(args)
    assert "token 文件为空" in str(excinfo.value)


def test_base_and_note_paths_encode_ids_as_segments(bench):
    assert bench.BASES_PATH == BASES_PATH
    assert bench._base_path("kb/法规 2") == f"{BASES_PATH}/kb%2F%E6%B3%95%E8%A7%84%202"
    assert (
        bench._note_path("base/1", "local:b:甲")
        == f"{BASES_PATH}/base%2F1/notes/local%3Ab%3A%E7%94%B2"
    )


# ---------------------------------------------------------------------------
# 完整 happy-path（MockTransport）
# ---------------------------------------------------------------------------


def test_happy_path_report_top_level_and_dataset(happy_run, bench):
    assert happy_run.code == 0
    assert happy_run.stderr == ""
    assert happy_run.out.exists()
    assert happy_run.raw.startswith('{\n  "schema"')
    assert "法条查询 · 中国" in happy_run.raw  # ensure_ascii=False
    report = happy_run.report
    assert report is not None
    assert report["schema"] == "idca-loading-baseline/1"
    assert report["status"] == "ok"
    assert report["base_url"] == "http://bench.local"
    assert report["generated_at"].endswith("Z")

    environment = report["environment"]
    assert isinstance(environment["platform"], str) and environment["platform"]
    assert isinstance(environment["os"], str) and environment["os"]
    assert isinstance(environment["python_version"], str) and environment["python_version"]
    assert isinstance(environment["cpu_logical"], int)
    assert environment["cpu_logical"] >= 1
    assert isinstance(environment["processor"], str)
    assert environment["captured_at"] == report["generated_at"]

    assert report["service_health"] == {
        "status": "ok",
        "version": VERSION,
        "env": "test",
        "edition": "enterprise",
    }
    params = report["params"]
    assert params["runs"] == 2
    assert params["warmup"] == 1
    assert params["timeout_s"] == 120.0
    assert params["search_query"] == "个人信息"
    assert params["search_limit"] == 30
    assert params["search_mode"] == "phrase"
    assert params["p95_method"] == "nearest-rank"
    assert "P95 nearest-rank；本机实测不代表通用性能" in params["caveat"]

    dataset = report["dataset"]
    assert dataset["all_base_count"] == 12
    assert dataset["law_base_count"] == 10
    assert dataset["law_base_names"] == list(LAW_NAMES)
    assert len(dataset["law_base_ids"]) == 10
    assert dataset["law_base_ids"][0] == "base-中国"
    assert dataset["law_base_ids"][1] == "kb 法规 2"
    assert dataset["law_base_note_count_sum"] == 20
    assert dataset["law_notes_actual_total"] == 21
    assert dataset["law_notes_extra_vs_note_count"] == 1
    assert dataset["search"] == {
        "query": "个人信息",
        "limit": 30,
        "mode": "phrase",
        "base_count": 10,
    }
    assert dataset["note_detail"]["base_id"] == "base-中国"
    assert dataset["note_detail"]["base_name"] == "法条查询 · 中国"
    assert dataset["note_detail"]["note_id"] == "local:base-中国:note-1"
    assert dataset["note_detail"]["title"] == "中华人民共和国个人信息保护法"
    assert dataset["single_endpoint_keys"] == SINGLE_ENDPOINT_KEYS
    assert [spec["key"] for spec in dataset["single_endpoint_specs"]] == (SINGLE_ENDPOINT_KEYS)
    assert dataset["single_endpoint_specs"][0]["path"] == "/healthz"
    assert dataset["single_endpoint_specs"][0]["auth"] is False
    assert dataset["single_endpoint_specs"][1]["params"] is None
    assert dataset["single_endpoint_specs"][3]["params"] == {
        "q": "个人信息",
        "limit": 20,
        "offset": 0,
    }
    assert list(report["measurements"].keys()) == [
        "law_library_load",
        "law_library_search",
        "law_note_detail",
        "single_endpoints",
    ]
    assert list(report["measurements"]["single_endpoints"].keys()) == (SINGLE_ENDPOINT_KEYS)


def test_happy_path_measurements_are_self_consistent(happy_run, bench):
    measurements = happy_run.report["measurements"]
    groups = [
        measurements["law_library_load"],
        measurements["law_library_search"],
        measurements["law_note_detail"],
        *measurements["single_endpoints"].values(),
    ]
    for measurement in groups:
        assert measurement["status"] == "ok"
        assert measurement["n"] == 2
        samples = measurement["samples_ms"]
        assert len(samples) == 2
        assert all(isinstance(value, float) and value >= 0 for value in samples)
        assert measurement["first_ms"] == samples[0]
        assert measurement["summary"] == bench.summarize_samples(samples)
        assert measurement["summary"]["n"] == 2
        # n=2 时 nearest-rank P95 为最大值
        assert measurement["summary"]["p95"] == max(samples)
        assert measurement["bytes"] == measurement["bytes_samples"][0]
        assert len(measurement["bytes_samples"]) == 2
        assert all(isinstance(value, int) and value > 0 for value in measurement["bytes_samples"])

    load = measurements["law_library_load"]
    load_first = load["first"]
    assert load_first["total_ms"] == load["first_ms"]
    assert load_first["bytes"] == load["bytes"]
    assert load_first["base_count"] == 10
    assert load_first["notes_actual_total"] == 21
    assert load_first["note_count_reported_sum"] == 20
    assert load_first["notes_parallel_ms"] >= 0
    assert load_first["bases_ms"] >= 0
    assert [item["name"] for item in load_first["bases"]] == list(LAW_NAMES)
    assert [item["notes_actual"] for item in load_first["bases"]] == [3] + [2] * 9
    assert all(
        item["notes_actual"] > 0 and item["ms"] >= 0 and item["bytes"] > 0
        for item in load_first["bases"]
    )
    assert len(load["runs"]) == 2
    assert load["first"] == load["runs"][0]
    for index, run in enumerate(load["runs"]):
        assert run["total_ms"] == load["samples_ms"][index]
        assert run["bytes"] == load["bytes_samples"][index]
        assert run["base_count"] == 10
        assert run["notes_actual_total"] == 21
        assert run["note_count_reported_sum"] == 20
        # 每次运行都保留每个分库的耗时/笔记数/字节，便于复测
        assert [item["name"] for item in run["bases"]] == list(LAW_NAMES)
        assert [item["notes_actual"] for item in run["bases"]] == [3] + [2] * 9

    search = measurements["law_library_search"]
    search_first = search["first"]
    assert search_first["total_ms"] == search["first_ms"]
    assert search_first["bytes"] == search["bytes"]
    assert search_first["base_count"] == 10
    assert search_first["returned_items_total"] == 21
    assert search_first["reported_total_sum"] == 31
    assert [item["returned_items"] for item in search_first["bases"]] == [3] + [2] * 9
    assert all(
        item["reported_total"] == item["returned_items"] + 1 for item in search_first["bases"]
    )
    assert len(search["runs"]) == 2
    assert search["first"] == search["runs"][0]
    for index, run in enumerate(search["runs"]):
        assert run["total_ms"] == search["samples_ms"][index]
        assert run["bytes"] == search["bytes_samples"][index]
        assert run["returned_items_total"] == 21
        assert run["reported_total_sum"] == 31
        assert [item["name"] for item in run["bases"]] == list(LAW_NAMES)
        assert [item["returned_items"] for item in run["bases"]] == [3] + [2] * 9

    detail = measurements["law_note_detail"]
    assert detail["http_status"] == 200
    assert detail["base_id"] == "base-中国"
    assert detail["base_name"] == "法条查询 · 中国"
    assert detail["note_id"] == "local:base-中国:note-1"
    assert detail["title"] == "中华人民共和国个人信息保护法"

    singles = measurements["single_endpoints"]
    assert all(item["http_status"] == 200 for item in singles.values())
    assert "items" not in singles["healthz"]
    assert singles["law_laws"]["items"] == 1
    assert "total" not in singles["law_laws"]
    assert singles["law_articles"]["items"] == 1
    assert singles["law_articles"]["total"] == 1
    assert singles["law_articles_search"]["items"] == 1
    assert singles["law_articles_search"]["total"] == 1
    assert singles["workbench_continue"]["items"] == 1
    assert "total" not in singles["workbench_continue"]
    assert singles["law_impact_notices"]["items"] == 0
    assert singles["law_impact_notices"]["total"] == 0
    assert singles["law_updates"]["items"] == 1
    assert singles["law_updates"]["total"] == 1
    assert singles["law_sources"]["items"] == 0
    assert singles["law_sources"]["total"] == 0
    assert singles["law_qa_records"]["items"] == 0
    assert singles["law_qa_records"]["total"] == 0
    assert singles["workspace_bases"]["items"] == 12
    assert singles["workspace_bases"]["law_base_count"] == 10


def test_happy_path_requests_auth_headers_query_params_and_encoding(happy_run):
    requests = happy_run.requests
    assert requests
    for request in requests:
        assert request.method == "GET"
        assert request.url.host == "bench.local"
        if request.url.path == "/healthz":
            assert "authorization" not in request.headers
        else:
            assert request.headers.get("authorization") == f"Bearer {FAKE_TOKEN}"
    assert "/api/v1/auth/login" not in {request.url.path for request in requests}

    # warmup=1（不计入）+ runs=2 → 每轮 3 次；验证预热确实发出但不计入样本
    counts = Counter(request.url.path for request in requests)
    assert counts["/healthz"] == 1 + 3  # 环境探测 1 次 + single_endpoints 3 次
    assert counts[BASES_PATH] == 3 + 3  # law_library_load + workspace_bases
    law_bases = [
        base for base in happy_run.state["bases"] if base["name"].startswith("法条查询 · ")
    ]
    assert len(law_bases) == 10
    for base in law_bases:
        assert counts[f"{BASES_PATH}/{base['id']}/notes"] == 3
        assert counts[f"{BASES_PATH}/{base['id']}/search"] == 3
    assert counts[f"{BASES_PATH}/base-中国/notes/local:base-中国:note-1"] == 3
    assert counts["/api/v1/law/laws"] == 3
    assert counts["/api/v1/law/articles"] == 6
    assert counts["/api/v1/workbench/continue"] == 3
    assert counts["/api/v1/law/impact-notices"] == 3
    assert counts["/api/v1/law/updates"] == 3
    assert counts["/api/v1/law/sources"] == 3
    assert counts["/api/v1/law/qa-records"] == 3

    search_requests = [request for request in requests if request.url.path.endswith("/search")]
    assert len(search_requests) == 30
    for request in search_requests:
        assert request.url.params["q"] == "个人信息"
        assert request.url.params["limit"] == "30"
        assert request.url.params["mode"] == "phrase"

    articles = [request for request in requests if request.url.path == "/api/v1/law/articles"]
    assert sum(1 for request in articles if request.url.params.get("q") == "个人信息") == 3
    assert all(
        request.url.params.get("limit") == "20" and request.url.params.get("offset") == "0"
        for request in articles
    )
    notices = [request for request in requests if request.url.path == "/api/v1/law/impact-notices"]
    assert all(
        request.url.params["scope"] == "active" and request.url.params["limit"] == "20"
        for request in notices
    )
    updates = [request for request in requests if request.url.path == "/api/v1/law/updates"]
    assert all(request.url.params["limit"] == "5" for request in updates)
    sources = [request for request in requests if request.url.path == "/api/v1/law/sources"]
    assert all(request.url.params["limit"] == "20" for request in sources)
    qa_records = [request for request in requests if request.url.path == "/api/v1/law/qa-records"]
    assert all(
        request.url.params["limit"] == "20" and request.url.params["offset"] == "0"
        for request in qa_records
    )

    # 分库 id（空格/中文）与 note id（含冒号/中文）按 path segment 编码
    kb_notes = [
        request for request in requests if request.url.path == f"{BASES_PATH}/kb 法规 2/notes"
    ]
    assert len(kb_notes) == 3
    for request in kb_notes:
        assert f"{BASES_PATH}/kb%20%E6%B3%95%E8%A7%84%202/notes".encode() in (request.url.raw_path)
    detail_requests = [
        request
        for request in requests
        if request.url.path.endswith("/notes/local:base-中国:note-1")
    ]
    assert len(detail_requests) == 3
    for request in detail_requests:
        assert b"/notes/local%3Abase-%E4%B8%AD%E5%9B%BD%3Anote-1" in (request.url.raw_path)


def test_happy_path_no_secrets_or_content_in_report_or_stdout(happy_run):
    raw = happy_run.raw
    stdout = happy_run.stdout
    assert happy_run.stdout
    secrets = (
        FAKE_TOKEN,
        LOGIN_TOKEN,
        SESSION_COOKIE,
        PASSWORD,
        EMAIL,
        SECRET_CONTENT,
        SECRET_EXCERPT,
        SECRET_SNIPPET,
        SECRET_ARTICLE_BODY,
    )
    for secret in secrets:
        assert secret not in raw
        assert secret not in stdout
    for fragment in ("SECRET", "bench-user", "@example.test", "fake-bench-token"):
        assert fragment not in raw
        assert fragment not in stdout

    banned_keys = {
        "content",
        "excerpt",
        "snippet",
        "access_token",
        "password",
        "email",
        "token",
        "authorization",
    }
    seen: set[str] = set()

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                seen.add(key)
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(happy_run.report)
    assert not (seen & banned_keys)
    # 笔记/正文派生内容已整体剥离，但标题与 id 保留
    assert "中华人民共和国个人信息保护法" in raw
    assert "local:base-中国:note-1" in raw


def test_happy_path_stdout_summary_and_caveat(happy_run):
    stdout = happy_run.stdout
    assert "IDCA Phase 5 加载性能基线" in stdout
    assert "base_url: http://bench.local" in stdout
    assert f"version={VERSION}" in stdout
    assert "法规分库: 10 个（共 12 个 bases）" in stdout
    assert "notes 实际 21 条" in stdout
    assert "note_count 合计 20" in stdout
    assert "search: q=个人信息 limit=30 mode=phrase" in stdout
    assert "group" in stdout and "median" in stdout and "p95" in stdout
    assert "first" in stdout
    assert "law_library_load" in stdout
    assert "law_library_search" in stdout
    assert "law_note_detail" in stdout
    for key in SINGLE_ENDPOINT_KEYS:
        assert f"single_endpoints.{key}" in stdout
    assert "base=法条查询 · 中国" in stdout
    assert "note_id=local:base-中国:note-1" in stdout
    assert "title=中华人民共和国个人信息保护法" in stdout
    assert f"JSON: {happy_run.out}" in stdout
    assert "P95 nearest-rank；本机实测不代表通用性能" in stdout
    assert "ceil(0.95*n)-1" in stdout
    # 首轮明细与秒表数值（毫秒 3 位小数）出现
    assert "law_library_load: total=" in stdout
    assert "notes 并行=" in stdout
    assert "law_library_search: total=" in stdout


# ---------------------------------------------------------------------------
# 登录与认证失败
# ---------------------------------------------------------------------------


def test_login_flow_uses_access_token_and_never_persists_secrets(bench, tmp_path, capsys):
    state = make_state()
    transport = httpx.MockTransport(make_handler(state, login_token=LOGIN_TOKEN))
    out = tmp_path / "login.json"
    code = bench.main(
        [
            "--base-url",
            "http://bench.local",
            "--runs",
            "1",
            "--warmup",
            "0",
            "--json-out",
            str(out),
            "--email",
            EMAIL,
            "--password",
            PASSWORD,
        ],
        transport=transport,
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""
    requests = state["requests"]
    logins = [request for request in requests if request.url.path == "/api/v1/auth/login"]
    assert len(logins) == 1
    assert logins[0].method == "POST"
    assert json.loads(logins[0].content) == {"email": EMAIL, "password": PASSWORD}
    assert "authorization" not in logins[0].headers
    # 登录响应的 Set-Cookie 不保留：后续请求（含 /healthz）均不带 Cookie
    assert all("cookie" not in request.headers for request in requests)
    health_requests = [request for request in requests if request.url.path == "/healthz"]
    assert health_requests
    assert all("authorization" not in request.headers for request in health_requests)
    protected = [
        request
        for request in requests
        if request.url.path not in ("/healthz", "/api/v1/auth/login")
    ]
    assert protected
    assert all(
        request.headers.get("authorization") == f"Bearer {LOGIN_TOKEN}" for request in protected
    )
    raw = out.read_text(encoding="utf-8")
    report = json.loads(raw)
    assert report["status"] == "ok"
    assert report["params"]["runs"] == 1
    assert report["params"]["warmup"] == 0
    # runs=1、warmup=0：每分组只有一个样本，P95 即该样本
    load = report["measurements"]["law_library_load"]
    assert load["n"] == 1
    assert load["samples_ms"] == [load["first_ms"]]
    assert load["summary"]["p95"] == load["first_ms"]
    assert report["dataset"]["law_base_count"] == 10
    assert report["dataset"]["law_notes_actual_total"] == 21
    for secret in (LOGIN_TOKEN, SESSION_COOKIE, EMAIL, PASSWORD):
        assert secret not in raw
        assert secret not in captured.out
        assert secret not in captured.err
    for secret in (SECRET_CONTENT, SECRET_EXCERPT, SECRET_SNIPPET):
        assert secret not in raw
        assert secret not in captured.out


def test_login_failure_is_reported_without_leaking_credentials(bench, tmp_path, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/healthz":
            return _ok(
                {
                    "status": "ok",
                    "version": VERSION,
                    "env": "test",
                    "edition": "enterprise",
                }
            )
        if request.url.path == "/api/v1/auth/login":
            # 服务端错误消息故意回显邮箱/密码，脚本不得转述响应体
            return httpx.Response(
                401,
                json={
                    "code": 401,
                    "message": f"bad credentials {EMAIL} {PASSWORD}",
                    "data": None,
                },
            )
        raise AssertionError("登录失败后不应继续请求")

    out = tmp_path / "login-fail.json"
    code = bench.main(
        [
            "--base-url",
            "http://bench.local",
            "--runs",
            "1",
            "--warmup",
            "0",
            "--json-out",
            str(out),
            "--email",
            EMAIL,
            "--password",
            PASSWORD,
        ],
        transport=httpx.MockTransport(handler),
    )
    captured = capsys.readouterr()
    assert code == 1
    assert not out.exists()
    assert "登录" in captured.err and "HTTP 401" in captured.err
    for secret in (EMAIL, PASSWORD):
        assert secret not in captured.err
        assert secret not in captured.out
    error_report = _parse_error_report(captured.err)
    assert error_report["status"] == "error"
    assert error_report["service_health"]["version"] == VERSION
    assert "HTTP 401" in error_report["error"]["message"]
    assert PASSWORD not in json.dumps(error_report, ensure_ascii=False)


def test_missing_auth_fails_before_any_network_request(bench, capsys):
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("缺少认证时不应发出任何请求")

    code = bench.main(
        ["--base-url", "http://bench.local"],
        transport=httpx.MockTransport(handler),
    )
    captured = capsys.readouterr()
    assert code == 1
    assert "缺少认证信息" in captured.err
    error_report = _parse_error_report(captured.err)
    assert error_report["status"] == "error"
    assert error_report["service_health"] is None
    assert error_report["measurements"] == {}
    assert error_report["dataset"] == {}


def test_env_token_is_used_without_cli_flag(bench, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("IDCA_BENCH_TOKEN", "env-token-SECRET")
    state = make_state()
    transport = httpx.MockTransport(make_handler(state))
    out = tmp_path / "env.json"
    code = bench.main(
        [
            "--base-url",
            "http://bench.local",
            "--runs",
            "1",
            "--warmup",
            "0",
            "--json-out",
            str(out),
        ],
        transport=transport,
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    for request in state["requests"]:
        if request.url.path == "/healthz":
            assert "authorization" not in request.headers
        else:
            assert request.headers.get("authorization") == "Bearer env-token-SECRET"
    raw = out.read_text(encoding="utf-8")
    assert "env-token-SECRET" not in raw
    assert "env-token-SECRET" not in captured.out
    assert "env-token-SECRET" not in captured.err


# ---------------------------------------------------------------------------
# 失败处理：非 2xx / 非法 JSON / 结构不符 / 空法规库
# ---------------------------------------------------------------------------


def _override_500(path: str):
    def override(request: httpx.Request) -> httpx.Response | None:
        if request.url.path == path:
            return httpx.Response(500, json={"code": 500, "message": "boom", "data": None})
        return None

    return override


def _override_invalid_json(path: str):
    def override(request: httpx.Request) -> httpx.Response | None:
        if request.url.path == path:
            return httpx.Response(
                200,
                content=b"<html>not-json</html>",
                headers={"content-type": "application/json"},
            )
        return None

    return override


def _override_data(path: str, data: Any):
    def override(request: httpx.Request) -> httpx.Response | None:
        if request.url.path == path:
            return _ok(data)
        return None

    return override


def _empty_bases_envelope() -> dict[str, Any]:
    return {
        "items": [],
        "root": "knowledge",
        "account_dir": "knowledge/t/u",
        "storage_mode": "local",
        "synced_count": 0,
        "local_count": 0,
        "default_base_name": "默认知识库",
    }


def _non_law_bases_envelope() -> dict[str, Any]:
    return {
        "items": [
            {
                "id": "other-0",
                "name": "默认知识库",
                "note_count": 0,
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-01-01T00:00:00Z",
            }
        ],
        "root": "knowledge",
        "account_dir": "knowledge/t/u",
        "storage_mode": "local",
        "synced_count": 0,
        "local_count": 1,
        "default_base_name": "默认知识库",
    }


def test_failures_exit_1_without_writing_json(bench, tmp_path, capsys):
    china_id = "base-中国"
    notes_path = f"{BASES_PATH}/{china_id}/notes"
    detail_path = f"{notes_path}/local:{china_id}:note-1"
    cases: list[tuple[str, Callable[[httpx.Request], httpx.Response | None], list[str]]] = [
        (
            "non-2xx",
            _override_500(BASES_PATH),
            ["HTTP 500", "law_library_load.bases"],
        ),
        ("invalid-json", _override_invalid_json(BASES_PATH), ["不是合法 JSON"]),
        (
            "empty-bases",
            _override_data(BASES_PATH, _empty_bases_envelope()),
            ["bases 为空"],
        ),
        (
            "no-law-base",
            _override_data(BASES_PATH, _non_law_bases_envelope()),
            ["法条查询 · "],
        ),
        (
            "notes-non-2xx",
            _override_500(notes_path),
            ["HTTP 500", "law_library_load.notes["],
        ),
        (
            "search-structure",
            _override_data(
                f"{BASES_PATH}/{china_id}/search",
                {"query": "个人信息", "items": "oops", "total": 0},
            ),
            ["data.items"],
        ),
        (
            "detail-structure",
            _override_data(detail_path, {"id": f"local:{china_id}:note-1", "title": "x"}),
            ["data.content"],
        ),
    ]
    for name, override, fragments in cases:
        state = make_state()
        state["override"] = override
        out = tmp_path / f"{name}.json"
        code = bench.main(
            [
                "--base-url",
                "http://bench.local",
                "--runs",
                "1",
                "--warmup",
                "0",
                "--json-out",
                str(out),
                "--token",
                FAKE_TOKEN,
            ],
            transport=httpx.MockTransport(make_handler(state)),
        )
        captured = capsys.readouterr()
        assert code == 1, name
        assert not out.exists(), name
        assert "错误：" in captured.err, name
        for fragment in fragments:
            assert fragment in captured.err, (name, fragment)
        assert FAKE_TOKEN not in captured.err, name
        assert FAKE_TOKEN not in captured.out, name
        error_report = _parse_error_report(captured.err)
        assert error_report["schema"] == "idca-loading-baseline/1", name
        assert error_report["status"] == "error", name
        assert error_report["base_url"] == "http://bench.local", name
        assert error_report["params"]["runs"] == 1, name
        assert error_report["dataset"] == {}, name
        assert error_report["measurements"] == {}, name
        assert error_report["error"]["type"] == "BenchmarkError", name
        assert any(fragment in error_report["error"]["message"] for fragment in fragments), name
        assert FAKE_TOKEN not in json.dumps(error_report, ensure_ascii=False), name


def test_failure_keeps_existing_json_untouched(bench, tmp_path, capsys):
    out = tmp_path / "existing.json"
    out.write_text('{"schema": "previous", "status": "ok"}\n', encoding="utf-8")
    state = make_state()
    state["override"] = _override_500(BASES_PATH)
    code = bench.main(
        [
            "--base-url",
            "http://bench.local",
            "--runs",
            "1",
            "--warmup",
            "0",
            "--json-out",
            str(out),
            "--token",
            FAKE_TOKEN,
        ],
        transport=httpx.MockTransport(make_handler(state)),
    )
    captured = capsys.readouterr()
    assert code == 1
    assert '{"schema": "previous", "status": "ok"}\n' == out.read_text(encoding="utf-8")
    assert "HTTP 500" in captured.err
    # 不遗留临时文件
    assert [entry.name for entry in tmp_path.iterdir()] == ["existing.json"]


def test_json_out_write_failure_exits_1_without_leaking(bench, tmp_path, capsys):
    state = make_state()
    out_dir = tmp_path / "as-directory"
    out_dir.mkdir()
    code = bench.main(
        [
            "--base-url",
            "http://bench.local",
            "--runs",
            "1",
            "--warmup",
            "0",
            "--json-out",
            str(out_dir),
            "--token",
            FAKE_TOKEN,
        ],
        transport=httpx.MockTransport(make_handler(state)),
    )
    captured = capsys.readouterr()
    assert code == 1
    assert "写入 JSON 输出失败" in captured.err
    assert FAKE_TOKEN not in captured.err
    assert FAKE_TOKEN not in captured.out
    error_report = _parse_error_report(captured.err)
    assert error_report["status"] == "error"
    assert "写入 JSON 输出失败" in error_report["error"]["message"]
    assert error_report["service_health"]["version"] == VERSION
    assert error_report["measurements"] == {}
    assert FAKE_TOKEN not in json.dumps(error_report, ensure_ascii=False)
    assert out_dir.is_dir()
    # 不遗留临时文件
    assert [entry.name for entry in tmp_path.iterdir()] == ["as-directory"]


# ---------------------------------------------------------------------------
# 并发性与空详情选择
# ---------------------------------------------------------------------------


def test_library_load_fetches_notes_concurrently(bench, capsys):
    state = make_state()
    inner = make_handler(state)
    expected = 10
    arrived = 0
    wave_target = 0
    release = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal arrived, wave_target, release
        if request.url.path.endswith("/notes"):
            arrived += 1
            if wave_target == 0:
                wave_target = arrived + expected - 1
            if arrived < wave_target:
                # 若 notes 被串行发出，第一个请求会等到超时，测试失败
                try:
                    await asyncio.wait_for(release.wait(), timeout=3.0)
                except TimeoutError as exc:
                    raise AssertionError("notes 请求未并发发出") from exc
            else:
                wave_target = arrived + expected
                release.set()
                release = asyncio.Event()
        return inner(request)

    transport = httpx.MockTransport(handler)
    code = bench.main(
        [
            "--base-url",
            "http://bench.local",
            "--runs",
            "1",
            "--warmup",
            "0",
            "--token",
            FAKE_TOKEN,
        ],
        transport=transport,
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert arrived == expected


def test_detail_target_prefers_china_then_falls_back(bench):
    candidates = [
        {"base_id": "b0", "base_name": "法条查询 · 中国", "notes": []},
        {
            "base_id": "b1",
            "base_name": "法条查询 · 行政法规",
            "notes": [{"id": "n1", "title": "T1"}, {"id": "n2", "title": "T2"}],
        },
        {
            "base_id": "b2",
            "base_name": "法条查询 · 中国",
            "notes": [{"id": "n3", "title": "T3"}],
        },
    ]
    # 中国分库存在且有笔记时优先取它（即使不是第一个候选）
    assert bench.select_detail_target(candidates) == {
        "base_id": "b2",
        "base_name": "法条查询 · 中国",
        "note_id": "n3",
        "title": "T3",
    }
    # 中国分库无笔记（或不存在）时取第一个有笔记的法规分库
    assert bench.select_detail_target(candidates[:2]) == {
        "base_id": "b1",
        "base_name": "法条查询 · 行政法规",
        "note_id": "n1",
        "title": "T1",
    }
    with pytest.raises(bench.BenchmarkError):
        bench.select_detail_target([{"base_id": "b0", "base_name": "x", "notes": []}])
