"""审批组成员管理

Revision ID: 0055_approval_groups
Revises: 0054_law_rollback_approvals
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0055_approval_groups"
down_revision = "0054_law_rollback_approvals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 审批组：命名的一组会签人，创建更新单/整改任务时可整体带出
    op.add_column(
        "tenant_settings",
        sa.Column("approval_groups", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tenant_settings", "approval_groups")