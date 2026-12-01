"""审查报告生成：Markdown 与 DOCX。"""

from datetime import datetime
from io import BytesIO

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


def build_markdown(review: Review) -> str:
    data = summarize(review)
    evidence, gaps = split_findings(review)
    lines = [
        "# 个人信息保护合规审查报告",
        "",
        "## 一、基本信息",
        "",
        "| 项目 | 内容 |",
        "| --- | --- |",
        f"| 受审文档 | {review.document_filename} |",
        f"| 审查编号 | {review.id} |",
        f"| 规则集版本 | {review.rule_set_version} |",
        f"| 语义通道 | {SEMANTIC_LABEL.get(review.semantic_status, review.semantic_status)} |",
        f"| 文档画像 | {_profile_label(review.document_profile)} |",
        f"| 文档完整性 | {_scope_label(review.document_profile)} |",
        f"| 生成时间 | {datetime.now().strftime('%Y-%m-%d %H:%M')} |",
        "",
        "## 二、结论摘要",
        "",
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
        lines.append(f"- 依据：{finding.law} {finding.article}")
        lines.append(f"- 规则编号：{finding.rule_id}")
        lines.append(f"- 判定来源：{SOURCE_LABEL.get(finding.source, finding.source)}")
        if finding.conflict:
            lines.append("- 通道冲突：规则与语义结论不一致，需人工判断")
        lines.append(f"- 复核状态：{STATUS_LABEL.get(finding.status, finding.status)}")
        if finding.semantic_reason:
            lines.append(f"- 语义判断：{finding.semantic_reason}")
        if finding.decision_note:
            lines.append(f"- 复核意见：{finding.decision_note}")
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
    else:
        note_index = "四"

    lines += [
        f"## {note_index}、说明",
        "",
        "本报告基于确定性规则集自动生成，仅覆盖规则集内的检查项，不等同于完整合规评估。",
        "未命中的条款不代表不存在风险；语义判定尚未接入，人工复核结论以复核状态为准。",
        "",
    ]
    return "\n".join(lines)


def build_docx(review: Review) -> bytes:
    from docx import Document as DocxDocument

    data = summarize(review)
    evidence, gaps = split_findings(review)
    document = DocxDocument()
    document.add_heading("个人信息保护合规审查报告", level=1)

    document.add_heading("一、基本信息", level=2)
    table = document.add_table(rows=0, cols=2)
    for key, value in [
        ("受审文档", review.document_filename),
        ("审查编号", review.id),
        ("规则集版本", review.rule_set_version),
        ("语义通道", SEMANTIC_LABEL.get(review.semantic_status, review.semantic_status)),
        ("文档画像", _profile_label(review.document_profile)),
        ("文档完整性", _scope_label(review.document_profile)),
        ("生成时间", datetime.now().strftime("%Y-%m-%d %H:%M")),
    ]:
        row = table.add_row().cells
        row[0].text = key
        row[1].text = value

    document.add_heading("二、结论摘要", level=2)
    document.add_paragraph(
        f"共发现 {data['total']} 项：证据类风险 {data['evidence']} 项、"
        f"覆盖缺口 {data['gaps']} 项。其中高风险 {data['severity']['high']} 项、"
        f"中风险 {data['severity']['medium']} 项、低风险 {data['severity']['low']} 项。"
    )
    document.add_paragraph(
        f"复核状态：待复核 {data['status']['pending']} 项、"
        f"已采纳 {data['status']['accepted']} 项、"
        f"已驳回 {data['status']['rejected']} 项。"
    )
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
            f"状态：{STATUS_LABEL.get(finding.status, finding.status)}"
        )
        document.add_paragraph(f"依据：{finding.law} {finding.article}（{finding.rule_id}）")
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
                f"{finding.rule_id} {finding.rule_name}：{finding.suggestion}", style="List Bullet"
            )

    document.add_heading("五、说明" if gaps else "四、说明", level=2)
    document.add_paragraph(
        "本报告基于确定性规则集自动生成，仅覆盖规则集内的检查项，不等同于完整合规评估。"
        "未命中的条款不代表不存在风险；人工复核结论以复核状态为准。"
    )

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()
