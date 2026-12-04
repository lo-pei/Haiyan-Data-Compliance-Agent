"""开放接口 API Key 表

Revision ID: 0045_api_keys
Revises: 0044_law_qa_prompt_version
Create Date: 2026-12-04
"""

import sqlalchemy as sa

from alembic import op

revision = "0045_api_keys"
down_revision = "0044_law_qa_prompt_version"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "api_keys",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("name", sa.String(length=100), nullable=False, server_default=""),
        sa.Column("key_prefix", sa.String(length=20), nullable=False, server_default=""),
        # 只落 SHA-256 哈希；明文由服务端生成后仅随创建响应返回一次
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("permissions", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("created_by", sa.String(length=36), nullable=False, server_default=""),
        sa.Column(
            "created_by_email", sa.String(length=255), nullable=False, server_default=""
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_hash", name="uq_api_keys_key_hash"),
    )
    op.create_index("ix_api_keys_tenant_id", "api_keys", ["tenant_id"])
    op.create_index(
        "ix_api_keys_tenant_created", "api_keys", ["tenant_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_api_keys_tenant_created", table_name="api_keys")
    op.drop_index("ix_api_keys_tenant_id", table_name="api_keys")
    op.drop_table("api_keys")