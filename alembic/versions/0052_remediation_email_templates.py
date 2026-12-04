"""整改通知邮件模板

Revision ID: 0052_remediation_email_templates
Revises: 0051_remediation_reopen_approval
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0052_remediation_email_templates"
down_revision = "0051_remediation_reopen_approval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 租户级整改通知邮件模板：NULL 回落内置默认模板；非 NULL 为
    # {"<event>": {"subject": "...", "body": "..."}}，未列出的事件按内置默认渲染
    op.add_column(
        "tenant_settings",
        sa.Column("remediation_email_templates", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("tenant_settings", "remediation_email_templates")