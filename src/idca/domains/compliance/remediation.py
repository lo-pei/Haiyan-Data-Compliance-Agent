"""整改闭环：任务创建、状态机流转、复验与逾期统计。

状态机只允许固定的五步：open → in_progress → pending_review → verified → closed，
驳回从 pending_review 退回 in_progress。每次流转都追加一条事件，不覆盖历史。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import RemediationEvent, RemediationTask

STATUSES = ("open", "in_progress", "pending_review", "verified", "closed")
# action -> (允许的起始状态, 目标状态)
TRANSITIONS: dict[str, tuple[str, str]] = {
    "start": ("open", "in_progress"),
    "submit": ("in_progress", "pending_review"),
    "approve": ("pending_review", "verified"),
    "reject": ("pending_review", "in_progress"),
    "close": ("verified", "closed"),
}
ACTION_LABEL = {
    "create": "创建任务",
    "start": "开始处理",
    "submit": "提交复验",
    "approve": "复验通过",
    "reject": "驳回整改",
    "close": "关闭任务",
}


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def is_overdue(item: RemediationTask, now: datetime | None = None) -> bool:
    """已复验/关闭的任务不再算逾期。"""
    if item.due_at is None or item.status in {"verified", "closed"}:
        return False
    return _aware(item.due_at) < (now or datetime.now(UTC))


async def create_task(
    session: AsyncSession,
    *,
    tenant_id: str,
    created_by: str,
    title: str,
    source: str = "manual",
    source_id: str = "",
    severity: str = "medium",
    owner_email: str = "",
    due_at: datetime | None = None,
    description: str = "",
) -> RemediationTask:
    item = RemediationTask(
        tenant_id=tenant_id,
        title=title.strip()[:200],
        source=source,
        source_id=source_id.strip(),
        severity=severity,
        owner_email=owner_email.strip(),
        due_at=_aware(due_at),
        description=description.strip(),
        status="open",
        created_by=created_by,
    )
    session.add(item)
    await session.flush()
    session.add(
        RemediationEvent(
            tenant_id=tenant_id,
            task_id=item.id,
            action="create",
            from_status="",
            to_status="open",
            actor_email=created_by,
            note="",
            # SQLite 的 CURRENT_TIMESTAMP 只到秒，显式写微秒，避免同一秒内的事件乱序
            created_at=datetime.now(UTC),
        )
    )
    await session.commit()
    await session.refresh(item)
    return item


async def list_tasks(
    session: AsyncSession,
    tenant_id: str,
    *,
    status: str | None = None,
    owner_email: str | None = None,
    overdue: bool = False,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[RemediationTask], int]:
    conditions = [RemediationTask.tenant_id == tenant_id]
    if status:
        conditions.append(RemediationTask.status == status)
    if owner_email:
        conditions.append(RemediationTask.owner_email == owner_email)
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
    if item.status != expected:
        raise ValueError(f"当前状态为 {item.status}，不能执行 {ACTION_LABEL[action]}")
    if action == "reject" and not note.strip():
        raise ValueError("驳回必须填写理由")

    previous = item.status
    item.status = target
    if action == "approve":
        item.verification_note = note.strip()
        item.verified_by = actor_email
        item.verified_at = datetime.now(UTC)
    session.add(
        RemediationEvent(
            tenant_id=item.tenant_id,
            task_id=item.id,
            action=action,
            from_status=previous,
            to_status=target,
            actor_email=actor_email,
            note=note.strip(),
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
    overdue = await session.scalar(
        select(func.count())
        .select_from(RemediationTask)
        .where(
            RemediationTask.tenant_id == tenant_id,
            RemediationTask.due_at.is_not(None),
            RemediationTask.due_at < datetime.now(UTC),
            RemediationTask.status.not_in(("verified", "closed")),
        )
    )
    return {**counts, "overdue": int(overdue or 0)}
