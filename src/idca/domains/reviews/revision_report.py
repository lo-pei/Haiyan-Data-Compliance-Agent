"""审查报告中的「修订稿复查（人工确认）」章节：收集与三格式渲染。

- 只纳入已经人工确认、当前仍为 ready、且任务/原审查与报告一致的复查；
   未确认、pending、new_review_failed 不进入报告；
- 已确认复查若存在逐项处置，追加逐项处置摘要与每个旧问题下的人工处置；
   没有任何逐项处置时输出与之前完全一致（不追加任何行/段落）；
- 已确认复查若存在整单确认的追加式更正，追加「确认更正记录」（仅在有更正时
   输出，无更正的既有报告字节保持不变）；
- 没有已确认复查时不输出任何内容，既有报告字节保持不变；
- 复查只是比对线索，不自动结案，也不改变整改任务状态或原结论。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import RemediationTask, Review, RevisionCheck

SECTION_TITLE = "修订稿复查（人工确认）"
SECTION_INTRO = (
    "以下为已人工确认的修订稿复查结果。复查仅为比对线索，不自动结案，"
    "也不改变整改任务状态、验收字段或原审查复核结论。"
)
NO_OLD_FINDINGS = "原审查没有可比对的问题。"
NO_NEW_FINDINGS = "未发现新增问题。"
EMPTY_EVIDENCE = "（无）"
SEVERITY_LABEL = {"high": "高", "medium": "中", "low": "低"}
NEXT_SECTION = {"四": "五", "五": "六", "六": "七", "七": "八"}
DISPOSITION_EMPTY_NOTE = "（未填写）"
DISPOSITION_UNKNOWN_ACTOR = "（未记录）"
DISPOSITION_MISSING = "未逐项处置"


def next_section_index(index: str) -> str:
    """章节序号顺延：四→五、五→六、六→七。"""
    return NEXT_SECTION.get(index, "八")


async def confirmed_checks_for_report(
    session: AsyncSession, tenant_id: str, review: Review
) -> list[dict]:
    """收集当前被报告原审查下已人工确认且仍可比较的复查载荷（按确认时间正序）。"""
    # 延迟导入：revision_checks 依赖 service，而 service 依赖 report（本模块被 report 引用）
    from idca.domains.reviews.revision_checks import RevisionCheckService

    rows = await session.scalars(
        select(RevisionCheck)
        .join(RemediationTask, RevisionCheck.task_id == RemediationTask.id)
        .where(
            RevisionCheck.tenant_id == tenant_id,
            RevisionCheck.original_review_id == review.id,
            RevisionCheck.confirmed_decision != "",
            RemediationTask.tenant_id == tenant_id,
            RemediationTask.source == "review",
            RemediationTask.source_id == review.id,
        )
        .order_by(
            RevisionCheck.confirmed_at,
            RevisionCheck.created_at,
            RevisionCheck.id,
        )
    )
    service = RevisionCheckService(session)
    collected: list[dict] = []
    for check in rows:
        payload = await service.read(tenant_id, check)
        # 仅已确认且新审查当前仍完成（ready）的复查进入报告
        if payload["status"] != "ready" or not payload["confirmation"]:
            continue
        if payload["original_review"]["id"] != review.id:
            continue
        collected.append(payload)
    return collected


def _as_dict(value) -> dict:
    """报告载荷兼容 dict / Pydantic 读模型 / 简单对象，统一按字典读取。"""
    if isinstance(value, dict):
        return value
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump()
    if hasattr(value, "__dict__"):
        return vars(value)
    return {}


def _review_info(check, key: str) -> dict:
    return _as_dict(_as_dict(check).get(key))


def _comparison(check) -> dict:
    return _as_dict(_as_dict(check).get("comparison"))


def _confirmation(check) -> dict:
    return _as_dict(_as_dict(check).get("confirmation"))


def _disposition_list(check) -> list[dict]:
    """已保存的逐项处置（兼容 dict / Pydantic / 简单对象载荷）。"""
    raw = _as_dict(check).get("dispositions")
    if not isinstance(raw, list):
        return []
    items = [_as_dict(entry) for entry in raw]
    return [item for item in items if item.get("finding_id")]


def _disposition_index(check) -> dict[str, dict]:
    return {
        str(item.get("finding_id") or ""): item
        for item in _disposition_list(check)
    }


def _amendment_list(check) -> list[dict]:
    """整单确认的追加式更正记录（按更正时间正序，兼容 dict / Pydantic 载荷）。"""
    raw = _as_dict(check).get("amendments")
    if not isinstance(raw, list):
        return []
    items = [_as_dict(entry) for entry in raw]
    return [item for item in items if item.get("id")]


def _amendment_line(number: int, item: dict) -> str:
    """单条更正的报告文本：更正前后结论、时间、操作者、理由与更正后意见。"""
    previous = (
        item.get("previous_decision_label")
        or item.get("previous_decision")
        or "（未记录）"
    )
    current = item.get("decision_label") or item.get("decision") or "（未记录）"
    amended_by = item.get("amended_by") or "（未记录）"
    reason = item.get("reason") or "（未填写）"
    note = item.get("note") or "（未记录）"
    first_seen = _time_text(item.get("created_at"))
    return (
        f"确认更正 #{number}：{first_seen} 由 {amended_by} 将「{previous}」更正为"
        f"「{current}」；更正理由：{reason}；更正后确认意见：{note}"
    )


def _disposition_summary_line(check: dict, dispositions: list[dict]) -> str:
    """逐项处置摘要：优先用后端读出的统计，缺省时按处置列表与比对回退计算。"""
    summary = _as_dict(_as_dict(check).get("disposition_summary"))
    old_total = len(_comparison(check).get("old_findings") or [])

    def count(decision: str) -> int:
        if decision in summary:
            return int(summary.get(decision) or 0)
        return sum(
            1 for item in dispositions if item.get("decision") == decision
        )

    total = summary.get("total")
    total = old_total if total is None else int(total or 0)
    undisposed = summary.get("undisposed")
    undisposed = (
        max(total - len(dispositions), 0)
        if undisposed is None
        else int(undisposed or 0)
    )
    return (
        f"逐项处置摘要：已逐项处置 {len(dispositions)}/{total} 项"
        f"（确认已整改 {count('resolved')} 项、仍需处理 {count('still_open')} 项、"
        f"材料不足 {count('insufficient')} 项；未逐项处置 {undisposed} 项）。"
    )


def _disposition_detail(disposition: dict | None) -> str:
    """单个旧问题的人工处置行；未处置时明确标注，绝不显示为已整改。"""
    if not disposition:
        return f"人工处置：{DISPOSITION_MISSING}"
    label = (
        disposition.get("decision_label")
        or disposition.get("decision")
        or "（未知）"
    )
    note = disposition.get("note") or ""
    note_text = note if note.strip() else DISPOSITION_EMPTY_NOTE
    decided_by = disposition.get("decided_by") or DISPOSITION_UNKNOWN_ACTOR
    return (
        f"人工处置：{label}；处置说明：{note_text}；"
        f"处置人：{decided_by}；处置时间：{_time_text(disposition.get('decided_at'))}"
    )


def _filename(check: dict) -> str:
    return _review_info(check, "new_review").get("document_filename") or "（未提供文件名）"


def _severity(value) -> str:
    return SEVERITY_LABEL.get(value or "", value or "") or "（未知）"


def _yes_no(value) -> str:
    return "是" if value else "否"


def _quote(value) -> str:
    text = value or ""
    return text if text.strip() else EMPTY_EVIDENCE


def _time_text(value) -> str:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return "（未记录）"
    if not isinstance(value, datetime):
        return "（未记录）"
    moment = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def _disclaimer(check: dict) -> str:
    text = _comparison(check).get("disclaimer")
    if text:
        return text
    # 延迟导入避免与 report → revision_report 的模块加载顺序冲突
    from idca.domains.reviews.revision_checks import DISCLAIMER

    return DISCLAIMER


def _info_lines(check: dict) -> list[str]:
    confirmation = _confirmation(check)
    comparison = _comparison(check)
    original_review = _review_info(check, "original_review")
    new_review = _review_info(check, "new_review")
    summary = comparison.get("summary") or {}
    lines = [
        f"修订稿审查文件：{new_review.get('document_filename') or '（未提供文件名）'}",
        f"原规则集版本：{original_review.get('rule_set_version') or '（未记录）'}",
        f"修订稿规则集版本：{new_review.get('rule_set_version') or '（未记录）'}",
    ]
    if comparison.get("rule_set_changed"):
        lines.append(f"规则集版本变化警告：{comparison.get('rule_set_warning') or ''}")
    else:
        lines.append("规则集版本变化：无")
    lines += [
        f"人工确认结论：{confirmation.get('decision_label') or ''}",
        f"确认意见：{confirmation.get('note') or ''}",
        f"确认人：{confirmation.get('confirmed_by') or ''}",
        f"确认时间：{_time_text(confirmation.get('confirmed_at'))}",
        (
            "比对摘要：原问题 {total} 项（仍需处理 {still} 项、未再次命中 {maybe} 项、"
            "旧规则不可用 {unavailable} 项）；新增问题 {new_total} 项。"
        ).format(
            total=summary.get("original_total", 0),
            still=summary.get("still_present", 0),
            maybe=summary.get("possibly_resolved", 0),
            unavailable=summary.get("rule_unavailable", 0),
            new_total=summary.get("new_total", 0),
        ),
    ]
    amendments = _amendment_list(check)
    if amendments:
        lines.append(
            f"确认更正记录：共 {len(amendments)} 次（原确认保留，以下按更正时间正序；"
            "此后以最新有效确认与更正记录为准）"
        )
        for number, item in enumerate(amendments, start=1):
            lines.append(_amendment_line(number, item))
    dispositions = _disposition_list(check)
    if dispositions:
        lines.append(_disposition_summary_line(check, dispositions))
    return lines


def _old_item_heading(number: int, item: dict) -> str:
    original = item.get("original") or {}
    return (
        f"{number}. {original.get('rule_name') or '（未命名规则）'}"
        f"（规则编号：{original.get('rule_id') or '（无）'}；"
        f"严重度：{_severity(original.get('severity'))}；"
        f"本任务对应问题：{_yes_no(original.get('is_task_finding'))}）"
    )


def _old_item_details(
    item: dict,
    *,
    disposition: dict | None = None,
    show_disposition: bool = False,
) -> list[str]:
    original = item.get("original") or {}
    matched = item.get("matched") or {}
    details = [
        f"复查线索：{item.get('outcome_label') or ''}",
        f"原证据：{_quote(original.get('evidence_quote'))}",
        f"新稿证据：{_quote(matched.get('evidence_quote')) if matched else EMPTY_EVIDENCE}",
    ]
    if show_disposition:
        details.append(_disposition_detail(disposition))
    return details


def _new_item_heading(number: int, item: dict) -> str:
    return (
        f"{number}. {item.get('rule_name') or '（未命名规则）'}"
        f"（规则编号：{item.get('rule_id') or '（无）'}；"
        f"严重度：{_severity(item.get('severity'))}）"
    )


def render_markdown_section(checks: list[dict], index: str) -> list[str]:
    """生成 Markdown 章节行（末尾保留一个空行，便于其后接下一章节）。"""
    lines = [f"## {index}、{SECTION_TITLE}", "", SECTION_INTRO, ""]
    for number, check in enumerate(checks, start=1):
        lines += [f"### {number}. 修订稿：{_filename(check)}", ""]
        lines += [f"- {line}" for line in _info_lines(check)]
        comparison = _comparison(check)
        disposition_list = _disposition_list(check)
        disposition_index = _disposition_index(check)
        show_disposition = bool(disposition_list)
        lines += ["", "**原问题逐项比对**", ""]
        old_items = comparison.get("old_findings") or []
        if not old_items:
            lines += [NO_OLD_FINDINGS, ""]
        for item_number, item in enumerate(old_items, start=1):
            lines.append(_old_item_heading(item_number, item))
            original = item.get("original") or {}
            disposition = disposition_index.get(
                str(original.get("finding_id") or "")
            )
            for detail in _old_item_details(
                item,
                disposition=disposition,
                show_disposition=show_disposition,
            ):
                lines.append(f"   - {detail}")
        if old_items:
            lines.append("")
        lines += ["**新增问题**", ""]
        new_items = comparison.get("new_findings") or []
        if not new_items:
            lines += [NO_NEW_FINDINGS, ""]
        for item_number, item in enumerate(new_items, start=1):
            lines.append(_new_item_heading(item_number, item))
            lines.append(f"   - 新稿证据：{_quote(item.get('evidence_quote'))}")
        if new_items:
            lines.append("")
        lines += [f"免责声明：{_disclaimer(check)}", ""]
    return lines


def _docx_bold(document, text: str) -> None:
    paragraph = document.add_paragraph()
    run = paragraph.add_run(text)
    run.bold = True


def render_docx_section(document, checks: list[dict], index: str) -> None:
    """在 DOCX 文档末尾追加章节（沿用现有标题与列表样式）。"""
    document.add_heading(f"{index}、{SECTION_TITLE}", level=2)
    document.add_paragraph(SECTION_INTRO)
    for number, check in enumerate(checks, start=1):
        document.add_heading(f"{number}. 修订稿：{_filename(check)}", level=3)
        for line in _info_lines(check):
            document.add_paragraph(line)
        comparison = _comparison(check)
        disposition_list = _disposition_list(check)
        disposition_index = _disposition_index(check)
        show_disposition = bool(disposition_list)
        _docx_bold(document, "原问题逐项比对")
        old_items = comparison.get("old_findings") or []
        if not old_items:
            document.add_paragraph(NO_OLD_FINDINGS)
        for item_number, item in enumerate(old_items, start=1):
            _docx_bold(document, _old_item_heading(item_number, item))
            original = item.get("original") or {}
            disposition = disposition_index.get(
                str(original.get("finding_id") or "")
            )
            for detail in _old_item_details(
                item,
                disposition=disposition,
                show_disposition=show_disposition,
            ):
                document.add_paragraph(detail, style="List Bullet")
        _docx_bold(document, "新增问题")
        new_items = comparison.get("new_findings") or []
        if not new_items:
            document.add_paragraph(NO_NEW_FINDINGS)
        for item_number, item in enumerate(new_items, start=1):
            _docx_bold(document, _new_item_heading(item_number, item))
            document.add_paragraph(
                f"新稿证据：{_quote(item.get('evidence_quote'))}",
                style="List Bullet",
            )
        document.add_paragraph(f"免责声明：{_disclaimer(check)}")


def _pdf_heading(pdf, text: str, *, size: int = 12) -> None:
    pdf.ln(2)
    pdf.set_font("cjk", size=size)
    pdf.multi_cell(0, 7, text, new_x="LMARGIN", new_y="NEXT")


def _pdf_text(pdf, text: str, *, size: int = 9, height: float = 6) -> None:
    pdf.set_font("cjk", size=size)
    pdf.multi_cell(0, height, text, new_x="LMARGIN", new_y="NEXT")


def render_pdf_section(pdf, checks: list[dict], index: str) -> None:
    """在 PDF 正文末尾追加章节（沿用 cjk 字体与 multi_cell 自动分页）。"""
    _pdf_heading(pdf, f"{index}、{SECTION_TITLE}")
    _pdf_text(pdf, SECTION_INTRO)
    for number, check in enumerate(checks, start=1):
        _pdf_heading(pdf, f"{number}. 修订稿：{_filename(check)}", size=10)
        for line in _info_lines(check):
            _pdf_text(pdf, line)
        comparison = _comparison(check)
        disposition_list = _disposition_list(check)
        disposition_index = _disposition_index(check)
        show_disposition = bool(disposition_list)
        _pdf_text(pdf, "原问题逐项比对", size=9)
        old_items = comparison.get("old_findings") or []
        if not old_items:
            _pdf_text(pdf, NO_OLD_FINDINGS)
        for item_number, item in enumerate(old_items, start=1):
            _pdf_text(pdf, _old_item_heading(item_number, item))
            original = item.get("original") or {}
            disposition = disposition_index.get(
                str(original.get("finding_id") or "")
            )
            for detail in _old_item_details(
                item,
                disposition=disposition,
                show_disposition=show_disposition,
            ):
                _pdf_text(pdf, f"· {detail}", size=9)
        _pdf_text(pdf, "新增问题", size=9)
        new_items = comparison.get("new_findings") or []
        if not new_items:
            _pdf_text(pdf, NO_NEW_FINDINGS)
        for item_number, item in enumerate(new_items, start=1):
            _pdf_text(pdf, _new_item_heading(item_number, item))
            _pdf_text(pdf, f"· 新稿证据：{_quote(item.get('evidence_quote'))}", size=9)
        _pdf_text(pdf, f"免责声明：{_disclaimer(check)}", size=8)
        pdf.ln(1)
