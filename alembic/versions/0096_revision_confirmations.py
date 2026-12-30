"""修订稿复查人工确认：在复查关联行上追加一次性确认结论

Revision ID: 0096_revision_confirmations
Revises: 0095_revision_checks
Create Date: 2026-12-30
"""

import sqlalchemy as sa

from alembic import op

revision = "0096_revision_confirmations"
down_revision = "0095_revision_checks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # SQLite / PostgreSQL 均支持 ADD COLUMN；server_default 兼容既有复查行
    op.add_column(
        "revision_checks",
        sa.Column(
            "confirmed_decision",
            sa.String(length=16),
            nullable=False,
            server_default="",
        ),
    )
    op.add_column(
        "revision_checks",
        sa.Column(
            "confirmed_note",
            sa.Text(),
            nullable=False,
            server_default="",
        ),
    )
    op.add_column(
        "revision_checks",
        sa.Column(
            "confirmed_by",
            sa.String(length=255),
            nullable=False,
            server_default="",
        ),
    )
    op.add_column(
        "revision_checks",
        sa.Column(
            "confirmed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )


def downgrade() -> None:
    # 仅删除确认列；复查关联行、唯一约束、外键与索引保持不变
    with op.batch_alter_table("revision_checks") as batch_op:
        batch_op.drop_column("confirmed_at")
        batch_op.drop_column("confirmed_by")
        batch_op.drop_column("confirmed_note")
        batch_op.drop_column("confirmed_decision")
