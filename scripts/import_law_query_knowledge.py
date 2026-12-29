#!/usr/bin/env python
"""把 WorkBuddy AI「法条查询」项目（法规/标准/全文资料）导入 IDCA 知识库。

特性：
- 读取 `法规政策总目录.json`（643 条统一目录）与各全文库（HTML / 欧盟 / 美国 / 韩国 JSON）；
- 每条法规生成一篇 Markdown 笔记（元数据 + 要点 + 可获取全文），按法域/效力分层；
- 自动适配平台单库上限（500 篇 / 2,000,000 字 / 单篇 200,000 字）：超长法条按段落/篇拆分，
  按法域拆成「法条查询」系列分知识库；
- 通过 IDCA 正式 API 导入（服务端完成校验、落盘、审计），可选同步云端供助手检索。

用法（在 IDCA 仓库根目录、后端已启动时）：
    .venv\\Scripts\\python.exe scripts\\import_law_query_knowledge.py --email <your-email> --dry-run
    .venv\\Scripts\\python.exe scripts\\import_law_query_knowledge.py --email <your-email>
    .venv\\Scripts\\python.exe scripts\\import_law_query_knowledge.py --email <your-email> --sync
    .venv\\Scripts\\python.exe scripts\\import_law_query_knowledge.py --email <your-email> --sync-only

默认只导入本机（不启用云端同步）；加 --sync 导入后同步云端。重复运行若同名知识库已存在会跳过，
加 --replace 会先删除同名「法条查询」分库再重新导入（原库进入 .trash）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from lxml import html as LH

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from idca.platform.security import create_access_token  # noqa: E402

SNAPSHOT_DATE = "2026-12-27"
TAG = "法条查询"
MAX_NOTE_CHARS = 200_000
MAX_NOTES_PER_KB = 500
MAX_KB_TOTAL_CHARS = 2_000_000
# 正文分片上限：给元数据头、分片标题留出余量，确保整篇 < 200,000
BODY_PART_LIMIT = 170_000
CONTENT_SAFETY_LIMIT = 195_000
KB_SAFETY_CHARS = 1_980_000
IMPORT_BATCH = 100

SOURCE_HTML = ["数据合规全文库.html", "数据合规核心法条库.html"]
SOURCE_JSON = {
    "EU": "欧盟数据与人工智能立法_全文数据.json",
    "US": "美国数据与人工智能立法_全文数据.json",
    "KR": "韩国数据与人工智能立法_全文数据.json",
    # CR-20261229-002：2026-12-27 快照新增日本全文数据（1.49MB JSON，12 部法规）
    "JP": "日本数据与人工智能立法_全文数据.json",
}


@dataclass
class BaseSpec:
    key: str
    name: str
    description: str
    matcher: Any  # callable(record) -> bool
    overview_extra: str = ""
    records: list[dict] = field(default_factory=list)
    notes: list[dict] = field(default_factory=list)


def norm_name(value: str) -> str:
    value = re.sub(r"[（(].*?[)）]", "", value or "")
    return re.sub(r"[\s·•、，,：:；;—\-－–—]", "", value).casefold()


def safe_cell(value: Any) -> str:
    text = str(value or "").strip().replace("\r", " ").replace("\n", " ")
    return text.replace("|", "｜")


def safe_text(value: Any) -> str:
    return str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()


_TITLE_FORBIDDEN_MAP = str.maketrans(
    {
        "/": "／",
        "\\": "＼",
        ":": "：",
        "*": "＊",
        "?": "？",
        '"': "＂",
        "<": "＜",
        ">": "＞",
        "|": "｜",
    }
)


def sanitize_title(value: str) -> str:
    text = str(value or "").translate(_TITLE_FORBIDDEN_MAP)
    text = "".join(
        ch for ch in text if ch not in "/\\:*?\"<>|" and not (ord(ch) < 32 or ord(ch) == 127)
    )
    return text.strip().rstrip(" .")[:120]


def sanitize_folder_segment(value: str) -> str:
    text = str(value or "").translate(_TITLE_FORBIDDEN_MAP).replace("/", "／")
    text = "".join(ch for ch in text if ch not in ':*?"<>|' and not (ord(ch) < 32 or ord(ch) == 127))
    return text.strip().rstrip(" .")[:60] or "其他"


def normalize_tags(values: list[Any]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in values:
        text = str(raw or "").strip().lstrip("#").replace(" ", "-")
        if not text or len(text) > 40:
            continue
        if text.isdigit():
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= 20:
            break
    return out


def normalize_aliases(values: list[Any]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in values:
        text = str(raw or "").strip()
        if not text or len(text) > 80:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(text)
        if len(out) >= 10:
            break
    return out


def html_section_text(doc: Any, anchor: str) -> str | None:
    sections = doc.xpath(f'//section[@id="{anchor}"]')
    if not sections:
        return None
    section = sections[0]
    fulltext = section.xpath('.//div[contains(@class,"fulltext")]')
    root = fulltext[0] if fulltext else section
    parts: list[str] = []
    for el in root.iter():
        if el.tag == "h3":
            text = " ".join(el.text_content().split())
            if text:
                parts.append(f"### {text}")
        elif el.tag == "h4":
            text = " ".join(el.text_content().split())
            if text:
                parts.append(f"#### {text}")
        elif el.tag in ("p", "li", "blockquote"):
            text = " ".join(el.text_content().split())
            if text:
                parts.append(text)
    body = "\n\n".join(parts).strip()
    return body or None


def json_blocks(statute: dict) -> list[str]:
    blocks: list[str] = []
    for article in statute.get("articles") or []:
        no = str(article.get("no") or "").strip()
        title = str(article.get("title") or "").strip()
        heading = f"### {no} · {title}".strip(" ·") if (no or title) else "### 条文"
        text = safe_text(article.get("text"))
        blocks.append(heading + ("\n\n" + text if text else ""))
    return blocks


def split_blocks(blocks: list[str], limit: int) -> list[str]:
    """把若干 Markdown 块合并为不超过 limit 字的正文分片；超长单块再按段落拆。"""
    pieces: list[str] = []
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        if len(block) <= limit:
            pieces.append(block)
            continue
        # 超长单块：按空行 / 单行切成更小单元
        units = [unit.strip() for unit in re.split(r"\n\s*\n", block) if unit.strip()]
        buf: list[str] = []
        size = 0
        for unit in units:
            if len(unit) > limit:
                # 极长段落再按句子/固定宽度硬切
                for start in range(0, len(unit), limit):
                    chunk = unit[start : start + limit].strip()
                    if chunk:
                        pieces.append(chunk)
                continue
            if buf and size + len(unit) + 2 > limit:
                pieces.append("\n\n".join(buf))
                buf, size = [], 0
            buf.append(unit)
            size += len(unit) + 2
        if buf:
            pieces.append("\n\n".join(buf))

    parts: list[str] = []
    buf: list[str] = []
    size = 0
    for piece in pieces:
        if buf and size + len(piece) + 2 > limit:
            parts.append("\n\n".join(buf))
            buf, size = [], 0
        buf.append(piece)
        size += len(piece) + 2
    if buf:
        parts.append("\n\n".join(buf))
    return parts or [""]


class Dataset:
    def __init__(self, source: Path):
        self.source = source
        self.catalog = json.loads(
            (source / "法规政策总目录.json").read_text(encoding="utf-8")
        )
        self.records: list[dict] = self.catalog["records"]
        self.html_docs: dict[str, Any] = {}
        for fn in SOURCE_HTML:
            path = source / fn
            if path.exists():
                self.html_docs[fn] = LH.fromstring(
                    path.read_text(encoding="utf-8", errors="ignore")
                )
        self.json_by_region: dict[str, dict[str, dict]] = {}
        for region, fn in SOURCE_JSON.items():
            path = source / fn
            if not path.exists():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
            self.json_by_region[region] = {str(s.get("id")): s for s in data["statutes"]}
        self.html_full: dict[str, tuple[str, str]] = {}
        self.json_full: dict[str, dict] = {}
        self.full_blocks: dict[str, list[str]] = {}
        self.full_sources: dict[str, str] = {}
        self._extract_all()

    def _extract_all(self) -> None:
        for record in self.records:
            uid = record["uid"]
            full_ref = record.get("full_ref") or ""
            region = uid[:2]
            # 1) 结构化全文（EU/US/KR JSON，优先）
            anchors = re.findall(r"#\s*([A-Za-z0-9_-]+)", full_ref)
            statute = None
            for anchor in anchors:
                candidate = self.json_by_region.get(region, {}).get(anchor)
                if candidate is None:
                    candidate = self.json_by_region.get(region, {}).get(anchor.upper())
                if candidate is not None:
                    statute = candidate
                    break
            if statute is None and region in self.json_by_region:
                statute = self.json_by_region[region].get(norm_name(record["name"]))
            if statute is not None:
                self.json_full[uid] = statute
                self.full_blocks[uid] = json_blocks(statute)
                self.full_sources[uid] = (
                    f"{SOURCE_JSON[region]} · {statute.get('id', '')}（{statute.get('cn', '')}）"
                )
                continue
            # 2) HTML 全文库 / 核心法条库（按 full_ref 顺序）
            found = False
            for part in full_ref.split("；"):
                if "#" not in part:
                    continue
                filename, anchor = part.split("#", 1)
                filename = filename.strip()
                anchor = anchor.strip()
                if filename not in self.html_docs:
                    continue
                # 跳过国际全文库 HTML（EU/US/KR 已由 JSON 处理）
                if "立法全文库" in filename:
                    continue
                body = html_section_text(self.html_docs[filename], anchor)
                if body:
                    self.full_blocks[uid] = [body]
                    self.full_sources[uid] = f"{filename}#{anchor}"
                    self.html_full[uid] = (filename, anchor)
                    found = True
                    break
            if not found and full_ref:
                # 没有可提取文本但保留来源线索（交由元数据展示）
                continue

    def has_full(self, record: dict) -> bool:
        return bool(self.full_blocks.get(record["uid"]))


def metadata_header(record: dict, dataset: Dataset, part: tuple[int, int] | None = None) -> str:
    uid = record["uid"]
    full_label = record.get("fulltext_label") or "无"
    source = dataset.full_sources.get(uid) or record.get("full_ref") or record.get("url") or "见总目录"
    rows = [
        ("统一编号", uid),
        ("法域", f"{record.get('jur', '')}{(' / ' + record['jur_sub']) if record.get('jur_sub') else ''}"),
        ("效力层级", record.get("level", "")),
        ("发布机关", record.get("issuer", "")),
        ("公布 / 施行", f"{record.get('pub') or '未知'} / {record.get('eff') or '未知'}"),
        ("时效状态", record.get("status", "")),
        ("文件形态", record.get("doc_type", "")),
        ("主标签 / 主题", f"{record.get('primary', '')} / {record.get('topics_str', '')}"),
        ("收录库", record.get("libs", "")),
        ("全文情况", full_label),
        ("来源", source),
    ]
    lines = [
        f"> {TAG} · 数据合规法规库 ｜ 来源：WorkBuddy AI「法条查询」项目 ｜ 快照 {SNAPSHOT_DATE}",
        ">",
        "> 本笔记用于检索与理解，不替代官方文本；法规时效、效力与准确表述请以官方发布为准。",
        "",
        f"# {record['name']}",
    ]
    if part:
        lines.append(f"\n> 本条正文较长，按段落拆为第 {part[0]}/{part[1]} 部分；完整结构请参见同标题其余部分。")
    lines += ["", "| 字段 | 内容 |", "| --- | --- |"]
    for key, value in rows:
        lines.append(f"| {key} | {safe_cell(value)} |")
    notes = safe_text(record.get("notes"))
    if notes:
        lines += ["", "## 要点 / 要旨", "", notes]
    gaps = safe_text(record.get("gaps_str"))
    if gaps:
        lines += ["", f"> 缺失/待核：{gaps}"]
    return "\n".join(lines)


def build_record_notes(record: dict, dataset: Dataset, used_titles: set[str]) -> list[dict]:
    uid = record["uid"]
    base_name = sanitize_title(safe_text(record.get("name")) or uid)
    if len(base_name) > 100:
        base_name = base_name[:98].rstrip() + "…"

    def unique(title: str) -> str:
        candidate = sanitize_title(title)[:120]
        if candidate.casefold() not in used_titles:
            used_titles.add(candidate.casefold())
            return candidate
        for suffix in (f"（{uid}）", f"（{uid}-{len(used_titles) + 1}）"):
            candidate = sanitize_title(title[: 120 - len(suffix)] + suffix)[:120]
            if candidate.casefold() not in used_titles:
                used_titles.add(candidate.casefold())
                return candidate
        candidate = sanitize_title(f"{base_name[:100]}（{uid}）")
        used_titles.add(candidate.casefold())
        return candidate

    tags = normalize_tags(
        [
            TAG,
            "数据合规",
            record.get("jur", ""),
            record.get("level", ""),
            record.get("primary", ""),
            record.get("status", ""),
            "全文" if dataset.has_full(record) else "目录",
            *[part.strip() for part in str(record.get("topics_str") or "").split("；")],
        ]
    )
    aliases = normalize_aliases(
        [
            record.get("name_orig", ""),
            *[part.strip() for part in str(record.get("alias") or "").split("；")],
        ]
    )
    folder = (
        f"{sanitize_folder_segment(record.get('jur', '其他'))}/"
        f"{sanitize_folder_segment(record.get('level', '其他'))}"
    )
    notes: list[dict] = []

    if dataset.has_full(record):
        blocks = dataset.full_blocks[uid]
        header = metadata_header(record, dataset)
        # 先按正文分片；元数据头在每一片都带上
        parts = split_blocks(blocks, BODY_PART_LIMIT)
        # 再兜底：若某片 + 头部超限，继续按更小限制拆
        while True:
            oversized = [
                (idx, len(part))
                for idx, part in enumerate(parts)
                if len(header) + len(part) + 80 > CONTENT_SAFETY_LIMIT
            ]
            if not oversized:
                break
            idx, _ = oversized[0]
            smaller = split_blocks([parts[idx]], max(10_000, len(parts[idx]) // 2))
            if len(smaller) <= 1:
                # 硬切
                text = parts[idx]
                half = len(text) // 2
                smaller = [text[:half], text[half:]]
            parts = parts[:idx] + smaller + parts[idx + 1 :]
        total = len(parts)
        for index, part_text in enumerate(parts, start=1):
            title = unique(base_name if total == 1 else f"{base_name}（{index}/{total}）")
            body = (
                metadata_header(record, dataset, (index, total) if total > 1 else None)
                + "\n\n## 条文全文"
                + (f"（第 {index}/{total} 部分）" if total > 1 else "")
                + "\n\n"
                + part_text
            )
            notes.append(
                {
                    "title": title,
                    "folder": folder,
                    "content": body[:MAX_NOTE_CHARS],
                    "tags": tags,
                    "aliases": aliases,
                }
            )
    else:
        body = (
            metadata_header(record, dataset)
            + "\n\n## 全文获取"
            + "\n\n本条目在当前数据集中仅有目录/要旨信息，未附可检索全文。"
            + (f"\n\n- 原始全文位置：{safe_text(record.get('full_ref'))}" if record.get("full_ref") else "")
            + (f"\n- 官方/来源链接：{safe_text(record.get('url'))}" if record.get("url") else "")
            + "\n\n如需引用具体条文，请以官方发布文本或原始全文库为准。"
        )
        notes.append(
            {
                "title": unique(base_name),
                "folder": folder,
                "content": body[:MAX_NOTE_CHARS],
                "tags": tags,
                "aliases": aliases,
            }
        )
    return notes


def overview_note(spec: BaseSpec, dataset: Dataset) -> dict:
    records = spec.records
    full_records = [r for r in records if dataset.has_full(r)]
    jur = Counter(r.get("jur", "") for r in records)
    level = Counter(r.get("level", "") for r in records)
    status = Counter(r.get("status", "") for r in records)
    libraries = Counter()
    for record in records:
        # libs 是中文分号分隔的字符串（个别可能是列表）
        raw = record.get("libs") or ""
        items = raw if isinstance(raw, list) else str(raw).split("；")
        for item in items:
            if str(item).strip():
                libraries[str(item).strip()] += 1
    full_text_names = [r["name"] for r in full_records]
    lines = [
        f"# 使用说明 · {spec.name}",
        "",
        f"> {TAG} · 数据合规法规库 ｜ 来源：WorkBuddy AI「法条查询」项目 ｜ 快照 {SNAPSHOT_DATE}",
        "",
        "## 本知识库范围",
        "",
        f"- 分知识库：**{spec.name}**",
        f"- 收录记录：**{len(records)}** 条（可检索全文 **{len(full_records)}** 篇；仅目录/要旨 **{len(records) - len(full_records)}** 条）",
        f"- 法域分布：" + "、".join(f"{k} {v}" for k, v in jur.most_common()),
        f"- 主要效力层级：" + "、".join(f"{k} {v}" for k, v in level.most_common(12)),
        f"- 时效状态：" + "、".join(f"{k} {v}" for k, v in status.most_common()),
        f"- 来源资料库：" + "、".join(f"{k}（{v}）" for k, v in libraries.most_common()),
        "",
        "## 文件组织与笔记结构",
        "",
        "- 目录按「法域 / 效力层级」分文件夹；一篇笔记对应一条法规（超长法规按条文拆成 `（1/N）` 多篇，连续检索即可）。",
        "- 每篇笔记包含：统一编号（如 `CN-001`）、法域、效力层级、发布机关、公布/施行日期、时效状态、标签、要点/要旨、来源；有全文的条目在「条文全文」下给出逐条文本。",
        "- 仅有目录/要旨的条目在「全文获取」中给出原始全文位置或官方链接，可回查原始资料库。",
        "- 推荐检索词：法规名称（如「个人信息保护法」）、统一编号（如 `CN-001`）、主题（如「数据跨境」「自动化决策」）、法域/层级标签。",
        "",
        "## 边界与使用提示",
        "",
        "- 数据来自 WorkBuddy AI「法条查询」项目整理结果（整理说明.md / 法规政策总目录.json，生成于 2026-12-24）；原始资料与各官方发布文本可能存在时间差，正式引用前请核对官方最新版本。",
        "- 本知识库用于检索、理解与辅助研究，不构成法律意见，也不能替代 IDCA 审查规则/证据链的法定条文依据。",
        "- 平台单库限制为 500 篇 / 200 万字 / 单篇 20 万字：本「法条查询」项目按法域拆成多个分知识库；本库为其中之一。全部 7 个分库可在知识库页按法域选择。",
    ]
    if spec.overview_extra:
        lines += ["", spec.overview_extra]
    content = "\n".join(lines)
    return {
        "title": f"使用说明 · {spec.name}",
        "folder": "使用说明",
        "content": content,
        "tags": normalize_tags([TAG, "使用说明", "数据合规", "法规目录"]),
        "aliases": [],
    }


def make_specs(dataset: Dataset) -> list[BaseSpec]:
    eu_data = {
        "EU-001", "EU-002", "EU-005", "EU-006", "EU-007", "EU-009", "EU-010",
        "EU-011", "EU-014", "EU-015", "EU-016", "EU-017", "EU-018", "EU-020", "EU-021",
    }
    specs = [
        BaseSpec(
            "cn",
            "法条查询 · 中国",
            "中国数据合规法律法规、规章、规范性文件、地方性法规、国家标准/行业/团体标准、政策与监管问答目录及可获取全文（448 条，快照 2026-12-27）。",
            lambda r: r.get("jur") in ("中国", "中国香港", "中国澳门", "中国台湾"),
            "中国库覆盖：法律、行政法规、部门规章、规范性文件、地方性法规、司法解释、国家标准（114 项）、行业标准（20 项）、团体标准（52 项）、政策文件、监管问答、备案与申报等。",
        ),
        BaseSpec(
            "eu_data",
            "法条查询 · 欧盟数据与数字规则",
            "欧盟数据保护、数字市场、数据共享、数字身份、支付、健康数据、充分性决定等法规与指南（15 条，含 GDPR、DSA、DMA、Data Act、EHDS、eIDAS 2.0 等）。",
            lambda r: r.get("uid") in eu_data,
            "本库为欧盟数据与数字规则；AI Act、AI Omnibus、DORA、CRA、NIS2、ENISA 等另见「法条查询 · 欧盟人工智能与网络安全」。",
        ),
        BaseSpec(
            "eu_ai",
            "法条查询 · 欧盟人工智能与网络安全",
            "欧盟 AI Act、AI Omnibus、网络安全（NIS2、CRA、DORA、ENISA）与 AI 指南/行动计划（11 条）。",
            lambda r: r.get("jur") == "欧盟" and r.get("uid") not in eu_data,
            "本库为欧盟人工智能与网络安全；GDPR、DSA、DMA、Data Act 等数据与数字规则另见「法条查询 · 欧盟数据与数字规则」。",
        ),
        BaseSpec(
            "us_federal",
            "法条查询 · 美国联邦与行业规则",
            "美国联邦隐私/数据/信用/健康/网络安全法律、行政法规、总统行政令与行业规则，并含各州综合性隐私法汇总（39 条）。",
            lambda r: r.get("jur") == "美国" and r.get("level") not in ("州法律", "州行政法规"),
            "本库包含联邦法律、联邦行政法规、总统行政令、行业规则与政策文件；各州州法与州行政法规另见「法条查询 · 美国各州隐私与AI法」。",
        ),
        BaseSpec(
            "us_states",
            "法条查询 · 美国各州隐私与AI法",
            "美国加州、弗吉尼亚、科罗拉多、得克萨斯、犹他、华盛顿等州隐私与人工智能法律及州行政法规（17 条，含新增科罗拉多 AI 法案）。",
            lambda r: r.get("jur") == "美国" and r.get("level") in ("州法律", "州行政法规"),
            "本库为各州隐私与人工智能法；美国联邦法律、行政法规、行政令与行业规则另见「法条查询 · 美国联邦与行业规则」。",
        ),
        BaseSpec(
            "kr",
            "法条查询 · 韩国",
            "韩国个人信息保护法、AI 基本法、数据基本法、网络法、信用信息法、位置信息法等法律及施行令（16 条）。",
            lambda r: r.get("jur") == "韩国",
        ),
        BaseSpec(
            "intl_other",
            "法条查询 · 其他国际",
            "英国、新加坡、日本、印度、巴西、澳大利亚、加拿大、国际组织与国际标准等其他法域法规目录与可获取全文（108 条，含新增日本 10 条全文，快照 2026-12-27）。",
            lambda r: r.get("jur") not in ("中国", "中国香港", "中国澳门", "中国台湾", "欧盟", "美国", "韩国"),
        ),
    ]
    for spec in specs:
        spec.records = [r for r in dataset.records if spec.matcher(r)]
        spec.records.sort(key=lambda r: r.get("uid", ""))
    return specs


def build_all_notes(dataset: Dataset, specs: list[BaseSpec]) -> list[dict]:
    assigned: set[str] = set()
    for spec in specs:
        used_titles: set[str] = set()
        notes: list[dict] = [overview_note(spec, dataset)]
        used_titles.add(notes[0]["title"].casefold())
        for record in spec.records:
            if record["uid"] in assigned:
                raise RuntimeError(f"记录被分配到多个分库：{record['uid']}")
            assigned.add(record["uid"])
            notes.extend(build_record_notes(record, dataset, used_titles))
        spec.notes = notes
    missing = {r["uid"] for r in dataset.records} - assigned
    if missing:
        raise RuntimeError(f"有记录未分配：{sorted(missing)[:10]}")
    return specs


def validate_specs(specs: list[BaseSpec]) -> None:
    errors: list[str] = []
    for spec in specs:
        content_chars = sum(len(note["content"]) for note in spec.notes)
        full_count = sum(1 for r in spec.records)
        if len(spec.notes) > MAX_NOTES_PER_KB:
            errors.append(f"{spec.name}: 笔记数 {len(spec.notes)} 超过 {MAX_NOTES_PER_KB}")
        if content_chars > KB_SAFETY_CHARS:
            errors.append(f"{spec.name}: 总字数 {content_chars} 超过安全线 {KB_SAFETY_CHARS}")
        for note in spec.notes:
            if len(note["content"]) > CONTENT_SAFETY_LIMIT:
                errors.append(
                    f"{spec.name} / {note['title']}: 单篇 {len(note['content'])} 超过安全线"
                )
            if len(note["title"]) > 120:
                errors.append(f"{spec.name}: 标题过长 {note['title']}")
            if not note["title"].strip():
                errors.append(f"{spec.name}: 空标题")
        titles = [n["title"].casefold() for n in spec.notes]
        if len(titles) != len(set(titles)):
            errors.append(f"{spec.name}: 标题重复")
    if errors:
        raise RuntimeError("校验失败：\n" + "\n".join(errors))


def print_dry_run(specs: list[BaseSpec], dataset: Dataset) -> None:
    total_notes = total_chars = total_records = total_full = 0
    print(f"{'分库':34s} {'记录':>5s} {'全文':>5s} {'笔记':>5s} {'字数':>10s} {'最大篇':>8s}")
    for spec in specs:
        chars = sum(len(n["content"]) for n in spec.notes)
        max_note = max(len(n["content"]) for n in spec.notes)
        full = sum(1 for r in spec.records if dataset.has_full(r))
        total_notes += len(spec.notes)
        total_chars += chars
        total_records += len(spec.records)
        total_full += full
        print(
            f"{spec.name:34s} {len(spec.records):5d} {full:5d} {len(spec.notes):5d} {chars:10d} {max_note:8d}"
        )
    print(
        f"{'合计':34s} {total_records:5d} {total_full:5d} {total_notes:5d} {total_chars:10d}"
    )
    print("限制：单库 ≤500 篇 / ≤2,000,000 字 / 单篇 ≤200,000 字；已按安全线校验。")


def user_identity(email: str) -> dict[str, Any]:
    db_path = REPO_ROOT / "var" / "idca.db"
    con = sqlite3.connect(db_path)
    try:
        row = con.execute(
            "select id,email,tenant_id,is_active from users where email = ?", (email,)
        ).fetchone()
        if not row:
            raise SystemExit(f"找不到用户：{email}")
        uid, user_email, tenant_id, active = row
        if not active:
            raise SystemExit(f"用户已停用：{email}")
        roles = [
            r[0]
            for r in con.execute(
                "select r.code from roles r join user_roles ur on ur.role_id=r.id where ur.user_id=?",
                (uid,),
            ).fetchall()
        ]
        return {"id": uid, "email": user_email, "tenant_id": tenant_id, "roles": roles}
    finally:
        con.close()


def make_headers(user: dict[str, Any]) -> dict[str, str]:
    token, _ = create_access_token(
        user_id=user["id"], tenant_id=user["tenant_id"], roles=user["roles"]
    )
    return {"Authorization": f"Bearer {token}"}


async def list_bases(client: httpx.AsyncClient, headers: dict[str, str]) -> list[dict]:
    response = await client.get(
        "/api/v1/knowledge/workspace/bases", headers=headers, timeout=60
    )
    response.raise_for_status()
    return response.json()["data"]["items"]


async def delete_base(client: httpx.AsyncClient, headers: dict[str, str], base_id: str) -> None:
    response = await client.delete(
        f"/api/v1/knowledge/workspace/bases/{base_id}", headers=headers, timeout=120
    )
    response.raise_for_status()


async def import_base(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    spec: BaseSpec,
    existing: dict[str, dict],
    *,
    replace: bool,
) -> dict:
    existing_base = existing.get(spec.name)
    if existing_base is not None:
        if not replace:
            print(f"[跳过] 分库已存在：{spec.name}（id={existing_base['id']}）")
            return {"spec": spec, "skipped": True, "id": existing_base["id"]}
        print(f"[重建] 先移除同名分库：{spec.name}")
        await delete_base(client, headers, existing_base["id"])

    response = await client.post(
        "/api/v1/knowledge/workspace/bases",
        headers=headers,
        json={
            "name": spec.name,
            "description": spec.description[:200],
            "sync_enabled": False,
        },
        timeout=120,
    )
    if response.status_code >= 400:
        raise RuntimeError(f"创建分库失败 {spec.name}: {response.status_code} {response.text[:500]}")
    base_id = response.json()["data"]["id"]
    print(f"[创建] {spec.name} → {base_id}")

    created_total = 0
    for start in range(0, len(spec.notes), IMPORT_BATCH):
        batch = spec.notes[start : start + IMPORT_BATCH]
        payload = {
            "notes": [
                {
                    "title": note["title"],
                    "folder": note.get("folder") or "",
                    "content": note["content"],
                    "tags": note.get("tags") or [],
                    "aliases": note.get("aliases") or [],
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
        if response.status_code >= 400:
            raise RuntimeError(
                f"导入批次失败 {spec.name} #{start}: {response.status_code} {response.text[:500]}"
            )
        data = response.json()["data"]
        created_total += int(data["created_count"])
        if data["skipped_count"]:
            print(f"  [警告] {spec.name} 批次跳过 {data['skipped_count']}：{data['skipped'][:3]}")
    print(f"  [写入] {spec.name}：{created_total}/{len(spec.notes)} 篇")
    if created_total != len(spec.notes):
        raise RuntimeError(f"{spec.name} 仅写入 {created_total}/{len(spec.notes)} 篇")
    return {"spec": spec, "skipped": False, "id": base_id, "created": created_total}


async def sync_bases(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    bases: list[tuple[str, str]],
) -> list[dict]:
    """对指定 (name, id) 开启同步并等待完成；逐个输出耗时/结果。"""
    results: list[dict] = []
    for name, base_id in bases:
        started = datetime.now()
        print(f"[同步] 开启并上传云端：{name} …", flush=True)
        try:
            response = await client.patch(
                f"/api/v1/knowledge/workspace/bases/{base_id}",
                headers=headers,
                json={"sync_enabled": True},
                timeout=1800,
            )
            elapsed = (datetime.now() - started).total_seconds()
            if response.status_code >= 400:
                print(f"  [失败] {response.status_code} {response.text[:400]}")
                results.append({"name": name, "id": base_id, "ok": False, "error": response.text[:500]})
                continue
            data = response.json()["data"]
            ok = bool(data.get("sync_enabled")) and not data.get("sync_error")
            print(
                f"  [{'完成' if ok else '失败'}] {elapsed:.1f}s notes={data.get('note_count')} chars={data.get('char_count')} sync_error={data.get('sync_error')!r}"
            )
            results.append(
                {
                    "name": name,
                    "id": base_id,
                    "ok": ok,
                    "elapsed_s": round(elapsed, 1),
                    "note_count": data.get("note_count"),
                    "char_count": data.get("char_count"),
                    "sync_error": data.get("sync_error", ""),
                }
            )
        except Exception as exc:  # noqa: BLE001
            elapsed = (datetime.now() - started).total_seconds()
            print(f"  [异常] {elapsed:.1f}s {type(exc).__name__}: {exc}")
            results.append(
                {"name": name, "id": base_id, "ok": False, "elapsed_s": round(elapsed, 1), "error": str(exc)[:500]}
            )
    return results


async def run_async(args: argparse.Namespace) -> int:
    dataset = Dataset(Path(args.source).expanduser())
    specs = build_all_notes(dataset, make_specs(dataset))
    validate_specs(specs)
    print_dry_run(specs, dataset)
    if args.dry_run:
        return 0
    user = user_identity(args.email)
    headers = make_headers(user)
    print(f"\n导入目标用户：{user['email']}（{user['id']}）")

    async with httpx.AsyncClient(base_url=args.api_base, timeout=httpx.Timeout(1800.0)) as client:
        existing = {item["name"]: item for item in await list_bases(client, headers)}

        if args.sync_only:
            targets = [
                (spec.name, existing[spec.name]["id"])
                for spec in specs
                if spec.name in existing
            ]
            if not targets:
                print("未找到已导入的「法条查询」分库。")
                return 1
            results = await sync_bases(client, headers, targets)
            print(json.dumps(results, ensure_ascii=False, indent=2))
            return 0 if all(item.get("ok") for item in results) else 2

        # 先导入全部分库到本机，再统一开启云端同步（避免每批导入都触发全量镜像）
        imported: list[dict] = []
        for spec in specs:
            imported.append(
                await import_base(client, headers, spec, existing, replace=args.replace)
            )
        bases = await list_bases(client, headers)
        by_name = {item["name"]: item for item in bases}
        print("\n导入后分库状态：")
        for spec in specs:
            item = by_name.get(spec.name)
            if item:
                print(
                    f"  {spec.name}: notes={item['note_count']} chars={item['char_count']} sync={item['sync_enabled']} error={item['sync_error']!r}"
                )

        manifest_path = REPO_ROOT / "var" / "law-query-import-manifest.json"
        manifest = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "snapshot_date": SNAPSHOT_DATE,
            "source": str(Path(args.source).resolve()),
            "user_id": user["id"],
            "user_email": user["email"],
            "total_records": len(dataset.records),
            "bases": [
                {
                    "name": spec.name,
                    "description": spec.description,
                    "id": by_name.get(spec.name, {}).get("id"),
                    "records": len(spec.records),
                    "full_text_records": sum(1 for r in spec.records if dataset.has_full(r)),
                    "notes": len(spec.notes),
                    "chars": sum(len(n["content"]) for n in spec.notes),
                    "max_note_chars": max(len(n["content"]) for n in spec.notes),
                    "notes_created": next(
                        (i.get("created") for i in imported if i["spec"].name == spec.name),
                        None,
                    ),
                    "sync_enabled": by_name.get(spec.name, {}).get("sync_enabled", False),
                    "sync_error": by_name.get(spec.name, {}).get("sync_error", ""),
                }
                for spec in specs
            ],
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"清单已写入：{manifest_path}")

        if args.sync:
            print("\n开始云端同步（供知识库问答与助手检索）…")
            targets = [
                (spec.name, by_name[spec.name]["id"])
                for spec in specs
                if spec.name in by_name
            ]
            sync_results = await sync_bases(client, headers, targets)
            manifest["sync_results"] = sync_results
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            if not all(item.get("ok") for item in sync_results):
                print("部分分库同步失败/异常，可稍后执行 --sync-only 重试。")
                return 2
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="导入 WorkBuddy AI 法条查询项目到 IDCA 知识库")
    parser.add_argument(
        "--source",
        default=r"C:\Users\lenovo\WorkBuddy AI\2026-12-10-15-33-25",
        help="WorkBuddy AI 法条查询项目目录",
    )
    parser.add_argument("--email", required=True, help="目标 IDCA 用户邮箱（导入到该账号的知识库）")
    parser.add_argument("--dry-run", action="store_true", help="只分析/校验并打印分库计划，不写入")
    parser.add_argument("--replace", action="store_true", help="若同名分库已存在，先删除重建")
    parser.add_argument("--sync", action="store_true", help="导入完成后同步到云端供助手检索")
    parser.add_argument("--sync-only", action="store_true", help="不重新导入，仅对已存在分库开启/重试同步")
    parser.add_argument("--api-base", default="http://127.0.0.1:8000", help="IDCA 后端地址")
    return asyncio.run(run_async(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
