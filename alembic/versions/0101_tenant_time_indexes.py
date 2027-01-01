"""租户时间序复合索引：documents / reviews

Revision ID: 0101_tenant_time_indexes
Revises: 0100_index_hygiene
Create Date: 2026-12-31

审核 low #81 的处置：documents 与 reviews 的列表查询都是
`WHERE tenant_id = ? ORDER BY created_at DESC LIMIT ? OFFSET ?`，
但原表（0001_initial / 0004_reviews）只建了单列 `tenant_id` 索引，
排序与分页仍需额外排序。改为 `(tenant_id, created_at)` 复合索引：
等值列在最左、排序列紧随，既服务过滤也服务排序，同时按最左前缀规则
替代原来的单列 `tenant_id` 索引（故一并删除，避免重复维护）。
"""

from alembic import op

revision = "0101_tenant_time_indexes"
down_revision = "0100_index_hygiene"
branch_labels = None
depends_on = None

COMPOSITE_INDEXES = (
    ("ix_documents_tenant_created", "documents", ["tenant_id", "created_at"]),
    ("ix_reviews_tenant_created", "reviews", ["tenant_id", "created_at"]),
)
SINGLE_INDEXES = (
    ("ix_documents_tenant_id", "documents", ["tenant_id"]),
    ("ix_reviews_tenant_id", "reviews", ["tenant_id"]),
)


def upgrade() -> None:
    for name, table, columns in COMPOSITE_INDEXES:
        op.create_index(name, table, columns)
    for name, table, _columns in SINGLE_INDEXES:
        op.drop_index(name, table_name=table)


def downgrade() -> None:
    for name, table, columns in reversed(SINGLE_INDEXES):
        op.create_index(name, table, columns)
    for name, table, _columns in reversed(COMPOSITE_INDEXES):
        op.drop_index(name, table_name=table)
