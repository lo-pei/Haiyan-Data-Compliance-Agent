"""法规来源监听记录关联自动生成的待审更新单

Revision ID: 0041_law_watch_drafts
Revises: 0040_law_qa_feedback
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0041_law_watch_drafts"
down_revision = "0040_law_qa_feedback"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "law_source_watches",
        sa.Column(
            "draft_update_id", sa.String(length=36), nullable=False, server_default=""
        ),
    )
    op.add_column(
        "law_source_watches",
        sa.Column(
            "draft_signature", sa.String(length=64), nullable=False, server_default=""
        ),
    )


def downgrade() -> None:
    op.drop_column("law_source_watches", "draft_signature")
    op.drop_column("law_source_watches", "draft_update_id")
