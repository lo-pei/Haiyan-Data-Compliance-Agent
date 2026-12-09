"""reviewer note acknowledged

Revision ID: 0064_reviewer_note_acknowledged
Revises: 0063_review_semantic_snapshot
Create Date: 2026-12-10
"""

import sqlalchemy as sa

from alembic import op

revision = "0064_reviewer_note_acknowledged"
down_revision = "0063_review_semantic_snapshot"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("product_reviewer_notes") as batch:
        batch.add_column(
            sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch.add_column(
            sa.Column(
                "acknowledged_by",
                sa.String(length=120),
                nullable=False,
                server_default="",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("product_reviewer_notes") as batch:
        batch.drop_column("acknowledged_by")
        batch.drop_column("acknowledged_at")