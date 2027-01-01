"""索引卫生：吊销令牌过期索引、任务状态复合索引、冗余单列索引清理、角色级联索引

Revision ID: 0100_index_hygiene
Revises: 0099_revision_finding_dispositions
Create Date: 2026-12-31

审核 low #82/#84/#85/#86 的处置：
- revoked_tokens 的清理路径（DELETE ... WHERE expires_at < now）缺索引 → 新建 ix_revoked_tokens_expires_at
- review_jobs 的领取条件为 status + next_run_at、排序为 enqueued_at，单列 status 区分度太低
  → 删除 ix_review_jobs_status，改复合索引 ix_review_jobs_status_next_run_enqueued
- data_assets.source_id / data_fields.asset_id 是唯一约束 (source_id, name) / (asset_id, name)
  的最左前缀，单列索引冗余 → 删除
- user_roles 主键 (user_id, role_id) 只覆盖 user_id 前缀，删除角色时的 ON DELETE CASCADE 需按 role_id 定位
  → 新建 ix_user_roles_role_id
"""

from alembic import op

revision = "0100_index_hygiene"
down_revision = "0099_revision_finding_dispositions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_revoked_tokens_expires_at", "revoked_tokens", ["expires_at"])

    op.drop_index("ix_review_jobs_status", table_name="review_jobs")
    op.create_index(
        "ix_review_jobs_status_next_run_enqueued",
        "review_jobs",
        ["status", "next_run_at", "enqueued_at"],
    )

    op.drop_index("ix_data_assets_source_id", table_name="data_assets")
    op.drop_index("ix_data_fields_asset_id", table_name="data_fields")

    op.create_index("ix_user_roles_role_id", "user_roles", ["role_id"])


def downgrade() -> None:
    op.drop_index("ix_user_roles_role_id", table_name="user_roles")

    op.create_index("ix_data_fields_asset_id", "data_fields", ["asset_id"])
    op.create_index("ix_data_assets_source_id", "data_assets", ["source_id"])

    op.drop_index("ix_review_jobs_status_next_run_enqueued", table_name="review_jobs")
    op.create_index("ix_review_jobs_status", "review_jobs", ["status"])

    op.drop_index("ix_revoked_tokens_expires_at", table_name="revoked_tokens")
