"""remediation finding link

Revision ID: 0090_remediation_finding_link
Revises: 0089_law_original_promulgation
Create Date: 2026-12-24
"""

import sqlalchemy as sa

from alembic import op

revision = "0090_remediation_finding_link"
down_revision = "0089_law_original_promulgation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 记录任务由哪个风险项生成：为空表示手工/其它来源创建，重复建任务时按它判定
    op.add_column(
        "remediation_tasks",
        sa.Column("finding_id", sa.String(length=36), nullable=False, server_default=""),
    )
    op.create_index(
        "ix_remediation_tasks_tenant_finding",
        "remediation_tasks",
        ["tenant_id", "finding_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_remediation_tasks_tenant_finding", table_name="remediation_tasks")
    op.drop_column("remediation_tasks", "finding_id")
