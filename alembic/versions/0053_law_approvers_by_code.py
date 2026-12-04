"""法规更新会签人（按法规代码）

Revision ID: 0053_law_approvers_by_code
Revises: 0052_remediation_email_templates
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0053_law_approvers_by_code"
down_revision = "0052_remediation_email_templates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 租户级法规更新会签人：NULL 表示未配置、提交更新单时不自动带出；
    # 非 NULL 为 {"<law_code>": ["a@x", ...]}，特殊键 "*" 为默认组
    op.add_column(
        "tenant_settings",
        sa.Column("law_approvers_by_code", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tenant_settings", "law_approvers_by_code")