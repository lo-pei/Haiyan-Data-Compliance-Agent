"""法规问答记录归档式清理：按租户 gzip 归档、加密与签名、投递记录、失败不删与审计。

测试库在同一进程内跨用例共享：精确计数一律用一次性租户隔离，ORM 行 id 在
创建后立即取出（`_exists` 里的 `expire_all` 会让之后访问过期实例的属性触发
异步上下文之外的惰性加载）。
"""

import base64
import gzip
import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from conftest import TENANT_A
from sqlalchemy import select

import idca.domains.law.qa_retention as qa_retention_module
from idca.domains.law.qa_retention import purge_records
from idca.domains.reviews.archive import (
    ArchiveDeliveryError,
    DeliveryResult,
    decrypt_file,
    load_archive_key,
    load_key_ring,
    verify_manifest,
)
from idca.platform.config import get_settings
from idca.platform.models import ArchiveDelivery, AuditLog, LawQaRecord

KEY_B64 = base64.b64encode(bytes(range(32))).decode()


def _tenant() -> str:
    """一次性租户：断言精确计数时不受同进程其他用例的残留记录干扰。"""
    return uuid.uuid4().hex


@pytest_asyncio.fixture
async def db():
    from idca.platform.db import get_session_factory, init_db

    await init_db()
    async with get_session_factory()() as session:
        yield session


async def _qa_record(
    session,
    *,
    days_ago: int,
    tenant_id: str = TENANT_A,
    question: str = "个人信息的查阅权如何行使",
    status: str = "answered",
    **kwargs,
) -> str:
    """写入一条问答记录并返回 id（立即取出，避免实例过期后再访问）。"""
    record = LawQaRecord(
        tenant_id=tenant_id,
        question=question,
        law_code=kwargs.pop("law_code", "TESTQA"),
        prompt_version="law-qa-v1",
        status=status,
        created_at=datetime.now(UTC) - timedelta(days=days_ago),
        **kwargs,
    )
    session.add(record)
    await session.commit()
    return record.id


async def _exists(session, model, row_id: str) -> bool:
    session.expire_all()
    return await session.scalar(select(model.id).where(model.id == row_id)) is not None


def _tenant_paths(report, tenant_id: str) -> list[Path]:
    return [path for path in report.archive_paths if path.parent.name == tenant_id]


def _read_records(path: Path) -> list[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


async def _audit_rows(db, tenant_id: str) -> list[AuditLog]:
    return list(
        await db.scalars(
            select(AuditLog).where(
                AuditLog.event == "law_qa_records_purged",
                AuditLog.tenant_id == tenant_id,
            )
        )
    )


async def test_purge_archives_and_removes_expired_records(db, tmp_path):
    tenant = _tenant()
    old_a = await _qa_record(db, days_ago=400, tenant_id=tenant)
    old_b = await _qa_record(db, days_ago=200, tenant_id=tenant, question="个人信息能否转移")
    recent = await _qa_record(db, days_ago=1, tenant_id=tenant)

    dry = await purge_records(db, days=180, archive_dir=tmp_path, dry_run=True)
    assert dry.deleted >= 2
    assert dry.archived == 0
    assert _tenant_paths(dry, tenant) == []
    assert list(tmp_path.rglob("law-qa-*.ndjson.gz")) == []
    assert await _exists(db, LawQaRecord, old_a)

    report = await purge_records(db, days=180, archive_dir=tmp_path)
    assert report.deleted >= 2
    assert report.archived >= 2
    assert report.tenants.get(tenant) == 2
    mine = _tenant_paths(report, tenant)
    assert len(mine) == 1 and mine[0].exists()
    assert report.manifest_path is not None and report.manifest_path.exists()

    assert not await _exists(db, LawQaRecord, old_a)
    assert not await _exists(db, LawQaRecord, old_b)
    assert await _exists(db, LawQaRecord, recent)

    # 清理写审计：该租户一行，操作者固定 ops-script，带归档结果
    audit = await _audit_rows(db, tenant)
    assert len(audit) == 1
    assert audit[0].actor_email == "ops-script"
    assert audit[0].detail["count"] == 2
    assert audit[0].detail["retention_days"] == 180
    assert audit[0].detail["archived"] == 2


async def test_archive_payload_contains_snapshot_and_feedback(db, tmp_path):
    tenant = _tenant()
    result_snapshot = {
        "status": "answered",
        "conclusion": "应在设置页提供查阅入口。",
        "basis": [{"article_no": "第四十五条", "quote": "个人有权查阅、复制。"}],
        "confidence": 0.9,
    }
    record_id = await _qa_record(
        db,
        days_ago=400,
        tenant_id=tenant,
        result=result_snapshot,
        feedback="unhelpful",
        feedback_note="引用不完整",
        feedback_reason="citation_issue",
        feedback_by="reviewer@idca.local",
        feedback_at=datetime.now(UTC) - timedelta(days=399),
        created_by="reviewer@idca.local",
    )

    report = await purge_records(db, days=180, archive_dir=tmp_path)
    mine = _tenant_paths(report, tenant)
    assert len(mine) == 1
    payloads = {
        entry["qa_record"]["id"]: entry["qa_record"] for entry in _read_records(mine[0])
    }
    payload = payloads[record_id]
    assert payload["question"] == "个人信息的查阅权如何行使"
    assert payload["prompt_version"] == "law-qa-v1"
    assert payload["result"]["conclusion"] == "应在设置页提供查阅入口。"
    assert payload["result"]["basis"][0]["article_no"] == "第四十五条"
    assert payload["feedback"] == "unhelpful"
    assert payload["feedback_reason"] == "citation_issue"
    assert payload["feedback_note"] == "引用不完整"
    assert payload["feedback_at"]


async def test_archive_splits_by_tenant_with_manifest(db, tmp_path):
    tenant_a = _tenant()
    tenant_b = _tenant()
    await _qa_record(db, days_ago=400, tenant_id=tenant_a)
    await _qa_record(db, days_ago=400, tenant_id=tenant_b)

    report = await purge_records(db, days=180, archive_dir=tmp_path)
    assert report.tenants.get(tenant_a) == 1
    assert report.tenants.get(tenant_b) == 1
    mine = _tenant_paths(report, tenant_a) + _tenant_paths(report, tenant_b)
    assert len(mine) == 2
    assert {path.parent.name for path in mine} == {tenant_a, tenant_b}

    manifest = json.loads(report.manifest_path.read_text(encoding="utf-8"))
    entries = {entry["tenant_id"]: entry for entry in manifest["files"]}
    for tenant_id, path in ((tenant_a, _tenant_paths(report, tenant_a)[0]),
                            (tenant_b, _tenant_paths(report, tenant_b)[0])):
        entry = entries[tenant_id]
        assert entry["file"] == f"{tenant_id}/{path.name}"
        assert entry["records"] == 1
        assert entry["bytes"] == path.stat().st_size
        assert entry["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    # 按租户各写一条审计
    assert len(await _audit_rows(db, tenant_a)) == 1
    assert len(await _audit_rows(db, tenant_b)) == 1


async def test_archive_failure_keeps_rows(db, tmp_path):
    tenant = _tenant()
    record_id = await _qa_record(db, days_ago=400, tenant_id=tenant)
    blocker = tmp_path / "blocked"
    blocker.write_text("not a directory", encoding="utf-8")

    with pytest.raises(OSError):
        await purge_records(db, days=180, archive_dir=blocker / "archives")

    assert await _exists(db, LawQaRecord, record_id)
    assert await _audit_rows(db, tenant) == []


async def test_explicit_no_archive_deletes_without_file(db, tmp_path):
    tenant = _tenant()
    record_id = await _qa_record(db, days_ago=400, tenant_id=tenant)

    report = await purge_records(db, days=180, archive_dir=None)
    assert report.deleted >= 1
    assert report.archived == 0
    assert report.archive_paths == ()
    assert report.manifest_path is None
    assert list(tmp_path.iterdir()) == []
    assert report.tenants.get(tenant) == 1
    assert not await _exists(db, LawQaRecord, record_id)
    audit = await _audit_rows(db, tenant)
    assert len(audit) == 1
    assert audit[0].detail["archived"] == 0


async def test_zero_days_rejected(db, tmp_path):
    record_id = await _qa_record(db, days_ago=4000)
    with pytest.raises(ValueError):
        await purge_records(db, days=0, archive_dir=tmp_path)
    assert await _exists(db, LawQaRecord, record_id)


async def test_archive_encrypts_when_key_configured(db, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "review_archive_key", KEY_B64)
    tenant = _tenant()
    record_id = await _qa_record(db, days_ago=400, tenant_id=tenant)

    report = await purge_records(db, days=180, archive_dir=tmp_path)
    mine = _tenant_paths(report, tenant)
    assert len(mine) == 1
    path = mine[0]
    assert path.suffix == ".enc"
    assert not path.with_suffix("").exists(), "明文 gzip 不应保留"

    plain = decrypt_file(path, load_archive_key(KEY_B64))
    payloads = {
        json.loads(line)["qa_record"]["id"]
        for line in gzip.decompress(plain).decode("utf-8").splitlines()
        if line.strip()
    }
    assert record_id in payloads

    manifest = json.loads(report.manifest_path.read_text(encoding="utf-8"))
    entry = next(item for item in manifest["files"] if item["tenant_id"] == tenant)
    assert entry["encrypted"] is True
    assert entry["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert (await _audit_rows(db, tenant))[0].detail["encrypted"] is True


async def test_archive_signs_manifest(db, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "review_archive_signing_key", KEY_B64)
    await _qa_record(db, days_ago=400)

    report = await purge_records(db, days=180, archive_dir=tmp_path)
    assert report.signature_path is not None
    assert verify_manifest(
        report.manifest_path, report.signature_path, load_archive_key(KEY_B64)
    )


async def test_invalid_archive_key_aborts_before_delete(db, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "review_archive_key", "not-base64")
    record_id = await _qa_record(db, days_ago=400)

    with pytest.raises(ArchiveDeliveryError):
        await purge_records(db, days=180, archive_dir=tmp_path)
    assert await _exists(db, LawQaRecord, record_id)


async def test_delivery_failure_keeps_rows_and_records_rows(db, tmp_path, monkeypatch):
    base = f"https://oss.example.com/{uuid.uuid4().hex}"
    tenant = _tenant()
    monkeypatch.setattr(get_settings(), "review_archive_upload_url", base)

    async def fail(*args, **kwargs):
        raise ArchiveDeliveryError(
            "投递失败",
            [
                DeliveryResult(
                    relative=f"{tenant}/law-qa-x.ndjson.gz.enc",
                    url=f"{base}/{tenant}/law-qa-x.ndjson.gz.enc",
                    backend="http",
                    success=False,
                    attempts=2,
                    bytes=10,
                    error="HTTP 503",
                )
            ],
        )

    monkeypatch.setattr(qa_retention_module, "deliver_files", fail)
    record_id = await _qa_record(db, days_ago=400, tenant_id=tenant)

    with pytest.raises(ArchiveDeliveryError):
        await purge_records(db, days=180, archive_dir=tmp_path)

    assert await _exists(db, LawQaRecord, record_id)
    rows = list(
        await db.scalars(
            select(ArchiveDelivery).where(ArchiveDelivery.target_url.like(f"{base}/%"))
        )
    )
    assert len(rows) == 1
    assert rows[0].status == "failed"
    assert rows[0].attempts == 2
    assert rows[0].error == "HTTP 503"
    assert rows[0].tenant_id == tenant


async def test_delivery_counts_files_and_records_success(db, tmp_path, monkeypatch):
    base = f"https://oss.example.com/{uuid.uuid4().hex}"
    tenant = _tenant()
    monkeypatch.setattr(get_settings(), "review_archive_upload_url", base)
    delivered: list[int] = []

    async def fake(url, *, paths, **kwargs):
        delivered.append(len(paths))
        root = tmp_path.resolve()
        return [
            DeliveryResult(
                relative=path.resolve().relative_to(root).as_posix(),
                url=f"{url}/{path.name}",
                backend="http",
                success=True,
                attempts=1,
                bytes=path.stat().st_size,
            )
            for path in paths
        ]

    monkeypatch.setattr(qa_retention_module, "deliver_files", fake)
    await _qa_record(db, days_ago=400, tenant_id=tenant)

    report = await purge_records(db, days=180, archive_dir=tmp_path)
    expected = len(report.archive_paths) + 1  # 租户归档文件 + 根目录清单
    assert report.delivered == expected
    assert delivered == [expected]

    rows = list(
        await db.scalars(
            select(ArchiveDelivery).where(ArchiveDelivery.target_url.like(f"{base}/%"))
        )
    )
    assert len(rows) == expected
    assert {row.status for row in rows} == {"success"}
    assert all(row.backend == "http" for row in rows)
    # 审计记录归档文件与投递成功数
    audit = (await _audit_rows(db, tenant))[0]
    assert audit.detail["delivered"] == expected
    assert audit.detail["manifest"].startswith("manifest-law-qa-")


async def test_archive_uses_key_ring_active_key(db, tmp_path, monkeypatch):
    key_b64 = base64.b64encode(bytes(range(32))).decode()
    rotated_b64 = base64.b64encode(bytes(range(1, 33))).decode()
    ring_json = json.dumps({"active": "k2", "keys": {"k1": key_b64, "k2": rotated_b64}})
    monkeypatch.setattr(get_settings(), "review_archive_keys", ring_json)
    tenant = _tenant()
    await _qa_record(db, days_ago=400, tenant_id=tenant)

    report = await purge_records(db, days=180, archive_dir=tmp_path)
    assert report.key_id == "k2"
    manifest = json.loads(report.manifest_path.read_text(encoding="utf-8"))
    entry = next(item for item in manifest["files"] if item["tenant_id"] == tenant)
    assert entry["key_id"] == "k2"

    mine = _tenant_paths(report, tenant)
    plain = decrypt_file(mine[0], ring=load_key_ring(ring_json))
    assert gzip.decompress(plain)