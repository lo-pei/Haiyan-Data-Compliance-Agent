"""租户上下文：contextvar 登记 + 事务开始自动注入 PostgreSQL GUC。

本机是 SQLite，无法验证 `set_config` 的真实效果；这里用记录型假连接断言
「事务开始时读当前上下文注入、非 PostgreSQL 与空租户跳过、每次事务取最新值」，
再用 SQLite 跑通上下文登记 / 恢复、commit() 之后不丢、任务间不串。
"""

import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import create_async_engine

from idca.platform import db

TENANT = "00000000-0000-0000-0000-0000000000aa"


class _RecordingConnection:
    """只记录 execute 的假连接：替代 sync Connection 验证 begin 钩子。"""

    def __init__(self, dialect_name: str = "postgresql") -> None:
        self.dialect = SimpleNamespace(name=dialect_name)
        self.calls: list[tuple[str, dict | None]] = []

    def execute(self, statement, parameters=None):
        self.calls.append((str(statement), parameters))
        return None


def test_default_tenant_is_empty() -> None:
    assert db.current_tenant_id() == ""


async def test_tenant_scope_sets_and_restores() -> None:
    assert db.current_tenant_id() == ""
    async with db.tenant_scope(TENANT):
        assert db.current_tenant_id() == TENANT
    assert db.current_tenant_id() == ""


async def test_tenant_scope_restores_after_error() -> None:
    with pytest.raises(RuntimeError):
        async with db.tenant_scope(TENANT):
            assert db.current_tenant_id() == TENANT
            raise RuntimeError("boom")
    assert db.current_tenant_id() == ""


def test_begin_hook_injects_tenant_for_postgresql() -> None:
    db.set_current_tenant(TENANT)
    try:
        conn = _RecordingConnection()
        db._apply_tenant_on_begin(conn)
    finally:
        db.set_current_tenant("")
    assert conn.calls == [
        ("SELECT set_config('app.tenant_id', :tenant_id, true)", {"tenant_id": TENANT})
    ]


def test_begin_hook_reads_latest_context_per_transaction() -> None:
    """每个新事务（含 commit 之后）都取当时登记的租户，而不是创建引擎时快照。"""
    db.set_current_tenant("tenant-a")
    first = _RecordingConnection()
    db._apply_tenant_on_begin(first)
    db.set_current_tenant("tenant-b")
    second = _RecordingConnection()
    db._apply_tenant_on_begin(second)
    db.set_current_tenant("")
    assert first.calls[0][1] == {"tenant_id": "tenant-a"}
    assert second.calls[0][1] == {"tenant_id": "tenant-b"}


def test_begin_hook_skips_without_tenant() -> None:
    db.set_current_tenant("")
    conn = _RecordingConnection()
    db._apply_tenant_on_begin(conn)
    assert conn.calls == []


def test_begin_hook_skips_non_postgresql() -> None:
    db.set_current_tenant(TENANT)
    try:
        conn = _RecordingConnection("sqlite")
        db._apply_tenant_on_begin(conn)
    finally:
        db.set_current_tenant("")
    assert conn.calls == []


def test_engine_registers_begin_hook() -> None:
    engine = db.get_engine()
    assert event.contains(engine.sync_engine, "begin", db._apply_tenant_on_begin)


async def test_begin_listener_can_execute_sql_on_async_engine(tmp_path) -> None:
    """begin 事件里执行 SQL 在异步引擎下可用（绿程内），这是自动注入能成立的前提。"""

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{(tmp_path / 'probe.db').as_posix()}"
    )
    executed: list[str] = []

    def probe(conn) -> None:
        conn.execute(text("SELECT 1"))
        executed.append(conn.dialect.name)

    event.listen(engine.sync_engine, "begin", probe)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    finally:
        await engine.dispose()
    assert executed == ["sqlite"]


async def test_context_is_task_local() -> None:
    db.set_current_tenant(TENANT)
    seen: dict[str, str] = {}

    async def child() -> None:
        # 子任务创建时继承上下文（后台任务、并发请求依赖这一点）
        seen["inherited"] = db.current_tenant_id()
        db.set_current_tenant("child-tenant")
        seen["own"] = db.current_tenant_id()

    await asyncio.create_task(child())
    assert seen == {"inherited": TENANT, "own": "child-tenant"}
    # 子任务里的修改不回流到父上下文
    assert db.current_tenant_id() == TENANT
    db.set_current_tenant("")


async def test_set_tenant_context_registers_context_on_sqlite(session) -> None:
    await db.set_tenant_context(session, TENANT)
    assert db.current_tenant_id() == TENANT
    # commit 之后上下文仍在：新事务由 begin 钩子重新注入（SQLite 下是空操作）
    await session.commit()
    assert db.current_tenant_id() == TENANT
    db.set_current_tenant("")


async def test_get_session_restores_tenant_on_close() -> None:
    agen = db.get_session()
    await agen.__anext__()
    db.set_current_tenant(TENANT)
    await agen.aclose()
    assert db.current_tenant_id() == ""
