"""报告分模板抬头

Revision ID: 0016_report_template_branding
Revises: 0015_review_job_lease
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "0016_report_template_branding"
down_revision = "0015_review_job_lease"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenant_settings",
        sa.Column(
            "report_template_branding",
            sa.JSON(),
            nullable=False,
            server_default="{}",
        ),
    )


def downgrade() -> None:
    op.drop_column("tenant_settings", "report_template_branding")
