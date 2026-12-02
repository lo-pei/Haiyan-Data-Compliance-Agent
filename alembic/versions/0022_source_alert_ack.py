"""数据源告警确认与静默

Revision ID: 0022_source_alert_ack
Revises: 0021_sync_history
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "0022_source_alert_ack"
down_revision = "0021_sync_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "datasources",
        sa.Column("alert_silenced_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "datasources",
        sa.Column("alert_acknowledged_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "datasources",
        sa.Column(
            "alert_acknowledged_by",
            sa.String(length=255),
            nullable=False,
            server_default="",
        ),
    )


def downgrade() -> None:
    op.drop_column("datasources", "alert_acknowledged_by")
    op.drop_column("datasources", "alert_acknowledged_at")
    op.drop_column("datasources", "alert_silenced_until")
