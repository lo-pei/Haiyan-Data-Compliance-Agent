"""工作台「继续处理」的只读汇总（Phase 4）。

工作台首页的三类待办在这里统一筛选、排序并归一化时间，路由只做鉴权与响应
封装。三类都只读，不写审计、不创建或修改业务数据：

1. review（待复核）：当前租户最新一条「已完成且仍有待复核结论」的审查。
   Review 目前没有指派人模型，所以这里是租户内最新待复核审查，而不是
   「指派给我」的审查；仅当用户具备 review:read（或超级管理员）时计算。
2. remediation（临近到期）：责任人邮箱与当前用户邮箱忽略大小写相等的未关闭
   整改任务，截止时间非空且不晚于 now + 7 天（逾期同样纳入），取最早到期的
   一条；仅当用户具备 workflow:read（或超级管理员）时计算。
3. assistant（上次中断）：当前用户自己的助手会话中，按会话 updated_at 倒序
   （id 倒序兜底）找到第一个「最新一条运行失败/已取消」的会话；最新运行仍在
   运行或已完成的会话不算中断。仅登录即可，但永远只查当前租户 + 当前用户，
   超级管理员也不例外。

权限不足只省略对应项，不抛 403。items 固定按 review → remediation →
assistant 排列，每类最多一条，因此最多 3 项。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import quote

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import (
    AssistantRun,
    AssistantSession,
    Finding,
    RemediationTask,
    Review,
    User,
)

# 整改任务「临近到期」窗口：截止时间不晚于当前时刻 + 7 天（逾期同样纳入）
REMEDIATION_WINDOW = timedelta(days=7)
# 未关闭状态：open / in_progress / pending_review（verified / closed 不算待办）
REMEDIATION_OPEN_STATUSES = ("open", "in_progress", "pending_review")
# 助手运行中视为「中断」的终态：running / completed 不算
ASSISTANT_INTERRUPTED_STATUSES = ("failed", "cancelled")

ContinueKind = Literal["review", "remediation", "assistant"]


@dataclass(frozen=True)
class ContinueItem:
    """一条「继续处理」入口。target_id 是跳转目标的 id（审查/整改任务/会话）。"""

    kind: ContinueKind
    target_id: str
    title: str
    detail: str
    href: str
    badge: str
    timestamp: datetime | None = None


def _aware(value: datetime | None) -> datetime | None:
    """SQLite 读回 DateTime(timezone=True) 会丢 tzinfo；naive 一律按 UTC 处理。"""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _title(value: str | None, fallback: str) -> str:
    return (value or "").strip() or fallback


def _granted_permissions(user: User) -> set[str]:
    return {permission for role in user.roles for permission in (role.permissions or [])}


async def _review_item(session: AsyncSession, *, tenant_id: str) -> ContinueItem | None:
    """租户内最新一条 completed 且仍有 pending 结论的审查。

    没有审查指派人模型：不按 created_by / 当前用户过滤，仅做租户隔离 + 权限控制。
    """
    has_pending = (
        select(Finding.id)
        .where(
            Finding.review_id == Review.id,
            Finding.tenant_id == Review.tenant_id,
            Finding.status == "pending",
        )
        .exists()
    )
    review = await session.scalar(
        select(Review)
        .where(
            Review.tenant_id == tenant_id,
            Review.status == "completed",
            has_pending,
        )
        .order_by(Review.created_at.desc(), Review.id.desc())
        .limit(1)
    )
    if review is None:
        return None
    pending_count = int(
        await session.scalar(
            select(func.count())
            .select_from(Finding)
            .where(
                Finding.tenant_id == tenant_id,
                Finding.review_id == review.id,
                Finding.status == "pending",
            )
        )
        or 0
    )
    if pending_count <= 0:
        # 理论上已被 exists 保证；并发复核清空 pending 时稳妥地省略该项
        return None
    return ContinueItem(
        kind="review",
        target_id=review.id,
        title=_title(review.document_filename, "未命名文档"),
        detail=f"尚有 {pending_count} 条审查结论待复核",
        href=f"/reviews/{review.id}",
        badge="待复核",
        timestamp=_aware(review.created_at),
    )


async def _remediation_item(
    session: AsyncSession, *, tenant_id: str, email: str, now: datetime
) -> ContinueItem | None:
    owner = (email or "").strip().lower()
    if not owner:
        return None
    latest_allowed = now + REMEDIATION_WINDOW
    task = await session.scalar(
        select(RemediationTask)
        .where(
            RemediationTask.tenant_id == tenant_id,
            RemediationTask.status.in_(REMEDIATION_OPEN_STATUSES),
            RemediationTask.due_at.is_not(None),
            RemediationTask.due_at <= latest_allowed,
            func.lower(RemediationTask.owner_email) == owner,
        )
        .order_by(RemediationTask.due_at.asc(), RemediationTask.id.asc())
        .limit(1)
    )
    if task is None:
        return None
    due_at = _aware(task.due_at)
    badge = "已逾期" if due_at is not None and due_at < now else "临近到期"
    return ContinueItem(
        kind="remediation",
        target_id=task.id,
        title=_title(task.title, "未命名整改任务"),
        detail="责任人是你 · 请尽快处理",
        href=f"/remediation?task={quote(task.id, safe='')}",
        badge=badge,
        timestamp=due_at,
    )


async def _assistant_item(
    session: AsyncSession, *, tenant_id: str, user_id: str
) -> ContinueItem | None:
    """本人会话中按 updated_at 倒序第一个「最新运行失败/取消」的会话。

    仅登录即可，但超级管理员也不例外：只查当前租户 + 当前 user_id。
    """
    latest_runs = (
        select(
            AssistantRun.session_id.label("session_id"),
            AssistantRun.status.label("status"),
            AssistantRun.created_at.label("created_at"),
            func.row_number()
            .over(
                partition_by=AssistantRun.session_id,
                order_by=(AssistantRun.created_at.desc(), AssistantRun.id.desc()),
            )
            .label("row_number"),
        )
        .where(
            AssistantRun.tenant_id == tenant_id,
            AssistantRun.user_id == user_id,
        )
        .subquery()
    )
    row = (
        await session.execute(
            select(
                AssistantSession,
                latest_runs.c.status,
                latest_runs.c.created_at,
            )
            .join(latest_runs, latest_runs.c.session_id == AssistantSession.id)
            .where(
                AssistantSession.tenant_id == tenant_id,
                AssistantSession.user_id == user_id,
                latest_runs.c.row_number == 1,
                latest_runs.c.status.in_(ASSISTANT_INTERRUPTED_STATUSES),
            )
            .order_by(AssistantSession.updated_at.desc(), AssistantSession.id.desc())
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    assistant_session, run_status, run_created_at = row
    reason = "失败" if run_status == "failed" else "已取消"
    return ContinueItem(
        kind="assistant",
        target_id=assistant_session.id,
        title=_title(assistant_session.title, "未命名会话"),
        detail=f"上次运行{reason}，可继续该会话",
        href=f"/?session={quote(assistant_session.id, safe='')}",
        badge="上次中断",
        timestamp=_aware(run_created_at) or _aware(assistant_session.updated_at),
    )


async def collect_continue_items(
    session: AsyncSession,
    *,
    user: User,
    now: datetime | None = None,
) -> list[ContinueItem]:
    """按固定顺序汇总当前用户可继续处理的事项（最多 3 项）。

    权限不足只省略对应项；assistant 只要求已登录且仅返回本人会话。
    传入 now 仅供测试固定时间窗口/边界，路由始终使用当前 UTC 时间。
    """
    current = _aware(now) or datetime.now(UTC)
    granted = _granted_permissions(user)
    items: list[ContinueItem] = []

    if user.is_superuser or "review:read" in granted:
        review = await _review_item(session, tenant_id=user.tenant_id)
        if review is not None:
            items.append(review)

    if user.is_superuser or "workflow:read" in granted:
        remediation = await _remediation_item(
            session, tenant_id=user.tenant_id, email=user.email, now=current
        )
        if remediation is not None:
            items.append(remediation)

    assistant = await _assistant_item(session, tenant_id=user.tenant_id, user_id=user.id)
    if assistant is not None:
        items.append(assistant)

    return items
