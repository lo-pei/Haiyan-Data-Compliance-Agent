"""开放接口请求级审计：逐请求记录调用方、资源、状态与耗时。

写入是旁路行为：中间件为每个 `/open/v1` 请求在响应后写一行，使用独立会话
与事务，任何失败只记日志、不影响主流程。未通过鉴权的请求（401）同样记录，
key_id / tenant_id 为空，用于排查集成方配置问题。只记录方法与路径，不落
请求体、查询参数与响应内容。
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.config import get_settings
from idca.platform.db import get_session_factory
from idca.platform.models import OpenApiRequestLog

logger = logging.getLogger(__name__)

OPEN_API_PATH_PREFIX = "/open/v1"

PATH_MAX = 255
USER_AGENT_MAX = 255
IP_MAX = 64
TRACE_ID_MAX = 36


def is_open_api_path(path: str) -> bool:
    """是否属于开放接口前缀（`/open/v1` 本身或其一子路径）。"""
    return path == OPEN_API_PATH_PREFIX or path.startswith(OPEN_API_PATH_PREFIX + "/")


async def record_request(
    *,
    tenant_id: str,
    key_id: str,
    method: str,
    path: str,
    status_code: int,
    duration_ms: int,
    ip: str,
    user_agent: str,
    trace_id: str,
) -> None:
    """旁路写一条请求流水：独立会话与事务，开启开关关闭时直接跳过。"""
    if not get_settings().open_api_request_log_enabled:
        return
    try:
        async with get_session_factory()() as session:
            session.add(
                OpenApiRequestLog(
                    tenant_id=tenant_id,
                    key_id=key_id,
                    method=method[:10].upper(),
                    path=path[:PATH_MAX],
                    status_code=status_code,
                    duration_ms=max(0, duration_ms),
                    ip=ip[:IP_MAX],
                    user_agent=user_agent[:USER_AGENT_MAX],
                    trace_id=trace_id[:TRACE_ID_MAX],
                    # SQLite 的 CURRENT_TIMESTAMP 只到秒，显式写微秒，避免同一秒内
                    # 的流水按 id 随机排序，把「最新一条」判错
                    created_at=datetime.now(UTC),
                )
            )
            await session.commit()
    except Exception:
        logger.warning(
            "开放接口请求流水写入失败：path=%s status=%s", path, status_code, exc_info=True
        )


async def list_requests(
    session: AsyncSession,
    tenant_id: str,
    *,
    key_id: str | None = None,
    status_code: int | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[OpenApiRequestLog], int]:
    """按租户查询请求流水，时间倒序（同一时刻按 id 兜底，保证分页稳定）。"""
    conditions = [OpenApiRequestLog.tenant_id == tenant_id]
    if key_id:
        conditions.append(OpenApiRequestLog.key_id == key_id)
    if status_code is not None:
        conditions.append(OpenApiRequestLog.status_code == status_code)
    if since is not None:
        conditions.append(OpenApiRequestLog.created_at >= since)
    if until is not None:
        conditions.append(OpenApiRequestLog.created_at <= until)

    total = await session.scalar(
        select(func.count()).select_from(OpenApiRequestLog).where(*conditions)
    )
    rows = await session.scalars(
        select(OpenApiRequestLog)
        .where(*conditions)
        .order_by(OpenApiRequestLog.created_at.desc(), OpenApiRequestLog.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(rows), int(total or 0)


async def purge_requests(
    session: AsyncSession, *, days: int, dry_run: bool = False
) -> int:
    """删除早于保留期的请求流水，返回删除（或 dry-run 下命中）条数。

    留存是平台级运维动作，不按租户拆分；`days <= 0` 视为不清理。
    """
    if days <= 0:
        return 0
    cutoff = datetime.now(UTC) - timedelta(days=days)
    condition = OpenApiRequestLog.created_at < cutoff
    if dry_run:
        matched = await session.scalar(
            select(func.count()).select_from(OpenApiRequestLog).where(condition)
        )
        return int(matched or 0)
    result = await session.execute(delete(OpenApiRequestLog).where(condition))
    await session.commit()
    return int(result.rowcount or 0)