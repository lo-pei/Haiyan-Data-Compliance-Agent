"""报告封面附加文案按租户配置

Revision ID: 0056_report_cover
Revises: 0055_approval_groups
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0056_report_cover"
down_revision = "0055_approval_groups"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 封面附加文案：{"recipient": ..., "note": ...}，NULL 表示未配置
    op.add_column(
        "tenant_settings",
        sa.Column("report_cover", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tenant_settings", "report_cover")