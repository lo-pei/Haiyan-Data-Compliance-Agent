"""assistant custom models

Revision ID: 0086_assistant_custom_models
Revises: 0085_knowledge_local_hub
Create Date: 2026-12-23
"""

import sqlalchemy as sa

from alembic import op

revision = "0086_assistant_custom_models"
down_revision = "0085_knowledge_local_hub"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_custom_models",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("base_url", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("model", sa.String(length=160), nullable=False, server_default=""),
        sa.Column(
            "api_key_encrypted", sa.Text(), nullable=False, server_default=""
        ),
        sa.Column(
            "enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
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
        sa.UniqueConstraint(
            "tenant_id",
            "user_id",
            "name",
            name="uq_assistant_custom_models_owner_name",
        ),
    )
    op.create_index(
        "ix_assistant_custom_models_tenant_id",
        "assistant_custom_models",
        ["tenant_id"],
    )
    op.create_index(
        "ix_assistant_custom_models_user_id",
        "assistant_custom_models",
        ["user_id"],
    )
    op.create_index(
        "ix_assistant_custom_models_owner",
        "assistant_custom_models",
        ["tenant_id", "user_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_assistant_custom_models_owner", table_name="assistant_custom_models"
    )
    op.drop_index(
        "ix_assistant_custom_models_user_id", table_name="assistant_custom_models"
    )
    op.drop_index(
        "ix_assistant_custom_models_tenant_id", table_name="assistant_custom_models"
    )
    op.drop_table("assistant_custom_models")
