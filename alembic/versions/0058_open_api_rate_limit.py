"""开放接口按 Key 限流：QPS 与每日配额

Revision ID: 0058_open_api_rate_limit
Revises: 0057_report_word_layout
Create Date: 2026-12-05
"""

import sqlalchemy as sa

from alembic import op

revision = "0058_open_api_rate_limit"
down_revision = "0057_report_word_layout"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Key 级限流覆盖：NULL 用全局配置，0 表示该 Key 关闭该类限制
    op.add_column(
        "api_keys", sa.Column("rate_limit_qps", sa.Integer(), nullable=True)
    )
    op.add_column("api_keys", sa.Column("daily_quota", sa.Integer(), nullable=True))
    # 每日调用计数：按 (key_id, UTC 日期) 一行，跨副本共享
    op.create_table(
        "api_key_usage",
        sa.Column("key_id", sa.String(length=36), primary_key=True),
        sa.Column("day", sa.String(length=10), primary_key=True),
        sa.Column("count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_api_key_usage_day", "api_key_usage", ["day"])


def downgrade() -> None:
    op.drop_index("ix_api_key_usage_day", table_name="api_key_usage")
    op.drop_table("api_key_usage")
    op.drop_column("api_keys", "daily_quota")
    op.drop_column("api_keys", "rate_limit_qps")