"""审查记录增加文档画像

Revision ID: 0007_profile
Revises: 0006_semantic
Create Date: 2026-12-01
"""

import sqlalchemy as sa

from alembic import op

revision = "0007_profile"
down_revision = "0006_semantic"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("reviews") as batch:
        batch.add_column(
            sa.Column("document_profile", sa.JSON(), nullable=False, server_default="{}")
        )


def downgrade() -> None:
    with op.batch_alter_table("reviews") as batch:
        batch.drop_column("document_profile")
