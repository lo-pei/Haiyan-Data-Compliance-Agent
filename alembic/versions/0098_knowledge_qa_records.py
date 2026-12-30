"""本地知识库问答记录与引用快照表

Revision ID: 0098_knowledge_qa_records
Revises: 0097_law_impact_notices
Create Date: 2026-12-30
"""

import sqlalchemy as sa

from alembic import op

revision = "0098_knowledge_qa_records"
down_revision = "0097_law_impact_notices"
branch_labels = None
depends_on = None

INDEXES = (
    ("ix_knowledge_qa_records_tenant_id", ["tenant_id"]),
    ("ix_knowledge_qa_records_user_id", ["user_id"]),
    ("ix_knowledge_qa_records_base_id", ["base_id"]),
    (
        "ix_knowledge_qa_records_owner_created",
        ["tenant_id", "user_id", "created_at"],
    ),
    (
        "ix_knowledge_qa_records_owner_base_created",
        ["tenant_id", "user_id", "base_id", "created_at"],
    ),
)


def upgrade() -> None:
    # 不建外键：本地分知识库不是数据库记录，分知识库删除后历史仍需可读。
    op.create_table(
        "knowledge_qa_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("base_id", sa.String(length=36), nullable=False),
        sa.Column(
            "base_name", sa.String(length=120), nullable=False, server_default=""
        ),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "status", sa.String(length=20), nullable=False, server_default="answered"
        ),
        sa.Column("engine", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("model", sa.String(length=120), nullable=False, server_default=""),
        sa.Column(
            "prompt_version", sa.String(length=40), nullable=False, server_default=""
        ),
        sa.Column(
            "degraded_reason", sa.Text(), nullable=False, server_default=""
        ),
        sa.Column("top_k", sa.Integer(), nullable=False, server_default="5"),
        sa.Column(
            "retrieved_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "citations", sa.JSON(), nullable=False, server_default="[]"
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    for name, columns in INDEXES:
        op.create_index(name, "knowledge_qa_records", columns)


def downgrade() -> None:
    for name, _columns in reversed(INDEXES):
        op.drop_index(name, table_name="knowledge_qa_records")
    op.drop_table("knowledge_qa_records")
