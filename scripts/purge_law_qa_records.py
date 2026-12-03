"""清理超过留存期的法规问答记录。

用法：
    python scripts/purge_law_qa_records.py             # 清理 180 天前的问答记录
    python scripts/purge_law_qa_records.py --days 90   # 自定义保留天数
    python scripts/purge_law_qa_records.py --dry-run   # 只统计，不删除
"""

import argparse
import asyncio
import sys

from idca.domains.law.qa_history import PURGE_DEFAULT_DAYS, purge_records
from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(days: int, dry_run: bool) -> None:
    await require_schema()
    async with get_session_factory()() as session:
        deleted = await purge_records(session, days=days, dry_run=dry_run)
        if not dry_run and deleted:
            await record_audit(
                session,
                event="law_qa_records_purged",
                context=AuditContext(trace_id="purge-law-qa-records"),
                tenant_id=get_settings().default_tenant_id,
                actor_email="ops-script",
                detail={"days": days, "deleted": deleted},
            )
    prefix = "预演" if dry_run else "完成"
    print(f"法规问答记录清理{prefix}：保留 {days} 天，删除 {deleted} 条。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="清理超过留存期的法规问答记录")
    parser.add_argument(
        "--days", type=int, default=PURGE_DEFAULT_DAYS, help=f"保留天数，默认 {PURGE_DEFAULT_DAYS}"
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run))
    except (SchemaNotReadyError, ValueError) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
