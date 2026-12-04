"""法规问答记录差评原因：反馈按原因分类统计

Revision ID: 0046_law_qa_feedback_reason
Revises: 0045_api_keys
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0046_law_qa_feedback_reason"
down_revision = "0045_api_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "law_qa_records",
        sa.Column(
            "feedback_reason", sa.String(length=32), nullable=False, server_default=""
        ),
    )


def downgrade() -> None:
    op.drop_column("law_qa_records", "feedback_reason")