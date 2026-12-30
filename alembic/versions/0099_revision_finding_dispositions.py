"""修订稿复查逐项人工处置表

Revision ID: 0099_revision_finding_dispositions
Revises: 0098_knowledge_qa_records
Create Date: 2026-12-30
"""

import sqlalchemy as sa

from alembic import op

revision = "0099_revision_finding_dispositions"
down_revision = "0098_knowledge_qa_records"
branch_labels = None
depends_on = None

UNIQUE_CHECK_FINDING = "uq_revision_finding_dispositions_check_finding"
INDEXES = (
    ("ix_revision_finding_dispositions_tenant_id", ["tenant_id"]),
    (
        "ix_revision_finding_dispositions_revision_check_id",
        ["revision_check_id"],
    ),
    (
        "ix_revision_finding_dispositions_tenant_check",
        ["tenant_id", "revision_check_id"],
    ),
)


def upgrade() -> None:
    # SQLite / PostgreSQL 均支持；finding_id 不设外键，由服务校验属于原审查
    op.create_table(
        "revision_finding_dispositions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("revision_check_id", sa.String(length=36), nullable=False),
        sa.Column("finding_id", sa.String(length=36), nullable=False),
        sa.Column(
            "decision", sa.String(length=16), nullable=False, server_default=""
        ),
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "decided_by", sa.String(length=255), nullable=False, server_default=""
        ),
        sa.Column(
            "decided_at", sa.DateTime(timezone=True), nullable=False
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
            ["revision_check_id"], ["revision_checks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        # 同一条复查对同一个旧问题只保留一条处置，重复保存走更新
        sa.UniqueConstraint(
            "revision_check_id", "finding_id", name=UNIQUE_CHECK_FINDING
        ),
    )
    for name, columns in INDEXES:
        op.create_index(name, "revision_finding_dispositions", columns)


def downgrade() -> None:
    for name, _columns in reversed(INDEXES):
        op.drop_index(name, table_name="revision_finding_dispositions")
    op.drop_table("revision_finding_dispositions")
