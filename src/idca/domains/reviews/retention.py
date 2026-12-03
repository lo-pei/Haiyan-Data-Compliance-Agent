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
    ArchiveDeliveryError,
    DeliveryResult,
    S3Target,
    deliver_files,
    deliver_s3,
    encrypt_file,
    fetch_key_ring,
    load_archive_key,
    load_key_ring,
    review_record,
    sha256_file,
    sign_manifest,
    write_archive,
    write_manifest,
)
from idca.platform.audit import record_audit
from idca.platform.config import Settings, get_settings
from idca.platform.models import (
    ArchiveDelivery,
    Evidence,
    Finding,
    FindingDecision,
    Review,
    ReviewJob,
)

# 清理是运维动作，没有登录态；用固定操作者标识写审计，便于与真实用户区分
PURGE_ACTOR = "ops-script"


@dataclass(frozen=True)
class PurgeReport:
    """一次清理的结果：删除条数、归档条数、文件、清单、签名、密钥与投递数量。"""

    deleted: int = 0
    archived: int = 0
    archive_paths: tuple[Path, ...] = ()
    manifest_path: Path | None = None
    signature_path: Path | None = None
    delivered: int = 0
    key_id: str = ""
    tenants: dict[str, int] = field(default_factory=dict)


def tenant_of(relative: str) -> str:
    """归档文件的租户取相对路径第一段；根目录清单/签名为空串。"""
    head, _, rest = relative.partition("/")
    return head if rest and head != relative else ""


def _record_deliveries(
    session: AsyncSession, results: list[DeliveryResult]
) -> None:
    """把逐文件投递结果写入 archive_deliveries，成功与失败都留档。"""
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


async def _resolve_key_ring(settings: Settings):
    """KMS 地址优先；否则密钥环 JSON、密钥文件、单密钥依次回落。"""
    if settings.review_archive_kms_url.strip():
        return await fetch_key_ring(
            settings.review_archive_kms_url,
            token=settings.review_archive_kms_token,
            timeout=settings.review_archive_upload_timeout_seconds,
        )
    return load_key_ring(
        settings.review_archive_keys,
        path=settings.review_archive_key_file,
        single=settings.review_archive_key,
        active=settings.review_archive_active_key,
    )


def s3_target(settings: Settings) -> S3Target | None:
    if not settings.review_archive_s3_bucket.strip():
        return None
    return S3Target(
        bucket=settings.review_archive_s3_bucket.strip(),
        region=settings.review_archive_s3_region.strip() or "us-east-1",
        endpoint=settings.review_archive_s3_endpoint.strip(),
        access_key=settings.review_archive_s3_access_key.strip(),
        secret_key=settings.review_archive_s3_secret_key.strip(),
        session_token=settings.review_archive_s3_session_token.strip(),
        prefix=settings.review_archive_s3_prefix.strip(),
    )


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
    signature_path: Path | None = None
    delivered = 0
    key_id = ""
    if archive_dir is not None:
        settings = get_settings()
        try:
            ring = await _resolve_key_ring(settings)
            signing_key = (
                load_archive_key(settings.review_archive_signing_key)
                if settings.review_archive_signing_key.strip()
                else None
            )
        except ArchiveDeliveryError:
            raise
        except ValueError as exc:
            # 密钥不合法时按投递失败处理：宁可报错退出也不写明文归档
            raise ArchiveDeliveryError(str(exc)) from exc
        groups: dict[str, list[Review]] = {}
        for review in reviews:
            groups.setdefault(review.tenant_id, []).append(review)
        entries: list[dict] = []
        for tenant_id, items in sorted(groups.items()):
            target = archive_path_for(archive_dir, tenant_id, now)
            write_archive(
                target, [review_record(review, review.job, now) for review in items]
            )
            if ring is not None:
                key_id, active_key = ring.active_key()
                target = encrypt_file(target, active_key, key_id=key_id)
            entries.append(
                {
                    "tenant_id": tenant_id,
                    "file": f"{tenant_id}/{target.name}",
                    "records": len(items),
                    "bytes": target.stat().st_size,
                    "sha256": sha256_file(target),
                    "encrypted": ring is not None,
                    "key_id": key_id,
                }
            )
            archive_paths.append(target)
        manifest_path = write_manifest(
            archive_dir / f"manifest-{_stamp(now)}.json", entries
        )
        if signing_key is not None:
            signature_path = sign_manifest(manifest_path, signing_key)
        files = list(archive_paths) + [manifest_path]
        if signature_path is not None:
            files.append(signature_path)
        target = s3_target(settings)
        delivery_results: list[DeliveryResult] = []
        try:
            if target is not None:
                delivery_results = await deliver_s3(
                    target,
                    archive_root=archive_dir,
                    paths=files,
                    timeout=settings.review_archive_upload_timeout_seconds,
                    object_lock_days=settings.review_archive_s3_object_lock_days,
                )
            elif settings.review_archive_upload_url.strip():
                delivery_results = await deliver_files(
                    settings.review_archive_upload_url,
                    archive_root=archive_dir,
                    paths=files,
                    token=settings.review_archive_upload_token,
                    timeout=settings.review_archive_upload_timeout_seconds,
                )
        except ArchiveDeliveryError as exc:
            # 失败也必须留档：先落投递记录再抛错，数据库一行不删
            _record_deliveries(session, exc.results)
            await session.commit()
            raise
        if delivery_results:
            _record_deliveries(session, delivery_results)
            delivered = sum(1 for item in delivery_results if item.success)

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
                "delivered": delivered,
                "encrypted": bool(key_id),
                "key_id": key_id,
                "manifest": manifest_path.name if manifest_path is not None else "",
                "signature": signature_path.name if signature_path is not None else "",
            },
        )

    return PurgeReport(
        deleted=int(result.rowcount or 0),
        archived=len(reviews) if archive_dir is not None else 0,
        archive_paths=tuple(archive_paths),
        manifest_path=manifest_path,
        signature_path=signature_path,
        delivered=delivered,
        key_id=key_id,
        tenants=tenants,
    )
