import os
import tempfile
from pathlib import Path

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# 必须在导入 idca 之前注入测试环境变量
_TMP = Path(tempfile.mkdtemp(prefix="idca-test-"))
os.environ["IDCA_DATABASE_URL"] = f"sqlite+aiosqlite:///{(_TMP / 'test.db').as_posix()}"
os.environ["IDCA_STORAGE_ROOT"] = str(_TMP / "storage")


@pytest_asyncio.fixture
async def client():
    from idca.api.main import create_app
    from idca.platform.db import init_db

    await init_db()
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http
