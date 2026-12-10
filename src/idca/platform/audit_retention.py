"""审计日志归档式清理：删除前先把过期流水落盘，链路上任一环节失败都不删。

归档复用审查留存的同一套链路（[archive.py](../domains/reviews/archive.py)）：
每租户一份 gzip NDJSON → 可选密钥环加密（AES-256-GCM）→ SHA-256 清单 →
可选 HMAC 签名 → 投递到 S3（优先）或 HTTP 网关。加密密钥、签名密钥与投递
目标复用 `IDCA_REVIEW_ARCHIVE_*` 配置；本地归档目录由 `IDCA_AUDIT_ARCHIVE_DIR`
单独指定、文件名前缀 `audit-` 与其他归档区分。没有租户归属的流水归入
`_platform` 目录，避免散落在归档根目录与清单混淆。
投递结果逐文件写 `archive_deliveries`；删除按租户写审计 `audit_logs_purged`。
"""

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
    encrypt_file,
    load_archive_key,
    record_deliveries,
    resolve_key_ring,
    s3_target,
    sha256_file,
    sign_manifest,
    stamp,
    write_archive,
    write_manifest,
)
from idca.platform.audit import record_audit
from idca.platform.config import get_settings
from idca.platform.models import AuditLog

# 清理是运维动作，没有登录态；固定标识与其他留存清理保持一致
PURGE_ACTOR = "ops-script"
# 没有租户归属的流水（如平台级流水）的归档目录名
PLATFORM_TENANT = "_platform"


@dataclass(frozen=True)
class AuditPurgeReport:
    """一次审计清理的结果：删除条数、归档条数、文件、清单、签名、密钥与投递数量。"""

    deleted: int = 0
    archived: int = 0
    archive_paths: tuple[Path, ...] = ()
    manifest_path: Path | None = None
    signature_path: Path | None = None
    delivered: int = 0
    key_id: str = ""
    tenants: dict[str, int] = field(default_factory=dict)


def _iso(value: datetime | None) -> str | None:
    """SQLite 读回的时间不带时区，统一按 UTC 输出。"""
    if value is None:
        return None
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return aware.astimezone(UTC).isoformat()


def audit_record_payload(row: AuditLog, archived_at: datetime) -> dict:
    """把一条审计流水展开成可长期留存的扁平记录。"""
    return {
        "archived_at": _iso(archived_at),
        "audit_log": {
            "id": row.id,
            "tenant_id": row.tenant_id,
            "event": row.event,
            "actor_id": row.actor_id,
            "actor_email": row.actor_email,
            "ip": row.ip,
            "user_agent": row.user_agent,
            "trace_id": row.trace_id,
            "detail": row.detail or {},
            "created_at": _iso(row.created_at),
        },
    }


def archive_path_for(archive_dir: Path, tenant_id: str, now: datetime) -> Path:
    """按租户拆分归档文件；`audit-` 前缀与审查/问答归档区分。"""
    return archive_dir / (tenant_id or PLATFORM_TENANT) / f"audit-{stamp(now)}.ndjson.gz"


async def purge_audit_logs(
    session: AsyncSession,
    *,
    retention_days: int,
    archive_dir: Path | None = None,
    dry_run: bool = False,
    now: datetime | None = None,
) -> AuditPurgeReport:
    """删除早于保留期的审计流水，返回删除与归档统计。

    `archive_dir` 传目录则先归档（写盘、加密、清单、签名、投递全部成功）再删除；
    显式传 `None` 表示不归档直接删除（仅限人工确认）。`retention_days <= 0`
    视为不清理、返回空报告；投递失败时先落 `archive_deliveries` 再抛错，数据库不删。
    """
    if retention_days <= 0:
        return AuditPurgeReport()
    moment = now or datetime.now(UTC)
    cutoff = moment - timedelta(days=retention_days)
    condition = AuditLog.created_at < cutoff
    if dry_run:
        matched = await session.scalar(
            select(func.count()).select_from(AuditLog).where(condition)
        )
        return AuditPurgeReport(deleted=int(matched or 0))

    rows = list(await session.scalars(select(AuditLog).where(condition)))
    if not rows:
        return AuditPurgeReport()

    archive_paths: list[Path] = []
    manifest_path: Path | None = None
    signature_path: Path | None = None
    delivered = 0
    key_id = ""
    if archive_dir is not None:
        settings = get_settings()
        try:
            ring = await resolve_key_ring(settings)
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
        groups: dict[str, list[AuditLog]] = {}
        for row in rows:
            groups.setdefault(row.tenant_id, []).append(row)
        entries: list[dict] = []
        for tenant_id, items in sorted(groups.items()):
            target = archive_path_for(archive_dir, tenant_id, moment)
            write_archive(
                target, [audit_record_payload(item, moment) for item in items]
            )
            if ring is not None:
                key_id, active_key = ring.active_key()
                target = encrypt_file(target, active_key, key_id=key_id)
            entries.append(
                {
                    "tenant_id": tenant_id,
                    "file": f"{tenant_id or PLATFORM_TENANT}/{target.name}",
                    "records": len(items),
                    "bytes": target.stat().st_size,
                    "sha256": sha256_file(target),
                    "encrypted": ring is not None,
                    "key_id": key_id,
                }
            )
            archive_paths.append(target)
        manifest_path = write_manifest(
            archive_dir / f"manifest-audit-{stamp(moment)}.json", entries
        )
        if signing_key is not None:
            signature_path = sign_manifest(manifest_path, signing_key)
        files = list(archive_paths) + [manifest_path]
        if signature_path is not None:
            files.append(signature_path)
        target_s3 = s3_target(settings)
        delivery_results: list[DeliveryResult] = []
        try:
            if target_s3 is not None:
                delivery_results = await deliver_s3(
                    target_s3,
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
            record_deliveries(session, exc.results)
            await session.commit()
            raise
        if delivery_results:
            record_deliveries(session, delivery_results)
            delivered = sum(1 for item in delivery_results if item.success)

    row_ids = [row.id for row in rows]
    result = await session.execute(
        delete(AuditLog)
        .where(AuditLog.id.in_(row_ids))
        .execution_options(synchronize_session=False)
    )
    await session.commit()

    # 清理本身也要留痕：按租户记录删了多少、归档到哪份文件
    tenants: dict[str, int] = {}
    for row in rows:
        tenants[row.tenant_id] = tenants.get(row.tenant_id, 0) + 1
    for tenant_id, count in sorted(tenants.items()):
        await record_audit(
            session,
            event="audit_logs_purged",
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
                "signature": (
                    signature_path.name if signature_path is not None else ""
                ),
            },
        )

    return AuditPurgeReport(
        deleted=int(result.rowcount or 0),
        archived=len(rows) if archive_dir is not None else 0,
        archive_paths=tuple(archive_paths),
        manifest_path=manifest_path,
        signature_path=signature_path,
        delivered=delivered,
        key_id=key_id,
        tenants=tenants,
    )