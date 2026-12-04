"""整改任务重开审批

Revision ID: 0051_remediation_reopen_approval
Revises: 0050_remediation_reopen_limit
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0051_remediation_reopen_approval"
down_revision = "0050_remediation_reopen_limit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 租户级重开审批开关：NULL 回落全局 IDCA_REMEDIATION_REOPEN_APPROVAL
    op.add_column(
        "tenant_settings",
        sa.Column("remediation_reopen_approval", sa.Boolean(), nullable=True),
    )
    op.create_table(
        "remediation_reopen_requests",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("requested_by", sa.String(length=255), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("decided_by", sa.String(length=255), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["remediation_tasks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_remediation_reopen_requests_tenant_id",
        "remediation_reopen_requests",
        ["tenant_id"],
    )
    op.create_index(
        "ix_remediation_reopen_requests_task_id",
        "remediation_reopen_requests",
        ["task_id"],
    )
    op.create_index(
        "ix_remediation_reopen_requests_tenant_status",
        "remediation_reopen_requests",
        ["tenant_id", "status"],
    )
    op.create_index(
        "ix_remediation_reopen_requests_task_status",
        "remediation_reopen_requests",
        ["task_id", "status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_remediation_reopen_requests_task_status",
        table_name="remediation_reopen_requests",
    )
    op.drop_index(
        "ix_remediation_reopen_requests_tenant_status",
        table_name="remediation_reopen_requests",
    )
    op.drop_index(
        "ix_remediation_reopen_requests_task_id",
        table_name="remediation_reopen_requests",
    )
    op.drop_index(
        "ix_remediation_reopen_requests_tenant_id",
        table_name="remediation_reopen_requests",
    )
    op.drop_table("remediation_reopen_requests")
    op.drop_column("tenant_settings", "remediation_reopen_approval")