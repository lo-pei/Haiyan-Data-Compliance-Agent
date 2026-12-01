"""审查任务队列

Revision ID: 0012_review_jobs
Revises: 0011_audit_log
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "0012_review_jobs"
down_revision = "0011_audit_log"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "review_jobs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column(
            "review_id",
            sa.String(length=36),
            sa.ForeignKey("reviews.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="queued"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "enqueued_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_review_jobs_tenant_id", "review_jobs", ["tenant_id"])
    op.create_index("ix_review_jobs_review_id", "review_jobs", ["review_id"])
    op.create_index("ix_review_jobs_status", "review_jobs", ["status"])


def downgrade() -> None:
    op.drop_index("ix_review_jobs_status", table_name="review_jobs")
    op.drop_index("ix_review_jobs_review_id", table_name="review_jobs")
    op.drop_index("ix_review_jobs_tenant_id", table_name="review_jobs")
    op.drop_table("review_jobs")
