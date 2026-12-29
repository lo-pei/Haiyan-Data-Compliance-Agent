import logging
from collections.abc import AsyncIterator
from pathlib import Path

from sqlalchemy import inspect, text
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


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        url = get_settings().database_url
        # 首次克隆时 var/ 不存在，SQLite 会报「unable to open database file」
        sqlite_file = _sqlite_file(url)
        if sqlite_file is not None and sqlite_file.parent != Path("."):
            sqlite_file.parent.mkdir(parents=True, exist_ok=True)
        _engine = create_async_engine(url, future=True)
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _session_factory


async def get_session() -> AsyncIterator[AsyncSession]:
    async with get_session_factory()() as session:
        yield session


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
    启动时通过该检查把边界显式化；启用 RLS 还要求租户上下文在事务级可靠设置，
    并改用非超级用户 / 无 BYPASSRLS 角色连接。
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
            "要启用租户行级隔离，需先把租户上下文改为事务级自动设置，再用非超级用户连接"
        )
    return privileged


async def set_tenant_context(session: AsyncSession, tenant_id: str) -> None:
    """PostgreSQL 下把租户写入事务局部变量，供 RLS 策略读取；其他方言为空操作。"""
    bind = session.get_bind()
    if bind.dialect.name != "postgresql" or not tenant_id:
        return
    await session.execute(
        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
        {"tenant_id": tenant_id},
    )
