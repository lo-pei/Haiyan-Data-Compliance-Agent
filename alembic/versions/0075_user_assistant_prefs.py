"""user assistant prefs

Revision ID: 0075_user_assistant_prefs
Revises: 0074_remediation_reopen_pending_unique
Create Date: 2026-12-21
"""

import sqlalchemy as sa

from alembic import op

revision = "0075_user_assistant_prefs"
down_revision = "0074_remediation_reopen_pending_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_assistant_prefs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("persona_prompt", sa.Text(), nullable=False, server_default=""),
        sa.Column("personality", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("behavior_style", sa.String(length=200), nullable=False, server_default=""),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_user_assistant_prefs_tenant_id",
        "user_assistant_prefs",
        ["tenant_id"],
    )
    op.create_index(
        "ix_user_assistant_prefs_user_id",
        "user_assistant_prefs",
        ["user_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_user_assistant_prefs_user_id", table_name="user_assistant_prefs")
    op.drop_index("ix_user_assistant_prefs_tenant_id", table_name="user_assistant_prefs")
    op.drop_table("user_assistant_prefs")