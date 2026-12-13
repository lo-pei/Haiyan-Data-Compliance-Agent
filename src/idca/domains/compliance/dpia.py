"""DPIA（个人信息保护影响评估）：场景问卷 → 评分 → 风险等级 → 结论。

评分是确定性的，只用于把风险排序、把必答缺口暴露出来，不替代合规人员的判断。
模板随包分发（`knowledge/dpia/questions.yaml`），评估结果保存场景与答案快照，
模板后续调整不会改写历史结论。
"""

from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

import yaml
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.reviews.report import (
    ReportBranding,
    add_docx_cover,
    add_docx_page_footer,
    apply_docx_layout,
    word_layout,
)
from idca.platform.models import DpiaAssessment
from idca.platform.pdf import add_pdf_cover, make_pdf

TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "knowledge" / "dpia" / "questions.yaml"
RISK_LABELS = {"high": "高", "medium": "中", "low": "低"}
MAX_TITLE = 200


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
    previous_id: str | None = None,
    template: dict | None = None,
) -> DpiaAssessment:
    version = 1
    if previous_id:
        previous = await get_assessment(session, tenant_id, previous_id)
        if previous is None:
            raise LookupError("上一次评估不存在")
        if previous.scenario != scenario:
            raise ValueError("再评估需保持与原评估相同的场景")
        successors = await session.scalar(
            select(func.count())
            .select_from(DpiaAssessment)
            .where(
                DpiaAssessment.tenant_id == tenant_id,
                DpiaAssessment.previous_id == previous.id,
            )
        )
        if int(successors or 0) > 0:
            raise ValueError("该评估已有后续版本，请基于最新版本再评估")
        version = int(previous.version or 1) + 1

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
        previous_id=previous_id,
        version=version,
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


def _brief(item: DpiaAssessment) -> dict:
    return {
        "id": item.id,
        "title": item.title,
        "version": int(item.version or 1),
        "score": item.score,
        "risk_level": item.risk_level,
        "status": item.status,
        "created_at": item.created_at,
    }


def _answer_label(questions: dict, qid: str, key: str) -> tuple[str, str, int]:
    """返回问题文本、选项标签与分值；空答案按未填处理。"""
    question = questions.get(qid, {})
    text = question.get("text", qid)
    if not key:
        return text, "未填写", 0
    option = next(
        (item for item in question.get("options", []) if item.get("key") == key), None
    )
    if option is None:
        return text, key, 0
    return text, option.get("label", key), int(option.get("score") or 0)


async def compare_assessments(
    session: AsyncSession, tenant_id: str, base_id: str, target_id: str
) -> dict:
    """对比两次评估：答案差异、得分差与风险方向。

    只做展示口径，不重算分值；标签取当前模板，历史自定义选项可能已改名。
    """
    base = await get_assessment(session, tenant_id, base_id)
    if base is None:
        raise LookupError("基准评估不存在")
    target = await get_assessment(session, tenant_id, target_id)
    if target is None:
        raise LookupError("对比评估不存在")
    if base.id == target.id:
        raise ValueError("不能与自身对比")

    questions = {item["id"]: item for item in load_template().get("questions", [])}
    base_answers = base.answers or {}
    target_answers = target.answers or {}
    changes: list[dict] = []
    unchanged = 0
    for qid in sorted(set(base_answers) | set(target_answers)):
        base_key = str(base_answers.get(qid) or "")
        target_key = str(target_answers.get(qid) or "")
        if base_key == target_key:
            unchanged += 1
            continue
        text, base_label, base_score = _answer_label(questions, qid, base_key)
        _, target_label, target_score = _answer_label(questions, qid, target_key)
        changes.append(
            {
                "id": qid,
                "text": text,
                "base_key": base_key,
                "base_label": base_label,
                "target_key": target_key,
                "target_label": target_label,
                "base_score": base_score,
                "target_score": target_score,
            }
        )

    order = {"low": 0, "medium": 1, "high": 2}
    base_rank = order.get(base.risk_level, 0)
    target_rank = order.get(target.risk_level, 0)
    direction = "up" if target_rank > base_rank else "down" if target_rank < base_rank else "same"
    return {
        "base": _brief(base),
        "target": _brief(target),
        "score_delta": int(target.score) - int(base.score),
        "risk_changed": base.risk_level != target.risk_level,
        "risk_direction": direction,
        "changes": changes,
        "unchanged": unchanged,
    }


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


def report_docx(
    item: DpiaAssessment,
    *,
    branding: ReportBranding | None = None,
    layout: str = "classic",
) -> bytes:
    """Word 版评估报告：封面、概览、答案明细、待补充项与结论，便于直接归档。

    首页为封面（不设页眉页脚）；其余页页眉写机构名 + 保密声明，页脚写
    机构名 + 保密声明 + 页码，与 PDF 版保持一致。版式与审查报告共用（`WORD_LAYOUTS`）。
    """
    from io import BytesIO

    from docx import Document as DocxDocument

    brand = branding or ReportBranding()
    template = load_template()
    questions = {entry["id"]: entry for entry in template.get("questions", [])}
    document = DocxDocument()
    apply_docx_layout(document, word_layout(layout))
    section = document.sections[0]
    section.different_first_page_header_footer = True
    section.header.paragraphs[0].text = brand.footer
    add_docx_page_footer(section.footer.paragraphs[0], brand)
    add_docx_cover(
        document,
        brand,
        title="个人信息保护影响评估报告",
        subtitle=item.title,
        meta_lines=[
            f"评估场景：{item.scenario_name}　"
            f"风险等级：{RISK_LABELS.get(item.risk_level, item.risk_level)}　"
            f"得分：{item.score}"
        ],
    )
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


def report_pdf(item: DpiaAssessment, *, branding: ReportBranding | None = None) -> bytes:
    """PDF 版评估报告：结构与 Word 版一致，封面、内嵌中文字体，便于归档与打印。

    首页为封面（不写页脚）；其余页页脚带抬头（机构名 + 保密声明）与页码；
    字体不可用时不生成文件。
    """
    brand = branding or ReportBranding()
    template = load_template()
    questions = {entry["id"]: entry for entry in template.get("questions", [])}

    pdf = make_pdf(brand.footer, cover=True)
    add_pdf_cover(
        pdf,
        org_name=brand.org_name,
        title="个人信息保护影响评估报告",
        subtitle=item.title,
        meta_lines=[
            f"评估场景：{item.scenario_name}　"
            f"风险等级：{RISK_LABELS.get(item.risk_level, item.risk_level)}　"
            f"得分：{item.score}"
        ],
        confidential=brand.confidential,
        recipient=brand.recipient,
        note=brand.note,
    )
    pdf.add_page()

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
