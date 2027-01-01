"""法规更新复查提示：精确引用影响的生成/刷新、列表、负责人动作与撤回联动。

提示建立在只读影响清单 ``impact.build_impact`` 之上：同一更新单对同一租户的每个
受影响审查只保留一条提示（唯一约束 + 查询合并），合并该审查的全部匹配 finding、
规则摘要与关联整改任务负责人。整个流程不修改审查、finding、整改任务或更新单。

状态机：
- ``open`` / ``snoozed``：可被重新生成时刷新派生字段（保留状态/备注/动作信息），
  也可被负责人再次处理；
- ``review_scheduled`` / ``no_action``：负责人一次性终态，生成时跳过、动作返回 409；
- ``withdrawn``：更新单被弃用或回滚时，跨租户把 open / snoozed 改为该状态，
  终态保持不变。

动作按负责人限制：``assignee_emails``（关联整改任务负责人）非空时，只有负责人邮箱
命中（大小写不敏感）的成员或超级管理员可处理，其余 403；未指定负责人（无关联任务或
任务无负责人）时回退为同时具备 law:read + review:read + workflow:write 的成员可处理。

写审计但不写 note 原文：生成 ``law_impact_notices_generated``、
动作 ``law_impact_notice_action``、逐租户撤回 ``law_impact_notices_withdrawn``。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.law import impact as impact_service
from idca.platform.audit import AuditContext, record_audit
from idca.platform.errors import (
    AppError,
    ForbiddenError,
    InvalidPayloadError,
    NotFoundError,
)
from idca.platform.models import LawCorpusUpdate, LawImpactNotice

# 提示状态
NOTICE_OPEN = "open"
NOTICE_REVIEW_SCHEDULED = "review_scheduled"
NOTICE_NO_ACTION = "no_action"
NOTICE_SNOOZED = "snoozed"
NOTICE_WITHDRAWN = "withdrawn"

# 可刷新、可继续处理、可被撤回的状态
ACTIVE_NOTICE_STATUSES: frozenset[str] = frozenset({NOTICE_OPEN, NOTICE_SNOOZED})
# 负责人一次性终态（含撤回）：生成时跳过、不可再动作
TERMINAL_NOTICE_STATUSES: frozenset[str] = frozenset(
    {NOTICE_REVIEW_SCHEDULED, NOTICE_NO_ACTION, NOTICE_WITHDRAWN}
)
# 更新单已弃用 / 已回滚：不能再生成提示，提示不可再动作
WITHDRAWN_UPDATE_STATUSES: frozenset[str] = frozenset({"discarded", "rolled_back"})

ACTION_SCHEDULE_REVIEW = "schedule_review"
ACTION_NO_ACTION = "no_action"
ACTION_SNOOZE = "snooze"
NOTICE_ACTIONS: frozenset[str] = frozenset(
    {ACTION_SCHEDULE_REVIEW, ACTION_NO_ACTION, ACTION_SNOOZE}
)

NOTE_MAX_LENGTH = 1000

# 审计事件名
EVENT_GENERATED = "law_impact_notices_generated"
EVENT_ACTION = "law_impact_notice_action"
EVENT_WITHDRAWN = "law_impact_notices_withdrawn"

# 撤回原因：由四条成功变为 discarded / rolled_back 的路径传入
REASON_APPROVAL_REJECTED = "approval_rejected"
REASON_DISCARDED = "discarded"
REASON_ROLLED_BACK = "rolled_back"
REASON_COUNTERSIGN_ROLLED_BACK = "countersign_rolled_back"

# 生成时可刷新的派生字段（按其存储形态比较）
_DERIVED_FIELDS: tuple[str, ...] = (
    "law_code",
    "document_filename",
    "finding_ids",
    "task_ids",
    "rule_summaries",
    "assignee_emails",
)


class ImpactNoticeConflictError(AppError):
    """复查提示状态冲突：更新单已弃用/回滚或提示已终态/已撤回（409）。"""

    code = 1016
    status_code = 409
    message = "复查提示当前状态不能执行该操作"


def _as_text(value: Any) -> str:
    return "" if value is None else str(value)


def _as_utc(value: datetime | None) -> datetime | None:
    """SQLite 读回的 naive 时间按 UTC 处理；带时区的统一换算到 UTC。"""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _derived_from_review(
    review_payload: dict, tasks: list[dict], law_code: str
) -> dict:
    """把一个受影响审查的影响清单结果合并成提示派生字段。

    - ``finding_ids`` 保持影响清单的匹配顺序；
    - ``rule_summaries`` 按 finding 顺序对 ``(rule_id, article, rule_name)`` 去重；
    - ``task_ids`` 保持影响清单的任务排序；
    - ``assignee_emails`` 取这些任务非空 owner_email 的唯一值（保持顺序）。
    """
    matched = review_payload.get("matched_findings") or []
    finding_ids = [_as_text(item.get("finding_id")) for item in matched]
    rule_summaries: list[dict] = []
    seen_rules: set[tuple[str, str, str]] = set()
    for item in matched:
        rule_id = _as_text(item.get("rule_id"))
        rule_name = _as_text(item.get("rule_name"))
        article = _as_text(item.get("article"))
        key = (rule_id, article, rule_name)
        if key in seen_rules:
            continue
        seen_rules.add(key)
        rule_summaries.append(
            {"rule_id": rule_id, "rule_name": rule_name, "article": article}
        )
    task_ids: list[str] = []
    assignee_emails: list[str] = []
    for task in tasks:
        task_id = _as_text(task.get("task_id"))
        if task_id:
            task_ids.append(task_id)
        owner = _as_text(task.get("owner_email")).strip()
        if owner and owner not in assignee_emails:
            assignee_emails.append(owner)
    return {
        "law_code": law_code,
        "document_filename": _as_text(review_payload.get("document_filename")),
        "finding_ids": finding_ids,
        "task_ids": task_ids,
        "rule_summaries": rule_summaries,
        "assignee_emails": assignee_emails,
    }


def _derived_changed(row: LawImpactNotice, derived: dict) -> bool:
    for field in _DERIVED_FIELDS:
        stored = getattr(row, field)
        if field in {"finding_ids", "task_ids", "rule_summaries", "assignee_emails"}:
            stored = stored if isinstance(stored, list) else []
        else:
            stored = _as_text(stored)
        if stored != derived[field]:
            return True
    return False


async def _generate_once(
    session: AsyncSession,
    item: LawCorpusUpdate,
    *,
    tenant_id: str,
    actor_email: str,
) -> dict:
    update_id = item.id
    impact = await impact_service.build_impact(session, item, tenant_id)
    law_code = _as_text(impact.get("law_code"))
    tasks_by_review: dict[str, list[dict]] = {}
    for task in impact.get("tasks") or []:
        tasks_by_review.setdefault(_as_text(task.get("review_id")), []).append(task)

    existing_rows = list(
        await session.scalars(
            select(LawImpactNotice)
            .where(
                LawImpactNotice.tenant_id == tenant_id,
                LawImpactNotice.update_id == update_id,
            )
            .execution_options(populate_existing=True)
        )
    )
    existing_by_review = {row.review_id: row for row in existing_rows}

    created = refreshed = unchanged = skipped = 0
    now = datetime.now(UTC)
    for review in impact.get("reviews") or []:
        review_id = _as_text(review.get("review_id"))
        if not review_id:
            continue
        derived = _derived_from_review(
            review, tasks_by_review.get(review_id, []), law_code
        )
        row = existing_by_review.get(review_id)
        if row is None:
            session.add(
                LawImpactNotice(
                    tenant_id=tenant_id,
                    update_id=update_id,
                    review_id=review_id,
                    status=NOTICE_OPEN,
                    created_by=actor_email,
                    created_at=now,
                    updated_at=now,
                    **derived,
                )
            )
            created += 1
            continue
        # 终态（已安排复查 / 无需处理 / 已撤回）不重开、不改动
        if _as_text(row.status) not in ACTIVE_NOTICE_STATUSES:
            skipped += 1
            continue
        if _derived_changed(row, derived):
            for field, value in derived.items():
                setattr(row, field, value)
            row.updated_at = now
            refreshed += 1
        else:
            unchanged += 1

    await session.commit()
    return {
        "update_id": update_id,
        "law_code": law_code,
        "created": created,
        "refreshed": refreshed,
        "unchanged": unchanged,
        "skipped": skipped,
    }


async def generate_notices(
    session: AsyncSession,
    item: LawCorpusUpdate,
    *,
    tenant_id: str,
    actor_email: str,
) -> dict:
    """按当前租户精确影响清单生成/刷新提示；返回计数与 update_id/law_code。

    已存在同 (tenant, update, review) 时：open / snoozed 仅在派生字段变化时刷新
    （保留 status/note/acted_by/acted_at/remind_at），否则计 unchanged；
    review_scheduled / no_action / withdrawn 跳过且不改动。并发插入由唯一约束兜底，
    冲突回滚后重查一次按已有记录合并。
    """
    update_id = item.id
    for attempt in range(2):
        try:
            return await _generate_once(
                session, item, tenant_id=tenant_id, actor_email=actor_email
            )
        except IntegrityError:
            await session.rollback()
            if attempt == 1:
                raise
            fresh = await session.get(LawCorpusUpdate, update_id)
            if fresh is None:
                raise
            item = fresh
    raise RuntimeError("unreachable")  # pragma: no cover


async def list_update_notices(
    session: AsyncSession, tenant_id: str, update_id: str
) -> list[LawImpactNotice]:
    """当前租户某更新单的全部提示，按 created_at desc, id desc 排序。"""
    rows = await session.scalars(
        select(LawImpactNotice)
        .where(
            LawImpactNotice.tenant_id == tenant_id,
            LawImpactNotice.update_id == update_id,
        )
        .order_by(LawImpactNotice.created_at.desc(), LawImpactNotice.id.desc())
        .execution_options(populate_existing=True)
    )
    return list(rows)


async def list_notices(
    session: AsyncSession,
    tenant_id: str,
    *,
    update_id: str = "",
    scope: str = "active",
    limit: int = 20,
    offset: int = 0,
    now: datetime | None = None,
) -> tuple[list[LawImpactNotice], int]:
    """当前租户提示列表；scope=active 仅待处理与已到提醒时间的稍后提醒。"""
    conditions = [LawImpactNotice.tenant_id == tenant_id]
    if update_id:
        conditions.append(LawImpactNotice.update_id == update_id)
    if scope != "all":
        moment = now or datetime.now(UTC)
        conditions.append(
            or_(
                LawImpactNotice.status == NOTICE_OPEN,
                and_(
                    LawImpactNotice.status == NOTICE_SNOOZED,
                    or_(
                        LawImpactNotice.remind_at.is_(None),
                        LawImpactNotice.remind_at <= moment,
                    ),
                ),
            )
        )
    total = await session.scalar(
        select(func.count()).select_from(LawImpactNotice).where(*conditions)
    )
    rows = list(
        await session.scalars(
            select(LawImpactNotice)
            .where(*conditions)
            .order_by(LawImpactNotice.created_at.desc(), LawImpactNotice.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    return rows, int(total or 0)


async def serialize_notices(
    session: AsyncSession, notices: list[LawImpactNotice]
) -> list[dict]:
    """批量装配响应载荷：法规名称与版本等从当前 LawCorpusUpdate 反查。"""
    update_ids = {row.update_id for row in notices if row.update_id}
    updates: dict[str, LawCorpusUpdate] = {}
    if update_ids:
        rows = await session.scalars(
            select(LawCorpusUpdate).where(LawCorpusUpdate.id.in_(update_ids))
        )
        updates = {row.id: row for row in rows}
    return [notice_payload(row, updates.get(row.update_id)) for row in notices]


def notice_payload(
    notice: LawImpactNotice, update: LawCorpusUpdate | None = None
) -> dict:
    """单条提示的响应载荷；时间统一为 UTC aware，SQLite naive 按 UTC 处理。"""
    rules: list[dict] = []
    for entry in notice.rule_summaries or []:
        if not isinstance(entry, dict):
            continue
        rules.append(
            {
                "rule_id": _as_text(entry.get("rule_id")),
                "rule_name": _as_text(entry.get("rule_name")),
                "article": _as_text(entry.get("article")),
            }
        )
    return {
        "id": notice.id,
        "update_id": notice.update_id,
        "law_code": _as_text(notice.law_code),
        "law_name": _as_text(getattr(update, "law_name", "")) if update else "",
        "corpus_version": (
            _as_text(getattr(update, "corpus_version", "")) if update else ""
        ),
        "previous_version": (
            _as_text(getattr(update, "previous_version", "")) if update else ""
        ),
        "update_status": _as_text(getattr(update, "status", "")) if update else "",
        "review_id": notice.review_id,
        "document_filename": _as_text(notice.document_filename),
        "finding_ids": list(notice.finding_ids or []),
        "task_ids": list(notice.task_ids or []),
        "rule_summaries": rules,
        "assignee_emails": list(notice.assignee_emails or []),
        "status": _as_text(notice.status),
        "note": _as_text(notice.note),
        "acted_by": _as_text(notice.acted_by),
        "acted_at": _as_utc(notice.acted_at),
        "remind_at": _as_utc(notice.remind_at),
        "created_by": _as_text(notice.created_by),
        "created_at": _as_utc(notice.created_at),
        "updated_at": _as_utc(notice.updated_at),
    }


async def get_notice(
    session: AsyncSession, tenant_id: str, notice_id: str
) -> LawImpactNotice:
    """按当前租户取提示；不存在或跨租户统一 404。"""
    notice = await session.scalar(
        select(LawImpactNotice)
        .where(
            LawImpactNotice.id == notice_id,
            LawImpactNotice.tenant_id == tenant_id,
        )
        .execution_options(populate_existing=True)
    )
    if notice is None:
        raise NotFoundError("复查提示不存在")
    return notice


async def read_notice_payload(
    session: AsyncSession, notice: LawImpactNotice
) -> dict:
    """单条提示响应载荷：从当前 LawCorpusUpdate 反查法规名称与语料版本。"""
    update = await session.get(LawCorpusUpdate, notice.update_id)
    return notice_payload(notice, update)


def notice_assignees(notice: LawImpactNotice) -> list[str]:
    """提示的负责人邮箱列表（去首尾空白、跳过空值，保持存储顺序）。"""
    raw = notice.assignee_emails if isinstance(notice.assignee_emails, list) else []
    return [text for item in raw if (text := _as_text(item).strip())]


def is_notice_assignee(notice: LawImpactNotice, email: str) -> bool:
    """操作者邮箱是否属于提示负责人（大小写与首尾空白不敏感）。"""
    target = (email or "").strip().lower()
    if not target:
        return False
    return any(item.lower() == target for item in notice_assignees(notice))


async def act_on_notice(
    session: AsyncSession,
    *,
    tenant_id: str,
    notice_id: str,
    action: str,
    note: str = "",
    remind_at: datetime | None = None,
    actor_email: str = "",
    actor_is_superuser: bool = False,
) -> LawImpactNotice:
    """负责人对提示做一次性动作；仅写提示行自身字段，不改其他业务表。

    更新单已弃用/已回滚、提示已撤回或已终态（review_scheduled / no_action）→ 409；
    提示指定了负责人而操作者不在其中（且非超级管理员）→ 403；
    no_action 需非空说明、snooze 需晚于当前 UTC 的提醒时间，否则 422。
    """
    notice = await get_notice(session, tenant_id, notice_id)
    update = await session.get(LawCorpusUpdate, notice.update_id)
    if update is None or _as_text(update.status) in WITHDRAWN_UPDATE_STATUSES:
        raise ImpactNoticeConflictError("更新单已弃用或已回滚，复查提示不可再操作")
    if _as_text(notice.status) in TERMINAL_NOTICE_STATUSES:
        raise ImpactNoticeConflictError("复查提示已处理或已撤回，不可重复操作")
    # 负责人限制：指定了负责人时只有负责人可处理；未指定负责人时回退为具备权限的
    # 成员处理；超级管理员与权限校验一致地放行。
    if (
        notice_assignees(notice)
        and not actor_is_superuser
        and not is_notice_assignee(notice, actor_email)
    ):
        raise ForbiddenError("仅复查提示的负责人可处理该提示")
    if action not in NOTICE_ACTIONS:
        raise InvalidPayloadError("不支持的复查提示处理动作")

    now = datetime.now(UTC)
    text = (note or "").strip()
    if len(text) > NOTE_MAX_LENGTH:
        raise InvalidPayloadError(f"说明不能超过 {NOTE_MAX_LENGTH} 字")

    remind_value: datetime | None = None
    if action == ACTION_SCHEDULE_REVIEW:
        status = NOTICE_REVIEW_SCHEDULED
    elif action == ACTION_NO_ACTION:
        if not text:
            raise InvalidPayloadError("无需处理必须填写说明")
        status = NOTICE_NO_ACTION
    else:  # snooze
        if remind_at is None:
            raise InvalidPayloadError("稍后提醒必须提供提醒时间")
        remind_value = _as_utc(remind_at)
        if remind_value is None or remind_value <= now:
            raise InvalidPayloadError("提醒时间必须晚于当前时间")
        status = NOTICE_SNOOZED

    notice.status = status
    notice.note = text
    notice.acted_by = actor_email
    notice.acted_at = now
    notice.remind_at = remind_value
    notice.updated_at = now
    await session.commit()
    await session.refresh(notice)
    return notice


def action_audit_detail(notice: LawImpactNotice, action: str) -> dict:
    """动作审计明细：只记元数据与长度，绝不包含 note 原文。"""
    text = _as_text(notice.note).strip()
    detail: dict[str, Any] = {
        "notice_id": notice.id,
        "update_id": notice.update_id,
        "review_id": notice.review_id,
        "action": action,
        "status": _as_text(notice.status),
        "has_note": bool(text),
        "note_chars": len(text),
    }
    remind = _as_utc(notice.remind_at)
    if remind is not None:
        detail["remind_at"] = remind.isoformat()
    return detail


async def withdraw_update_notices(
    session: AsyncSession,
    item: LawCorpusUpdate,
    *,
    actor_email: str = "",
    actor_id: str = "",
    reason: str = REASON_DISCARDED,
    context: AuditContext | None = None,
) -> int:
    """更新单真正变为 discarded / rolled_back 时，跨全部租户撤回未处理提示。

    只把 open / snoozed 改为 withdrawn（终态与已撤回不动），清空 remind_at、
    记录操作人与时间；按每个受影响租户分别写 ``law_impact_notices_withdrawn``
    审计（无提示的租户不写）。无受影响提示时不写审计、返回 0。
    """
    update_id = item.id
    law_code = _as_text(item.law_code)
    rows = list(
        await session.scalars(
            select(LawImpactNotice)
            .where(
                LawImpactNotice.update_id == update_id,
                LawImpactNotice.status.in_(tuple(sorted(ACTIVE_NOTICE_STATUSES))),
            )
            .order_by(LawImpactNotice.tenant_id.asc(), LawImpactNotice.id.asc())
            .execution_options(populate_existing=True)
        )
    )
    if not rows:
        return 0

    now = datetime.now(UTC)
    actor = actor_email or "system"
    counts: dict[str, int] = {}
    for row in rows:
        row.status = NOTICE_WITHDRAWN
        row.acted_by = actor
        row.acted_at = now
        row.remind_at = None
        row.updated_at = now
        counts[row.tenant_id] = counts.get(row.tenant_id, 0) + 1
    await session.commit()

    for tenant_id in sorted(counts):
        await record_audit(
            session,
            event=EVENT_WITHDRAWN,
            context=context,
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_email=actor_email,
            detail={
                "update_id": update_id,
                "law_code": law_code,
                "reason": reason,
                "count": counts[tenant_id],
            },
        )
    return len(rows)
