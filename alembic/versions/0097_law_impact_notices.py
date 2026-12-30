"""法规更新复查提示表：按更新单 + 项目（审查）合并、去重的精确影响提示

Revision ID: 0097_law_impact_notices
Revises: 0096_revision_confirmations
Create Date: 2026-12-30
"""

import sqlalchemy as sa

from alembic import op

revision = "0097_law_impact_notices"
down_revision = "0096_revision_confirmations"
branch_labels = None
depends_on = None

UNIQUE_UPDATE_REVIEW = "uq_law_impact_notices_update_review"


def upgrade() -> None:
    # SQLite / PostgreSQL 均支持该建表语句；JSON 列用 server_default 兼容直接写入
    op.create_table(
        "law_impact_notices",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("update_id", sa.String(length=36), nullable=False),
        sa.Column("review_id", sa.String(length=36), nullable=False),
        sa.Column(
            "law_code", sa.String(length=32), nullable=False, server_default=""
        ),
        sa.Column(
            "document_filename",
            sa.String(length=255),
            nullable=False,
            server_default="",
        ),
        sa.Column(
            "finding_ids", sa.JSON(), nullable=False, server_default="[]"
        ),
        sa.Column("task_ids", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column(
            "rule_summaries", sa.JSON(), nullable=False, server_default="[]"
        ),
        sa.Column(
            "assignee_emails", sa.JSON(), nullable=False, server_default="[]"
        ),
        sa.Column(
            "status", sa.String(length=20), nullable=False, server_default="open"
        ),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "acted_by", sa.String(length=255), nullable=False, server_default=""
        ),
        sa.Column("acted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("remind_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by", sa.String(length=255), nullable=False, server_default=""
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["update_id"], ["law_corpus_updates.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["review_id"], ["reviews.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        # 同一租户、同一更新单、同一审查只保留一条提示
        sa.UniqueConstraint(
            "tenant_id",
            "update_id",
            "review_id",
            name=UNIQUE_UPDATE_REVIEW,
        ),
    )
    op.create_index(
        "ix_law_impact_notices_tenant_id", "law_impact_notices", ["tenant_id"]
    )
    op.create_index(
        "ix_law_impact_notices_update_id", "law_impact_notices", ["update_id"]
    )
    op.create_index(
        "ix_law_impact_notices_review_id", "law_impact_notices", ["review_id"]
    )
    op.create_index(
        "ix_law_impact_notices_tenant_status",
        "law_impact_notices",
        ["tenant_id", "status"],
    )
    op.create_index(
        "ix_law_impact_notices_tenant_update",
        "law_impact_notices",
        ["tenant_id", "update_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_law_impact_notices_tenant_update", table_name="law_impact_notices"
    )
    op.drop_index(
        "ix_law_impact_notices_tenant_status", table_name="law_impact_notices"
    )
    op.drop_index(
        "ix_law_impact_notices_review_id", table_name="law_impact_notices"
    )
    op.drop_index(
        "ix_law_impact_notices_update_id", table_name="law_impact_notices"
    )
    op.drop_index(
        "ix_law_impact_notices_tenant_id", table_name="law_impact_notices"
    )
    op.drop_table("law_impact_notices")
