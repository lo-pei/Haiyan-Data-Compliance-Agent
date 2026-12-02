"""数据源同步历史留存清理。

按保留期删除 `data_source_syncs` 中过期的同步记录。数据源自身状态、最近错误与
连续失败计数不在此处重置：清理只回收历史明细，当前状态仍以最近一次同步为准，
避免清理后告警口径与页面展示相互矛盾。
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import DataSourceSync


async def purge_sync_history(
    session: AsyncSession, *, retention_days: int, dry_run: bool = False
) -> int:
    """删除早于保留期的同步历史，返回删除（或 dry-run 命中）条数。

    留存是平台级运维动作，不按租户拆分；`retention_days <= 0` 视为长期保留。
    到期判断用 `started_at`，与列表排序口径一致。
    """
    if retention_days <= 0:
        return 0
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    condition = DataSourceSync.started_at < cutoff
    if dry_run:
        matched = await session.scalar(
            select(func.count()).select_from(DataSourceSync).where(condition)
        )
        return int(matched or 0)

    result = await session.execute(
        delete(DataSourceSync)
        .where(condition)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return int(result.rowcount or 0)
