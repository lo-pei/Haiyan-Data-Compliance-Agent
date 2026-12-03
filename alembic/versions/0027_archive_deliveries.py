"""归档投递记录表

Revision ID: 0027_archive_deliveries
Revises: 0026_classification_rule_versions
Create Date: 2026-12-03
"""

import sqlalchemy as sa

from alembic import op

revision = "0027_archive_deliveries"
down_revision = "0026_classification_rule_versions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "archive_deliveries",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("archive_file", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("target_url", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("backend", sa.String(length=10), nullable=False, server_default="http"),
        sa.Column("status", sa.String(length=10), nullable=False, server_default=""),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_archive_deliveries_tenant_id", "archive_deliveries", ["tenant_id"]
    )
    op.create_index(
        "ix_archive_deliveries_tenant_created",
        "archive_deliveries",
        ["tenant_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_archive_deliveries_tenant_created", table_name="archive_deliveries"
    )
    op.drop_index("ix_archive_deliveries_tenant_id", table_name="archive_deliveries")
    op.drop_table("archive_deliveries")
