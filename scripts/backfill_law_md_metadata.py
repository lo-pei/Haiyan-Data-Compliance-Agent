#!/usr/bin/env python
"""CR-20261229-005：为全部法规 Markdown 笔记补齐结构化元数据。

字段（frontmatter，机器可读 + 检索/审计友好；旧字段保留）：
  law_metadata_schema, law_metadata_updated_at, law_uid, law_name, version_title,
  version_label, version_type, version_position, version_total, is_current,
  promulgated_date, effective_date, effective_date_source, issuer, level, jurisdiction,
  status, previous_version, next_version, version_history, original_file,
  original_sha256, source_kind, source_snapshot
并在原「字段 | 内容」表中追加可读行：版本、制定机关、效力状态、版本关系、历史版本；
同时用规范化历史事件补全原件笔记的施行日期（未知仍留未知）。
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "var" / "idca.db"
KNOWLEDGE = ROOT / "knowledge"
REPORT = ROOT / "var" / "law-md-metadata-backfill-report.json"
SUFFIX_RE = re.compile(r"（\d{4}年(?:制定|修订|修正|第[0-9一二三四五六七八九十]+次(?:修正|修订))）$")


def version_type_of(label: str) -> str:
    """版本类型：修订/修正统一为「修正」，其余（制定、征求意见稿等）原样保留（CR-20261229-009）。"""
    text = (label or "").strip()
    if any(word in text for word in ("修订", "修正", "修改")):
        return "修正"
    return text
H1_RE = re.compile(r"^# (.+)$", re.M)
PUBEFF_RE = re.compile(r"^\|\s*公布\s*/\s*施行\s*\|\s*(.*?)\s*/\s*(.*?)\s*\|\s*$", re.M)
ISSUER_RE = re.compile(r"^\|\s*(?:发布机关|制定机关)\s*\|\s*(.*?)\s*\|\s*$", re.M)
LEVEL_RE = re.compile(r"^\|\s*效力层级\s*\|\s*(.*?)\s*\|\s*$", re.M)
JUR_RE = re.compile(r"^\|\s*法域\s*\|\s*(.*?)\s*\|\s*$", re.M)
STATUS_RE = re.compile(r"^\|\s*时效状态\s*\|\s*(.*?)\s*\|\s*$", re.M)
UID_RE = re.compile(r"^\|\s*统一编号\s*\|\s*(.*?)\s*\|\s*$", re.M)
ORIG_RE = re.compile(r"^\|\s*原件文件\s*\|\s*(.*?)\s*\|\s*$", re.M)

STATUS_DISPLAY = {
    "现行": "现行有效",
    "已修改": "已修改",
    "已废止": "已废止",
    "即将实施": "即将实施",
    "待生效": "待生效",
    "征求意见稿": "征求意见稿",
    "草案/审议中": "草案/审议中",
    "未通过": "未通过",
    "已结束": "已结束",
}
MANAGED_ROWS = {"版本", "制定机关", "效力状态", "版本关系", "历史版本", "版本沿革"}


def base_key(value: str) -> str:
    text = (value or "").strip()
    prev = None
    while prev != text:
        prev = text
        text = re.sub(r"[（(][^（）()]*[）)]\s*$", "", text).strip()
    return re.sub(r"[\s《》〈〉“”\"\u3000]", "", text)


def parse_table(content: str) -> tuple[list[list[str]], int, int]:
    """返回（表格行 cells 列表, 表格起始行 index, 表格结束 index）。"""
    lines = content.split("\n")
    start = None
    for i, line in enumerate(lines):
        if line.strip().startswith("|") and "字段" in line and "内容" in line:
            start = i
            break
    if start is None:
        return [], -1, -1
    end = start
    rows: list[list[str]] = []
    while end < len(lines) and lines[end].strip().startswith("|"):
        cells = [c.strip() for c in lines[end].strip().split("|")[1:-1]]
        if cells:
            rows.append(cells)
        end += 1
    return rows, start, end


def split_frontmatter(text: str) -> tuple[dict, str]:
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end >= 0:
            try:
                fm = yaml.safe_load(text[4:end]) or {}
            except Exception:
                fm = {}
            if not isinstance(fm, dict):
                fm = {}
            return fm, text[end + 5 :]
    return {}, text


def cn_clean(v: str) -> str:
    v = (v or "").strip()
    return "" if not v or v in ("未知", "—", "-") else v


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    bases = [dict(r) for r in cur.execute("select id,name,dir_name,sync_enabled from knowledge_local_bases")]
    rows = [dict(r) for r in cur.execute("select * from law_originals")]
    tenant_dir = next(p for p in KNOWLEDGE.iterdir() if p.is_dir())
    user_dir = next(p for p in tenant_dir.iterdir() if p.is_dir())
    bmap = {b["id"]: b for b in bases}
    by_note = {r["note_id"]: r for r in rows}

    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r["base_title"]].append(r)
    histories: dict[str, list[dict]] = {}
    for title, rs in groups.items():
        best = max(rs, key=lambda r: (len(json.loads(r["history_json"] or "[]")), r["doc_date"] or ""))
        histories[title] = json.loads(best["history_json"] or "[]")
    # base_key -> (title, events)
    group_by_key = {base_key(t): (t, evs) for t, evs in histories.items()}

    def event_title(title: str, events: list[dict], event: dict) -> str:
        if len(events) > 1:
            return f"{title}（{event['date'][:4]}年{event['label']}）"
        return title

    def find_matched_group(note_title: str, pub_date: str) -> tuple[str, list[dict], dict] | None:
        found = group_by_key.get(base_key(note_title))
        if not found:
            return None
        title, events = found
        if not events:
            return None
        latest = events[-1]
        # 仅当原件沿革已覆盖主笔记公布日期时，才认为主笔记对应当前最新事件
        if pub_date and latest["date"] < pub_date:
            return None
        return title, events, latest

    stats = defaultdict(int)
    changes: list[dict] = []
    for base in bases:
        if not base["name"].startswith("法条查询 · "):
            continue
        bdir = user_dir / base["dir_name"]
        if not bdir.exists():
            continue
        is_original_base = "法律原件" in base["name"]
        for path in sorted(bdir.rglob("*.md")):
            if "使用说明" in path.name:
                continue
            content = path.read_text(encoding="utf-8")
            h1 = H1_RE.search(content)
            if not h1:
                continue
            title = h1.group(1).strip()
            rel = path.relative_to(bdir).with_suffix("").as_posix()
            note_id = f"local:{base['id']}:{base64.urlsafe_b64encode(rel.encode()).decode().rstrip('=')}"
            row = by_note.get(note_id)
            linked_row = row
            original = row is not None and is_original_base
            fm, body = split_frontmatter(content)
            table_rows, table_start, table_end = parse_table(body)
            meta = {r[0]: r[1] if len(r) > 1 else "" for r in table_rows if len(r) >= 2}
            uid = cn_clean(meta.get("统一编号", "")) or str(fm.get("law_uid", ""))
            published = cn_clean(meta.get("公布日期") or (meta.get("公布 / 施行", "").split(" / ")[0] if " / " in meta.get("公布 / 施行", "") else ""))
            effective_table = cn_clean(meta.get("施行日期") or (meta.get("公布 / 施行", "").split(" / ")[1] if " / " in meta.get("公布 / 施行", "") else ""))
            issuer = cn_clean(meta.get("制定机关") or meta.get("发布机关", ""))
            level = cn_clean(meta.get("效力层级", ""))
            jurisdiction = cn_clean(meta.get("法域", ""))
            status_raw = cn_clean(meta.get("时效状态") or meta.get("效力状态", ""))
            if not status_raw:
                for st in STATUS_DISPLAY:
                    if st in fm.get("tags", []) or st in [str(t) for t in (fm.get("tags") or [])]:
                        status_raw = st
                        break
            status_display = STATUS_DISPLAY.get(status_raw, status_raw)

            # 版本与关系
            version_type = ""
            version_label = ""
            position = ""
            total = ""
            previous = ""
            next_ = ""
            chain = ""
            versions_meta: list[dict] = []
            if original:
                base_title = row["base_title"]
                events = histories.get(base_title, [])
                event = next((e for e in events if e["date"] == row["doc_date"]), None)
                if event is None and events:
                    event = events[-1]
                if event:
                    idx = events.index(event)
                    version_type = version_type_of(event["label"])
                    version_label = f"{event['date'][:4]}年{event['label']}"
                    position, total = str(idx + 1), str(len(events))
                    titles = [event_title(base_title, events, e) for e in events]
                    if idx > 0:
                        previous = f"{events[idx - 1]['date']} {titles[idx - 1]}"
                    if idx + 1 < len(events):
                        next_ = f"{events[idx + 1]['date']} {titles[idx + 1]}"
                    chain = " → ".join(f"{e['date']} {e['label']}" for e in events)
                    versions_meta = [
                        {
                            "date": e["date"],
                            "label": e["label"],
                            "title": titles[i],
                            "effective_date": e.get("effective_date", ""),
                        }
                        for i, e in enumerate(events)
                    ]
                effective = event.get("effective_date", "") if event else ""
                effective_source = event.get("effective_source", "") if event else ""
                if not effective and effective_table:
                    effective, effective_source = effective_table, "笔记元数据"
                published = row["doc_date"] or published
                original_file = row["file_name"]
                original_sha = row["sha256"]
                version_date = row["doc_date"] or published
                law_name = base_title
                source_kind = "原件库"
                source_snapshot = ""
                is_current = bool(event and event["date"] == events[-1]["date"])
            else:
                law_name = SUFFIX_RE.sub("", title) if SUFFIX_RE.search(title) else title
                matched = find_matched_group(title, published)
                effective = effective_table
                effective_source = "笔记元数据" if effective_table else ""
                version_date = published
                original_file = cn_clean(meta.get("原件文件", ""))
                original_sha = ""
                source_kind = "源目录快照"
                source_snapshot = "2026-12-27"
                is_current = status_raw == "现行"
                if matched:
                    gtitle, events, latest = matched
                    idx = events.index(latest)
                    titles = [event_title(gtitle, events, e) for e in events]
                    version_type = version_type_of(latest["label"])
                    version_label = f"{latest['date'][:4]}年{latest['label']}"
                    version_date = latest["date"] or published
                    position, total = str(idx + 1), str(len(events))
                    if idx > 0:
                        previous = f"{events[idx - 1]['date']} {titles[idx - 1]}"
                    chain = " → ".join(f"{e['date']} {e['label']}" for e in events)
                    versions_meta = [
                        {"date": e["date"], "label": e["label"], "title": titles[i], "effective_date": e.get("effective_date", "")}
                        for i, e in enumerate(events)
                    ]
                    if not effective and latest.get("effective_date"):
                        effective, effective_source = latest["effective_date"], latest.get("effective_source", "历史沿革")
                # 11 篇已关联原件的同步笔记：补原件文件名 / hash / 来源标记
                if linked_row is not None:
                    original_file = original_file or linked_row["file_name"]
                    original_sha = original_sha or linked_row["sha256"]
                    source_kind = "源目录快照 + 原件"
                if not original_file:
                    guessed_rows = [r for r in rows if base_key(r["base_title"]) == base_key(title)]
                    if guessed_rows and matched:
                        # 取与当前版本日期对应的原件；没有则取最新原件
                        guessed = next((r for r in guessed_rows if r["doc_date"] == latest["date"]), None)
                        if guessed is None:
                            guessed = max(guessed_rows, key=lambda r: r["doc_date"] or "")
                        original_file, original_sha = guessed["file_name"], guessed["sha256"]
                        source_kind = "源目录快照 + 原件"
            if not original and not original_file:
                linked = next((r for r in rows if r["note_id"] == note_id), None)
                if linked:
                    original_file, original_sha = linked["file_name"], linked["sha256"]

            # 补全原件的公布 / 施行（仅当事件有可靠施行日期且原表为空/未知）
            if original and effective:
                new_pubeff = f"| 公布 / 施行 | {published} / {effective} |"
                if table_rows:
                    for tr in table_rows:
                        if tr and tr[0] == "公布 / 施行":
                            tr[1] = f"{published} / {effective}"
                            break

            # 表格追加可读元数据
            cleaned_rows = [r for r in table_rows if not (r and r[0] in MANAGED_ROWS)]
            version_text = (
                f"{version_label}（{version_date or '日期待补'}，第 {position}/{total} 版）"
                if version_label and position
                else "来源快照版本（历史沿革待补）"
            )
            relation = (
                f"上一版：{previous or '无'}；下一版：{next_ or '无'}"
                if chain
                else "—"
            )
            add_rows = [
                ["版本", version_text],
                ["制定机关", issuer or "未知"],
                ["效力状态", status_display or "未知"],
                ["版本关系", relation],
                ["历史版本", chain or "—"],
            ]
            cleaned_rows.extend(add_rows)
            if table_rows and table_start >= 0:
                new_table = ["| 字段 | 内容 |", "| --- | --- |"] + [
                    "| " + " | ".join(r) + " |" for r in cleaned_rows[2:] if r and r[0] not in ("字段", "---")
                ]
                body_lines = body.split("\n")
                body_lines[table_start:table_end] = new_table
                body = "\n".join(body_lines)

            # frontmatter
            fm = dict(fm)
            fm.update(
                {
                    "law_metadata_schema": "idca-law-md-v1",
                    "law_metadata_updated_at": "2026-12-29",
                    "law_uid": uid,
                    "law_name": law_name,
                    "version_title": title,
                    "version_label": version_label,
                    "version_type": version_type,
                    "version_date": version_date,
                    "version_position": position,
                    "version_total": total,
                    "is_current": bool(is_current),
                    "promulgated_date": published,
                    "effective_date": effective,
                    "effective_date_source": effective_source,
                    "issuer": issuer,
                    "level": level,
                    "jurisdiction": jurisdiction,
                    "status": status_display,
                    "previous_version": previous,
                    "next_version": next_,
                    "version_history": chain,
                    "versions": versions_meta,
                    "original_file": original_file,
                    "original_sha256": original_sha,
                    "source_kind": source_kind,
                    "source_snapshot": source_snapshot,
                }
            )
            fm_text = yaml.safe_dump(fm, allow_unicode=True, sort_keys=False, default_flow_style=False).strip()
            new_content = f"---\n{fm_text}\n---\n{body}"
            stats["original_notes" if original else "synced_notes"] += 1
            stats["has_version"] += 1 if version_label else 0
            stats["has_effective"] += 1 if effective else 0
            stats["has_original"] += 1 if original_file else 0
            if new_content != content:
                stats["changed"] += 1
                changes.append({"path": str(path), "title": title, "uid": uid, "original": original})
                if args.apply:
                    path.write_text(new_content, encoding="utf-8")

    print(dict(stats), "total law md:", stats["original_notes"] + stats["synced_notes"])
    print("sample changes:", [(c["title"], c["uid"]) for c in changes[:8]])
    # audit
    all_original_links = 0
    for r in rows:
        parts = r["note_id"].split(":", 2)
        rel = base64.urlsafe_b64decode(parts[2] + "=" * (-len(parts[2]) % 4)).decode()
        if (user_dir / bmap[parts[1]]["dir_name"] / (rel + ".md")).exists():
            all_original_links += 1
    print(f"law_originals={len(rows)} linked_md={all_original_links}/{len(rows)}")
    if not args.apply:
        return
    REPORT.write_text(
        json.dumps(
            {
                "generated_at": datetime.now().isoformat(timespec="seconds"),
                "stats": dict(stats),
                "law_originals": len(rows),
                "original_links": all_original_links,
                "changed_sample": changes[:20],
                "fields": [
                    "law_metadata_schema", "law_metadata_updated_at", "law_uid", "law_name", "version_title",
                    "version_label", "version_type", "version_date", "version_position", "version_total", "is_current",
                    "promulgated_date", "effective_date", "effective_date_source", "issuer", "level",
                    "jurisdiction", "status", "previous_version", "next_version", "version_history",
                    "versions", "original_file", "original_sha256", "source_kind", "source_snapshot",
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print("APPLIED report=", REPORT)


if __name__ == "__main__":
    main()
