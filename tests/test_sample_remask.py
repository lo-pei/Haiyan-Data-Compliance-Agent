"""历史字段样例一次性脱敏。"""

import os
import subprocess
import sys
from pathlib import Path

from conftest import TENANT_A, TENANT_B

from idca.domains.assets.masking import remask_sample_text
from idca.domains.assets.remask import remask_field_samples
from idca.platform.models import DataAsset, DataField, DataSource

ROOT = Path(__file__).resolve().parents[1]
PLAINTEXT = "13800138000 | user@example.com"


def test_remask_masks_plaintext_and_keeps_masked():
    masked = remask_sample_text(PLAINTEXT)
    assert "13800138000" not in masked
    assert "user@example.com" not in masked
    assert masked.count("*") >= 2
    # 已掩码文本重复执行保持不变
    assert remask_sample_text(masked) == masked
    assert remask_sample_text("") == ""


async def _seed_field(session, tenant_id: str, name: str) -> DataField:
    source = DataSource(tenant_id=tenant_id, name=name, kind="csv")
    session.add(source)
    await session.flush()
    asset = DataAsset(tenant_id=tenant_id, source_id=source.id, name=name)
    session.add(asset)
    await session.flush()
    field = DataField(
        tenant_id=tenant_id,
        asset_id=asset.id,
        name="phone",
        sample=PLAINTEXT,
    )
    session.add(field)
    await session.commit()
    return field


async def test_dry_run_then_remask_and_idempotent(client, session):
    field = await _seed_field(session, TENANT_A, "历史脱敏演示库")

    preview = await remask_field_samples(session, tenant_id=TENANT_A, dry_run=True)
    await session.refresh(field)
    assert field.sample == PLAINTEXT
    assert preview["changed"] >= 1
    assert preview["updated"] == 0

    applied = await remask_field_samples(session, tenant_id=TENANT_A)
    await session.refresh(field)
    assert "13800138000" not in field.sample
    assert "user@example.com" not in field.sample
    assert applied["changed"] >= 1
    assert applied["updated"] == applied["changed"]

    # 重复执行不再产生变更
    again = await remask_field_samples(session, tenant_id=TENANT_A)
    assert again["changed"] == 0


async def test_tenant_scope_skips_other_tenants(client, session):
    other = await _seed_field(session, TENANT_B, "跨租户明文库")

    await remask_field_samples(session, tenant_id=TENANT_A)

    await session.refresh(other)
    assert other.sample == PLAINTEXT


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "remask_field_samples.py"), *args],
        cwd=ROOT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )


def test_cli_dry_run_on_migrated_db():
    result = _run_cli("--dry-run")
    assert result.returncode == 0, result.stderr
    assert "扫描" in result.stdout


def test_cli_exits_with_hint_when_db_not_migrated(tmp_path):
    env = {
        **os.environ,
        "IDCA_DATABASE_URL": f"sqlite+aiosqlite:///{(tmp_path / 'empty.db').as_posix()}",
        "PYTHONIOENCODING": "utf-8",
    }
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "remask_field_samples.py"), "--dry-run"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert result.returncode == 2, result.stderr
    assert "数据库未初始化" in result.stderr
    assert "alembic upgrade head" in result.stderr
