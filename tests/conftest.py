import asyncio
import os
import tempfile
import time
from pathlib import Path

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# 必须在导入 idca 之前注入测试环境变量
_TMP = Path(tempfile.mkdtemp(prefix="idca-test-"))
os.environ["IDCA_DATABASE_URL"] = f"sqlite+aiosqlite:///{(_TMP / 'test.db').as_posix()}"
os.environ["IDCA_STORAGE_ROOT"] = str(_TMP / "storage")
os.environ["IDCA_PROJECTS_ROOT"] = str(_TMP / "projects")
os.environ["IDCA_RECENT_ROOT"] = str(_TMP / "recent")
os.environ["IDCA_ASSISTANT_AUTO_TITLE_ENABLED"] = "false"
# 本机 .env 可能开启 LLM 语义通道；测试默认关闭，需要语义的用例自行 monkeypatch settings
os.environ["IDCA_LLM_ENABLED"] = "false"
# 测试里把 worker 轮询压到 100ms，避免每个审查用例空等 1 秒
os.environ["IDCA_REVIEW_JOB_POLL_SECONDS"] = "0.1"
# ASGITransport 的直连地址固定为 127.0.0.1；把它设为受信代理，便于验证 X-Forwarded-For
os.environ["IDCA_TRUSTED_PROXIES"] = "127.0.0.1"

TENANT_A = "00000000-0000-0000-0000-000000000001"
TENANT_B = "00000000-0000-0000-0000-000000000002"

ACCOUNTS = {
    "admin": ("admin@idca.local", "Admin#12345", ("tenant_admin",), TENANT_A),
    "reviewer": ("reviewer@idca.local", "Reviewer#12345", ("reviewer",), TENANT_A),
    "auditor": ("auditor@idca.local", "Auditor#12345", ("auditor",), TENANT_A),
    "outsider": ("outsider@idca.local", "Outsider#12345", ("reviewer",), TENANT_B),
}


async def _seed() -> None:
    from idca.domains.auth.service import AuthService
    from idca.platform.db import get_session_factory, init_db

    await init_db()
    async with get_session_factory()() as session:
        service = AuthService(session)
        for email, password, roles, tenant_id in ACCOUNTS.values():
            try:
                await service.create_user(
                    tenant_id=tenant_id,
                    email=email,
                    password=password,
                    display_name=email.split("@")[0],
                    role_codes=roles,
                )
            except ValueError:
                continue


@pytest_asyncio.fixture
async def client():
    from idca.api.main import create_app
    from idca.domains.reviews.worker import ReviewWorker

    await _seed()
    app = create_app()
    # ASGITransport 不跑 lifespan，这里手动起 worker，与生产启动路径一致
    worker = ReviewWorker()
    await worker.start()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        try:
            yield http
        finally:
            await worker.stop()


@pytest_asyncio.fixture
async def tokens(client):
    result: dict[str, str] = {}
    for key, (email, password, _, _) in ACCOUNTS.items():
        response = await client.post(
            "/api/v1/auth/login", json={"email": email, "password": password}
        )
        assert response.status_code == 200, response.text
        result[key] = response.json()["data"]["access_token"]
    return result


@pytest_asyncio.fixture
async def session():
    from idca.platform.db import get_session_factory

    async with get_session_factory()() as db_session:
        yield db_session


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def wait_review(
    client, token: str, review_id: str, timeout: float = 60.0
) -> dict:
    """审查已改异步执行：轮询到 completed / failed 再断言。"""
    deadline = time.monotonic() + timeout
    while True:
        response = await client.get(
            f"/api/v1/reviews/{review_id}", headers=auth_header(token)
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        if data["status"] in {"completed", "failed"}:
            return data
        assert time.monotonic() < deadline, f"审查超时，仍为 {data['status']}"
        await asyncio.sleep(0.05)
