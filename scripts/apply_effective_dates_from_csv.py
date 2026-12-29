#!/usr/bin/env python
"""CR-20261229-014 / CR-20261230-001：用用户检索提供的三份施行日期 CSV 补齐历史沿革的 effective_date。

- 已核验.csv（306 行）与待人工核验.csv（200 行）按「法律名称 + 公布日期」匹配 law_originals 的
  history_json 事件；默认只填空缺的 effective_date，不改已有日期；
- 全部核验通过并显式 `--apply` 才写库；写库前复制数据库备份；每次运行输出报告；
- `--fix-conflicts` 可按 CONFLICT_FIXES 修正已核验的明确冲突（目前仅香港基本法 1990 制定：
  库内 2021-03-31 是误用，CSV 依据基本法生效日 1997-07-01）；
- 不写 Markdown；写库后由 backfill_law_md_metadata.py --apply 刷新 frontmatter/表行；
- normalize_law_versions.py 已加入保留逻辑：effective_source 以「用户检索CSV」开头的日期不会被重建清除。
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import shutil
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "var" / "idca.db"
DESKTOP = Path(r"C:\Users\lenovo\OneDrive\Desktop")
FILES = {
    "verified": DESKTOP / "法律施行日期_已核验.csv",
    "manual": DESKTOP / "法律施行日期_待人工核验.csv",
    "full": DESKTOP / "法律施行日期_完整版.csv",
}
SOURCE_LABELS = {
    "verified": "用户检索CSV·已核验（2026-12-29）",
    "manual": "用户检索CSV·待人工核验（来源页复核，2026-12-30）",
}
DATE_COL = {
    "verified": "施行日期（请填写 YYYY-MM-DD）",
    "manual": "施行日期（请填写 YYYY-MM-DD）",
    "full": "施行日期",
}
CONFLICT_FIXES = {
    ("中华人民共和国香港特别行政区基本法", "1990-04-04"): {
        "effective_date": "1997-07-01",
        "source": "用户检索CSV·补充核正（2026-12-30）",
        "reason": "《香港特别行政区基本法》1990-04-04 公布，1997-07-01 起实施；库内 2021-03-31 为旧原件元数据误填。",
    },
}
# 审计（var/effective-dates-csv-audit.md）：待人工核验 200 条中 199 条可采用；
# 此条近期决定没有独立来源链接、备注仅“修改决定/公告”，先不填入，留待原件/官方页面核验。
HOLD_KEYS = {
    (
        "全国人民代表大会常务委员会关于授权香港特别行政区对皇岗口岸港方口岸区及相关延伸区实施管辖的决定",
        "2026-06-26",
    ),
}


def norm_law(value: str) -> str:
    text = re.sub(r"^中华人民共和国", "", (value or "").strip())
    text = re.sub(r"[\s《》〈〉“”\"（）()、，,。；;：:]", "", text)
    return text


def load_csv(kind: str) -> list[dict]:
    path = FILES[kind]
    if not path.exists():
        raise FileNotFoundError(path)
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [dict(row) for row in csv.DictReader(f)]


def valid_date(value: str) -> bool:
    try:
        datetime.strptime(value, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--sources", default="verified,manual", help="comma separated: verified,manual,full")
    parser.add_argument("--fix-conflicts", action="store_true")
    parser.add_argument("--report", default="var/effective-dates-csv-apply-report.json")
    args = parser.parse_args()
    kinds = [kind.strip() for kind in args.sources.split(",") if kind.strip() in FILES]
    if not kinds:
        raise SystemExit("no valid sources")

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    rows = [dict(r) for r in cur.execute("select * from law_originals")]
    rows_by_base: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        rows_by_base[row["base_title"]].append(row)
    norm_index: dict[str, list[str]] = defaultdict(list)
    for base in rows_by_base:
        norm_index[norm_law(base)].append(base)

    histories: dict[str, list[dict]] = {}
    for base, group_rows in rows_by_base.items():
        best = max(
            group_rows,
            key=lambda r: (len(json.loads(r["history_json"] or "[]")), r.get("doc_date") or ""),
        )
        histories[base] = json.loads(best["history_json"] or "[]")

    def resolve_base(law_name: str) -> str | None:
        law_name = (law_name or "").strip()
        if law_name in histories:
            return law_name
        candidates = norm_index.get(norm_law(law_name), [])
        if len(candidates) == 1:
            return candidates[0]
        return None

    fill_plan: dict[str, dict[str, dict]] = defaultdict(dict)
    counts = Counter()
    unmatched: list[dict] = []
    conflicts: list[dict] = []
    validation_errors: list[dict] = []
    held: list[dict] = []
    applied_rows_by_source: Counter = Counter()

    for kind in kinds:
        if kind == "full":
            continue
        columns = DATE_COL[kind]
        for row in load_csv(kind):
            law = (row.get("法律名称") or "").strip()
            pub = (row.get("公布日期") or "").strip()
            eff = (row.get(columns) or "").strip()
            base = resolve_base(law)
            if not base:
                unmatched.append({"law": law, "date": pub, "reason": "base_not_found"})
                counts[f"{kind}_base_not_found"] += 1
                continue
            event = next((e for e in histories[base] if e.get("date") == pub), None)
            if not event:
                unmatched.append({"law": law, "date": pub, "reason": "event_not_found"})
                counts[f"{kind}_event_not_found"] += 1
                continue
            if not eff or not valid_date(eff):
                validation_errors.append({"law": law, "date": pub, "effective": eff, "reason": "invalid_date"})
                counts[f"{kind}_invalid"] += 1
                continue
            if eff < pub:
                validation_errors.append({"law": law, "date": pub, "effective": eff, "reason": "before_publish"})
                counts[f"{kind}_before_publish"] += 1
                continue
            if kind == "manual" and (base, pub) in HOLD_KEYS:
                held.append({"base": base, "date": pub, "effective": eff, "reason": "audit_hold_unverified_source"})
                counts["manual_held"] += 1
                continue
            if event.get("effective_date"):
                if event["effective_date"] == eff:
                    counts[f"{kind}_already_same"] += 1
                else:
                    conflicts.append(
                        {
                            "base": base, "date": pub, "existing": event["effective_date"],
                            "existing_source": event.get("effective_source", ""), "csv": eff, "kind": kind,
                        }
                    )
                    counts[f"{kind}_conflict"] += 1
                continue
            if pub in fill_plan[base]:
                # duplicate row in different files; prefer verified over manual
                if fill_plan[base][pub]["kind"] == "verified":
                    counts[f"{kind}_duplicate_kept_same"] += 1
                    continue
            fill_plan[base][pub] = {
                "effective_date": eff,
                "source": SOURCE_LABELS[kind],
                "kind": kind,
                "version_title": row.get("版本标题", ""),
                "publish_date": pub,
                "file": FILES[kind].name,
                "remark": row.get("备注", ""),
                "source_url": (row.get("来源链接") or "").strip(),
            }
            counts[f"{kind}_fill"] += 1

    # Optional conflict fixes
    applied_conflicts: list[dict] = []
    for (base, date), fix in CONFLICT_FIXES.items():
        if not args.fix_conflicts:
            continue
        event = next((e for e in histories.get(base, []) if e.get("date") == date), None)
        if not event:
            continue
        if event.get("effective_date") == fix["effective_date"]:
            counts["conflict_already_fixed"] += 1
            continue
        conflicts.append(
            {
                "base": base, "date": date, "existing": event.get("effective_date", ""),
                "existing_source": event.get("effective_source", ""), "csv": fix["effective_date"],
                "kind": "fix", "reason": fix["reason"],
            }
        )
        applied_conflicts.append({"base": base, "date": date, **fix})
        counts["conflict_fixed"] += 1

    print(f"mode={'APPLY' if args.apply else 'DRY-RUN'} sources={kinds} groups={len(histories)} rows={len(rows)}")
    print("counts:", dict(counts))
    print("fill events:", sum(len(v) for v in fill_plan.values()), "conflicts:", len(conflicts), "unmatched:", len(unmatched), "validation_errors:", len(validation_errors))
    for item in list(unmatched)[:8]:
        print("  unmatched:", item)
    for item in conflicts[:8]:
        print("  conflict:", item)
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "mode": "apply" if args.apply else "dry-run",
        "sources": kinds,
        "counts": dict(counts),
        "fill_events": sum(len(v) for v in fill_plan.values()),
        "unmatched": unmatched,
        "validation_errors": validation_errors,
        "held": held,
        "conflicts": conflicts,
        "applied_conflicts": applied_conflicts,
        "fills": [
            {"base": base, "date": date, **item}
            for base, events in sorted(fill_plan.items())
            for date, item in sorted(events.items())
        ],
    }
    if not args.apply:
        (ROOT / "var" / "effective-dates-csv-apply-plan.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        con.close()
        return

    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    backup = ROOT / "var" / "backups" / f"idca-before-effective-dates-{stamp}.db"
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(DB, backup)
    report["db_backup"] = str(backup)

    changed_groups: set[str] = set()
    # apply fills to histories in memory
    for base, events in fill_plan.items():
        for date, item in events.items():
            event = next((e for e in histories[base] if e.get("date") == date), None)
            if event is not None and not event.get("effective_date"):
                event["effective_date"] = item["effective_date"]
                event["effective_source"] = item["source"]
                changed_groups.add(base)
                applied_rows_by_source[item["kind"]] += 1
    for fix in applied_conflicts:
        base, date = fix["base"], fix["date"]
        event = next((e for e in histories[base] if e.get("date") == date), None)
        if event is not None:
            event["effective_date"] = fix["effective_date"]
            event["effective_source"] = fix["source"]
            changed_groups.add(base)

    for base in sorted(changed_groups):
        history_json = json.dumps(histories[base], ensure_ascii=False)
        cur.execute(
            "update law_originals set history_json=? where base_title=?",
            (history_json, base),
        )
    con.commit()
    report["changed_groups"] = sorted(changed_groups)
    report["applied_fills_by_source"] = dict(applied_rows_by_source)
    (ROOT / args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    con.close()
    print(f"APPLIED changed_groups={len(changed_groups)} backup={backup} report={args.report}")


if __name__ == "__main__":
    main()
