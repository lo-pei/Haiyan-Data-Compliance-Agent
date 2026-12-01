"""审查任务增加失败原因

Revision ID: 0009_review_error
Revises: 0008_declared_scope
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "0009_review_error"
down_revision = "0008_declared_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("reviews") as batch:
        batch.add_column(sa.Column("error", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("reviews") as batch:
        batch.drop_column("error")
