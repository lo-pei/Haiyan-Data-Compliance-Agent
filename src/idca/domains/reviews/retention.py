"""审查留存清理。

按保留期删除终态审查及其风险项、证据与任务行。原始文档不在此处删除：
同一文档可能被多次审查引用，文档留存另有策略。
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import Evidence, Finding, Review, ReviewJob


async def purge_reviews(
    session: AsyncSession, *, retention_days: int, dry_run: bool = False
) -> int:
    """删除早于保留期的 `completed/failed` 审查，返回删除（或 dry-run 命中）条数。

    留存是平台级运维动作，不按租户拆分；`retention_days <= 0` 视为长期保留。
    风险项、证据与任务行显式按序删除，兼容未开启外键级联的 SQLite。
    """
    if retention_days <= 0:
        return 0
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    condition = and_(
        Review.status.in_(("completed", "failed")),
        Review.created_at < cutoff,
    )
    if dry_run:
        matched = await session.scalar(
            select(func.count()).select_from(Review).where(condition)
        )
        return int(matched or 0)

    review_ids = list(await session.scalars(select(Review.id).where(condition)))
    if not review_ids:
        return 0
    finding_ids = select(Finding.id).where(Finding.review_id.in_(review_ids))
    await session.execute(
        delete(Evidence)
        .where(Evidence.finding_id.in_(finding_ids))
        .execution_options(synchronize_session=False)
    )
    await session.execute(
        delete(Finding)
        .where(Finding.review_id.in_(review_ids))
        .execution_options(synchronize_session=False)
    )
    await session.execute(
        delete(ReviewJob)
        .where(ReviewJob.review_id.in_(review_ids))
        .execution_options(synchronize_session=False)
    )
    result = await session.execute(
        delete(Review)
        .where(Review.id.in_(review_ids))
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return int(result.rowcount or 0)
