"""dpia successor unique

Revision ID: 0073_dpia_successor_unique
Revises: 0072_product_reviewer_note_reasons
Create Date: 2026-12-20
"""

import sqlalchemy as sa

from alembic import op

revision = "0073_dpia_successor_unique"
down_revision = "0072_product_reviewer_note_reasons"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_dpia_assessments_successor",
        "dpia_assessments",
        ["tenant_id", "previous_id"],
        unique=True,
        sqlite_where=sa.text("previous_id IS NOT NULL"),
        postgresql_where=sa.text("previous_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_dpia_assessments_successor", table_name="dpia_assessments")