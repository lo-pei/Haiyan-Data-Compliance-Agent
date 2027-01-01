import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path

from sqlalchemy import event, inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from idca.platform.config import get_settings

logger = logging.getLogger(__name__)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None

# 租户上下文：随请求 / 后台任务走，在事务开始时自动注入 PostgreSQL GUC。
# 用 contextvar 而不是逐处传参，是为了覆盖 commit() 之后的新事务、审查 worker
# 与助手运行时等拿不到请求参数的分支（CR-20261231-025）。
_tenant_id: ContextVar[str] = ContextVar("idca_tenant_id", default="")


class SchemaNotReadyError(RuntimeError):
    """数据库缺表：连接可用但迁移未执行，需给出可执行的修复指引。"""


def _sqlite_file(url: str) -> Path | None:
    """SQLite 文件库返回库文件路径；内存库与其它方言返回 None。"""
    if not url.startswith("sqlite"):
        return None
    path = url.split(":///", 1)[-1] if ":///" in url else ""
    if not path or path == ":memory:" or path.startswith("file:"):
        return None
    return Path(path)


def current_tenant_id() -> str:
    """当前上下文登记的租户 ID；未登记时为空串。"""
    return _tenant_id.get()


def set_current_tenant(tenant_id: str) -> None:
    """登记租户上下文，供之后开启的事务自动注入（不作用于已开启的事务）。"""
    _tenant_id.set(tenant_id or "")


@asynccontextmanager
async def tenant_scope(tenant_id: str) -> AsyncIterator[None]:
    """在一段代码（含其中多次 commit）内登记租户，退出时恢复原值。

    长驻循环（如审查 worker）用它包住单个任务，避免上一个任务的租户留到下一个。
    """
    previous = _tenant_id.get()
    _tenant_id.set(tenant_id or "")
    try:
        yield
    finally:
        _tenant_id.set(previous)


def _apply_tenant_on_begin(conn: Connection) -> None:
    """事务一开始就把租户写进 GUC，覆盖 commit() 之后的新事务。

    仅 PostgreSQL 需要（RLS 策略读 current_setting('app.tenant_id')）；SQLite 为空操作，
    隔离由应用层查询条件保证。set_config 的 is_local=true 让设置随事务结束自动失效，
    连接被连接池复用给其它租户时不会残留。
    """
    tenant_id = _tenant_id.get()
    if not tenant_id or conn.dialect.name != "postgresql":
        return
    conn.execute(
        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
        {"tenant_id": tenant_id},
    )


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        url = get_settings().database_url
        # 首次克隆时 var/ 不存在，SQLite 会报「unable to open database file」
        sqlite_file = _sqlite_file(url)
        if sqlite_file is not None and sqlite_file.parent != Path("."):
            sqlite_file.parent.mkdir(parents=True, exist_ok=True)
        _engine = create_async_engine(url, future=True)
        # 异步引擎的事件挂在 sync_engine 上；begin 事件里执行 SQL 会被驱动当作事务首条语句
        event.listen(_engine.sync_engine, "begin", _apply_tenant_on_begin)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _session_factory


async def get_session() -> AsyncIterator[AsyncSession]:
    previous = _tenant_id.get()
    try:
        async with get_session_factory()() as session:
            yield session
    finally:
        # 请求结束恢复进入前的租户：同一任务连续处理多个请求时（测试客户端、
        # 长驻进程复用上下文）不会把上一个租户带到下一个请求
        _tenant_id.set(previous)


async def init_db() -> None:
    """仅供测试与本地快速验证使用；生产与开发统一走 Alembic 迁移。"""
    from idca.platform.models import Base

    async with get_engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def missing_tables(engine: AsyncEngine | None = None) -> list[str]:
    """返回模型已声明但库中不存在的表名（升序）。"""
    from idca.platform.models import Base

    target = engine or get_engine()
    async with target.connect() as conn:
        existing = set(
            await conn.run_sync(lambda sync_conn: inspect(sync_conn).get_table_names())
        )
    return sorted(set(Base.metadata.tables) - existing)


async def require_schema(engine: AsyncEngine | None = None) -> None:
    """启动前置校验：库能连上但缺表时抛出带修复指引的异常。

    典型场景是 `IDCA_DATABASE_URL` 指向新建的空库或未迁移的旧库，此时后续
    查询会抛出各数据库方言各异的「表不存在」错误，难以定位。
    """
    target = engine or get_engine()
    missing = await missing_tables(target)
    if not missing:
        return
    preview = "、".join(missing[:6]) + ("…" if len(missing) > 6 else "")
    raise SchemaNotReadyError(
        f"数据库未初始化：缺少 {len(missing)} 张表（{preview}）。"
        f"当前连接 {target.url.render_as_string(hide_password=True)}；"
        "请先执行 `alembic upgrade head` 完成迁移，"
        "或把 IDCA_DATABASE_URL 指向已迁移的数据库。"
    )


async def warn_if_rls_bypassed(engine: AsyncEngine | None = None) -> bool:
    """PostgreSQL 下检查连接角色是否超级用户 / BYPASSRLS，并告警。

    FORCE ROW LEVEL SECURITY 不约束超级用户与 BYPASSRLS 角色，用这类角色连接时
    租户行级安全实际不生效。默认 compose 用的 POSTGRES_USER 就是超级用户，
    启动时通过该检查把边界显式化；租户上下文已在事务级自动注入
    （`_apply_tenant_on_begin`），剩下的前置条件只有「改用非超级用户 /
    无 BYPASSRLS 角色连接」。
    """
    target = engine or get_engine()
    if target.dialect.name != "postgresql":
        return False
    async with target.connect() as conn:
        privileged = bool(
            (
                await conn.execute(
                    text(
                        "SELECT rolsuper OR rolbypassrls FROM pg_roles "
                        "WHERE rolname = current_user"
                    )
                )
            ).scalar()
        )
    if privileged:
        logger.warning(
            "数据库连接角色是超级用户或带 BYPASSRLS，PostgreSQL 行级安全（RLS）对该连接不生效；"
            "要启用租户行级隔离，需改用非超级用户（无 BYPASSRLS）角色连接"
        )
    return privileged


async def set_tenant_context(session: AsyncSession, tenant_id: str) -> None:
    """登记租户上下文，并让当前事务立即生效；其他方言只登记不写库。

    会话可能已经开启事务（典型是先按 id 查了用户再拿到租户），begin 事件不会重放，
    所以这里对当前事务补一次 set_config；之后 commit() 新开的事务由
    `_apply_tenant_on_begin` 自动注入，不再依赖调用方逐处补设。
    """
    if not tenant_id:
        return
    set_current_tenant(tenant_id)
    bind = session.get_bind()
    if bind.dialect.name != "postgresql":
        return
    await session.execute(
        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
        {"tenant_id": tenant_id},
    )
