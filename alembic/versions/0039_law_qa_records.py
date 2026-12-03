"""法规问答记录表

Revision ID: 0039_law_qa_records
Revises: 0038_law_source_segments
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0039_law_qa_records"
down_revision = "0038_law_source_segments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "law_qa_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("law_code", sa.String(length=40), nullable=False, server_default=""),
        sa.Column(
            "status", sa.String(length=10), nullable=False, server_default="answered"
        ),
        sa.Column("refusal_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("conclusion", sa.Text(), nullable=False, server_default=""),
        sa.Column("result", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_by", sa.String(length=255), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_law_qa_records_tenant_id", "law_qa_records", ["tenant_id"])
    op.create_index(
        "ix_law_qa_records_tenant_created",
        "law_qa_records",
        ["tenant_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_law_qa_records_tenant_created", table_name="law_qa_records"
    )
    op.drop_index("ix_law_qa_records_tenant_id", table_name="law_qa_records")
    op.drop_table("law_qa_records")
