"""法规来源变化历史

Revision ID: 0042_law_source_changes
Revises: 0041_law_watch_drafts
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0042_law_source_changes"
down_revision = "0041_law_watch_drafts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "law_source_changes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("source_id", sa.String(length=36), nullable=False),
        sa.Column("law_code", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("changed_sections", sa.JSON(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("trigger", sa.String(length=20), nullable=False, server_default="auto"),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "acknowledged_by", sa.String(length=128), nullable=False, server_default=""
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_law_source_changes_source_id", "law_source_changes", ["source_id"]
    )
    op.create_index(
        "ix_law_source_changes_source_time",
        "law_source_changes",
        ["source_id", "detected_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_law_source_changes_source_time", table_name="law_source_changes")
    op.drop_index("ix_law_source_changes_source_id", table_name="law_source_changes")
    op.drop_table("law_source_changes")
