"""cross border assessments

Revision ID: 0062_cross_border_assessments
Revises: 0061_product_reviews
Create Date: 2026-12-09
"""

import sqlalchemy as sa

from alembic import op

revision = "0062_cross_border_assessments"
down_revision = "0061_product_reviews"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cross_border_assessments",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column(
            "questionnaire_version", sa.String(length=40), nullable=False, server_default=""
        ),
        sa.Column("rule_version", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("answers", sa.JSON(), nullable=False),
        sa.Column("route", sa.String(length=30), nullable=False, server_default=""),
        sa.Column("route_label", sa.String(length=60), nullable=False, server_default=""),
        sa.Column("obligations", sa.JSON(), nullable=False),
        sa.Column("missing", sa.JSON(), nullable=False),
        sa.Column("citations", sa.JSON(), nullable=False),
        sa.Column("boundary_notes", sa.JSON(), nullable=False),
        sa.Column("conclusion", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="completed"),
        sa.Column("created_by", sa.String(length=120), nullable=False, server_default=""),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "ix_cross_border_assessments_tenant_id",
        "cross_border_assessments",
        ["tenant_id"],
    )
    op.create_index(
        "ix_cross_border_assessments_tenant_created",
        "cross_border_assessments",
        ["tenant_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_cross_border_assessments_tenant_created",
        table_name="cross_border_assessments",
    )
    op.drop_index(
        "ix_cross_border_assessments_tenant_id", table_name="cross_border_assessments"
    )
    op.drop_table("cross_border_assessments")