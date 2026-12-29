"""整改闭环：任务创建、状态机流转、会签、复验与逾期统计。

状态机只允许固定的五步：open → in_progress → pending_review → verified → closed，
驳回从 pending_review 退回 in_progress。每次流转都追加一条事件，不覆盖历史。

会签为可选能力：创建任务时可指定若干审批人与通过人数。配置了审批人后，
approve 不再直接复验通过，而是逐个记录审批意见，达到阈值才置为 verified。
未指定审批人时保持原「单人复验」语义，兼容既有调用方。
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.config import get_settings
from idca.platform.models import (
    RemediationApproval,
    RemediationAttachment,
    RemediationEvent,
    RemediationReopenRequest,
    RemediationTask,
    TenantSettings,
)
from idca.platform.storage import LocalStorage, sha256_of

logger = logging.getLogger(__name__)

STATUSES = ("open", "in_progress", "pending_review", "verified", "closed")
SOURCES = ("manual", "review", "dpia", "incident")
# action -> (允许的起始状态, 目标状态)
TRANSITIONS: dict[str, tuple[str, str]] = {
    "start": ("open", "in_progress"),
    "submit": ("in_progress", "pending_review"),
    "approve": ("pending_review", "verified"),
    "reject": ("pending_review", "in_progress"),
    "close": ("verified", "closed"),
    "reopen": ("closed", "open"),
}
ACTION_LABEL = {
    "create": "创建任务",
    "start": "开始处理",
    "submit": "提交复验",
    "approve": "复验通过",
    "countersign": "会签通过",
    "reject": "驳回整改",
    "close": "关闭任务",
    "reopen": "重开任务",
}
DECISION_LABEL = {
    "pending": "待审批",
    "approved": "已通过",
    "rejected": "已驳回",
}
MAX_APPROVERS = 10
# 自动会签人按此三档严重程度配置（与规则/任务的 severity 取值一致）
APPROVER_SEVERITIES = ("high", "medium", "low")
# 整改附件只接受常见材料格式，避免把可执行文件当证据收进来
ALLOWED_ATTACHMENT_EXTENSIONS = frozenset(
    {".pdf", ".doc", ".docx", ".txt", ".md", ".png", ".jpg", ".jpeg", ".xlsx", ".xls", ".zip"}
)


class NotApproverError(ValueError):
    """当前用户不在任务会签名单内。"""


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _email(value: str) -> str:
    return (value or "").strip().lower()


def normalize_approvers(approvers: list[str] | None) -> list[str]:
    """去空、去重并统一小写；保持输入顺序，超过上限直接报错。"""
    result: list[str] = []
    for raw in approvers or []:
        value = _email(raw)
        if value and value not in result:
            result.append(value)
    if len(result) > MAX_APPROVERS:
        raise ValueError(f"会签人最多 {MAX_APPROVERS} 位")
    return result


def normalize_threshold(approvers: list[str], threshold: int | None) -> int:
    """通过人数默认等于会签人数；有会签人时不得超出人数范围。"""
    if not approvers:
        return 1
    value = len(approvers) if threshold is None else int(threshold)
    if value < 1 or value > len(approvers):
        raise ValueError(f"通过人数需在 1~{len(approvers)} 之间")
    return value


def default_approvers(severity: str, raw: str | None = None) -> list[str]:
    """按严重程度从配置取会签人；未配置、非法 JSON 或类型不符均返回空列表。"""
    text = (raw if raw is not None else get_settings().remediation_approvers_by_severity) or ""
    text = text.strip()
    if not text:
        return []
    try:
        mapping = json.loads(text)
    except json.JSONDecodeError:
        logger.warning("remediation_approvers_by_severity 不是合法 JSON，已忽略")
        return []
    if not isinstance(mapping, dict):
        logger.warning("remediation_approvers_by_severity 需为对象，已忽略")
        return []
    value = mapping.get((severity or "").strip().lower()) or []
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        logger.warning("remediation_approvers_by_severity 的 %s 取值需为数组", severity)
        return []
    try:
        return normalize_approvers([str(item) for item in value])
    except ValueError as exc:
        logger.warning("remediation_approvers_by_severity 的 %s 配置无效：%s", severity, exc)
        return []


async def _auto_approvers(
    session: AsyncSession, tenant_id: str, severity: str
) -> list[str]:
    """未显式指定会签人时的自动带出：租户配置优先（整表替换），否则回落全局配置。"""
    row = await session.scalar(
        select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
    )
    raw = row.remediation_approvers_by_severity if row is not None else None
    if not isinstance(raw, dict):
        return default_approvers(severity)
    value = raw.get((severity or "").strip().lower()) or []
    # 与全局配置一致：单字符串按逗号分隔，其他类型视为非法、不自动带出
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        logger.warning("租户自动会签人的 %s 取值需为数组", severity)
        return []
    try:
        return normalize_approvers([str(item) for item in value])
    except ValueError as exc:
        logger.warning("租户自动会签人配置无效：%s", exc)
        return []


def is_overdue(item: RemediationTask, now: datetime | None = None) -> bool:
    """已复验/关闭的任务不再算逾期。"""
    if item.due_at is None or item.status in {"verified", "closed"}:
        return False
    return _aware(item.due_at) < (now or datetime.now(UTC))


def _build_approval_rows(item: RemediationTask) -> list[RemediationApproval]:
    return [
        RemediationApproval(
            tenant_id=item.tenant_id,
            task_id=item.id,
            approver_email=email,
            decision="pending",
        )
        for email in normalize_approvers(item.approvers)
    ]


async def list_approvals(
    session: AsyncSession, tenant_id: str, task_id: str
) -> list[RemediationApproval]:
    rows = await session.scalars(
        select(RemediationApproval)
        .where(
            RemediationApproval.tenant_id == tenant_id,
            RemediationApproval.task_id == task_id,
        )
        .order_by(RemediationApproval.created_at.asc(), RemediationApproval.id.asc())
    )
    return list(rows)


async def create_task(
    session: AsyncSession,
    *,
    tenant_id: str,
    created_by: str,
    title: str,
    source: str = "manual",
    source_id: str = "",
    finding_id: str = "",
    severity: str = "medium",
    owner_email: str = "",
    due_at: datetime | None = None,
    description: str = "",
    approvers: list[str] | None = None,
    approval_threshold: int | None = None,
) -> RemediationTask:
    emails = normalize_approvers(approvers)
    auto_filled = False
    if not emails:
        emails = await _auto_approvers(session, tenant_id, severity)
        auto_filled = bool(emails)
    threshold = normalize_threshold(emails, approval_threshold)
    item = RemediationTask(
        tenant_id=tenant_id,
        title=title.strip()[:200],
        source=source,
        source_id=source_id.strip(),
        finding_id=finding_id.strip(),
        severity=severity,
        owner_email=owner_email.strip(),
        due_at=_aware(due_at),
        description=description.strip(),
        approvers=emails,
        approval_threshold=threshold,
        status="open",
        created_by=created_by,
    )
    session.add(item)
    await session.flush()
    if emails:
        session.add_all(_build_approval_rows(item))
    event_note = ""
    if emails:
        suffix = "（按严重程度自动带出）" if auto_filled else ""
        event_note = f"会签人 {len(emails)} 位{suffix}，需 {threshold} 位通过"
    session.add(
        RemediationEvent(
            tenant_id=tenant_id,
            task_id=item.id,
            action="create",
            from_status="",
            to_status="open",
            actor_email=created_by,
            note=event_note,
            # SQLite 的 CURRENT_TIMESTAMP 只到秒，显式写微秒，避免同一秒内的事件乱序
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    await session.refresh(item)
    return item


async def _reset_approvals(session: AsyncSession, item: RemediationTask) -> None:
    """重新提交复验时把会签结论清回待审批；驳回理由仍留在事件日志里。"""
    rows = await list_approvals(session, item.tenant_id, item.id)
    existing = {row.approver_email: row for row in rows}
    for email in normalize_approvers(item.approvers):
        row = existing.get(email)
        if row is None:
            session.add(
                RemediationApproval(
                    tenant_id=item.tenant_id,
                    task_id=item.id,
                    approver_email=email,
                    decision="pending",
                )
            )
            continue
        row.decision = "pending"
        row.note = ""
        row.decided_at = None


def _ensure_approvers(item: RemediationTask) -> list[str]:
    return normalize_approvers(item.approvers)


async def _count_approved(session: AsyncSession, item: RemediationTask) -> int:
    value = await session.scalar(
        select(func.count(RemediationApproval.id)).where(
            RemediationApproval.tenant_id == item.tenant_id,
            RemediationApproval.task_id == item.id,
            RemediationApproval.decision == "approved",
        )
    )
    return int(value or 0)


async def _apply_countersign(
    session: AsyncSession,
    item: RemediationTask,
    *,
    action: str,
    actor_email: str,
    note: str,
) -> tuple[str, str, str]:
    """记录一次会签；返回（事件动作、目标状态、事件说明）。"""
    approvers = _ensure_approvers(item)
    actor = _email(actor_email)
    if actor not in approvers:
        raise NotApproverError("仅会签人可执行该操作")
    expected = "pending_review"
    if item.status != expected:
        raise ValueError(f"当前状态为 {item.status}，不能执行 {ACTION_LABEL[action]}")

    rows = await list_approvals(session, item.tenant_id, item.id)
    current = next((row for row in rows if row.approver_email == actor), None)
    if current is None:
        raise NotApproverError("会签人名单已变更，请刷新后重试")

    threshold = max(1, min(item.approval_threshold or 1, len(approvers)))
    if action == "approve" and current.decision == "approved":
        raise ValueError("您已通过会签，请等待其他审批人")

    now = datetime.now(UTC)
    current.note = note.strip()
    current.decided_at = now
    if action == "reject":
        current.decision = "rejected"
        return "reject", "in_progress", note.strip()

    current.decision = "approved"
    approved = await _count_approved(session, item)
    summary = f"会签 {approved}/{threshold} 通过"
    event_note = summary if not note.strip() else f"{summary}；{note.strip()}"
    if approved >= threshold:
        return "approve", "verified", event_note
    return "countersign", "pending_review", event_note


async def list_tasks(
    session: AsyncSession,
    tenant_id: str,
    *,
    status: str | None = None,
    owner_email: str | None = None,
    source: str | None = None,
    source_id: str | None = None,
    overdue: bool = False,
    reopen_pending: bool = False,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[RemediationTask], int]:
    conditions = [RemediationTask.tenant_id == tenant_id]
    if status:
        conditions.append(RemediationTask.status == status)
    if owner_email:
        conditions.append(RemediationTask.owner_email == owner_email)
    if source:
        conditions.append(RemediationTask.source == source)
    if source_id:
        conditions.append(RemediationTask.source_id == source_id)
    if reopen_pending:
        conditions.append(
            RemediationTask.id.in_(
                select(RemediationReopenRequest.task_id).where(
                    RemediationReopenRequest.tenant_id == tenant_id,
                    RemediationReopenRequest.status == "pending",
                )
            )
        )
    if overdue:
        conditions.append(RemediationTask.due_at.is_not(None))
        conditions.append(RemediationTask.due_at < datetime.now(UTC))
        conditions.append(RemediationTask.status.not_in(("verified", "closed")))
    total = await session.scalar(
        select(func.count()).select_from(RemediationTask).where(*conditions)
    )
    rows = await session.scalars(
        select(RemediationTask)
        .where(*conditions)
        .order_by(
            RemediationTask.due_at.is_(None),
            RemediationTask.due_at,
            RemediationTask.created_at.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    return list(rows), int(total or 0)


async def get_task(
    session: AsyncSession, tenant_id: str, task_id: str
) -> RemediationTask | None:
    item = await session.get(RemediationTask, task_id)
    if item is None or item.tenant_id != tenant_id:
        return None
    return item


async def list_events(
    session: AsyncSession, tenant_id: str, task_id: str, limit: int = 100
) -> list[RemediationEvent]:
    rows = await session.scalars(
        select(RemediationEvent)
        .where(
            RemediationEvent.tenant_id == tenant_id,
            RemediationEvent.task_id == task_id,
        )
        .order_by(RemediationEvent.created_at.asc(), RemediationEvent.id.asc())
        .limit(limit)
    )
    return list(rows)


async def pending_reopen_request(
    session: AsyncSession, tenant_id: str, task_id: str
) -> RemediationReopenRequest | None:
    """该任务当前的待审批重开申请；同一任务最多一条。"""
    return await session.scalar(
        select(RemediationReopenRequest)
        .where(
            RemediationReopenRequest.tenant_id == tenant_id,
            RemediationReopenRequest.task_id == task_id,
            RemediationReopenRequest.status == "pending",
        )
        .order_by(RemediationReopenRequest.created_at.desc())
    )


async def get_reopen_request(
    session: AsyncSession, tenant_id: str, request_id: str
) -> RemediationReopenRequest | None:
    row = await session.get(RemediationReopenRequest, request_id)
    if row is None or row.tenant_id != tenant_id:
        return None
    return row


async def pending_reopen_task_ids(
    session: AsyncSession, tenant_id: str, task_ids: list[str]
) -> set[str]:
    """给定任务中处于待审批重开状态的任务 ID，供列表页标记。"""
    if not task_ids:
        return set()
    rows = await session.scalars(
        select(RemediationReopenRequest.task_id).where(
            RemediationReopenRequest.tenant_id == tenant_id,
            RemediationReopenRequest.task_id.in_(task_ids),
            RemediationReopenRequest.status == "pending",
        )
    )
    return set(rows)


def _ensure_decision_actor(
    request: RemediationReopenRequest, actor_email: str
) -> None:
    """申请人与审批人必须是不同的人；审批权限由接口层的 workflow:write 保证。"""
    actor = _email(actor_email)
    if not actor:
        raise NotApproverError("缺少审批人")
    if actor == _email(request.requested_by):
        raise NotApproverError("申请人不能审批自己的重开申请")


async def approve_reopen_request(
    session: AsyncSession,
    item: RemediationTask,
    request: RemediationReopenRequest,
    *,
    actor_email: str,
    note: str = "",
) -> RemediationTask:
    """通过重开申请：再次校验状态与上限后把任务置回 open，并累计重开次数。"""
    if request.status != "pending":
        raise ValueError("该重开申请已处理")
    if item.status != "closed":
        raise ValueError(f"任务当前状态为 {item.status}，不能重开")
    _ensure_decision_actor(request, actor_email)
    limit = await _reopen_limit(session, item.tenant_id)
    if limit > 0 and (item.reopen_count or 0) >= limit:
        raise ValueError(f"重开次数已达上限 {limit} 次")

    now = datetime.now(UTC)
    request.status = "approved"
    request.decided_by = _email(actor_email)
    request.decided_at = now
    request.decision_note = note.strip()

    previous = item.status
    item.status = "open"
    # 与直接重开一致：重新纳入提醒/升级巡检，累计次数供上限校验与统计
    item.reopen_count = (item.reopen_count or 0) + 1
    item.reminder_sent_at = None
    item.escalated_at = None
    event_note = request.reason
    if note.strip():
        event_note = f"{event_note}；审批意见：{note.strip()}"
    session.add(
        RemediationEvent(
            tenant_id=item.tenant_id,
            task_id=item.id,
            action="reopen",
            from_status=previous,
            to_status="open",
            actor_email=actor_email,
            note=event_note.strip(),
            created_at=now,
        )
    )
    await session.commit()
    await session.refresh(item)
    return item


async def reject_reopen_request(
    session: AsyncSession,
    item: RemediationTask,
    request: RemediationReopenRequest,
    *,
    actor_email: str,
    note: str,
) -> RemediationTask:
    """驳回重开申请：任务保持 closed，仅记录决策与事件。"""
    if not note.strip():
        raise ValueError("驳回重开申请必须填写理由")
    if request.status != "pending":
        raise ValueError("该重开申请已处理")
    if item.status != "closed":
        raise ValueError(f"任务当前状态为 {item.status}，不能处理重开申请")
    _ensure_decision_actor(request, actor_email)

    now = datetime.now(UTC)
    request.status = "rejected"
    request.decided_by = _email(actor_email)
    request.decided_at = now
    request.decision_note = note.strip()
    session.add(
        RemediationEvent(
            tenant_id=item.tenant_id,
            task_id=item.id,
            action="reopen_rejected",
            from_status=item.status,
            to_status=item.status,
            actor_email=actor_email,
            note=note.strip(),
            created_at=now,
        )
    )
    await session.commit()
    await session.refresh(item)
    return item


async def transition(
    session: AsyncSession,
    item: RemediationTask,
    *,
    action: str,
    actor_email: str,
    note: str = "",
) -> RemediationTask:
    """执行一次流转；状态不匹配或驳回未写理由时直接报错。"""
    rule = TRANSITIONS.get(action)
    if rule is None:
        raise ValueError(f"未知操作：{action}")
    expected, target = rule
    if action == "reject" and not note.strip():
        raise ValueError("驳回必须填写理由")
    if action == "reopen" and not note.strip():
        raise ValueError("重开必须填写理由")

    event_action = action
    if action in {"approve", "reject"} and _ensure_approvers(item):
        event_action, target, event_note = await _apply_countersign(
            session, item, action=action, actor_email=actor_email, note=note
        )
    else:
        if item.status != expected:
            raise ValueError(f"当前状态为 {item.status}，不能执行 {ACTION_LABEL[action]}")
        if action == "reopen":
            # 待审批期间不允许再次申请或直接重开，避免同一任务出现多条并行申请
            if (
                await pending_reopen_request(session, item.tenant_id, item.id)
                is not None
            ):
                raise ValueError("该任务已有待审批的重开申请")
            limit = await _reopen_limit(session, item.tenant_id)
            if limit > 0 and (item.reopen_count or 0) >= limit:
                raise ValueError(f"重开次数已达上限 {limit} 次")
            if await reopen_approval_required(session, item.tenant_id):
                # 开启审批时只登记申请：任务保持 closed，通过后才真正重开并累计次数
                session.add(
                    RemediationReopenRequest(
                        tenant_id=item.tenant_id,
                        task_id=item.id,
                        requested_by=_email(actor_email),
                        reason=note.strip(),
                        status="pending",
                    )
                )
                session.add(
                    RemediationEvent(
                        tenant_id=item.tenant_id,
                        task_id=item.id,
                        action="reopen_request",
                        from_status=item.status,
                        to_status=item.status,
                        actor_email=actor_email,
                        note=note.strip(),
                        created_at=datetime.now(UTC),
                    )
                )
                try:
                    await session.commit()
                except IntegrityError as exc:
                    # 部分唯一索引兜底：并发申请同一任务时只有一个能落库（CR-329）
                    await session.rollback()
                    raise ValueError("该任务已有待审批的重开申请") from exc
                await session.refresh(item)
                return item
            # 直接重开：条件更新原子领取（closed→open 且未达上限），并发/重入只成功一次
            conditions = [
                RemediationTask.id == item.id,
                RemediationTask.status == "closed",
            ]
            if limit > 0:
                conditions.append(
                    func.coalesce(RemediationTask.reopen_count, 0) < limit
                )
            claimed = await session.execute(
                update(RemediationTask)
                .where(*conditions)
                .values(
                    status="open",
                    reopen_count=func.coalesce(RemediationTask.reopen_count, 0) + 1,
                    reminder_sent_at=None,
                    escalated_at=None,
                )
            )
            if claimed.rowcount != 1:
                await session.rollback()
                fresh = await session.get(
                    RemediationTask, item.id, populate_existing=True
                )
                if (
                    fresh is not None
                    and limit > 0
                    and (fresh.reopen_count or 0) >= limit
                ):
                    raise ValueError(f"重开次数已达上限 {limit} 次")
                raise ValueError(f"任务状态已变化，不能执行 {ACTION_LABEL[action]}")
            await session.refresh(item)
            session.add(
                RemediationEvent(
                    tenant_id=item.tenant_id,
                    task_id=item.id,
                    action="reopen",
                    from_status="closed",
                    to_status="open",
                    actor_email=actor_email,
                    note=note.strip(),
                    created_at=datetime.now(UTC),
                )
            )
            await session.commit()
            await session.refresh(item)
            return item
        event_note = note.strip()

    previous = item.status
    item.status = target
    if action == "submit":
        await _reset_approvals(session, item)
    if event_action == "approve":
        item.verification_note = event_note.strip()
        item.verified_by = actor_email
        item.verified_at = datetime.now(UTC)
    session.add(
        RemediationEvent(
            tenant_id=item.tenant_id,
            task_id=item.id,
            action=event_action,
            from_status=previous,
            to_status=target,
            actor_email=actor_email,
            note=event_note.strip(),
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    await session.refresh(item)
    return item


def _due_label(value: datetime | None) -> str:
    aware = _aware(value)
    return aware.strftime("%Y-%m-%d %H:%M") if aware else "未设置"


async def update_task(
    session: AsyncSession,
    item: RemediationTask,
    *,
    actor_email: str,
    owner_email: str | None = None,
    due_at: datetime | None = None,
    change_due: bool = False,
    note: str = "",
) -> RemediationTask:
    """转派责任人或调整期限；已复验/已关闭的任务不允许再改。"""
    if item.status in {"verified", "closed"}:
        raise ValueError("已完成或已关闭的任务不能转派或调整期限")

    changes: list[str] = []
    if owner_email is not None:
        new_owner = owner_email.strip()
        if new_owner != (item.owner_email or ""):
            changes.append(
                f"责任人 {(item.owner_email or '未指定')} → {new_owner or '未指定'}"
            )
            item.owner_email = new_owner
    if change_due:
        new_due = _aware(due_at)
        if new_due != _aware(item.due_at):
            changes.append(f"期限 {_due_label(item.due_at)} → {_due_label(new_due)}")
            item.due_at = new_due
    if not changes:
        raise ValueError("没有需要更新的人或期限")

    session.add(
        RemediationEvent(
            tenant_id=item.tenant_id,
            task_id=item.id,
            action="update",
            from_status=item.status,
            to_status=item.status,
            actor_email=actor_email,
            note=note.strip() or "；".join(changes),
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    await session.refresh(item)
    return item


async def stats(session: AsyncSession, tenant_id: str) -> dict:
    rows = await session.execute(
        select(RemediationTask.status, func.count(RemediationTask.id))
        .where(RemediationTask.tenant_id == tenant_id)
        .group_by(RemediationTask.status)
    )
    counts = {status: 0 for status in STATUSES}
    for status, count in rows:
        counts[status] = int(count)
    now = datetime.now(UTC)
    open_status = RemediationTask.status.not_in(("verified", "closed"))
    overdue = await session.scalar(
        select(func.count())
        .select_from(RemediationTask)
        .where(
            RemediationTask.tenant_id == tenant_id,
            RemediationTask.due_at.is_not(None),
            RemediationTask.due_at < now,
            open_status,
        )
    )
    due_soon = await session.scalar(
        select(func.count())
        .select_from(RemediationTask)
        .where(
            RemediationTask.tenant_id == tenant_id,
            RemediationTask.due_at.is_not(None),
            RemediationTask.due_at >= now,
            RemediationTask.due_at <= now + timedelta(hours=24),
            open_status,
        )
    )
    escalated = await session.scalar(
        select(func.count())
        .select_from(RemediationTask)
        .where(
            RemediationTask.tenant_id == tenant_id,
            RemediationTask.escalated_at.is_not(None),
            open_status,
        )
    )
    reopened_row = (
        await session.execute(
            select(
                func.count(RemediationTask.id),
                func.coalesce(func.sum(RemediationTask.reopen_count), 0),
            ).where(
                RemediationTask.tenant_id == tenant_id,
                RemediationTask.reopen_count > 0,
            )
        )
    ).one()
    reopened, reopen_total = reopened_row
    reopen_pending = await session.scalar(
        select(func.count())
        .select_from(RemediationReopenRequest)
        .where(
            RemediationReopenRequest.tenant_id == tenant_id,
            RemediationReopenRequest.status == "pending",
        )
    )
    source_rows = await session.execute(
        select(RemediationTask.source, func.count(RemediationTask.id))
        .where(RemediationTask.tenant_id == tenant_id)
        .group_by(RemediationTask.source)
    )
    by_source = {source: 0 for source in SOURCES}
    for source, count in source_rows:
        by_source[source or "manual"] = int(count)
    return {
        **counts,
        "overdue": int(overdue or 0),
        "due_soon": int(due_soon or 0),
        "escalated": int(escalated or 0),
        "reopened": int(reopened or 0),
        "reopen_total": int(reopen_total or 0),
        "reopen_pending": int(reopen_pending or 0),
        "by_source": by_source,
    }


async def _reopen_limit(session: AsyncSession, tenant_id: str) -> int:
    """生效的重开次数上限：租户级覆盖优先，否则回落全局配置；0 表示不限制。"""
    limit = get_settings().remediation_reopen_limit
    row = await session.scalar(
        select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
    )
    if row is not None and row.remediation_reopen_limit is not None:
        limit = row.remediation_reopen_limit
    return max(0, int(limit))


async def reopen_approval_required(session: AsyncSession, tenant_id: str) -> bool:
    """是否要求重开审批：租户级覆盖优先，否则回落全局配置；默认关闭。"""
    required = get_settings().remediation_reopen_approval
    row = await session.scalar(
        select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
    )
    if row is not None and row.remediation_reopen_approval is not None:
        required = row.remediation_reopen_approval
    return bool(required)


def _attachment_name(filename: str) -> str:
    name = Path(filename or "").name.strip()
    if not name:
        raise ValueError("附件文件名不能为空")
    return name[:255]


async def _attachment_limits(
    session: AsyncSession, tenant_id: str
) -> tuple[int, int]:
    """生效的附件上限（配额 MB、单任务数量）：租户级覆盖优先，否则回落全局配置。"""
    settings = get_settings()
    quota_mb = settings.remediation_attachment_quota_mb
    limit_count = settings.remediation_attachment_limit
    row = await session.scalar(
        select(TenantSettings).where(TenantSettings.tenant_id == tenant_id)
    )
    if row is not None:
        if row.attachment_quota_mb is not None:
            quota_mb = row.attachment_quota_mb
        if row.attachment_limit is not None:
            limit_count = row.attachment_limit
    return quota_mb, limit_count


async def attachment_usage(session: AsyncSession, tenant_id: str) -> dict:
    """租户附件用量与生效上限：件数、字节数与配额占用比。

    用量取 `remediation_attachments` 现存行合计，删除附件即时释放；
    `quota_mb = 0` 表示不限制，此时 `quota_bytes` 与 `usage_ratio` 为 None。
    """
    count, total = (
        await session.execute(
            select(
                func.count(),
                func.coalesce(func.sum(RemediationAttachment.size_bytes), 0),
            ).where(RemediationAttachment.tenant_id == tenant_id)
        )
    ).one()
    quota_mb, limit_count = await _attachment_limits(session, tenant_id)
    used_bytes = int(total or 0)
    quota_bytes = quota_mb * 1024 * 1024 if quota_mb > 0 else None
    return {
        "attachment_count": int(count or 0),
        "used_bytes": used_bytes,
        "quota_mb": quota_mb,
        "quota_bytes": quota_bytes,
        "limit": limit_count,
        "usage_ratio": round(used_bytes / quota_bytes, 4) if quota_bytes else None,
    }


async def add_attachment(
    session: AsyncSession,
    item: RemediationTask,
    *,
    filename: str,
    content_type: str,
    data: bytes,
    uploaded_by: str,
    storage: LocalStorage | None = None,
) -> RemediationAttachment:
    """保存附件：先校验格式与内容，再落盘并写入元信息。"""
    name = _attachment_name(filename)
    extension = Path(name).suffix.lower()
    if extension not in ALLOWED_ATTACHMENT_EXTENSIONS:
        allowed = "、".join(sorted(ALLOWED_ATTACHMENT_EXTENSIONS))
        raise ValueError(f"不支持的附件格式：{extension or '未知'}，允许 {allowed}")
    if not data:
        raise ValueError("附件内容为空")

    quota_mb, limit_count = await _attachment_limits(session, item.tenant_id)
    if limit_count > 0:
        existing = await session.scalar(
            select(func.count())
            .select_from(RemediationAttachment)
            .where(RemediationAttachment.task_id == item.id)
        )
        if int(existing or 0) >= limit_count:
            raise ValueError(f"单个任务附件已达上限 {limit_count} 个，请先删除不再需要的附件")

    if quota_mb > 0:
        used = await session.scalar(
            select(func.coalesce(func.sum(RemediationAttachment.size_bytes), 0)).where(
                RemediationAttachment.tenant_id == item.tenant_id
            )
        )
        limit = quota_mb * 1024 * 1024
        if int(used or 0) + len(data) > limit:
            used_mb = int(used or 0) / (1024 * 1024)
            raise ValueError(
                f"租户附件配额不足：上限 {quota_mb} MB，已用 {used_mb:.1f} MB"
            )

    attachment = RemediationAttachment(
        tenant_id=item.tenant_id,
        task_id=item.id,
        filename=name,
        content_type=content_type or "",
        size_bytes=len(data),
        sha256=sha256_of(data),
        uploaded_by=uploaded_by,
    )
    session.add(attachment)
    await session.flush()
    store = storage or LocalStorage()
    # 每个附件独立目录，避免同名文件互相覆盖
    attachment.storage_path = str(
        store.save(
            item.tenant_id,
            f"remediation-{item.id}/{attachment.id}",
            name,
            data,
        )
    )
    await session.commit()
    await session.refresh(attachment)
    return attachment


async def list_attachments(
    session: AsyncSession, tenant_id: str, task_id: str
) -> list[RemediationAttachment]:
    rows = await session.scalars(
        select(RemediationAttachment)
        .where(
            RemediationAttachment.tenant_id == tenant_id,
            RemediationAttachment.task_id == task_id,
        )
        .order_by(
            RemediationAttachment.created_at.asc(), RemediationAttachment.id.asc()
        )
    )
    return list(rows)


async def get_attachment(
    session: AsyncSession, tenant_id: str, task_id: str, attachment_id: str
) -> RemediationAttachment | None:
    item = await session.get(RemediationAttachment, attachment_id)
    if (
        item is None
        or item.tenant_id != tenant_id
        or item.task_id != task_id
    ):
        return None
    return item


async def delete_attachment(
    session: AsyncSession, attachment: RemediationAttachment
) -> None:
    """删除附件记录；文件已不在磁盘时不阻断删除。"""
    path = attachment.storage_path
    await session.delete(attachment)
    await session.commit()
    if path:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass
