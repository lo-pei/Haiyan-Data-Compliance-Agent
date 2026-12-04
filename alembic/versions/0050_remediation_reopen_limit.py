"""整改任务重开次数统计与租户级上限

Revision ID: 0050_remediation_reopen_limit
Revises: 0049_tenant_remediation_alert_recipients
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0050_remediation_reopen_limit"
down_revision = "0049_tenant_remediation_alert_recipients"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 租户级重开次数上限：NULL 回落全局 IDCA_REMEDIATION_REOPEN_LIMIT，0 不限制
    op.add_column(
        "tenant_settings",
        sa.Column("remediation_reopen_limit", sa.Integer(), nullable=True),
    )
    # 任务累计重开次数：已有任务从 0 起算
    op.add_column(
        "remediation_tasks",
        sa.Column("reopen_count", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("remediation_tasks", "reopen_count")
    op.drop_column("tenant_settings", "remediation_reopen_limit")