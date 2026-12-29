#!/usr/bin/env python
"""CR-449 / CR-20261226-001：把归档的「法律(2)」法规原件全部录入 IDCA。

原始桌面文件夹已移入 `var/archive/law-originals-source/法律(2)` 并保留；
默认源目录优先指向该归档，桌面旧位置仅作为兼容回退（CR-20261226-001）。

- 377 个原件（375 DOCX + 2 DOC，DOC 用 LibreOffice 转为 DOCX）：
  * 原件二进制写入数据库 `law_originals` 表（按账号隔离）；
  * 12 个已存在的法规（PIPL、数据安全法、数安法等）关联到现有笔记，下载时优先返回原件；
  * 其余原件自动生成 Markdown 笔记（标题/日期/发布机关/施行日期/正文），导入新知识库
    「法条查询 · 法律原件（一/二…）」，在法律法规库中可检索、可阅读、可下载原件；
  * 未匹配到原件的法规（欧盟/美国/韩国等）仍由 law_docx 动态生成 DOCX。
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import tempfile
import uuid
import zipfile
from collections import Counter
from pathlib import Path

import httpx
from docx import Document

from idca.platform.security import create_access_token

ROOT = Path(__file__).resolve().parents[1]
ARCHIVED_SOURCE = ROOT / "var" / "archive" / "law-originals-source" / "法律(2)"
LEGACY_DESKTOP_SOURCE = Path(r"C:\Users\lenovo\OneDrive\Desktop\法律(2)")
DEFAULT_SOURCE = ARCHIVED_SOURCE if ARCHIVED_SOURCE.exists() else LEGACY_DESKTOP_SOURCE
# CR-457：按用户要求将「反分裂国家法」统一显示为「中华人民共和国反分裂国家法」（原件文件名保持原样）。
TITLE_OVERRIDES = {
    "反分裂国家法": "中华人民共和国反分裂国家法",
}
TENANT_TABLE = "law_originals"
MAX_BASE_CHARS = 1_700_000
MAX_BATCH = 40
CN_NUM = "零〇一二三四五六七八九十百千万两0-9"
DIVISION_RE = re.compile(rf"^第[{CN_NUM}]+(?:分编|编|章|节)")
ARTICLE_RE = re.compile(rf"^第[{CN_NUM}]+条")
# 公布说明必须以括号内日期开头，避免把正文中的「（三）…决定…」误识别为公布说明。
PROMULGATION_RE = re.compile(r"^[（(]\s*\d{4}年\d{1,2}月\d{1,2}日.*(?:通过|公布|修正|修订|决定)")
DATE_RE = re.compile(r"(\d{4})年(\d{1,2})月(\d{1,2})日")
CN_ORDINAL = "一二三四五六七八九十"


def norm_title(value: str) -> str:
    text = re.sub(r"（\d+／\d+）$", "", value or "")
    text = re.sub(r"（\s*\d{4}\s*年\s*(?:修正|修订|修改)\s*）$", "", text)
    text = re.sub(r"[\s《》〈〉“”\"\u3000]", "", text)
    return text


def iso_date(year: str, month: str, day: str) -> str:
    return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"


def base_name(index: int) -> str:
    if index < len(CN_ORDINAL):
        suffix = CN_ORDINAL[index]
    else:
        suffix = str(index + 1)
    return f"法条查询 · 法律原件（{suffix}）"


def convert_doc(source: Path, temp_dir: Path) -> Path:
    target = temp_dir / (source.stem + ".docx")
    if target.exists():
        return target
    raw = source.read_bytes()
    # 部分用户文件的扩展名为 .doc，实际是 Word Flat OPC XML（pkg:package）；LibreOffice 无法直接转，
    # 这里按包内 part 原样还原为标准 docx 供解析（DB 中仍保留用户原始 .doc 字节）。
    if raw.lstrip()[:5] == b"<?xml" and b"<pkg:package" in raw[:2000]:
        from lxml import etree

        pkg_ns = "http://schemas.microsoft.com/office/2006/xmlPackage"
        root = etree.fromstring(raw)
        types = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
            '<Default Extension="xml" ContentType="application/xml"/>',
        ]
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for part in root.findall(f"{{{pkg_ns}}}part"):
                name = (part.get(f"{{{pkg_ns}}}name") or "").lstrip("/")
                content_type = part.get(f"{{{pkg_ns}}}contentType") or ""
                if not name:
                    continue
                types.append(f'<Override PartName="/{name}" ContentType="{content_type}"/>')
                xml_data = part.find(f"{{{pkg_ns}}}xmlData")
                if xml_data is not None and len(xml_data):
                    data = etree.tostring(xml_data[0], xml_declaration=True, encoding="UTF-8", standalone=True)
                else:
                    binary = part.find(f"{{{pkg_ns}}}binaryData")
                    data = base64.b64decode((binary.text or "").strip()) if binary is not None else b""
                archive.writestr(name, data)
            types.append("</Types>")
            archive.writestr("[Content_Types].xml", "".join(types))
        return target
    soffice = Path(r"C:\Program Files\LibreOffice\program\soffice.com")
    if not soffice.exists():
        raise RuntimeError("未找到 LibreOffice soffice.com，无法转换 .doc")
    subprocess.run(
        [
            str(soffice),
            "--headless",
            "--convert-to",
            "docx",
            "--outdir",
            str(temp_dir),
            str(source),
        ],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=180,
    )
    if not target.exists():
        raise RuntimeError(f"LibreOffice 转换失败：{source.name}")
    return target


def parse_docx_source(path: Path, original_name: str) -> dict:
    document = Document(str(path))
    paras = [re.sub(r"[\u00a0\t]+", " ", (p.text or "").strip()) for p in document.paragraphs]
    paras = [p for p in paras if p]

    # 有些地方法规的公布说明在 DOCX 里被硬换行拆成多段（如「（2021年11月25日上海市…人民代表大会」+
    # 「常务委员会第三十七次会议通过）」）：先合并为完整一行，再做公布说明/沿革解析。
    merged: list[str] = []
    cursor = 0
    while cursor < len(paras):
        line = paras[cursor]
        if re.match(r"^[（(]\s*\d{4}年\d{1,2}月\d{1,2}日", line) and not re.search(r"[）)]\s*$", line):
            parts = [line]
            cursor += 1
            while cursor < len(paras) and len(parts) < 4:
                parts.append(paras[cursor])
                cursor += 1
                if re.search(r"[）)]\s*$", parts[-1]):
                    break
            merged.append("".join(parts))
        else:
            merged.append(line)
            cursor += 1
    paras = merged

    publish_index = next((i for i, p in enumerate(paras) if PROMULGATION_RE.match(p)), None)
    # 国务院令类原件常无公布说明段落；此时不再把正文定义/第一章误当成公布说明。
    promulgation = paras[publish_index] if publish_index is not None and paras else ""
    date_match = DATE_RE.search(promulgation)
    pub_from_line = iso_date(*date_match.groups()) if date_match else ""

    issuer = ""
    if "全国人民代表大会常务委员会" in promulgation:
        issuer = "全国人大常委会"
    elif "全国人民代表大会" in promulgation:
        issuer = "全国人民代表大会"
    elif "国务院" in promulgation:
        issuer = "国务院"
    elif "最高人民法院" in promulgation:
        issuer = "最高人民法院"
    elif "最高人民检察院" in promulgation:
        issuer = "最高人民检察院"
    elif promulgation:
        # 地方性法规/规章：取首个「某地人民代表大会（常委会）/人民政府 …通过（批准）」作为制定机关。
        local = re.search(
            r"\d{4}年\d{1,2}月\d{1,2}日([\u4e00-\u9fa5]{2,}?)(?:第[一二三四五六七八九十百]+届)?"
            r"(人民代表大会(?:常务委员会)?|人民政府)",
            promulgation,
        )
        if local:
            region, body = local.group(1), local.group(2)
            if body == "人民代表大会":
                issuer = region + "人民代表大会"
            elif "常务委员会" in body:
                issuer = region + "人大常委会"
            else:
                issuer = region + "人民政府"
    first_article = next((i for i, p in enumerate(paras) if ARTICLE_RE.match(p)), None)

    def heading_key(value: str) -> str:
        return re.sub(r"[\s\u3000]+", "", value)

    # 目录（目 录）会先列一遍章节标题，正文再重复一遍。找到目录中第一个标题在正文里的
    # 第二次出现，作为正文起点——这样「第一章」「第一编」等不会漏掉。
    start: int | None = None
    toc_index = next(
        (
            i
            for i, p in enumerate(paras)
            if re.fullmatch(r"目\s*录", p.replace("\u3000", "").replace(" ", ""))
        ),
        None,
    )
    if toc_index is not None:
        first_heading_index = next(
            (i for i in range(toc_index + 1, len(paras)) if DIVISION_RE.match(paras[i])),
            None,
        )
        if first_heading_index is not None:
            first_heading = heading_key(paras[first_heading_index])
            repeat = next(
                (
                    j
                    for j in range(first_heading_index + 1, len(paras))
                    if heading_key(paras[j]) == first_heading
                ),
                None,
            )
            if repeat is not None and (first_article is None or repeat <= first_article):
                start = repeat

    if start is None and first_article is not None:
        start = first_article
        cursor = first_article - 1
        while cursor >= 0 and DIVISION_RE.match(paras[cursor]):
            cursor -= 1
        if cursor + 1 < first_article:
            start = cursor + 1
    if start is None:
        start = min((publish_index if publish_index is not None else -1) + 1, len(paras))
        # 无「第X条」的修正案/解释：若含目录，跳过目录行，再从正文开始。
        normalized_start = paras[start].replace("\u3000", "").replace(" ", "") if start < len(paras) else ""
        if normalized_start == "目录":
            cursor = start + 1
            while cursor < len(paras) and DIVISION_RE.match(paras[cursor]):
                cursor += 1
            start = cursor

    body_blocks: list[str] = []
    for raw in paras[start:]:
        line = raw.lstrip("\u3000 ").strip()
        if not line:
            continue
        if re.fullmatch(r"[—\-–]\s*\d+\s*[—\-–]", line) or re.fullmatch(r"\d{1,4}", line):
            continue
        if DIVISION_RE.match(line):
            body_blocks.append("### " + re.sub(r"\u3000+", " ", line))
        else:
            body_blocks.append(line)
    body_md = "\n\n".join(body_blocks).strip()

    effective_matches: list[str] = []
    for line in paras[start:]:
        for found in re.finditer(r"自(\d{4})年(\d{1,2})月(\d{1,2})日起施行", line):
            effective_matches.append(iso_date(*found.groups()))
    effective = max(effective_matches) if effective_matches else ""
    if not effective and "自公布之日起施行" in body_md and pub_from_line:
        effective = pub_from_line

    # 从公布/修正说明里识别历次修正年份，作为「历史沿革」的版本说明。
    amendment_years: list[str] = []
    for found in re.finditer(r"根据\s*(\d{4})\s*年[^（）；;]*?(?:修正|修订)", promulgation):
        if found.group(1) not in amendment_years:
            amendment_years.append(found.group(1))
    version_note = "、".join(amendment_years) + " 年修正" if amendment_years else ""

    return {
        "promulgation": promulgation,
        "issuer": issuer,
        "pub_from_line": pub_from_line,
        "effective": effective,
        "body": body_md,
        "paras": len(paras),
        "version_note": version_note,
    }


def _cn_ordinal(n: int) -> str:
    nums = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十"]
    if n <= 10:
        return nums[n]
    if n < 20:
        return "十" + nums[n - 10]
    return nums[n // 10] + "十" + (nums[n % 10] if n % 10 else "")


def parse_history_events(promulgation: str) -> list[dict[str, str]]:
    """把公布/修正说明解析为历史沿革事件（CR-20261229-004）。

    规则：
    - 取说明中全部「YYYY年M月D日」；每段到下一个日期为止；
    - 首段（非「根据」引导）→ 制定；含「第N次修正/修订/修改」→ 用原序号；
    - 「根据…决定…修正」→ 修正；「…会议修订」→ 修订；
    - 同法多次无序号「修正」按出现顺序补「第一次修正/第二次修正…」；
    - 无序号「修订」首个写「修订」，后续补「第二次修订…」。
    同时兼容：保守国家秘密法（2010/2024 修订）、公司法（2005 修订）、
    刑法（多次修正案）、反不正当竞争法（2017修订+2019修正+2025修订）等写法。
    """
    raw = (promulgation or "").strip().strip("（）() ")
    if not raw:
        return []
    matches = list(DATE_RE.finditer(raw))
    events: list[dict[str, str]] = []
    for index, match in enumerate(matches):
        start_pos = match.start()
        end_pos = matches[index + 1].start() if index + 1 < len(matches) else len(raw)
        prefix = raw[max(0, start_pos - 14) : start_pos]
        segment = raw[match.end() : end_pos].strip("　 ，,。；;、")
        year, month, day = (int(part) for part in match.groups())
        date = iso_date(year, month, day)
        based = "根据" in prefix
        ordinal = re.search(r"第([一二三四五六七八九十]+)次(修正|修订|修改)", segment)
        if index == 0 and not based and not any(word in segment for word in ("制定", "修订", "修正")):
            label, detail = "制定", segment
        elif ordinal:
            label = ordinal.group(0).replace("修改", "修正")
            detail = segment
        elif "修订" in segment and ("通过" not in segment or based):
            label, detail = "修订", segment
        elif "修正" in segment or "修改" in segment or "修正案" in segment or based:
            label, detail = "修正", segment
        elif "修订" in segment:
            label, detail = "修订", segment
        elif index == 0:
            label, detail = "制定", segment
        else:
            # 说明里夹杂的非版本日期（如决定通过日期）忽略
            continue
        events.append({"date": date, "label": label, "detail": detail})

    # 归一化无序号修正/修订：补“第一次修正/第二次修正…”等。
    fixed = 0
    revised = 0
    normalized: list[dict[str, str]] = []
    for event in events:
        label = event["label"]
        if label == "修正":
            fixed += 1
            label = f"第{_cn_ordinal(fixed)}次修正"
        elif "修正" in label:
            found = re.search(r"第([一二三四五六七八九十]+)次修正", label)
            if found:
                nums = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
                fixed = max(fixed, nums.get(found.group(1), 1))
        elif label == "修订":
            revised += 1
            if revised > 1:
                label = f"第{_cn_ordinal(revised)}次修订"
        elif "修订" in label:
            revised += 1
        normalized.append({"date": event["date"], "label": label, "detail": event["detail"]})

    # 同日期去重（保留首条）
    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for event in normalized:
        if event["date"] in seen:
            continue
        seen.add(event["date"])
        unique.append(event)
    unique.sort(key=lambda item: item["date"])
    return unique


def unify_history_labels(events: list[dict]) -> list[dict]:
    """统一版本标签（CR-20261229-009）：所有修订/修正/修改按时间顺序改为「第N次修正」（阿拉伯数字）。

    每部法律独立编号；制定、征求意见稿等非修改事件保持不变。只改标签，不改事件日期、说明与原始公布说明。
    """
    amended = 0
    for event in sorted(events, key=lambda item: item.get("date", "")):
        label = (event.get("label") or "").strip()
        if any(word in label for word in ("修订", "修正", "修改")):
            amended += 1
            event["label"] = f"第{amended}次修正"
    return events


def build_note_content(*, title: str, file_name: str, date: str, issuer: str, effective: str, body: str, seq: int, version_note: str = "") -> str:
    has_full = bool(body)
    notes_line = f"版本说明：{version_note}" if version_note else f"原件版本：{date or '未标注日期'}"
    header = [
        "> 法条查询 · 法律原件 ｜ 来源：桌面「法律(2)」文件夹原件 ｜ 原件文件名：" + file_name,
        ">",
        "> 本笔记由原件 DOCX 自动识别生成；点击右下角下载按钮可获取原件。",
        "",
        f"# {title}",
        "",
        "| 字段 | 内容 |",
        "| --- | --- |",
        f"| 统一编号 | ORIG-{seq:03d} |",
        "| 法域 | 中国 |",
        "| 效力层级 | 法律 |",
        f"| 发布机关 | {issuer or '未知'} |",
        f"| 公布 / 施行 | {date or '未知'} / {effective or '未知'} |",
        "| 时效状态 | 现行 |",
        "| 文件形态 | 法律原件 |",
        "| 主标签 / 主题 | 法律原件 |",
        "| 收录库 | 法律(2) 原件库 |",
        f"| 全文情况 | {'全文' if has_full else '目录'} |",
        f"| 原件文件 | {file_name} |",
        "",
        "## 要点 / 要旨",
        "",
        notes_line,
        "",
        "## 条文全文",
        "",
        body if has_full else "（原件无「第X条」结构，请下载原件查看或复制）",
        "",
    ]
    return "\n".join(header)


async def api_all_notes(client: httpx.AsyncClient, headers: dict, bases: list[dict]) -> list[dict]:
    notes: list[dict] = []
    for base in bases:
        response = await client.get(f"/api/v1/knowledge/workspace/bases/{base['id']}/notes", headers=headers)
        response.raise_for_status()
        payload = response.json()["data"]
        items = payload.get("items", payload) if isinstance(payload, dict) else payload
        for note in items:
            note["_base"] = base
            notes.append(note)
    return notes


async def import_notes(client: httpx.AsyncClient, headers: dict, base_id: str, notes: list[dict]) -> dict[str, str]:
    id_by_title: dict[str, str] = {}
    for start in range(0, len(notes), MAX_BATCH):
        batch = notes[start : start + MAX_BATCH]
        payload = {
            "notes": [
                {
                    "title": note["title"],
                    "content": note["content"],
                    "folder": "中国/法律",
                    "tags": note["tags"],
                    "aliases": [],
                }
                for note in batch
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
        data = response.json()["data"]
        for created in data.get("created", []):
            id_by_title[created["title"]] = created["id"]
        skipped = data.get("skipped", [])
        if skipped:
            print(f"    skipped {len(skipped)}: {skipped[:3]}")
        print(f"    imported {start + len(batch)}/{len(notes)} (created {data.get('created_count')}, skipped {data.get('skipped_count')})")
    return id_by_title


async def async_main(args: argparse.Namespace) -> None:
    source_dir = Path(args.source)
    if not source_dir.exists():
        raise SystemExit(f"源目录不存在：{source_dir}")

    db_path = ROOT / "var" / "idca.db"
    con = sqlite3.connect(db_path)
    user = con.execute(
        "select id, tenant_id, email from users where email = ?", (args.email,)
    ).fetchone()
    if not user:
        con.close()
        raise SystemExit(f"用户不存在：{args.email}")
    user_id, tenant_id, email = user
    existing_originals = con.execute(
        "select count(*) from law_originals where user_id = ?", (user_id,)
    ).fetchone()[0]
    if existing_originals and not args.replace:
        con.close()
        raise SystemExit(f"law_originals 已有 {existing_originals} 条记录；如需重跑请加 --replace")
    if args.replace:
        con.execute("delete from law_originals where user_id = ?", (user_id,))
        con.commit()

    roles = [
        row[0]
        for row in con.execute(
            "select r.code from roles r join user_roles ur on ur.role_id = r.id where ur.user_id = ?",
            (user_id,),
        ).fetchall()
    ]
    token, _ = create_access_token(user_id=user_id, tenant_id=tenant_id, roles=roles)
    headers = {"Authorization": f"Bearer {token}"}

    # 忽略 Office 临时锁文件（~$xxx.docx）与非 DOC/DOCX 文件
    files = sorted(
        [
            p
            for p in source_dir.iterdir()
            if p.is_file()
            and not p.name.startswith("~$")
            and not p.name.startswith(".")
            and p.suffix.lower() in (".doc", ".docx")
        ]
    )
    print(f"source files: {len(files)} ({Counter(p.suffix for p in files)})")
    temp_dir = Path(tempfile.mkdtemp(prefix="idca-law-originals-"))

    parsed_entries: list[dict] = []
    for index, source in enumerate(files, start=1):
        original_name = source.name
        date = ""
        base_stem = source.stem
        match = re.match(r"^(.*?)_(\d{8})$", source.stem)
        if match:
            base_stem = match.group(1)
            date = iso_date(match.group(2)[:4], match.group(2)[4:6], match.group(2)[6:8])
        base_stem = re.sub(r"\s+", " ", base_stem).strip()
        base_stem = TITLE_OVERRIDES.get(base_stem, base_stem)
        parse_path = source
        file_name = original_name
        original_bytes = source.read_bytes()
        ext = source.suffix.lower()
        mime = (
            "application/msword"
            if ext == ".doc"
            else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        if ext == ".doc":
            parse_path = convert_doc(source, temp_dir)
        parsed = parse_docx_source(parse_path, original_name)
        publish_date = date or parsed["pub_from_line"]
        effective = parsed["effective"]
        if effective and publish_date and effective < publish_date:
            # 修正后的旧条文中「自1985年起施行」不代表当前版本生效日；宁可留空也不误报。
            effective = ""
        entry = {
            "source": source,
            "parse_path": parse_path,
            "file_name": file_name,
            "base_title": base_stem,
            "date": publish_date,
            "issuer": parsed["issuer"],
            "effective": effective,
            "body": parsed["body"],
            "version_note": parsed["version_note"],
            "history": parse_history_events(parsed["promulgation"]),
            "promulgation": parsed["promulgation"],
            "content": original_bytes,
            "ext": ext,
            "mime": mime,
        }
        parsed_entries.append(entry)
        if index % 50 == 0 or index == len(files):
            print(f"  parsed {index}/{len(files)}")

    async with httpx.AsyncClient(base_url=args.api_base, timeout=120) as client:
        bases_response = await client.get("/api/v1/knowledge/workspace/bases", headers=headers)
        bases_response.raise_for_status()
        bases = bases_response.json()["data"]["items"]
        if args.replace:
            for base in list(bases):
                if base["name"].startswith("法条查询 · 法律原件"):
                    deleted = await client.delete(
                        f"/api/v1/knowledge/workspace/bases/{base['id']}", headers=headers
                    )
                    print(f"delete old original base: {base['name']} -> {deleted.status_code}")
            bases = [b for b in bases if not b["name"].startswith("法条查询 · 法律原件")]
        law_bases = [
            b
            for b in bases
            if b["name"].startswith("法条查询 · ") and "法律原件" not in b["name"]
        ]
        existing = await api_all_notes(client, headers, law_bases)
        existing = [n for n in existing if not n["folder"].startswith("使用说明")]
        existing_by_norm: dict[str, dict] = {}
        for note in existing:
            existing_by_norm.setdefault(norm_title(note["title"]), note)
        print(f"existing law notes: {len(existing)} in {len(law_bases)} bases")

        matched: list[tuple[dict, dict]] = []
        unmatched: list[dict] = []
        # 网络安全法：原件是 2016 版，现有笔记是 2025 修正版，不能把旧原件挂到新版本下载。
        skip_match = {"中华人民共和国网络安全法"}
        for entry in parsed_entries:
            key = norm_title(entry["base_title"])
            hit = None
            if norm_title(entry["base_title"]) not in skip_match and key in existing_by_norm:
                hit = existing_by_norm[key]
            if hit is not None:
                matched.append((entry, hit))
            else:
                unmatched.append(entry)
        print(f"matched existing notes: {len(matched)}; unmatched originals: {len(unmatched)}")

        dup_counts = Counter(norm_title(e["base_title"]) for e in unmatched)
        used_titles: set[str] = set()
        for entry in unmatched:
            title = entry["base_title"]
            if dup_counts[norm_title(title)] > 1 or norm_title(title) in skip_match:
                suffix = f"（{entry['date'][:4]} 版）" if entry["date"] else "（原件版）"
                title = f"{title}{suffix}"
            candidate = title
            counter = 2
            while candidate.casefold() in used_titles:
                candidate = f"{title}（{counter}）"
                counter += 1
            used_titles.add(candidate.casefold())
            entry["note_title"] = candidate
            entry["note_content"] = build_note_content(
                title=candidate,
                file_name=entry["file_name"],
                date=entry["date"],
                issuer=entry["issuer"],
                effective=entry["effective"],
                body=entry["body"],
                seq=len(used_titles),
                version_note=entry.get("version_note", ""),
            )

        # 分组：每库 ≤ 1.7M 字符 / ≤ 480 条
        groups: list[list[dict]] = []
        current: list[dict] = []
        current_chars = 0
        for entry in sorted(unmatched, key=lambda e: e["note_title"]):
            chars = len(entry["note_content"])
            if current and (current_chars + chars > MAX_BASE_CHARS or len(current) >= 480):
                groups.append(current)
                current = []
                current_chars = 0
            current.append(entry)
            current_chars += chars
        if current:
            groups.append(current)
        print("groups:", [(len(g), sum(len(e["note_content"]) for e in g)) for g in groups])

        # 清理历史遗留的「法律原件」分库（仅当 --replace）
        if args.replace:
            for base in bases:
                if base["name"].startswith("法条查询 · 法律原件"):
                    print("  (replace) existing original base left untouched:", base["name"])

        original_rows: list[tuple] = []
        # 已匹配现有笔记：直接关联 note_id，不改现有笔记
        for entry, note in matched:
            row_id = str(uuid.uuid4())
            original_rows.append(
                (
                    row_id,
                    tenant_id,
                    user_id,
                    note["title"],
                    norm_title(entry["base_title"]),
                    entry["file_name"],
                    entry["ext"],
                    entry["mime"],
                    hashlib.sha256(entry["content"]).hexdigest(),
                    len(entry["content"]),
                    entry["date"],
                    note["id"],
                    json.dumps(entry["history"], ensure_ascii=False),
                    entry["promulgation"],
                    sqlite3.Binary(entry["content"]),
                )
            )
            print(f"  link existing: {entry['file_name']} -> {note['title']}")

        created_bases: list[dict] = []
        for group_index, group in enumerate(groups):
            name = base_name(group_index)
            existing_base = next((b for b in bases if b["name"] == name), None)
            if existing_base is None:
                created = await client.post(
                    "/api/v1/knowledge/workspace/bases",
                    headers=headers,
                    json={
                        "name": name,
                        "description": "来自桌面「法律(2)」文件夹的法规原件：自动识别全文，可下载原件。",
                        "sync_enabled": False,
                    },
                )
                created.raise_for_status()
                base = created.json()["data"]
                print(f"created base: {name} ({base['id']})")
            else:
                base = existing_base
                print(f"reuse base: {name} ({base['id']})")
            created_bases.append(base)

            notes_payload = [
                {
                    "title": entry["note_title"],
                    "content": entry["note_content"],
                    "tags": ["法条查询", "法律原件", "中国", "法律", "现行", "全文" if entry["body"] else "目录"],
                }
                for entry in group
            ]
            id_by_title = await import_notes(client, headers, base["id"], notes_payload)
            missing = [e["note_title"] for e in group if e["note_title"] not in id_by_title]
            if missing:
                print("  WARNING missing created notes:", missing[:5], "count", len(missing))
            for entry in group:
                note_id = id_by_title.get(entry["note_title"])
                if not note_id:
                    continue
                original_rows.append(
                    (
                        str(uuid.uuid4()),
                        tenant_id,
                        user_id,
                        entry["base_title"],
                        norm_title(entry["base_title"]),
                        entry["file_name"],
                        entry["ext"],
                        entry["mime"],
                        hashlib.sha256(entry["content"]).hexdigest(),
                        len(entry["content"]),
                        entry["date"],
                        note_id,
                        json.dumps(entry["history"], ensure_ascii=False),
                        entry["promulgation"],
                        sqlite3.Binary(entry["content"]),
                    )
                )
        con.executemany(
            """
            insert into law_originals
              (id, tenant_id, user_id, title, base_title, file_name, ext, mime,
               sha256, size_bytes, doc_date, note_id, history_json, promulgation_text, content)
            values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            original_rows,
        )
        con.commit()
        total_originals = con.execute(
            "select count(*) from law_originals where user_id = ?", (user_id,)
        ).fetchone()[0]
        total_bytes = con.execute(
            "select coalesce(sum(size_bytes),0) from law_originals where user_id = ?", (user_id,)
        ).fetchone()[0]
        linked = con.execute(
            "select count(*) from law_originals where user_id = ? and note_id is not null", (user_id,)
        ).fetchone()[0]
        con.close()

        print("DONE")
        print(f"  law_originals: {total_originals} rows, {total_bytes} bytes, linked note_id: {linked}")
        print(f"  matched existing: {len(matched)}, new original notes: {len(unmatched)}")
        print(f"  new bases: {[b['name'] for b in created_bases]}")
        all_after = await api_all_notes(client, headers, created_bases)
        print(f"  verify notes in new bases: {len(all_after)}")

    shutil.rmtree(temp_dir, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default=str(DEFAULT_SOURCE))
    parser.add_argument("--email", default="lopei20020126@gmail.com")
    parser.add_argument("--api-base", default="http://127.0.0.1:8000")
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    asyncio.run(async_main(args))


if __name__ == "__main__":
    main()
