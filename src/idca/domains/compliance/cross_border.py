"""企业数据出境评估：确定性判定 → 义务清单 → 三格式报告。

`evaluate()` 是纯函数：答案严格校验（未知问题、非法选项、超长文本直接报错），
必答缺失时返回 draft 状态且不给出确定路径。所有结果携带问卷/规则版本快照与
逐条法条引用；口径需法务复核（条号以官方发布文本为准）。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.reviews.report import (
    ReportBranding,
    add_docx_cover,
    add_docx_page_footer,
    apply_docx_layout,
    word_layout,
)
from idca.knowledge import cross_border as kb
from idca.platform.models import CrossBorderAssessment
from idca.platform.pdf import add_pdf_cover, make_pdf

MAX_TITLE = 200

STATUS_LABELS = {
    "done": "已完成",
    "partial": "部分完成",
    "missing": "缺失",
    "todo": "待核对",
    "na": "不适用",
}

OBLIGATION_KIND = {"mandatory": "法定义务", "recommended": "建议"}

DISCLAIMER_LINES = (
    "本评估为规则化判定：结论基于用户自述的出境场景与内置的法规阈值，",
    "不构成法律意见，对外使用前需经法务或专业机构复核；",
    "法规以官方公布文本为准，条号与阈值变化时系统规则表将随之更新（规则版本见报告头）；",
    "豁免主张需以真实事实为基础并留存证据，虚假主张不产生免责效果。",
)


def _questions() -> dict[str, dict]:
    return {question["id"]: question for question in kb.QUESTIONS}


def _option_label(question: dict, key: str) -> str:
    for option in question.get("options", []):
        if option["key"] == key:
            return option["label"]
    return key


def _validate(answers: dict) -> tuple[dict, list[dict]]:
    """严格校验答案；返回清洗后的答案与必答缺口。"""
    if not isinstance(answers, dict):
        raise ValueError("答案必须是对象")
    questions = _questions()
    unknown = sorted(set(answers) - set(questions))
    if unknown:
        raise ValueError(f"问卷包含未知问题：{'、'.join(unknown)}")
    cleaned: dict = {}
    missing: list[dict] = []
    for qid, question in questions.items():
        raw = answers.get(qid)
        if question["type"] == "multi":
            values = raw if raw is not None else []
            if not isinstance(values, list):
                raise ValueError(f"问题 {qid} 需为多选列表")
            allowed = {option["key"] for option in question["options"]}
            invalid = [value for value in values if value not in allowed]
            if invalid:
                raise ValueError(f"问题 {qid} 选项不合法：{'、'.join(map(str, invalid))}")
            cleaned[qid] = list(dict.fromkeys(values))
            continue
        value = "" if raw is None else str(raw).strip()
        if not value:
            if question.get("required", True):
                missing.append({"id": qid, "text": question["text"]})
            continue
        if question["type"] == "single":
            allowed = {option["key"] for option in question["options"]}
            if value not in allowed:
                raise ValueError(f"问题 {qid} 选项不合法：{value}")
        else:
            cap = int(question.get("max_length") or 500)
            if len(value) > cap:
                raise ValueError(f"问题 {qid} 超出长度上限（{cap} 字）")
        cleaned[qid] = value
    return cleaned, missing


def _route(answers: dict) -> tuple[str, list[str]]:
    """R1–R7 决策：CIIO/重要数据 → 评估；豁免 → 免三类程序；规模阈值；边界提示。"""
    notes: list[str] = []
    is_ciio = answers.get("is_ciio") == "yes"
    important = answers.get("has_important_data")
    non_sensitive = answers.get("non_sensitive_volume")
    sensitive = answers.get("sensitive_volume")
    exemptions = answers.get("exemptions") or []

    if is_ciio:
        if exemptions:
            notes.append("豁免主张不适用于关键信息基础设施运营者出境个人信息。")
        if important == "unsure":
            notes.append("重要数据认定存在不确定性，但不影响 CIIO 必做安全评估。")
        return "security_assessment", notes
    if important == "unsure":
        notes.append("重要数据认定存在不确定性：建议咨询主管部门或法务确认后再选择路径。")
        return "boundary", notes
    if important == "yes":
        if exemptions:
            notes.append("豁免主张不适用于重要数据出境。")
        return "security_assessment", notes
    if exemptions:
        if non_sensitive == "ge_100w" or sensitive == "ge_1w":
            notes.append(
                "同时命中高人数阈值：豁免主张需以充分事实证据为基础，建议经法务确认。"
            )
        return "exempt", notes
    if sensitive == "ge_1w" or non_sensitive == "ge_100w":
        return "security_assessment", notes
    if non_sensitive == "10w_100w":
        return "standard_contract_or_certification", notes
    if sensitive == "lt_1w":
        notes.append(
            "含敏感个人信息但累计不足 1 万人、总数不足 10 万人："
            "是否可免于三类程序存在解释空间，建议法务确认后再行动。"
        )
        return "boundary", notes
    return "exempt", notes


def _worst(*statuses: str) -> str:
    order = ["missing", "partial", "todo", "done", "na"]
    for status in order:
        if status in statuses:
            return status
    return "todo"


def _obligations(route: str, answers: dict, status: str) -> list[dict]:
    def item(
        oid: str,
        title: str,
        requirement: str,
        citation_key: str,
        status_: str,
        *,
        applicable: bool = True,
        kind: str = "mandatory",
        advice: str = "",
    ) -> dict:
        return {
            "id": oid,
            "title": title,
            "requirement": requirement,
            "citation": kb.CITATIONS[citation_key],
            "applicable": applicable,
            "kind": kind,
            "status": status_,
            "advice": advice,
        }

    if status == "draft":
        return [
            item(
                "O1",
                "告知与单独同意",
                "向个人告知境外接收方名称、联系方式、目的、方式与信息种类，并取得单独同意。",
                "pipl_39",
                "todo",
                advice="补齐必答项后可得到完整义务清单。",
            ),
            item(
                "O2",
                "个人信息保护影响评估",
                "出境前开展影响评估并保存处理情况记录至少三年。",
                "pipl_55_56",
                "todo",
            ),
        ]

    notice = {"done": "done", "partial": "partial", "none": "missing"}.get(
        answers.get("notice_done", ""), "todo"
    )
    consent = {
        "done": "done",
        "partial": "partial",
        "none": "missing",
        "not_applicable": "na",
    }.get(answers.get("separate_consent_done", ""), "todo")
    o1_status = notice if consent == "na" else _worst(notice, consent)

    o2_status = {"done": "done", "doing": "partial", "none": "missing"}.get(
        answers.get("pipia_done", ""), "todo"
    )

    filing = answers.get("filing_status", "")
    if route == "security_assessment":
        o3_status = {
            "assessment_passed": "done",
            "assessment_applied": "partial",
        }.get(filing, "missing")
        if filing == "unsure":
            o3_status = "todo"
    elif route == "standard_contract_or_certification":
        o3_status = {
            "contract_filed": "done",
            "certified": "done",
        }.get(filing, "missing")
        if filing in {"assessment_applied", "assessment_passed", "unsure"}:
            o3_status = "todo"
    else:  # exempt / boundary
        o3_status = "todo" if filing == "unsure" else "missing"

    obligations = [
        item(
            "O1",
            "告知与单独同意",
            "向个人告知境外接收方名称、联系方式、目的、方式与信息种类，并取得单独同意（依法无需的除外）。",
            "pipl_39",
            o1_status,
        ),
        item(
            "O2",
            "个人信息保护影响评估",
            "出境前开展影响评估并保存处理情况记录至少三年（豁免三类申报程序不免除本义务）。",
            "pipl_55_56",
            o2_status,
        ),
    ]

    if route == "security_assessment":
        obligations.append(
            item(
                "O3",
                "申报并通过数据出境安全评估",
                "向国家网信部门申报安全评估，未经评估或评估未通过不得出境。",
                "assessment_measures",
                o3_status,
            )
        )
        obligations.append(
            item(
                "O4",
                "与境外接收方约定保护义务并监督履行",
                "通过合同等方式约定接收方的个人信息保护义务并监督其履行。",
                "pipl_38",
                "todo",
                advice="核对与境外接收方的合同条款是否覆盖本项义务。",
            )
        )
    elif route == "standard_contract_or_certification":
        obligations.append(
            item(
                "O3",
                "订立标准合同并备案，或通过个人信息保护认证",
                "与境外接收方订立标准合同并在订立后按规定备案，或通过个人信息保护认证。",
                "contract_measures",
                o3_status,
                advice="标准合同备案与认证二选一；当前状态与判定路径不一致时请核对。",
            )
        )
        obligations.append(
            item(
                "O4",
                "与境外接收方约定保护义务并监督履行",
                "通过合同等方式约定接收方的个人信息保护义务并监督其履行。",
                "pipl_38",
                "todo",
                advice="核对标准合同条款与接收方履约情况。",
            )
        )
    elif route == "exempt":
        obligations.append(
            item(
                "O3",
                "留存豁免情形的确需性证明材料",
                "豁免三类申报程序需以真实事实为基础，并留存合同必要性、人力资源管理或紧急情况等证据。",
                "promotion_rules",
                "todo",
                advice="材料不齐时按从严口径准备安全评估或标准合同。",
            )
        )
    else:  # boundary
        obligations.append(
            item(
                "O3",
                "路径待法务确认：安全评估与标准合同/认证均可能适用",
                "边界情形下先按从严路径准备材料，待法务确认后再选择申报或备案。",
                "promotion_rules",
                "todo",
                advice="重点核对敏感个人信息规模与豁免事实是否同时成立。",
            )
        )

    obligations.append(
        item(
            "O4",
            "出境记录与安全措施",
            "记录出境活动并采取必要安全措施（建议性要求，随监管实践完善）。",
            "pipl_55_56",
            "todo",
            kind="recommended",
            advice="建立出境台账：目的地、接收方、数据类型、人数与法律依据。",
        )
    )
    return obligations


def _route_citation_keys(route: str) -> list[str]:
    if route == "security_assessment":
        return [
            "pipl_38",
            "pipl_40",
            "assessment_measures",
            "promotion_rules",
            "pipl_55_56",
            "pipl_39",
        ]
    if route == "standard_contract_or_certification":
        return [
            "pipl_38",
            "contract_measures",
            "certification_rules",
            "promotion_rules",
            "pipl_55_56",
            "pipl_39",
        ]
    if route == "exempt":
        return ["promotion_rules", "pipl_39", "pipl_55_56"]
    if route == "boundary":
        return [
            "pipl_38",
            "pipl_40",
            "assessment_measures",
            "promotion_rules",
            "pipl_55_56",
        ]
    return ["pipl_38", "pipl_39", "pipl_55_56"]


def _conclusion(
    route: str,
    route_label: str,
    answers: dict,
    obligations: list[dict],
    missing: list[dict],
    boundary_notes: list[str],
) -> str:
    if missing:
        lines = [
            "评估状态：草稿（必答项未填完），暂不给出确定路径。",
            "",
            "待补充必答项：",
        ]
        lines += [f"- {entry['text']}" for entry in missing]
        lines += ["", "补齐后可获得路径判定、义务清单与法规依据。"]
        return "\n".join(lines)

    volume_labels = {
        "lt_10w": "不满 10 万人",
        "10w_100w": "10 万至 100 万人",
        "ge_100w": "100 万人以上",
    }
    sensitive_labels = {
        "none": "不涉及敏感个人信息",
        "lt_1w": "敏感个人信息不足 1 万人",
        "ge_1w": "敏感个人信息 1 万人以上",
    }
    non_sensitive_text = volume_labels.get(answers.get("non_sensitive_volume", ""), "—")
    sensitive_text = sensitive_labels.get(answers.get("sensitive_volume", ""), "—")
    lines = [
        f"评估结论：{route_label}",
        "",
        "关键事实：",
        f"- CIIO：{'是' if answers.get('is_ciio') == 'yes' else '否'}；"
        f"重要数据：{'是' if answers.get('has_important_data') == 'yes' else '否'}",
        f"- 年度累计出境个人信息：{non_sensitive_text}；{sensitive_text}",
    ]
    gaps = [item for item in obligations if item["status"] in {"missing", "partial"}]
    todos = [item for item in obligations if item["status"] == "todo"]
    lines.append(
        f"- 义务清单：缺失/部分完成 {len(gaps)} 项，待核对 {len(todos)} 项"
    )
    if gaps:
        lines += ["", "优先补齐："]
        lines += [f"- {item['title']}（{STATUS_LABELS[item['status']]}）" for item in gaps]
    if boundary_notes:
        lines += ["", "边界与提示："]
        lines += [f"- {note}" for note in boundary_notes]
    lines += [
        "",
        "口径声明：本评估基于用户自述场景与内置法规阈值，不构成法律意见；"
        "对外使用前请经法务复核。",
    ]
    return "\n".join(lines)


def evaluate(answers: dict) -> dict:
    """纯函数：答案 → 路径判定、义务清单、引用与结论（draft 时不给确定路径）。"""
    cleaned, missing = _validate(answers)
    if missing:
        obligations = _obligations("", cleaned, "draft")
        return {
            "answers": cleaned,
            "route": "",
            "route_label": kb.ROUTE_LABELS[""],
            "status": "draft",
            "obligations": obligations,
            "missing": missing,
            "citations": [kb.CITATIONS[key] for key in _route_citation_keys("")],
            "boundary_notes": [],
            "conclusion": _conclusion("", kb.ROUTE_LABELS[""], cleaned, obligations, missing, []),
        }
    route, notes = _route(cleaned)
    obligations = _obligations(route, cleaned, "completed")
    return {
        "answers": cleaned,
        "route": route,
        "route_label": kb.ROUTE_LABELS.get(route, route),
        "status": "completed",
        "obligations": obligations,
        "missing": [],
        "citations": [kb.CITATIONS[key] for key in _route_citation_keys(route)],
        "boundary_notes": notes,
        "conclusion": _conclusion(
            route, kb.ROUTE_LABELS.get(route, route), cleaned, obligations, [], notes
        ),
    }


# ---------- 持久化 ----------


async def create_assessment(
    session: AsyncSession,
    *,
    tenant_id: str,
    created_by: str,
    title: str,
    answers: dict,
    previous_id: str | None = None,
) -> CrossBorderAssessment:
    title = (title or "").strip()
    if not title:
        raise ValueError("评估标题不能为空")
    if len(title) > MAX_TITLE:
        raise ValueError(f"评估标题不能超过 {MAX_TITLE} 字")
    previous = None
    if previous_id:
        previous = await get_assessment(session, tenant_id, previous_id)
        if previous is None:
            raise LookupError("上一次评估不存在")
        successor = await session.scalar(
            select(func.count())
            .select_from(CrossBorderAssessment)
            .where(
                CrossBorderAssessment.tenant_id == tenant_id,
                CrossBorderAssessment.previous_id == previous.id,
            )
        )
        if successor:
            raise ValueError("该评估已有后续版本，请基于最新版本再评估")
    result = evaluate(answers)
    item = CrossBorderAssessment(
        tenant_id=tenant_id,
        title=title,
        questionnaire_version=kb.QUESTIONNAIRE_VERSION,
        rule_version=kb.RULE_VERSION,
        answers=result["answers"],
        route=result["route"],
        route_label=result["route_label"],
        obligations=result["obligations"],
        missing=result["missing"],
        citations=result["citations"],
        boundary_notes=result["boundary_notes"],
        conclusion=result["conclusion"],
        status=result["status"],
        previous_id=previous.id if previous else None,
        version=previous.version + 1 if previous else 1,
        created_by=(created_by or "")[:120],
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return item


async def list_assessments(
    session: AsyncSession,
    tenant_id: str,
    limit: int = 20,
    offset: int = 0,
    status: str | None = None,
    route: str | None = None,
) -> tuple[list[CrossBorderAssessment], int]:
    conditions = [CrossBorderAssessment.tenant_id == tenant_id]
    if status:
        conditions.append(CrossBorderAssessment.status == status)
    if route:
        conditions.append(CrossBorderAssessment.route == route)
    total = await session.scalar(
        select(func.count()).select_from(CrossBorderAssessment).where(*conditions)
    )
    rows = list(
        await session.scalars(
            select(CrossBorderAssessment)
            .where(*conditions)
            .order_by(CrossBorderAssessment.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    return rows, int(total or 0)


async def get_assessment(
    session: AsyncSession, tenant_id: str, assessment_id: str
) -> CrossBorderAssessment | None:
    item = await session.get(CrossBorderAssessment, assessment_id)
    if item is None or item.tenant_id != tenant_id:
        return None
    return item


def _brief(item: CrossBorderAssessment) -> dict:
    return {
        "id": item.id,
        "title": item.title,
        "version": item.version,
        "route": item.route,
        "route_label": item.route_label,
        "status": item.status,
        "created_at": item.created_at,
    }


def _answer_display(question: dict, value) -> str:
    """把答案转成展示文本；自填文本超长截断，避免对比面板被撑开。"""
    if value in (None, "", []):
        return "未填写"
    if question["type"] == "multi":
        selected = set(value if isinstance(value, list) else [])
        labels = [
            option["label"]
            for option in question.get("options", [])
            if option["key"] in selected
        ]
        return "；".join(labels) if labels else "未填写"
    if question["type"] == "single":
        return _option_label(question, str(value))
    text = str(value).strip()
    if not text:
        return "未填写"
    return text if len(text) <= 80 else f"{text[:80]}…"


def _answers_same(question: dict, base_value, target_value) -> bool:
    if question["type"] == "multi":
        base_list = base_value if isinstance(base_value, list) else []
        target_list = target_value if isinstance(target_value, list) else []
        return sorted(str(item) for item in base_list) == sorted(
            str(item) for item in target_list
        )
    return str(base_value or "").strip() == str(target_value or "").strip()


async def compare_assessments(
    session: AsyncSession,
    tenant_id: str,
    base_id: str,
    target_id: str,
) -> dict:
    """版本对比：逐题对比两次评估的答案，并给出路径是否变化。"""
    if base_id == target_id:
        raise ValueError("不能与自身对比")
    base = await get_assessment(session, tenant_id, base_id)
    target = await get_assessment(session, tenant_id, target_id)
    if base is None or target is None:
        raise LookupError("出境评估不存在")
    base_answers = base.answers or {}
    target_answers = target.answers or {}
    changes: list[dict] = []
    unchanged = 0
    for question in kb.QUESTIONS:
        before_raw = base_answers.get(question["id"])
        after_raw = target_answers.get(question["id"])
        if _answers_same(question, before_raw, after_raw):
            unchanged += 1
            continue
        changes.append(
            {
                "id": question["id"],
                "text": question["text"],
                "base_value": _answer_display(question, before_raw),
                "target_value": _answer_display(question, after_raw),
            }
        )
    return {
        "base": _brief(base),
        "target": _brief(target),
        "route_changed": base.route != target.route,
        "changes": changes,
        "unchanged": unchanged,
    }


# ---------- 报告 ----------


def _answer_rows(item: CrossBorderAssessment) -> list[tuple[str, str]]:
    questions = _questions()
    answers = item.answers or {}
    rows: list[tuple[str, str]] = []
    for qid, question in questions.items():
        value = answers.get(qid)
        if value in (None, "", []):
            rows.append((question["text"], "—"))
            continue
        if question["type"] == "multi":
            labels = [_option_label(question, key) for key in value]
            rows.append((question["text"], "；".join(labels)))
        elif question["type"] == "single":
            rows.append((question["text"], _option_label(question, str(value))))
        else:
            rows.append((question["text"], str(value)))
    return rows


def _obligation_rows(item: CrossBorderAssessment) -> list[tuple[str, str, str, str]]:
    rows: list[tuple[str, str, str, str]] = []
    for obligation in item.obligations or []:
        status = STATUS_LABELS.get(obligation.get("status", ""), obligation.get("status", ""))
        if not obligation.get("applicable", True):
            status = "不适用"
        citation = obligation.get("citation") or {}
        cite = f"{citation.get('law', '')}{citation.get('article', '')}"
        rows.append(
            (
                obligation.get("title", ""),
                OBLIGATION_KIND.get(obligation.get("kind", "mandatory"), ""),
                status,
                cite,
            )
        )
    return rows


def report_markdown(item: CrossBorderAssessment) -> str:
    """Markdown 版出境评估报告。"""
    lines = [
        f"# 企业数据出境合规评估报告 · {item.title}",
        "",
        "## 一、基本信息",
        "",
        "| 项 | 值 |",
        "| --- | --- |",
        f"| 评估编号 | {item.id} |",
        f"| 问卷版本 | {item.questionnaire_version} |",
        f"| 规则版本 | {item.rule_version} |",
        f"| 状态 | {'已完成' if item.status == 'completed' else '草稿（必答项未填完）'} |",
        f"| 评估人 | {item.created_by or '—'} |",
        f"| 生成时间 | {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')} |",
        "",
        "## 二、口径与免责声明",
        "",
    ]
    lines += [f"- {line}" for line in DISCLAIMER_LINES]
    lines += [
        "",
        "## 三、路径判定结论",
        "",
        f"- 判定路径：{item.route_label or '—'}",
    ]
    for note in item.boundary_notes or []:
        lines.append(f"- 边界提示：{note}")
    lines += ["", "## 四、问卷答案明细", "", "| 问题 | 回答 |", "| --- | --- |"]
    lines += [f"| {question} | {answer} |" for question, answer in _answer_rows(item)]
    lines += ["", "## 五、判定依据", ""]
    for citation in item.citations or []:
        lines.append(
            f"- {citation.get('law', '')}{citation.get('article', '')}：{citation.get('note', '')}"
        )
    lines += [
        "",
        "## 六、义务清单",
        "",
        "| 义务 | 性质 | 状态 | 依据 |",
        "| --- | --- | --- | --- |",
    ]
    for title, kind, status, cite in _obligation_rows(item):
        lines.append(f"| {title} | {kind} | {status} | {cite} |")
    if item.missing:
        lines += ["", "## 七、待补充必答项", ""]
        lines += [f"- {entry.get('text', entry.get('id'))}" for entry in item.missing]
    lines += [
        "",
        "## 八、与个人信息保护影响评估（DPIA）的关系",
        "",
        "- 出境前应完成个人信息保护影响评估（PIPL 第 55 条）；"
        "可在「影响评估」模块单独开展并留存记录。",
        "",
        "## 九、结论",
        "",
        item.conclusion or "（无）",
        "",
    ]
    return "\n".join(lines)


def report_docx(
    item: CrossBorderAssessment,
    *,
    branding: ReportBranding | None = None,
    layout: str = "classic",
) -> bytes:
    """Word 版出境评估报告：结构同 Markdown。"""
    from io import BytesIO

    from docx import Document as DocxDocument

    brand = branding or ReportBranding()
    document = DocxDocument()
    apply_docx_layout(document, word_layout(layout))
    section = document.sections[0]
    section.different_first_page_header_footer = True
    section.header.paragraphs[0].text = brand.footer
    add_docx_page_footer(section.footer.paragraphs[0], brand)
    add_docx_cover(
        document,
        brand,
        title="企业数据出境合规评估报告",
        subtitle=item.title,
        meta_lines=[f"判定路径：{item.route_label or '—'}　生成时间：{_now()}"],
    )
    document.add_page_break()
    document.add_heading(f"企业数据出境合规评估报告 · {item.title}", level=0)

    document.add_heading("一、基本信息", level=1)
    overview = document.add_table(rows=0, cols=2)
    overview.style = "Table Grid"
    for label, value in (
        ("评估编号", item.id),
        ("问卷版本", item.questionnaire_version),
        ("规则版本", item.rule_version),
        ("状态", "已完成" if item.status == "completed" else "草稿（必答项未填完）"),
        ("评估人", item.created_by or "—"),
        ("生成时间", _now()),
    ):
        cells = overview.add_row().cells
        cells[0].text = label
        cells[1].text = value

    document.add_heading("二、口径与免责声明", level=1)
    for line in DISCLAIMER_LINES:
        document.add_paragraph(line, style="List Bullet")

    document.add_heading("三、路径判定结论", level=1)
    document.add_paragraph(f"判定路径：{item.route_label or '—'}")
    for note in item.boundary_notes or []:
        document.add_paragraph(f"边界提示：{note}", style="List Bullet")

    document.add_heading("四、问卷答案明细", level=1)
    answers_table = document.add_table(rows=1, cols=2)
    answers_table.style = "Table Grid"
    answers_table.rows[0].cells[0].text = "问题"
    answers_table.rows[0].cells[1].text = "回答"
    for question, answer in _answer_rows(item):
        cells = answers_table.add_row().cells
        cells[0].text = question
        cells[1].text = answer

    document.add_heading("五、判定依据", level=1)
    for citation in item.citations or []:
        document.add_paragraph(
            f"{citation.get('law', '')}{citation.get('article', '')}：{citation.get('note', '')}",
            style="List Bullet",
        )

    document.add_heading("六、义务清单", level=1)
    obligation_table = document.add_table(rows=1, cols=4)
    obligation_table.style = "Table Grid"
    for index, text in enumerate(("义务", "性质", "状态", "依据")):
        obligation_table.rows[0].cells[index].text = text
    for title, kind, status, cite in _obligation_rows(item):
        cells = obligation_table.add_row().cells
        cells[0].text = title
        cells[1].text = kind
        cells[2].text = status
        cells[3].text = cite

    if item.missing:
        document.add_heading("七、待补充必答项", level=1)
        for entry in item.missing:
            document.add_paragraph(entry.get("text", entry.get("id")), style="List Bullet")

    document.add_heading("八、与个人信息保护影响评估（DPIA）的关系", level=1)
    document.add_paragraph(
        "出境前应完成个人信息保护影响评估（PIPL 第 55 条）；"
        "可在「影响评估」模块单独开展并留存记录。"
    )

    document.add_heading("九、结论", level=1)
    document.add_paragraph(item.conclusion or "（无）")

    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def report_pdf(
    item: CrossBorderAssessment, *, branding: ReportBranding | None = None
) -> bytes:
    """PDF 版出境评估报告：结构同 Word；字体不可用时不生成文件。"""
    brand = branding or ReportBranding()
    pdf = make_pdf(brand.footer, cover=True)
    add_pdf_cover(
        pdf,
        org_name=brand.org_name,
        title="企业数据出境合规评估报告",
        subtitle=item.title,
        meta_lines=[f"判定路径：{item.route_label or '—'}　生成时间：{_now()}"],
        confidential=brand.confidential,
        recipient=brand.recipient,
        note=brand.note,
    )
    pdf.add_page()

    def section_title(text: str) -> None:
        pdf.set_font("cjk", size=12)
        pdf.multi_cell(0, 7, text, new_x="LMARGIN", new_y="NEXT")

    def body(text: str, size: int = 9) -> None:
        pdf.set_font("cjk", size=size)
        pdf.multi_cell(0, 6, text, new_x="LMARGIN", new_y="NEXT")

    section_title("一、基本信息")
    with pdf.table(col_widths=(1, 2), first_row_as_headings=False) as table:
        for label, value in (
            ("评估编号", item.id),
            ("问卷版本", item.questionnaire_version),
            ("规则版本", item.rule_version),
            ("状态", "已完成" if item.status == "completed" else "草稿（必答项未填完）"),
            ("评估人", item.created_by or "—"),
            ("生成时间", _now()),
        ):
            row = table.row()
            row.cell(label)
            row.cell(value)
    pdf.ln(3)

    section_title("二、口径与免责声明")
    for line in DISCLAIMER_LINES:
        body(f"· {line}")
    pdf.ln(2)

    section_title("三、路径判定结论")
    body(f"判定路径：{item.route_label or '—'}")
    for note in item.boundary_notes or []:
        body(f"· 边界提示：{note}")
    pdf.ln(2)

    section_title("四、问卷答案明细")
    with pdf.table(col_widths=(2, 3), first_row_as_headings=False) as table:
        row = table.row()
        row.cell("问题")
        row.cell("回答")
        for question, answer in _answer_rows(item):
            row = table.row()
            row.cell(question)
            row.cell(answer)
    pdf.ln(2)

    section_title("五、判定依据")
    for citation in item.citations or []:
        law = citation.get("law", "")
        article = citation.get("article", "")
        body(f"· {law}{article}：{citation.get('note', '')}")
    pdf.ln(2)

    section_title("六、义务清单")
    with pdf.table(col_widths=(3, 1, 1, 2), first_row_as_headings=False) as table:
        row = table.row()
        for text in ("义务", "性质", "状态", "依据"):
            row.cell(text)
        for title, kind, status, cite in _obligation_rows(item):
            row = table.row()
            row.cell(title)
            row.cell(kind)
            row.cell(status)
            row.cell(cite)
    pdf.ln(2)

    if item.missing:
        section_title("七、待补充必答项")
        for entry in item.missing:
            body(f"· {entry.get('text', entry.get('id'))}")
        pdf.ln(2)

    section_title("八、与个人信息保护影响评估（DPIA）的关系")
    body(
        "出境前应完成个人信息保护影响评估（PIPL 第 55 条）；"
        "可在「影响评估」模块单独开展并留存记录。"
    )
    pdf.ln(2)

    section_title("九、结论")
    body(item.conclusion or "（无）", size=10)

    return bytes(pdf.output())


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")