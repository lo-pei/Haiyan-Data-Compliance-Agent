#!/usr/bin/env python
"""CR-20261229-004：法规数据库维护表单（待补版本原件、待补现行法原件、待补施行日期、版本登记）。

输出（docs/data/law-catalog/）：
- 法规数据库维护表单.xlsx（5 个 Sheet + 填写说明）
- 待补历史版本原件.csv
- 待补现行法原件.csv
- 待补施行日期.csv
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "var" / "idca.db"
SOURCE = ROOT / "docs/data/law-catalog/source/法规政策总目录-20261227.json"
OUT = ROOT / "docs/data/law-catalog"

HIGH_LAWS = {
    "中华人民共和国网络安全法",
    "中华人民共和国数据安全法",
    "中华人民共和国个人信息保护法",
    "中华人民共和国食品安全法",
    "中华人民共和国反不正当竞争法",
    "中华人民共和国民法典",
    "中华人民共和国刑法",
    "中华人民共和国行政处罚法",
    "中华人民共和国消费者权益保护法",
    "中华人民共和国电子商务法",
    "中华人民共和国电子签名法",
    "中华人民共和国专利法",
    "中华人民共和国商标法",
    "中华人民共和国著作权法",
    "中华人民共和国保守国家秘密法",
    "中华人民共和国档案法",
    "中华人民共和国治安管理处罚法",
    "中华人民共和国仲裁法",
    "中华人民共和国公司法",
    "中华人民共和国对外贸易法",
    "中华人民共和国生物安全法",
    "中华人民共和国密码法",
    "中华人民共和国反电信网络诈骗法",
    "中华人民共和国国家安全法",
    "中华人民共和国未成年人保护法",
    "中华人民共和国产品质量法",
    "中华人民共和国农业法",
    "中华人民共和国传染病防治法",
    "中华人民共和国动物防疫法",
    "中华人民共和国固体废物污染环境防治法",
    "中华人民共和国海洋环境保护法",
    "中华人民共和国文物保护法",
    "中华人民共和国测绘法",
    "中华人民共和国律师法",
    "中华人民共和国注册会计师法",
    "中华人民共和国水法",
    "中华人民共和国海商法",
    "中华人民共和国渔业法",
    "中华人民共和国监狱法",
    "中华人民共和国国防动员法",
    "中华人民共和国城市居民委员会组织法",
    "中华人民共和国国家通用语言文字法",
    "中华人民共和国商标法",
    "中华人民共和国爱国主义教育法",
    "中华人民共和国社会保险法",
    "中华人民共和国网络安全法",
}
SUFFIX_RE = re.compile(r"（\d{4}年(?:制定|修订|修正|第[0-9一二三四五六七八九十]+次(?:修正|修订))）$")
STANDARD_LEVELS = {"国家标准", "行业标准", "团体标准", "国际标准", "技术文件", "欧盟条例", "欧盟指令", "欧盟决定"}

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


def base_key(value: str) -> str:
    text = (value or "").strip()
    prev = None
    while prev != text:
        prev = text
        text = re.sub(r"[（(][^（）()]*[）)]\s*$", "", text).strip()
    text = re.sub(r"^中华人民共和国", "", text)
    return re.sub(r"[\s《》〈〉“”\"\-—_,，。;；:：（）()]", "", text).casefold()


def is_high(title: str) -> bool:
    return base_key(title) in {base_key(x) for x in HIGH_LAWS}


def priority_for(title: str, level: str = "") -> str:
    if is_high(title):
        return "高"
    if level in ("法律", "法律条文", "欧盟条例", "欧盟指令", "联邦法律"):
        return "中"
    return "常规"


def short_date(value: str) -> str:
    return (value or "").replace("-", "")


def write_table(ws, headers: list[str], rows: list[list], widths: list[int], freeze="A2", row_height=None):
    for c, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=c, value=h)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        cell.border = BORDER
        ws.column_dimensions[get_column_letter(c)].width = widths[c - 1]
    ws.row_dimensions[1].height = 26
    for r_idx, row in enumerate(rows, 2):
        for c_idx, value in enumerate(row, 1):
            cell = ws.cell(row=r_idx, column=c_idx, value=value)
            cell.font = BODY_FONT
            cell.alignment = WRAP
            cell.border = BORDER
            if r_idx % 2 == 0:
                cell.fill = STRIPE
        if row_height:
            ws.row_dimensions[r_idx].height = row_height
    ws.freeze_panes = freeze
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(1, len(rows) + 1)}"


def write_csv(path: Path, headers: list[str], rows: list[list]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        writer.writerows(rows)


def main() -> None:
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute("select * from law_originals")]
    con.close()
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    source_records = source.get("records", [])

    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[r["base_title"]].append(r)

    events_by_law: dict[str, list[dict]] = {}
    for title, rs in groups.items():
        best = max(rs, key=lambda r: (len(json.loads(r["history_json"] or "[]")), r["doc_date"] or ""))
        evs = json.loads(best["history_json"] or "[]")
        events_by_law[title] = evs

    registry: list[dict] = []
    for title in sorted(groups.keys()):
        rs = sorted(groups[title], key=lambda r: r["doc_date"] or "")
        evs = events_by_law[title]
        by_date = {r["doc_date"]: r for r in rs}
        latest = max((e["date"] for e in evs), default="")
        if not evs:
            r = rs[0]
            evs = [{"date": r["doc_date"] or "", "label": "制定", "effective_date": "", "effective_source": ""}]
        multi = len(evs) > 1
        for e in evs:
            row = by_date.get(e["date"])
            version_title = f"{title}（{e['date'][:4]}年{e['label']}）" if multi and e["date"] else title
            status = ""
            if row:
                status = "已修改" if latest and (row["doc_date"] or "") < latest else "现行"
            registry.append(
                {
                    "title": title,
                    "version_title": version_title,
                    "date": e["date"],
                    "label": e["label"],
                    "effective": e.get("effective_date", ""),
                    "effective_source": e.get("effective_source", ""),
                    "has_original": bool(row),
                    "file_name": row["file_name"] if row else "",
                    "status": status,
                    "priority": priority_for(title, "法律"),
                    "note": "",
                }
            )
    registry.sort(key=lambda x: ({"高": 0, "中": 1, "常规": 2}.get(x["priority"], 3), x["date"], x["title"]))

    missing_version = [x for x in registry if not x["has_original"]]
    version_headers = ["优先级", "法律名称", "版本标题", "公布日期", "版本类型", "施行日期", "施行日期来源", "原件状态", "原件文件", "当前状态", "备注"]
    version_rows = [
        [
            x["priority"],
            x["title"],
            x["version_title"],
            x["date"],
            x["label"],
            x["effective"] or "",
            x["effective_source"] or "",
            "已有原件" if x["has_original"] else "待补原件",
            x["file_name"],
            x["status"],
            "待补版本类型/原件" if x["note"] else "",
        ]
        for x in registry
    ]

    # 待补历史版本原件（含建议命名）
    missing_headers = ["优先级", "法律名称", "版本标题", "公布日期", "版本类型", "建议原件文件名", "已有版本", "备注"]
    missing_rows = []
    for x in missing_version:
        existing_files = sorted({r["file_name"] for r in groups[x["title"]]})
        ymd = short_date(x["date"]) or "YYYYMMDD"
        suggested = f"{x['title']}_{ymd}.docx"
        missing_rows.append(
            [
                x["priority"],
                x["title"],
                x["version_title"],
                x["date"],
                x["label"],
                suggested,
                "；".join(existing_files),
                "用户提供原件后按公布日期归档，不改原名" if x["label"] != "制定" else "旧版本原件待补",
            ]
        )

    # 待补施行日期
    eff_headers = ["优先级", "法律名称", "版本标题", "公布日期", "版本类型", "施行日期（请填写 YYYY-MM-DD）", "原件状态", "备注"]
    eff_rows = [
        [x["priority"], x["title"], x["version_title"], x["date"], x["label"], "", "已有原件" if x["has_original"] else "待补原件", x["effective_source"] or "待补（可参考修改决定/官方文本）"]
        for x in registry
        if not x["effective"]
    ]

    # 待补现行法原件（来源：12-27 源主目录 654 条；已有原件按 base_title 或已关联原件判断）
    original_bases = {base_key(t) for t in groups.keys()}
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    linked_titles = set()
    for r in con.execute("select base_title,note_id from law_originals"):
        parts = r["note_id"].split(":", 2)
        if len(parts) == 3 and not parts[1] in {b[0] for b in con.execute("select id from knowledge_local_bases where name like '%法律原件%'")}:
            linked_titles.add(base_key(r["base_title"]))
    con.close()
    missing_source_headers = ["优先级", "统一编号", "法律名称", "法域", "效力层级", "时效状态", "全文情况", "建议命名", "备注"]
    missing_source_rows = []
    for rec in sorted(source_records, key=lambda r: (r.get("jur", ""), r.get("name", ""))):
        key = base_key(rec.get("name", ""))
        has_original = key in original_bases or key in linked_titles
        if has_original:
            continue
        level = rec.get("level", "")
        name = rec.get("name", "")
        jur = rec.get("jur", "")
        ymd = short_date(rec.get("pub", "")) or "YYYYMMDD"
        if level in STANDARD_LEVELS or "标准" in level:
            suggested = f"{name.replace(' ', '_').replace('/', '_')}.pdf"
            note = "标准/规范类，优先 PDF；命名可按 标准编号_中文名.pdf"
        elif jur == "中国":
            suggested = f"{name}_{ymd}.docx"
            note = "中国法律/法规按 法律名_公布日期YYYYMMDD.docx"
        else:
            suggested = f"{rec.get('name_orig') or name}_{ymd}.pdf"
            note = "外国法：同一国家/州统一命名；PDF 优先，保留原文名"
        missing_source_rows.append(
            [
                priority_for(name, level),
                rec.get("uid", ""),
                name,
                jur,
                level,
                rec.get("status", ""),
                rec.get("fulltext_label", ""),
                suggested,
                note,
            ]
        )
    missing_source_rows.sort(key=lambda x: ({"高": 0, "中": 1, "常规": 2}.get(x[0], 3), x[3], x[2]))

    # Excel
    OUT.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws0 = wb.active
    ws0.title = "填写说明"
    ws0.sheet_properties.tabColor = "1B3555"
    ws0["A1"] = "海晏 IDCA · 法规数据库维护表单"
    ws0["A1"].font = TITLE_FONT
    ws0.merge_cells("A1:B1")
    info = [
        ("生成日期", datetime.now().strftime("%Y-%m-%d")),
        ("数据来源", "var/idca.db（law_originals 历史沿革）+ 同步主笔记 + docs/data/law-catalog/source/法规政策总目录-20261227.json"),
        ("填写方式", "在「待补历史版本原件」「待补现行法原件」「待补施行日期」表中补充资料；黄色/空白列可直接填写。填好后告知 Agent，由 Agent 按《法规数据库维护规范》录入并重生成目录。"),
        ("历史版本原件", f"{len(missing_version)} 条待补（来自 {len({x['title'] for x in missing_version})} 部法律的历史沿革）"),
        ("现行法原件", f"{len(missing_source_rows)} 条待补（源目录 654 条中尚无原件者）"),
        ("待补施行日期", f"{len(eff_rows)} 条（历史沿革事件 {len(registry)} 条；已知施行日期 {len(registry)-len(eff_rows)} 条）"),
        ("版本登记", f"{len(registry)} 条历史版本记录（已有原件 {sum(1 for x in registry if x['has_original'])} 条）"),
        ("命名约定", "中国法律原件：法律名_公布日期YYYYMMDD.docx（以用户提供的原件样本为准）；版本笔记：法律名（YYYY年制定/第N次修正，修订与修正统一称「修正」、次数用阿拉伯数字）；标准：标准编号_中文名.pdf（如 GB_T_39335-2020_信息安全技术_个人信息安全影响评估指南.pdf）"),
        ("规范文档", "docs/法规数据库维护规范.md"),
        ("刷新脚本", ".venv\\Scripts\\python.exe scripts\\export_law_maintenance.py"),
    ]
    for r_idx, (k, v) in enumerate(info, 3):
        ws0.cell(row=r_idx, column=1, value=k).font = Font(bold=True, size=10)
        c = ws0.cell(row=r_idx, column=2, value=v)
        c.font = BODY_FONT
        c.alignment = WRAP
        ws0.row_dimensions[r_idx].height = 34
    ws0.column_dimensions["A"].width = 20
    ws0.column_dimensions["B"].width = 120

    ws1 = wb.create_sheet("待补历史版本原件")
    ws1.sheet_properties.tabColor = "B45309"
    write_table(ws1, missing_headers, missing_rows, [8, 34, 44, 12, 16, 42, 46, 36])
    for r in range(2, len(missing_rows) + 2):
        ws1.cell(row=r, column=6).fill = YELLOW

    ws2 = wb.create_sheet("待补现行法原件")
    ws2.sheet_properties.tabColor = "8F6212"
    write_table(ws2, missing_source_headers, missing_source_rows, [8, 10, 38, 12, 14, 12, 10, 52, 42])
    for r in range(2, len(missing_source_rows) + 2):
        ws2.cell(row=r, column=8).fill = YELLOW

    ws3 = wb.create_sheet("待补施行日期")
    ws3.sheet_properties.tabColor = "2F6B3F"
    write_table(ws3, eff_headers, eff_rows, [8, 34, 44, 12, 16, 26, 12, 38])
    for r in range(2, len(eff_rows) + 2):
        ws3.cell(row=r, column=6).fill = YELLOW

    ws4 = wb.create_sheet("版本登记")
    ws4.sheet_properties.tabColor = "52637A"
    write_table(ws4, version_headers, version_rows, [8, 34, 44, 12, 16, 12, 20, 12, 46, 10, 24])

    wb.save(OUT / "法规数据库维护表单.xlsx")
    write_csv(OUT / "待补历史版本原件.csv", missing_headers, missing_rows)
    write_csv(OUT / "待补现行法原件.csv", missing_source_headers, missing_source_rows)
    write_csv(OUT / "待补施行日期.csv", eff_headers, eff_rows)

    summary = {
        "generated_on": datetime.now().strftime("%Y-%m-%d"),
        "missing_versions": len(missing_version),
        "missing_version_laws": len({x["title"] for x in missing_version}),
        "missing_source_originals": len(missing_source_rows),
        "missing_effective_dates": len(eff_rows),
        "registry": len(registry),
        "with_original": sum(1 for x in registry if x["has_original"]),
        "by_priority_missing_versions": {
            p: sum(1 for x in missing_version if x["priority"] == p) for p in ("高", "中", "常规")
        },
        "high_missing_versions": [x["version_title"] for x in missing_version if x["priority"] == "高"],
    }
    (ROOT / "var/law-maintenance-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
