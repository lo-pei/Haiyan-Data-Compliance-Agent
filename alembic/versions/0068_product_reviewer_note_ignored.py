"""product reviewer note ignored

Revision ID: 0068_product_reviewer_note_ignored
Revises: 0067_cross_border_versions
Create Date: 2026-12-13
"""

import sqlalchemy as sa

from alembic import op

revision = "0068_product_reviewer_note_ignored"
down_revision = "0067_cross_border_versions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("product_reviewer_notes") as batch:
        batch.add_column(
            sa.Column("ignored_at", sa.DateTime(timezone=True), nullable=True)
        )
        batch.add_column(
            sa.Column(
                "ignored_by",
                sa.String(length=120),
                nullable=False,
                server_default="",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("product_reviewer_notes") as batch:
        batch.drop_column("ignored_by")
        batch.drop_column("ignored_at")
