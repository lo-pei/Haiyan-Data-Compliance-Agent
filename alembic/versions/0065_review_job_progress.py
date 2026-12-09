"""review job progress

Revision ID: 0065_review_job_progress
Revises: 0064_reviewer_note_acknowledged
Create Date: 2026-12-10
"""

import sqlalchemy as sa

from alembic import op

revision = "0065_review_job_progress"
down_revision = "0064_reviewer_note_acknowledged"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("review_jobs") as batch:
        batch.add_column(
            sa.Column("progress", sa.Integer(), nullable=False, server_default="0")
        )


def downgrade() -> None:
    with op.batch_alter_table("review_jobs") as batch:
        batch.drop_column("progress")