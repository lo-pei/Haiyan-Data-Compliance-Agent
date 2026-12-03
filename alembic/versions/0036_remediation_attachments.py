"""整改任务附件表

Revision ID: 0036_remediation_attachments
Revises: 0035_law_update_approvals
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0036_remediation_attachments"
down_revision = "0035_law_update_approvals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "remediation_attachments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column(
            "content_type", sa.String(length=120), nullable=False, server_default=""
        ),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sha256", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("storage_path", sa.Text(), nullable=False, server_default=""),
        sa.Column("uploaded_by", sa.String(length=255), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["task_id"], ["remediation_tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_remediation_attachments_tenant_id", "remediation_attachments", ["tenant_id"]
    )
    op.create_index(
        "ix_remediation_attachments_task_id", "remediation_attachments", ["task_id"]
    )
    op.create_index(
        "ix_remediation_attachments_tenant_task",
        "remediation_attachments",
        ["tenant_id", "task_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_remediation_attachments_tenant_task", table_name="remediation_attachments"
    )
    op.drop_index("ix_remediation_attachments_task_id", table_name="remediation_attachments")
    op.drop_index("ix_remediation_attachments_tenant_id", table_name="remediation_attachments")
    op.drop_table("remediation_attachments")
