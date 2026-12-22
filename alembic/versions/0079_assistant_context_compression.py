"""assistant context compression

Revision ID: 0079_assistant_context_compression
Revises: 0078_assistant_session_lock
Create Date: 2026-12-22
"""

import sqlalchemy as sa

from alembic import op

revision = "0079_assistant_context_compression"
down_revision = "0078_assistant_session_lock"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("assistant_sessions") as batch:
        batch.add_column(
            sa.Column(
                "history_summary", sa.Text(), nullable=False, server_default=""
            )
        )
    with op.batch_alter_table("assistant_runs") as batch:
        batch.add_column(
            sa.Column(
                "compacted",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("assistant_runs") as batch:
        batch.drop_column("compacted")
    with op.batch_alter_table("assistant_sessions") as batch:
        batch.drop_column("history_summary")
