"""租户级报告配置

Revision ID: 0014_tenant_settings
Revises: 0013_review_job_backoff
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "0014_tenant_settings"
down_revision = "0013_review_job_backoff"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenant_settings",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("report_org_name", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("report_title", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("report_confidential", sa.String(length=120), nullable=False, server_default=""),
        sa.Column(
            "default_template", sa.String(length=20), nullable=False, server_default="standard"
        ),
        sa.Column("updated_by", sa.String(length=120), nullable=False, server_default=""),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_tenant_settings_tenant_id", "tenant_settings", ["tenant_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_tenant_settings_tenant_id", table_name="tenant_settings")
    op.drop_table("tenant_settings")
