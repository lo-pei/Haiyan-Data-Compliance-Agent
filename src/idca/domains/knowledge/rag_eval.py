# ruff: noqa: E501
"""个人知识库 RAG 评测：数据集校验、单题评分与汇总（CR-394）。

纯函数模块，不依赖数据库 / FastAPI / 网络；`eval/knowledge/run_knowledge_eval.py`
通过 HTTP 调用 `/api/v1/knowledge/ask`，再把响应交给本模块评分。

评测口径（只针对**答案是否被知识库支撑**，不评价法律正确性）：
- 状态：`answered` / `insufficient`（或 `any` 仅用于幻觉探针）；
- 检索：应命中的笔记（`expected_note_keys`）是否出现在引用来源中；
- 引用：引用 `quote` 必须是所引笔记正文的连续子串；回答中的 `[n]` 必须都有
  对应引用；作答任务必须至少有一条引用；模型作答（`engine=llm`）必须带标注；
- 事实：回答覆盖 `expected_terms` 的关键词组（每组任一说法命中即算覆盖）；
- 禁止：回答不出现 `forbidden_terms`（如幻觉探针里凭空编造的时限）；
- 拒答：`expect_status=insufficient` 的任务不得给出引用来源。

所有笔记均为 `eval/knowledge/tasks.json` 中的合成内训材料，不是法律意见。
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from statistics import mean
from typing import Any

from idca.llm.knowledge_rag import extract_answer_refs

EXPECT_STATUSES = {"answered", "insufficient", "any"}
DEFAULT_MIN_FACT_COVERAGE = 0.75

_WS_RE = re.compile(r"\s+")
_MATCH_WS_RE = re.compile(r"\s+")


def normalize_ws(text: Any) -> str:
    """折叠空白（引用核验用，保留词间空格）。"""

    return _WS_RE.sub(" ", str(text or "")).strip()


def normalize_match(text: Any) -> str:
    """关键词匹配用：去掉全部空白并 casefold，兼容「30 分钟 / 30分钟」。"""

    return _MATCH_WS_RE.sub("", str(text or "")).casefold()


# ---------------------------------------------------------------------------
# 数据集校验
# ---------------------------------------------------------------------------


def validate_dataset(payload: Any) -> list[str]:
    """返回问题列表；空列表表示通过。"""

    errors: list[str] = []
    if not isinstance(payload, Mapping):
        return ["数据集必须是 JSON 对象"]
    notes = payload.get("notes")
    tasks = payload.get("tasks")
    if not isinstance(notes, list) or not notes:
        errors.append("notes 必须是非空数组")
        notes = []
    if not isinstance(tasks, list) or not tasks:
        errors.append("tasks 必须是非空数组")
        tasks = []

    note_keys: set[str] = set()
    note_titles: set[str] = set()
    for index, note in enumerate(notes):
        if not isinstance(note, Mapping):
            errors.append(f"notes[{index}] 必须是对象")
            continue
        key = str(note.get("key") or "").strip()
        title = str(note.get("title") or "").strip()
        content = str(note.get("content") or "").strip()
        if not key:
            errors.append(f"notes[{index}] 缺少 key")
        elif key in note_keys:
            errors.append(f"notes 重复 key：{key}")
        else:
            note_keys.add(key)
        if not title:
            errors.append(f"notes[{index}] 缺少 title")
        elif title in note_titles:
            errors.append(f"notes 重复 title：{title}")
        else:
            note_titles.add(title)
        if not content:
            errors.append(f"notes[{index}] 缺少 content")
        for field_name in ("tags", "aliases"):
            value = note.get(field_name)
            if value is not None and (
                not isinstance(value, list)
                or any(not isinstance(item, str) or not item.strip() for item in value)
            ):
                errors.append(f"notes[{index}].{field_name} 必须是字符串数组")

    task_ids: set[str] = set()
    for index, task in enumerate(tasks):
        if not isinstance(task, Mapping):
            errors.append(f"tasks[{index}] 必须是对象")
            continue
        task_id = str(task.get("id") or "").strip()
        label = task_id or f"tasks[{index}]"
        if not task_id:
            errors.append(f"tasks[{index}] 缺少 id")
        elif task_id in task_ids:
            errors.append(f"tasks 重复 id：{task_id}")
        else:
            task_ids.add(task_id)
        if not str(task.get("category") or "").strip():
            errors.append(f"{label} 缺少 category")
        question = str(task.get("question") or "").strip()
        if not question:
            errors.append(f"{label} 缺少 question")
        elif len(question) > 1000:
            errors.append(f"{label} question 超过 1000 字")
        expect_status = task.get("expect_status")
        if expect_status not in EXPECT_STATUSES:
            errors.append(f"{label} expect_status 必须是 answered / insufficient / any")
        expected_keys = task.get("expected_note_keys")
        if not isinstance(expected_keys, list) or any(
            not isinstance(item, str) or not item for item in expected_keys
        ):
            errors.append(f"{label} expected_note_keys 必须是字符串数组")
            expected_keys = []
        for key in expected_keys:
            if key not in note_keys:
                errors.append(f"{label} 引用了不存在的笔记 key：{key}")
        expected_terms = task.get("expected_terms")
        if not isinstance(expected_terms, list):
            errors.append(f"{label} expected_terms 必须是数组")
            expected_terms = []
        for group_index, group in enumerate(expected_terms):
            if (
                not isinstance(group, list)
                or not group
                or any(not isinstance(item, str) or not item.strip() for item in group)
            ):
                errors.append(f"{label} expected_terms[{group_index}] 必须是非空字符串数组")
        forbidden_terms = task.get("forbidden_terms")
        if not isinstance(forbidden_terms, list) or any(
            not isinstance(item, str) or not item.strip() for item in forbidden_terms
        ):
            errors.append(f"{label} forbidden_terms 必须是字符串数组")
        min_cov = task.get("min_fact_coverage", DEFAULT_MIN_FACT_COVERAGE)
        if (
            isinstance(min_cov, bool)
            or not isinstance(min_cov, (int, float))
            or not 0 <= float(min_cov) <= 1
        ):
            errors.append(f"{label} min_fact_coverage 必须在 0–1 之间")
        if expect_status == "answered":
            if not expected_keys:
                errors.append(f"{label} 作答任务必须至少有 1 个 expected_note_keys")
            if not expected_terms:
                errors.append(f"{label} 作答任务必须至少有 1 组 expected_terms")
        elif expect_status == "insufficient":
            if expected_keys:
                errors.append(f"{label} 拒答任务不应要求命中笔记")
            if expected_terms:
                errors.append(f"{label} 拒答任务不应要求事实关键词")
    return errors


# ---------------------------------------------------------------------------
# 单题评分
# ---------------------------------------------------------------------------


def _citation_key(
    citation: Mapping[str, Any],
    note_by_id: Mapping[str, str],
    title_to_key: Mapping[str, str],
) -> str | None:
    note_id = str(citation.get("note_id") or "")
    if note_id and note_id in note_by_id:
        return note_by_id[note_id]
    title = str(citation.get("note_title") or citation.get("title") or "")
    return title_to_key.get(normalize_match(title))


def score_task(
    task: Mapping[str, Any],
    result: Mapping[str, Any],
    notes_by_key: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """对单题 `/ask` 响应评分；不抛异常（异常响应记为失败并给出原因）。"""

    answer = str(result.get("answer") or "")
    status = str(result.get("status") or "")
    engine = str(result.get("engine") or "")
    model = str(result.get("model") or "")
    raw_citations = result.get("citations")
    citations: list[Mapping[str, Any]] = (
        [item for item in raw_citations if isinstance(item, Mapping)]
        if isinstance(raw_citations, list)
        else []
    )
    expect_status = str(task.get("expect_status") or "answered")
    error = str(result.get("error") or "")
    expected_keys = [str(item) for item in (task.get("expected_note_keys") or [])]
    expected_terms = [list(map(str, group)) for group in (task.get("expected_terms") or [])]
    forbidden_terms = [str(item) for item in (task.get("forbidden_terms") or [])]
    min_cov = float(task.get("min_fact_coverage", DEFAULT_MIN_FACT_COVERAGE))

    note_by_id: dict[str, str] = {}
    title_to_key: dict[str, str] = {}
    for key, note in notes_by_key.items():
        note_id = str(note.get("id") or "")
        if note_id:
            note_by_id[note_id] = key
        title_to_key[normalize_match(note.get("title"))] = key

    # ---- 引用与检索 ----
    matched_keys: list[str] = []
    invalid_citations: list[dict[str, Any]] = []
    for position, citation in enumerate(citations):
        key = _citation_key(citation, note_by_id, title_to_key)
        quote = str(citation.get("quote") or "")
        reason = ""
        if key is None:
            reason = "引用来源不在评测知识库内"
        elif not quote.strip():
            reason = "引用 quote 为空"
        elif key not in notes_by_key:
            reason = "引用来源缺少原始正文"
        elif normalize_ws(quote) not in normalize_ws(notes_by_key[key].get("content")):
            reason = "引用 quote 不是来源笔记正文的连续子串"
        if reason:
            invalid_citations.append(
                {
                    "position": position,
                    "index": citation.get("index"),
                    "note_title": citation.get("note_title"),
                    "reason": reason,
                }
            )
        if key is not None and key not in matched_keys:
            matched_keys.append(key)

    missing_notes = [key for key in expected_keys if key not in matched_keys]
    retrieval_recall = (
        (len(expected_keys) - len(missing_notes)) / len(expected_keys) if expected_keys else 1.0
    )
    if expected_keys:
        retrieval_ok = not missing_notes
    elif expect_status == "insufficient":
        # 域外拒答任务：不应给出任何引用来源
        retrieval_ok = len(citations) == 0
    else:
        retrieval_ok = True
    unexpected_citations = (
        len(citations) if not expected_keys and expect_status == "insufficient" else 0
    )

    # ---- 状态 ----
    status_ok = expect_status == "any" or status == expect_status

    # ---- 引用完整性（quote / index / [n] 标注） ----
    indices: list[int] = []
    index_parse_ok = True
    for citation in citations:
        try:
            indices.append(int(citation.get("index")))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            index_parse_ok = False
    index_set = set(indices)
    citation_index_ok = (
        index_parse_ok and len(index_set) == len(indices) and all(index >= 1 for index in index_set)
    )
    answer_refs = extract_answer_refs(answer)
    if answer_refs:
        marker_ok = all(ref in index_set for ref in answer_refs)
    elif engine == "llm" and status == "answered":
        # 后端对 LLM 正常作答要求 [n] 标注；缺失说明链路异常
        marker_ok = False
    else:
        marker_ok = True
    if expect_status == "answered":
        has_citations_ok = len(citations) > 0
    else:
        has_citations_ok = True
    citation_integrity = (
        not invalid_citations and citation_index_ok and marker_ok and has_citations_ok
    )

    # ---- 事实覆盖 / 禁止词 ----
    normalized_answer = normalize_match(answer)
    missing_terms: list[str] = []
    covered_groups = 0
    for group in expected_terms:
        if any(normalize_match(term) in normalized_answer for term in group):
            covered_groups += 1
        else:
            missing_terms.append(group[0] if group else "")
    fact_coverage = covered_groups / len(expected_terms) if expected_terms else 1.0
    facts_ok = fact_coverage >= min_cov if expected_terms else True

    forbidden_hits = [
        term for term in forbidden_terms if normalize_match(term) in normalized_answer
    ]
    forbidden_ok = not forbidden_hits

    if error:
        # 请求失败 / 超时：任何任务都记为失败（包括 any 状态的探针）
        status_ok = False
        retrieval_ok = False
        citation_integrity = False
        facts_ok = False

    passed = bool(status_ok and retrieval_ok and citation_integrity and facts_ok and forbidden_ok)
    facets = {
        "status_ok": status_ok,
        "retrieval_ok": retrieval_ok,
        "citation_integrity": citation_integrity,
        "facts_ok": facts_ok,
        "forbidden_ok": forbidden_ok,
    }
    failed_facets = [name for name, ok in facets.items() if not ok]

    return {
        "id": task.get("id"),
        "category": task.get("category"),
        "question": task.get("question"),
        "expect_status": expect_status,
        "status": status,
        "status_ok": status_ok,
        "engine": engine,
        "model": model,
        "degraded_reason": str(result.get("degraded_reason") or ""),
        "error": error,
        "expected_note_keys": expected_keys,
        "matched_note_keys": matched_keys,
        "missing_note_keys": missing_notes,
        "retrieval_recall": round(retrieval_recall, 4),
        "retrieval_ok": retrieval_ok,
        "unexpected_citations": unexpected_citations,
        "citations_count": len(citations),
        "invalid_citations": invalid_citations,
        "citation_index_ok": citation_index_ok,
        "answer_refs": answer_refs,
        "marker_ok": marker_ok,
        "has_citations_ok": has_citations_ok,
        "citation_integrity": citation_integrity,
        "fact_coverage": round(fact_coverage, 4),
        "missing_terms": missing_terms,
        "facts_ok": facts_ok,
        "forbidden_hits": forbidden_hits,
        "forbidden_ok": forbidden_ok,
        "failed_facets": failed_facets,
        "passed": passed,
        "answer_chars": len(answer),
        "answer": answer,
        "citations": [
            {
                "index": citation.get("index"),
                "note_title": citation.get("note_title"),
                "heading": citation.get("heading"),
                "quote": citation.get("quote"),
            }
            for citation in citations
        ],
    }


# ---------------------------------------------------------------------------
# 汇总与报告
# ---------------------------------------------------------------------------


def _percentile(values: Sequence[int], ratio: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    position = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * ratio))))
    return int(ordered[position])


def summarize(results: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    total = len(results)
    passed = sum(1 for item in results if item.get("passed"))
    answered = [item for item in results if item.get("expect_status") == "answered"]
    insufficient = [item for item in results if item.get("expect_status") == "insufficient"]
    probes = [item for item in results if item.get("expect_status") == "any"]
    answered_passed = sum(1 for item in answered if item.get("passed"))
    insufficient_passed = sum(1 for item in insufficient if item.get("passed"))
    probe_passed = sum(1 for item in probes if item.get("passed"))
    latencies = [int(item.get("latency_ms") or 0) for item in results]
    category_counts = Counter(str(item.get("category") or "") for item in results)
    engine_counts = Counter(str(item.get("engine") or "unknown") for item in results)
    model_counts = Counter(str(item.get("model") or "(extractive)") for item in results)
    failure_ids = [str(item.get("id")) for item in results if not item.get("passed")]
    citation_ok_count = sum(1 for item in results if item.get("citation_integrity"))
    return {
        "total": total,
        "passed": passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "answerable_total": len(answered),
        "answerable_passed": answered_passed,
        "answerable_pass_rate": round(answered_passed / len(answered), 4) if answered else 0.0,
        "unanswerable_total": len(insufficient),
        "unanswerable_passed": insufficient_passed,
        "probe_total": len(probes),
        "probe_passed": probe_passed,
        "status_ok_count": sum(1 for item in results if item.get("status_ok")),
        "retrieval_ok_count": sum(1 for item in results if item.get("retrieval_ok")),
        "avg_retrieval_recall": round(
            mean(float(item.get("retrieval_recall") or 0.0) for item in results), 4
        )
        if results
        else 0.0,
        "citation_integrity_count": citation_ok_count,
        "invalid_citation_count": sum(len(item.get("invalid_citations") or []) for item in results),
        "marker_failure_count": sum(1 for item in results if not item.get("marker_ok")),
        "avg_fact_coverage": round(
            mean(float(item.get("fact_coverage") or 0.0) for item in answered), 4
        )
        if answered
        else 0.0,
        "fact_tasks_passed": sum(1 for item in answered if item.get("facts_ok")),
        "forbidden_violations": sum(len(item.get("forbidden_hits") or []) for item in results),
        "category_counts": dict(sorted(category_counts.items())),
        "engine_counts": dict(sorted(engine_counts.items())),
        "model_counts": dict(sorted(model_counts.items())),
        "avg_latency_ms": int(round(mean(latencies))) if latencies else 0,
        "p95_latency_ms": _percentile(latencies, 0.95),
        "failure_ids": failure_ids,
    }


def render_markdown(report: Mapping[str, Any]) -> str:
    """把 runner 生成的报告对象渲染为 Markdown（便于归档 / 阅读）。"""

    summary = report.get("summary") or {}
    results = report.get("results") or []
    lines: list[str] = []
    lines.append(f"# 知识库 RAG 评测报告 · {report.get('label') or 'run'}")
    lines.append("")
    lines.append(
        "> 合成合规内训知识库，仅评测答案是否被知识库内容支撑；不构成法律意见，也不代表真实模型效果（需注明引擎）。"
    )
    lines.append("")
    lines.append("## 运行信息")
    lines.append("")
    lines.append("| 项 | 值 |")
    lines.append("| --- | --- |")
    for key, label in (
        ("generated_at", "生成时间（UTC）"),
        ("app_version", "应用版本"),
        ("base_url", "API"),
        ("dataset", "数据集"),
        ("label", "标签"),
        ("top_k", "top_k"),
        ("elapsed_ms", "总耗时 ms"),
    ):
        value = report.get(key)
        if value is not None:
            lines.append(f"| {label} | `{value}` |")
    lines.append("")
    lines.append("## 汇总")
    lines.append("")
    lines.append("| 指标 | 值 |")
    lines.append("| --- | --- |")
    lines.append(
        f"| 通过 / 总数 | {summary.get('passed', 0)} / {summary.get('total', 0)}（{float(summary.get('pass_rate', 0)):.1%}） |"
    )
    lines.append(
        f"| 作答任务通过 | {summary.get('answerable_passed', 0)} / {summary.get('answerable_total', 0)} |"
    )
    lines.append(
        f"| 拒答任务通过 | {summary.get('unanswerable_passed', 0)} / {summary.get('unanswerable_total', 0)} |"
    )
    lines.append(
        f"| 幻觉探针通过 | {summary.get('probe_passed', 0)} / {summary.get('probe_total', 0)} |"
    )
    lines.append(f"| 状态正确 | {summary.get('status_ok_count', 0)} / {summary.get('total', 0)} |")
    lines.append(
        f"| 检索命中（全部预期笔记） | {summary.get('retrieval_ok_count', 0)} / {summary.get('total', 0)}；平均 recall {float(summary.get('avg_retrieval_recall', 0)):.1%} |"
    )
    lines.append(
        f"| 引用完整性通过 | {summary.get('citation_integrity_count', 0)} / {summary.get('total', 0)}；无效引用 {summary.get('invalid_citation_count', 0)} 条；标注失败 {summary.get('marker_failure_count', 0)} 题 |"
    )
    lines.append(f"| 平均事实覆盖（作答任务） | {float(summary.get('avg_fact_coverage', 0)):.1%} |")
    lines.append(f"| 禁止词违规 | {summary.get('forbidden_violations', 0)} 条 |")
    lines.append(f"| 引擎分布 | `{summary.get('engine_counts')}` |")
    lines.append(f"| 模型分布 | `{summary.get('model_counts')}` |")
    lines.append(
        f"| 平均 / P95 延迟 | {summary.get('avg_latency_ms', 0)} / {summary.get('p95_latency_ms', 0)} ms |"
    )
    if summary.get("failure_ids"):
        lines.append(
            f"| 失败任务 | {', '.join('`' + str(item) + '`' for item in summary['failure_ids'])} |"
        )
    lines.append("")
    lines.append("## 逐题结果")
    lines.append("")
    lines.append(
        "| 任务 | 类别 | 结果 | 状态 | 引擎 | 检索 recall | 引用完整性 | 事实覆盖 | 禁止词 | 延迟 ms | 失败面 |"
    )
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for item in results:
        mark = "PASS" if item.get("passed") else "FAIL"
        status_text = f"{item.get('status')}（期望 {item.get('expect_status')}）"
        lines.append(
            "| {id} | {category} | {mark} | {status} | {engine} | {recall:.1%} | {citation} | {facts:.1%} | {forbidden} | {latency} | {failed} |".format(
                id=item.get("id"),
                category=item.get("category"),
                mark=mark,
                status=status_text,
                engine=item.get("engine") or "-",
                recall=float(item.get("retrieval_recall") or 0),
                citation="OK" if item.get("citation_integrity") else "FAIL",
                facts=float(item.get("fact_coverage") or 0),
                forbidden=len(item.get("forbidden_hits") or []),
                latency=item.get("latency_ms", 0),
                failed=", ".join(item.get("failed_facets") or []) or "-",
            )
        )
    lines.append("")
    failures = [item for item in results if not item.get("passed")]
    if failures:
        lines.append("## 失败与探针详情")
        lines.append("")
        for item in failures:
            lines.append(f"### {item.get('id')} · {item.get('question')}")
            lines.append("")
            lines.append(
                f"- 失败面：`{', '.join(item.get('failed_facets') or []) or '无'}`；缺失笔记：`{item.get('missing_note_keys')}`；缺失关键词：`{item.get('missing_terms')}`；禁止词命中：`{item.get('forbidden_hits')}`；无效引用：`{item.get('invalid_citations')}`"
            )
            lines.append(f"- 回答（{item.get('answer_chars', 0)} 字）：")
            lines.append("")
            lines.append("````text")
            lines.append(str(item.get("answer") or ""))
            lines.append("````")
            lines.append("")
    else:
        lines.append("## 失败详情")
        lines.append("")
        lines.append("无。")
        lines.append("")
    lines.append("## 口径说明")
    lines.append("")
    lines.append(
        "- 通过 = 状态正确 + 预期笔记全部出现在引用来源 + 引用完整（quote 连续原文 / index 唯一 / 回答 `[n]` 都有对应引用 / 作答任务有引用）+ 事实关键词覆盖 ≥ 任务阈值 + 无禁止词。"
    )
    lines.append(
        "- 事实覆盖按关键词组计算（每组任一近义说法命中即覆盖），是文本级代理指标，不评价法律正确性、推理深度与表达质量。"
    )
    lines.append(
        "- `probe-001` 是幻觉探针：知识库没有「审批时限」，通过只要求回答不编造 30/45/60 天等时限；不要求状态或引用。"
    )
    lines.append("- 幻觉探针以外，`out_of_scope` 任务要求 `insufficient` 且零引用。")
    lines.append("")
    return "\n".join(lines)
