"""租户分级矩阵模板

Revision ID: 0020_classification_matrix
Revises: 0019_asset_sync
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "0020_classification_matrix"
down_revision = "0019_asset_sync"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 空值表示使用默认模板 pii-35273，历史租户无需回填
    op.add_column(
        "tenant_settings",
        sa.Column(
            "classification_matrix",
            sa.String(length=40),
            nullable=False,
            server_default="",
        ),
    )


def downgrade() -> None:
    op.drop_column("tenant_settings", "classification_matrix")
