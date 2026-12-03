"""复核历史恢复来源

Revision ID: 0025_decision_restore
Revises: 0024_classification_rules
Create Date: 2026-12-03
"""

import sqlalchemy as sa

from alembic import op

revision = "0025_decision_restore"
down_revision = "0024_classification_rules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "finding_decisions",
        sa.Column(
            "restored_from", sa.String(length=36), nullable=False, server_default=""
        ),
    )


def downgrade() -> None:
    op.drop_column("finding_decisions", "restored_from")
