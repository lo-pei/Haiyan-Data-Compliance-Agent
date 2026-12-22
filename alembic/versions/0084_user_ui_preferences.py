"""user ui preferences

Revision ID: 0084_user_ui_preferences
Revises: 0083_knowledge_base
Create Date: 2026-12-22
"""

import sqlalchemy as sa

from alembic import op

revision = "0084_user_ui_preferences"
down_revision = "0083_knowledge_base"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_ui_preferences",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column(
            "theme_mode", sa.String(length=10), nullable=False, server_default="system"
        ),
        sa.Column(
            "theme_accent",
            sa.String(length=20),
            nullable=False,
            server_default="default",
        ),
        sa.Column(
            "font_size", sa.String(length=10), nullable=False, server_default="md"
        ),
        sa.Column(
            "link_open_mode",
            sa.String(length=10),
            nullable=False,
            server_default="same",
        ),
        sa.Column(
            "tool_content_guard",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_user_ui_preferences_tenant_id", "user_ui_preferences", ["tenant_id"]
    )
    op.create_index(
        "ix_user_ui_preferences_user_id", "user_ui_preferences", ["user_id"], unique=True
    )


def downgrade() -> None:
    op.drop_index("ix_user_ui_preferences_user_id", table_name="user_ui_preferences")
    op.drop_index("ix_user_ui_preferences_tenant_id", table_name="user_ui_preferences")
    op.drop_table("user_ui_preferences")
