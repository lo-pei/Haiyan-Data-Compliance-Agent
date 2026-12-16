"""product reviewer note reasons

Revision ID: 0072_product_reviewer_note_reasons
Revises: 0071_law_qa_session_title
Create Date: 2026-12-16
"""

import sqlalchemy as sa

from alembic import op

revision = "0072_product_reviewer_note_reasons"
down_revision = "0071_law_qa_session_title"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("product_reviewer_notes") as batch:
        batch.add_column(
            sa.Column(
                "acknowledged_reason",
                sa.Text(),
                nullable=False,
                server_default="",
            )
        )
        batch.add_column(
            sa.Column(
                "ignored_reason",
                sa.Text(),
                nullable=False,
                server_default="",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("product_reviewer_notes") as batch:
        batch.drop_column("ignored_reason")
        batch.drop_column("acknowledged_reason")