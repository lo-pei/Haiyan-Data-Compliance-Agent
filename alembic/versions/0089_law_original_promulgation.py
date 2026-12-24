"""law original promulgation

Revision ID: 0089_law_original_promulgation
Revises: 0088_law_original_history
Create Date: 2026-12-24
"""

import sqlalchemy as sa

from alembic import op

revision = "0089_law_original_promulgation"
down_revision = "0088_law_original_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "law_originals",
        sa.Column(
            "promulgation_text",
            sa.Text(),
            nullable=False,
            server_default="",
        ),
    )


def downgrade() -> None:
    op.drop_column("law_originals", "promulgation_text")
