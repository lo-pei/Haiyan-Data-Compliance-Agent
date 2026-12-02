"""数据源定时/增量同步

Revision ID: 0019_asset_sync
Revises: 0018_datasource_connector
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "0019_asset_sync"
down_revision = "0018_datasource_connector"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 表结构指纹：哈希一致的表在同步时跳过采样与字段写入
    op.add_column(
        "data_assets",
        sa.Column("meta_hash", sa.String(length=64), nullable=False, server_default=""),
    )
    # 上次同步尝试时刻（成功或失败都更新），用于计算下次自动同步是否到期
    op.add_column(
        "datasources",
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("datasources", "last_attempt_at")
    op.drop_column("data_assets", "meta_hash")
