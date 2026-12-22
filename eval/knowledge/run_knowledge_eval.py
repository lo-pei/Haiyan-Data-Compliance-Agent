#!/usr/bin/env python3
# ruff: noqa: E501
"""个人知识库 RAG 评测 runner（CR-394）。

通过 HTTP 调用真实后端：
1. 登录 → 创建临时云端知识库 → 导入 `eval/knowledge/tasks.json` 中的合成笔记；
2. 逐条 `POST /api/v1/knowledge/bases/{kb_id}/ask`（top_k 默认 5）；
3. 用 `idca.domains.knowledge.rag_eval.score_task` 评分（状态 / 检索 / 引用完整性 / 事实覆盖 / 禁止词）；
4. 清理临时知识库（除非 `--keep-kb`），输出 JSON + Markdown 报告。

示例（PowerShell，密码按实际环境传入，不要写进脚本）：
    .\\.venv\\Scripts\\python.exe eval/knowledge/run_knowledge_eval.py `
        --base-url http://127.0.0.1:8000 --email admin@idca.local --password '***' `
        --label extractive-baseline --out eval/knowledge/reports/extractive.json

真实模型：用 `IDCA_LLM_ENABLED=true`（并配置 `IDCA_LLM_API_KEY`）启动独立后端后，
把 `--base-url` 指向它；报告里的 `engine` / `model` 会如实记录是 `llm` 还是回退的
`extractive`（例如模型未配置 / 失败 / 引用不可核验时）。本脚本不读取、不打印密钥。

退出码：0 全部通过；1 有失败；2 数据集 / 登录 / 建库 / 导入 / 清理等运行错误。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from idca import __version__
from idca.domains.knowledge.rag_eval import (
    render_markdown,
    score_task,
    summarize,
    validate_dataset,
)

ROOT = Path(__file__).resolve().parent
DEFAULT_DATASET = ROOT / "tasks.json"
DEFAULT_REPORT_DIR = ROOT / "reports"


class EvalSetupError(RuntimeError):
    """登录 / 建库 / 导入等无法继续评测的错误。"""


def _api_data(response: httpx.Response, action: str) -> dict[str, Any]:
    if response.status_code != 200:
        raise EvalSetupError(f"{action}失败：HTTP {response.status_code} {response.text[:300]}")
    try:
        body = response.json()
    except ValueError as exc:
        raise EvalSetupError(f"{action}失败：响应不是 JSON（{exc}）") from exc
    data = body.get("data")
    if not isinstance(data, dict):
        raise EvalSetupError(f"{action}失败：响应缺少 data 对象")
    return data


def login(client: httpx.Client, base_url: str, email: str, password: str) -> str:
    response = client.post(
        f"{base_url}/api/v1/auth/login",
        json={"email": email, "password": password},
        timeout=30.0,
    )
    data = _api_data(response, "登录")
    token = str(data.get("access_token") or "")
    if not token:
        raise EvalSetupError("登录失败：响应缺少 access_token")
    return token


def run(
    dataset_path: Path,
    base_url: str,
    email: str,
    password: str,
    limit: int,
    top_k: int,
    timeout: float,
    label: str,
    keep_kb: bool,
) -> dict[str, Any]:
    raw = json.loads(dataset_path.read_text(encoding="utf-8"))
    errors = validate_dataset(raw)
    if errors:
        raise EvalSetupError("评测集校验失败：" + "；".join(errors[:10]))
    notes: list[dict[str, Any]] = raw["notes"]
    tasks: list[dict[str, Any]] = raw["tasks"]
    tasks = tasks[:limit] if limit > 0 else tasks
    run_stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    started = time.perf_counter()
    results: list[dict[str, Any]] = []
    cleanup: dict[str, Any] = {"deleted": False, "error": ""}
    kb_id = ""
    meta: dict[str, Any] = {}
    # 评测目标通常是本机 / 内网 API；trust_env=False 避免本机代理变量干扰
    client = httpx.Client(
        follow_redirects=True, timeout=httpx.Timeout(timeout), trust_env=False
    )
    try:
        token = login(client, base_url, email, password)
        headers = {"Authorization": f"Bearer {token}"}
        try:
            meta = _api_data(
                client.get(f"{base_url}/api/v1/knowledge/meta", headers=headers),
                "读取知识库元信息",
            )
        except Exception as exc:  # 元信息仅用于报告，不影响评测
            meta = {"error": str(exc)[:200]}

        kb = _api_data(
            client.post(
                f"{base_url}/api/v1/knowledge/bases",
                json={
                    "name": f"RAG 评测 {run_stamp}",
                    "description": "自动化 RAG 评测临时知识库（运行结束删除）",
                },
                headers=headers,
            ),
            "创建评测知识库",
        )
        kb_id = str(kb.get("id") or "")
        if not kb_id:
            raise EvalSetupError("创建评测知识库失败：响应缺少 id")

        imported = _api_data(
            client.post(
                f"{base_url}/api/v1/knowledge/bases/{kb_id}/notes/import",
                json={
                    "notes": [
                        {
                            "title": note["title"],
                            "folder": note.get("folder") or "",
                            "content": note["content"],
                            "tags": note.get("tags") or [],
                            "aliases": note.get("aliases") or [],
                        }
                        for note in notes
                    ],
                    "overwrite": False,
                },
                headers=headers,
                timeout=60.0,
            ),
            "导入评测笔记",
        )
        created = imported.get("created") or []
        skipped = imported.get("skipped") or []
        if skipped or len(created) != len(notes):
            raise EvalSetupError(
                f"导入评测笔记不完整：created={len(created)} / {len(notes)}，skipped={skipped[:3]}"
            )
        id_by_title = {str(item.get("title")): str(item.get("id")) for item in created}
        notes_by_key: dict[str, dict[str, Any]] = {}
        for note in notes:
            note_id = id_by_title.get(note["title"], "")
            if not note_id:
                raise EvalSetupError(f"导入后找不到笔记：{note['title']}")
            notes_by_key[note["key"]] = {
                "id": note_id,
                "title": note["title"],
                "content": note["content"],
                "folder": note.get("folder") or "",
            }

        print(
            f"已创建评测知识库 {kb_id}，导入 {len(created)} 篇笔记；"
            f"llm_configured={meta.get('llm_configured')}，"
            f"prompt={meta.get('rag_prompt_version')}；开始 {len(tasks)} 题"
        )
        for task in tasks:
            task_started = time.perf_counter()
            try:
                response = client.post(
                    f"{base_url}/api/v1/knowledge/bases/{kb_id}/ask",
                    json={"question": task["question"], "top_k": top_k},
                    headers=headers,
                    timeout=timeout,
                )
                if response.status_code != 200:
                    result: dict[str, Any] = {
                        "question": task["question"],
                        "status": "error",
                        "answer": "",
                        "engine": "",
                        "model": "",
                        "citations": [],
                        "error": f"HTTP {response.status_code}: {response.text[:300]}",
                    }
                else:
                    result = response.json().get("data") or {}
            except Exception as exc:  # 单题失败不终止整轮
                result = {
                    "question": task["question"],
                    "status": "error",
                    "answer": "",
                    "engine": "",
                    "model": "",
                    "citations": [],
                    "error": f"{type(exc).__name__}: {str(exc)[:300]}",
                }
            latency_ms = int((time.perf_counter() - task_started) * 1000)
            scored = score_task(task, result, notes_by_key)
            scored["latency_ms"] = latency_ms
            results.append(scored)
            mark = "PASS" if scored["passed"] else "FAIL"
            print(
                f"[{mark}] {task['id']} ({task.get('category', '')}) "
                f"status={scored.get('status') or '-'} engine={scored.get('engine') or '-'} "
                f"recall={scored.get('retrieval_recall', 0):.0%} "
                f"facts={scored.get('fact_coverage', 0):.0%} "
                f"citations={scored.get('citations_count', 0)} "
                f"failed={','.join(scored.get('failed_facets') or []) or '-'} "
                f"{latency_ms}ms"
            )
    finally:
        if kb_id and not keep_kb:
            try:
                response = client.delete(
                    f"{base_url}/api/v1/knowledge/bases/{kb_id}",
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=30.0,
                )
                if response.status_code == 200:
                    cleanup["deleted"] = True
                else:
                    cleanup["error"] = f"HTTP {response.status_code}: {response.text[:200]}"
            except Exception as exc:
                cleanup["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        client.close()

    summary = summarize(results)
    report: dict[str, Any] = {
        "label": label,
        "generated_at": datetime.now(UTC).isoformat(),
        "app_version": __version__,
        "base_url": base_url,
        "dataset": str(dataset_path),
        "dataset_version": raw.get("version"),
        "top_k": top_k,
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "knowledge_meta": meta,
        "cleanup": cleanup,
        "summary": summary,
        "results": results,
    }
    if keep_kb:
        report["kb_id"] = kb_id
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="IDCA 个人知识库 RAG 评测")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", default="admin@idca.local")
    parser.add_argument("--password", default="Admin#12345")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="JSON 报告路径；同目录同名 .md 同时生成（默认 eval/knowledge/reports/knowledge-rag-latest.json）",
    )
    parser.add_argument("--label", default="knowledge-rag")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 题（0=全部）")
    parser.add_argument("--top-k", type=int, default=5, help="检索片段数（1–10）")
    parser.add_argument("--timeout", type=float, default=180.0, help="单题 HTTP 超时秒")
    parser.add_argument("--keep-kb", action="store_true", help="保留临时知识库（调试用）")
    args = parser.parse_args(argv)
    base_url = args.base_url.rstrip("/")
    if not 1 <= args.top_k <= 10:
        print("[错误] --top-k 必须在 1–10 之间", file=sys.stderr)
        return 2
    try:
        report = run(
            args.dataset,
            base_url,
            args.email,
            args.password,
            args.limit,
            args.top_k,
            args.timeout,
            args.label,
            args.keep_kb,
        )
    except Exception as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 2
    out = args.out or (DEFAULT_REPORT_DIR / "knowledge-rag-latest.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_out = out.with_suffix(".md")
    md_out.write_text(render_markdown(report), encoding="utf-8")
    summary = report["summary"]
    print(
        "RAG 评测完成："
        f"passed {summary['passed']}/{summary['total']} ({summary['pass_rate']:.1%}) · "
        f"answerable {summary['answerable_passed']}/{summary['answerable_total']} · "
        f"unanswerable {summary['unanswerable_passed']}/{summary['unanswerable_total']} · "
        f"probe {summary['probe_passed']}/{summary['probe_total']} · "
        f"retrieval {summary['retrieval_ok_count']}/{summary['total']} · "
        f"citation {summary['citation_integrity_count']}/{summary['total']} · "
        f"facts {summary['avg_fact_coverage']:.1%} · "
        f"forbidden {summary['forbidden_violations']} · "
        f"avg {summary['avg_latency_ms']}ms"
    )
    if report.get("cleanup", {}).get("error"):
        print(f"[警告] 评测知识库清理失败：{report['cleanup']['error']}", file=sys.stderr)
    print(f"报告：{out} / {md_out}")
    if not report["cleanup"]["deleted"] and not args.keep_kb:
        return 2
    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
