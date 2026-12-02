import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from idca.platform.db import SchemaNotReadyError, missing_tables, require_schema

ROOT = Path(__file__).resolve().parents[1]


async def test_require_schema_passes_on_prepared_db(client):
    await require_schema()
    assert await missing_tables() == []


async def test_missing_tables_raise_actionable_error(tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'empty.db').as_posix()}"
    )
    try:
        missing = await missing_tables(engine)
        assert {"datasources", "data_assets", "data_fields"} <= set(missing)
        with pytest.raises(SchemaNotReadyError) as excinfo:
            await require_schema(engine)
        message = str(excinfo.value)
        assert "数据库未初始化" in message
        assert "alembic upgrade head" in message
        assert "empty.db" in message
    finally:
        await engine.dispose()


def test_cli_exits_with_hint_when_db_not_migrated(tmp_path):
    db_url = f"sqlite+aiosqlite:///{(tmp_path / 'empty.db').as_posix()}"
    env = {
        **os.environ,
        "IDCA_DATABASE_URL": db_url,
        "PYTHONIOENCODING": "utf-8",
    }
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "full_sync_after_matrix.py"),
            "--dry-run",
        ],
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
