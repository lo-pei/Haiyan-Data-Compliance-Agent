"""法规语料更新单

Revision ID: 0032_law_corpus_updates
Revises: 0031_remediation_tasks
Create Date: 2026-12-03
"""

import sqlalchemy as sa

from alembic import op

revision = "0032_law_corpus_updates"
down_revision = "0031_remediation_tasks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "law_corpus_updates",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("law_code", sa.String(length=32), nullable=False),
        sa.Column("law_name", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("corpus_version", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("previous_version", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("diff", sa.JSON(), nullable=False),
        sa.Column("affected_rules", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("applied_by", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_law_corpus_updates_law_code", "law_corpus_updates", ["law_code"])
    op.create_index(
        "ix_law_corpus_updates_law_status",
        "law_corpus_updates",
        ["law_code", "status"],
    )
    op.create_index("ix_law_corpus_updates_created", "law_corpus_updates", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_law_corpus_updates_created", table_name="law_corpus_updates")
    op.drop_index("ix_law_corpus_updates_law_status", table_name="law_corpus_updates")
    op.drop_index("ix_law_corpus_updates_law_code", table_name="law_corpus_updates")
    op.drop_table("law_corpus_updates")
