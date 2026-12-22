"""assistant tenant mcp servers

Revision ID: 0081_assistant_mcp_servers
Revises: 0080_assistant_usage_daily
Create Date: 2026-12-22
"""

import sqlalchemy as sa

from alembic import op

revision = "0081_assistant_mcp_servers"
down_revision = "0080_assistant_usage_daily"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_mcp_servers",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("connector", sa.String(length=24), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("url", sa.String(length=500), nullable=False),
        sa.Column("token_encrypted", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "permission", sa.String(length=50), nullable=False, server_default="law:read"
        ),
        sa.Column(
            "read_only", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("allowed_tools", sa.JSON(), nullable=False),
        sa.Column(
            "allow_private_networks",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "timeout_seconds", sa.Float(), nullable=False, server_default="15.0"
        ),
        sa.Column("created_by", sa.String(length=36), nullable=False, server_default=""),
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
            "connector",
            name="uq_assistant_mcp_servers_tenant_connector",
        ),
    )
    op.create_index(
        "ix_assistant_mcp_servers_tenant_id", "assistant_mcp_servers", ["tenant_id"]
    )


def downgrade() -> None:
    op.drop_index(
        "ix_assistant_mcp_servers_tenant_id", table_name="assistant_mcp_servers"
    )
    op.drop_table("assistant_mcp_servers")
