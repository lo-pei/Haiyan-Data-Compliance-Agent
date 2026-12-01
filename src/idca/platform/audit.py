"""审计日志写入。

审计是旁路：调用方给什么会话就用什么会话，写入或提交失败只记日志并回滚，
不向上抛异常，避免登录、刷新、登出因为审计失败而失败。
"""

import logging
from dataclasses import dataclass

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
                detail=payload,
            )
        )
        await session.commit()
    except Exception:
        logger.warning("审计日志写入失败：event=%s", event, exc_info=True)
        try:
            await session.rollback()
        except Exception:
            logger.warning("审计日志回滚失败", exc_info=True)
