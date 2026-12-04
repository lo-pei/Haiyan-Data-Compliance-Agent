"""法规更新单回滚走会签

Revision ID: 0054_law_rollback_approvals
Revises: 0053_law_approvers_by_code
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0054_law_rollback_approvals"
down_revision = "0053_law_approvers_by_code"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 回滚申请：配置了会签人的更新单，回滚登记为申请而非立即执行
    op.add_column(
        "law_corpus_updates",
        sa.Column(
            "rollback_requested_by", sa.String(length=255), nullable=False, server_default=""
        ),
    )
    op.add_column(
        "law_corpus_updates",
        sa.Column("rollback_requested_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "law_corpus_rollback_approvals",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("update_id", sa.String(length=36), nullable=False),
        sa.Column("approver_email", sa.String(length=255), nullable=False),
        # pending / approved / rejected
        sa.Column("decision", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["update_id"], ["law_corpus_updates.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "update_id",
            "approver_email",
            name="uq_law_corpus_rollback_approvals_update_approver",
        ),
    )
    op.create_index(
        "ix_law_corpus_rollback_approvals_update_id",
        "law_corpus_rollback_approvals",
        ["update_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_law_corpus_rollback_approvals_update_id",
        table_name="law_corpus_rollback_approvals",
    )
    op.drop_table("law_corpus_rollback_approvals")
    op.drop_column("law_corpus_updates", "rollback_requested_at")
    op.drop_column("law_corpus_updates", "rollback_requested_by")