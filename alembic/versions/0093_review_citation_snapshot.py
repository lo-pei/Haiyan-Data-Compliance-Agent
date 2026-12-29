"""审查结论引用快照：findings.law_code 与 citation_snapshot

Revision ID: 0093_review_citation_snapshot
Revises: 0092_data_integrity
Create Date: 2026-12-30
"""

import sqlalchemy as sa

from alembic import op

revision = "0093_review_citation_snapshot"
down_revision = "0092_data_integrity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 旧审查没有审查时快照：默认空串/空对象；报告回退原 law/article 并注明未保存快照。
    # 空对象默认值在 SQLite 与 PostgreSQL 下均为合法常量默认，避免逐行回填。
    op.add_column(
        "findings",
        sa.Column("law_code", sa.String(length=32), nullable=False, server_default=""),
    )
    op.add_column(
        "findings",
        sa.Column("citation_snapshot", sa.JSON(), nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    op.drop_column("findings", "citation_snapshot")
    op.drop_column("findings", "law_code")
