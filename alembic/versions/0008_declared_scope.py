"""文档增加全文/片段声明

Revision ID: 0008_declared_scope
Revises: 0007_profile
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "0008_declared_scope"
down_revision = "0007_profile"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("documents") as batch:
        batch.add_column(
            sa.Column(
                "declared_scope", sa.String(length=16), nullable=False, server_default="auto"
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("documents") as batch:
        batch.drop_column("declared_scope")
