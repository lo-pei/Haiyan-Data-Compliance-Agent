"""审查结论的引用快照：构建、报告展示与新旧对比。

快照在审查执行、规则命中时捕获，之后法规语料更新不会改写已落库的快照。
报告只读 ``finding.citation_snapshot``，不回查现行 ``LawArticle``；只有对比接口
``GET /reviews/{review_id}/findings/{finding_id}/citation`` 才实时读取现行语料。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import Finding, LawArticle

CITATION_SCHEMA = "idca-review-citation-v1"

# 快照收录状态：
# - captured：审查时语料中存在该条文，条文原文与版本信息已保存；
# - article_not_indexed：法规代码可识别，但审查时语料中没有该条文；
# - law_code_missing：规则未写法规代码，且无法按法规名称反查。
SNAPSHOT_CAPTURED = "captured"
SNAPSHOT_ARTICLE_NOT_INDEXED = "article_not_indexed"
SNAPSHOT_LAW_CODE_MISSING = "law_code_missing"

DATE_KNOWN = "known"
DATE_PENDING = "pending"
DATE_PENDING_LABEL = "日期待核"
UNKNOWN_VALUE = "未标注"
NO_SNAPSHOT_NOTE = "未保存审查时法条快照"

# 新旧对比结论
STATUS_SAME = "same"
STATUS_CHANGED = "changed"
STATUS_SNAPSHOT_MISSING = "snapshot_missing"
STATUS_CURRENT_UNAVAILABLE = "current_unavailable"

# 对比接口逐项比较的字段（顺序即 changes 列表顺序）
COMPARE_FIELDS: tuple[str, ...] = (
    "article_text",
    "topic",
    "effective_date",
    "corpus_version",
    "source_url",
)


def _text(value: Any) -> str:
    return str(value or "").strip()


def utc_now_iso() -> str:
    """UTC ISO 时间戳，作为快照的 captured_at。"""
    return datetime.now(UTC).isoformat()


def resolve_rule_law_code(rule: Any) -> str:
    """规则 → 法规代码：优先显式 ``law_code``，否则按法规名称反查；识别不了返回空串。

    延迟导入法规更新模块，避免 rules / reviews / law 之间形成导入环。
    """
    from idca.domains.law.updates import law_code_from_name, normalize_law_code

    code = normalize_law_code(getattr(rule, "law_code", None))
    if code:
        return code
    return law_code_from_name(getattr(rule, "law", None))


def resolve_law_articles(articles: list[LawArticle], article_no: str) -> list[LawArticle]:
    """按规则引用的条号找语料行：先精确匹配，再支持「第X条至第Y条」区间与顿号列举。

    区间/列举必须全部条文都在语料中才算命中；只找到一部分按「未收录」处理，
    避免拿半截条文冒充完整引用。返回按条号升序排列的语料行。
    """
    wanted = _text(article_no)
    if not wanted:
        return []
    exact = [row for row in articles if _text(row.article_no) == wanted]
    if exact:
        return exact

    from idca.domains.law.updates import article_number, referenced_numbers

    numbers = referenced_numbers(wanted)
    # 单条引用只认精确条号：避免「第十七条」在精确条缺失时误配「第十七条之一」
    if len(numbers) < 2:
        return []
    by_number: dict[int, LawArticle] = {}
    for row in articles:
        row_no = _text(row.article_no)
        # 区间/列举只展开基本条文，「第X条之一」这类增补条文不参与数字回退
        if "之" in row_no:
            continue
        number = article_number(row_no)
        if number and number not in by_number:
            by_number[number] = row
    rows = [by_number[number] for number in sorted(numbers) if number in by_number]
    return rows if len(rows) == len(numbers) else []


def _first_text(rows: list[LawArticle], attr: str) -> str:
    for row in rows:
        value = _text(getattr(row, attr, ""))
        if value:
            return value
    return ""


def _join_distinct(values: list[str], sep: str = "；") -> str:
    seen: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return sep.join(seen)


def compose_article_text(rows: list[LawArticle]) -> str:
    """把一条引用的语料行拼成快照条文原文；区间引用逐条附条号后拼接。"""
    if not rows:
        return ""
    if len(rows) == 1:
        return _text(rows[0].content)
    return "\n\n".join(
        f"{_text(row.article_no)}\n{_text(row.content)}" for row in rows
    )


def build_citation_snapshot(
    rule: Any,
    *,
    document: Any,
    rule_set_version: str,
    captured_at: str,
    law_code: str,
    articles: list[LawArticle] | None = None,
) -> dict:
    """构建一条审查结论的引用快照（纯函数，便于单测）。

    ``articles`` 是审查执行时从 ``LawArticle`` 解析出的语料行；为空时按法规代码
    是否可识别分别记为 law_code_missing / article_not_indexed。
    """
    rows = list(articles or [])
    code = _text(law_code)
    if not code:
        snapshot_status = SNAPSHOT_LAW_CODE_MISSING
        rows = []
    elif rows:
        snapshot_status = SNAPSHOT_CAPTURED
    else:
        snapshot_status = SNAPSHOT_ARTICLE_NOT_INDEXED

    effective_date = _first_text(rows, "effective_date")
    law = {
        "law_code": code,
        "law_name": _first_text(rows, "law_name") or _text(getattr(rule, "law", "")),
        "article_no": _text(getattr(rule, "article", "")),
        "article_text": compose_article_text(rows),
        "topic": _join_distinct([_text(row.topic) for row in rows]),
        "corpus_version": _join_distinct([_text(row.corpus_version) for row in rows]),
        "effective_date": effective_date,
        # 日期缺失时留空并标记待核：报告/页面显示「日期待核」，不推定为某天生效
        "effective_date_status": DATE_KNOWN if effective_date else DATE_PENDING,
        "source_url": _first_text(rows, "source_url"),
        "snapshot_status": snapshot_status,
    }
    return {
        "schema": CITATION_SCHEMA,
        "captured_at": captured_at,
        "rule": {
            "rule_id": _text(getattr(rule, "id", "")),
            "rule_name": _text(getattr(rule, "name", "")),
            "rule_set_version": _text(rule_set_version),
            "severity": _text(getattr(rule, "severity", "")),
            "category": _text(getattr(rule, "category", "")),
            "suggestion": _text(getattr(rule, "suggestion", "")),
        },
        "document": {
            "document_id": _text(getattr(document, "id", "")),
            "filename": _text(getattr(document, "filename", "")),
            "sha256": _text(getattr(document, "sha256", "")),
            "page_count": int(getattr(document, "page_count", 0) or 0),
        },
        "law": law,
    }


async def load_rule_articles(
    session: AsyncSession, rules: list[Any]
) -> dict[str, list[LawArticle]]:
    """一次性取出规则涉及法规的现行语料行，按 law_code 分组；供执行时捕获快照。"""
    codes: set[str] = set()
    for rule in rules:
        code = resolve_rule_law_code(rule)
        if code:
            codes.add(code)
    grouped: dict[str, list[LawArticle]] = {code: [] for code in codes}
    if not codes:
        return grouped
    rows = await session.scalars(
        select(LawArticle).where(LawArticle.law_code.in_(codes))
    )
    for row in rows:
        grouped.setdefault(row.law_code, []).append(row)
    return grouped


def snapshot_for_rule(
    rule: Any,
    *,
    document: Any,
    rule_set_version: str,
    captured_at: str,
    articles_by_code: dict[str, list[LawArticle]],
) -> tuple[str, dict]:
    """解析法规代码并构建一条规则的快照，返回 (law_code, snapshot)。"""
    code = resolve_rule_law_code(rule)
    rows = (
        resolve_law_articles(articles_by_code.get(code, []), getattr(rule, "article", ""))
        if code
        else []
    )
    snapshot = build_citation_snapshot(
        rule,
        document=document,
        rule_set_version=rule_set_version,
        captured_at=captured_at,
        law_code=code,
        articles=rows,
    )
    return code, snapshot


# --- 报告展示：全部格式共用以下读取逻辑，只读快照，不回查现行 LawArticle ---


def _snapshot_dict(finding: Any) -> dict:
    raw = getattr(finding, "citation_snapshot", None)
    return raw if isinstance(raw, dict) else {}


def snapshot_law(finding: Any) -> dict:
    """取快照里的 law 段；无快照或结构异常时返回空 dict。"""
    law = _snapshot_dict(finding).get("law")
    return law if isinstance(law, dict) and law else {}


def has_citation_snapshot(finding: Any) -> bool:
    return bool(snapshot_law(finding))


def citation_snapshot_status(finding: Any) -> str:
    law = snapshot_law(finding)
    if not law:
        return ""
    status = _text(law.get("snapshot_status"))
    if status in {
        SNAPSHOT_CAPTURED,
        SNAPSHOT_ARTICLE_NOT_INDEXED,
        SNAPSHOT_LAW_CODE_MISSING,
    }:
        return status
    # 兼容手写/早期快照：有原文视为已收录，否则视为未收录
    return SNAPSHOT_CAPTURED if _text(law.get("article_text")) else SNAPSHOT_ARTICLE_NOT_INDEXED


def citation_basis(finding: Any) -> str:
    """报告上的「依据」文本：有快照用快照的法规名+条号，旧数据回退原 law/article。"""
    law = snapshot_law(finding)
    if law:
        name = _text(law.get("law_name")) or _text(getattr(finding, "law", ""))
        article = _text(law.get("article_no")) or _text(getattr(finding, "article", ""))
        return f"{name} {article}".strip()
    return f"{_text(getattr(finding, 'law', ''))} {_text(getattr(finding, 'article', ''))}".strip()


def citation_article_text(finding: Any) -> str:
    return _text(snapshot_law(finding).get("article_text"))


def citation_meta(finding: Any) -> str:
    """快照的版本信息行：语料版本、施行日期（缺失标「日期待核」）与来源。"""
    law = snapshot_law(finding)
    if not law:
        return ""
    version = _text(law.get("corpus_version")) or UNKNOWN_VALUE
    date = _text(law.get("effective_date"))
    if not date or _text(law.get("effective_date_status")) == DATE_PENDING:
        date = DATE_PENDING_LABEL
    source = _text(law.get("source_url")) or UNKNOWN_VALUE
    return f"语料版本：{version}；施行日期：{date}；来源：{source}"


def citation_missing_reason(finding: Any) -> str:
    """快照未收录条文时的明确说明，禁止用现行语料冒充。"""
    status = citation_snapshot_status(finding)
    if status == SNAPSHOT_LAW_CODE_MISSING:
        return "审查时无法确定该法规代码，未保存条文原文；请人工核对法规依据。"
    if status == SNAPSHOT_ARTICLE_NOT_INDEXED:
        return "审查时语料未收录该条文，未保存条文原文；请以官方发布文本为准。"
    return "审查时未保存该条文原文；请以官方发布文本为准。"


def citation_compact_line(finding: Any) -> str:
    """管理层摘要等紧凑场景的单行快照说明（不含列表前缀）。"""
    name = _text(getattr(finding, "rule_name", ""))
    basis = citation_basis(finding)
    prefix = f"{name}（{basis}）：" if name else f"{basis}：" if basis else ""
    if not has_citation_snapshot(finding):
        return (
            f"{prefix}{NO_SNAPSHOT_NOTE}：以上依据来自规则记录，"
            "未与审查时法规语料比对。"
        )
    if citation_snapshot_status(finding) != SNAPSHOT_CAPTURED:
        return f"{prefix}{citation_missing_reason(finding)}"
    text = " ".join(citation_article_text(finding).split())
    return f"{prefix}审查时条文原文「{text}」；{citation_meta(finding)}"


# --- 新旧对比：实时读取现行 LawArticle，与审查时快照逐字段比较 ---


async def citation_comparison(session: AsyncSession, finding: Finding | Any) -> dict:
    """返回 /citation 接口的 data：snapshot / current / changed / changes / status。"""
    raw = getattr(finding, "citation_snapshot", None)
    snapshot = raw if isinstance(raw, dict) else {}
    law = snapshot_law(finding)
    has_snapshot = bool(law)

    finding_code = _text(getattr(finding, "law_code", ""))
    if not finding_code:
        finding_code = resolve_rule_law_code(finding)
    finding_article = _text(getattr(finding, "article", ""))
    finding_law_name = _text(getattr(finding, "law", ""))

    if has_snapshot:
        code = _text(law.get("law_code")) or finding_code
        article_no = _text(law.get("article_no")) or finding_article
        law_name_hint = _text(law.get("law_name")) or finding_law_name
    else:
        code = finding_code
        article_no = finding_article
        law_name_hint = finding_law_name

    rows: list[LawArticle] = []
    if code:
        articles = list(
            await session.scalars(select(LawArticle).where(LawArticle.law_code == code))
        )
        rows = resolve_law_articles(articles, article_no)

    available = bool(rows)
    if available:
        current_law_name = _first_text(rows, "law_name") or law_name_hint
        current_text = compose_article_text(rows)
        current_topic = _join_distinct([_text(row.topic) for row in rows])
        current_corpus = _join_distinct([_text(row.corpus_version) for row in rows])
        current_date = _first_text(rows, "effective_date")
        current_source = _first_text(rows, "source_url")
    else:
        current_law_name = law_name_hint
        current_text = current_topic = current_corpus = current_date = current_source = ""

    current = {
        "available": available,
        "law_code": code,
        "law_name": current_law_name,
        "article_no": article_no,
        "article_text": current_text,
        "topic": current_topic,
        "corpus_version": current_corpus,
        "effective_date": current_date,
        "source_url": current_source,
        "message": "",
    }

    if not has_snapshot:
        current["message"] = (
            "未保存审查时法条快照；current 为现行语料条文，不代表审查当时的依据。"
            if available
            else "未保存审查时法条快照，且现行语料中未找到对应条文。"
        )
        return {
            "snapshot": snapshot,
            "current": current,
            "changed": None,
            "changes": [],
            "status": STATUS_SNAPSHOT_MISSING,
        }

    snapshot_status = _text(law.get("snapshot_status"))
    captured = snapshot_status == SNAPSHOT_CAPTURED or (
        not snapshot_status and bool(_text(law.get("article_text")))
    )
    if not captured or not available:
        if snapshot_status == SNAPSHOT_LAW_CODE_MISSING:
            current["message"] = (
                "审查时无法确定该法规代码，未保存条文原文，无法与现行语料比对。"
            )
        elif not captured:
            current["message"] = (
                "审查时快照未收录该条文原文，无法与现行语料比对。"
                if available
                else "审查时快照未收录该条文原文，且现行语料中未找到该条文。"
            )
        else:
            current["message"] = "现行语料中未找到该条文，无法比对。"
        return {
            "snapshot": snapshot,
            "current": current,
            "changed": None,
            "changes": [],
            "status": STATUS_CURRENT_UNAVAILABLE,
        }

    changes = [
        field
        for field in COMPARE_FIELDS
        if _text(law.get(field)) != _text(current.get(field))
    ]
    current["message"] = (
        "现行语料与审查时快照存在差异。" if changes else "现行语料与审查时快照一致。"
    )
    return {
        "snapshot": snapshot,
        "current": current,
        "changed": bool(changes),
        "changes": changes,
        "status": STATUS_CHANGED if changes else STATUS_SAME,
    }
