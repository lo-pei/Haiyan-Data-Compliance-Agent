"""account profile quota

Revision ID: 0076_account_profile_quota
Revises: 0075_user_assistant_prefs
Create Date: 2026-12-21
"""

import sqlalchemy as sa

from alembic import op

revision = "0076_account_profile_quota"
down_revision = "0075_user_assistant_prefs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(
            sa.Column("avatar", sa.Text(), nullable=False, server_default="")
        )
        batch.add_column(
            sa.Column("phone", sa.String(length=30), nullable=False, server_default="")
        )
        batch.add_column(
            sa.Column("wechat", sa.String(length=60), nullable=False, server_default="")
        )
    op.create_table(
        "prompt_optimize_usage",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("day", sa.String(length=10), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("user_id", "day", name="uq_prompt_optimize_usage_user_day"),
    )
    op.create_index(
        "ix_prompt_optimize_usage_tenant_id",
        "prompt_optimize_usage",
        ["tenant_id"],
    )
    op.create_index(
        "ix_prompt_optimize_usage_user_id",
        "prompt_optimize_usage",
        ["user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_prompt_optimize_usage_user_id", table_name="prompt_optimize_usage"
    )
    op.drop_index(
        "ix_prompt_optimize_usage_tenant_id", table_name="prompt_optimize_usage"
    )
    op.drop_table("prompt_optimize_usage")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("wechat")
        batch.drop_column("phone")
        batch.drop_column("avatar")