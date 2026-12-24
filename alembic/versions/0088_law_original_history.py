"""law original history

Revision ID: 0088_law_original_history
Revises: 0087_law_originals
Create Date: 2026-12-24
"""

import sqlalchemy as sa

from alembic import op

revision = "0088_law_original_history"
down_revision = "0087_law_originals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "law_originals",
        sa.Column(
            "history_json",
            sa.Text(),
            nullable=False,
            server_default="[]",
        ),
    )


def downgrade() -> None:
    op.drop_column("law_originals", "history_json")
