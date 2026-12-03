"""DPIA 评估表

Revision ID: 0029_dpia_assessments
Revises: 0028_law_articles
Create Date: 2026-12-03
"""

import sqlalchemy as sa

from alembic import op

revision = "0029_dpia_assessments"
down_revision = "0028_law_articles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dpia_assessments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("scenario", sa.String(length=40), nullable=False, server_default="general"),
        sa.Column("scenario_name", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("answers", sa.JSON(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("risk_level", sa.String(length=10), nullable=False, server_default="low"),
        sa.Column("mandatory_missing", sa.JSON(), nullable=False),
        sa.Column("conclusion", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="completed"),
        sa.Column("created_by", sa.String(length=120), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_dpia_assessments_tenant_id", "dpia_assessments", ["tenant_id"])
    op.create_index(
        "ix_dpia_assessments_tenant_created",
        "dpia_assessments",
        ["tenant_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_dpia_assessments_tenant_created", table_name="dpia_assessments"
    )
    op.drop_index("ix_dpia_assessments_tenant_id", table_name="dpia_assessments")
    op.drop_table("dpia_assessments")
