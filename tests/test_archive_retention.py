"""归档文件与投递记录留存清理、失败投递重试。"""

import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from conftest import TENANT_A
from sqlalchemy import func, select

import idca.domains.reviews.archive_retention as archive_retention
from idca.domains.reviews.archive import ArchiveDeliveryError, DeliveryResult
from idca.domains.reviews.archive_retention import (
    purge_archives,
    purge_delivery_records,
    retry_failed_deliveries,
)
from idca.platform.config import get_settings
from idca.platform.models import ArchiveDelivery, AuditLog


@pytest_asyncio.fixture
async def db():
    from idca.platform.db import get_session_factory, init_db

    await init_db()
    async with get_session_factory()() as session:
        yield session


def _touch(path, days_ago: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"archive-data")
    stamp = (datetime.now(UTC) - timedelta(days=days_ago)).timestamp()
    os.utime(path, (stamp, stamp))


async def test_purge_archives_deletes_expired_files_and_audits(db, tmp_path):
    old = tmp_path / TENANT_A / "reviews-old.ndjson.gz.enc"
    fresh = tmp_path / TENANT_A / "reviews-new.ndjson.gz.enc"
    manifest = tmp_path / "manifest-old.json"
    _touch(old, 90)
    _touch(fresh, 1)
    _touch(manifest, 90)

    report = await purge_archives(db, retention_days=30, archive_dir=tmp_path)

    assert report.deleted_files == 2
    assert report.deleted_bytes == 24
    assert report.tenants == {TENANT_A: 1}
    assert not old.exists()
    assert not manifest.exists()
    assert fresh.exists()

    audit = await db.scalar(
        select(AuditLog)
        .where(AuditLog.event == "review_archives_purged")
        .order_by(AuditLog.created_at.desc())
        .limit(1)
    )
    assert audit is not None
    assert audit.tenant_id == TENANT_A
    assert audit.detail["count"] == 1
    assert audit.detail["retention_days"] == 30


async def test_purge_archives_dry_run_keeps_files_and_audit(db, tmp_path):
    old = tmp_path / TENANT_A / "reviews-old.ndjson.gz"
    _touch(old, 90)
    before = await db.scalar(
        select(func.count())
        .select_from(AuditLog)
        .where(AuditLog.event == "review_archives_purged")
    )

    report = await purge_archives(
        db, retention_days=30, archive_dir=tmp_path, dry_run=True
    )

    assert report.deleted_files == 1
    assert old.exists()
    after = await db.scalar(
        select(func.count())
        .select_from(AuditLog)
        .where(AuditLog.event == "review_archives_purged")
    )
    assert after == before


async def test_purge_archives_zero_days_is_noop(db, tmp_path):
    old = tmp_path / TENANT_A / "reviews-old.ndjson.gz"
    _touch(old, 90)

    report = await purge_archives(db, retention_days=0, archive_dir=tmp_path)

    assert report.deleted_files == 0
    assert old.exists()


async def test_purge_delivery_records_only_expired(db):
    token = uuid.uuid4().hex
    now = datetime.now(UTC)
    old = ArchiveDelivery(
        tenant_id=TENANT_A,
        archive_file=f"{token}/old.ndjson.gz.enc",
        target_url="https://oss.example.com/old",
        status="success",
        created_at=now - timedelta(days=90),
    )
    fresh = ArchiveDelivery(
        tenant_id=TENANT_A,
        archive_file=f"{token}/new.ndjson.gz.enc",
        target_url="https://oss.example.com/new",
        status="success",
        created_at=now,
    )
    db.add_all([old, fresh])
    await db.commit()
    old_id, fresh_id = old.id, fresh.id

    preview = await purge_delivery_records(db, retention_days=30, dry_run=True)
    assert preview >= 1
    assert await db.get(ArchiveDelivery, old_id) is not None

    deleted = await purge_delivery_records(db, retention_days=30)
    assert deleted >= 1
    db.expire_all()
    assert await db.get(ArchiveDelivery, old_id) is None
    assert await db.get(ArchiveDelivery, fresh_id) is not None


async def test_retry_failed_deliveries_appends_success(db, tmp_path, monkeypatch):
    monkeypatch.setattr(
        get_settings(), "review_archive_upload_url", "https://oss.example.com"
    )
    relative = f"{TENANT_A}/retry-{uuid.uuid4().hex}.ndjson.gz.enc"
    _touch(tmp_path / relative, 0)
    db.add(
        ArchiveDelivery(
            tenant_id=TENANT_A,
            archive_file=relative,
            target_url="https://oss.example.com/failed",
            status="failed",
            attempts=2,
            error="HTTP 503",
        )
    )
    await db.commit()

    async def fake(url, *, archive_root, paths, **kwargs):
        return [
            DeliveryResult(
                relative=path.relative_to(archive_root).as_posix(),
                url=f"{url}/{path.relative_to(archive_root).as_posix()}",
                backend="http",
                success=True,
                attempts=1,
                bytes=path.stat().st_size,
            )
            for path in paths
        ]

    monkeypatch.setattr(archive_retention, "deliver_files", fake)
    report = await retry_failed_deliveries(db, archive_dir=tmp_path, limit=200)

    assert report.succeeded >= 1
    rows = list(
        await db.scalars(
            select(ArchiveDelivery).where(ArchiveDelivery.archive_file == relative)
        )
    )
    assert any(row.status == "success" for row in rows)


async def test_retry_skips_missing_local_files(db, tmp_path, monkeypatch):
    monkeypatch.setattr(
        get_settings(), "review_archive_upload_url", "https://oss.example.com"
    )
    relative = f"{TENANT_A}/missing-{uuid.uuid4().hex}.ndjson.gz.enc"
    db.add(
        ArchiveDelivery(
            tenant_id=TENANT_A,
            archive_file=relative,
            target_url="https://oss.example.com/missing",
            status="failed",
            attempts=2,
            error="HTTP 503",
        )
    )
    await db.commit()

    async def fail(*args, **kwargs):
        raise AssertionError("本地文件缺失时不应尝试投递")

    monkeypatch.setattr(archive_retention, "deliver_files", fail)
    report = await retry_failed_deliveries(db, archive_dir=tmp_path, limit=200)

    assert report.attempted == 0
    assert report.skipped >= 1


async def test_retry_requires_delivery_target(db, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "review_archive_upload_url", "")
    monkeypatch.setattr(get_settings(), "review_archive_s3_bucket", "")
    relative = f"{TENANT_A}/retry-{uuid.uuid4().hex}.ndjson.gz.enc"
    _touch(tmp_path / relative, 0)
    db.add(
        ArchiveDelivery(
            tenant_id=TENANT_A,
            archive_file=relative,
            target_url="https://oss.example.com/failed",
            status="failed",
            attempts=1,
            error="HTTP 503",
        )
    )
    await db.commit()

    with pytest.raises(ArchiveDeliveryError):
        await retry_failed_deliveries(db, archive_dir=tmp_path, limit=10)
