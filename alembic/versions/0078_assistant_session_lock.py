"""assistant session run lock

Revision ID: 0078_assistant_session_lock
Revises: 0077_assistant_agent_v2
Create Date: 2026-12-22
"""

import sqlalchemy as sa

from alembic import op

revision = "0078_assistant_session_lock"
down_revision = "0077_assistant_agent_v2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("assistant_sessions") as batch:
        batch.add_column(
            sa.Column("active_run_id", sa.String(length=40), nullable=True)
        )
        batch.add_column(
            sa.Column("active_run_expires_at", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("assistant_sessions") as batch:
        batch.drop_column("active_run_expires_at")
        batch.drop_column("active_run_id")
