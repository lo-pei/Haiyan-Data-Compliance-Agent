"""法规来源变更监听

Revision ID: 0033_law_source_watches
Revises: 0032_law_corpus_updates
Create Date: 2026-12-03
"""

import sqlalchemy as sa

from alembic import op

revision = "0033_law_source_watches"
down_revision = "0032_law_corpus_updates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "law_source_watches",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("law_code", sa.String(length=32), nullable=False),
        sa.Column("law_name", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("url", sa.String(length=1024), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="ok"),
        sa.Column("error", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "check_interval_minutes", sa.Integer(), nullable=False, server_default="1440"
        ),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("law_code", "url", name="uq_law_source_watches_law_url"),
    )
    op.create_index("ix_law_source_watches_law_code", "law_source_watches", ["law_code"])
    op.create_index("ix_law_source_watches_status", "law_source_watches", ["status"])


def downgrade() -> None:
    op.drop_index("ix_law_source_watches_status", table_name="law_source_watches")
    op.drop_index("ix_law_source_watches_law_code", table_name="law_source_watches")
    op.drop_table("law_source_watches")
