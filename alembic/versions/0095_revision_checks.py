"""修订稿复查关联表：整改任务 × 原审查 × 修订稿的新审查

Revision ID: 0095_revision_checks
Revises: 0094_report_snapshots
Create Date: 2026-12-30
"""

import sqlalchemy as sa

from alembic import op

revision = "0095_revision_checks"
down_revision = "0094_report_snapshots"
branch_labels = None
depends_on = None

UNIQUE_TASK_NEW_REVIEW = "uq_revision_checks_tenant_task_new_review"


def upgrade() -> None:
    op.create_table(
        "revision_checks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tenant_id", sa.String(length=36), nullable=False),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("original_review_id", sa.String(length=36), nullable=False),
        sa.Column("new_review_id", sa.String(length=36), nullable=False),
        sa.Column(
            "created_by", sa.String(length=255), nullable=False, server_default=""
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["remediation_tasks.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["original_review_id"], ["reviews.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["new_review_id"], ["reviews.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        # 同一任务对同一份修订稿审查只保留一条关联，重复提交不产生重复行
        sa.UniqueConstraint(
            "tenant_id",
            "task_id",
            "new_review_id",
            name=UNIQUE_TASK_NEW_REVIEW,
        ),
    )
    op.create_index(
        "ix_revision_checks_tenant_id", "revision_checks", ["tenant_id"]
    )
    op.create_index(
        "ix_revision_checks_task_id", "revision_checks", ["task_id"]
    )
    op.create_index(
        "ix_revision_checks_original_review_id",
        "revision_checks",
        ["original_review_id"],
    )
    op.create_index(
        "ix_revision_checks_new_review_id", "revision_checks", ["new_review_id"]
    )
    # 任务复查记录列表按 (tenant, task, created_at) 过滤/倒序，与模型声明一致
    op.create_index(
        "ix_revision_checks_tenant_task_created",
        "revision_checks",
        ["tenant_id", "task_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_revision_checks_tenant_task_created", table_name="revision_checks"
    )
    op.drop_index(
        "ix_revision_checks_new_review_id", table_name="revision_checks"
    )
    op.drop_index(
        "ix_revision_checks_original_review_id", table_name="revision_checks"
    )
    op.drop_index("ix_revision_checks_task_id", table_name="revision_checks")
    op.drop_index("ix_revision_checks_tenant_id", table_name="revision_checks")
    op.drop_table("revision_checks")
