"""审查留存清理：按租户 gzip 归档、清单校验、归档失败不删、审计与 dry-run。"""

import base64
import gzip
import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from conftest import TENANT_A, TENANT_B
from sqlalchemy import select

import idca.domains.reviews.retention as retention_module
from idca.domains.reviews.archive import (
    ArchiveDeliveryError,
    DeliveryResult,
    decrypt_file,
    load_archive_key,
    load_key_ring,
    verify_manifest,
)
from idca.domains.reviews.retention import purge_reviews
from idca.domains.reviews.retention_worker import ReviewRetentionWorker
from idca.platform.config import get_settings
from idca.platform.models import (
    ArchiveDelivery,
    AuditLog,
    Evidence,
    Finding,
    FindingDecision,
    Review,
    ReviewJob,
)

KEY_B64 = base64.b64encode(bytes(range(32))).decode()


@pytest_asyncio.fixture
async def db():
    from idca.platform.db import get_session_factory, init_db

    await init_db()
    async with get_session_factory()() as session:
        yield session


async def _review_with_finding(
    session, *, status: str, days_ago: int, tenant_id: str = TENANT_A
) -> tuple:
    review = Review(
        tenant_id=tenant_id,
        document_id="not-exist",
        document_filename="retention.txt",
        status=status,
        created_at=datetime.now(UTC) - timedelta(days=days_ago),
    )
    session.add(review)
    await session.flush()
    finding = Finding(
        tenant_id=tenant_id,
        review_id=review.id,
        rule_id="CN-PIPL-01-001",
        rule_name="测试风险",
        category="告知同意",
        severity="high",
        law="《个人信息保护法》",
        article="第十三条",
        suggestion="补充告知",
    )
    session.add(finding)
    await session.flush()
    evidence = Evidence(
        tenant_id=tenant_id,
        finding_id=finding.id,
        quote="原文引用",
        char_start=0,
        char_end=4,
    )
    job = ReviewJob(
        tenant_id=tenant_id,
        review_id=review.id,
        status="done" if status == "completed" else status,
        finished_at=datetime.now(UTC),
    )
    session.add_all([evidence, job])
    await session.commit()
    return review, finding, evidence, job


async def _exists(session, model, row_id: str) -> bool:
    session.expire_all()
    return await session.scalar(select(model.id).where(model.id == row_id)) is not None


def _archive_files(directory: Path) -> list[Path]:
    return sorted(directory.glob("*/reviews-*.ndjson.gz"))


def _read_records(path: Path) -> list[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


async def test_purge_removes_expired_terminal_reviews(db, tmp_path):
    old_review, old_finding, old_evidence, old_job = await _review_with_finding(
        db, status="completed", days_ago=90
    )
    old_failed, _, _, _ = await _review_with_finding(db, status="failed", days_ago=60)
    recent, _, _, _ = await _review_with_finding(db, status="completed", days_ago=1)
    running, _, _, _ = await _review_with_finding(db, status="running", days_ago=90)

    ids = {
        "old_review": old_review.id,
        "old_finding": old_finding.id,
        "old_evidence": old_evidence.id,
        "old_job": old_job.id,
        "old_failed": old_failed.id,
        "recent": recent.id,
        "running": running.id,
    }

    dry = await purge_reviews(db, retention_days=30, archive_dir=tmp_path, dry_run=True)
    assert dry.deleted >= 2
    assert dry.archived == 0
    assert _archive_files(tmp_path) == []
    assert await _exists(db, Review, ids["old_review"])

    report = await purge_reviews(db, retention_days=30, archive_dir=tmp_path)
    assert report.deleted >= 2
    assert report.archived == report.deleted
    assert report.archive_paths
    assert all(path.exists() for path in report.archive_paths)
    assert report.manifest_path is not None and report.manifest_path.exists()

    assert not await _exists(db, Review, ids["old_review"])
    assert not await _exists(db, Finding, ids["old_finding"])
    assert not await _exists(db, Evidence, ids["old_evidence"])
    assert not await _exists(db, ReviewJob, ids["old_job"])
    assert not await _exists(db, Review, ids["old_failed"])
    assert await _exists(db, Review, ids["recent"])
    assert await _exists(db, Review, ids["running"])

    # 清理本身写审计：按租户一行，操作者固定为 ops-script
    audit = list(
        await db.scalars(
            select(AuditLog).where(
                AuditLog.event == "reviews_purged", AuditLog.tenant_id == TENANT_A
            )
        )
    )
    assert audit
    assert audit[-1].actor_email == "ops-script"
    assert audit[-1].detail["count"] >= 1
    assert audit[-1].detail["retention_days"] == 30


async def test_archive_contains_findings_evidence_and_job(db, tmp_path):
    review, finding, evidence, job = await _review_with_finding(
        db, status="completed", days_ago=90
    )

    report = await purge_reviews(db, retention_days=30, archive_dir=tmp_path)
    assert report.deleted == 1

    records = _read_records(report.archive_paths[0])
    assert len(records) == 1
    record = records[0]
    assert record["review"]["id"] == review.id
    assert record["review"]["document_filename"] == "retention.txt"
    assert record["job"]["id"] == job.id
    assert record["job"]["status"] == "done"
    assert [item["rule_id"] for item in record["findings"]] == [finding.rule_id]
    assert record["findings"][0]["evidences"][0]["quote"] == evidence.quote
    assert record["findings"][0]["severity"] == "high"


async def test_archive_contains_decision_history(db, tmp_path):
    """复核历史要随审查一起归档，并在删除时一并清理。"""
    review, finding, _, _ = await _review_with_finding(db, status="completed", days_ago=90)
    decision = FindingDecision(
        tenant_id=TENANT_A,
        review_id=review.id,
        finding_id=finding.id,
        rule_id=finding.rule_id,
        rule_name=finding.rule_name,
        decision="accepted",
        note="归档前确认",
        actor_id="user-1",
        actor_email="reviewer@idca.local",
    )
    db.add(decision)
    await db.commit()
    decision_id = decision.id

    report = await purge_reviews(db, retention_days=30, archive_dir=tmp_path)
    record = _read_records(report.archive_paths[0])[0]
    assert record["decisions"][0]["decision"] == "accepted"
    assert record["decisions"][0]["note"] == "归档前确认"
    assert record["decisions"][0]["actor_email"] == "reviewer@idca.local"
    assert not await _exists(db, FindingDecision, decision_id)


async def test_archive_splits_by_tenant_with_manifest(db, tmp_path):
    """两个租户各一份 gzip 文件，清单逐份记录条数、字节数与 SHA-256。"""
    await _review_with_finding(db, status="completed", days_ago=90, tenant_id=TENANT_A)
    await _review_with_finding(db, status="completed", days_ago=90, tenant_id=TENANT_B)

    report = await purge_reviews(db, retention_days=30, archive_dir=tmp_path)
    assert report.deleted == 2
    assert len(report.archive_paths) == 2
    assert {path.parent.name for path in report.archive_paths} == {TENANT_A, TENANT_B}

    manifest = json.loads(report.manifest_path.read_text(encoding="utf-8"))
    assert len(manifest["files"]) == 2
    for entry in manifest["files"]:
        target = tmp_path / entry["file"]
        assert target.exists()
        assert entry["records"] == 1
        assert entry["bytes"] == target.stat().st_size
        assert entry["sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()


async def test_archive_failure_keeps_rows(db, tmp_path):
    review, finding, _, _ = await _review_with_finding(db, status="completed", days_ago=90)
    review_id, finding_id = review.id, finding.id
    blocker = tmp_path / "blocked"
    blocker.write_text("not a directory", encoding="utf-8")

    with pytest.raises(OSError):
        await purge_reviews(db, retention_days=30, archive_dir=blocker / "archives")

    assert await _exists(db, Review, review_id)
    assert await _exists(db, Finding, finding_id)


async def test_explicit_no_archive_deletes_without_file(db, tmp_path):
    review, _, _, _ = await _review_with_finding(db, status="completed", days_ago=90)
    review_id = review.id

    report = await purge_reviews(db, retention_days=30, archive_dir=None)
    assert report.deleted >= 1
    assert report.archived == 0
    assert report.archive_paths == ()
    assert report.manifest_path is None
    assert list(tmp_path.iterdir()) == []
    assert not await _exists(db, Review, review_id)


async def test_dry_run_keeps_rows_and_writes_nothing(db, tmp_path):
    review, _, _, _ = await _review_with_finding(db, status="completed", days_ago=90)
    report = await purge_reviews(db, retention_days=30, archive_dir=tmp_path, dry_run=True)
    assert report.deleted >= 1
    assert _archive_files(tmp_path) == []
    assert not list(tmp_path.glob("manifest-*.json"))
    assert await _exists(db, Review, review.id)


async def test_zero_retention_disables_purge(db, tmp_path):
    review, _, _, _ = await _review_with_finding(db, status="completed", days_ago=3650)
    report = await purge_reviews(db, retention_days=0, archive_dir=tmp_path)
    assert report.deleted == 0
    assert report.archived == 0
    assert _archive_files(tmp_path) == []
    assert await _exists(db, Review, review.id)


async def test_archive_encrypts_when_key_configured(db, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "review_archive_key", KEY_B64)
    review, _, _, _ = await _review_with_finding(db, status="completed", days_ago=90)

    report = await purge_reviews(db, retention_days=30, archive_dir=tmp_path)
    path = report.archive_paths[0]
    assert path.suffix == ".enc"
    assert not path.with_suffix("").exists(), "明文 gzip 不应保留"

    plain = decrypt_file(path, load_archive_key(KEY_B64))
    records = [
        json.loads(line)
        for line in gzip.decompress(plain).decode("utf-8").splitlines()
        if line.strip()
    ]
    assert review.id in {record["review"]["id"] for record in records}

    entry = json.loads(report.manifest_path.read_text(encoding="utf-8"))["files"][0]
    assert entry["encrypted"] is True
    assert entry["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()


async def test_archive_signs_manifest(db, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "review_archive_signing_key", KEY_B64)
    await _review_with_finding(db, status="completed", days_ago=90)

    report = await purge_reviews(db, retention_days=30, archive_dir=tmp_path)
    assert report.signature_path is not None
    assert verify_manifest(
        report.manifest_path, report.signature_path, load_archive_key(KEY_B64)
    )


async def test_invalid_archive_key_aborts_before_delete(db, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "review_archive_key", "not-base64")
    review, _, _, _ = await _review_with_finding(db, status="completed", days_ago=90)

    with pytest.raises(ArchiveDeliveryError):
        await purge_reviews(db, retention_days=30, archive_dir=tmp_path)
    assert await _exists(db, Review, review.id)


async def test_delivery_failure_keeps_rows(db, tmp_path, monkeypatch):
    monkeypatch.setattr(
        get_settings(), "review_archive_upload_url", "https://oss.example.com"
    )

    async def fail(*args, **kwargs):
        raise ArchiveDeliveryError("投递失败")

    monkeypatch.setattr(retention_module, "deliver_files", fail)
    review, finding, _, _ = await _review_with_finding(
        db, status="completed", days_ago=90
    )
    review_id, finding_id = review.id, finding.id

    with pytest.raises(ArchiveDeliveryError):
        await purge_reviews(db, retention_days=30, archive_dir=tmp_path)

    assert await _exists(db, Review, review_id)
    assert await _exists(db, Finding, finding_id)


async def test_delivery_counts_files(db, tmp_path, monkeypatch):
    base = f"https://oss.example.com/{uuid.uuid4().hex}"
    monkeypatch.setattr(get_settings(), "review_archive_upload_url", base)
    delivered: list[int] = []

    async def fake(url, *, paths, **kwargs):
        delivered.append(len(paths))
        return [
            DeliveryResult(
                relative=path.name,
                url=f"{url}/{path.name}",
                backend="http",
                success=True,
                attempts=1,
                bytes=path.stat().st_size,
            )
            for path in paths
        ]

    monkeypatch.setattr(retention_module, "deliver_files", fake)
    await _review_with_finding(db, status="completed", days_ago=90)

    report = await purge_reviews(db, retention_days=30, archive_dir=tmp_path)
    assert report.delivered == 2  # 归档文件 + 清单
    assert delivered == [2]

    rows = list(
        await db.scalars(
            select(ArchiveDelivery).where(
                ArchiveDelivery.target_url.like(f"{base}/%")
            )
        )
    )
    assert len(rows) == 2
    assert {row.status for row in rows} == {"success"}
    assert all(row.backend == "http" for row in rows)


async def test_delivery_failure_records_rows(db, tmp_path, monkeypatch):
    base = f"https://oss.example.com/{uuid.uuid4().hex}"
    monkeypatch.setattr(get_settings(), "review_archive_upload_url", base)

    async def fail(*args, **kwargs):
        raise ArchiveDeliveryError(
            "投递失败",
            [
                DeliveryResult(
                    relative="tenant-a/reviews.ndjson.gz.enc",
                    url=f"{base}/tenant-a/reviews.ndjson.gz.enc",
                    backend="http",
                    success=False,
                    attempts=2,
                    bytes=10,
                    error="HTTP 503",
                )
            ],
        )

    monkeypatch.setattr(retention_module, "deliver_files", fail)
    await _review_with_finding(db, status="completed", days_ago=90)

    with pytest.raises(ArchiveDeliveryError):
        await purge_reviews(db, retention_days=30, archive_dir=tmp_path)

    rows = list(
        await db.scalars(
            select(ArchiveDelivery).where(
                ArchiveDelivery.target_url.like(f"{base}/%")
            )
        )
    )
    assert len(rows) == 1
    assert rows[0].status == "failed"
    assert rows[0].attempts == 2
    assert rows[0].error == "HTTP 503"


async def test_archive_uses_key_ring_active_key(db, tmp_path, monkeypatch):
    key_b64 = base64.b64encode(bytes(range(32))).decode()
    rotated_b64 = base64.b64encode(bytes(range(1, 33))).decode()
    monkeypatch.setattr(
        get_settings(),
        "review_archive_keys",
        json.dumps({"active": "k2", "keys": {"k1": key_b64, "k2": rotated_b64}}),
    )
    await _review_with_finding(db, status="completed", days_ago=90)

    report = await purge_reviews(db, retention_days=30, archive_dir=tmp_path)
    assert report.key_id == "k2"
    entry = json.loads(report.manifest_path.read_text(encoding="utf-8"))["files"][0]
    assert entry["key_id"] == "k2"

    ring = load_key_ring(
        json.dumps({"active": "k2", "keys": {"k1": key_b64, "k2": rotated_b64}})
    )
    plain = decrypt_file(report.archive_paths[0], ring=ring)
    assert gzip.decompress(plain)


async def test_retention_worker_runs_once(db, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "review_retention_days", 30)
    monkeypatch.setattr(get_settings(), "review_archive_dir", str(tmp_path))
    await _review_with_finding(db, status="completed", days_ago=90)

    report = await ReviewRetentionWorker().run_once()
    assert report.deleted >= 1
    assert report.archive_paths


async def test_retention_worker_disabled_by_default():
    worker = ReviewRetentionWorker()
    await worker.start()
    assert not worker.running
    await worker.stop()
