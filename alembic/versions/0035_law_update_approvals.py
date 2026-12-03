"""法规更新单会签、差异预览与回滚快照

Revision ID: 0035_law_update_approvals
Revises: 0034_remediation_approvals
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0035_law_update_approvals"
down_revision = "0034_remediation_approvals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "law_corpus_updates",
        sa.Column("approvers", sa.JSON(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "law_corpus_updates",
        sa.Column("approval_threshold", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "law_corpus_updates",
        sa.Column("snapshot", sa.JSON(), nullable=False, server_default="{}"),
    )
    op.add_column(
        "law_corpus_updates",
        sa.Column("rolled_back_by", sa.String(length=255), nullable=False, server_default=""),
    )
    op.add_column(
        "law_corpus_updates",
        sa.Column("rolled_back_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "law_corpus_update_approvals",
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
            name="uq_law_corpus_update_approvals_update_approver",
        ),
    )
    op.create_index(
        "ix_law_corpus_update_approvals_update_id",
        "law_corpus_update_approvals",
        ["update_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_law_corpus_update_approvals_update_id",
        table_name="law_corpus_update_approvals",
    )
    op.drop_table("law_corpus_update_approvals")
    op.drop_column("law_corpus_updates", "rolled_back_at")
    op.drop_column("law_corpus_updates", "rolled_back_by")
    op.drop_column("law_corpus_updates", "snapshot")
    op.drop_column("law_corpus_updates", "approval_threshold")
    op.drop_column("law_corpus_updates", "approvers")
