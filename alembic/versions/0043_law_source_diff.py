"""法规来源逐字差异：来源正文快照与变化差异

Revision ID: 0043_law_source_diff
Revises: 0042_law_source_changes
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0043_law_source_diff"
down_revision = "0042_law_source_changes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 上一次成功抓取的逐条正文快照；升级前的来源为空，首次变化没有逐字差异可看
    op.add_column(
        "law_source_watches",
        sa.Column("section_texts", sa.JSON(), nullable=False, server_default="{}"),
    )
    # 受影响条号的逐字差异；历史记录与超限情况为空对象
    op.add_column(
        "law_source_changes",
        sa.Column("diff", sa.JSON(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("law_source_changes", "diff")
    op.drop_column("law_source_watches", "section_texts")