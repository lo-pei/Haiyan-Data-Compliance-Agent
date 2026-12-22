#!/usr/bin/env python3
"""IDCA 对话助手 Agent 轨迹评测（CR-380）。

用法（需先启动后端并有一个可用账号）：
    uv run python eval/agent/run_agent_eval.py --email admin@idca.local --password 'Admin#12345'
    uv run python eval/agent/run_agent_eval.py --out eval/agent/reports/agent.json

读取 `eval/agent/tasks.json`，逐条通过 HTTP SSE `POST /api/v1/assistant/runs`
发送（每条一个新 session），提取 tool_use 事件与 result，按
`idca.domains.assistant.trajectory_eval.score_task` 评分，输出 JSON 报告与摘要。

指标：任务成功率 / 意图正确率 / 工具选择正确率 / 文本证据命中率 / 错误数 /
禁止工具违规数 / 引擎分布（local/llm）/ 总 tokens / 平均耗时。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx

from idca import __version__
from idca.domains.assistant.trajectory_eval import (
    score_task,
    summarize,
    validate_tasks,
)

ROOT = Path(__file__).resolve().parent
DEFAULT_DATASET = ROOT / "tasks.json"
DEFAULT_REPORT_DIR = ROOT / "reports"


def login(client: httpx.Client, base_url: str, email: str, password: str) -> str:
    response = client.post(
        f"{base_url}/api/v1/auth/login", json={"email": email, "password": password}
    )
    if response.status_code != 200:
        raise RuntimeError(f"登录失败：HTTP {response.status_code} {response.text[:200]}")
    data = response.json()["data"]
    return data["access_token"]


def stream_assistant_run(
    client: httpx.Client,
    base_url: str,
    headers: dict[str, str],
    prompt: str,
    session_id: str,
    timeout: float,
) -> list[dict]:
    events: list[dict] = []
    data_lines: list[str] = []
    with client.stream(
        "POST",
        f"{base_url}/api/v1/assistant/runs",
        json={"text": prompt, "session_id": session_id},
        headers=headers,
        timeout=timeout,
    ) as response:
        if response.status_code != 200:
            body = response.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"HTTP {response.status_code}: {body}")
        for line in response.iter_lines():
            line = line.rstrip("\r")
            if not line:
                if data_lines:
                    events.append(json.loads("\n".join(data_lines)))
                    data_lines = []
                continue
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if data_lines:
            events.append(json.loads("\n".join(data_lines)))
    return events


def run(
    dataset_path: Path,
    base_url: str,
    email: str,
    password: str,
    limit: int,
    timeout: float,
) -> dict:
    raw = json.loads(dataset_path.read_text(encoding="utf-8"))
    tasks = raw["tasks"] if isinstance(raw, dict) else raw
    errors = validate_tasks(tasks)
    if errors:
        raise ValueError("评测集校验失败：" + "；".join(errors[:10]))
    tasks = tasks[:limit] if limit > 0 else tasks
    run_stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    results: list[dict] = []
    started = time.perf_counter()
    with httpx.Client(follow_redirects=True) as client:
        token = login(client, base_url, email, password)
        headers = {"Authorization": f"Bearer {token}", "Accept": "text/event-stream"}
        for task in tasks:
            session_id = f"eval-{run_stamp}-{task['id']}"[:64]
            task_started = time.perf_counter()
            try:
                events = stream_assistant_run(
                    client,
                    base_url,
                    headers,
                    str(task.get("prompt") or ""),
                    session_id,
                    timeout,
                )
            except Exception as exc:  # 单条失败不终止整轮
                events = [
                    {
                        "type": "result",
                        "subtype": "eval_error",
                        "is_error": True,
                        "errors": [str(exc)[:300]],
                        "reply": None,
                    }
                ]
            scored = score_task(task, events)
            scored["wall_ms"] = int((time.perf_counter() - task_started) * 1000)
            results.append(scored)
            status = "PASS" if scored["success"] else "FAIL"
            print(
                f"[{status}] {task['id']} ({task.get('category', '')}) "
                f"intent={scored.get('actual_intent') or '-'} "
                f"tools={','.join(scored.get('actual_tools') or []) or '-'} "
                f"{scored.get('duration_ms', 0)}ms"
            )
    summary = summarize(results)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "app_version": __version__,
        "base_url": base_url,
        "dataset": str(dataset_path),
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "summary": summary,
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="IDCA 对话助手 Agent 轨迹评测")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", default="admin@idca.local")
    parser.add_argument("--password", default="Admin#12345")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条（0=全部）")
    parser.add_argument("--timeout", type=float, default=180.0, help="单条 SSE 超时秒")
    args = parser.parse_args(argv)
    base_url = args.base_url.rstrip("/")
    try:
        report = run(
            args.dataset, base_url, args.email, args.password, args.limit, args.timeout
        )
    except Exception as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 2
    out = args.out or (DEFAULT_REPORT_DIR / "agent-eval-latest.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    summary = report["summary"]
    print(
        "Agent 评测完成："
        f"passed {summary['passed']}/{summary['total']} ({summary['pass_rate']:.1%}) · "
        f"intent {summary['intent_accuracy']:.1%} · tool {summary['tool_accuracy']:.1%} · "
        f"text {summary['text_accuracy']:.1%} · errors {summary['error_count']} · "
        f"forbidden {summary['forbidden_violations']} · tokens {summary['total_tokens']} · "
        f"avg {summary['avg_duration_ms']}ms"
    )
    print(f"报告：{out}")
    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
