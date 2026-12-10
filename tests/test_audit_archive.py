"""审计流水归档式清理：按租户 gzip 归档、加密与签名、投递记录、失败不删与审计。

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
from sqlalchemy import select

import idca.platform.audit_retention as audit_retention_module
from idca.domains.reviews.archive import (
    ArchiveDeliveryError,
    DeliveryResult,
    decrypt_file,
    load_archive_key,
    load_key_ring,
    verify_manifest,
)
from idca.platform.audit_retention import PLATFORM_TENANT, purge_audit_logs
from idca.platform.config import get_settings
from idca.platform.models import ArchiveDelivery, AuditLog

KEY_B64 = base64.b64encode(bytes(range(32))).decode()


def _tenant() -> str:
    """一次性租户：断言精确计数时不受同进程其他用例的残留流水干扰。"""
    return uuid.uuid4().hex


async def _audit_row(
    session,
    *,
    days_ago: int,
    tenant_id: str,
    event: str = "login_success",
    actor_email: str = "user@idca.local",
    **kwargs,
) -> str:
    """写入一条审计流水并返回 id（立即取出，避免实例过期后再访问）。"""
    row = AuditLog(
        tenant_id=tenant_id,
        event=event,
        actor_email=actor_email,
        ip=kwargs.pop("ip", "203.0.113.9"),
        user_agent=kwargs.pop("user_agent", "pytest"),
        trace_id=kwargs.pop("trace_id", uuid.uuid4().hex),
        detail=kwargs.pop("detail", {"marker": "audit-archive"}),
        created_at=datetime.now(UTC) - timedelta(days=days_ago),
        **kwargs,
    )
    session.add(row)
    await session.commit()
    return row.id


async def _exists(session, row_id: str) -> bool:
    session.expire_all()
    return await session.scalar(select(AuditLog.id).where(AuditLog.id == row_id)) is not None


def _tenant_paths(report, tenant_id: str) -> list[Path]:
    name = tenant_id or PLATFORM_TENANT
    return [path for path in report.archive_paths if path.parent.name == name]


def _read_records(path: Path) -> list[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


@pytest_asyncio.fixture(autouse=True)
async def _init_db():
    """只用 session 夹具时没有其他测试触发建表，这里显式保证表结构就绪。"""
    from idca.platform.db import init_db

    await init_db()


async def _purge_audit_rows(session, tenant_id: str) -> list[AuditLog]:
    return list(
        await session.scalars(
            select(AuditLog).where(
                AuditLog.event == "audit_logs_purged",
                AuditLog.tenant_id == tenant_id,
            )
        )
    )


async def test_purge_archives_and_removes_expired_rows(session, tmp_path):
    tenant = _tenant()
    old_a = await _audit_row(session, days_ago=400, tenant_id=tenant)
    old_b = await _audit_row(
        session, days_ago=200, tenant_id=tenant, event="login_failed"
    )
    fresh = await _audit_row(session, days_ago=1, tenant_id=tenant)

    dry = await purge_audit_logs(session, retention_days=180, archive_dir=tmp_path, dry_run=True)
    assert dry.deleted >= 2
    assert dry.archived == 0
    assert list(tmp_path.rglob("audit-*.ndjson.gz")) == []
    assert await _exists(session, old_a)

    report = await purge_audit_logs(session, retention_days=180, archive_dir=tmp_path)
    assert report.deleted >= 2
    assert report.archived >= 2
    assert report.tenants.get(tenant) == 2
    mine = _tenant_paths(report, tenant)
    assert len(mine) == 1 and mine[0].exists()
    assert report.manifest_path is not None and report.manifest_path.exists()

    assert not await _exists(session, old_a)
    assert not await _exists(session, old_b)
    assert await _exists(session, fresh)

    # 清理写审计：该租户一行，操作者固定 ops-script，带归档结果
    purged = await _purge_audit_rows(session, tenant)
    assert len(purged) == 1
    assert purged[0].actor_email == "ops-script"
    assert purged[0].detail["count"] == 2
    assert purged[0].detail["retention_days"] == 180
    assert purged[0].detail["archived"] == 2


async def test_archive_payload_contains_full_row(session, tmp_path):
    tenant = _tenant()
    row_id = await _audit_row(
        session,
        days_ago=400,
        tenant_id=tenant,
        event="finding_decided",
        actor_email="reviewer@idca.local",
        ip="198.51.100.7",
        user_agent="Mozilla/5.0 test",
        trace_id="trace-audit-1",
        detail={"finding_id": "f-1", "decision": "accepted"},
    )

    report = await purge_audit_logs(session, retention_days=180, archive_dir=tmp_path)
    mine = _tenant_paths(report, tenant)
    assert len(mine) == 1
    payloads = {
        entry["audit_log"]["id"]: entry["audit_log"] for entry in _read_records(mine[0])
    }
    payload = payloads[row_id]
    assert payload["event"] == "finding_decided"
    assert payload["actor_email"] == "reviewer@idca.local"
    assert payload["ip"] == "198.51.100.7"
    assert payload["trace_id"] == "trace-audit-1"
    assert payload["detail"]["decision"] == "accepted"
    assert payload["created_at"]


async def test_archive_splits_tenants_and_platform_rows(session, tmp_path):
    tenant_a = _tenant()
    tenant_b = _tenant()
    await _audit_row(session, days_ago=400, tenant_id=tenant_a)
    await _audit_row(session, days_ago=400, tenant_id=tenant_b)
    # 没有租户归属的流水归入 _platform 目录
    platform_row = await _audit_row(session, days_ago=400, tenant_id="")

    report = await purge_audit_logs(session, retention_days=180, archive_dir=tmp_path)
    assert report.tenants.get(tenant_a) == 1
    assert report.tenants.get(tenant_b) == 1
    assert report.tenants.get("") == 1
    assert len(_tenant_paths(report, tenant_a)) == 1
    assert len(_tenant_paths(report, tenant_b)) == 1
    platform_paths = _tenant_paths(report, "")
    assert len(platform_paths) == 1
    assert not await _exists(session, platform_row)

    manifest = json.loads(report.manifest_path.read_text(encoding="utf-8"))
    entries = {entry["tenant_id"]: entry for entry in manifest["files"]}
    assert entries[tenant_a]["records"] == 1
    assert entries[""]["file"].startswith(f"{PLATFORM_TENANT}/")
    for entry in manifest["files"]:
        target = tmp_path / entry["file"]
        assert target.exists()
        assert entry["sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert len(await _purge_audit_rows(session, tenant_a)) == 1
    assert len(await _purge_audit_rows(session, tenant_b)) == 1


async def test_archive_failure_keeps_rows(session, tmp_path):
    tenant = _tenant()
    row_id = await _audit_row(session, days_ago=400, tenant_id=tenant)
    blocker = tmp_path / "blocked"
    blocker.write_text("not a directory", encoding="utf-8")

    with pytest.raises(OSError):
        await purge_audit_logs(
            session, retention_days=180, archive_dir=blocker / "archives"
        )

    assert await _exists(session, row_id)
    assert await _purge_audit_rows(session, tenant) == []


async def test_explicit_no_archive_deletes_without_file(session, tmp_path):
    tenant = _tenant()
    row_id = await _audit_row(session, days_ago=400, tenant_id=tenant)

    report = await purge_audit_logs(session, retention_days=180, archive_dir=None)
    assert report.deleted >= 1
    assert report.archived == 0
    assert report.archive_paths == ()
    assert list(tmp_path.iterdir()) == []
    assert report.tenants.get(tenant) == 1
    assert not await _exists(session, row_id)
    purged = await _purge_audit_rows(session, tenant)
    assert purged[0].detail["archived"] == 0


async def test_archive_encrypts_when_key_configured(session, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "review_archive_key", KEY_B64)
    tenant = _tenant()
    row_id = await _audit_row(session, days_ago=400, tenant_id=tenant)

    report = await purge_audit_logs(session, retention_days=180, archive_dir=tmp_path)
    mine = _tenant_paths(report, tenant)
    assert len(mine) == 1
    path = mine[0]
    assert path.suffix == ".enc"
    assert not path.with_suffix("").exists(), "明文 gzip 不应保留"

    plain = decrypt_file(path, load_archive_key(KEY_B64))
    payloads = {
        json.loads(line)["audit_log"]["id"]
        for line in gzip.decompress(plain).decode("utf-8").splitlines()
        if line.strip()
    }
    assert row_id in payloads

    manifest = json.loads(report.manifest_path.read_text(encoding="utf-8"))
    entry = next(item for item in manifest["files"] if item["tenant_id"] == tenant)
    assert entry["encrypted"] is True
    assert (await _purge_audit_rows(session, tenant))[0].detail["encrypted"] is True


async def test_archive_signs_manifest(session, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "review_archive_signing_key", KEY_B64)
    await _audit_row(session, days_ago=400, tenant_id=_tenant())

    report = await purge_audit_logs(session, retention_days=180, archive_dir=tmp_path)
    assert report.signature_path is not None
    assert verify_manifest(
        report.manifest_path, report.signature_path, load_archive_key(KEY_B64)
    )


async def test_invalid_archive_key_aborts_before_delete(session, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "review_archive_key", "not-base64")
    row_id = await _audit_row(session, days_ago=400, tenant_id=_tenant())

    with pytest.raises(ArchiveDeliveryError):
        await purge_audit_logs(session, retention_days=180, archive_dir=tmp_path)
    assert await _exists(session, row_id)


async def test_delivery_failure_keeps_rows_and_records_rows(
    session, tmp_path, monkeypatch
):
    base = f"https://oss.example.com/{uuid.uuid4().hex}"
    tenant = _tenant()
    monkeypatch.setattr(get_settings(), "review_archive_upload_url", base)

    async def fail(*args, **kwargs):
        raise ArchiveDeliveryError(
            "投递失败",
            [
                DeliveryResult(
                    relative=f"{tenant}/audit-x.ndjson.gz.enc",
                    url=f"{base}/{tenant}/audit-x.ndjson.gz.enc",
                    backend="http",
                    success=False,
                    attempts=2,
                    bytes=10,
                    error="HTTP 503",
                )
            ],
        )

    monkeypatch.setattr(audit_retention_module, "deliver_files", fail)
    row_id = await _audit_row(session, days_ago=400, tenant_id=tenant)

    with pytest.raises(ArchiveDeliveryError):
        await purge_audit_logs(session, retention_days=180, archive_dir=tmp_path)

    assert await _exists(session, row_id)
    rows = list(
        await session.scalars(
            select(ArchiveDelivery).where(ArchiveDelivery.target_url.like(f"{base}/%"))
        )
    )
    assert len(rows) == 1
    assert rows[0].status == "failed"
    assert rows[0].tenant_id == tenant


async def test_delivery_counts_files_and_records_success(
    session, tmp_path, monkeypatch
):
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

    monkeypatch.setattr(audit_retention_module, "deliver_files", fake)
    await _audit_row(session, days_ago=400, tenant_id=tenant)

    report = await purge_audit_logs(session, retention_days=180, archive_dir=tmp_path)
    expected = len(report.archive_paths) + 1  # 租户归档文件 + 根目录清单
    assert report.delivered == expected
    assert delivered == [expected]

    rows = list(
        await session.scalars(
            select(ArchiveDelivery).where(ArchiveDelivery.target_url.like(f"{base}/%"))
        )
    )
    assert len(rows) == expected
    purged = (await _purge_audit_rows(session, tenant))[0]
    assert purged.detail["delivered"] == expected
    assert purged.detail["manifest"].startswith("manifest-audit-")


async def test_archive_uses_key_ring_active_key(session, tmp_path, monkeypatch):
    key_b64 = base64.b64encode(bytes(range(32))).decode()
    rotated_b64 = base64.b64encode(bytes(range(1, 33))).decode()
    ring_json = json.dumps({"active": "k2", "keys": {"k1": key_b64, "k2": rotated_b64}})
    monkeypatch.setattr(get_settings(), "review_archive_keys", ring_json)
    tenant = _tenant()
    await _audit_row(session, days_ago=400, tenant_id=tenant)

    report = await purge_audit_logs(session, retention_days=180, archive_dir=tmp_path)
    assert report.key_id == "k2"
    manifest = json.loads(report.manifest_path.read_text(encoding="utf-8"))
    entry = next(item for item in manifest["files"] if item["tenant_id"] == tenant)
    assert entry["key_id"] == "k2"

    mine = _tenant_paths(report, tenant)
    plain = decrypt_file(mine[0], ring=load_key_ring(ring_json))
    assert gzip.decompress(plain)