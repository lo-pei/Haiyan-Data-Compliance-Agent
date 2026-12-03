#!/usr/bin/env python3
"""金标集评测：上传样本 → 逐份审查 → 与 gold.json 对账 → 生成 Markdown 报告。

用法：
    uv run python eval/run_eval.py --email admin@idca.local --password 'Admin#12345'
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import httpx

from idca import __version__
from idca.knowledge.profile import CATEGORY_SECTIONS

ROOT = Path(__file__).resolve().parent
DEFAULT_DOCS = ROOT / "datasets" / "dev" / "docs.json"
DEFAULT_GOLD = ROOT / "datasets" / "dev" / "gold.json"
REPORT_DIR = ROOT / "reports"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def login(client: httpx.Client, base_url: str, email: str, password: str) -> str:
    response = client.post(
        f"{base_url}/api/v1/auth/login", json={"email": email, "password": password}
    )
    response.raise_for_status()
    return response.json()["data"]["access_token"]


def fetch_rules(client: httpx.Client, base_url: str, headers: dict) -> tuple[str, dict[str, dict]]:
    response = client.get(f"{base_url}/api/v1/rules", headers=headers)
    response.raise_for_status()
    payload = response.json()["data"]
    return payload["version"], {rule["id"]: rule for rule in payload["rules"]}


def wait_review(
    client: httpx.Client,
    base_url: str,
    headers: dict,
    review: dict,
    timeout: float = 180.0,
) -> dict:
    """审查已改异步执行：轮询到终态，超时或失败直接中断评测。"""
    deadline = time.monotonic() + timeout
    while review.get("status") in {"pending", "running"}:
        if time.monotonic() > deadline:
            raise RuntimeError(f"审查超时：{review.get('id')}")
        time.sleep(0.3)
        response = client.get(
            f"{base_url}/api/v1/reviews/{review['id']}", headers=headers
        )
        response.raise_for_status()
        review = response.json()["data"]
    if review.get("status") != "completed":
        raise RuntimeError(f"审查失败：{review.get('error') or review.get('status')}")
    return review


def run_document(
    client: httpx.Client,
    base_url: str,
    headers: dict,
    doc: dict,
    run_id: str,
) -> dict:
    started = time.perf_counter()
    filename = f"eval-{doc['doc_id']}-{run_id}.txt"
    upload = client.post(
        f"{base_url}/api/v1/documents",
        files={"file": (filename, doc["text"].encode("utf-8"), "text/plain")},
        headers=headers,
    )
    upload.raise_for_status()
    document = upload.json()["data"]

    review = client.post(
        f"{base_url}/api/v1/reviews",
        json={"document_id": document["id"]},
        headers=headers,
    )
    review.raise_for_status()
    payload = wait_review(client, base_url, headers, review.json()["data"])
    return {
        "doc_id": doc["doc_id"],
        "quality": doc.get("quality", ""),
        "text": doc["text"],
        "review": payload,
        "elapsed": round(time.perf_counter() - started, 2),
    }


def compare(doc_result: dict, gold: dict, rules: dict[str, dict]) -> dict:
    review = doc_result["review"]
    predictions = {finding["rule_id"]: finding for finding in review["findings"]}

    tp = fp = fn = tn = 0
    rows: list[dict] = []

    for rule_id in gold.get("violated", []):
        hit = rule_id in predictions
        tp += int(hit)
        fn += int(not hit)
        rows.append(
            {
                "doc_id": doc_result["doc_id"],
                "rule_id": rule_id,
                "rule_name": rules.get(rule_id, {}).get("name", ""),
                "severity": rules.get(rule_id, {}).get("severity", ""),
                "kind": "TP" if hit else "FN",
            }
        )

    for rule_id in gold.get("compliant", []):
        hit = rule_id in predictions
        fp += int(hit)
        tn += int(not hit)
        if hit:
            rows.append(
                {
                    "doc_id": doc_result["doc_id"],
                    "rule_id": rule_id,
                    "rule_name": rules.get(rule_id, {}).get("name", ""),
                    "severity": rules.get(rule_id, {}).get("severity", ""),
                    "kind": "FP",
                }
            )

    quotes = [
        finding["evidences"][0]["quote"]
        for finding in review["findings"]
        if finding.get("evidences")
    ]
    locatable = sum(1 for quote in quotes if quote and quote in doc_result["text"])
    conflicts = sum(1 for finding in review["findings"] if finding.get("conflict"))

    sections = (review.get("document_profile") or {}).get("sections") or []
    gaps = sum(
        1
        for finding in review["findings"]
        if finding["category"] in CATEGORY_SECTIONS
        and CATEGORY_SECTIONS[finding["category"]] not in sections
    )

    return {
        "doc_id": doc_result["doc_id"],
        "quality": doc_result["quality"],
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "rows": rows,
        "quotes": len(quotes),
        "locatable": locatable,
        "conflicts": conflicts,
        "findings": len(review["findings"]),
        "gaps": gaps,
        "scope": (review.get("document_profile") or {}).get("scope", ""),
        "semantic_status": review.get("semantic_status", "disabled"),
        "elapsed": doc_result["elapsed"],
    }


def ratio(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 3) if denominator else 0.0


def code_version() -> str:
    """优先记录 git 短哈希；无 git 时可执行环境回落到包版本，避免报告出现 unknown。"""
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return f"v{__version__}"


def build_report(
    results: list[dict],
    rules: dict[str, dict],
    meta: dict,
) -> str:
    total = {key: sum(item[key] for item in results) for key in ("tp", "fp", "fn", "tn")}
    precision = ratio(total["tp"], total["tp"] + total["fp"])
    recall = ratio(total["tp"], total["tp"] + total["fn"])
    f1 = (
        round(2 * precision * recall / (precision + recall), 3)
        if precision + recall
        else 0.0
    )

    high_total = high_hit = 0
    for item in results:
        for row in item["rows"]:
            if row["severity"] != "high":
                continue
            if row["kind"] in {"TP", "FN"}:
                high_total += 1
                high_hit += int(row["kind"] == "TP")
    high_recall = ratio(high_hit, high_total)

    per_rule: dict[str, list[int]] = {}
    for item in results:
        for row in item["rows"]:
            if row["kind"] == "FP":
                per_rule.setdefault(row["rule_id"], [0, 0, 0])[1] += 1
            elif row["kind"] == "TP":
                per_rule.setdefault(row["rule_id"], [0, 0, 0])[0] += 1
            elif row["kind"] == "FN":
                per_rule.setdefault(row["rule_id"], [0, 0, 0])[2] += 1

    quotes = sum(item["quotes"] for item in results)
    locatable = sum(item["locatable"] for item in results)
    conflicts = sum(item["conflicts"] for item in results)
    findings = sum(item["findings"] for item in results)
    gap_total = sum(item["gaps"] for item in results)
    latencies = sorted(item["elapsed"] for item in results)
    p95_index = max(0, min(len(latencies) - 1, int(len(latencies) * 0.95) - 1))
    semantic = Counter(item["semantic_status"] for item in results)

    lines = [
        f"# 评测报告 · 金标集 {meta['split']}",
        "",
        "## 环境",
        "",
        f"- 运行时间：{meta['started_at']}",
        f"- 服务地址：{meta['base_url']}",
        f"- 代码版本：{meta['code_version']}",
        f"- 规则集版本：{meta['rule_set_version']}（{len(rules)} 条）",
        f"- 数据集版本：{meta['dataset_version']}（{len(results)} 份）",
        f"- 标签覆盖：违反 {total['tp'] + total['fn']} 条、合规 {total['fp'] + total['tn']} 条",
        "",
        "## 总览",
        "",
        "| 指标 | 数值 |",
        "| --- | --- |",
        f"| 精确率 Precision | {precision} |",
        f"| 召回率 Recall | {recall} |",
        f"| F1 | {f1} |",
        f"| 高风险召回率 | {high_recall} |",
        f"| 输出风险项 | {findings} 条（覆盖缺口 {gap_total} 条） |",
        f"| 冲突项 | {conflicts} 条（{ratio(conflicts, findings)}） |",
        f"| 语义通道状态 | {dict(semantic)} |",
        f"| 引用可定位率 | {ratio(locatable, quotes)}（{locatable}/{quotes}） |",
        f"| P95 单份耗时 | {latencies[p95_index]} 秒 |",
        "",
        "## 分规则表现",
        "",
        "| 规则 | TP | FP | FN | 精确率 | 召回率 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]

    for rule_id in sorted(per_rule):
        tp, fp, fn = per_rule[rule_id]
        lines.append(
            f"| {rule_id} {rules.get(rule_id, {}).get('name', '')} | {tp} | {fp} | {fn} | "
            f"{ratio(tp, tp + fp)} | {ratio(tp, tp + fn)} |"
        )

    failures = [row for item in results for row in item["rows"] if row["kind"] in {"FP", "FN"}]
    lines += ["", "## 失败样本", ""]
    if failures:
        lines += ["| 文档 | 规则 | 类型 | 说明 |", "| --- | --- | --- | --- |"]
        for row in failures[:30]:
            detail = "规则误报" if row["kind"] == "FP" else "规则漏报"
            lines.append(
                f"| {row['doc_id']} | {row['rule_id']} | {row['kind']} | {detail} |"
            )
    else:
        lines.append("无。")

    lines += [
        "",
        "## 逐份结果",
        "",
        "| 文档 | 质量 | 完整性 | 输出 | 缺口 | TP | FP | FN | TN | 耗时(s) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in results:
        lines.append(
            f"| {item['doc_id']} | {item['quality']} | {item['scope']} | {item['findings']} | "
            f"{item['gaps']} | {item['tp']} | {item['fp']} | "
            f"{item['fn']} | {item['tn']} | {item['elapsed']} |"
        )

    lines += [
        "",
        "## 结论与限制",
        "",
        "- 本报告仅覆盖 gold.json 中显式标注的规则子集，未标注的规则视为不适用，不计入指标。",
        "- 标注为单人名构造样本，尚未完成双人标注与 Kappa 校验，数字仅用于流程验证与规则调优。",
        f"- 数据集划分：{meta['split']}；封存集只跑一次，不得据结果调参。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="IDCA 金标集评测")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", default="admin@idca.local")
    parser.add_argument("--password", required=True)
    parser.add_argument("--docs", type=Path, default=DEFAULT_DOCS)
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument(
        "--split", default=None, help="报告中的数据集名称，默认取 docs.json 所在目录名"
    )
    args = parser.parse_args()

    dataset = load_json(args.docs)
    gold_data = load_json(args.gold)
    run_id = datetime.now().strftime("%Y%m%d%H%M%S")
    started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    split = args.split or args.docs.parent.name

    with httpx.Client(timeout=180.0) as client:
        token = login(client, args.base_url, args.email, args.password)
        headers = {"Authorization": f"Bearer {token}"}
        rule_set_version, rules = fetch_rules(client, args.base_url, headers)

        results = []
        for doc in dataset["docs"]:
            gold = gold_data["labels"].get(doc["doc_id"])
            if gold is None:
                continue
            outcome = run_document(client, args.base_url, headers, doc, run_id)
            results.append(compare(outcome, gold, rules))

    report = build_report(
        results,
        rules,
        {
            "started_at": started_at,
            "base_url": args.base_url,
            "split": split,
            "code_version": code_version(),
            "rule_set_version": rule_set_version,
            "dataset_version": dataset.get("version", ""),
        },
    )

    out_path = args.out or REPORT_DIR / f"{run_id}-{split}.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")

    total = {key: sum(item[key] for item in results) for key in ("tp", "fp", "fn", "tn")}
    print(f"报告已生成：{out_path}")
    print(
        "汇总："
        f"P={ratio(total['tp'], total['tp'] + total['fp'])} "
        f"R={ratio(total['tp'], total['tp'] + total['fn'])} "
        f"TP={total['tp']} FP={total['fp']} FN={total['fn']} TN={total['tn']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
