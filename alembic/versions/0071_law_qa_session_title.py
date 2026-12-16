"""law qa session title

Revision ID: 0071_law_qa_session_title
Revises: 0070_law_qa_session
Create Date: 2026-12-16
"""

import sqlalchemy as sa

from alembic import op

revision = "0071_law_qa_session_title"
down_revision = "0070_law_qa_session"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "law_qa_session_titles",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=60), nullable=False),
        sa.Column(
            "updated_by", sa.String(length=120), nullable=False, server_default=""
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "session_id",
            name="uq_law_qa_session_titles_tenant_session",
        ),
    )
    op.create_index(
        "ix_law_qa_session_titles_tenant_id",
        "law_qa_session_titles",
        ["tenant_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_law_qa_session_titles_tenant_id", table_name="law_qa_session_titles"
    )
    op.drop_table("law_qa_session_titles")