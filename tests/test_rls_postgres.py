"""PostgreSQL 行级安全（RLS）越权验证。

本机默认用 SQLite，不执行；CI 的 `rls` 任务起 Postgres 服务后，设置
`IDCA_TEST_POSTGRES_URL`（超级用户连接串）并先跑 `alembic upgrade head`。
测试会创建一个非超级用户角色 `idca_rls_app`，因为超级用户始终绕过 RLS。
"""

import os

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

PG_URL = os.environ.get("IDCA_TEST_POSTGRES_URL", "")

pytestmark = pytest.mark.skipif(
    not PG_URL, reason="未设置 IDCA_TEST_POSTGRES_URL，跳过 PostgreSQL RLS 验证"
)

TENANT_A = "00000000-0000-0000-0000-00000000000a"
TENANT_B = "00000000-0000-0000-0000-00000000000b"
APP_ROLE = "idca_rls_app"
APP_PASSWORD = "idca_rls_app"

DOC_COLUMNS = (
    "id, tenant_id, filename, content_type, size_bytes, sha256, storage_path, "
    "status, declared_scope, page_count, char_count"
)


def _insert_document(doc_id: str, tenant_id: str, filename: str) -> tuple[str, dict]:
    return (
        f"INSERT INTO documents ({DOC_COLUMNS}) "
        "VALUES (:id, :tenant_id, :filename, '', 0, '', '', 'uploaded', 'auto', 0, 0)",
        {"id": doc_id, "tenant_id": tenant_id, "filename": filename},
    )


@pytest_asyncio.fixture
async def app_engine():
    owner = create_async_engine(PG_URL)
    async with owner.begin() as conn:
        await conn.execute(
            text(
                f"""
                DO $$
                BEGIN
                    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                        CREATE ROLE {APP_ROLE} LOGIN PASSWORD '{APP_PASSWORD}';
                    END IF;
                END $$;
                """
            )
        )
        await conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}"))
        await conn.execute(
            text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON documents, segments TO {APP_ROLE}")
        )
        # 每次运行都从干净租户数据开始
        await conn.execute(
            text("DELETE FROM documents WHERE tenant_id IN (:a, :b)"),
            {"a": TENANT_A, "b": TENANT_B},
        )
        for doc_id, tenant_id, name in (
            ("rls-doc-a", TENANT_A, "rls-a.txt"),
            ("rls-doc-b", TENANT_B, "rls-b.txt"),
        ):
            statement, params = _insert_document(doc_id, tenant_id, name)
            await conn.execute(text(statement), params)

    url = make_url(PG_URL).set(username=APP_ROLE, password=APP_PASSWORD)
    engine = create_async_engine(url.render_as_string(hide_password=False))
    try:
        yield engine
    finally:
        await engine.dispose()
        async with owner.begin() as conn:
            await conn.execute(
                text("DELETE FROM documents WHERE tenant_id IN (:a, :b)"),
                {"a": TENANT_A, "b": TENANT_B},
            )
        await owner.dispose()


async def test_select_only_own_tenant(app_engine):
    async with app_engine.connect() as conn:
        async with conn.begin():
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :tenant, true)"),
                {"tenant": TENANT_A},
            )
            visible = (
                await conn.execute(text("SELECT id FROM documents ORDER BY id"))
            ).scalars().all()
            assert visible == ["rls-doc-a"]


async def test_missing_tenant_context_sees_nothing(app_engine):
    async with app_engine.connect() as conn:
        async with conn.begin():
            ids = (await conn.execute(text("SELECT id FROM documents"))).scalars().all()
            assert ids == []


async def test_cross_tenant_insert_rejected(app_engine):
    statement, params = _insert_document("rls-doc-x", TENANT_B, "rls-x.txt")
    async with app_engine.connect() as conn:
        with pytest.raises(DBAPIError):
            async with conn.begin():
                await conn.execute(
                    text("SELECT set_config('app.tenant_id', :tenant, true)"),
                    {"tenant": TENANT_A},
                )
                await conn.execute(text(statement), params)


async def test_segments_follow_parent_tenant(app_engine):
    insert_segment = text(
        "INSERT INTO segments (id, tenant_id, document_id, \"index\", heading, text, "
        "char_start, char_end) "
        "VALUES (:id, :tenant, :document, 0, '', '条款', 0, 2)"
    )
    async with app_engine.connect() as conn:
        async with conn.begin():
            await conn.execute(
                text("SELECT set_config('app.tenant_id', :tenant, true)"),
                {"tenant": TENANT_A},
            )
            await conn.execute(
                insert_segment,
                {"id": "rls-seg-a", "tenant": TENANT_A, "document": "rls-doc-a"},
            )
            visible = (
                await conn.execute(text("SELECT id FROM segments ORDER BY id"))
            ).scalars().all()
            assert visible == ["rls-seg-a"]

    async with app_engine.connect() as conn:
        with pytest.raises(DBAPIError):
            async with conn.begin():
                await conn.execute(
                    text("SELECT set_config('app.tenant_id', :tenant, true)"),
                    {"tenant": TENANT_A},
                )
                await conn.execute(
                    insert_segment,
                    {"id": "rls-seg-x", "tenant": TENANT_B, "document": "rls-doc-b"},
                )
