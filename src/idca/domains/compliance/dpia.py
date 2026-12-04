"""DPIA（个人信息保护影响评估）：场景问卷 → 评分 → 风险等级 → 结论。

评分是确定性的，只用于把风险排序、把必答缺口暴露出来，不替代合规人员的判断。
模板随包分发（`knowledge/dpia/questions.yaml`），评估结果保存场景与答案快照，
模板后续调整不会改写历史结论。
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

import yaml
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.reviews.report import ReportBranding
from idca.platform.errors import PdfRenderUnavailableError
from idca.platform.models import DpiaAssessment

TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "knowledge" / "dpia" / "questions.yaml"
RISK_LABELS = {"high": "高", "medium": "中", "low": "低"}
MAX_TITLE = 200

# PDF 必须内嵌字体才能呈现中文：环境变量显式指定优先，其次探测常见系统路径
PDF_FONT_ENV = "IDCA_PDF_FONT_PATH"
PDF_FONT_CANDIDATES = (
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simsun.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
)


@lru_cache
def load_template() -> dict:
    """读取并缓存内置问卷模板。"""
    return yaml.safe_load(TEMPLATE_PATH.read_text(encoding="utf-8")) or {}


def _indexes(template: dict) -> tuple[dict, dict]:
    questions = {item["id"]: item for item in template.get("questions", [])}
    scenarios = {item["code"]: item for item in template.get("scenarios", [])}
    return questions, scenarios


def risk_level(score: int, template: dict) -> str:
    thresholds = template.get("thresholds") or {}
    if score >= int(thresholds.get("high", 60)):
        return "high"
    if score >= int(thresholds.get("medium", 30)):
        return "medium"
    return "low"


def evaluate(template: dict, scenario_code: str, answers: dict[str, str]) -> dict:
    """按场景与答案计算得分、风险、缺口与结论。

    未知场景、越界问题、非法选项都直接报错，避免把脏答案固化成评估结论。
    """
    questions, scenarios = _indexes(template)
    scenario = scenarios.get(scenario_code)
    if scenario is None:
        raise ValueError(f"未知评估场景：{scenario_code}")

    allowed = list(scenario["questions"])
    unknown = sorted(set(answers) - set(allowed))
    if unknown:
        raise ValueError(f"答案包含场景外的问题：{'、'.join(unknown)}")

    score = int(scenario.get("base_score") or 0)
    risks: list[dict] = []
    missing: list[dict] = []
    for qid in allowed:
        question = questions.get(qid)
        if question is None:
            raise ValueError(f"模板缺少问题定义：{qid}")
        key = str(answers.get(qid) or "").strip()
        if not key:
            if question.get("required", True):
                missing.append({"id": qid, "text": question["text"]})
            continue
        option = next(
            (item for item in question.get("options", []) if item.get("key") == key), None
        )
        if option is None:
            raise ValueError(f"选项不合法：{qid}.{key}")
        delta = int(option.get("score") or 0)
        score += delta
        if delta > 0:
            risks.append(
                {
                    "id": qid,
                    "text": question["text"],
                    "answer": option.get("label", key),
                    "score": delta,
                    "advice": question.get("advice", ""),
                }
            )

    level = risk_level(score, template)
    risks.sort(key=lambda item: -item["score"])
    return {
        "scenario": scenario_code,
        "scenario_name": scenario.get("name", ""),
        "score": score,
        "risk_level": level,
        "risks": risks,
        "mandatory_missing": missing,
        "status": "draft" if missing else "completed",
        "conclusion": _conclusion(scenario, score, level, risks, missing),
    }


def _conclusion(
    scenario: dict, score: int, level: str, risks: list[dict], missing: list[dict]
) -> str:
    label = RISK_LABELS.get(level, level)
    lines = [f"评估结论：{label}风险（得分 {score}，场景：{scenario.get('name', '')}）"]
    if risks:
        lines += ["", "主要风险："]
        for index, item in enumerate(risks[:5], start=1):
            advice = item["advice"] or "补充控制措施"
            lines.append(f"{index}. {item['text']}→ {item['answer']}；建议：{advice}")
    else:
        lines += ["", "主要风险：问卷未暴露明显风险项。"]
    if missing:
        lines += ["", "待补充必答项："]
        lines += [f"- {item['text']}" for item in missing]
    lines += ["", "说明：结论由问卷规则自动生成，需经合规人员复核后使用。"]
    return "\n".join(lines)


async def create_assessment(
    session: AsyncSession,
    *,
    tenant_id: str,
    created_by: str,
    title: str,
    scenario: str,
    answers: dict[str, str],
    template: dict | None = None,
) -> DpiaAssessment:
    payload = evaluate(template or load_template(), scenario, answers)
    item = DpiaAssessment(
        tenant_id=tenant_id,
        title=title.strip()[:MAX_TITLE],
        scenario=payload["scenario"],
        scenario_name=payload["scenario_name"],
        answers=dict(answers),
        score=payload["score"],
        risk_level=payload["risk_level"],
        mandatory_missing=payload["mandatory_missing"],
        conclusion=payload["conclusion"],
        status=payload["status"],
        created_by=created_by,
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return item


async def list_assessments(
    session: AsyncSession, tenant_id: str, *, limit: int = 20, offset: int = 0
) -> tuple[list[DpiaAssessment], int]:
    condition = DpiaAssessment.tenant_id == tenant_id
    total = await session.scalar(
        select(func.count()).select_from(DpiaAssessment).where(condition)
    )
    rows = await session.scalars(
        select(DpiaAssessment)
        .where(condition)
        .order_by(DpiaAssessment.created_at.desc(), DpiaAssessment.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows), int(total or 0)


async def get_assessment(
    session: AsyncSession, tenant_id: str, assessment_id: str
) -> DpiaAssessment | None:
    item = await session.get(DpiaAssessment, assessment_id)
    if item is None or item.tenant_id != tenant_id:
        return None
    return item


def report_markdown(item: DpiaAssessment) -> str:
    """导出评估报告：结论 + 答案明细 + 缺口，便于交给业务或监管留档。"""
    template = load_template()
    questions = {entry["id"]: entry for entry in template.get("questions", [])}
    lines = [
        f"# 个人信息保护影响评估报告 · {item.title}",
        "",
        "## 概览",
        "",
        "| 项 | 值 |",
        "| --- | --- |",
        f"| 评估编号 | {item.id} |",
        f"| 场景 | {item.scenario_name}（{item.scenario}） |",
        f"| 风险等级 | {RISK_LABELS.get(item.risk_level, item.risk_level)} |",
        f"| 得分 | {item.score} |",
        f"| 状态 | {'已完成' if item.status == 'completed' else '草稿（必答项未填完）'} |",
        f"| 评估人 | {item.created_by or '—'} |",
        f"| 生成时间 | {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')} |",
        "",
        "## 答案明细",
        "",
        "| 问题 | 选择 |",
        "| --- | --- |",
    ]
    answers = item.answers or {}
    for qid, key in answers.items():
        question = questions.get(qid, {})
        option = next(
            (opt for opt in question.get("options", []) if opt.get("key") == key), None
        )
        lines.append(
            f"| {question.get('text', qid)} | {option.get('label', key) if option else key} |"
        )
    if item.mandatory_missing:
        lines += ["", "## 待补充必答项", ""]
        lines += [f"- {entry.get('text', entry.get('id'))}" for entry in item.mandatory_missing]
    lines += ["", "## 结论", "", item.conclusion or "（无）", ""]
    return "\n".join(lines)


def _docx_page_footer(paragraph, brand: ReportBranding) -> None:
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


def _docx_cover(document, brand: ReportBranding, item: DpiaAssessment) -> None:
    """封面：机构名、报告标题、评估信息与保密声明，正文另起一页。"""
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
    centered("个人信息保护影响评估报告", 26, bold=True, space_after=12)
    centered(item.title, 16, space_after=36)
    centered(
        f"评估场景：{item.scenario_name}　"
        f"风险等级：{RISK_LABELS.get(item.risk_level, item.risk_level)}　"
        f"得分：{item.score}",
        11,
        space_after=8,
    )
    centered(datetime.now(UTC).strftime("%Y-%m-%d"), 11, space_after=60)
    centered(brand.confidential, 10)


def report_docx(item: DpiaAssessment, *, branding: ReportBranding | None = None) -> bytes:
    """Word 版评估报告：封面、概览、答案明细、待补充项与结论，便于直接归档。

    首页为封面（不设页眉页脚）；其余页页眉写机构名 + 保密声明，页脚写
    机构名 + 保密声明 + 页码，与 PDF 版保持一致。
    """
    from io import BytesIO

    from docx import Document as DocxDocument

    brand = branding or ReportBranding()
    template = load_template()
    questions = {entry["id"]: entry for entry in template.get("questions", [])}
    document = DocxDocument()
    section = document.sections[0]
    section.different_first_page_header_footer = True
    section.header.paragraphs[0].text = brand.footer
    _docx_page_footer(section.footer.paragraphs[0], brand)
    _docx_cover(document, brand, item)
    document.add_page_break()
    document.add_heading(f"个人信息保护影响评估报告 · {item.title}", level=0)

    document.add_heading("概览", level=1)
    overview = document.add_table(rows=0, cols=2)
    overview.style = "Table Grid"
    rows = [
        ("评估编号", item.id),
        ("场景", f"{item.scenario_name}（{item.scenario}）"),
        ("风险等级", RISK_LABELS.get(item.risk_level, item.risk_level)),
        ("得分", str(item.score)),
        ("状态", "已完成" if item.status == "completed" else "草稿（必答项未填完）"),
        ("评估人", item.created_by or "—"),
        ("生成时间", datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")),
    ]
    for label, value in rows:
        cells = overview.add_row().cells
        cells[0].text = label
        cells[1].text = value

    document.add_heading("答案明细", level=1)
    answers_table = document.add_table(rows=1, cols=2)
    answers_table.style = "Table Grid"
    header = answers_table.rows[0].cells
    header[0].text = "问题"
    header[1].text = "选择"
    answers = item.answers or {}
    for qid, key in answers.items():
        question = questions.get(qid, {})
        option = next(
            (opt for opt in question.get("options", []) if opt.get("key") == key), None
        )
        cells = answers_table.add_row().cells
        cells[0].text = question.get("text", qid)
        cells[1].text = option.get("label", key) if option else key

    if item.mandatory_missing:
        document.add_heading("待补充必答项", level=1)
        for entry in item.mandatory_missing:
            document.add_paragraph(
                entry.get("text", entry.get("id")), style="List Bullet"
            )

    document.add_heading("结论", level=1)
    document.add_paragraph(item.conclusion or "（无）")

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def resolve_pdf_font() -> str:
    """定位可用的中文字体文件：`IDCA_PDF_FONT_PATH` 优先，其次探测系统常见路径。

    找不到字体时抛 503，而不是生成一份全是方块的报告。
    """
    explicit = os.environ.get(PDF_FONT_ENV, "").strip()
    if explicit:
        if Path(explicit).is_file():
            return explicit
        raise PdfRenderUnavailableError(f"PDF 字体文件不存在：{explicit}")
    for candidate in PDF_FONT_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    raise PdfRenderUnavailableError(
        f"未找到可用的中文字体，请设置 {PDF_FONT_ENV} 指向 .ttf/.ttc 字体文件"
    )


def report_pdf(item: DpiaAssessment, *, branding: ReportBranding | None = None) -> bytes:
    """PDF 版评估报告：结构对齐 Word 版，内嵌中文字体后便于归档与打印。

    抬头（机构名 + 保密声明）与页码写在每页页脚；字体不可用时不生成文件。
    """
    from fpdf import FPDF

    font_path = resolve_pdf_font()
    brand = branding or ReportBranding()
    template = load_template()
    questions = {entry["id"]: entry for entry in template.get("questions", [])}

    class ReportPdf(FPDF):
        def footer(self) -> None:
            self.set_y(-12)
            self.set_font("cjk", size=8)
            self.set_text_color(130, 130, 130)
            self.cell(0, 5, f"{brand.footer} · 第 {self.page_no()} 页", align="C")
            self.set_text_color(20, 20, 20)

    pdf = ReportPdf()
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.add_font("cjk", "", font_path)
    pdf.add_page()

    pdf.set_font("cjk", size=16)
    pdf.multi_cell(
        0,
        9,
        f"个人信息保护影响评估报告 · {item.title}",
        align="C",
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(2)

    pdf.set_font("cjk", size=12)
    pdf.multi_cell(0, 7, "概览", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("cjk", size=9)
    overview = [
        ("评估编号", item.id),
        ("场景", f"{item.scenario_name}（{item.scenario}）"),
        ("风险等级", RISK_LABELS.get(item.risk_level, item.risk_level)),
        ("得分", str(item.score)),
        ("状态", "已完成" if item.status == "completed" else "草稿（必答项未填完）"),
        ("评估人", item.created_by or "—"),
        ("生成时间", datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")),
    ]
    with pdf.table(col_widths=(1, 2), first_row_as_headings=False) as table:
        for label, value in overview:
            row = table.row()
            row.cell(label)
            row.cell(value)
    pdf.ln(3)

    pdf.set_font("cjk", size=12)
    pdf.multi_cell(0, 7, "答案明细", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("cjk", size=9)
    answers = item.answers or {}
    if answers:
        with pdf.table(col_widths=(1, 1), first_row_as_headings=False) as table:
            for qid, key in answers.items():
                question = questions.get(qid, {})
                option = next(
                    (opt for opt in question.get("options", []) if opt.get("key") == key), None
                )
                row = table.row()
                row.cell(question.get("text", qid))
                row.cell(option.get("label", key) if option else key)
    else:
        pdf.multi_cell(0, 6, "（未填写答案）", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    if item.mandatory_missing:
        pdf.set_font("cjk", size=12)
        pdf.multi_cell(0, 7, "待补充必答项", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("cjk", size=9)
        for entry in item.mandatory_missing:
            pdf.multi_cell(
                0, 6, f"· {entry.get('text', entry.get('id'))}", new_x="LMARGIN", new_y="NEXT"
            )
        pdf.ln(2)

    pdf.set_font("cjk", size=12)
    pdf.multi_cell(0, 7, "结论", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("cjk", size=10)
    pdf.multi_cell(0, 6, item.conclusion or "（无）", new_x="LMARGIN", new_y="NEXT")

    return bytes(pdf.output())
