#!/usr/bin/env python
"""CR-20261229-004：法规版本命名/历史沿革/时效状态/施行日期规范化。

功能（默认 dry-run；加 --apply 落盘）：
1. 重新解析全部原件的公布/修正说明（支持 第一次修订、第二次修订、多次修正案等）；
2. 按法律合并历史沿革事件，补 网络安全法、食品安全法 两处用户提供的最新说明；
3. 所有有多个历史版本的法律，原件笔记标题改为 `法律名（YYYY年制定/修订/第N次修正）`，
   不再使用「YYYY 版」；非当前版本时效状态改为「已修改」；
4. 事件补充 effective_date（公布版本对应的施行日期）：
   - 原笔记元数据中的施行日期（原件元数据，可靠）
   - 原正文文末「自 YYYY 年 M 月 D 日起施行」→ 归属到不晚于该日期的最新事件
   - 同步主笔记元数据中的施行日期 → 归属到不晚于该日期的最新事件
   - 仍缺失的留空，由维护表单收集；
5. 重命名原件 Markdown 文件与 H1，并同步 law_originals.note_id。

只改原件库 Markdown + law_originals；不动同步源分库与 377/378 原件二进制。
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import shutil
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date as date_cls, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from import_law_originals import parse_history_events, unify_history_labels  # noqa: E402

DB = ROOT / "var" / "idca.db"
KNOWLEDGE = ROOT / "knowledge"
REPORT = ROOT / "var" / "law-version-normalize-report.json"

FOOD_PROMULGATION = (
    "（2009年2月28日第十一届全国人民代表大会常务委员会第七次会议通过　"
    "2015年4月24日第十二届全国人民代表大会常务委员会第十四次会议修订　"
    "根据2018年12月29日第十三届全国人民代表大会常务委员会第七次会议"
    "《关于修改〈中华人民共和国产品质量法〉等五部法律的决定》第一次修正　"
    "根据2021年4月29日第十三届全国人民代表大会常务委员会第二十八次会议"
    "《关于修改〈中华人民共和国道路交通安全法〉等八部法律的决定》第二次修正　"
    "根据2025年9月12日第十四届全国人民代表大会常务委员会第十七次会议"
    "《关于修改〈中华人民共和国食品安全法〉的决定》第三次修正）"
)
SPECIAL_HISTORY = {"中华人民共和国食品安全法": parse_history_events(FOOD_PROMULGATION)}
SYNTHETIC_EVENTS = {
    "中华人民共和国律师法": {"2026-08-28": ("修订", "文件日期 2026-08-28；公布说明未同步更新，版本类型待核对")},
    "中华人民共和国注册会计师法": {"2026-06-26": ("修订", "文件日期 2026-06-26；公布说明仅写通过，版本类型待核对")},
}
# 网络安全法：原件元数据已可推导，这里显式锁定（2016 施行 2017-06-01；2025 修正 2026-01-01）。
EFFECTIVE_OVERRIDES = {
    ("中华人民共和国网络安全法", "2016-11-07"): ("2017-06-01", "原件正文文末"),
    ("中华人民共和国网络安全法", "2025-10-28"): ("2026-01-01", "2025 修改决定施行日期"),
}

DATE_ROW_RE = re.compile(r"^\|\s*公布\s*/\s*施行\s*\|\s*(.*?)\s*/\s*(.*?)\s*\|\s*$", re.M)
BODY_EFF_RE = re.compile(r"自\s*(\d{4})年(\d{1,2})月(\d{1,2})日起施行")
H1_RE = re.compile(r"^# .+$", re.M)


def b64url(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def decode_note_id(note_id: str) -> tuple[str, str]:
    _, base_id, encoded = note_id.split(":", 2)
    rel = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode("utf-8")
    return base_id, rel


def meta_effective(content: str) -> str:
    m = DATE_ROW_RE.search(content[:4000])
    if not m:
        return ""
    value = m.group(2).strip()
    return "" if not value or value in ("未知", "—", "-") else value


def body_effective(content: str) -> str:
    matches = BODY_EFF_RE.findall(content)
    if not matches:
        return ""
    y, mo, d = (int(x) for x in matches[-1])
    return f"{y:04d}-{mo:02d}-{d:02d}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    rows = [dict(r) for r in cur.execute("select * from law_originals")]
    bases = {r["id"]: dict(r) for r in cur.execute("select id,name,dir_name from knowledge_local_bases")}
    tenant_dir = next(p for p in KNOWLEDGE.iterdir() if p.is_dir())
    user_dir = next(p for p in tenant_dir.iterdir() if p.is_dir())

    def file_for(row: dict) -> tuple[Path, str, str]:
        base_id, rel = decode_note_id(row["note_id"])
        base = bases.get(base_id)
        if not base:
            raise RuntimeError(f"base missing for {row['file_name']}")
        return user_dir / base["dir_name"] / (rel + ".md"), base_id, rel

    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        groups[row["base_title"]].append(row)

    # 已经人工/CSV 核验并写入 history_json 的施行日期：norm 每次都会从公布说明重建事件，
    # 必须先收集旧值，避免重建时把无原件历史版本的已填日期清空（CR-20261229-014）。
    previous_effective: dict[str, dict[str, tuple[str, str]]] = {}
    for title, group_rows in groups.items():
        per_date: dict[str, tuple[str, str]] = {}
        for row in sorted(group_rows, key=lambda r: r.get("doc_date") or ""):
            try:
                parsed_history = json.loads(row.get("history_json") or "[]")
            except (TypeError, ValueError):
                continue
            for event in parsed_history:
                if isinstance(event, dict) and event.get("date") and event.get("effective_date"):
                    per_date[event["date"]] = (
                        event["effective_date"],
                        event.get("effective_source") or "",
                    )
        previous_effective[title] = per_date

    histories: dict[str, list[dict]] = {}
    draft_titles: set[str] = set()
    for title, group_rows in groups.items():
        events: list[dict] = []
        seen: set[str] = set()
        if title in SPECIAL_HISTORY:
            events = [dict(e) for e in SPECIAL_HISTORY[title]]
            seen = {e["date"] for e in events}
        else:
            by_date: dict[str, dict] = {}
            def _label_rank(label: str) -> int:
                if re.search(r"第[一二三四五六七八九十]+次(?:修正|修订)", label or ""):
                    return 2
                if label in ("修订", "修正"):
                    return 1
                return 0
            for row in sorted(group_rows, key=lambda r: r["doc_date"] or ""):
                for event in parse_history_events(row.get("promulgation_text") or ""):
                    date = event["date"]
                    existing = by_date.get(date)
                    if existing is None:
                        by_date[date] = dict(event)
                        continue
                    better = _label_rank(event.get("label", "")) > _label_rank(existing.get("label", ""))
                    same_rank = _label_rank(event.get("label", "")) == _label_rank(existing.get("label", ""))
                    if better or (same_rank and len(event.get("detail", "")) > len(existing.get("detail", ""))):
                        kept_effective = {k: existing[k] for k in ("effective_date", "effective_source") if k in existing}
                        by_date[date] = {**event, **kept_effective}
            events = [by_date[d] for d in sorted(by_date)]
            seen = set(by_date)
        for date, (label, detail) in SYNTHETIC_EVENTS.get(title, {}).items():
            if date not in seen:
                events.append({"date": date, "label": label, "detail": detail, "synthetic": True})
        events.sort(key=lambda e: e["date"])
        if any(marker in title for marker in ("征求意见稿", "草案")):
            # 征求意见稿/草案不按「施行/废止」自动改状态，也不自动加版本后缀；只登记其发布日期。
            draft_dates = sorted({r["doc_date"] for r in group_rows if r.get("doc_date")})
            histories[title] = [
                {
                    "date": date,
                    "label": "征求意见稿",
                    "detail": "公开征求意见稿（非正式通过文本）",
                    "synthetic": True,
                }
                for date in draft_dates
            ]
            draft_titles.add(title)
            continue

        # 地方性法规的「通过/批准」日通常早于公布日（文件名日期）。将未落地的本组原件日期，
        # 对齐到最接近的公布说明事件；保留没有提供原件的更早版本为待补，避免并列错位。
        row_dates = sorted({r["doc_date"] for r in group_rows if r.get("doc_date")})
        if events:
            by_date = {e["date"]: e for e in events}
            locked = {d for d in row_dates if d in by_date}
            snapped_event_dates: set[str] = set()
            for row_date in row_dates:
                if row_date in by_date:
                    continue
                candidates = [
                    e
                    for e in events
                    if e["date"] not in locked and e["date"] not in snapped_event_dates
                ]
                parsed = [
                    (abs((date_cls.fromisoformat(row_date) - date_cls.fromisoformat(e["date"])).days), e)
                    for e in candidates
                    if e.get("date")
                ]
                if parsed and min(parsed, key=lambda item: item[0])[0] <= 366:
                    _, best = min(parsed, key=lambda item: item[0])
                    original_date = best["date"]
                    snapped_event_dates.add(original_date)
                    best["date"] = row_date
                    best["detail"] = (
                        (best.get("detail") or "")
                        + f"（公布说明日期 {original_date}，原件公布日期 {row_date}）"
                    )
                else:
                    events.append(
                        {
                            "date": row_date,
                            "label": "制定",
                            "detail": "按原件公布日期登记（公布说明未匹配）",
                            "synthetic": True,
                        }
                    )
            events.sort(key=lambda e: e["date"])
        else:
            events = [
                {
                    "date": row_date,
                    "label": "制定",
                    "detail": "按原件公布日期登记（原件未含公布说明）",
                    "synthetic": True,
                }
                for row_date in row_dates
            ]
        histories[title] = unify_history_labels(events)

    # Build metadata cache of original notes for effective dates.
    note_meta: dict[str, dict] = {}
    for row in rows:
        path, _, _ = file_for(row)
        content = path.read_text(encoding="utf-8") if path.exists() else ""
        note_meta[row["id"]] = {
            "path": path,
            "content": content,
            "meta_eff": meta_effective(content),
            "body_eff": body_effective(content),
        }

    # Source synced law notes (main notes) effective metadata by title.
    synced_eff: dict[str, str] = {}
    for base in bases.values():
        if not base["name"].startswith("法条查询 · ") or "法律原件" in base["name"]:
            continue
        bdir = user_dir / base["dir_name"]
        if not bdir.exists():
            continue
        for path in bdir.rglob("*.md"):
            if "使用说明" in path.name:
                continue
            content = path.read_text(encoding="utf-8", errors="ignore")
            h1 = re.search(r"^# (.+)$", content, re.M)
            if not h1:
                continue
            eff = meta_effective(content)
            if eff:
                synced_eff.setdefault(h1.group(1).strip(), eff)

    # Assign effective dates per event.
    for title, events in histories.items():
        by_date = {e["date"]: e for e in events}
        for row in groups[title]:
            event = by_date.get(row["doc_date"] or "")
            eff = note_meta[row["id"]]["meta_eff"]
            if event and eff and eff >= row["doc_date"] and not event.get("effective_date"):
                event["effective_date"] = eff
                event["effective_source"] = "原件元数据"
        # 正文文末「自…起施行」→ 不晚于该日期的最新事件
        body_effs = [
            (row["doc_date"] or "", note_meta[row["id"]]["body_eff"])
            for row in groups[title]
            if note_meta[row["id"]]["body_eff"]
        ]
        for _, eff in sorted(body_effs, reverse=True):
            # 只归属于不晚于 eff 的最近一个版本；若该版本已有更可靠日期，不向前补。
            candidates = [e for e in events if e["date"] <= eff]
            if candidates and not candidates[-1].get("effective_date"):
                candidates[-1]["effective_date"] = eff
                candidates[-1]["effective_source"] = "原件正文文末"
                break
        # 同步主笔记元数据 → 不晚于该日期的最新事件
        eff = synced_eff.get(title)
        if eff:
            candidates = [e for e in events if e["date"] <= eff]
            if candidates and not candidates[-1].get("effective_date"):
                candidates[-1]["effective_date"] = eff
                candidates[-1]["effective_source"] = "同步主笔记元数据"
        for (t, d), (eff, source) in EFFECTIVE_OVERRIDES.items():
            if t == title and d in by_date:
                by_date[d]["effective_date"] = eff
                by_date[d]["effective_source"] = source
        # 保留旧值；用户检索 CSV 核验的日期优先级最高（即使未来重算由原件元数据/正文推出别的值）。
        previous = previous_effective.get(title, {})
        for event in events:
            prev = previous.get(event.get("date") or "")
            if not prev:
                continue
            current = event.get("effective_date")
            if not current or prev[1].startswith("用户检索CSV"):
                event["effective_date"], event["effective_source"] = prev

    # Prepare file renames / status changes.
    # 状态：以“今日”判断生效；最新版尚未到施行日 → 尚未生效，旧版仍保持现行；
    # 已有生效新版后，更早版本 → 已修改。
    TODAY = date_cls.today().isoformat()
    STATUS_TAGS = {"现行", "已修改", "尚未生效", "已废止", "即将实施", "待生效", "征求意见稿", "草案/审议中", "未通过", "已结束"}

    def _group_statuses(events: list[dict]) -> dict[str, str]:
        current = -1
        for i, e in enumerate(events):
            eff = (e.get("effective_date") or "").strip()
            pub = (e.get("date") or "").strip()
            if eff:
                if eff <= TODAY:
                    current = max(current, i)
            elif pub and pub <= TODAY:
                current = max(current, i)
        out: dict[str, str] = {}
        for i, e in enumerate(events):
            eff = (e.get("effective_date") or "").strip()
            pub = (e.get("date") or "").strip()
            if eff and eff > TODAY:
                status = "尚未生效"
            elif i == current:
                status = "现行"
            elif i < current:
                status = "已修改"
            elif pub > TODAY:
                status = "尚未生效"
            else:
                status = "已修改"
            out[e["date"]] = status
        return out

    renames: list[dict] = []
    status_changes = 0
    for title, events in histories.items():
        if title in draft_titles:
            continue
        latest = max((e["date"] for e in events), default="")
        by_date = {e["date"]: e for e in events}
        status_by_date = _group_statuses(events)
        multi = len(events) > 1
        for row in groups[title]:
            meta = note_meta[row["id"]]
            path: Path = meta["path"]
            content: str = meta["content"]
            if not content:
                continue
            event = by_date.get(row["doc_date"] or "")
            status = status_by_date.get(row["doc_date"] or "", "现行")
            old_h1_m = re.search(r"^# (.+)$", content, re.M)
            old_title = old_h1_m.group(1).strip() if old_h1_m else title
            new_title = old_title
            if multi and event:
                new_title = f"{title}（{(row['doc_date'] or '')[:4]}年{event['label']}）"
            new_content = content
            if old_h1_m:
                new_content = H1_RE.sub(f"# {new_title}", new_content, count=1)
            # 时效状态表字段
            new_content2 = re.sub(
                r"^(\|\s*时效状态\s*\|\s*).*?(\s*\|\s*)$",
                lambda m: m.group(1) + status + m.group(2),
                new_content,
                count=1,
                flags=re.M,
            )
            if new_content2 == new_content and f"| 时效状态 | {status} |" not in new_content:
                # 无时效字段的极端情况：不阻断
                pass
            new_content = new_content2
            # frontmatter tags: 把所有旧状态标签统一替换为当前 status（只留一个）
            front = re.match(r"^---\n(.*?)\n---\n", new_content, re.S)
            if front:
                head_lines = front.group(1).split("\n")
                replaced = False
                out_lines: list[str] = []
                for line in head_lines:
                    text = line[2:].strip() if line.startswith("- ") else ""
                    if text in STATUS_TAGS:
                        if not replaced:
                            out_lines.append(f"- {status}")
                            replaced = True
                        continue
                    out_lines.append(line)
                if not replaced:
                    out_lines.append(f"- {status}")
                head2 = "\n".join(out_lines)
                new_content = (
                    new_content[: front.start(1)] + head2 + new_content[front.end(1) :]
                )
            path_changed = new_title != old_title or path.stem != new_title
            if new_content != content or path_changed:
                status_changes += 1 if status == "已修改" and ("| 时效状态 | 已修改 |" not in content or "- 已修改" not in (front.group(1) if front else "")) else 0
                renames.append(
                    {
                        "row_id": row["id"],
                        "base_title": title,
                        "old_title": old_title,
                        "new_title": new_title,
                        "old_path": str(path),
                        "new_path": str(path.with_name(new_title + ".md")),
                        "old_note_id": row["note_id"],
                        "new_content": new_content,
                        "changed": new_content != content,
                        "path_changed": path_changed,
                        "status": status,
                    }
                )

    print(f"groups={len(groups)} rows={len(rows)} events={sum(len(v) for v in histories.values())}")
    print(f"files_to_update={len(renames)} (path_changed={sum(1 for r in renames if r['path_changed'])}, content_changed={sum(1 for r in renames if r['changed'])})")
    print("titles sample:")
    for r in [x for x in renames if x["path_changed"]][:12]:
        print(" ", r["old_title"], "→", r["new_title"])
    print("effective known events:", sum(1 for evs in histories.values() for e in evs if e.get("effective_date")), "/", sum(len(v) for v in histories.values()))
    print("missing effective events:", sum(1 for evs in histories.values() for e in evs if not e.get("effective_date")))
    # Print no-event / synthetic notes
    for title in ("中华人民共和国食品安全法", "中华人民共和国网络安全法", "中华人民共和国律师法", "中华人民共和国注册会计师法"):
        print(title, [(e["date"], e["label"], e.get("effective_date", "")) for e in histories.get(title, [])])

    if not args.apply:
        return

    # Backup DB + notes to be modified.
    backup_dir = ROOT / "var" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    db_backup = backup_dir / f"idca-before-law-normalize-{stamp}.db"
    shutil.copy2(DB, db_backup)
    touched_files = []
    applied_paths = []
    for change in renames:
        old = Path(change["old_path"])
        new = Path(change["new_path"])
        if change["changed"]:
            old.write_text(change["new_content"], encoding="utf-8")
        if change["path_changed"]:
            if new.exists() and old.resolve() != new.resolve():
                raise RuntimeError(f"target exists: {new}")
            old.rename(new)
        applied_paths.append(change)
        # update law_originals
        base_id, _ = decode_note_id(change["old_note_id"])
        rel_new = str(new.relative_to(user_dir / bases[base_id]["dir_name"]).with_suffix("")).replace("\\", "/")
        new_note_id = f"local:{base_id}:{b64url(rel_new)}"
        cur.execute(
            "update law_originals set note_id=?, history_json=? where id=?",
            (
                new_note_id,
                json.dumps(histories[change["base_title"]], ensure_ascii=False),
                change["row_id"],
            ),
        )
    # rows not in renames (no content/path changes) still need history_json update.
    updated_ids = {c["row_id"] for c in renames}
    for row in rows:
        if row["id"] in updated_ids:
            continue
        cur.execute(
            "update law_originals set history_json=? where id=?",
            (json.dumps(histories[row["base_title"]], ensure_ascii=False), row["id"]),
        )
    con.commit()
    con.close()
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "db_backup": str(db_backup),
        "groups": len(groups),
        "rows": len(rows),
        "events": sum(len(v) for v in histories.values()),
        "renamed": sum(1 for r in renames if r["path_changed"]),
        "content_updated": sum(1 for r in renames if r["changed"]),
        "effective_known": sum(1 for evs in histories.values() for e in evs if e.get("effective_date")),
        "effective_missing": sum(1 for evs in histories.values() for e in evs if not e.get("effective_date")),
        "histories": histories,
        "renames": [{k: v for k, v in r.items() if k != "new_content"} for r in renames if r["path_changed"]],
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"APPLIED. report={REPORT}")


if __name__ == "__main__":
    main()
