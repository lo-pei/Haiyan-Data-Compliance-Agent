"""dpia versions

Revision ID: 0066_dpia_versions
Revises: 0065_review_job_progress
Create Date: 2026-12-13
"""

import sqlalchemy as sa

from alembic import op

revision = "0066_dpia_versions"
down_revision = "0065_review_job_progress"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("dpia_assessments") as batch:
        batch.add_column(sa.Column("previous_id", sa.String(36), nullable=True))
        batch.add_column(
            sa.Column("version", sa.Integer(), nullable=False, server_default="1")
        )
        batch.create_index(
            "ix_dpia_assessments_previous_id", ["previous_id"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("dpia_assessments") as batch:
        batch.drop_index("ix_dpia_assessments_previous_id")
        batch.drop_column("version")
        batch.drop_column("previous_id")
