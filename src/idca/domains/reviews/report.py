"""审查报告生成：Markdown 与 DOCX。"""

from datetime import datetime
from io import BytesIO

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


def summarize(review: Review) -> dict:
    findings = review.findings
    return {
        "total": len(findings),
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
        f"| 生成时间 | {datetime.now().strftime('%Y-%m-%d %H:%M')} |",
        "",
        "## 二、结论摘要",
        "",
        (
            f"共发现 {data['total']} 项风险：高风险 {data['severity']['high']} 项、"
            f"中风险 {data['severity']['medium']} 项、低风险 {data['severity']['low']} 项。"
        ),
        (
            f"复核状态：待复核 {data['status']['pending']} 项、"
            f"已采纳 {data['status']['accepted']} 项、"
            f"已驳回 {data['status']['rejected']} 项。"
        ),
        "",
        "## 三、风险明细",
        "",
    ]

    if not review.findings:
        lines += ["规则集未发现风险项。", ""]

    for index, finding in enumerate(review.findings, start=1):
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

    lines += [
        "## 四、说明",
        "",
        "本报告基于确定性规则集自动生成，仅覆盖规则集内的检查项，不等同于完整合规评估。",
        "未命中的条款不代表不存在风险；语义判定尚未接入，人工复核结论以复核状态为准。",
        "",
    ]
    return "\n".join(lines)


def build_docx(review: Review) -> bytes:
    from docx import Document as DocxDocument

    data = summarize(review)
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
        ("生成时间", datetime.now().strftime("%Y-%m-%d %H:%M")),
    ]:
        row = table.add_row().cells
        row[0].text = key
        row[1].text = value

    document.add_heading("二、结论摘要", level=2)
    document.add_paragraph(
        f"共发现 {data['total']} 项风险：高风险 {data['severity']['high']} 项、"
        f"中风险 {data['severity']['medium']} 项、低风险 {data['severity']['low']} 项。"
    )
    document.add_paragraph(
        f"复核状态：待复核 {data['status']['pending']} 项、"
        f"已采纳 {data['status']['accepted']} 项、"
        f"已驳回 {data['status']['rejected']} 项。"
    )

    document.add_heading("三、风险明细", level=2)
    for index, finding in enumerate(review.findings, start=1):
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

    document.add_heading("四、说明", level=2)
    document.add_paragraph(
        "本报告基于确定性规则集自动生成，仅覆盖规则集内的检查项，不等同于完整合规评估。"
        "未命中的条款不代表不存在风险；人工复核结论以复核状态为准。"
    )

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()
