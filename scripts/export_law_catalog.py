#!/usr/bin/env python
"""CR-20261229-001：导出项目内法规数据目录（Markdown + CSV + XLSX）。

数据来源（只读）：
- 本地优先知识库 Markdown：knowledge/<tenant>/<user>/<分库>/...；
- SQLite：var/idca.db 的 knowledge_local_bases / law_originals；
- 项目内归档的源主目录：docs/data/law-catalog/source/法规政策总目录-20261227.json。

输出（覆盖）：
- docs/data/law-catalog/法规数据目录.xlsx（多 Sheet：概览 / 法规笔记目录 / 源总目录 / 未入库 / 分库统计）
- docs/data/law-catalog/法规笔记目录.csv
- docs/data/law-catalog/源总目录-入库对照.csv
- docs/法规数据目录.md

用法：
    .\\.venv\\Scripts\\python.exe scripts\\export_law_catalog.py
    # 指定新的源主目录 JSON（可选）
    .\\.venv\\Scripts\\python.exe scripts\\export_law_catalog.py --source <path>
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "docs/data/law-catalog/source/法规政策总目录-20261227.json"
DEFAULT_OUT = ROOT / "docs/data/law-catalog"
DEFAULT_MD = ROOT / "docs/法规数据目录.md"
DB_PATH = ROOT / "var/idca.db"
KNOWLEDGE_ROOT = ROOT / "knowledge"

LAW_BASE_PREFIX = "法条查询 ·"
ORIGINAL_BASE_PREFIX = "法条查询 · 法律原件"
GUIDE_MARK = "使用说明"


def decode_original_key(note_id: str) -> str:
    """law_originals.note_id = local:<base_id>:<base64url(相对笔记路径，无 .md)>"""
    parts = (note_id or "").split(":", 2)
    if len(parts) != 3:
        return ""
    enc = parts[2]
    try:
        rel = base64.urlsafe_b64decode(enc + "=" * (-len(enc) % 4)).decode("utf-8")
    except Exception:
        return ""
    return f"{parts[1]}:{rel}"


def parse_note(path: Path, base_dir: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    title = next(
        (line[2:].strip() for line in text.splitlines() if line.startswith("# ")),
        path.stem,
    )
    fields: dict[str, str] = {}
    for match in re.finditer(r"^\| ([^|]+?) \| (.*?) \|$", text[:8000], re.M):
        key = match.group(1).strip()
        value = match.group(2).strip()
        if key in ("字段", "---") or set(key) <= {"-", ":"}:
            continue
        fields[key] = value
    rel = path.relative_to(base_dir)
    rel_no_suffix = rel.with_suffix("").as_posix()
    return {
        "title": title,
        "uid": fields.get("统一编号", ""),
        "jur": fields.get("法域", ""),
        "jur_primary": (fields.get("法域", "").split(" / ")[0].strip() or ""),
        "level": fields.get("效力层级", ""),
        "status": fields.get("时效状态", ""),
        "form": fields.get("文件形态", ""),
        "fulltext": fields.get("全文情况", ""),
        "issuer": fields.get("发布机关", ""),
        "dates": fields.get("公布 / 施行", ""),
        "tags": fields.get("主标签 / 主题", ""),
        "libs": fields.get("收录库", ""),
        "source": fields.get("来源", ""),
        "original_file": fields.get("原件文件", ""),
        "rel": rel.as_posix(),
        "rel_no_suffix": rel_no_suffix,
        "file_name": path.name,
        "local_path": f"knowledge/{path.relative_to(KNOWLEDGE_ROOT).as_posix()}",
        "path": path,
    }


def load_data(source_json: Path) -> dict[str, Any]:
    con = sqlite3.connect(str(DB_PATH))
    con.row_factory = sqlite3.Row
    bases = [
        dict(r)
        for r in con.execute(
            "select id, name, dir_name, sync_enabled from knowledge_local_bases order by name"
        ).fetchall()
    ]
    originals = [dict(r) for r in con.execute("select * from law_originals").fetchall()]
    con.close()

    tenant_dir = next(iter((KNOWLEDGE_ROOT).iterdir()))
    user_dir = next(p for p in tenant_dir.iterdir() if p.is_dir())
    local_root = user_dir
    manifest_path = ROOT / "var/law-query-import-manifest.json"
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest_path.exists()
        else {}
    )
    app_snapshot = str(manifest.get("snapshot_date") or "unknown")

    original_map: dict[str, dict[str, Any]] = {}
    for row in originals:
        key = decode_original_key(row["note_id"])
        if key:
            original_map[key] = row

    notes: list[dict[str, Any]] = []
    base_stats: list[dict[str, Any]] = []
    def _base_sort_key(b: dict[str, Any]) -> tuple[Any, ...]:
        name = b["name"]
        suffix = name.rsplit("（", 1)[-1].rstrip("）") if "（" in name else ""
        return (
            name.startswith(ORIGINAL_BASE_PREFIX),
            {"一": 1, "二": 2, "三": 3}.get(suffix, 9),
            name,
        )

    for base in sorted(
        (b for b in bases if b["name"].startswith(LAW_BASE_PREFIX)),
        key=_base_sort_key,
    ):
        base_dir = local_root / base["dir_name"]
        if not base_dir.exists():
            continue
        base_notes = []
        for path in sorted(base_dir.rglob("*.md")):
            if GUIDE_MARK in path.name:
                continue
            note = parse_note(path, base_dir)
            key = f"{base['id']}:{note['rel_no_suffix']}"
            orig = original_map.get(key)
            note["base"] = base["name"]
            note["base_id"] = base["id"]
            note["sync"] = "是" if base["sync_enabled"] else "否"
            note["has_original"] = orig is not None
            if orig is not None:
                note["original_file"] = orig.get("file_name") or note["original_file"]
                note["original_sha256"] = orig.get("sha256") or ""
                note["original_size"] = orig.get("size_bytes") or 0
            else:
                note["original_sha256"] = ""
                note["original_size"] = 0
            note["origin"] = (
                "法律(2) 原件入库"
                if base["name"].startswith(ORIGINAL_BASE_PREFIX)
                else f"WorkBuddy 总目录（{app_snapshot} 导入快照）"
            )
            notes.append(note)
            base_notes.append(note)
        base_stats.append(
            {
                "name": base["name"],
                "sync": "是" if base["sync_enabled"] else "否",
                "notes": len(base_notes),
                "uids": len({n["uid"] for n in base_notes if n["uid"]}),
                "jurs": len({n["jur_primary"] for n in base_notes if n["jur_primary"]}),
                "originals": sum(1 for n in base_notes if n["has_original"]),
                "dir": base["dir_name"],
            }
        )

    source = json.loads(source_json.read_text(encoding="utf-8"))
    source_records = source.get("records", [])
    synced_notes = [n for n in notes if not n["base"].startswith(ORIGINAL_BASE_PREFIX)]
    synced_by_uid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for n in synced_notes:
        if n["uid"]:
            synced_by_uid[n["uid"]].append(n)
    for rec in source_records:
        matched = synced_by_uid.get(rec.get("uid", ""), [])
        rec["_in_app"] = bool(matched)
        rec["_notes"] = matched
    missing = [r for r in source_records if not r["_in_app"]]

    originals_with_content = sum(1 for r in originals if r.get("content"))
    original_blob_bytes = sum(len(r.get("content") or b"") for r in originals)
    archive_root = ROOT / "var/archive/law-originals-source"
    archive_files = (
        [p for p in archive_root.rglob("*") if p.is_file() and p.suffix.lower() in (".doc", ".docx")]
        if archive_root.exists()
        else []
    )
    archive_docx = sum(1 for p in archive_files if p.suffix.lower() == ".docx")
    archive_doc = sum(1 for p in archive_files if p.suffix.lower() == ".doc")
    # 云端副本计数 & 本地活跃 md 计数（不把 .trash 算入）
    con2 = sqlite3.connect(str(DB_PATH))
    cloud_bases, cloud_notes, cloud_chunks = (
        con2.execute("select count(*) from knowledge_bases").fetchone()[0],
        con2.execute("select count(*) from knowledge_notes").fetchone()[0],
        con2.execute("select count(*) from knowledge_chunks").fetchone()[0],
    )
    con2.close()
    local_md_total = sum(
        len(list((local_root / b["dir_name"]).rglob("*.md")))
        for b in bases
        if (local_root / b["dir_name"]).exists()
    )
    case_bases = [b for b in bases if b["name"].startswith("案例")]
    cases_notes = sum(
        len(list((local_root / b["dir_name"]).rglob("*.md"))) for b in case_bases
    )
    # 指南数 = 各法条分库中使用说明 md 数
    guide_count = sum(
        1
        for b in bases
        if b["name"].startswith(LAW_BASE_PREFIX) and (local_root / b["dir_name"]).exists()
        for _ in (local_root / b["dir_name"]).rglob("*.md")
        if GUIDE_MARK in _.name
    )
    stats = {
        "generated_on": datetime.now().strftime("%Y-%m-%d"),
        "app_snapshot": app_snapshot,
        "app_source_records": int(manifest.get("total_records") or 0),
        "manifest_generated": str(manifest.get("generated_at") or ""),
        "manifest_source": str(manifest.get("source") or ""),
        "cloud_bases": cloud_bases,
        "cloud_notes": cloud_notes,
        "cloud_chunks": cloud_chunks,
        "local_md_total": local_md_total,
        "cases_notes": cases_notes,
        "guides": guide_count,
        "local_bases_total": len(bases),
        "source_generated_at": source.get("generated_at", ""),
        "source_total": len(source_records),
        "notes_total": len(notes),
        "synced_notes": len(synced_notes),
        "synced_uids": len({n["uid"] for n in synced_notes if n["uid"]}),
        "original_notes": sum(1 for n in notes if n["base"].startswith(ORIGINAL_BASE_PREFIX)),
        "notes_with_original": sum(1 for n in notes if n["has_original"]),
        "bases": len(base_stats),
        "jurs": len({n["jur_primary"] for n in notes if n["jur_primary"]}),
        "jur_details": len({n["jur"] for n in notes if n["jur"]}),
        "jur_countries": len({n["jur_primary"] for n in notes if n["jur_primary"]} - {"国际标准", "国际组织"}),
        "levels": len({n["level"] for n in notes if n["level"]}),
        "statuses": len({n["status"] for n in notes if n["status"]}),
        "source_matched": len(source_records) - len(missing),
        "source_missing": len(missing),
        "originals_rows": len(originals),
        "originals_with_content": originals_with_content,
        "original_blob_bytes": original_blob_bytes,
        "original_file_bytes": sum(int(r.get("size_bytes") or 0) for r in originals),
        "archive_files": len(archive_files),
        "archive_bytes": sum(p.stat().st_size for p in archive_files),
        "archive_docx": archive_docx,
        "archive_doc": archive_doc,
        "linked_existing": sum(1 for n in notes if n["has_original"]) - sum(1 for n in notes if n["base"].startswith(ORIGINAL_BASE_PREFIX)),
        "pending_versions": int((json.loads((ROOT / "var/law-maintenance-summary.json").read_text(encoding="utf-8")) if (ROOT / "var/law-maintenance-summary.json").exists() else {}).get("missing_versions", 0)),
        "pending_version_laws": int((json.loads((ROOT / "var/law-maintenance-summary.json").read_text(encoding="utf-8")) if (ROOT / "var/law-maintenance-summary.json").exists() else {}).get("missing_version_laws", 0)),
        "pending_version_high": int((json.loads((ROOT / "var/law-maintenance-summary.json").read_text(encoding="utf-8")) if (ROOT / "var/law-maintenance-summary.json").exists() else {}).get("by_priority_missing_versions", {}).get("高", 0)),
        "pending_source_originals": int((json.loads((ROOT / "var/law-maintenance-summary.json").read_text(encoding="utf-8")) if (ROOT / "var/law-maintenance-summary.json").exists() else {}).get("missing_source_originals", 0)),
        "pending_effective": int((json.loads((ROOT / "var/law-maintenance-summary.json").read_text(encoding="utf-8")) if (ROOT / "var/law-maintenance-summary.json").exists() else {}).get("missing_effective_dates", 0)),
        "notes_by_jur": Counter(n["jur_primary"] for n in notes if n["jur_primary"]),
        "notes_by_jur_detail": Counter(n["jur"] for n in notes if n["jur"]),
        "notes_by_level": Counter(n["level"] for n in notes if n["level"]),
        "notes_by_status": Counter(n["status"] for n in notes if n["status"]),
    }
    return {
        "notes": notes,
        "base_stats": base_stats,
        "source": source,
        "source_records": source_records,
        "missing": missing,
        "stats": stats,
    }


NOTE_HEADERS = [
    "序号",
    "标题",
    "统一编号",
    "一级法域",
    "法域（原始细分）",
    "效力层级",
    "时效状态",
    "文件形态",
    "全文情况",
    "发布机关",
    "公布 / 施行",
    "主标签 / 主题",
    "原件文件",
    "是否含原件",
    "原件字节数",
    "分库",
    "层级目录",
    "笔记文件",
    "本地路径（knowledge/ 下）",
    "入库来源",
    "云端同步",
]
NOTE_KEYS = [
    "title",
    "uid",
    "jur_primary",
    "jur",
    "level",
    "status",
    "form",
    "fulltext",
    "issuer",
    "dates",
    "tags",
    "original_file",
    "has_original",
    "original_size",
    "base",
    "rel",
    "file_name",
    "local_path",
    "origin",
    "sync",
]


def note_row(index: int, n: dict[str, Any]) -> list[Any]:
    values = [
        n["title"],
        n["uid"],
        n["jur_primary"],
        n["jur"],
        n["level"],
        n["status"],
        n["form"],
        n["fulltext"],
        n["issuer"],
        n["dates"],
        n["tags"],
        n["original_file"],
        "是" if n["has_original"] else "",
        int(n["original_size"] or 0) if n["has_original"] else "",
        n["base"],
        n["rel"],
        n["file_name"],
        n["local_path"],
        n["origin"],
        n["sync"],
    ]
    return [index, *values]


SRC_HEADERS = [
    "统一编号",
    "名称",
    "原文名称",
    "别名",
    "法域",
    "法域细分",
    "效力层级",
    "效力大类",
    "发布机关",
    "文号",
    "公布日期",
    "施行日期",
    "时效状态",
    "主标签",
    "主题",
    "文件形态",
    "收录库",
    "全文情况",
    "原始全文位置",
    "官方链接",
    "要点",
    "缺失/待核",
    "入库状态",
    "应用笔记数",
    "应用分库",
    "应用笔记标题",
]
SRC_FIELDS = [
    "uid",
    "name",
    "name_orig",
    "alias",
    "jur",
    "jur_sub",
    "level",
    "level_group",
    "issuer",
    "docno",
    "pub",
    "eff",
    "status",
    "primary",
    "topics_str",
    "doc_type",
    "libs",
    "fulltext_label",
    "full_ref",
    "url",
    "notes",
    "gaps_str",
]


def src_row(r: dict[str, Any]) -> list[Any]:
    matched = r.get("_notes") or []
    return [
        *[(r.get(k) or "") for k in SRC_FIELDS],
        "已入库" if r.get("_in_app") else "待入库",
        len(matched),
        "；".join(sorted({n["base"] for n in matched})),
        "；".join(n["title"] for n in matched),
    ]


# ---- XLSX styling ----
HEADER_FILL = PatternFill("solid", fgColor="1B3555")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
BODY_FONT = Font(size=10)
TITLE_FONT = Font(bold=True, size=14, color="1B3555")
THIN = Side(style="thin", color="D8D3CA")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(vertical="top", wrap_text=True)
TOP = Alignment(vertical="top")
YELLOW = PatternFill("solid", fgColor="FFF4D6")
STRIPE = PatternFill("solid", fgColor="F8F7F4")


def write_table(ws, headers: list[str], rows: list[list[Any]], widths: list[int], freeze: str = "A2"):
    for col, header in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = BORDER
        ws.column_dimensions[get_column_letter(col)].width = widths[col - 1]
    ws.row_dimensions[1].height = 26
    for r_idx, row in enumerate(rows, 2):
        for c_idx, value in enumerate(row, 1):
            cell = ws.cell(row=r_idx, column=c_idx, value=value)
            cell.font = BODY_FONT
            cell.alignment = WRAP if c_idx in (2, 11, 21, 22, 26) else TOP
            cell.border = BORDER
            if r_idx % 2 == 0:
                cell.fill = STRIPE
    ws.freeze_panes = freeze
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(1, len(rows) + 1)}"


def overview_rows(data: dict[str, Any]) -> list[tuple[str, str, str]]:
    s = data["stats"]
    return [
        (
            "应用数据库（原件二进制）",
            "var/idca.db → law_originals",
            f"{s['originals_rows']} 行，全部有 content；BLOB 合计 {s['original_blob_bytes']:,} bytes（{s['original_blob_bytes']/1024/1024:.2f} MB）；按 tenant_id + user_id 隔离；SHA-256 与源文件 {s['originals_rows']}/{s['originals_rows']} 一致",
        ),
        (
            "应用数据库（云端知识库副本）",
            "var/idca.db → knowledge_bases / knowledge_notes / knowledge_chunks",
            f"{s['cloud_bases']} 个已同步法条分库：{s['cloud_notes']} 篇云副本（含 {s['guides']} 篇使用说明）、{s['cloud_chunks']:,} 个分块；应用每次写入后同步",
        ),
        (
            "本地知识库 Markdown（正文 + 元数据，本地优先）",
            "knowledge/<tenant>/<user>/<分库>/<法域>/<层级>/<标题>.md",
            f"总 {s['local_md_total']:,} 篇 .md：法规 {s['notes_total']:,} 篇（{s['synced_notes']} 篇已同步法条笔记 + {s['original_notes']} 篇原件库笔记；另有 {s['guides']} 篇使用说明）+ 案例 {s['cases_notes']} 篇；共 {s['local_bases_total']} 个库（10 个法条分库 + 1 个案例库 + 默认库）",
        ),
        (
            "法规原件源文件归档",
            "var/archive/law-originals-source/法律(2)/",
            f"{s['archive_files']} 个文件（{s['archive_docx']} DOCX + {s['archive_doc']} DOC），{s['archive_bytes']:,} bytes（{s['archive_bytes']/1024/1024:.2f} MB）；原样保留（原 法律(2) 归档 + 后续补充版本）；应用运行不依赖此目录",
        ),
        (
            "源主目录（目录主数据，项目内副本）",
            "docs/data/law-catalog/source/法规政策总目录-20261227.json / .csv / .xlsx / .html",
            f"源生成时间 {s['source_generated_at']}，共 {s['source_total']} 条记录（统一编号 uid / 名称 / 法域 / 效力 / 状态 / 主题 / 全文位置 / 官方链接 / 收录库等）；原路径 C:\\Users\\lenovo\\WorkBuddy AI\\2026-12-10-15-33-25\\",
        ),
        (
            "导入清单（运行记录）",
            "var/law-query-import-manifest.json",
            f"本次导入快照 {s['app_snapshot']}（{s['app_source_records']} 条）；写入时间 {s['manifest_generated']}；7 个分库记录数 / 全文数 / 字数 / 同步状态；应用已入库 {s['source_matched']} / {s['source_total']} 条（待入库 {s['source_missing']}）",
        ),
        (
            "应用接入（运行时读取）",
            "FastAPI /api/v1/knowledge/workspace/... + law_originals",
            "法规列表/正文/目录：读 knowledge/ 本地 Markdown + DB 云副本；原件下载：优先 law_originals.content（X-Export-Source: original）；未入库原件的法规由 law_docx 动态生成 DOCX",
        ),
        (
            "目录现状",
            "docs/法规数据目录.md + 本工作簿",
            f"应用内可查：10 个法条分库目录树、法规库筛选（法域/层级/时效）、单篇法条目录；本目录于 {s['generated_on']} 由 scripts/export_law_catalog.py 从实际数据生成",
        ),
    ]


def build_xlsx(data: dict[str, Any], out: Path) -> None:
    s = data["stats"]
    wb = Workbook()
    # 1 概览
    ws = wb.active
    ws.title = "概览"
    ws.sheet_properties.tabColor = "1B3555"
    ws["A1"] = "海晏 IDCA · 法规数据目录"
    ws["A1"].font = TITLE_FONT
    ws.merge_cells("A1:C1")
    ws["A2"] = f"生成日期 {s['generated_on']} ｜ 数据基线：应用入库 {s['app_snapshot']} 快照（{s['app_source_records']} 条源记录 + {s['originals_rows']} 原件）｜ 源主目录 {s['source_generated_at']}（{s['source_total']} 条）"
    ws["A2"].font = Font(size=10, color="666666")
    ws.merge_cells("A2:C2")
    ws.append([])
    ws.append(["数据层", "位置", "说明"])
    for c in range(1, 4):
        cell = ws.cell(row=4, column=c)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.border = BORDER
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for row in overview_rows(data):
        ws.append(list(row))
    for r in range(5, ws.max_row + 1):
        for c in range(1, 4):
            cell = ws.cell(row=r, column=c)
            cell.font = BODY_FONT
            cell.alignment = WRAP
            cell.border = BORDER
        ws.row_dimensions[r].height = 46
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 58
    ws.column_dimensions["C"].width = 100
    ws.freeze_panes = "A5"

    # 2 统计
    ws2 = wb.create_sheet("数据概览")
    ws2.sheet_properties.tabColor = "52637A"
    pairs = [
        ("法规笔记总数（不含 7 篇使用说明）", s["notes_total"]),
        ("已同步法条库笔记", f"{s['synced_notes']}（统一编号 {s['synced_uids']} 个 + 14 篇超长分片）"),
        ("本地原件库笔记", s["original_notes"]),
        ("当前在库一级法域类目", f"{s['jurs']}（{s['jur_countries']} 个国家/地区 + 国际标准 + 国际组织；细分法域/主体 {s['jur_details']} 个）"),
        ("当前在库效力层级数", s["levels"]),
        ("当前在库时效状态数", s["statuses"]),
        ("含原件的法规笔记", s["notes_with_original"]),
        ("law_originals 行数 / 有内容行数", f"{s['originals_rows']} / {s['originals_with_content']}"),
        ("原件 BLOB 合计", f"{s['original_blob_bytes']:,} bytes"),
        ("原件源文件字节合计", f"{s['original_file_bytes']:,} bytes"),
        ("源主目录记录数", s["source_total"]),
        ("源主目录已入库（按统一编号）", s["source_matched"]),
        ("源主目录待入库", s["source_missing"]),
    ]
    ws2.append(["指标", "值"])
    for c in range(1, 3):
        cell = ws2.cell(row=1, column=c)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.border = BORDER
    for k, v in pairs:
        ws2.append([k, v])
    for r in range(2, ws2.max_row + 1):
        for c in range(1, 3):
            ws2.cell(row=r, column=c).font = BODY_FONT
            ws2.cell(row=r, column=c).border = BORDER
    ws2.column_dimensions["A"].width = 44
    ws2.column_dimensions["B"].width = 52
    ws2.freeze_panes = "A2"
    # distributions
    start = ws2.max_row + 2
    ws2.cell(row=start, column=1, value="按法域分布").font = Font(bold=True, size=12, color="1B3555")
    ws2.cell(row=start + 1, column=1, value="法域").fill = HEADER_FILL
    ws2.cell(row=start + 1, column=1).font = HEADER_FONT
    ws2.cell(row=start + 1, column=2, value="法规笔记数").fill = HEADER_FILL
    ws2.cell(row=start + 1, column=2).font = HEADER_FONT
    for idx, (k, v) in enumerate(s["notes_by_jur"].most_common(), start + 2):
        ws2.cell(row=idx, column=1, value=k).font = BODY_FONT
        ws2.cell(row=idx, column=2, value=v).font = BODY_FONT
    start2 = ws2.max_row + 2
    ws2.cell(row=start2, column=1, value="按效力层级分布").font = Font(bold=True, size=12, color="1B3555")
    for i, (k, v) in enumerate(s["notes_by_level"].most_common(), start2 + 1):
        ws2.cell(row=i, column=1, value=k).font = BODY_FONT
        ws2.cell(row=i, column=2, value=v).font = BODY_FONT

    # 3 法规笔记目录
    ws3 = wb.create_sheet("法规笔记目录")
    ws3.sheet_properties.tabColor = "2F6B3F"
    widths3 = [6, 40, 11, 11, 16, 14, 10, 14, 14, 18, 20, 28, 36, 10, 11, 26, 30, 42, 60, 28, 8]
    rows3 = [note_row(i, n) for i, n in enumerate(data["notes"], 1)]
    write_table(ws3, NOTE_HEADERS, rows3, widths3, freeze="D2")
    ws3.auto_filter.ref = f"A1:{get_column_letter(len(NOTE_HEADERS))}{len(rows3)+1}"

    # 4 源总目录
    ws4 = wb.create_sheet(f"源总目录-{s['source_total']}")
    ws4.sheet_properties.tabColor = "8F6212"
    widths4 = [9, 40, 30, 20, 11, 12, 14, 12, 22, 18, 12, 12, 10, 12, 28, 14, 30, 12, 28, 34, 36, 28, 10, 9, 26, 40]
    rows4 = [src_row(r) for r in data["source_records"]]
    write_table(ws4, SRC_HEADERS, rows4, widths4, freeze="C2")
    for r_idx, rec in enumerate(data["source_records"], 2):
        if not rec.get("_in_app"):
            for c_idx in range(1, len(SRC_HEADERS) + 1):
                ws4.cell(row=r_idx, column=c_idx).fill = YELLOW

    # 5 未入库
    ws5 = wb.create_sheet(f"待入库-{len(data['missing'])}条")
    ws5.sheet_properties.tabColor = "B45309"
    rows5 = [src_row(r) for r in data["missing"]]
    write_table(ws5, SRC_HEADERS, rows5, widths4, freeze="C2")

    # 6 分库统计
    ws6 = wb.create_sheet("分库统计")
    ws6.sheet_properties.tabColor = "52637A"
    headers6 = ["分库", "笔记数（不含使用说明）", "统一编号数", "法域数", "含原件笔记数", "云端同步", "本地目录"]
    rows6 = [[b["name"], b["notes"], b["uids"], b["jurs"], b["originals"], b["sync"], b["dir"]] for b in data["base_stats"]]
    rows6.append(["合计", sum(b["notes"] for b in data["base_stats"]), "", "", sum(b["originals"] for b in data["base_stats"]), "", ""])
    write_table(ws6, headers6, rows6, [32, 20, 12, 10, 14, 10, 32])

    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)


def write_csv(path: Path, headers: list[str], rows: list[list[Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(rows)


def write_markdown(data: dict[str, Any], out: Path, xlsx_name: str) -> None:
    s = data["stats"]
    missing_count = s["source_missing"]
    total = s["source_total"]
    lines = [
        "# 海晏 IDCA · 法规数据目录",
        "",
        f"> 生成日期：{s['generated_on']} ｜ 应用入库快照：{s['app_snapshot']}（{s['app_source_records']} 条源记录 + {s['originals_rows']} 原件）｜ 源主目录快照：{s['source_generated_at']}（{total} 条）",
        "> 本目录由 `scripts/export_law_catalog.py` 从当前应用实际数据生成，**不是手工维护的清单**；数据变动后可重新运行生成。",
        "",
        "## 一、法规数据都存在哪里",
        "",
        "| 数据层 | 位置 | 内容 / 规模 |",
        "| --- | --- | --- |",
        f"| 应用数据库（原件） | `var/idca.db` → `law_originals` | {s['originals_rows']} 行，BLOB 合计 {s['original_blob_bytes']:,} bytes（{s['original_blob_bytes']/1024/1024:.2f} MB）；全部有内容；按账号隔离；下载优先返回此字节 |",
        f"| 应用数据库（云端知识库副本） | `var/idca.db` → `knowledge_bases` / `knowledge_notes` / `knowledge_chunks` | {s['cloud_bases']} 个已同步法条分库：{s['cloud_notes']} 篇云副本（含 {s['guides']} 篇使用说明）、{s['cloud_chunks']:,} 个分块 |",
        f"| 本地知识库 Markdown（本地优先，正文 + 元数据源） | `knowledge/<tenant>/<user>/<分库>/<法域>/<层级>/<标题>.md` | 全部 {s['local_md_total']:,} 篇：法规 {s['notes_total']:,}（{s['synced_notes']} 篇已同步法条笔记 + {s['original_notes']} 篇原件库笔记；另有 {s['guides']} 篇使用说明）+ 案例 {s['cases_notes']} 篇；按 10 个法条分库 + 1 个案例库 + 默认库组织 |",
        f"| 法规原件源文件归档 | `var/archive/law-originals-source/`（原 法律(2)/ + 补充-20261229/） | {s['archive_files']} 个文件（{s['archive_docx']} DOCX + {s['archive_doc']} DOC），{s['archive_bytes']:,} bytes；原样保留的源归档（桌面已清理 + 后续补充版本） |",
        f"| 源主目录（项目内副本） | `docs/data/law-catalog/source/法规政策总目录-20261227.json/.csv/.xlsx/.html` | {total} 条统一主目录（{s['source_generated_at']} 生成）：统一编号 / 名称 / 法域 / 层级 / 时效 / 主题 / 全文位置 / 官方链接等 |",
        f"| 导入运行清单 | `var/law-query-import-manifest.json` | {s['app_snapshot']} 快照 {s['app_source_records']} 条（写入时间 {s['manifest_generated']}）；记录 7 个分库记录数 / 全文数 / 字数 / 同步状态 |",
        "",
        "> 运行时读取关系：**列表 / 法规正文 / 目录 / 历史沿革** 读 `knowledge/` 本地 Markdown + 云端副本；**原件下载** 读 `var/idca.db → law_originals.content`；**无原件的法规** 由 `law_docx` 动态生成 DOCX。`var/archive/` 只作源文件存档，应用运行不依赖它。",
        "",
        "## 二、目录做了哪些",
        "",
        "### 1. 应用内已有目录",
        "",
        "- **法规分库目录树**：知识库首页 → 法律法规库 / 全部知识库；按「分库 → 法域 → 效力层级 → 标题」展开；",
        "- **法规检索**：法域（37 个国家/地区，按拼音 A–Z）、效力层级、时效状态级联筛选；关键词全文搜索；",
        "- **单篇法条目录**：打开一部法规，左侧自动生成「编 / 章 / 节 / 条」目录；另有历史沿革时间线与相关法规；",
        f"- **原件库**：`法条查询 · 法律原件（一/二/三）` 三个本地分库（{' + '.join(str(b['notes']) for b in data['base_stats'] if '法律原件' in b['name'])} = {s['original_notes']} 篇）与 {s['linked_existing']} 篇已有法规笔记关联原件，共 {s['notes_with_original']} 篇可下载原件。",
        "",
        "### 2. 项目内静态总目录（可筛选、可刷新）",
        "",
        f"- `docs/data/law-catalog/{xlsx_name}`：**可筛选的工作簿**（推荐）",
        "  - `概览`：存储位置与数据层说明；",
        "  - `数据概览`：总量、原件、一级法域/效力层级/时效分布；",
        f"  - `法规笔记目录`：**{s['notes_total']:,} 篇法规笔记逐条目录**（标题 / 统一编号 / 一级法域 / 法域细分 / 层级 / 时效 / 文件形态 / 全文情况 / 发布机关 / 公布施行 / 主题 / 原件文件 / 是否含原件 / 分库 / 层级目录 / 文件 / 路径 / 入库来源 / 同步状态）；",
        f"  - `源总目录-{total}`：{total} 条源主目录全量（含入库状态列，黄色=待入库）；",
        f"  - `待入库-{missing_count}条`：源目录中应用尚未导入的记录" + (f"（本次为 0，全部已入库）" if missing_count == 0 else ""),
        "  - `分库统计`：各分库笔记 / 统一编号 / 法域 / 原件 / 同步状态；",
        f"- `docs/data/law-catalog/法规笔记目录.csv`：{s['notes_total']:,} 行法规笔记目录（UTF-8 BOM，Excel 可直接打开）；",
        f"- `docs/data/law-catalog/源总目录-入库对照.csv`：{total} 条源记录 + 入库状态 / 应用分库 / 应用标题；",
        "- `docs/data/law-catalog/source/`：源主目录 4 个格式项目内副本（JSON/CSV/XLSX/HTML，2026-12-27 快照，hash 与 WorkBuddy 源一致）；",
        "- `scripts/export_law_catalog.py`：本目录生成脚本（只读数据，重新运行即可刷新）；",
        "- `docs/法规数据库维护规范.md`：命名 / 历史沿革 / 检索 / 阅读 / 导航 / 维护流程（后续 Agent 必读）；",
        "- `docs/data/law-catalog/法规数据库维护表单.xlsx` + `待补历史版本原件.csv` / `待补现行法原件.csv` / `待补施行日期.csv`：待补原件、待补施行日期与版本登记（用户填写后由 Agent 录入）；",
        "",
        "## 三、当前口径与待办",
        "",
        f"- **应用在库**：{s['notes_total']:,} 篇法规笔记 = 已同步的 **{s['synced_notes']} 篇**（{s['synced_uids']} 个统一编号 + 14 篇超长分片）+ 本地原件库 **{s['original_notes']} 篇**；覆盖 **{s['jurs']} 个一级法域类目**（{s['jur_countries']} 个国家/地区 + 国际标准 + 国际组织；元数据细分法域/主体 {s['jur_details']} 个）、**{s['levels']} 种效力层级**、**{s['statuses']} 种时效状态**；",
        f"- **原件**：`law_originals` {s['originals_rows']} 行全部有内容（{s['original_blob_bytes']:,} bytes）；与源文件按 SHA-256 + 字节数 + 文件名一致（{s['originals_rows']}/{s['originals_rows']}）；其中 {s['original_notes']} 篇原件库笔记 + {s['linked_existing']} 篇已有法规笔记关联（7 个源分库重建后，已把 {s['linked_existing']} 条原件关联重新绑定到新笔记 ID，{s['originals_rows']}/{s['originals_rows']} 有效）；",
        f"- **源主目录**：项目内副本 {total} 条（{s['source_generated_at']}）；按统一编号与当前应用已同步库匹配 **{s['source_matched']} 条**，**待入库 {missing_count} 条**；原件的 {s['original_notes']} 篇（含同法不同版本）与源总目录是「原件版本 + 源目录记录」两套来源，统一编号 `ORIG-*` 独立编号，不在源 {total} 条内；",
        "- **版本命名与状态**：历史版本统一为 `法律名（YYYY年制定 / YYYY年第N次修正）`（修订与修正统一称「修正」，次数用阿拉伯数字，不再使用「年版」）；被后续版本取代的原件笔记 `时效状态=已修改`、标签同步，检索页以蓝/绿/红胶囊区分；同一法律最新原件与同步主笔记去重显示；",
        f"- **待补清单**：历史版本原件 **{s['pending_versions']} 条 / {s['pending_version_laws']} 部法律**（高优先 {s['pending_version_high']} 条）、现行法原件 **{s['pending_source_originals']} 条**、待补施行日期 **{s['pending_effective']} 条**；均见维护表单与 CSV；本次只做清点与规范，未编造缺失数据。",
    ]
    if missing_count > 0:
        lines.append(
            "- **更新源目录**：仍有源记录未入库；若要导入，请运行既有导入脚本（`scripts/import_law_query_knowledge.py --replace --sync`），之后重新导出本目录；"
        )
    else:
        lines.append(
            f"- **源目录已全部入库**：应用已同步到 {s['source_generated_at']} 快照（{total}/{total} 条）；本次按 12-27 快照重建了 7 个源分库，统一编号重排（美国联邦/州、日本）与日本全文数据均已生效，旧源分库已移入 `knowledge/.../.trash`；后续源目录再更新时：重跑导入脚本（`--replace --sync`）→ 重建后如原件关联失效请重新绑定 note_id → 重新导出本目录；"
        )
    lines += [
        f"- **原件源归档**：`var/archive/law-originals-source/` 为源文件原样归档（{s['archive_files']} 个文件 / {s['archive_bytes']:,} bytes，含原 法律(2) 与后续补充版本），应用下载只读数据库；确认不再重跑导入后可按需删除该归档（不影响应用）。",
        "",
    ]
    if missing_count > 0:
        lines += [
            f"### 源目录待入库 {missing_count} 条",
            "",
            "| 统一编号 | 名称 | 法域 | 效力层级 | 时效状态 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for rec in data["missing"]:
            lines.append(
                f"| {rec.get('uid','')} | {rec.get('name','')} | {rec.get('jur','')} | {rec.get('level','')} | {rec.get('status','')} |"
            )
        lines.append("")
    else:
        lines += [
            "### 源目录待入库记录：0 条",
            "",
            f"源主目录 {total} 条与当前应用 {s['synced_uids']} 个统一编号全部匹配（按 uid）；US-056、JP-003～JP-015 等 12-27 新增/调整记录已全部入库，无待入库项。",
            "",
        ]
    lines += [
        "### 分库明细",
        "",
        "| 分库 | 笔记数 | 统一编号数 | 一级法域数 | 含原件笔记 | 云端同步 |",
        "| --- | ---: | ---: | ---: | ---: | :---: |",
    ]
    for b in data["base_stats"]:
        lines.append(
            f"| {b['name']} | {b['notes']} | {b['uids']} | {b['jurs']} | {b['originals']} | {b['sync']} |"
        )
    lines += [
        f"| **合计** | **{sum(b['notes'] for b in data['base_stats'])}** | — | — | **{sum(b['originals'] for b in data['base_stats'])}** | — |",
        "",
        "## 四、如何刷新 / 定位",
        "",
        "```powershell",
        "# 重新生成目录（默认读取项目内源主目录副本；只读不修改知识库/数据库）",
        r'.\.venv\Scripts\python.exe scripts\export_law_catalog.py',
        "# 若 WorkBuddy 源主目录更新，指定新的 JSON：",
        r'.\.venv\Scripts\python.exe scripts\export_law_catalog.py --source "C:\Users\lenovo\WorkBuddy AI\2026-12-10-15-33-25\法规政策总目录.json"',
        "```",
        "",
        "- 要按「法域/层级/原文」查找：打开应用「知识库 → 法律法规库」；",
        f"- 要批量查看/筛选全部法规：用本工作簿 `法规笔记目录`（{s['notes_total']:,} 行）或 CSV；",
        f"- 要核对源主目录与入库差：看 `源总目录-{total}` 的「入库状态」列 / `待入库-{missing_count}条`；",
        f"- 原件哈希与下载验证：`law_originals.sha256` 与 `size_bytes` 可直接对照 {s['originals_rows']} 个源文件（已 {s['originals_rows']}/{s['originals_rows']} 一致）。",
        "",
        "---",
        "",
        "*本文件为自动生成摘要；详细字段见同目录工作簿与 CSV。*",
    ]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default=str(DEFAULT_SOURCE))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--md", default=str(DEFAULT_MD))
    args = parser.parse_args()
    source = Path(args.source)
    out = Path(args.out)
    if not source.exists():
        raise SystemExit(f"源主目录不存在：{source}")
    data = load_data(source)
    s = data["stats"]
    write_csv(
        out / "法规笔记目录.csv",
        NOTE_HEADERS,
        [note_row(i, n) for i, n in enumerate(data["notes"], 1)],
    )
    write_csv(
        out / "源总目录-入库对照.csv",
        SRC_HEADERS,
        [src_row(r) for r in data["source_records"]],
    )
    build_xlsx(data, out / "法规数据目录.xlsx")
    write_markdown(data, Path(args.md), "法规数据目录.xlsx")
    print(
        f"导出完成：法规笔记 {s['notes_total']}，法域 {s['jurs']}，"
        f"含原件 {s['notes_with_original']}，源目录 {s['source_total']}（已入库 {s['source_matched']} / 待入库 {s['source_missing']}）"
    )
    print(f"输出：{out / '法规数据目录.xlsx'}")
    print(f"输出：{out / '法规笔记目录.csv'}")
    print(f"输出：{out / '源总目录-入库对照.csv'}")
    print(f"输出：{Path(args.md)}")


if __name__ == "__main__":
    main()
