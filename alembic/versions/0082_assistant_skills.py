"""assistant user skills

Revision ID: 0082_assistant_skills
Revises: 0081_assistant_mcp_servers
Create Date: 2026-12-22
"""

import sqlalchemy as sa

from alembic import op

revision = "0082_assistant_skills"
down_revision = "0081_assistant_mcp_servers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_skills",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False, server_default=""),
        sa.Column(
            "description", sa.String(length=500), nullable=False, server_default=""
        ),
        sa.Column("prompt", sa.Text(), nullable=False, server_default=""),
        sa.Column("triggers", sa.JSON(), nullable=False),
        sa.Column("builtin", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("cloud", sa.Boolean(), nullable=False, server_default=sa.true()),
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
        sa.UniqueConstraint(
            "user_id", "key", name="uq_assistant_skills_user_key"
        ),
    )
    op.create_index(
        "ix_assistant_skills_tenant_id", "assistant_skills", ["tenant_id"]
    )
    op.create_index("ix_assistant_skills_user_id", "assistant_skills", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_assistant_skills_user_id", table_name="assistant_skills")
    op.drop_index("ix_assistant_skills_tenant_id", table_name="assistant_skills")
    op.drop_table("assistant_skills")
