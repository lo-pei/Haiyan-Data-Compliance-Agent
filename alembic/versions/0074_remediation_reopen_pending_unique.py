"""remediation reopen pending unique

Revision ID: 0074_remediation_reopen_pending_unique
Revises: 0073_dpia_successor_unique
Create Date: 2026-12-20
"""

import sqlalchemy as sa

from alembic import op

revision = "0074_remediation_reopen_pending_unique"
down_revision = "0073_dpia_successor_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_remediation_reopen_requests_pending",
        "remediation_reopen_requests",
        ["tenant_id", "task_id"],
        unique=True,
        sqlite_where=sa.text("status = 'pending'"),
        postgresql_where=sa.text("status = 'pending'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_remediation_reopen_requests_pending",
        table_name="remediation_reopen_requests",
    )