"""审计日志写入与查询。

写入是旁路：调用方给什么会话就用什么会话，写入或提交失败只记日志并回滚，
不向上抛异常，避免登录、刷新、登出因为审计失败而失败。
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import AuditLog

logger = logging.getLogger(__name__)

USER_AGENT_MAX = 255


@dataclass(frozen=True)
class AuditContext:
    """一次请求的可追溯信息，由路由层从 Request 提取。"""

    ip: str = ""
    user_agent: str = ""
    trace_id: str = ""


async def record_audit(
    session: AsyncSession,
    *,
    event: str,
    context: AuditContext | None = None,
    tenant_id: str = "",
    actor_id: str = "",
    actor_email: str = "",
    detail: dict | None = None,
) -> None:
    ctx = context or AuditContext()
    payload = dict(detail or {})
    if ctx.trace_id:
        payload.setdefault("trace_id", ctx.trace_id)
    try:
        session.add(
            AuditLog(
                tenant_id=tenant_id,
                event=event,
                actor_id=actor_id,
                actor_email=actor_email,
                ip=ctx.ip,
                user_agent=ctx.user_agent[:USER_AGENT_MAX],
                trace_id=ctx.trace_id,
                detail=payload,
                # SQLite 的 CURRENT_TIMESTAMP 只到秒，显式写微秒，避免同一秒内的流水
                # 靠随机 UUID 兜底排序，把「最新一条」判错
                created_at=datetime.now(UTC),
            )
        )
        await session.commit()
    except Exception:
        logger.warning("审计日志写入失败：event=%s", event, exc_info=True)
        try:
            await session.rollback()
        except Exception:
            logger.warning("审计日志回滚失败", exc_info=True)


async def list_audit_logs(
    session: AsyncSession,
    tenant_id: str,
    *,
    event: str | None = None,
    actor_email: str | None = None,
    ip: str | None = None,
    trace_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[AuditLog], int]:
    """按租户查询审计流水，时间倒序（同一时刻按 id 兜底，保证分页稳定）。"""
    conditions = [AuditLog.tenant_id == tenant_id]
    if event:
        conditions.append(AuditLog.event == event)
    if actor_email:
        conditions.append(AuditLog.actor_email == actor_email)
    if ip:
        conditions.append(AuditLog.ip == ip)
    if trace_id:
        conditions.append(AuditLog.trace_id == trace_id)
    if since is not None:
        conditions.append(AuditLog.created_at >= since)
    if until is not None:
        conditions.append(AuditLog.created_at <= until)

    total = await session.scalar(
        select(func.count()).select_from(AuditLog).where(*conditions)
    )
    rows = await session.scalars(
        select(AuditLog)
        .where(*conditions)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows), int(total or 0)


async def purge_audit_logs(
    session: AsyncSession, *, retention_days: int, dry_run: bool = False
) -> int:
    """删除早于保留期的流水，返回删除（或 dry-run 下命中）条数。

    留存是平台级运维动作，不按租户拆分；`retention_days <= 0` 视为不清理。
    """
    if retention_days <= 0:
        return 0
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    condition = AuditLog.created_at < cutoff
    if dry_run:
        matched = await session.scalar(
            select(func.count()).select_from(AuditLog).where(condition)
        )
        return int(matched or 0)
    result = await session.execute(delete(AuditLog).where(condition))
    await session.commit()
    return int(result.rowcount or 0)
