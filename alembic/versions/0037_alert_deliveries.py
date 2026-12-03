"""通知投递记录表

Revision ID: 0037_alert_deliveries
Revises: 0036_remediation_attachments
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0037_alert_deliveries"
down_revision = "0036_remediation_attachments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "alert_deliveries",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column(
            "channel", sa.String(length=20), nullable=False, server_default="webhook"
        ),
        sa.Column("event", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("target", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("payload", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "payload_digest", sa.String(length=64), nullable=False, server_default=""
        ),
        sa.Column("status", sa.String(length=10), nullable=False, server_default="failed"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
        sa.Column("related_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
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
    op.create_index("ix_alert_deliveries_tenant_id", "alert_deliveries", ["tenant_id"])
    op.create_index(
        "ix_alert_deliveries_status_next",
        "alert_deliveries",
        ["status", "next_attempt_at"],
    )
    op.create_index(
        "ix_alert_deliveries_tenant_created",
        "alert_deliveries",
        ["tenant_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_alert_deliveries_tenant_created", table_name="alert_deliveries"
    )
    op.drop_index("ix_alert_deliveries_status_next", table_name="alert_deliveries")
    op.drop_index("ix_alert_deliveries_tenant_id", table_name="alert_deliveries")
    op.drop_table("alert_deliveries")
