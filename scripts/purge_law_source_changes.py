"""清理超过留存期的法规来源变化历史（只删已确认记录）。

用法：
    python scripts/purge_law_source_changes.py            # 保留天数取配置（默认 180）
    python scripts/purge_law_source_changes.py --days 90  # 覆盖保留天数
    python scripts/purge_law_source_changes.py --dry-run  # 只统计命中条数，不删除

未确认的历史一律保留：它们是「监管条文变了但还没人看过」的待办证据。
"""

import argparse
import asyncio
import sys

from idca.domains.law.retention import purge_source_changes
from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(days: int | None, dry_run: bool) -> None:
    retention = (
        get_settings().law_source_change_retention_days if days is None else days
    )
    if retention <= 0:
        print("保留天数为 0，跳过清理。")
        return
    await require_schema()
    async with get_session_factory()() as session:
        deleted = await purge_source_changes(session, days=retention, dry_run=dry_run)
        if not dry_run and deleted:
            await record_audit(
                session,
                event="law_source_changes_purged",
                context=AuditContext(trace_id="purge-law-source-changes"),
                tenant_id=get_settings().default_tenant_id,
                actor_email="ops-script",
                detail={"days": retention, "deleted": deleted, "scope": "acknowledged"},
            )
    action = "命中" if dry_run else "删除"
    print(f"保留 {retention} 天：{action} {deleted} 条已确认的来源变化历史。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="清理超过留存期的法规来源变化历史")
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="保留天数，覆盖 IDCA_LAW_SOURCE_CHANGE_RETENTION_DAYS",
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run))
    except (SchemaNotReadyError, ValueError) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
