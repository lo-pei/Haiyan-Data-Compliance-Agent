"""整改任务与流转记录表

Revision ID: 0031_remediation_tasks
Revises: 0030_data_incidents
Create Date: 2026-12-03
"""

import sqlalchemy as sa

from alembic import op

revision = "0031_remediation_tasks"
down_revision = "0030_data_incidents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "remediation_tasks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False, server_default="manual"),
        sa.Column("source_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("severity", sa.String(length=10), nullable=False, server_default="medium"),
        sa.Column("owner_email", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="open"),
        sa.Column("verification_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("verified_by", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=255), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_remediation_tasks_tenant_id", "remediation_tasks", ["tenant_id"])
    op.create_index(
        "ix_remediation_tasks_tenant_status",
        "remediation_tasks",
        ["tenant_id", "status"],
    )
    op.create_index(
        "ix_remediation_tasks_tenant_due", "remediation_tasks", ["tenant_id", "due_at"]
    )

    op.create_table(
        "remediation_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("action", sa.String(length=20), nullable=False),
        sa.Column("from_status", sa.String(length=20), nullable=False, server_default=""),
        sa.Column("to_status", sa.String(length=20), nullable=False, server_default=""),
        sa.Column("actor_email", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["task_id"], ["remediation_tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_remediation_events_tenant_id", "remediation_events", ["tenant_id"])
    op.create_index("ix_remediation_events_task_id", "remediation_events", ["task_id"])
    op.create_index(
        "ix_remediation_events_task_created",
        "remediation_events",
        ["task_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_remediation_events_task_created", table_name="remediation_events")
    op.drop_index("ix_remediation_events_task_id", table_name="remediation_events")
    op.drop_index("ix_remediation_events_tenant_id", table_name="remediation_events")
    op.drop_table("remediation_events")
    op.drop_index("ix_remediation_tasks_tenant_due", table_name="remediation_tasks")
    op.drop_index("ix_remediation_tasks_tenant_status", table_name="remediation_tasks")
    op.drop_index("ix_remediation_tasks_tenant_id", table_name="remediation_tasks")
    op.drop_table("remediation_tasks")
