"""租户级整改告警接收人：按严重程度（high/medium/low）覆盖全局配置

Revision ID: 0049_tenant_remediation_alert_recipients
Revises: 0048_tenant_remediation_approvers
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0049_tenant_remediation_alert_recipients"
down_revision = "0048_tenant_remediation_approvers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # NULL 表示未配置、回落全局 IDCA_REMEDIATION_ALERT_RECIPIENTS；
    # 非 NULL 的 JSON 对象整表替换全局接收人
    op.add_column(
        "tenant_settings",
        sa.Column(
            "remediation_alert_recipients_by_severity", sa.JSON(), nullable=True
        ),
    )


def downgrade() -> None:
    op.drop_column("tenant_settings", "remediation_alert_recipients_by_severity")