"""法规留存清理：来源变化历史与语料更新单。

来源变化历史按发现时间删除已确认且超过保留期的记录，避免监听长期运行后历史
无限增长。未确认的记录一律保留：它们是「还没人看过监管条文变化」的待办证据，
清理不能替人做决定；来源当前状态与最近变化条号仍保留在 `law_source_watches` 上。

更新单只删除已终结（applied / discarded / rolled_back）且超过保留期的记录；
待审（pending）一律保留；仍被来源监听 `draft_update_id` 引用的更新单跳过，
避免悬空引用。会签、回滚会签与复查提示行随更新单显式删除（兼容未开启
外键级联的 SQLite；PostgreSQL 下与 CASCADE 等价）。

两者均全租户共享（与来源监听一致），清理是平台级运维动作，不按租户拆分。
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import (
    LawCorpusRollbackApproval,
    LawCorpusUpdate,
    LawCorpusUpdateApproval,
    LawImpactNotice,
    LawSourceChange,
    LawSourceWatch,
)

PURGE_DEFAULT_DAYS = 180

# 允许清理的更新单状态：待审（pending）是「还没人处理」的待办，不能删
UPDATE_TERMINAL_STATUSES = ("applied", "discarded", "rolled_back")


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


async def purge_corpus_updates(
    session: AsyncSession,
    *,
    days: int = PURGE_DEFAULT_DAYS,
    dry_run: bool = False,
    now: datetime | None = None,
) -> int:
    """删除超过留存期且已终结的更新单，返回删除（或 dry-run 命中）条数。

    保留按 `created_at` 计算；`dry_run` 只统计不删除（也不删提示）；保留天数必须为正。
    仍被来源监听 `draft_update_id` 引用的更新单跳过，会签、回滚会签与复查提示行一并删除。
    """
    if days <= 0:
        raise ValueError("保留天数必须大于 0")
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    referenced = select(LawSourceWatch.draft_update_id).where(
        LawSourceWatch.draft_update_id != ""
    )
    condition = (
        LawCorpusUpdate.created_at < cutoff,
        LawCorpusUpdate.status.in_(UPDATE_TERMINAL_STATUSES),
        LawCorpusUpdate.id.not_in(referenced),
    )
    if dry_run:
        total = await session.scalar(
            select(func.count()).select_from(LawCorpusUpdate).where(*condition)
        )
        return int(total or 0)
    ids = list(await session.scalars(select(LawCorpusUpdate.id).where(*condition)))
    if not ids:
        return 0
    await session.execute(
        delete(LawCorpusUpdateApproval)
        .where(LawCorpusUpdateApproval.update_id.in_(ids))
        .execution_options(synchronize_session=False)
    )
    await session.execute(
        delete(LawCorpusRollbackApproval)
        .where(LawCorpusRollbackApproval.update_id.in_(ids))
        .execution_options(synchronize_session=False)
    )
    # SQLite 默认不开外键级联：删除更新单前显式清理复查提示，避免孤儿行
    await session.execute(
        delete(LawImpactNotice)
        .where(LawImpactNotice.update_id.in_(ids))
        .execution_options(synchronize_session=False)
    )
    result = await session.execute(
        delete(LawCorpusUpdate)
        .where(LawCorpusUpdate.id.in_(ids))
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return int(result.rowcount or 0)
