"""法规问答记录：快照落库、分页查询与 Markdown 报告。

留存清理已迁到 [qa_retention.py](qa_retention.py)：过期记录删除前先归档。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import LawQaRecord, LawQaSessionTitle

# 差评原因分类：代码 → 中文标签。代码落库与统计聚合，标签供接口与页面展示。
FEEDBACK_REASONS: dict[str, str] = {
    "citation_issue": "引用不准确或缺失",
    "conclusion_wrong": "结论不正确",
    "incomplete": "回答不完整",
    "outdated": "法规文本过期",
    "irrelevant": "答非所问",
    "other": "其他原因",
}
FEEDBACK_REASON_UNSPECIFIED = "未注明原因"


async def save_record(
    session: AsyncSession,
    *,
    tenant_id: str,
    created_by: str,
    question: str,
    law_code: str,
    result: dict,
    session_id: str = "",
) -> LawQaRecord:
    """保存一次问答的完整结果快照，问题原文只留租户内。"""
    item = LawQaRecord(
        tenant_id=tenant_id,
        question=question.strip(),
        law_code=(law_code or "").upper(),
        session_id=(session_id or "").strip()[:36],
        prompt_version=str(result.get("prompt_version") or "")[:64],
        status=result.get("status", "answered"),
        refusal_reason=result.get("refusal_reason", ""),
        conclusion=result.get("conclusion", ""),
        result=result,
        created_by=created_by,
        created_at=datetime.now(UTC),
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return item


async def list_records(
    session: AsyncSession,
    tenant_id: str,
    *,
    status: str | None = None,
    law_code: str | None = None,
    keyword: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[LawQaRecord], int]:
    conditions = [LawQaRecord.tenant_id == tenant_id]
    if status:
        conditions.append(LawQaRecord.status == status)
    if law_code:
        conditions.append(LawQaRecord.law_code == law_code.strip().upper())
    text = (keyword or "").strip()
    if text:
        conditions.append(LawQaRecord.question.contains(text))
    if since is not None:
        conditions.append(LawQaRecord.created_at >= since)
    if until is not None:
        conditions.append(LawQaRecord.created_at <= until)

    total = await session.scalar(
        select(func.count()).select_from(LawQaRecord).where(*conditions)
    )
    rows = await session.scalars(
        select(LawQaRecord)
        .where(*conditions)
        .order_by(LawQaRecord.created_at.desc(), LawQaRecord.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows), int(total or 0)


async def list_session_records(
    session: AsyncSession,
    tenant_id: str,
    session_id: str,
    *,
    limit: int = 50,
    ascending: bool = True,
) -> list[LawQaRecord]:
    """读取同一会话内的问答记录；默认按时间升序，便于还原多轮对话。

    会话编号按租户隔离：其他租户即使知道编号也读不到记录。
    """
    conditions = [
        LawQaRecord.tenant_id == tenant_id,
        LawQaRecord.session_id == session_id,
    ]
    if ascending:
        order = (LawQaRecord.created_at.asc(), LawQaRecord.id.asc())
    else:
        order = (LawQaRecord.created_at.desc(), LawQaRecord.id.desc())
    rows = await session.scalars(
        select(LawQaRecord)
        .where(*conditions)
        .order_by(*order)
        .limit(limit)
    )
    return list(rows)


async def list_sessions(
    session: AsyncSession,
    tenant_id: str,
    *,
    limit: int = 10,
    offset: int = 0,
) -> tuple[list[dict], int]:
    """按最近更新时间列出多轮会话摘要；不含历史单轮记录（`session_id` 为空）。

    会话按最新一条记录倒序分页，摘要取首条问题与最后一条状态。单页会话数量
    有限，汇总时读取这些会话的全部记录；超大会话暂不做截断。
    """
    conditions = [
        LawQaRecord.tenant_id == tenant_id,
        LawQaRecord.session_id != "",
    ]
    total = await session.scalar(
        select(func.count(func.distinct(LawQaRecord.session_id))).where(
            *conditions
        )
    )
    page_rows = await session.execute(
        select(
            LawQaRecord.session_id,
            func.max(LawQaRecord.created_at),
        )
        .where(*conditions)
        .group_by(LawQaRecord.session_id)
        .order_by(
            func.max(LawQaRecord.created_at).desc(),
            LawQaRecord.session_id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    page = list(page_rows)
    if not page:
        return [], int(total or 0)

    session_ids = [row[0] for row in page]
    records = list(
        await session.scalars(
            select(LawQaRecord)
            .where(
                LawQaRecord.tenant_id == tenant_id,
                LawQaRecord.session_id.in_(session_ids),
            )
            .order_by(LawQaRecord.created_at.asc(), LawQaRecord.id.asc())
        )
    )
    grouped: dict[str, list[LawQaRecord]] = {}
    for item in records:
        grouped.setdefault(item.session_id, []).append(item)

    titles = {
        row.session_id: row.title
        for row in await session.scalars(
            select(LawQaSessionTitle).where(
                LawQaSessionTitle.tenant_id == tenant_id,
                LawQaSessionTitle.session_id.in_(session_ids),
            )
        )
    }

    summaries: list[dict] = []
    for session_id, _updated in page:
        items = grouped.get(session_id) or []
        if not items:
            continue
        first = items[0]
        last = items[-1]
        custom = titles.get(session_id) or ""
        summaries.append(
            {
                "session_id": session_id,
                "title": custom or first.question[:120],
                "custom_title": bool(custom),
                "law_code": first.law_code,
                "turns": len(items),
                "last_status": last.status,
                "created_at": first.created_at,
                "updated_at": last.created_at,
            }
        )
    return summaries, int(total or 0)


async def set_session_title(
    session: AsyncSession,
    tenant_id: str,
    session_id: str,
    title: str,
    *,
    actor: str = "",
) -> str:
    """为会话设置标题覆盖；会话不存在（租户内无记录）时抛 `LookupError`。

    标题长度由路由层先行校验；这里只做去空格与兜底截断。
    """
    exists = await session.scalar(
        select(func.count())
        .select_from(LawQaRecord)
        .where(
            LawQaRecord.tenant_id == tenant_id,
            LawQaRecord.session_id == session_id,
        )
    )
    if not int(exists or 0):
        raise LookupError("会话不存在")
    clean = title.strip()[:60]
    row = await session.scalar(
        select(LawQaSessionTitle).where(
            LawQaSessionTitle.tenant_id == tenant_id,
            LawQaSessionTitle.session_id == session_id,
        )
    )
    if row is None:
        row = LawQaSessionTitle(
            tenant_id=tenant_id,
            session_id=session_id,
            title=clean,
            updated_by=(actor or "")[:120],
        )
        session.add(row)
    else:
        row.title = clean
        row.updated_by = (actor or "")[:120]
    await session.commit()
    return clean


async def clear_session_title(
    session: AsyncSession, tenant_id: str, session_id: str
) -> bool:
    """清除会话标题覆盖，返回是否确有覆盖被删除（幂等）。"""
    result = await session.execute(
        delete(LawQaSessionTitle)
        .where(
            LawQaSessionTitle.tenant_id == tenant_id,
            LawQaSessionTitle.session_id == session_id,
        )
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return bool(result.rowcount)


async def record_feedback(
    session: AsyncSession,
    tenant_id: str,
    record_id: str,
    *,
    useful: bool,
    note: str = "",
    reason: str = "",
    actor: str = "",
    now: datetime | None = None,
) -> LawQaRecord | None:
    """记录用户对答案的评价，同一记录以最后一次反馈为准。

    差评原因只对差评有意义：好评一律清空；未知代码按未注明处理（路由已先行
    校验，这里兜住直接调用服务的场景）。
    """
    item = await get_record(session, tenant_id, record_id)
    if item is None:
        return None
    item.feedback = "helpful" if useful else "unhelpful"
    item.feedback_note = note.strip()[:500]
    reason = reason.strip()
    item.feedback_reason = (
        reason if not useful and reason in FEEDBACK_REASONS else ""
    )
    item.feedback_by = actor[:255]
    item.feedback_at = now or datetime.now(UTC)
    await session.commit()
    await session.refresh(item)
    return item


async def feedback_stats(
    session: AsyncSession,
    tenant_id: str,
    *,
    since: datetime | None = None,
    until: datetime | None = None,
) -> dict:
    """租户内问答反馈汇总：整体计数、好评率与按法规 / Prompt 版本 / 差评原因分组。

    时间范围按提问时间（`created_at`）过滤，而不是反馈时间：未评价记录没有
    `feedback_at`，按反馈时间过滤会把它们整体排除，`unrated` 就失去意义。
    好评率只在有反馈的记录上计算，未评价记录只计入 `unrated`。
    """
    conditions = [LawQaRecord.tenant_id == tenant_id]
    if since is not None:
        conditions.append(LawQaRecord.created_at >= since)
    if until is not None:
        conditions.append(LawQaRecord.created_at <= until)

    rows = await session.execute(
        select(LawQaRecord.law_code, LawQaRecord.feedback, func.count())
        .where(*conditions)
        .group_by(LawQaRecord.law_code, LawQaRecord.feedback)
    )
    total = helpful = unhelpful = unrated = 0
    buckets: dict[str, dict] = {}
    for law_code, feedback, count in rows:
        n = int(count or 0)
        key = (law_code or "").upper()
        bucket = buckets.setdefault(
            key, {"law_code": key, "total": 0, "helpful": 0, "unhelpful": 0}
        )
        bucket["total"] += n
        total += n
        if feedback == "helpful":
            helpful += n
            bucket["helpful"] += n
        elif feedback == "unhelpful":
            unhelpful += n
            bucket["unhelpful"] += n
        else:
            unrated += n

    by_law = []
    for bucket in buckets.values():
        rated = bucket["helpful"] + bucket["unhelpful"]
        bucket["helpful_ratio"] = (
            round(bucket["helpful"] / rated, 3) if rated else 0.0
        )
        by_law.append(bucket)
    by_law.sort(key=lambda item: (-item["total"], item["law_code"]))

    prompt_rows = await session.execute(
        select(LawQaRecord.prompt_version, LawQaRecord.feedback, func.count())
        .where(*conditions)
        .group_by(LawQaRecord.prompt_version, LawQaRecord.feedback)
    )
    prompt_buckets: dict[str, dict] = {}
    for prompt_version, feedback, count in prompt_rows:
        bucket = prompt_buckets.setdefault(
            prompt_version or "",
            {"prompt_version": prompt_version or "", "total": 0, "helpful": 0, "unhelpful": 0},
        )
        n = int(count or 0)
        bucket["total"] += n
        if feedback == "helpful":
            bucket["helpful"] += n
        elif feedback == "unhelpful":
            bucket["unhelpful"] += n

    by_prompt = []
    for bucket in prompt_buckets.values():
        rated = bucket["helpful"] + bucket["unhelpful"]
        bucket["helpful_ratio"] = (
            round(bucket["helpful"] / rated, 3) if rated else 0.0
        )
        by_prompt.append(bucket)
    by_prompt.sort(key=lambda item: (-item["total"], item["prompt_version"]))

    # 差评原因分布：只统计差评记录，空代码归入「未注明原因」
    reason_rows = await session.execute(
        select(LawQaRecord.feedback_reason, func.count())
        .where(*conditions, LawQaRecord.feedback == "unhelpful")
        .group_by(LawQaRecord.feedback_reason)
    )
    by_reason = [
        {
            "reason": reason or "",
            "label": FEEDBACK_REASONS.get(reason or "", FEEDBACK_REASON_UNSPECIFIED),
            "count": int(count or 0),
        }
        for reason, count in reason_rows
    ]
    by_reason.sort(key=lambda item: (-item["count"], item["reason"]))

    rated = helpful + unhelpful
    return {
        "total": total,
        "helpful": helpful,
        "unhelpful": unhelpful,
        "unrated": unrated,
        "helpful_ratio": round(helpful / rated, 3) if rated else 0.0,
        "by_law": by_law,
        "by_prompt": by_prompt,
        "by_reason": by_reason,
    }


async def delete_session(
    session: AsyncSession, tenant_id: str, session_id: str
) -> int:
    """删除整段会话的全部问答记录，返回删除条数；不存在返回 0。

    与单条删除同一口径：硬删除、审计由调用方写入、不入归档；
    按留存期的大批量清理仍走 [qa_retention.purge_records](qa_retention.py)。
    """
    result = await session.execute(
        delete(LawQaRecord)
        .where(
            LawQaRecord.tenant_id == tenant_id,
            LawQaRecord.session_id == session_id,
        )
        .execution_options(synchronize_session=False)
    )
    # 会话标题覆盖随会话一并清理，避免删除后重建同名会话时标题「复活」
    await session.execute(
        delete(LawQaSessionTitle)
        .where(
            LawQaSessionTitle.tenant_id == tenant_id,
            LawQaSessionTitle.session_id == session_id,
        )
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return int(result.rowcount or 0)


async def get_record(
    session: AsyncSession, tenant_id: str, record_id: str
) -> LawQaRecord | None:
    item = await session.get(LawQaRecord, record_id)
    if item is None or item.tenant_id != tenant_id:
        return None
    return item


async def delete_record(
    session: AsyncSession, tenant_id: str, record_id: str
) -> LawQaRecord | None:
    """删除一条问答记录，返回被删记录快照（供审计）；不存在或跨租户返回 None。

    单条删除是用户的显式动作，不入归档、审计由调用方写入；按留存期的大批量
    清理走 [qa_retention.purge_records](qa_retention.py)（删除前先归档）。
    """
    item = await get_record(session, tenant_id, record_id)
    if item is None:
        return None
    await session.delete(item)
    await session.commit()
    return item


def report_markdown(item: LawQaRecord) -> str:
    """导出问答记录：提问、结论、依据与元信息，便于评审留档。"""
    result = item.result or {}
    lines = [
        "# 法规问答记录",
        "",
        "## 提问",
        "",
        item.question,
        "",
        "## 结论",
        "",
    ]
    if item.status == "answered":
        lines.append(result.get("conclusion") or "（无结论）")
        lines.append("")
        basis = result.get("basis") or []
        if basis:
            lines += ["## 依据", ""]
            for entry in basis:
                lines.append(
                    f"- {entry.get('article_no', '')}《{entry.get('law_name', '')}》："
                    f"{entry.get('quote', '')}"
                )
                if entry.get("reason"):
                    lines.append(f"  - {entry['reason']}")
            lines.append("")
        for title, key in (("适用条件", "conditions"), ("例外", "exceptions"), ("建议", "advice")):
            value = (result.get(key) or "").strip()
            if value:
                lines += [f"## {title}", "", value, ""]
    else:
        lines += [f"拒答：{item.refusal_reason or '未检索到可支撑结论的条文'}", ""]

    retrieved_label = (
        "、".join(
            entry.get("article_no", "") for entry in (result.get("retrieved") or [])
        )
        or "—"
    )
    lines += [
        "## 元信息",
        "",
        f"- 记录编号：{item.id}",
        f"- 法规范围：{item.law_code or '全部法规'}",
        f"- 状态：{'已给出结论' if item.status == 'answered' else '拒答'}",
        f"- 置信度：{result.get('confidence', 0)}",
        f"- Prompt：{result.get('prompt_version', '')}",
        f"- 召回条号：{retrieved_label}",
        f"- 记录人：{item.created_by or '—'}",
        f"- 生成时间：{item.created_at.strftime('%Y-%m-%d %H:%M UTC') if item.created_at else '—'}",
        "",
    ]
    return "\n".join(lines)


def session_report_markdown(records: list[LawQaRecord]) -> str:
    """导出整段多轮会话：会话信息 + 逐轮提问、结论/拒答、依据与记录元信息。

    `records` 需按时间升序；空列表由调用方先行 404，不在此处兜底。
    """
    first, last = records[0], records[-1]
    lines = [
        "# 法规问答会话",
        "",
        "## 会话信息",
        "",
        f"- 会话编号：{first.session_id}",
        f"- 法规范围：{first.law_code or '全部法规'}",
        f"- 轮次：{len(records)}",
        f"- 记录人：{first.created_by or '—'}",
        (
            "- 最近更新："
            f"{last.created_at.strftime('%Y-%m-%d %H:%M UTC') if last.created_at else '—'}"
        ),
        "",
    ]
    for index, item in enumerate(records, start=1):
        result = item.result or {}
        lines += [f"## 第 {index} 轮", "", f"**提问**：{item.question}", ""]
        if item.status == "answered":
            lines += [f"**结论**：{result.get('conclusion') or '（无结论）'}", ""]
            basis = result.get("basis") or []
            if basis:
                lines.append("**依据**：")
                for entry in basis:
                    lines.append(
                        f"- {entry.get('article_no', '')}"
                        f"《{entry.get('law_name', '')}》：{entry.get('quote', '')}"
                    )
                lines.append("")
            for title, key in (
                ("适用条件", "conditions"),
                ("例外", "exceptions"),
                ("建议", "advice"),
            ):
                value = (result.get(key) or "").strip()
                if value:
                    lines += [f"**{title}**：{value}", ""]
        else:
            lines += [f"**拒答**：{item.refusal_reason or '未检索到可支撑结论的条文'}", ""]
        lines += [
            (
                f"- 记录编号：{item.id} · "
                f"状态：{'已给出结论' if item.status == 'answered' else '拒答'} · "
                f"置信度：{result.get('confidence', 0)}"
            ),
            "",
        ]
    return "\n".join(lines)
