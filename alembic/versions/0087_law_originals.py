"""law originals

Revision ID: 0087_law_originals
Revises: 0086_assistant_custom_models
Create Date: 2026-12-24
"""

import sqlalchemy as sa

from alembic import op

revision = "0087_law_originals"
down_revision = "0086_assistant_custom_models"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "law_originals",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("base_title", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("file_name", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("ext", sa.String(length=12), nullable=False, server_default=".docx"),
        sa.Column("mime", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("sha256", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("doc_date", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("note_id", sa.String(length=300), nullable=True),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_law_originals_tenant_id", "law_originals", ["tenant_id"])
    op.create_index("ix_law_originals_user_id", "law_originals", ["user_id"])
    op.create_index(
        "ix_law_originals_owner_note",
        "law_originals",
        ["tenant_id", "user_id", "note_id"],
    )
    op.create_index(
        "ix_law_originals_owner_base_title",
        "law_originals",
        ["tenant_id", "user_id", "base_title"],
    )


def downgrade() -> None:
    op.drop_index("ix_law_originals_owner_base_title", table_name="law_originals")
    op.drop_index("ix_law_originals_owner_note", table_name="law_originals")
    op.drop_index("ix_law_originals_user_id", table_name="law_originals")
    op.drop_index("ix_law_originals_tenant_id", table_name="law_originals")
    op.drop_table("law_originals")
