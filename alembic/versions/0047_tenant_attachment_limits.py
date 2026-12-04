"""租户级整改附件上限：配额与单任务附件数量可覆盖全局配置

Revision ID: 0047_tenant_attachment_limits
Revises: 0046_law_qa_feedback_reason
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0047_tenant_attachment_limits"
down_revision = "0046_law_qa_feedback_reason"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # NULL 表示未配置、回落全局 IDCA_REMEDIATION_ATTACHMENT_* 配置；0 表示不限制
    op.add_column(
        "tenant_settings",
        sa.Column("attachment_quota_mb", sa.Integer(), nullable=True),
    )
    op.add_column(
        "tenant_settings",
        sa.Column("attachment_limit", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tenant_settings", "attachment_limit")
    op.drop_column("tenant_settings", "attachment_quota_mb")