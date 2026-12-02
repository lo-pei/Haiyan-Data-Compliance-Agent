"""数据源连接器字段

Revision ID: 0018_datasource_connector
Revises: 0017_data_assets
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "0018_datasource_connector"
down_revision = "0017_data_assets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "datasources",
        sa.Column("config", sa.JSON(), nullable=False, server_default="{}"),
    )
    op.add_column(
        "datasources",
        sa.Column("status", sa.String(length=20), nullable=False, server_default="ready"),
    )
    op.add_column(
        "datasources",
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "datasources",
        sa.Column("last_error", sa.String(length=500), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("datasources", "last_error")
    op.drop_column("datasources", "last_synced_at")
    op.drop_column("datasources", "status")
    op.drop_column("datasources", "config")
