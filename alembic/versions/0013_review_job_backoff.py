"""审查任务退避重排

Revision ID: 0013_review_job_backoff
Revises: 0012_review_jobs
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "0013_review_job_backoff"
down_revision = "0012_review_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "review_jobs", sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("review_jobs", "next_run_at")
