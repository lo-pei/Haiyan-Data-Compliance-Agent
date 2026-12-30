"""审查报告生成：Markdown、DOCX 与 PDF，内置三套模板。

- standard：完整明细，含原文引用与复核状态；
- executive：管理层摘要，只保留结论、高风险清单与整改建议；
- audit：监管举证，逐条附法条、原文、复核人与意见，并标注追溯信息。

抬头、标题与保密声明由 `IDCA_REPORT_*` 配置注入，未配置时用内置默认值。
Word 导出支持经典 / 公文 / 商务三套版式（`WORD_LAYOUTS`），由租户配置切换，默认经典。
"""

from dataclasses import dataclass
from datetime import datetime
from io import BytesIO

from idca.domains.reviews.citations import (
    NO_SNAPSHOT_NOTE,
    SNAPSHOT_CAPTURED,
    citation_article_text,
    citation_basis,
    citation_compact_line,
    citation_meta,
    citation_missing_reason,
    citation_snapshot_status,
    has_citation_snapshot,
)
from idca.domains.reviews.revision_report import (
    next_section_index,
    render_docx_section,
    render_markdown_section,
    render_pdf_section,
)
from idca.knowledge.profile import is_coverage_gap
from idca.platform.models import Review

SEVERITY_LABEL = {"high": "高", "medium": "中", "low": "低"}
STATUS_LABEL = {"pending": "待复核", "accepted": "已采纳", "rejected": "已驳回"}
SOURCE_LABEL = {"rule": "规则", "llm": "语义", "both": "规则+语义"}
SEMANTIC_LABEL = {
    "disabled": "未启用（仅规则通道）",
    "ok": "已启用",
    "failed": "调用失败，已降级为仅规则通道",
}
REM_STATUS_LABEL = {
    "open": "待处理",
    "in_progress": "处理中",
    "pending_review": "待复验",
    "verified": "已复验",
    "closed": "已关闭",
}


def _rem_due(task) -> str:
    return task.due_at.strftime("%Y-%m-%d") if task.due_at else "—"


def _rem_owner(task) -> str:
    return task.owner_email or "未指定"


def _rem_rows(tasks: list) -> list[tuple[str, str, str, str, str]]:
    """整改跟踪表：规则、严重度、状态、责任人、期限；Markdown / Word / PDF 共用。"""
    return [
        (
            f"{task.title}",
            SEVERITY_LABEL.get(task.severity, task.severity),
            REM_STATUS_LABEL.get(task.status, task.status),
            _rem_owner(task),
            _rem_due(task),
        )
        for task in tasks
    ]


def _rem_summary(tasks: list) -> str:
    """一句话汇总：总数、未关闭数与已关闭数。"""
    if not tasks:
        return "本次审查暂无由结论生成的整改任务。"
    open_count = sum(1 for item in tasks if item.status != "closed")
    closed = sum(1 for item in tasks if item.status == "closed")
    return f"共转出整改任务 {len(tasks)} 项，未关闭 {open_count} 项，已关闭 {closed} 项。"

TEMPLATES: dict[str, str] = {
    "standard": "标准报告",
    "executive": "管理层摘要",
    "audit": "监管举证报告",
}


@dataclass(frozen=True)
class ReportBranding:
    org_name: str = "IDCA 智能数据合规"
    title: str = "个人信息保护合规审查报告"
    confidential: str = "内部资料 · 请勿外传"
    # 租户级封面附加文案（CR-176）：报送对象一行与附加说明（可多行），空串不显示
    recipient: str = ""
    note: str = ""

    @property
    def footer(self) -> str:
        return f"{self.org_name} · {self.confidential}"


@dataclass(frozen=True)
class WordLayout:
    """Word 导出报告版式；字段为 `None` 表示不覆盖（经典版式全部留空，与历史导出一致）。"""

    key: str
    label: str
    description: str
    body_font: str | None = None
    body_size_pt: float | None = None
    heading_font: str | None = None
    heading_color: str | None = None
    line_spacing: float | None = None
    page_width_cm: float | None = None
    page_height_cm: float | None = None
    margin_top_cm: float | None = None
    margin_bottom_cm: float | None = None
    margin_left_cm: float | None = None
    margin_right_cm: float | None = None


WORD_LAYOUTS: dict[str, WordLayout] = {
    "classic": WordLayout(
        key="classic",
        label="经典（默认）",
        description="沿用 Word 内置正文与标题样式，与历史导出外观一致。",
    ),
    "formal": WordLayout(
        key="formal",
        label="公文版",
        description=(
            "仿宋正文、黑体标题、1.5 倍行距，"
            "A4 公文页边距（上 3.7 / 下 3.5 / 左 2.8 / 右 2.6 cm）。"
        ),
        body_font="仿宋",
        body_size_pt=16,
        heading_font="黑体",
        heading_color="000000",
        line_spacing=1.5,
        page_width_cm=21.0,
        page_height_cm=29.7,
        margin_top_cm=3.7,
        margin_bottom_cm=3.5,
        margin_left_cm=2.8,
        margin_right_cm=2.6,
    ),
    "business": WordLayout(
        key="business",
        label="商务版",
        description="微软雅黑正文、深蓝标题、A4 常规页边距，适合管理层与客户交付。",
        body_font="微软雅黑",
        body_size_pt=11,
        heading_font="微软雅黑",
        heading_color="1F3864",
        line_spacing=1.25,
        page_width_cm=21.0,
        page_height_cm=29.7,
        margin_top_cm=2.54,
        margin_bottom_cm=2.54,
        margin_left_cm=3.17,
        margin_right_cm=3.17,
    ),
}


def word_layout(key: str | None) -> WordLayout:
    """按 key 取 Word 版式；未知或缺省回落经典版式（脏数据的告警在设置服务层）。"""
    return WORD_LAYOUTS.get(key or "", WORD_LAYOUTS["classic"])


def _apply_style_font(style, name: str) -> None:
    """设置样式字体（含中文 eastAsia），并清除主题字体属性，避免主题字体优先。"""
    from docx.oxml.ns import qn

    rfonts = style.element.get_or_add_rPr().get_or_add_rFonts()
    rfonts.set(qn("w:ascii"), name)
    rfonts.set(qn("w:hAnsi"), name)
    rfonts.set(qn("w:eastAsia"), name)
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        if rfonts.get(qn(attr)) is not None:
            del rfonts.attrib[qn(attr)]


def _apply_style_color(style, hex_value: str) -> None:
    """设置样式文字颜色，并清除主题色属性，避免主题色优先。"""
    from docx.oxml.ns import qn

    color = style.element.get_or_add_rPr().get_or_add_color()
    color.set(qn("w:val"), hex_value)
    for attr in ("w:themeColor", "w:themeShade", "w:themeTint"):
        if color.get(qn(attr)) is not None:
            del color.attrib[qn(attr)]


def apply_docx_layout(document, layout: WordLayout) -> None:
    """把版式应用到文档：Normal 与标题样式的字体 / 字号 / 颜色 / 行距，以及页面尺寸与页边距。"""
    if layout is WORD_LAYOUTS["classic"]:
        return
    from docx.shared import Cm, Pt

    styles = document.styles
    normal = styles["Normal"]
    if layout.body_font:
        _apply_style_font(normal, layout.body_font)
    if layout.body_size_pt is not None:
        normal.font.size = Pt(layout.body_size_pt)
    if layout.line_spacing is not None:
        normal.paragraph_format.line_spacing = layout.line_spacing
    if layout.heading_font or layout.heading_color:
        heading_styles = [styles["Title"]] + [
            styles[f"Heading {level}"] for level in (1, 2, 3)
        ]
        for style in heading_styles:
            if layout.heading_font:
                _apply_style_font(style, layout.heading_font)
            if layout.heading_color:
                _apply_style_color(style, layout.heading_color)
    section = document.sections[0]
    page_setup = (
        ("page_width", "page_width_cm"),
        ("page_height", "page_height_cm"),
        ("top_margin", "margin_top_cm"),
        ("bottom_margin", "margin_bottom_cm"),
        ("left_margin", "margin_left_cm"),
        ("right_margin", "margin_right_cm"),
    )
    for attr, field in page_setup:
        value = getattr(layout, field)
        if value is not None:
            setattr(section, attr, Cm(value))


def branding_from_settings() -> ReportBranding:
    from idca.platform.config import get_settings

    settings = get_settings()
    return ReportBranding(
        org_name=settings.report_org_name or ReportBranding.org_name,
        title=settings.report_title or ReportBranding.title,
        confidential=settings.report_confidential or ReportBranding.confidential,
    )


def _profile_label(profile: dict) -> str:
    labels = profile.get("labels") if isinstance(profile, dict) else None
    return "、".join(labels) if labels else "未识别到特定场景"


def _profile_dict(profile) -> dict:
    return profile if isinstance(profile, dict) else {}


def _scope_label(profile) -> str:
    data = _profile_dict(profile)
    covered = "、".join(data.get("section_labels") or []) or "未识别"
    kind = "片段" if data.get("scope") == "fragment" else "全文"
    source = (
        "手动声明" if data.get("declared_scope") in ("full", "fragment") else "自动识别"
    )
    return f"{kind}（{source}；覆盖章节：{covered}）"


def _gap_note(profile) -> str:
    """缺口结论的措辞取决于文档是否被确认为完整政策。"""
    if _profile_dict(profile).get("scope") == "fragment":
        return (
            "下列章节未在文档中出现，无法区分「确实缺失」与「未包含在本片段中」，"
            "请对照完整文档确认后再决定是否整改。"
        )
    return (
        "文档已判定为完整政策，下列章节在文中确实缺失，建议补充相关内容后重新审查。"
    )


def split_findings(review: Review) -> tuple[list, list]:
    profile = review.document_profile
    gaps = [
        item for item in review.findings if is_coverage_gap(item.category, profile)
    ]
    gap_ids = {id(item) for item in gaps}
    evidence = [item for item in review.findings if id(item) not in gap_ids]
    return evidence, gaps


def summarize(review: Review) -> dict:
    findings = review.findings
    _, gaps = split_findings(review)
    return {
        "total": len(findings),
        "gaps": len(gaps),
        "evidence": len(findings) - len(gaps),
        "fragment": _profile_dict(review.document_profile).get("scope") == "fragment",
        "severity": {
            level: sum(1 for item in findings if item.severity == level)
            for level in ("high", "medium", "low")
        },
        "status": {
            state: sum(1 for item in findings if item.status == state)
            for state in ("pending", "accepted", "rejected")
        },
    }


def _meta_rows(review: Review) -> list[tuple[str, str]]:
    return [
        ("受审文档", review.document_filename),
        ("审查编号", review.id),
        ("租户", review.tenant_id),
        ("规则集版本", review.rule_set_version),
        ("语义通道", SEMANTIC_LABEL.get(review.semantic_status, review.semantic_status)),
        ("文档画像", _profile_label(review.document_profile)),
        ("文档完整性", _scope_label(review.document_profile)),
        ("生成时间", datetime.now().strftime("%Y-%m-%d %H:%M")),
    ]


def _summary_sentences(data: dict) -> list[str]:
    return [
        (
            f"共发现 {data['total']} 项：证据类风险 {data['evidence']} 项、"
            f"覆盖缺口 {data['gaps']} 项。其中高风险 {data['severity']['high']} 项、"
            f"中风险 {data['severity']['medium']} 项、低风险 {data['severity']['low']} 项。"
        ),
        (
            f"复核状态：待复核 {data['status']['pending']} 项、"
            f"已采纳 {data['status']['accepted']} 项、"
            f"已驳回 {data['status']['rejected']} 项。"
        ),
    ]


# --- 审查时法条引用快照 ---
# 报告只读 finding.citation_snapshot；旧数据无快照时回退原 law/article 并明确提示，
# 绝不回查现行 LawArticle 冒充审查时的依据。


def _old_snapshot_note() -> str:
    return (
        f"{NO_SNAPSHOT_NOTE}：以上依据来自规则记录，"
        "未与审查时法规语料比对，不代表现行法条内容。"
    )


def _markdown_citation(finding) -> list[str]:
    """Markdown 风险项内的快照块：依据行已在调用方输出，这里补版本信息与条文原文。"""
    if not has_citation_snapshot(finding):
        return [f"- {_old_snapshot_note()}"]
    lines = [f"- 审查时法条快照：{citation_basis(finding)}"]
    if citation_snapshot_status(finding) != SNAPSHOT_CAPTURED:
        lines.append(f"- {citation_missing_reason(finding)}")
        return lines
    lines.append(f"- 快照信息：{citation_meta(finding)}")
    text = citation_article_text(finding)
    if not text:
        lines.append(f"- {citation_missing_reason(finding)}")
        return lines
    lines += ["", "审查时条文原文：", ""]
    lines += [f"> {line}" if line.strip() else ">" for line in text.splitlines()]
    return lines


def _docx_citation(document, finding) -> None:
    if not has_citation_snapshot(finding):
        document.add_paragraph(_old_snapshot_note())
        return
    document.add_paragraph(f"审查时法条快照：{citation_basis(finding)}")
    if citation_snapshot_status(finding) != SNAPSHOT_CAPTURED:
        document.add_paragraph(citation_missing_reason(finding))
        return
    document.add_paragraph(f"快照信息：{citation_meta(finding)}")
    text = citation_article_text(finding)
    if text:
        document.add_paragraph(f"审查时条文原文：{text}")
    else:
        document.add_paragraph(citation_missing_reason(finding))


def _pdf_citation(pdf, finding) -> None:
    if not has_citation_snapshot(finding):
        _pdf_text(pdf, _old_snapshot_note(), size=8)
        return
    _pdf_text(pdf, f"审查时法条快照：{citation_basis(finding)}", size=8)
    if citation_snapshot_status(finding) != SNAPSHOT_CAPTURED:
        _pdf_text(pdf, citation_missing_reason(finding), size=8)
        return
    _pdf_text(pdf, f"快照信息：{citation_meta(finding)}", size=8)
    text = citation_article_text(finding)
    if text:
        _pdf_text(pdf, f"审查时条文原文：{text}", size=8)
    else:
        _pdf_text(pdf, citation_missing_reason(finding), size=8)


def build_markdown(
    review: Review,
    *,
    template: str = "standard",
    branding: ReportBranding | None = None,
    remediation_tasks: list | None = None,
    revision_checks: list | None = None,
) -> str:
    if template not in TEMPLATES:
        raise ValueError(f"未知报告模板：{template}")
    brand = branding or branding_from_settings()
    tasks = remediation_tasks or []
    checks = revision_checks or []
    if template == "executive":
        return _markdown_executive(review, brand, tasks, checks)
    if template == "audit":
        return _markdown_audit(review, brand, tasks, checks)
    return _markdown_standard(review, brand, tasks, checks)


def _markdown_remediation(tasks: list, index: str) -> list[str]:
    lines = [f"## {index}、整改跟踪", "", _rem_summary(tasks), ""]
    if tasks:
        lines += [
            "| 规则 | 严重度 | 状态 | 责任人 | 期限 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for title, severity, status, owner, due in _rem_rows(tasks):
            lines.append(f"| {title} | {severity} | {status} | {owner} | {due} |")
        lines.append("")
    return lines


def _markdown_standard(
    review: Review,
    brand: ReportBranding,
    tasks: list,
    checks: list | None = None,
) -> str:
    data = summarize(review)
    evidence, gaps = split_findings(review)
    lines = [
        f"# {brand.title}",
        "",
        f"> {brand.footer}",
        "",
        "## 一、基本信息",
        "",
        "| 项目 | 内容 |",
        "| --- | --- |",
    ]
    lines += [f"| {key} | {value} |" for key, value in _meta_rows(review)]

    lines += ["", "## 二、结论摘要", ""]
    lines += _summary_sentences(data)

    if data["fragment"]:
        lines.append("")
        lines.append(
            "本文档未覆盖全部核心章节，按片段审查处理；覆盖缺口类结论仅供参考，"
            "请结合完整政策确认。"
        )

    lines += ["", "## 三、风险明细" if not gaps else "## 三、证据类风险", ""]

    if not evidence:
        lines += ["未在文档已覆盖的章节中发现风险项。", ""]

    for index, finding in enumerate(evidence, start=1):
        lines.append(f"### {index}. {finding.rule_name}")
        lines.append("")
        lines.append(f"- 严重度：{SEVERITY_LABEL.get(finding.severity, finding.severity)}")
        lines.append(f"- 分类：{finding.category}")
        lines.append(f"- 依据：{citation_basis(finding)}")
        lines.append(f"- 规则编号：{finding.rule_id}")
        lines.append(f"- 判定来源：{SOURCE_LABEL.get(finding.source, finding.source)}")
        if finding.conflict:
            lines.append("- 通道冲突：规则与语义结论不一致，需人工判断")
        lines.append(f"- 复核状态：{STATUS_LABEL.get(finding.status, finding.status)}")
        if finding.semantic_reason:
            lines.append(f"- 语义判断：{finding.semantic_reason}")
        if finding.decision_note:
            lines.append(f"- 复核意见：{finding.decision_note}")
        lines += _markdown_citation(finding)
        quote = finding.evidences[0].quote if finding.evidences else ""
        if quote:
            lines.append("")
            lines.append("原文引用：")
            lines.append("")
            for quote_line in quote.splitlines():
                lines.append(f"> {quote_line}")
        lines.append("")
        lines.append(f"整改建议：{finding.suggestion}")
        lines.append("")

    note_index = "四"
    if gaps:
        gap_title = (
            "四、覆盖缺口（片段审查，仅供参考）"
            if data["fragment"]
            else "四、覆盖缺口（确实缺失）"
        )
        lines += [
            f"## {gap_title}",
            "",
            _gap_note(review.document_profile),
            "",
            "| # | 规则 | 严重度 | 分类 | 整改建议 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for index, finding in enumerate(gaps, start=1):
            lines.append(
                f"| {index} | {finding.rule_id} {finding.rule_name} | "
                f"{SEVERITY_LABEL.get(finding.severity, finding.severity)} | "
                f"{finding.category} | {finding.suggestion} |"
            )
        lines.append("")
        note_index = "五"

    rem_index = note_index
    lines += _markdown_remediation(tasks, rem_index)
    if checks:
        revision_index = next_section_index(rem_index)
        lines += render_markdown_section(checks, revision_index)
        note_index = next_section_index(revision_index)
    else:
        note_index = {"四": "五", "五": "六"}.get(note_index, "六")

    lines += [
        f"## {note_index}、说明",
        "",
        "本报告基于确定性规则集自动生成，仅覆盖规则集内的检查项，不等同于完整合规评估。",
        "未命中的条款不代表不存在风险；人工复核结论以复核状态为准。",
        "",
        f"> {brand.footer}",
        "",
    ]
    return "\n".join(lines)


def _markdown_executive(
    review: Review,
    brand: ReportBranding,
    tasks: list,
    checks: list | None = None,
) -> str:
    data = summarize(review)
    evidence, _ = split_findings(review)
    high = [item for item in evidence if item.severity == "high"]
    lines = [
        f"# {brand.title}（管理层摘要）",
        "",
        f"> {brand.footer}",
        "",
        "## 一、审查对象",
        "",
        "| 项目 | 内容 |",
        "| --- | --- |",
    ]
    for key, value in _meta_rows(review):
        if key in ("租户", "文档画像"):
            continue
        lines.append(f"| {key} | {value} |")

    lines += ["", "## 二、结论摘要", ""]
    lines += _summary_sentences(data)
    if data["fragment"]:
        lines.append("")
        lines.append("文档按片段审查处理，覆盖缺口结论仅供参考。")

    lines += ["", "## 三、高风险清单", ""]
    if high:
        lines += [
            "| # | 规则 | 分类 | 依据 | 复核状态 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for index, finding in enumerate(high, start=1):
            lines.append(
                f"| {index} | {finding.rule_id} {finding.rule_name} | {finding.category} | "
                f"{citation_basis(finding)} | "
                f"{STATUS_LABEL.get(finding.status, finding.status)} |"
            )
    else:
        lines.append("本次审查没有高风险结论。")

    if high:
        # 管理层摘要同样保留审查时法条快照：逐条紧凑展示，旧数据明确提示未保存
        lines += ["", "**审查时法条快照**", ""]
        lines += [f"- {citation_compact_line(finding)}" for finding in high]

    lines += ["", "## 四、优先整改建议", ""]
    if high:
        for finding in high:
            lines.append(f"- {finding.rule_name}：{finding.suggestion}")
    else:
        lines.append("无需优先整改的高风险项，按常规节奏处理中低风险即可。")

    lines += _markdown_remediation(tasks, "五")
    if checks:
        lines += render_markdown_section(checks, "六")
        note_index = "七"
    else:
        lines += [""]
        note_index = "六"
    lines += [
        f"## {note_index}、说明",
        "",
        "本摘要由规则引擎自动生成，完整证据与逐条依据见标准报告或监管举证报告。",
        "",
        f"> {brand.footer}",
        "",
    ]
    return "\n".join(lines)


def _markdown_audit(
    review: Review,
    brand: ReportBranding,
    tasks: list,
    checks: list | None = None,
) -> str:
    data = summarize(review)
    evidence, gaps = split_findings(review)
    lines = [
        f"# {brand.title}（监管举证）",
        "",
        f"> {brand.confidential}",
        "",
        "## 一、审查基本信息",
        "",
        "| 项目 | 内容 |",
        "| --- | --- |",
    ]
    lines += [f"| {key} | {value} |" for key, value in _meta_rows(review)]

    lines += ["", "## 二、结论摘要", ""]
    lines += _summary_sentences(data)

    lines += ["", "## 三、逐条证据", ""]
    if not evidence:
        lines.append("未在文档已覆盖的章节中发现风险项。")
    for index, finding in enumerate(evidence, start=1):
        lines += [
            f"### 证据 {index}：{finding.rule_name}",
            "",
            f"- 规则编号：{finding.rule_id}",
            f"- 严重度：{SEVERITY_LABEL.get(finding.severity, finding.severity)}",
            f"- 分类：{finding.category}",
            f"- 法条依据：{citation_basis(finding)}",
            f"- 判定来源：{SOURCE_LABEL.get(finding.source, finding.source)}",
            f"- 复核状态：{STATUS_LABEL.get(finding.status, finding.status)}",
        ]
        if finding.decision_note:
            lines.append(f"- 复核意见：{finding.decision_note}")
        if finding.decided_by:
            lines.append(f"- 复核人：{finding.decided_by}")
        if finding.conflict:
            lines.append("- 通道冲突：规则与语义结论不一致，已交人工判断")
        lines += _markdown_citation(finding)
        quote = finding.evidences[0].quote if finding.evidences else ""
        if quote:
            lines += ["", "原文引用：", ""]
            for quote_line in quote.splitlines():
                lines.append(f"> {quote_line}")
        lines += ["", f"整改建议：{finding.suggestion}", ""]

    if gaps:
        gap_title = "四、覆盖缺口（确实缺失）"
        if data["fragment"]:
            gap_title = "四、覆盖缺口（片段审查，仅供参考）"
        lines += [
            f"## {gap_title}",
            "",
            _gap_note(review.document_profile),
            "",
            "| # | 规则 | 严重度 | 分类 | 整改建议 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for index, finding in enumerate(gaps, start=1):
            lines.append(
                f"| {index} | {finding.rule_id} {finding.rule_name} | "
                f"{SEVERITY_LABEL.get(finding.severity, finding.severity)} | "
                f"{finding.category} | {finding.suggestion} |"
            )
        lines.append("")

    rem_index = "五" if gaps else "四"
    lines += _markdown_remediation(tasks, rem_index)
    if checks:
        revision_index = next_section_index(rem_index)
        lines += render_markdown_section(checks, revision_index)
        trace_index = next_section_index(revision_index)
    else:
        trace_index = "六" if gaps else "五"
    lines += [
        f"## {trace_index}、追溯与声明",
        "",
        f"- 审查编号：{review.id}",
        f"- 规则集版本：{review.rule_set_version}",
        f"- 报告生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "- 生成方式：确定性规则引擎自动生成，逐条结论可回溯至审查记录与原文偏移。",
        "- 声明：未命中的条款不代表不存在风险，本报告不等同于完整合规评估。",
        "",
        f"> {brand.footer}",
        "",
    ]
    return "\n".join(lines)


def build_docx(
    review: Review,
    *,
    template: str = "standard",
    branding: ReportBranding | None = None,
    layout: str = "classic",
    remediation_tasks: list | None = None,
    revision_checks: list | None = None,
) -> bytes:
    if template not in TEMPLATES:
        raise ValueError(f"未知报告模板：{template}")
    brand = branding or branding_from_settings()
    style = word_layout(layout)
    tasks = remediation_tasks or []
    checks = revision_checks or []
    if template == "executive":
        return _docx_executive(review, brand, style, tasks, checks)
    if template == "audit":
        return _docx_audit(review, brand, style, tasks, checks)
    return _docx_standard(review, brand, style, tasks, checks)


def add_docx_page_footer(paragraph, brand: ReportBranding) -> None:
    """页脚：机构名 · 保密声明 · 第 N 页（PAGE 域，由 Word 打开或打印时计算）。"""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    head = paragraph.add_run(f"{brand.footer} · 第 ")
    head.font.size = Pt(8)
    field = paragraph.add_run()
    field.font.size = Pt(8)
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    for node in (begin, instr, end):
        field._r.append(node)
    tail = paragraph.add_run(" 页")
    tail.font.size = Pt(8)


def add_docx_cover(
    document,
    brand: ReportBranding,
    *,
    title: str,
    subtitle: str,
    meta_lines: list[str],
) -> None:
    """封面：机构名、报告标题、副标题、元信息、报送对象、日期、附加说明与保密声明，调用方随后插分页符。"""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    def centered(text: str, size: int, *, bold: bool = False, space_after: int = 0) -> None:
        paragraph = document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(text)
        run.font.size = Pt(size)
        run.bold = bold
        paragraph.paragraph_format.space_after = Pt(space_after)

    for _ in range(5):
        document.add_paragraph()
    centered(brand.org_name, 16, bold=True, space_after=18)
    centered(title, 26, bold=True, space_after=12)
    centered(subtitle, 16, space_after=36)
    for line in meta_lines:
        centered(line, 11, space_after=8)
    if brand.recipient:
        centered(brand.recipient, 11, space_after=8)
    # 有附加说明时日期后不留大段空白，说明单独占一段
    centered(
        datetime.now().strftime("%Y-%m-%d"), 11, space_after=12 if brand.note else 60
    )
    if brand.note:
        centered(brand.note, 10, space_after=24)
    centered(brand.confidential, 10)


def _docx_document(brand: ReportBranding, layout: WordLayout | None = None):
    """新建文档并配好抬头与版式：首页（封面）不继承页眉页脚，其余页带页眉与页码页脚。"""
    from docx import Document as DocxDocument

    document = DocxDocument()
    apply_docx_layout(document, layout or WORD_LAYOUTS["classic"])
    section = document.sections[0]
    section.different_first_page_header_footer = True
    section.header.paragraphs[0].text = brand.footer
    add_docx_page_footer(section.footer.paragraphs[0], brand)
    return document


def _docx_footer(document, brand: ReportBranding) -> None:
    document.add_paragraph(brand.footer)


def _docx_remediation(document, tasks: list, index: str) -> None:
    document.add_heading(f"{index}、整改跟踪", level=2)
    document.add_paragraph(_rem_summary(tasks))
    if not tasks:
        return
    table = document.add_table(rows=1, cols=5)
    for cell, text in zip(
        table.rows[0].cells,
        ("规则", "严重度", "状态", "责任人", "期限"),
        strict=False,
    ):
        cell.text = text
    for title, severity, status, owner, due in _rem_rows(tasks):
        row = table.add_row().cells
        row[0].text = title
        row[1].text = severity
        row[2].text = status
        row[3].text = owner
        row[4].text = due


def _docx_standard(
    review: Review,
    brand: ReportBranding,
    layout: WordLayout | None = None,
    tasks: list | None = None,
    checks: list | None = None,
) -> bytes:
    data = summarize(review)
    evidence, gaps = split_findings(review)
    document = _docx_document(brand, layout)
    add_docx_cover(
        document,
        brand,
        title=brand.title,
        subtitle=review.document_filename,
        meta_lines=[f"审查编号：{review.id}", f"规则集版本：{review.rule_set_version}"],
    )
    document.add_page_break()
    document.add_heading(brand.title, level=1)

    document.add_heading("一、基本信息", level=2)
    table = document.add_table(rows=0, cols=2)
    for key, value in _meta_rows(review):
        row = table.add_row().cells
        row[0].text = key
        row[1].text = value

    document.add_heading("二、结论摘要", level=2)
    for sentence in _summary_sentences(data):
        document.add_paragraph(sentence)
    if data["fragment"]:
        document.add_paragraph(
            "本文档未覆盖全部核心章节，按片段审查处理；覆盖缺口类结论仅供参考，"
            "请结合完整政策确认。"
        )

    document.add_heading("三、风险明细" if not gaps else "三、证据类风险", level=2)
    for index, finding in enumerate(evidence, start=1):
        document.add_heading(f"{index}. {finding.rule_name}", level=3)
        document.add_paragraph(
            f"严重度：{SEVERITY_LABEL.get(finding.severity, finding.severity)}　"
            f"分类：{finding.category}　"
            f"判定来源：{SOURCE_LABEL.get(finding.source, finding.source)}　"
            f"状态：{STATUS_LABEL.get(finding.status, finding.status)}"
        )
        document.add_paragraph(f"依据：{citation_basis(finding)}（{finding.rule_id}）")
        _docx_citation(document, finding)
        if finding.conflict:
            document.add_paragraph("通道冲突：规则与语义结论不一致，需人工判断。")
        if finding.semantic_reason:
            document.add_paragraph(f"语义判断：{finding.semantic_reason}")
        quote = finding.evidences[0].quote if finding.evidences else ""
        if quote:
            document.add_paragraph(quote, style="Intense Quote")
        document.add_paragraph(f"整改建议：{finding.suggestion}")
        if finding.decision_note:
            document.add_paragraph(f"复核意见：{finding.decision_note}")

    if gaps:
        gap_title = (
            "四、覆盖缺口（片段审查，仅供参考）"
            if data["fragment"]
            else "四、覆盖缺口（确实缺失）"
        )
        document.add_heading(gap_title, level=2)
        document.add_paragraph(_gap_note(review.document_profile))
        for finding in gaps:
            document.add_paragraph(
                f"{finding.rule_id} {finding.rule_name}：{finding.suggestion}",
                style="List Bullet",
            )

    rem_index = "五" if gaps else "四"
    _docx_remediation(document, tasks or [], rem_index)
    if checks:
        revision_index = next_section_index(rem_index)
        render_docx_section(document, checks, revision_index)
        note_index = next_section_index(revision_index)
    else:
        note_index = "六" if gaps else "五"

    document.add_heading(f"{note_index}、说明", level=2)
    document.add_paragraph(
        "本报告基于确定性规则集自动生成，仅覆盖规则集内的检查项，不等同于完整合规评估。"
        "未命中的条款不代表不存在风险；人工复核结论以复核状态为准。"
    )
    _docx_footer(document, brand)

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _docx_executive(
    review: Review,
    brand: ReportBranding,
    layout: WordLayout | None = None,
    tasks: list | None = None,
    checks: list | None = None,
) -> bytes:
    data = summarize(review)
    evidence, _ = split_findings(review)
    high = [item for item in evidence if item.severity == "high"]
    document = _docx_document(brand, layout)
    add_docx_cover(
        document,
        brand,
        title=f"{brand.title}（管理层摘要）",
        subtitle=review.document_filename,
        meta_lines=[f"审查编号：{review.id}", f"规则集版本：{review.rule_set_version}"],
    )
    document.add_page_break()
    document.add_heading(f"{brand.title}（管理层摘要）", level=1)
    document.add_heading("一、审查对象", level=2)
    table = document.add_table(rows=0, cols=2)
    for key, value in _meta_rows(review):
        if key in ("租户", "文档画像"):
            continue
        row = table.add_row().cells
        row[0].text = key
        row[1].text = value

    document.add_heading("二、结论摘要", level=2)
    for sentence in _summary_sentences(data):
        document.add_paragraph(sentence)

    document.add_heading("三、高风险清单", level=2)
    if high:
        for finding in high:
            document.add_paragraph(
                f"{finding.rule_id} {finding.rule_name}（{finding.category}）："
                f"{citation_basis(finding)}，"
                f"{STATUS_LABEL.get(finding.status, finding.status)}",
                style="List Bullet",
            )
    else:
        document.add_paragraph("本次审查没有高风险结论。")

    if high:
        document.add_paragraph("审查时法条快照：")
        for finding in high:
            document.add_paragraph(citation_compact_line(finding), style="List Bullet")

    document.add_heading("四、优先整改建议", level=2)
    for finding in high:
        document.add_paragraph(f"{finding.rule_name}：{finding.suggestion}", style="List Bullet")
    if not high:
        document.add_paragraph("无需优先整改的高风险项。")

    _docx_remediation(document, tasks or [], "五")
    if checks:
        render_docx_section(document, checks, "六")
        note_index = "七"
    else:
        note_index = "六"

    document.add_heading(f"{note_index}、说明", level=2)
    document.add_paragraph("本摘要由规则引擎自动生成，完整证据见标准报告或监管举证报告。")
    _docx_footer(document, brand)

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _docx_audit(
    review: Review,
    brand: ReportBranding,
    layout: WordLayout | None = None,
    tasks: list | None = None,
    checks: list | None = None,
) -> bytes:
    data = summarize(review)
    evidence, gaps = split_findings(review)
    document = _docx_document(brand, layout)
    add_docx_cover(
        document,
        brand,
        title=f"{brand.title}（监管举证）",
        subtitle=review.document_filename,
        meta_lines=[f"审查编号：{review.id}", f"规则集版本：{review.rule_set_version}"],
    )
    document.add_page_break()
    document.add_heading(f"{brand.title}（监管举证）", level=1)
    document.add_paragraph(brand.confidential)

    document.add_heading("一、审查基本信息", level=2)
    table = document.add_table(rows=0, cols=2)
    for key, value in _meta_rows(review):
        row = table.add_row().cells
        row[0].text = key
        row[1].text = value

    document.add_heading("二、结论摘要", level=2)
    for sentence in _summary_sentences(data):
        document.add_paragraph(sentence)

    document.add_heading("三、逐条证据", level=2)
    for index, finding in enumerate(evidence, start=1):
        document.add_heading(f"证据 {index}：{finding.rule_name}", level=3)
        document.add_paragraph(
            f"规则编号：{finding.rule_id}　"
            f"严重度：{SEVERITY_LABEL.get(finding.severity, finding.severity)}　"
            f"分类：{finding.category}"
        )
        document.add_paragraph(f"法条依据：{citation_basis(finding)}")
        _docx_citation(document, finding)
        document.add_paragraph(
            f"判定来源：{SOURCE_LABEL.get(finding.source, finding.source)}　"
            f"复核状态：{STATUS_LABEL.get(finding.status, finding.status)}"
        )
        if finding.decided_by:
            document.add_paragraph(f"复核人：{finding.decided_by}")
        if finding.decision_note:
            document.add_paragraph(f"复核意见：{finding.decision_note}")
        if finding.conflict:
            document.add_paragraph("通道冲突：规则与语义结论不一致，已交人工判断。")
        quote = finding.evidences[0].quote if finding.evidences else ""
        if quote:
            document.add_paragraph(quote, style="Intense Quote")
        document.add_paragraph(f"整改建议：{finding.suggestion}")

    if gaps:
        document.add_heading("四、覆盖缺口", level=2)
        document.add_paragraph(_gap_note(review.document_profile))
        for finding in gaps:
            document.add_paragraph(
                f"{finding.rule_id} {finding.rule_name}：{finding.suggestion}",
                style="List Bullet",
            )

    rem_index = "五" if gaps else "四"
    _docx_remediation(document, tasks or [], rem_index)
    if checks:
        revision_index = next_section_index(rem_index)
        render_docx_section(document, checks, revision_index)
        trace_index = next_section_index(revision_index)
    else:
        trace_index = "六" if gaps else "五"

    document.add_heading(f"{trace_index}、追溯与声明", level=2)
    document.add_paragraph(
        f"审查编号：{review.id}；规则集版本：{review.rule_set_version}；"
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}。"
    )
    document.add_paragraph(
        "本报告由确定性规则引擎自动生成，逐条结论可回溯至审查记录与原文偏移；"
        "未命中的条款不代表不存在风险。"
    )
    _docx_footer(document, brand)

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def build_pdf(
    review: Review,
    *,
    template: str = "standard",
    branding: ReportBranding | None = None,
    remediation_tasks: list | None = None,
    revision_checks: list | None = None,
) -> bytes:
    if template not in TEMPLATES:
        raise ValueError(f"未知报告模板：{template}")
    brand = branding or branding_from_settings()
    tasks = remediation_tasks or []
    checks = revision_checks or []
    if template == "executive":
        return _pdf_executive(review, brand, tasks, checks)
    if template == "audit":
        return _pdf_audit(review, brand, tasks, checks)
    return _pdf_standard(review, brand, tasks, checks)


def _pdf_new(review: Review, brand: ReportBranding, *, title: str | None = None):
    """封面 + 正文开始：封面不写页脚，正文页页脚带抬头与页码。"""
    from idca.platform.pdf import add_pdf_cover, make_pdf

    pdf = make_pdf(brand.footer, cover=True)
    add_pdf_cover(
        pdf,
        org_name=brand.org_name,
        title=title or brand.title,
        subtitle=review.document_filename,
        meta_lines=[f"审查编号：{review.id}", f"规则集版本：{review.rule_set_version}"],
        confidential=brand.confidential,
        recipient=brand.recipient,
        note=brand.note,
    )
    pdf.add_page()
    return pdf


def _pdf_heading(pdf, text: str, *, size: int = 12) -> None:
    pdf.ln(2)
    pdf.set_font("cjk", size=size)
    pdf.multi_cell(0, 7, text, new_x="LMARGIN", new_y="NEXT")


def _pdf_text(pdf, text: str, *, size: int = 9, height: float = 6) -> None:
    pdf.set_font("cjk", size=size)
    pdf.multi_cell(0, height, text, new_x="LMARGIN", new_y="NEXT")


def _pdf_kv_table(pdf, rows: list[tuple[str, str]]) -> None:
    pdf.set_font("cjk", size=9)
    with pdf.table(col_widths=(1, 3), first_row_as_headings=False) as table:
        for key, value in rows:
            row = table.row()
            row.cell(key)
            row.cell(value)
    pdf.ln(2)


def _pdf_quote(pdf, quote: str) -> None:
    pdf.set_font("cjk", size=9)
    pdf.set_text_color(90, 90, 90)
    pdf.multi_cell(0, 6, f"原文引用：{quote}", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(20, 20, 20)


def _pdf_gap_section(pdf, review: Review, data: dict, gaps: list) -> str:
    """覆盖缺口小节（表格），返回紧随其后的章节序号。"""
    gap_title = (
        "四、覆盖缺口（片段审查，仅供参考）"
        if data["fragment"]
        else "四、覆盖缺口（确实缺失）"
    )
    _pdf_heading(pdf, gap_title)
    _pdf_text(pdf, _gap_note(review.document_profile))
    pdf.set_font("cjk", size=8)
    with pdf.table(col_widths=(1, 5, 1, 2, 5), first_row_as_headings=False) as table:
        header = table.row()
        for cell in ("#", "规则", "严重度", "分类", "整改建议"):
            header.cell(cell)
        for index, finding in enumerate(gaps, start=1):
            row = table.row()
            row.cell(str(index))
            row.cell(f"{finding.rule_id} {finding.rule_name}")
            row.cell(SEVERITY_LABEL.get(finding.severity, finding.severity))
            row.cell(finding.category)
            row.cell(finding.suggestion)
    pdf.ln(2)
    return "五"


def _pdf_remediation(pdf, tasks: list, index: str) -> None:
    _pdf_heading(pdf, f"{index}、整改跟踪")
    _pdf_text(pdf, _rem_summary(tasks))
    if not tasks:
        return
    pdf.set_font("cjk", size=8)
    with pdf.table(col_widths=(4, 1, 2, 2, 2), first_row_as_headings=False) as table:
        header = table.row()
        for cell in ("规则", "严重度", "状态", "责任人", "期限"):
            header.cell(cell)
        for row_data in _rem_rows(tasks):
            row = table.row()
            for cell in row_data:
                row.cell(cell)
    pdf.ln(2)


def _pdf_standard(
    review: Review,
    brand: ReportBranding,
    tasks: list,
    checks: list | None = None,
) -> bytes:
    data = summarize(review)
    evidence, gaps = split_findings(review)
    pdf = _pdf_new(review, brand)

    _pdf_heading(pdf, brand.title, size=16)

    _pdf_heading(pdf, "一、基本信息")
    _pdf_kv_table(pdf, _meta_rows(review))

    _pdf_heading(pdf, "二、结论摘要")
    for sentence in _summary_sentences(data):
        _pdf_text(pdf, sentence)
    if data["fragment"]:
        _pdf_text(
            pdf,
            "本文档未覆盖全部核心章节，按片段审查处理；覆盖缺口类结论仅供参考，"
            "请结合完整政策确认。",
        )

    _pdf_heading(pdf, "三、风险明细" if not gaps else "三、证据类风险")
    if not evidence:
        _pdf_text(pdf, "未在文档已覆盖的章节中发现风险项。")
    for index, finding in enumerate(evidence, start=1):
        _pdf_heading(pdf, f"{index}. {finding.rule_name}", size=10)
        _pdf_text(
            pdf,
            f"严重度：{SEVERITY_LABEL.get(finding.severity, finding.severity)}　"
            f"分类：{finding.category}　"
            f"判定来源：{SOURCE_LABEL.get(finding.source, finding.source)}　"
            f"复核状态：{STATUS_LABEL.get(finding.status, finding.status)}",
        )
        _pdf_text(pdf, f"依据：{citation_basis(finding)}（{finding.rule_id}）")
        _pdf_citation(pdf, finding)
        if finding.conflict:
            _pdf_text(pdf, "通道冲突：规则与语义结论不一致，需人工判断。")
        if finding.semantic_reason:
            _pdf_text(pdf, f"语义判断：{finding.semantic_reason}")
        quote = finding.evidences[0].quote if finding.evidences else ""
        if quote:
            _pdf_quote(pdf, quote)
        _pdf_text(pdf, f"整改建议：{finding.suggestion}")
        if finding.decision_note:
            _pdf_text(pdf, f"复核意见：{finding.decision_note}")

    note_index = "四"
    if gaps:
        note_index = _pdf_gap_section(pdf, review, data, gaps)

    _pdf_remediation(pdf, tasks, note_index)
    if checks:
        revision_index = next_section_index(note_index)
        render_pdf_section(pdf, checks, revision_index)
        note_index = next_section_index(revision_index)
    else:
        note_index = {"四": "五", "五": "六"}.get(note_index, "六")

    _pdf_heading(pdf, f"{note_index}、说明")
    _pdf_text(
        pdf,
        "本报告基于确定性规则集自动生成，仅覆盖规则集内的检查项，不等同于完整合规评估。",
    )
    _pdf_text(pdf, "未命中的条款不代表不存在风险；人工复核结论以复核状态为准。")
    _pdf_text(pdf, brand.footer)

    return bytes(pdf.output())


def _pdf_executive(
    review: Review,
    brand: ReportBranding,
    tasks: list,
    checks: list | None = None,
) -> bytes:
    data = summarize(review)
    evidence, _ = split_findings(review)
    high = [item for item in evidence if item.severity == "high"]
    title = f"{brand.title}（管理层摘要）"
    pdf = _pdf_new(review, brand, title=title)

    _pdf_heading(pdf, title, size=16)

    _pdf_heading(pdf, "一、审查对象")
    _pdf_kv_table(
        pdf,
        [
            (key, value)
            for key, value in _meta_rows(review)
            if key not in ("租户", "文档画像")
        ],
    )

    _pdf_heading(pdf, "二、结论摘要")
    for sentence in _summary_sentences(data):
        _pdf_text(pdf, sentence)
    if data["fragment"]:
        _pdf_text(pdf, "文档按片段审查处理，覆盖缺口结论仅供参考。")

    _pdf_heading(pdf, "三、高风险清单")
    if high:
        pdf.set_font("cjk", size=8)
        with pdf.table(
            col_widths=(1, 5, 2, 3, 2), first_row_as_headings=False
        ) as table:
            header = table.row()
            for cell in ("#", "规则", "分类", "依据", "复核状态"):
                header.cell(cell)
            for index, finding in enumerate(high, start=1):
                row = table.row()
                row.cell(str(index))
                row.cell(f"{finding.rule_id} {finding.rule_name}")
                row.cell(finding.category)
                row.cell(citation_basis(finding))
                row.cell(STATUS_LABEL.get(finding.status, finding.status))
        pdf.ln(2)
    else:
        _pdf_text(pdf, "本次审查没有高风险结论。")

    if high:
        _pdf_text(pdf, "审查时法条快照：", size=8)
        for finding in high:
            _pdf_text(pdf, f"· {citation_compact_line(finding)}", size=8)

    _pdf_heading(pdf, "四、优先整改建议")
    if high:
        for finding in high:
            _pdf_text(pdf, f"· {finding.rule_name}：{finding.suggestion}")
    else:
        _pdf_text(pdf, "无需优先整改的高风险项，按常规节奏处理中低风险即可。")

    _pdf_remediation(pdf, tasks, "五")
    if checks:
        render_pdf_section(pdf, checks, "六")
        note_index = "七"
    else:
        note_index = "六"

    _pdf_heading(pdf, f"{note_index}、说明")
    _pdf_text(pdf, "本摘要由规则引擎自动生成，完整证据与逐条依据见标准报告或监管举证报告。")
    _pdf_text(pdf, brand.footer)

    return bytes(pdf.output())


def _pdf_audit(
    review: Review,
    brand: ReportBranding,
    tasks: list,
    checks: list | None = None,
) -> bytes:
    data = summarize(review)
    evidence, gaps = split_findings(review)
    title = f"{brand.title}（监管举证）"
    pdf = _pdf_new(review, brand, title=title)

    _pdf_heading(pdf, title, size=16)
    _pdf_text(pdf, brand.confidential)

    _pdf_heading(pdf, "一、审查基本信息")
    _pdf_kv_table(pdf, _meta_rows(review))

    _pdf_heading(pdf, "二、结论摘要")
    for sentence in _summary_sentences(data):
        _pdf_text(pdf, sentence)

    _pdf_heading(pdf, "三、逐条证据")
    if not evidence:
        _pdf_text(pdf, "未在文档已覆盖的章节中发现风险项。")
    for index, finding in enumerate(evidence, start=1):
        _pdf_heading(pdf, f"证据 {index}：{finding.rule_name}", size=10)
        _pdf_text(
            pdf,
            f"规则编号：{finding.rule_id}　"
            f"严重度：{SEVERITY_LABEL.get(finding.severity, finding.severity)}　"
            f"分类：{finding.category}",
        )
        _pdf_text(pdf, f"法条依据：{citation_basis(finding)}")
        _pdf_citation(pdf, finding)
        _pdf_text(
            pdf,
            f"判定来源：{SOURCE_LABEL.get(finding.source, finding.source)}　"
            f"复核状态：{STATUS_LABEL.get(finding.status, finding.status)}",
        )
        if finding.decided_by:
            _pdf_text(pdf, f"复核人：{finding.decided_by}")
        if finding.decision_note:
            _pdf_text(pdf, f"复核意见：{finding.decision_note}")
        if finding.conflict:
            _pdf_text(pdf, "通道冲突：规则与语义结论不一致，已交人工判断。")
        quote = finding.evidences[0].quote if finding.evidences else ""
        if quote:
            _pdf_quote(pdf, quote)
        _pdf_text(pdf, f"整改建议：{finding.suggestion}")

    if gaps:
        _pdf_gap_section(pdf, review, data, gaps)

    rem_index = "五" if gaps else "四"
    _pdf_remediation(pdf, tasks, rem_index)
    if checks:
        revision_index = next_section_index(rem_index)
        render_pdf_section(pdf, checks, revision_index)
        trace_index = next_section_index(revision_index)
    else:
        trace_index = "六" if gaps else "五"

    _pdf_heading(pdf, f"{trace_index}、追溯与声明")
    _pdf_text(
        pdf,
        f"审查编号：{review.id}；规则集版本：{review.rule_set_version}；"
        f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}。",
    )
    _pdf_text(
        pdf,
        "本报告由确定性规则引擎自动生成，逐条结论可回溯至审查记录与原文偏移；"
        "未命中的条款不代表不存在风险。",
    )
    _pdf_text(pdf, brand.footer)

    return bytes(pdf.output())
