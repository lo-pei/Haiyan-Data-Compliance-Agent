"""PostgreSQL 行级安全：documents、segments

仅对 PostgreSQL 生效；SQLite（本地开发）跳过，隔离由应用层查询条件保证。

Revision ID: 0003_rls
Revises: 0002_auth
Create Date: 2026-12-01
"""

import sqlalchemy as sa

from alembic import context as alembic_context
from alembic import op

revision = "0003_rls"
down_revision = "0002_auth"
branch_labels = None
depends_on = None

TENANT_TABLES = ("documents", "segments")


def _policy_exists(bind, table: str) -> bool:
    """查询 pg_policies 判断策略是否已存在（PostgreSQL 不支持 CREATE POLICY IF NOT EXISTS）。"""
    row = bind.execute(
        sa.text(
            "SELECT 1 FROM pg_policies "
            "WHERE schemaname = current_schema() "
            "AND tablename = :table AND policyname = :policy"
        ),
        {"table": table, "policy": f"tenant_isolation_{table}"},
    ).first()
    return row is not None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        # 策略已存在（如手工建过或历史重跑）时跳过，避免 DuplicateObject 中断整条迁移；
        # 离线脚本模式无法查询系统表，按原样输出 CREATE POLICY
        if not alembic_context.is_offline_mode() and _policy_exists(bind, table):
            continue
        # tenant_id 是 varchar(36)，与 current_setting 返回的 text 直接比较；
        # 早期写成 ::uuid 会因 varchar = uuid 无运算符而让迁移在 PostgreSQL 上直接失败。
        op.execute(
            f"""
            CREATE POLICY tenant_isolation_{table} ON {table}
            USING (tenant_id = current_setting('app.tenant_id', true))
            WITH CHECK (tenant_id = current_setting('app.tenant_id', true))
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for table in TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation_{table} ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
