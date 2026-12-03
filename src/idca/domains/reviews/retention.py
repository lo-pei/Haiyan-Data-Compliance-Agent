"""审查留存清理。

按保留期删除终态审查及其风险项、证据与任务行。删除前可先归档为 NDJSON
（[archive.py](archive.py)）：归档写入失败直接抛错、不删任何行，避免「删了没存」。
原始文档不在此处删除：同一文档可能被多次审查引用，文档留存另有策略。
"""

import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from idca.domains.reviews.archive import review_record, write_archive
from idca.platform.models import Evidence, Finding, FindingDecision, Review, ReviewJob


@dataclass(frozen=True)
class PurgeReport:
    """一次清理的结果：删除条数、归档条数与归档文件位置。"""

    deleted: int = 0
    archived: int = 0
    archive_path: Path | None = None


def archive_path_for(archive_dir: Path, now: datetime) -> Path:
    """按时间戳与进程号命名，避免同一秒内两次清理互相覆盖。"""
    stamp = now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return archive_dir / f"reviews-{stamp}-{os.getpid()}.ndjson"


async def purge_reviews(
    session: AsyncSession,
    *,
    retention_days: int,
    archive_dir: Path | None = None,
    dry_run: bool = False,
) -> PurgeReport:
    """删除早于保留期的 `completed/failed` 审查，返回删除与归档统计。

    留存是平台级运维动作，不按租户拆分；`retention_days <= 0` 视为长期保留。
    `archive_dir` 传目录则先归档；显式传 `None` 表示不归档直接删除（仅限人工确认）。
    风险项、证据与任务行显式按序删除，兼容未开启外键级联的 SQLite。
    """
    if retention_days <= 0:
        return PurgeReport()
    now = datetime.now(UTC)
    cutoff = now - timedelta(days=retention_days)
    condition = and_(
        Review.status.in_(("completed", "failed")),
        Review.created_at < cutoff,
    )
    if dry_run:
        matched = await session.scalar(
            select(func.count()).select_from(Review).where(condition)
        )
        return PurgeReport(deleted=int(matched or 0))

    reviews = list(
        await session.scalars(
            select(Review)
            .options(
                selectinload(Review.findings).selectinload(Finding.evidences),
                selectinload(Review.job),
            )
            .where(condition)
        )
    )
    if not reviews:
        return PurgeReport()

    archive_path: Path | None = None
    if archive_dir is not None:
        records = [review_record(review, review.job, now) for review in reviews]
        archive_path = write_archive(archive_path_for(archive_dir, now), records)

    review_ids = [review.id for review in reviews]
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
        delete(FindingDecision)
        .where(FindingDecision.review_id.in_(review_ids))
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
    return PurgeReport(
        deleted=int(result.rowcount or 0),
        archived=len(reviews) if archive_path is not None else 0,
        archive_path=archive_path,
    )
