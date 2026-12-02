"""数据源同步历史留存清理。"""

import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from conftest import TENANT_A
from sqlalchemy import select

from idca.domains.assets.retention import purge_sync_history
from idca.platform.models import DataSourceSync

ROOT = Path(__file__).resolve().parents[1]


def _sync_row(source_id: str, days_ago: int, *, ok: bool = True) -> DataSourceSync:
    return DataSourceSync(
        tenant_id=TENANT_A,
        source_id=source_id,
        trigger="auto",
        full=False,
        ok=ok,
        started_at=datetime.now(UTC) - timedelta(days=days_ago),
        duration_ms=5,
        error="" if ok else "连接超时",
        counts={},
    )


async def _started_days(session, source_id: str) -> set[int]:
    session.expire_all()
    rows = await session.scalars(
        select(DataSourceSync).where(DataSourceSync.source_id == source_id)
    )
    now = datetime.now(UTC)
    result: set[int] = set()
    for row in rows:
        started = row.started_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        result.add(round((now - started).total_seconds() / 86400))
    return result


async def test_purge_removes_expired_history(client, session):
    source_id = "source-retention-purge"
    session.add_all(
        [_sync_row(source_id, 90), _sync_row(source_id, 60, ok=False), _sync_row(source_id, 1)]
    )
    await session.commit()

    deleted = await purge_sync_history(session, retention_days=30)
    assert deleted >= 2
    assert await _started_days(session, source_id) == {1}


async def test_dry_run_keeps_rows(client, session):
    source_id = "source-retention-dry"
    session.add(_sync_row(source_id, 90))
    await session.commit()

    matched = await purge_sync_history(session, retention_days=30, dry_run=True)
    assert matched >= 1
    assert await _started_days(session, source_id) == {90}


async def test_zero_retention_disables_purge(client, session):
    source_id = "source-retention-off"
    session.add(_sync_row(source_id, 3650))
    await session.commit()

    assert await purge_sync_history(session, retention_days=0) == 0
    assert await _started_days(session, source_id) == {3650}


def test_cli_exits_with_hint_when_db_not_migrated(tmp_path):
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'empty.db').as_posix()}"
    env = {
        **os.environ,
        "IDCA_DATABASE_URL": db_url,
        "PYTHONIOENCODING": "utf-8",
    }
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "purge_sync_history.py"), "--days", "30"],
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
