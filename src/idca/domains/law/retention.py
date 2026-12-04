"""法规来源变化历史留存清理。

按发现时间删除 `law_source_changes` 中已确认且超过保留期的历史，避免监听长期运行
后历史无限增长。未确认的记录一律保留：它们是「还没人看过监管条文变化」的待办证据，
清理不能替人做决定；来源当前状态与最近变化条号仍保留在 `law_source_watches` 上。

历史全租户共享（与来源监听一致），清理是平台级运维动作，不按租户拆分。
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import LawSourceChange

PURGE_DEFAULT_DAYS = 180


async def purge_source_changes(
    session: AsyncSession,
    *,
    days: int = PURGE_DEFAULT_DAYS,
    dry_run: bool = False,
    now: datetime | None = None,
) -> int:
    """删除超过留存期且已确认的变化历史，返回删除（或 dry-run 命中）条数。

    `dry_run` 只统计不删除；保留天数必须为正，避免误清空全部历史。
    """
    if days <= 0:
        raise ValueError("保留天数必须大于 0")
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    condition = (
        LawSourceChange.detected_at < cutoff,
        LawSourceChange.acknowledged_at.is_not(None),
    )
    if dry_run:
        total = await session.scalar(
            select(func.count()).select_from(LawSourceChange).where(*condition)
        )
        return int(total or 0)
    result = await session.execute(
        delete(LawSourceChange)
        .where(*condition)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return int(result.rowcount or 0)
