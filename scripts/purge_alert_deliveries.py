"""清理过期的已送达投递记录，失败记录保留待处理。

用法：
    python scripts/purge_alert_deliveries.py             # 清理 90 天前的已送达记录
    python scripts/purge_alert_deliveries.py --days 30   # 自定义保留天数
    python scripts/purge_alert_deliveries.py --dry-run   # 只统计，不删除
"""

import argparse
import asyncio
import sys

from idca.platform.alert_delivery import purge_sent
from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(days: int, dry_run: bool) -> None:
    await require_schema()
    async with get_session_factory()() as session:
        deleted = await purge_sent(session, days=days, dry_run=dry_run)
        if not dry_run and deleted:
            await record_audit(
                session,
                event="alert_delivery_purged",
                context=AuditContext(trace_id="purge-alert-deliveries"),
                tenant_id=get_settings().default_tenant_id,
                actor_email="ops-script",
                detail={"days": days, "deleted": deleted, "status": "sent"},
            )
    prefix = "预演" if dry_run else "完成"
    print(f"投递记录清理{prefix}：保留 {days} 天，删除已送达记录 {deleted} 条。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="清理过期的已送达投递记录")
    parser.add_argument("--days", type=int, default=90, help="保留天数，默认 90")
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run))
    except (SchemaNotReadyError, ValueError) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
