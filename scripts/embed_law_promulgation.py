#!/usr/bin/env python
"""CR-20261229-004：把公布/修正说明并入法规正文（同一 Markdown 内容，不再单独异步渲染）。

- 原件库笔记：使用 law_originals.promulgation_text（原文括注）；
- 同步/主笔记：优先按同名法律匹配最新原件公布说明；无原件时按元数据生成摘要括注；
- 在 `## 条文全文` 之后插入括注段落（若已有则跳过，幂等）；
- 随后需调用后端同步 7 个源分库（本地更新后同步云端）。
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import sqlite3
import zipfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "var" / "idca.db"
KNOWLEDGE = ROOT / "knowledge"
REPORT = ROOT / "var" / "law-promulgation-embed-report.json"
HEADING_RE = re.compile(r"^##\s*条文全文[^\n]*\n", re.M)
DATE_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
PROM_ROW_RE = re.compile(r"^\|\s*公布\s*/\s*施行\s*\|\s*(.*?)\s*/\s*(.*?)\s*\|\s*$", re.M)
ISSUER_RE = re.compile(r"^\|\s*发布机关\s*\|\s*(.*?)\s*\|\s*$", re.M)


def base_key(value: str) -> str:
    text = (value or "").strip()
    previous = None
    while previous != text:
        previous = text
        text = re.sub(r"[（(][^（）()]*[）)]\s*$", "", text).strip()
    return re.sub(r"[\s《》〈〉“”\"\u3000]", "", text)


def cn_date(value: str) -> str:
    match = DATE_RE.match((value or "").strip())
    if not match:
        return ""
    return f"{int(match.group(1))}年{int(match.group(2))}月{int(match.group(3))}日"


def generic_promulgation(content: str) -> str:
    head = content[:4000]
    row = PROM_ROW_RE.search(head)
    publish = effective = ""
    if row:
        publish, effective = row.group(1).strip(), row.group(2).strip()
    issuer_m = ISSUER_RE.search(head)
    issuer = issuer_m.group(1).strip() if issuer_m else ""
    parts = []
    pub_cn = cn_date(publish)
    eff_cn = cn_date(effective)
    if pub_cn:
        parts.append(f"{pub_cn}公布")
    if issuer and issuer not in ("未知", "—"):
        parts.append(issuer)
    if eff_cn:
        parts.append(f"{eff_cn}施行")
    return f"（{'　'.join(parts)}）" if parts else "（公布及修订沿革暂未收录）"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    bases = [dict(r) for r in cur.execute("select id,name,dir_name,sync_enabled from knowledge_local_bases")]
    original_rows = [dict(r) for r in cur.execute("select * from law_originals")]
    by_note_id = {row["note_id"]: row for row in original_rows}
    by_base: dict[str, list[dict]] = defaultdict(list)
    for row in original_rows:
        by_base[base_key(row["base_title"])].append(row)
    for rows in by_base.values():
        rows.sort(key=lambda r: (r["doc_date"] or "", r["file_name"]))
    tenant_dir = next(p for p in KNOWLEDGE.iterdir() if p.is_dir())
    user_dir = next(p for p in tenant_dir.iterdir() if p.is_dir())

    stats = defaultdict(int)
    changes: list[dict] = []
    for base in bases:
        if not base["name"].startswith("法条查询 · "):
            continue
        base_dir = user_dir / base["dir_name"]
        if not base_dir.exists():
            continue
        for path in sorted(base_dir.rglob("*.md")):
            if "使用说明" in path.name:
                continue
            content = path.read_text(encoding="utf-8")
            heading = HEADING_RE.search(content)
            if not heading:
                stats["no_fulltext"] += 1
                continue
            rel = path.relative_to(base_dir).with_suffix("").as_posix()
            note_id = f"local:{base['id']}:{base64.urlsafe_b64encode(rel.encode()).decode().rstrip('=')}"
            after = content[heading.end() :].lstrip("\n")
            first_line = after.split("\n", 1)[0].strip()
            if first_line.startswith("（") and any(
                word in first_line[:160] for word in ("通过", "公布", "修正", "修订", "批准", "施行", "决定", "废止")
            ):
                stats["already"] += 1
                continue
            row = by_note_id.get(note_id)
            title_m = re.search(r"^# (.+)$", content, re.M)
            title = title_m.group(1).strip() if title_m else path.stem
            paragraph = ""
            source = ""
            if row and (row.get("promulgation_text") or "").strip():
                paragraph = row["promulgation_text"].strip()
                source = "law_originals"
            else:
                group = by_base.get(base_key(title), [])
                for candidate in reversed(group):
                    if (candidate.get("promulgation_text") or "").strip():
                        paragraph = candidate["promulgation_text"].strip()
                        source = "original_by_title"
                        break
            if not paragraph:
                paragraph = generic_promulgation(content)
                source = "generated_from_metadata"
            stats[source] += 1
            new_content = (
                content[: heading.end()]
                + "\n"
                + paragraph
                + "\n\n"
                + after
            )
            if new_content != content:
                changes.append(
                    {
                        "path": str(path),
                        "title": title,
                        "source": source,
                        "promulgation": paragraph[:180],
                    }
                )
                if args.apply:
                    path.write_text(new_content, encoding="utf-8")
    print(dict(stats), "files_to_change:", len(changes))
    if changes:
        for c in changes[:5]:
            print(" ", c["title"], "|", c["source"], "|", c["promulgation"])
    if not args.apply:
        return
    backup_dir = ROOT / "var" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    backup_zip = backup_dir / f"knowledge-law-before-promulgation-{stamp}.zip"
    with zipfile.ZipFile(backup_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for base in bases:
            if base["name"].startswith("法条查询 · ") and (user_dir / base["dir_name"]).exists():
                for path in (user_dir / base["dir_name"]).rglob("*.md"):
                    zf.write(path, path.relative_to(user_dir))
    REPORT.write_text(
        json.dumps(
            {
                "generated_at": datetime.now().isoformat(timespec="seconds"),
                "backup_zip": str(backup_zip),
                "stats": dict(stats),
                "files": changes,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"APPLIED. backup={backup_zip} report={REPORT}")


if __name__ == "__main__":
    main()
