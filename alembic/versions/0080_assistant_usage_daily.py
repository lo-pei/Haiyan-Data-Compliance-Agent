"""assistant usage daily ledger

Revision ID: 0080_assistant_usage_daily
Revises: 0079_assistant_context_compression
Create Date: 2026-12-22
"""

import sqlalchemy as sa

from alembic import op

revision = "0080_assistant_usage_daily"
down_revision = "0079_assistant_context_compression"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_usage_daily",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("day", sa.String(length=10), nullable=False),
        sa.Column("runs", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tool_calls", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("compressions", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "user_id", "day", name="uq_assistant_usage_daily_user_day"
        ),
    )
    op.create_index(
        "ix_assistant_usage_daily_tenant_id", "assistant_usage_daily", ["tenant_id"]
    )
    op.create_index(
        "ix_assistant_usage_daily_user_id", "assistant_usage_daily", ["user_id"]
    )


def downgrade() -> None:
    op.drop_index(
        "ix_assistant_usage_daily_user_id", table_name="assistant_usage_daily"
    )
    op.drop_index(
        "ix_assistant_usage_daily_tenant_id", table_name="assistant_usage_daily"
    )
    op.drop_table("assistant_usage_daily")
