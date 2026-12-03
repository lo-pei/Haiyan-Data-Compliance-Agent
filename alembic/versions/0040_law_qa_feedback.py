"""法规问答记录增加用户反馈

Revision ID: 0040_law_qa_feedback
Revises: 0039_law_qa_records
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0040_law_qa_feedback"
down_revision = "0039_law_qa_records"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "law_qa_records",
        sa.Column("feedback", sa.String(length=10), nullable=False, server_default=""),
    )
    op.add_column(
        "law_qa_records",
        sa.Column("feedback_note", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "law_qa_records",
        sa.Column(
            "feedback_by", sa.String(length=255), nullable=False, server_default=""
        ),
    )
    op.add_column(
        "law_qa_records",
        sa.Column(
            "feedback_at", sa.DateTime(timezone=True), nullable=True
        ),
    )


def downgrade() -> None:
    op.drop_column("law_qa_records", "feedback_at")
    op.drop_column("law_qa_records", "feedback_by")
    op.drop_column("law_qa_records", "feedback_note")
    op.drop_column("law_qa_records", "feedback")
