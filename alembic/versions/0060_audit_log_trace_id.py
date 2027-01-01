"""审计日志 trace_id 列与回填

Revision ID: 0060_audit_log_trace_id
Revises: 0059_open_api_request_logs
Create Date: 2026-12-05
"""

import sqlalchemy as sa

from alembic import context as alembic_context
from alembic import op

revision = "0060_audit_log_trace_id"
down_revision = "0059_open_api_request_logs"
branch_labels = None
depends_on = None

# 回填按 id 游标分批，避免一次把存量流水全部读进内存
_BACKFILL_BATCH = 500


def _backfill_trace_ids() -> None:
    """把既有行 detail.trace_id 提升到列上。

    历史行只把 trace_id 放在 detail JSON 里，检索不到；这里逐批读出并更新。
    读不出的行（detail 非对象、无该键或为空）保持默认空串。
    """
    bind = op.get_bind()
    audit_logs = sa.table(
        "audit_logs",
        sa.column("id", sa.String),
        sa.column("trace_id", sa.String),
        sa.column("detail", sa.JSON),
    )
    update_stmt = (
        sa.update(audit_logs)
        .where(audit_logs.c.id == sa.bindparam("row_id"))
        .values(trace_id=sa.bindparam("tid"))
    )
    last_id = ""
    while True:
        rows = bind.execute(
            sa.select(audit_logs.c.id, audit_logs.c.detail)
            .where(audit_logs.c.trace_id == "", audit_logs.c.id > last_id)
            .order_by(audit_logs.c.id)
            .limit(_BACKFILL_BATCH)
        ).fetchall()
        if not rows:
            break
        updates = []
        for row_id, detail in rows:
            last_id = row_id
            if not isinstance(detail, dict):
                continue
            value = str(detail.get("trace_id") or "")
            if value:
                updates.append({"row_id": row_id, "tid": value[:36]})
        if updates:
            bind.execute(update_stmt, updates)


def upgrade() -> None:
    with op.batch_alter_table("audit_logs") as batch:
        batch.add_column(
            sa.Column(
                "trace_id",
                sa.String(length=36),
                nullable=False,
                server_default="",
            )
        )
    # 按追踪 ID 精确检索是排障主路径（响应头 X-Trace-Id → 审计流水）
    op.create_index("ix_audit_logs_trace_id", "audit_logs", ["trace_id"])
    if alembic_context.is_offline_mode():
        # 离线 --sql 模式没有数据库连接，无法逐批读取 detail 回填；
        # 输出提示，由运维在应用迁移后按需执行 scripts 侧的回填或忽略（缺失仅影响历史行检索）
        op.execute(
            "-- audit_logs.trace_id 回填跳过：离线 SQL 模式无数据连接，"
            "请在应用迁移后按需回填 detail.trace_id"
        )
        return
    _backfill_trace_ids()


def downgrade() -> None:
    op.drop_index("ix_audit_logs_trace_id", table_name="audit_logs")
    with op.batch_alter_table("audit_logs") as batch:
        batch.drop_column("trace_id")