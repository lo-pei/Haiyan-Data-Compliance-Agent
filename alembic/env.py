import asyncio

import sqlalchemy as sa
from alembic.ddl import impl as alembic_impl
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context
from idca.platform.config import get_settings
from idca.platform.models import Base

config = context.config
target_metadata = Base.metadata

# Alembic 默认把版本列建成 VARCHAR(32)，而迁移链里存在 33 字符的 revision id
# （0026_classification_rule_versions）：SQLite 不校验长度，PostgreSQL 升级到该步
# 会报 "value too long"。版本表按 Alembic 约定只需一个 version_num 字符串列，
# 因此 PostgreSQL 上预建/加宽到 VARCHAR(255)，避免改写已应用的迁移历史。
_VERSION_COLUMN_LENGTH = 255

# --sql 离线模式不会走 _ensure_version_table（该逻辑只在联机模式调用），
# Alembic 也没有配置版本列长度的选项；这里覆盖 1.14 起公开的 version_table_impl 钩子，
# 让离线脚本生成的版本列同样是 VARCHAR(255)，避免在 33 字符 revision 处溢出。
_default_version_table_impl = alembic_impl.DefaultImpl.version_table_impl


def _widened_version_table_impl(self, **kwargs):
    table = _default_version_table_impl(self, **kwargs)
    table.c.version_num.type = sa.String(_VERSION_COLUMN_LENGTH)
    return table


alembic_impl.DefaultImpl.version_table_impl = _widened_version_table_impl


def _database_url() -> str:
    return get_settings().database_url


def _ensure_version_table(connection) -> None:
    if connection.dialect.name != "postgresql":
        return
    inspector = sa.inspect(connection)
    if not inspector.has_table("alembic_version"):
        connection.execute(
            sa.text(
                "CREATE TABLE alembic_version ("
                "version_num VARCHAR(255) NOT NULL, "
                "CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"
            )
        )
        return
    for column in inspector.get_columns("alembic_version"):
        if column["name"] != "version_num":
            continue
        length = getattr(column["type"], "length", None)
        if length is not None and length < _VERSION_COLUMN_LENGTH:
            connection.execute(
                sa.text(
                    "ALTER TABLE alembic_version "
                    "ALTER COLUMN version_num TYPE VARCHAR(255)"
                )
            )


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def _run_sync(connection) -> None:
    # 单独提交版本表调整：若在 Alembic 事务外先执行语句会触发隐式事务，
    # Alembic 会误判事务已由外部管理而不提交，导致整个迁移在关闭连接时回滚
    if connection.dialect.name == "postgresql":
        with connection.begin():
            _ensure_version_table(connection)
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        render_as_batch=connection.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


async def _run_async() -> None:
    engine = create_async_engine(_database_url(), poolclass=pool.NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(_run_sync)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(_run_async())
