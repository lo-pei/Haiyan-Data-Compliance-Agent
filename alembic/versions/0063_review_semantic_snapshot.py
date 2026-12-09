"""review semantic snapshot

Revision ID: 0063_review_semantic_snapshot
Revises: 0062_cross_border_assessments
Create Date: 2026-12-09
"""

import sqlalchemy as sa

from alembic import op

revision = "0063_review_semantic_snapshot"
down_revision = "0062_cross_border_assessments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("reviews") as batch:
        batch.add_column(
            sa.Column(
                "semantic_model", sa.String(length=120), nullable=False, server_default=""
            )
        )
        batch.add_column(
            sa.Column(
                "semantic_prompt_version",
                sa.String(length=40),
                nullable=False,
                server_default="",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("reviews") as batch:
        batch.drop_column("semantic_prompt_version")
        batch.drop_column("semantic_model")