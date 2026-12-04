"""租户级自动会签人：按严重程度（high/medium/low）覆盖全局配置

Revision ID: 0048_tenant_remediation_approvers
Revises: 0047_tenant_attachment_limits
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0048_tenant_remediation_approvers"
down_revision = "0047_tenant_attachment_limits"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # NULL 表示未配置、回落全局 IDCA_REMEDIATION_APPROVERS_BY_SEVERITY；
    # 非 NULL 的 JSON 对象整表替换全局映射
    op.add_column(
        "tenant_settings",
        sa.Column(
            "remediation_approvers_by_severity", sa.JSON(), nullable=True
        ),
    )


def downgrade() -> None:
    op.drop_column("tenant_settings", "remediation_approvers_by_severity")