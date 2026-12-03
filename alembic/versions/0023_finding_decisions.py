"""复核决策历史

Revision ID: 0023_finding_decisions
Revises: 0022_source_alert_ack
Create Date: 2026-12-03
"""

import sqlalchemy as sa

from alembic import op

revision = "0023_finding_decisions"
down_revision = "0022_source_alert_ack"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "finding_decisions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("review_id", sa.String(length=36), nullable=False),
        sa.Column("finding_id", sa.String(length=36), nullable=False),
        sa.Column("rule_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("rule_name", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("decision", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("actor_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("actor_email", sa.String(length=120), nullable=False, server_default=""),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["review_id"], ["reviews.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_finding_decisions_tenant_id", "finding_decisions", ["tenant_id"])
    op.create_index("ix_finding_decisions_review_id", "finding_decisions", ["review_id"])
    op.create_index("ix_finding_decisions_finding_id", "finding_decisions", ["finding_id"])


def downgrade() -> None:
    op.drop_index("ix_finding_decisions_finding_id", table_name="finding_decisions")
    op.drop_index("ix_finding_decisions_review_id", table_name="finding_decisions")
    op.drop_index("ix_finding_decisions_tenant_id", table_name="finding_decisions")
    op.drop_table("finding_decisions")
