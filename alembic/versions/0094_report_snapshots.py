"""审查报告冻结快照表：不可变字节 + 按审查递增的版本

Revision ID: 0094_report_snapshots
Revises: 0093_review_citation_snapshot
Create Date: 2026-12-30
"""

import sqlalchemy as sa

from alembic import op

revision = "0094_report_snapshots"
down_revision = "0093_review_citation_snapshot"
branch_labels = None
depends_on = None

UNIQUE_VERSION = "uq_report_snapshots_tenant_review_version"


def upgrade() -> None:
    op.create_table(
        "report_snapshots",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("review_id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("format", sa.String(length=8), nullable=False),
        sa.Column("template", sa.String(length=16), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("media_type", sa.String(length=128), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_by", sa.String(length=255), nullable=False, server_default=""
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["review_id"], ["reviews.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "review_id", "version", name=UNIQUE_VERSION
        ),
    )
    op.create_index(
        "ix_report_snapshots_tenant_id", "report_snapshots", ["tenant_id"]
    )
    op.create_index(
        "ix_report_snapshots_review_id", "report_snapshots", ["review_id"]
    )
    # 版本列表/计数按 (tenant, review, created_at) 扫描，与模型声明一致
    op.create_index(
        "ix_report_snapshots_tenant_review_created",
        "report_snapshots",
        ["tenant_id", "review_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_report_snapshots_tenant_review_created", table_name="report_snapshots"
    )
    op.drop_index("ix_report_snapshots_review_id", table_name="report_snapshots")
    op.drop_index("ix_report_snapshots_tenant_id", table_name="report_snapshots")
    op.drop_table("report_snapshots")
