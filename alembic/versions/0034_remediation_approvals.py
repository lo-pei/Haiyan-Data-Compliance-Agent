"""整改审批会签与提醒升级

Revision ID: 0034_remediation_approvals
Revises: 0033_law_source_watches
Create Date: 2026-12-03
"""

import sqlalchemy as sa

from alembic import op

revision = "0034_remediation_approvals"
down_revision = "0033_law_source_watches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "remediation_tasks",
        sa.Column("approvers", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "remediation_tasks",
        sa.Column(
            "approval_threshold", sa.Integer(), nullable=False, server_default="1"
        ),
    )
    op.add_column(
        "remediation_tasks",
        sa.Column("reminder_sent_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "remediation_tasks",
        sa.Column("escalated_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "remediation_approvals",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("approver_email", sa.String(length=255), nullable=False),
        # pending / approved / rejected
        sa.Column("decision", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["task_id"], ["remediation_tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_id", "approver_email", name="uq_remediation_approvals_task_approver"
        ),
    )
    op.create_index(
        "ix_remediation_approvals_tenant_id", "remediation_approvals", ["tenant_id"]
    )
    op.create_index("ix_remediation_approvals_task_id", "remediation_approvals", ["task_id"])
    op.create_index(
        "ix_remediation_approvals_tenant_decision",
        "remediation_approvals",
        ["tenant_id", "decision"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_remediation_approvals_tenant_decision", table_name="remediation_approvals"
    )
    op.drop_index("ix_remediation_approvals_task_id", table_name="remediation_approvals")
    op.drop_index("ix_remediation_approvals_tenant_id", table_name="remediation_approvals")
    op.drop_table("remediation_approvals")
    op.drop_column("remediation_tasks", "escalated_at")
    op.drop_column("remediation_tasks", "reminder_sent_at")
    op.drop_column("remediation_tasks", "approval_threshold")
    op.drop_column("remediation_tasks", "approvers")
