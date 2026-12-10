"""归档文件与投递记录的留存清理，以及失败投递重试。

归档文件按修改时间清理，默认长期保留；投递记录默认保留 90 天。
重试只处理本地仍存在的失败文件，成功后追加一条新的成功记录，历史失败记录不改写。
"""

import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.reviews.archive import (
    ArchiveDeliveryError,
    DeliveryResult,
    deliver_files,
    deliver_s3,
    s3_target,
    tenant_of,
)
from idca.domains.reviews.retention import PURGE_ACTOR
from idca.platform.audit import record_audit
from idca.platform.config import get_settings
from idca.platform.models import ArchiveDelivery

# 重试单次最多处理的文件数，避免一次拉回整表
RETRY_LIMIT_MAX = 500


@dataclass(frozen=True)
class ArchivePurgeReport:
    """本地归档文件清理结果：文件数、字节数与按租户的删除数。"""

    deleted_files: int = 0
    deleted_bytes: int = 0
    tenants: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class RetryReport:
    """失败投递重试结果：尝试、成功、失败与本地文件缺失的跳过数。"""

    attempted: int = 0
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0


async def purge_archives(
    session: AsyncSession,
    *,
    retention_days: int,
    archive_dir: Path,
    dry_run: bool = False,
    now: datetime | None = None,
) -> ArchivePurgeReport:
    """删除超过留存期的本地归档文件，并为每个租户写一条审计。

    `retention_days <= 0` 表示长期保留；目录不存在直接返回。清理后顺手删除空租户目录。
    """
    if retention_days <= 0:
        return ArchivePurgeReport()
    root = Path(archive_dir)
    if not root.exists():
        return ArchivePurgeReport()
    cutoff = (now or datetime.now(UTC)) - timedelta(days=retention_days)
    deleted = 0
    deleted_bytes = 0
    tenants: dict[str, int] = {}
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        modified = datetime.fromtimestamp(os.stat(path).st_mtime, UTC)
        if modified >= cutoff:
            continue
        relative = path.relative_to(root).as_posix()
        tenant_id = tenant_of(relative)
        size = path.stat().st_size
        if not dry_run:
            path.unlink()
        deleted += 1
        deleted_bytes += size
        if tenant_id:
            tenants[tenant_id] = tenants.get(tenant_id, 0) + 1
    if not dry_run:
        for child in root.iterdir():
            if child.is_dir() and not any(child.iterdir()):
                child.rmdir()
        for tenant_id, count in sorted(tenants.items()):
            await record_audit(
                session,
                event="review_archives_purged",
                tenant_id=tenant_id,
                actor_email=PURGE_ACTOR,
                detail={"count": count, "retention_days": retention_days},
            )
    return ArchivePurgeReport(
        deleted_files=deleted, deleted_bytes=deleted_bytes, tenants=tenants
    )


async def purge_delivery_records(
    session: AsyncSession,
    *,
    retention_days: int,
    dry_run: bool = False,
    now: datetime | None = None,
) -> int:
    """删除超过留存期的投递记录，返回删除（或 dry-run 命中）条数。"""
    if retention_days <= 0:
        return 0
    cutoff = (now or datetime.now(UTC)) - timedelta(days=retention_days)
    condition = ArchiveDelivery.created_at < cutoff
    if dry_run:
        matched = await session.scalar(
            select(func.count()).select_from(ArchiveDelivery).where(condition)
        )
        return int(matched or 0)
    result = await session.execute(
        delete(ArchiveDelivery)
        .where(condition)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return int(result.rowcount or 0)


async def retry_failed_deliveries(
    session: AsyncSession,
    *,
    archive_dir: Path,
    limit: int = 50,
    dry_run: bool = False,
    client=None,
) -> RetryReport:
    """把失败的投递记录对应的本地文件再传一次，成功与失败都追加新记录。"""
    limit = max(1, min(limit, RETRY_LIMIT_MAX))
    root = Path(archive_dir)
    rows = await session.scalars(
        select(ArchiveDelivery)
        .where(ArchiveDelivery.status == "failed")
        .order_by(ArchiveDelivery.created_at.asc())
        .limit(limit * 5)
    )
    files: list[str] = []
    seen: set[str] = set()
    for row in rows:
        if not row.archive_file or row.archive_file in seen:
            continue
        seen.add(row.archive_file)
        files.append(row.archive_file)
        if len(files) >= limit:
            break
    existing = [name for name in files if (root / name).is_file()]
    skipped = len(files) - len(existing)
    if dry_run:
        return RetryReport(attempted=len(existing), skipped=skipped)

    settings = get_settings()
    target = s3_target(settings)
    base_url = settings.review_archive_upload_url.strip()
    if target is None and not base_url:
        raise ArchiveDeliveryError("未配置归档投递目标，无法重试")

    results: list[DeliveryResult] = []
    for name in existing:
        path = root / name
        try:
            if target is not None:
                part = await deliver_s3(
                    target,
                    archive_root=root,
                    paths=[path],
                    timeout=settings.review_archive_upload_timeout_seconds,
                    client=client,
                    object_lock_days=settings.review_archive_s3_object_lock_days,
                )
            else:
                part = await deliver_files(
                    base_url,
                    archive_root=root,
                    paths=[path],
                    token=settings.review_archive_upload_token,
                    timeout=settings.review_archive_upload_timeout_seconds,
                    client=client,
                )
            results.extend(part)
        except ArchiveDeliveryError as exc:
            # 单个文件失败不阻断后续文件；失败结果同样落库
            results.extend(exc.results)

    for item in results:
        session.add(
            ArchiveDelivery(
                tenant_id=tenant_of(item.relative),
                archive_file=item.relative,
                target_url=item.url,
                backend=item.backend,
                status="success" if item.success else "failed",
                attempts=item.attempts,
                bytes=item.bytes,
                error=item.error[:2000],
            )
        )
    await session.commit()
    succeeded = sum(1 for item in results if item.success)
    return RetryReport(
        attempted=len(existing),
        succeeded=succeeded,
        failed=len(results) - succeeded,
        skipped=skipped,
    )
