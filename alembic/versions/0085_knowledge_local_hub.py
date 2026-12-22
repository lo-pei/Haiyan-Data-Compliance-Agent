"""knowledge local hub: local-first base registry with optional cloud replica

Revision ID: 0085_knowledge_local_hub
Revises: 0084_user_ui_preferences
Create Date: 2026-12-22
"""

import sqlalchemy as sa

from alembic import op

revision = "0085_knowledge_local_hub"
down_revision = "0084_user_ui_preferences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "knowledge_local_bases",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("description", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("dir_name", sa.String(length=120), nullable=False),
        sa.Column(
            "sync_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sync_error", sa.String(length=500), nullable=False, server_default=""),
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
            "tenant_id", "user_id", "name", name="uq_knowledge_local_bases_owner_name"
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "user_id",
            "dir_name",
            name="uq_knowledge_local_bases_owner_dir",
        ),
    )
    op.create_index(
        "ix_knowledge_local_bases_tenant_id", "knowledge_local_bases", ["tenant_id"]
    )
    op.create_index(
        "ix_knowledge_local_bases_user_id", "knowledge_local_bases", ["user_id"]
    )
    op.create_index(
        "ix_knowledge_local_bases_owner_updated",
        "knowledge_local_bases",
        ["tenant_id", "user_id", "updated_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_knowledge_local_bases_owner_updated", table_name="knowledge_local_bases"
    )
    op.drop_index("ix_knowledge_local_bases_user_id", table_name="knowledge_local_bases")
    op.drop_index(
        "ix_knowledge_local_bases_tenant_id", table_name="knowledge_local_bases"
    )
    op.drop_table("knowledge_local_bases")
