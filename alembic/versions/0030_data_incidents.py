"""个人信息安全事件表

Revision ID: 0030_data_incidents
Revises: 0029_dpia_assessments
Create Date: 2026-12-03
"""

import sqlalchemy as sa

from alembic import op

revision = "0030_data_incidents"
down_revision = "0029_dpia_assessments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "data_incidents",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("categories", sa.JSON(), nullable=False),
        sa.Column("affected_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("severity", sa.String(length=10), nullable=False, server_default="medium"),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("measures", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="reported"),
        sa.Column("notify_regulator", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "notify_individuals", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("notified_regulator_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notified_individuals_at", sa.DateTime(timezone=True), nullable=True),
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
    op.create_index("ix_data_incidents_tenant_id", "data_incidents", ["tenant_id"])
    op.create_index(
        "ix_data_incidents_tenant_created", "data_incidents", ["tenant_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_data_incidents_tenant_created", table_name="data_incidents")
    op.drop_index("ix_data_incidents_tenant_id", table_name="data_incidents")
    op.drop_table("data_incidents")
