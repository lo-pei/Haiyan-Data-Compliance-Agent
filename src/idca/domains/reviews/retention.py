"""审查留存清理。

按保留期删除终态审查及其风险项、证据、复核历史与任务行。删除前可先归档：
每个租户一份 gzip NDJSON（[archive.py](archive.py)），并在根目录写带 SHA-256 的清单。
归档写入失败直接抛错、不删任何行，避免「删了没存」。
原始文档不在此处删除：同一文档可能被多次审查引用，文档留存另有策略。
"""

import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from idca.domains.reviews.archive import (
    review_record,
    sha256_file,
    write_archive,
    write_manifest,
)
from idca.platform.audit import record_audit
from idca.platform.models import Evidence, Finding, FindingDecision, Review, ReviewJob

# 清理是运维动作，没有登录态；用固定操作者标识写审计，便于与真实用户区分
PURGE_ACTOR = "ops-script"


@dataclass(frozen=True)
class PurgeReport:
    """一次清理的结果：删除条数、归档条数、归档文件、清单与按租户删除数。"""

    deleted: int = 0
    archived: int = 0
    archive_paths: tuple[Path, ...] = ()
    manifest_path: Path | None = None
    tenants: dict[str, int] = field(default_factory=dict)


def _stamp(now: datetime) -> str:
    """UTC 时间戳 + 进程号：同一秒两次清理不会互相覆盖。"""
    return f"{now.astimezone(UTC).strftime('%Y%m%dT%H%M%SZ')}-{os.getpid()}"


def archive_path_for(archive_dir: Path, tenant_id: str, now: datetime) -> Path:
    """按租户拆分归档文件，交付单租户时不需要再手工筛选。"""
    return archive_dir / tenant_id / f"reviews-{_stamp(now)}.ndjson.gz"


async def purge_reviews(
    session: AsyncSession,
    *,
    retention_days: int,
    archive_dir: Path | None = None,
    dry_run: bool = False,
) -> PurgeReport:
    """删除早于保留期的 `completed/failed` 审查，返回删除与归档统计。

    留存是平台级运维动作，按租户分组归档、分组写审计；`retention_days <= 0`
    视为长期保留。`archive_dir` 传目录则先归档；显式传 `None` 表示不归档直接删除
    （仅限人工确认）。风险项、证据、复核历史与任务行显式按序删除，兼容未开启
    外键级联的 SQLite。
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

    archive_paths: list[Path] = []
    manifest_path: Path | None = None
    if archive_dir is not None:
        groups: dict[str, list[Review]] = {}
        for review in reviews:
            groups.setdefault(review.tenant_id, []).append(review)
        entries: list[dict] = []
        for tenant_id, items in sorted(groups.items()):
            target = archive_path_for(archive_dir, tenant_id, now)
            write_archive(
                target, [review_record(review, review.job, now) for review in items]
            )
            entries.append(
                {
                    "tenant_id": tenant_id,
                    "file": f"{tenant_id}/{target.name}",
                    "records": len(items),
                    "bytes": target.stat().st_size,
                    "sha256": sha256_file(target),
                }
            )
            archive_paths.append(target)
        manifest_path = write_manifest(
            archive_dir / f"manifest-{_stamp(now)}.json", entries
        )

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

    # 清理本身也要留痕：按租户记录删了多少、归档到哪份文件
    tenants: dict[str, int] = {}
    for review in reviews:
        tenants[review.tenant_id] = tenants.get(review.tenant_id, 0) + 1
    for tenant_id, count in sorted(tenants.items()):
        await record_audit(
            session,
            event="reviews_purged",
            tenant_id=tenant_id,
            actor_email=PURGE_ACTOR,
            detail={
                "count": count,
                "retention_days": retention_days,
                "archived": count if archive_dir is not None else 0,
                "manifest": manifest_path.name if manifest_path is not None else "",
            },
        )

    return PurgeReport(
        deleted=int(result.rowcount or 0),
        archived=len(reviews) if archive_dir is not None else 0,
        archive_paths=tuple(archive_paths),
        manifest_path=manifest_path,
        tenants=tenants,
    )
