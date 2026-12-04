"""Word 导出报告版式按租户配置

Revision ID: 0057_report_word_layout
Revises: 0056_report_cover
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0057_report_word_layout"
down_revision = "0056_report_cover"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Word 报告版式 key（classic / formal / business），空串表示使用经典版式
    op.add_column(
        "tenant_settings",
        sa.Column(
            "report_word_layout", sa.String(length=20), nullable=False, server_default=""
        ),
    )


def downgrade() -> None:
    op.drop_column("tenant_settings", "report_word_layout")