"""PostgreSQL 行级安全：documents、segments

仅对 PostgreSQL 生效；SQLite（本地开发）跳过，隔离由应用层查询条件保证。

Revision ID: 0003_rls
Revises: 0002_auth
Create Date: 2026-12-01
"""

from alembic import op

revision = "0003_rls"
down_revision = "0002_auth"
branch_labels = None
depends_on = None

TENANT_TABLES = ("documents", "segments")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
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
