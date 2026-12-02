"""审查任务租约

Revision ID: 0015_review_job_lease
Revises: 0014_tenant_settings
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "0015_review_job_lease"
down_revision = "0014_tenant_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "review_jobs",
        sa.Column("lease_owner", sa.String(length=120), nullable=False, server_default=""),
    )
    op.add_column(
        "review_jobs",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("review_jobs", "lease_expires_at")
    op.drop_column("review_jobs", "lease_owner")
