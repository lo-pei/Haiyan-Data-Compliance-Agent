"""清理过期的开放接口 Key 每日用量记录（api_key_usage）。

用法：
    python scripts/purge_api_key_usage.py            # 清理保留期外的用量行
    python scripts/purge_api_key_usage.py --days 30  # 自定义保留天数
    python scripts/purge_api_key_usage.py --dry-run  # 只统计，不删除
"""

import argparse
import asyncio
import sys

from idca.domains.open_api.ratelimit import purge_usage
from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(days: int, dry_run: bool) -> None:
    await require_schema()
    async with get_session_factory()() as session:
        deleted = await purge_usage(session, days=days, dry_run=dry_run)
        if not dry_run and deleted:
            await record_audit(
                session,
                event="api_key_usage_purged",
                context=AuditContext(trace_id="purge-api-key-usage"),
                tenant_id=get_settings().default_tenant_id,
                actor_email="ops-script",
                detail={"days": days, "deleted": deleted},
            )
    prefix = "预演" if dry_run else "完成"
    print(f"API Key 每日用量清理{prefix}：保留 {days} 天，删除 {deleted} 条。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="清理过期的开放接口 Key 每日用量记录")
    parser.add_argument(
        "--days",
        type=int,
        default=get_settings().open_api_usage_retention_days,
        help="保留天数，默认取配置 open_api_usage_retention_days（90），0 表示长期保留",
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run))
    except (SchemaNotReadyError, ValueError) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)