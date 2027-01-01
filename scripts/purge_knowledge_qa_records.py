"""清理超过留存期的本地知识库问答记录。

用法：
    python scripts/purge_knowledge_qa_records.py            # 保留 180 天
    python scripts/purge_knowledge_qa_records.py --days 90  # 覆盖保留天数
    python scripts/purge_knowledge_qa_records.py --dry-run  # 只统计命中条数，不删除

按 created_at 删除（问题、回答与引用快照一并硬删除，不可恢复）；删除后按租户写
审计 `knowledge_qa_records_purged`（detail 只记保留天数与删除条数，不含问答原文）。
"""

import argparse
import asyncio
import sys

from idca.domains.knowledge.qa_retention import PURGE_DEFAULT_DAYS, purge_qa_records
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(days: int, dry_run: bool) -> None:
    await require_schema()
    async with get_session_factory()() as session:
        report = await purge_qa_records(session, days=days, dry_run=dry_run)
    if dry_run:
        print(
            f"本地知识库问答记录清理预演：保留 {days} 天，命中 {report.deleted} 条"
            "（dry-run 不删除）。"
        )
        return
    print(f"本地知识库问答记录清理完成：保留 {days} 天，删除 {report.deleted} 条。")
    for tenant_id, count in sorted(report.tenants.items()):
        print(f"  - 租户 {tenant_id}：删除 {count} 条")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="清理超过留存期的本地知识库问答记录")
    parser.add_argument(
        "--days",
        type=int,
        default=PURGE_DEFAULT_DAYS,
        help=f"保留天数，默认 {PURGE_DEFAULT_DAYS}",
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run))
    except (SchemaNotReadyError, ValueError) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
