"""数据源同步历史与连续失败次数

Revision ID: 0021_sync_history
Revises: 0020_classification_matrix
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "0021_sync_history"
down_revision = "0020_classification_matrix"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 与其它迁移保持一致：SQLite 用 batch 模式重建表，PostgreSQL 下自动退化为 ALTER TABLE
    with op.batch_alter_table("datasources") as batch:
        batch.add_column(
            sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0")
        )
    op.create_table(
        "data_source_syncs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("source_id", sa.String(length=36), nullable=False),
        sa.Column("trigger", sa.String(length=20), nullable=False, server_default="manual"),
        sa.Column("full", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("counts", sa.JSON(), nullable=False),
    )
    op.create_index(
        "ix_data_source_syncs_tenant_id", "data_source_syncs", ["tenant_id"]
    )
    op.create_index(
        "ix_data_source_syncs_source_id", "data_source_syncs", ["source_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_data_source_syncs_source_id", table_name="data_source_syncs")
    op.drop_index("ix_data_source_syncs_tenant_id", table_name="data_source_syncs")
    op.drop_table("data_source_syncs")
    with op.batch_alter_table("datasources") as batch:
        batch.drop_column("consecutive_failures")
