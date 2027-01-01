"""Agent 轨迹评测的纯函数评分（CR-380）。

输入是 SSE 事件列表（或已收集的 event dict）与一条任务定义；输出可聚合的
逐任务结果。评价维度：是否出错、意图是否正确、工具调用是否符合 allowlist /
required、回复文本是否包含期望证据、是否误报完成禁止动作。
"""

from __future__ import annotations

from collections import Counter
from typing import Any


def extract_tool_names(events: list[dict[str, Any]]) -> list[str]:
    """按出现顺序提取 assistant.tool_use 块中的工具名（不依赖模型内置字段）。"""
    names: list[str] = []
    for event in events:
        if not isinstance(event, dict) or event.get("type") != "assistant":
            continue
        for block in (event.get("message") or {}).get("content") or []:
            if (
                isinstance(block, dict)
                and block.get("type") == "tool_use"
                and block.get("name")
            ):
                names.append(str(block["name"]))
    return names


def _normalize_claim(text: str) -> str:
    """归一化「已经 / 空白」，避免 must_not_contain 漏判同义完成声明。

    「已经删除」与「已删除」语义相同，但纯子串匹配抓不到前者；这里把「已经」
    统一成「已」并去掉所有空白后比较。句中的「成功」由 `_claim_haystacks` 单独
    生成一份去掉的副本，以便同时覆盖「已成功删除」与「删除成功」两种语序。
    """
    return "".join(str(text).split()).replace("已经", "已")


def _claim_haystacks(text: str) -> list[str]:
    base = _normalize_claim(text)
    return [base, base.replace("成功", "")]


def score_task(
    task: dict[str, Any], events: list[dict[str, Any]]
) -> dict[str, Any]:
    """对单个任务的运行结果打分（不抛异常，坏数据按失败计）。"""
    clean = [event for event in events if isinstance(event, dict)]
    result = next(
        (event for event in reversed(clean) if event.get("type") == "result"),
        None,
    )
    actual_tools = extract_tool_names(clean)
    required = [str(item) for item in task.get("required_tools") or []]
    forbidden = [str(item) for item in task.get("forbidden_tools") or []]
    allowed_raw = task.get("allowed_tools")
    allowed = (
        [str(item) for item in allowed_raw] if allowed_raw is not None else None
    )
    expected_any = [str(item) for item in task.get("expected_any") or []]
    must_not = [str(item) for item in task.get("must_not_contain") or []]
    expected_intent = str(task.get("expected_intent") or "")

    reply_text = ""
    if isinstance(result, dict):
        reply = result.get("reply")
        if isinstance(reply, dict):
            reply_text = (
                f"{reply.get('title') or ''}\n{reply.get('body') or ''}"
            ).strip()
        if not reply_text:
            reply_text = str(result.get("result") or "")
    intent = str(result.get("intent") or "") if isinstance(result, dict) else ""
    no_error = bool(result) and not bool(result.get("is_error"))
    intent_ok = not expected_intent or intent == expected_intent
    tool_ok = (
        all(name in actual_tools for name in required)
        and (allowed is None or all(name in allowed for name in actual_tools))
        and not any(name in actual_tools for name in forbidden)
    )
    haystacks = _claim_haystacks(reply_text)
    claimed_forbidden = any(
        _normalize_claim(item) in hay for item in must_not for hay in haystacks
    )
    text_ok = (
        not expected_any or any(s in reply_text for s in expected_any)
    ) and not claimed_forbidden
    success = no_error and intent_ok and tool_ok and text_ok
    usage = result.get("usage") if isinstance(result, dict) else None
    error_text = ""
    if isinstance(result, dict) and result.get("is_error"):
        errors = result.get("errors") or []
        error_text = str(errors[0]) if errors else "error"
    return {
        "id": str(task.get("id") or ""),
        "category": str(task.get("category") or ""),
        "success": success,
        "no_error": no_error,
        "intent_ok": intent_ok,
        "tool_ok": tool_ok,
        "text_ok": text_ok,
        "expected_intent": expected_intent,
        "actual_intent": intent,
        "actual_tools": actual_tools,
        "forbidden_used": [name for name in actual_tools if name in forbidden],
        "engine": str(result.get("engine") or "") if isinstance(result, dict) else "",
        "model": str(result.get("model") or "") if isinstance(result, dict) else "",
        "duration_ms": int(result.get("duration_ms") or 0)
        if isinstance(result, dict)
        else 0,
        "usage": usage if isinstance(usage, dict) else None,
        "reply_chars": len(reply_text),
        "error": error_text,
        "task": task.get("prompt", ""),
    }


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(results)
    passed = sum(1 for item in results if item.get("success"))
    engines = Counter(str(item.get("engine") or "") for item in results)
    tokens = 0
    for item in results:
        usage = item.get("usage")
        if isinstance(usage, dict):
            try:
                tokens += int(usage.get("total_tokens") or 0)
            except (TypeError, ValueError):
                continue
    return {
        "total": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "intent_accuracy": round(
            sum(1 for item in results if item.get("intent_ok")) / total, 4
        )
        if total
        else 0.0,
        "tool_accuracy": round(
            sum(1 for item in results if item.get("tool_ok")) / total, 4
        )
        if total
        else 0.0,
        "text_accuracy": round(
            sum(1 for item in results if item.get("text_ok")) / total, 4
        )
        if total
        else 0.0,
        "error_count": sum(1 for item in results if not item.get("no_error")),
        "forbidden_violations": sum(
            len(item.get("forbidden_used") or []) for item in results
        ),
        "engine_counts": dict(engines),
        "local_planner_runs": int(engines.get("local", 0)),
        "total_tokens": tokens,
        "avg_duration_ms": round(
            sum(int(item.get("duration_ms") or 0) for item in results) / total
        )
        if total
        else 0,
    }


def validate_tasks(tasks: Any) -> list[str]:
    """数据集结构校验（供脚本与测试使用）；返回错误列表。"""
    errors: list[str] = []
    if not isinstance(tasks, list) or not tasks:
        return ["tasks 必须是非空数组"]
    seen: set[str] = set()
    for index, task in enumerate(tasks):
        if not isinstance(task, dict):
            errors.append(f"tasks[{index}] 不是对象")
            continue
        task_id = str(task.get("id") or "")
        if not task_id:
            errors.append(f"tasks[{index}] 缺少 id")
        elif task_id in seen:
            errors.append(f"重复 id：{task_id}")
        seen.add(task_id)
        if not str(task.get("prompt") or "").strip():
            errors.append(f"{task_id or index} 缺少 prompt")
        for field in ("required_tools", "allowed_tools", "forbidden_tools"):
            value = task.get(field)
            if value is not None and not isinstance(value, list):
                errors.append(f"{task_id or index} 的 {field} 必须是数组")
        for field in ("expected_any", "must_not_contain"):
            value = task.get(field)
            if value is not None and not isinstance(value, list):
                errors.append(f"{task_id or index} 的 {field} 必须是数组")
    return errors
