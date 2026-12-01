"""审查结果扩展：复核状态与文档名冗余

Revision ID: 0005_review_decisions
Revises: 0004_reviews
Create Date: 2026-12-01
"""

import sqlalchemy as sa

from alembic import op

revision = "0005_review_decisions"
down_revision = "0004_reviews"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("reviews") as batch:
        batch.add_column(
            sa.Column("document_filename", sa.String(255), nullable=False, server_default="")
        )

    with op.batch_alter_table("findings") as batch:
        batch.add_column(
            sa.Column("category", sa.String(50), nullable=False, server_default="通用")
        )
        batch.add_column(
            sa.Column("status", sa.String(20), nullable=False, server_default="pending")
        )
        batch.add_column(
            sa.Column("decision_note", sa.Text(), nullable=False, server_default="")
        )
        batch.add_column(
            sa.Column("decided_by", sa.String(36), nullable=False, server_default="")
        )
        batch.add_column(sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_index("ix_findings_status", ["status"])


def downgrade() -> None:
    with op.batch_alter_table("findings") as batch:
        batch.drop_index("ix_findings_status")
        batch.drop_column("decided_at")
        batch.drop_column("decided_by")
        batch.drop_column("decision_note")
        batch.drop_column("status")
        batch.drop_column("category")

    with op.batch_alter_table("reviews") as batch:
        batch.drop_column("document_filename")
