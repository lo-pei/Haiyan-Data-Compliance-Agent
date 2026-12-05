"""开放接口请求级审计流水

Revision ID: 0059_open_api_request_logs
Revises: 0058_open_api_rate_limit
Create Date: 2026-12-05
"""

import sqlalchemy as sa

from alembic import op

revision = "0059_open_api_request_logs"
down_revision = "0058_open_api_rate_limit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 每个 /open/v1 请求一行：旁路写入，401 请求 key_id / tenant_id 为空
    op.create_table(
        "open_api_request_logs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("key_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column("method", sa.String(length=10), nullable=False),
        sa.Column("path", sa.String(length=255), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ip", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("user_agent", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("trace_id", sa.String(length=36), nullable=False, server_default=""),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    # 租户 / Key 维度的检索，与留存清理按 created_at 的扫描各用其索引
    op.create_index(
        "ix_open_api_request_logs_tenant_created",
        "open_api_request_logs",
        ["tenant_id", "created_at"],
    )
    op.create_index(
        "ix_open_api_request_logs_key_created",
        "open_api_request_logs",
        ["key_id", "created_at"],
    )
    op.create_index(
        "ix_open_api_request_logs_created_at",
        "open_api_request_logs",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_open_api_request_logs_created_at", table_name="open_api_request_logs"
    )
    op.drop_index(
        "ix_open_api_request_logs_key_created", table_name="open_api_request_logs"
    )
    op.drop_index(
        "ix_open_api_request_logs_tenant_created", table_name="open_api_request_logs"
    )
    op.drop_table("open_api_request_logs")