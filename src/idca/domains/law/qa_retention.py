"""法规问答记录归档式清理：删除前把过期问答落盘，链路上任一环节失败都不删。

归档复用审查留存的同一套链路（[archive.py](../reviews/archive.py)）：每租户一份
gzip NDJSON → 可选密钥环加密（AES-256-GCM）→ SHA-256 清单 → 可选 HMAC 签名 →
投递到 S3（优先）或 HTTP 网关。加密密钥、签名密钥与投递目标复用
`IDCA_REVIEW_ARCHIVE_*` 配置——一次部署只维护一套归档基础设施；本地归档目录
由 `IDCA_LAW_QA_ARCHIVE_DIR` 单独指定、文件名前缀区别于审查归档。
投递结果逐文件写 `archive_deliveries`（成功失败都留档），删除按租户写审计
`law_qa_records_purged`；任一环节失败抛出异常且数据库一行不删。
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
from idca.platform.models import LawQaRecord

# 问答记录默认留存天数：与历史行为（180 天）保持一致，脚本 --days 可覆盖
PURGE_DEFAULT_DAYS = 180

# 清理是运维动作，没有登录态；固定标识与审查清理保持一致
PURGE_ACTOR = "ops-script"


@dataclass(frozen=True)
class QaPurgeReport:
    """一次清理的结果：删除条数、归档条数、文件、清单、签名、密钥与投递数量。"""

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


def qa_record_payload(record: LawQaRecord, archived_at: datetime) -> dict:
    """把一条问答记录展开成可长期留存的扁平记录：完整结论快照与反馈都在内。"""
    return {
        "archived_at": _iso(archived_at),
        "qa_record": {
            "id": record.id,
            "tenant_id": record.tenant_id,
            "question": record.question,
            "law_code": record.law_code,
            "prompt_version": record.prompt_version,
            "status": record.status,
            "refusal_reason": record.refusal_reason,
            "conclusion": record.conclusion,
            "result": record.result or {},
            "feedback": record.feedback,
            "feedback_note": record.feedback_note,
            "feedback_reason": record.feedback_reason,
            "feedback_by": record.feedback_by,
            "feedback_at": _iso(record.feedback_at),
            "created_by": record.created_by,
            "created_at": _iso(record.created_at),
        },
    }


def archive_path_for(archive_dir: Path, tenant_id: str, now: datetime) -> Path:
    """按租户拆分归档文件；`law-qa-` 前缀与审查归档区分。"""
    return archive_dir / tenant_id / f"law-qa-{stamp(now)}.ndjson.gz"


async def purge_records(
    session: AsyncSession,
    *,
    days: int = PURGE_DEFAULT_DAYS,
    archive_dir: Path | None = None,
    dry_run: bool = False,
    now: datetime | None = None,
) -> QaPurgeReport:
    """删除早于保留期的问答记录，返回删除与归档统计。

    `archive_dir` 传目录则先归档（写盘、加密、清单、签名、投递全部成功）再删除；
    显式传 `None` 表示不归档直接删除（仅限人工确认）。`days <= 0` 抛 `ValueError`，
    避免误清空全部历史。投放失败时先落 `archive_deliveries` 再抛错，数据库不删。
    """
    if days <= 0:
        raise ValueError("保留天数必须大于 0")
    moment = now or datetime.now(UTC)
    cutoff = moment - timedelta(days=days)
    condition = LawQaRecord.created_at < cutoff
    if dry_run:
        total = await session.scalar(
            select(func.count()).select_from(LawQaRecord).where(condition)
        )
        return QaPurgeReport(deleted=int(total or 0))

    records = list(await session.scalars(select(LawQaRecord).where(condition)))
    if not records:
        return QaPurgeReport()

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
        groups: dict[str, list[LawQaRecord]] = {}
        for record in records:
            groups.setdefault(record.tenant_id, []).append(record)
        entries: list[dict] = []
        for tenant_id, items in sorted(groups.items()):
            target = archive_path_for(archive_dir, tenant_id, moment)
            write_archive(
                target, [qa_record_payload(item, moment) for item in items]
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
            archive_dir / f"manifest-law-qa-{stamp(moment)}.json", entries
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

    record_ids = [record.id for record in records]
    result = await session.execute(
        delete(LawQaRecord)
        .where(LawQaRecord.id.in_(record_ids))
        .execution_options(synchronize_session=False)
    )
    await session.commit()

    # 清理本身也要留痕：按租户记录删了多少、归档到哪份文件
    tenants: dict[str, int] = {}
    for record in records:
        tenants[record.tenant_id] = tenants.get(record.tenant_id, 0) + 1
    for tenant_id, count in sorted(tenants.items()):
        await record_audit(
            session,
            event="law_qa_records_purged",
            tenant_id=tenant_id,
            actor_email=PURGE_ACTOR,
            detail={
                "count": count,
                "retention_days": days,
                "archived": count if archive_dir is not None else 0,
                "delivered": delivered,
                "encrypted": bool(key_id),
                "key_id": key_id,
                "manifest": manifest_path.name if manifest_path is not None else "",
                "signature": signature_path.name if signature_path is not None else "",
            },
        )

    return QaPurgeReport(
        deleted=int(result.rowcount or 0),
        archived=len(records) if archive_dir is not None else 0,
        archive_paths=tuple(archive_paths),
        manifest_path=manifest_path,
        signature_path=signature_path,
        delivered=delivered,
        key_id=key_id,
        tenants=tenants,
    )