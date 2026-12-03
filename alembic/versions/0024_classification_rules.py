"""分级矩阵版本快照与租户自定义规则

Revision ID: 0024_classification_rules
Revises: 0023_finding_decisions
Create Date: 2026-12-03
"""

import sqlalchemy as sa

from alembic import op

revision = "0024_classification_rules"
down_revision = "0023_finding_decisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenant_settings",
        sa.Column(
            "classification_custom_rules", sa.JSON(), nullable=False, server_default="[]"
        ),
    )
    op.add_column(
        "classifications",
        sa.Column("matrix_id", sa.String(length=40), nullable=False, server_default=""),
    )
    op.add_column(
        "classifications",
        sa.Column(
            "matrix_version", sa.String(length=40), nullable=False, server_default=""
        ),
    )


def downgrade() -> None:
    op.drop_column("classifications", "matrix_version")
    op.drop_column("classifications", "matrix_id")
    op.drop_column("tenant_settings", "classification_custom_rules")
