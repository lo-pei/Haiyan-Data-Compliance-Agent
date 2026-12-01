"""语义通道：复核结论字段与审查引擎状态

Revision ID: 0006_semantic
Revises: 0005_review_decisions
Create Date: 2026-12-01
"""

import sqlalchemy as sa

from alembic import op

revision = "0006_semantic"
down_revision = "0005_review_decisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("reviews") as batch:
        batch.add_column(
            sa.Column("semantic_status", sa.String(20), nullable=False, server_default="disabled")
        )

    with op.batch_alter_table("findings") as batch:
        batch.add_column(
            sa.Column("conflict", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(
            sa.Column("semantic_reason", sa.Text(), nullable=False, server_default="")
        )


def downgrade() -> None:
    with op.batch_alter_table("findings") as batch:
        batch.drop_column("semantic_reason")
        batch.drop_column("conflict")

    with op.batch_alter_table("reviews") as batch:
        batch.drop_column("semantic_status")
