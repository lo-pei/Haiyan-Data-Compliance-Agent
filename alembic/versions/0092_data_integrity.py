"""数据完整性：回填审查文档名、segments 唯一约束、去掉 review_jobs 租户默认

Revision ID: 0092_data_integrity
Revises: 0091_ui_background
Create Date: 2026-12-27
"""

import sqlalchemy as sa

from alembic import context as alembic_context
from alembic import op

revision = "0092_data_integrity"
down_revision = "0091_ui_background"
branch_labels = None
depends_on = None

SEGMENT_UNIQUE = "uq_segments_document_index"


def upgrade() -> None:
    bind = op.get_bind()

    # 0005 给 reviews 加的 document_filename 用的是 server_default=""，历史行一直是空串；
    # 从对应文档回填，避免审查列表 / 报告上的文档名为空（与模型的 python 默认值一致）。
    bind.execute(
        sa.text(
            """
            UPDATE reviews
               SET document_filename = COALESCE(
                   (SELECT documents.filename
                      FROM documents
                     WHERE documents.id = reviews.document_id),
                   ''
               )
             WHERE document_filename = ''
            """
        )
    )

    # segments 的 (document_id, index) 应唯一：证据回跳依赖该序号在文档内唯一。
    # 先查重复并给出可读清单，避免升级时直接抛数据库唯一冲突。
    # 用 Core 构造而不是裸 SQL：列名 index 是保留字，不同方言的引号规则不同。
    # 离线 --sql 模式没有数据连接，无法预检；此时直接输出 DDL，由执行脚本时的唯一约束报错兜底。
    if not alembic_context.is_offline_mode():
        segments = sa.table("segments", sa.column("document_id"), sa.column("index"))
        duplicates = bind.execute(
            sa.select(
                segments.c.document_id,
                segments.c["index"],
                sa.func.count().label("n"),
            )
            .group_by(segments.c.document_id, segments.c["index"])
            .having(sa.func.count() > 1)
            .limit(5)
        ).fetchall()
        if duplicates:
            detail = "；".join(f"{row[0]}#{row[1]}×{row[2]}" for row in duplicates)
            raise RuntimeError(
                f"segments 存在重复的 (document_id, index)：{detail}。"
                "请先清理重复条款后再执行迁移。"
            )
    with op.batch_alter_table("segments") as batch:
        batch.create_unique_constraint(SEGMENT_UNIQUE, ["document_id", "index"])

    # 0012 给 review_jobs.tenant_id 加了 server_default=""，会掩盖漏传租户的插入；
    # 模型本身没有默认值，这里去掉库级默认。
    with op.batch_alter_table("review_jobs") as batch:
        batch.alter_column(
            "tenant_id", existing_type=sa.String(length=36), server_default=None
        )


def downgrade() -> None:
    with op.batch_alter_table("review_jobs") as batch:
        batch.alter_column(
            "tenant_id", existing_type=sa.String(length=36), server_default=""
        )
    with op.batch_alter_table("segments") as batch:
        batch.drop_constraint(SEGMENT_UNIQUE, type_="unique")
