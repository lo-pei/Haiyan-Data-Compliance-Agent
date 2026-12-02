"""数据库连接器：从环境变量读取 DSN，内省表/字段并采样。

凭据不落库：数据源只保存环境变量名，DSN 由部署侧注入。支持 PostgreSQL 与
SQLite（本地演示/文件型库），连接串可写原生前缀，自动补异步驱动。
"""

import os
import re
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import create_async_engine

DATABASE_KINDS = {"postgresql", "mysql", "sqlite"}
DSN_ENV_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]*$")
SYSTEM_SCHEMAS = {
    "information_schema",
    "pg_catalog",
    "pg_toast",
    "sqlite_master",
    "mysql",
    "performance_schema",
    "sys",
}


class ConnectorError(Exception):
    """连接配置或远端读取失败，由路由层转成可读错误。"""


@dataclass(frozen=True)
class SourceField:
    asset: str
    field: str
    data_type: str
    comment: str
    sample: str


def normalize_config(kind: str, config: dict | None) -> dict:
    """校验并归一化连接配置，只保留白名单字段。"""
    if kind not in DATABASE_KINDS:
        return {}
    raw = config or {}
    env_name = str(raw.get("dsn_env") or "").strip()
    if not env_name:
        raise ConnectorError("数据库连接器必须提供 dsn_env（存放 DSN 的环境变量名）")
    if not DSN_ENV_PATTERN.match(env_name):
        raise ConnectorError("dsn_env 只能使用大写字母、数字与下划线，且以字母开头")
    schema = str(raw.get("schema") or "").strip()
    if schema and not re.match(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$", schema):
        raise ConnectorError("schema 名称不合法")
    try:
        max_tables = int(raw.get("max_tables") or 50)
        sample_rows = int(raw.get("sample_rows") or 3)
    except (TypeError, ValueError) as exc:
        raise ConnectorError("max_tables / sample_rows 必须为整数") from exc
    if not 1 <= max_tables <= 200:
        raise ConnectorError("max_tables 需在 1~200 之间")
    if not 1 <= sample_rows <= 10:
        raise ConnectorError("sample_rows 需在 1~10 之间")
    return {
        "dsn_env": env_name,
        "schema": schema,
        "max_tables": max_tables,
        "sample_rows": sample_rows,
    }


def resolve_dsn(kind: str, config: dict) -> str:
    """从配置指定的环境变量取 DSN，并补上异步驱动前缀。"""
    env_name = str((config or {}).get("dsn_env") or "").strip()
    if not env_name:
        raise ConnectorError("连接配置缺少 dsn_env")
    dsn = os.environ.get(env_name, "").strip()
    if not dsn:
        raise ConnectorError(f"环境变量 {env_name} 未配置 DSN")
    if kind == "postgresql":
        if dsn.startswith("postgresql://"):
            dsn = "postgresql+asyncpg://" + dsn[len("postgresql://") :]
        elif dsn.startswith("postgres://"):
            dsn = "postgresql+asyncpg://" + dsn[len("postgres://") :]
        if not dsn.startswith("postgresql+asyncpg://"):
            raise ConnectorError(
                "PostgreSQL DSN 需以 postgresql:// 或 postgresql+asyncpg:// 开头"
            )
    elif kind == "mysql":
        if dsn.startswith("mysql://"):
            dsn = "mysql+aiomysql://" + dsn[len("mysql://") :]
        elif dsn.startswith("mysql+pymysql://"):
            dsn = "mysql+aiomysql://" + dsn[len("mysql+pymysql://") :]
        if not dsn.startswith("mysql+aiomysql://"):
            raise ConnectorError("MySQL DSN 需以 mysql:// 或 mysql+aiomysql:// 开头")
    elif kind == "sqlite":
        if dsn.startswith("sqlite:///") and not dsn.startswith("sqlite+aiosqlite:///"):
            dsn = "sqlite+aiosqlite:///" + dsn[len("sqlite:///") :]
        if not dsn.startswith("sqlite+aiosqlite:///"):
            raise ConnectorError("SQLite DSN 需以 sqlite:/// 或 sqlite+aiosqlite:/// 开头")
    else:
        raise ConnectorError(f"不支持的数据源类型：{kind}")
    return dsn


async def test_connection(kind: str, config: dict) -> None:
    dsn = resolve_dsn(kind, config)
    engine = create_async_engine(dsn, pool_pre_ping=True)
    try:
        async with engine.connect() as connection:
            await connection.execute(sa.text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 连接失败原因需要原样带回页面
        raise ConnectorError(f"连接失败：{exc}") from exc
    finally:
        await engine.dispose()


def _collect_tables(sync_connection, schema: str | None, max_tables: int) -> list[dict]:
    """同步内省：表名、注释与列信息。由 AsyncConnection.run_sync 调用。"""
    inspector = sa.inspect(sync_connection)
    target_schema = schema
    if target_schema and target_schema in SYSTEM_SCHEMAS:
        raise ConnectorError(f"不允许读取系统 schema：{target_schema}")
    try:
        names = inspector.get_table_names(schema=target_schema)
    except Exception as exc:  # noqa: BLE001 方言差异或权限不足
        raise ConnectorError(f"读取表清单失败：{exc}") from exc
    tables: list[dict] = []
    for name in names[:max_tables]:
        columns = [
            {
                "name": str(column["name"]),
                "type": str(column.get("type") or ""),
                "comment": str(column.get("comment") or ""),
            }
            for column in inspector.get_columns(name, schema=target_schema)
        ]
        if not columns:
            continue
        try:
            comment = str(
                inspector.get_table_comment(name, schema=target_schema).get("text") or ""
            )
        except NotImplementedError:
            comment = ""
        except Exception:  # noqa: BLE001 注释读取失败不影响主流程
            comment = ""
        tables.append(
            {
                "name": str(name),
                "schema": target_schema,
                "comment": comment,
                "columns": columns,
            }
        )
    return tables


def _quote(engine, name: str) -> str:
    return engine.dialect.identifier_preparer.quote(name)


async def _sample_rows(connection, engine, table: dict, limit: int) -> dict[str, str]:
    """按列采样前 N 行，单表失败只跳过采样。"""
    if limit <= 0 or not table["columns"]:
        return {}
    names = [column["name"] for column in table["columns"]]
    target = _quote(engine, table["name"])
    if table.get("schema"):
        target = f"{_quote(engine, table['schema'])}.{target}"
    columns = ", ".join(_quote(engine, name) for name in names)
    try:
        result = await connection.execute(
            sa.text(f"SELECT {columns} FROM {target} LIMIT {int(limit)}")
        )
        rows = result.fetchall()
    except Exception:  # noqa: BLE001 采样失败不阻塞元数据同步
        await connection.rollback()
        return {}
    samples: dict[str, list[str]] = {}
    for row in rows:
        for name, value in zip(names, row, strict=False):
            if value is None:
                continue
            text = str(value).strip()
            if not text:
                continue
            bucket = samples.setdefault(name, [])
            if text not in bucket and len(bucket) < 3:
                bucket.append(text[:200])
    return {name: " | ".join(values) for name, values in samples.items()}


async def introspect(kind: str, config: dict) -> list[SourceField]:
    """读取远端表/字段并采样，返回与 CSV 导入同构的字段行。"""
    dsn = resolve_dsn(kind, config)
    schema = str((config or {}).get("schema") or "").strip() or None
    max_tables = int((config or {}).get("max_tables") or 50)
    sample_rows = int((config or {}).get("sample_rows") or 3)
    engine = create_async_engine(dsn, pool_pre_ping=True)
    try:
        async with engine.connect() as connection:
            tables = await connection.run_sync(_collect_tables, schema, max_tables)
            rows: list[SourceField] = []
            for table in tables:
                samples = await _sample_rows(connection, engine, table, sample_rows)
                table_comment = table["comment"]
                for column in table["columns"]:
                    comment = column["comment"] or table_comment
                    rows.append(
                        SourceField(
                            asset=table["name"],
                            field=column["name"],
                            data_type=column["type"][:50],
                            comment=comment[:255],
                            sample=samples.get(column["name"], ""),
                        )
                    )
            return rows
    except ConnectorError:
        raise
    except Exception as exc:  # noqa: BLE001 远端异常需要带回页面
        raise ConnectorError(f"读取元数据失败：{exc}") from exc
    finally:
        await engine.dispose()
