#!/usr/bin/env python
"""CR-20261229-008：处理桌面「录入3」批次。

- 53 个有效文件按 SHA-256 去重：2 组重复（浙江省公共数据条例 2022 / 2025 各一份）+ 1 个临时锁文件跳过 → 51 个唯一文件；
- 46 个地方性法规 → 原件库（三）/中国/<效力层级>；2 个国务院行政法规 + 2 个全国人大决定 → 原件库（二）；
- 1 份《反网络暴力法（征求意见稿）》公开征求意见通知：正文即征求意见稿，链接到已有同名主笔记
  （公布日期 2026-07-29 取自同步主笔记），状态保留「征求意见稿」，不按施行日期规则改状态；
- .doc 文件一律保留原始字节（6 个；其中 1 个实际是 Flat OPC XML，由 convert_doc 识别解析）；
- 原件笔记按原件公布日期命名/登记；地方法规公布说明中的通过/批准日与文件名公布日不同时，
  由 normalize_law_versions.py 将本批次事件对齐到原件公布日期并保留未提供原件的更早版本。
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import uuid
import zipfile
from collections import defaultdict
from datetime import date as date_cls, datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import import_law_originals as mo  # noqa: E402
from idca.platform.security import create_access_token  # noqa: E402

DB = ROOT / "var" / "idca.db"
KNOWLEDGE = ROOT / "knowledge"
SOURCE = Path(r"C:\Users\lenovo\OneDrive\Desktop\录入3")
DRAFT_TITLE = "中华人民共和国反网络暴力法（征求意见稿）"
STATUS_TAGS = {
    "现行", "已修改", "尚未生效", "已废止", "即将实施", "待生效",
    "征求意见稿", "草案/审议中", "未通过", "已结束",
}
MIME_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MIME_DOC = "application/msword"


def iso_digits(value: str) -> str:
    return f"{value[:4]}-{value[4:6]}-{value[6:8]}"


def clean_stem(path: Path) -> str:
    return re.sub(r"\s*\(\d+\)$", "", path.stem)


def meta_value(content: str, key: str) -> str:
    match = re.search(r"^\|\s*" + re.escape(key) + r"\s*\|\s*(.*?)\s*\|\s*$", content or "", re.M)
    return match.group(1).strip() if match else ""


def merge_histories(histories: list[list[dict]]) -> list[dict]:
    """与 normalize_law_versions.py 相同的按日期合并（保留更具体的版本标签/更长的说明）。"""
    def rank(label: str) -> int:
        if re.search(r"第[一二三四五六七八九十]+次(?:修正|修订)", label or ""):
            return 2
        if label in ("修订", "修正"):
            return 1
        return 0

    by_date: dict[str, dict] = {}
    for history in histories:
        for event in history:
            date = event.get("date") or ""
            if not date:
                continue
            existing = by_date.get(date)
            if existing is None:
                by_date[date] = dict(event)
                continue
            better = rank(event.get("label", "")) > rank(existing.get("label", ""))
            same_rank = rank(event.get("label", "")) == rank(existing.get("label", ""))
            if better or (same_rank and len(event.get("detail", "")) > len(existing.get("detail", ""))):
                by_date[date] = dict(event)
    return [by_date[d] for d in sorted(by_date)]


def plan_events(group_entries: list[dict]) -> list[dict]:
    """镜像 normalize_law_versions.py 的事件对齐：本组原件日期对齐到最近的公布说明事件。"""
    if any(entry.get("draft") for entry in group_entries):
        dates = sorted({entry["doc_date"] for entry in group_entries if entry["doc_date"]})
        return [
            {
                "date": date,
                "label": "征求意见稿",
                "detail": "公开征求意见稿（非正式通过文本）",
                "synthetic": True,
            }
            for date in dates
        ]
    events = merge_histories([entry["history"] for entry in group_entries])
    row_dates = sorted({entry["doc_date"] for entry in group_entries if entry["doc_date"]})
    if not events:
        fallback = [
            {
                "date": row_date,
                "label": "制定",
                "detail": "按原件公布日期登记（原件未含公布说明）",
                "synthetic": True,
            }
            for row_date in row_dates
        ]
        return mo.unify_history_labels(fallback)
    by_date = {e["date"]: e for e in events}
    locked = {d for d in row_dates if d in by_date}
    snapped: set[str] = set()
    for row_date in row_dates:
        if row_date in by_date:
            continue
        candidates = [e for e in events if e["date"] not in locked and e["date"] not in snapped]
        parsed = [
            (abs((date_cls.fromisoformat(row_date) - date_cls.fromisoformat(e["date"])).days), e)
            for e in candidates
            if e.get("date")
        ]
        if parsed and min(parsed, key=lambda item: item[0])[0] <= 366:
            _, best = min(parsed, key=lambda item: item[0])
            original_date = best["date"]
            snapped.add(original_date)
            best["date"] = row_date
            best["detail"] = (best.get("detail") or "") + f"（公布说明日期 {original_date}，原件公布日期 {row_date}）"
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
    return mo.unify_history_labels(events)


def build_note_content(
    *, title: str, file_name: str, date: str, issuer: str, effective: str, body: str,
    seq: int, level: str, status: str, notes_line: str, ext: str,
) -> str:
    lines = [
        f"> 法条查询 · 法律原件 ｜ 来源：用户录入（2026-12-29 录入3） ｜ 原件文件名：{file_name}",
        ">",
        f"> 本笔记由原件 {ext.lstrip('.').upper()} 自动识别生成；点击右下角下载按钮可获取原件。",
        "",
        f"# {title}",
        "",
        "| 字段 | 内容 |",
        "| --- | --- |",
        f"| 统一编号 | ORIG-{seq:03d} |",
        "| 法域 | 中国 |",
        f"| 效力层级 | {level} |",
        f"| 发布机关 | {issuer or '未知'} |",
        f"| 公布 / 施行 | {date or '未知'} / {effective or '未知'} |",
        f"| 时效状态 | {status} |",
        "| 文件形态 | 法律原件 |",
        "| 主标签 / 主题 | 法律原件 |",
        "| 收录库 | 用户录入原件库（录入3） |",
        "| 全文情况 | 全文 |",
        f"| 原件文件 | {file_name} |",
        "",
        "## 要点 / 要旨",
        "",
        notes_line,
        "",
        "## 条文全文",
        "",
        body if body else "（原件未包含可识别的「第X条」正文，请下载原件查看。）",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    started = time.time()

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    rows = [dict(r) for r in cur.execute("select * from law_originals")]
    bases = [dict(r) for r in cur.execute("select id,name,dir_name from knowledge_local_bases")]
    bmap = {b["id"]: b for b in bases}
    user = cur.execute("select id,tenant_id,email from users where email='lopei20020126@gmail.com'").fetchone()
    user_id, tenant_id = user["id"], user["tenant_id"]
    roles = [r[0] for r in cur.execute("select r.code from roles r join user_roles ur on ur.role_id=r.id where ur.user_id=?", (user_id,))]
    tenant_dir = next(p for p in KNOWLEDGE.iterdir() if p.is_dir())
    user_dir = next(p for p in tenant_dir.iterdir() if p.is_dir())
    by_hash = {r["sha256"]: r for r in rows}
    by_base = defaultdict(list)
    for row in rows:
        by_base[row["base_title"]].append(row)

    main_notes: dict[str, dict] = {}
    for note in cur.execute(
        """select n.id,n.kb_id,n.title,n.folder,n.tags,n.content from knowledge_notes n
           join knowledge_local_bases b on b.id=n.kb_id
           where b.name like '法条查询 · %' and b.name not like '%法律原件%'"""
    ):
        main_notes.setdefault(note["title"], dict(note))

    files = [
        p for p in sorted(SOURCE.iterdir())
        if p.is_file() and not p.name.startswith("~$") and p.suffix.lower() in (".doc", ".docx")
    ]
    grouped: dict[str, list[Path]] = defaultdict(list)
    for path in files:
        grouped[hashlib.sha256(path.read_bytes()).hexdigest()].append(path)
    chosen: list[Path] = []
    skipped: list[tuple[str, str]] = []
    for sha, group in grouped.items():
        # 优先选没有「 (1)」副本后缀、文件名更规范的一份
        ranked = sorted(group, key=lambda p: (1 if re.search(r"\(\d+\)$", p.stem) else 0, len(p.name), p.name))
        canonical = ranked[0]
        chosen.append(canonical)
        for other in ranked[1:]:
            skipped.append((other.name, f"批内重复：与 {canonical.name} SHA-256 相同"))
    for p in sorted(SOURCE.iterdir()):
        if p.is_file() and p.name.startswith("~$"):
            skipped.append((p.name, "Office 临时锁文件"))
    chosen.sort(key=lambda p: p.name)

    tmp = Path(tempfile.mkdtemp(prefix="idca-luru3-"))
    entries: list[dict] = []
    for index, path in enumerate(chosen, start=1):
        raw = path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        if sha in by_hash:
            skipped.append((path.name, f"已在库：{by_hash[sha]['file_name']}"))
            continue
        stem = clean_stem(path)
        match = re.match(r"^(.*?)_(\d{8})$", stem)
        base = (match.group(1) if match else stem).strip().rstrip("_").strip()
        file_date = iso_digits(match.group(2)) if match else ""
        parse_path = path
        if path.suffix.lower() == ".doc":
            parse_path = mo.convert_doc(path, tmp)
        parsed = mo.parse_docx_source(parse_path, path.name)
        history = mo.parse_history_events(parsed["promulgation"])
        doc_date = file_date or parsed["pub_from_line"]
        draft = "反网络暴力法" in path.name and "征求意见稿" in path.name
        if draft:
            base = DRAFT_TITLE
        entries.append(
            {
                "source": path,
                "file_name": path.name,
                "sha": sha,
                "raw_size": len(raw),
                "ext": path.suffix.lower(),
                "base": base,
                "doc_date": doc_date,
                "issuer_parsed": parsed["issuer"],
                "effective_parsed": parsed["effective"],
                "body": parsed["body"],
                "promulgation": parsed["promulgation"],
                "history": history,
                "draft": draft,
            }
        )
        if index % 10 == 0 or index == len(chosen):
            print(f"  parsed {index}/{len(chosen)}", flush=True)

    groups: dict[str, list[dict]] = defaultdict(list)
    for entry in entries:
        groups[entry["base"]].append(entry)

    # 元数据：优先沿用同步主笔记的 效力层级/发布机关/文件夹/主题标签；新 2026 法规按解析结果推断。
    for entry in entries:
        if entry["draft"]:
            main = main_notes.get(DRAFT_TITLE)
            if main:
                entry["doc_date"] = (
                    entry["doc_date"]
                    or meta_value(main["content"], "公布 / 施行").split(" / ")[0].strip()
                )

    for base, group_entries in groups.items():
        events = plan_events(group_entries)
        for entry in group_entries:
            main = main_notes.get(base)
            if entry["draft"]:
                main = main_notes.get(DRAFT_TITLE)
            entry["events"] = events
            entry["main"] = main
            if entry["draft"]:
                entry["doc_date"] = entry["doc_date"] or (meta_value(main["content"], "公布 / 施行").split(" / ")[0] if main else "")
                entry["issuer"] = meta_value(main["content"], "发布机关") if main else "国家互联网信息办公室（会同有关部门起草）"
                entry["level"] = meta_value(main["content"], "效力层级") if main else "法律"
                entry["folder"] = main["folder"] if main else "中国/法律"
                entry["effective"] = ""
                y, m, d = (int(part) for part in entry["doc_date"].split("-"))
                entry["promulgation_out"] = f"（{y}年{m}月{d}日公布　{entry['issuer']}）"
                entry["promulgation_source"] = "同步主笔记元数据"
            elif main:
                entry["issuer"] = meta_value(main["content"], "发布机关") or entry["issuer_parsed"]
                entry["level"] = meta_value(main["content"], "效力层级") or "地方性法规"
                entry["folder"] = main["folder"] or f"中国/{entry['level']}"
                effective = entry["effective_parsed"]
                entry["effective"] = effective if effective and entry["doc_date"] and effective >= entry["doc_date"] else ""
                entry["promulgation_out"] = entry["promulgation"].strip()
                entry["promulgation_source"] = "原件公布说明" if entry["promulgation"].strip() else "待生成（按元数据）"
            else:
                issuer = entry["issuer_parsed"]
                if not issuer and base in ("网络数据安全管理条例", "政务数据共享条例"):
                    issuer = "国务院"
                if issuer in ("全国人大常委会", "全国人民代表大会") or base.startswith("全国人民代表大会常务委员会"):
                    level, folder = "法律", "中国/法律"
                elif issuer == "国务院":
                    level, folder = "行政法规", "中国/行政法规"
                else:
                    level, folder = "地方性法规", "中国/地方性法规"
                    if not issuer:
                        raise RuntimeError(f"无法识别制定机关：{entry['file_name']}")
                entry["issuer"] = issuer
                entry["level"] = level
                entry["folder"] = folder
                effective = entry["effective_parsed"]
                entry["effective"] = effective if effective and entry["doc_date"] and effective >= entry["doc_date"] else ""
                entry["promulgation_out"] = entry["promulgation"].strip()
                entry["promulgation_source"] = "原件公布说明" if entry["promulgation"].strip() else "待生成（按元数据）"
            entry["status"] = "征求意见稿" if entry["draft"] else "现行"
            entry["effective"] = entry["effective"] or ""
            entry["issuer"] = entry["issuer"] or ""
            if not entry["doc_date"]:
                raise RuntimeError(f"无法确定公布日期：{entry['file_name']}")

        for entry in group_entries:
            event = next((e for e in events if e["date"] == entry["doc_date"]), None)
            if entry["draft"]:
                entry["title"] = entry["base"]
                entry["label"] = "征求意见稿"
                entry["version_position"] = 1
                entry["version_total"] = 1
            else:
                if event is None:
                    raise RuntimeError(f"沿革事件未对齐：{entry['file_name']} {entry['doc_date']} vs {[e['date'] for e in events]}")
                entry["label"] = event["label"]
                if len(events) > 1:
                    entry["title"] = f"{entry['base']}（{entry['doc_date'][:4]}年{event['label']}）"
                else:
                    entry["title"] = entry["base"]
                entry["version_position"] = [e["date"] for e in events].index(event["date"]) + 1
                entry["version_total"] = len(events)

        # 目标原件库：已有的原组沿用；新导入按层级分流
        for entry in group_entries:
            group_rows = by_base.get(entry["base"], [])
            if group_rows:
                bid = group_rows[0]["note_id"].split(":", 2)[1]
                target = bmap[bid]
            elif entry["level"] in ("法律", "行政法规"):
                target = next(b for b in bases if b["name"] == "法条查询 · 法律原件（二）")
            else:
                target = next(b for b in bases if b["name"] == "法条查询 · 法律原件（三）")
            entry["target_base"] = target

    # 统一编号 ORIG-xxx：从原件库现有 Markdown 编号继续
    max_seq = 0
    for base in bases:
        if not base["name"].startswith("法条查询 · 法律原件"):
            continue
        base_dir = user_dir / base["dir_name"]
        if not base_dir.exists():
            continue
        for path in base_dir.rglob("*.md"):
            found = re.search(r"^\|\s*统一编号\s*\|\s*ORIG-(\d+)\s*\|", path.read_text(encoding="utf-8"), re.M)
            if found:
                max_seq = max(max_seq, int(found.group(1)))
    entries.sort(key=lambda e: (e["target_base"]["name"], e["folder"], e["doc_date"], e["base"], e["file_name"]))
    for seq, entry in enumerate(entries, start=max_seq + 1):
        entry["seq"] = seq
        entry["note_id"] = None
        main = entry["main"]
        extras: list[str] = []
        if main:
            main_tags = json.loads(main["tags"] or "[]") if isinstance(main["tags"], str) else (main["tags"] or [])
            for tag in main_tags:
                if tag in STATUS_TAGS or tag in ("法条查询", "法律原件", "中国", "目录", "全文"):
                    continue
                if tag not in extras:
                    extras.append(tag)
        tags = ["法条查询", "法律原件", "中国", entry["level"], entry["status"], "全文"]
        for tag in extras:
            if tag not in tags:
                tags.append(tag)
        entry["tags"] = tags
        if entry["draft"]:
            notes_line = (
                f"公开征求意见稿（{entry['doc_date']} 发布）；非正式通过文本；"
                f"公布日期沿用同步主笔记元数据，原件文件名未标注日期。"
            )
        elif entry["version_total"] > 1:
            notes_line = (
                f"原件版本：{entry['doc_date']} 公布（{entry['label']}，第 {entry['version_position']}/{entry['version_total']} 版）；"
                f"来源：用户录入（2026-12-29 录入3）。"
            )
        else:
            notes_line = f"原件版本：{entry['doc_date']}；来源：用户录入（2026-12-29 录入3）。"
        entry["notes_line"] = notes_line
        entry["content"] = build_note_content(
            title=entry["title"], file_name=entry["file_name"], date=entry["doc_date"],
            issuer=entry["issuer"], effective=entry["effective"], body=entry["body"], seq=seq,
            level=entry["level"], status=entry["status"], notes_line=notes_line, ext=entry["ext"],
        )

    # 预先校验：目标库/标题不得冲突
    existing_titles: set[tuple[str, str]] = set()
    for note in cur.execute(
        """select b.id as base_id,n.title from knowledge_notes n join knowledge_local_bases b on b.id=n.kb_id
           where b.name like '法条查询 · 法律原件%'"""
    ):
        existing_titles.add((note["base_id"], note["title"]))
    planned: set[tuple[str, str]] = set()
    for entry in entries:
        key = (entry["target_base"]["id"], entry["title"])
        if key in existing_titles:
            raise RuntimeError(f"目标原件笔记已存在：{entry['target_base']['name']} / {entry['title']}")
        if key in planned:
            raise RuntimeError(f"本批计划标题冲突：{entry['title']}")
        planned.add(key)

    print(f"source files={len(files)}, unique={len(chosen)}, planned_new={len(entries)}, skipped={len(skipped)}")
    for name, why in skipped:
        print(f"  [skip] {name}: {why}")
    print("plan:")
    for entry in entries:
        flags = " [征求意见稿]" if entry["draft"] else ""
        print(
            f"  ORIG-{entry['seq']:03d} | {entry['source'].name} | {entry['level']} | {entry['issuer']} | "
            f"{entry['doc_date']} | {entry['title']}{flags} | {entry['target_base']['name']}/{entry['folder']} | "
            f"eff={entry['effective'] or '-'} | hist={[(e['date'], e['label']) for e in entry['events']]} | "
            f"prom={entry['promulgation_source']}"
        )
    print(f"plan ready in {time.time() - started:.1f}s")

    if not args.apply:
        (ROOT / "var" / "law-luru3-import-plan.json").write_text(
            json.dumps(
                {
                    "planned_new": len(entries),
                    "skipped": skipped,
                    "entries": [
                        {
                            "seq": e["seq"], "source": e["source"].name, "title": e["title"], "base": e["base"],
                            "doc_date": e["doc_date"], "issuer": e["issuer"], "level": e["level"],
                            "folder": e["folder"], "effective": e["effective"], "label": e["label"],
                            "version_position": e["version_position"], "version_total": e["version_total"],
                            "target_base": e["target_base"]["name"], "promulgation_source": e["promulgation_source"],
                            "events": e["events"], "draft": e["draft"],
                        }
                        for e in entries
                    ],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        con.close()
        return

    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    backup_dir = ROOT / "var" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    db_backup = backup_dir / f"idca-before-luru3-{stamp}.db"
    shutil.copy2(DB, db_backup)
    orig_backup = backup_dir / f"knowledge-originals-before-luru3-{stamp}.zip"
    with zipfile.ZipFile(orig_backup, "w", zipfile.ZIP_DEFLATED) as archive:
        for base in bases:
            if not base["name"].startswith("法条查询 · 法律原件"):
                continue
            base_dir = user_dir / base["dir_name"]
            if not base_dir.exists():
                continue
            for path in base_dir.rglob("*"):
                if path.is_file():
                    archive.write(path, arcname=str(path.relative_to(user_dir)))
    archive_dir = ROOT / "var" / "archive" / "law-originals-source" / "补充-20261229-录入3"
    archive_dir.mkdir(parents=True, exist_ok=True)
    for entry in entries:
        shutil.copy2(entry["source"], archive_dir / entry["source"].name)

    token, _ = create_access_token(user_id=user_id, tenant_id=tenant_id, roles=roles)
    headers = {"Authorization": f"Bearer {token}"}
    report_new: list[dict] = []

    async def run_import() -> None:
        async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", timeout=httpx.Timeout(300.0)) as client:
            api_bases = (await client.get("/api/v1/knowledge/workspace/bases", headers=headers)).json()["data"]["items"]
            by_api_name = {b["name"]: b for b in api_bases}
            for number, entry in enumerate(entries, start=1):
                target = entry["target_base"]
                base_id = by_api_name[target["name"]]["id"]
                payload = {
                    "notes": [
                        {
                            "title": entry["title"],
                            "folder": entry["folder"],
                            "content": entry["content"],
                            "tags": entry["tags"],
                            "aliases": [],
                        }
                    ],
                    "overwrite": False,
                }
                response = await client.post(
                    f"/api/v1/knowledge/workspace/bases/{base_id}/notes/import",
                    headers=headers,
                    json=payload,
                    timeout=300,
                )
                response.raise_for_status()
                created = response.json()["data"].get("created", [])
                if not created:
                    raise RuntimeError(f"笔记未创建（可能标题重复）：{entry['title']} | {response.text[:300]}")
                note_id = created[0]["id"]
                entry["note_id"] = note_id
                row_id = str(uuid.uuid4())
                cur.execute(
                    """insert into law_originals
                    (id,tenant_id,user_id,title,base_title,file_name,ext,mime,sha256,size_bytes,doc_date,note_id,history_json,promulgation_text,content)
                    values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        row_id, tenant_id, user_id, entry["base"], entry["base"], entry["file_name"],
                        entry["ext"], MIME_DOC if entry["ext"] == ".doc" else MIME_DOCX, entry["sha"],
                        entry["raw_size"], entry["doc_date"], note_id,
                        json.dumps(entry["events"], ensure_ascii=False), entry["promulgation_out"],
                        sqlite3.Binary(entry["source"].read_bytes()),
                    ),
                )
                con.commit()
                report_new.append(
                    {
                        "row_id": row_id, "seq": entry["seq"], "source": entry["source"].name,
                        "title": entry["title"], "base": entry["base"], "doc_date": entry["doc_date"],
                        "note_id": note_id, "base_name": target["name"], "folder": entry["folder"],
                        "level": entry["level"], "issuer": entry["issuer"], "label": entry["label"],
                        "version_position": entry["version_position"], "version_total": entry["version_total"],
                        "effective_date": entry["effective"], "promulgation_source": entry["promulgation_source"],
                        "draft": entry["draft"],
                    }
                )
                print(f"  [{number}/{len(entries)}] created {entry['title']} → {note_id}", flush=True)

    asyncio.run(run_import())
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": str(SOURCE),
        "source_files": len(files),
        "unique_files": len(chosen),
        "new_originals": len(entries),
        "skipped": skipped,
        "db_backup": str(db_backup),
        "originals_markdown_backup": str(orig_backup),
        "archive_dir": str(archive_dir),
        "items": report_new,
    }
    (ROOT / "var" / "law-luru3-import-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    con.close()
    print(f"DONE new={len(report_new)} skipped={len(skipped)} db_backup={db_backup} archive={archive_dir}")


if __name__ == "__main__":
    main()
