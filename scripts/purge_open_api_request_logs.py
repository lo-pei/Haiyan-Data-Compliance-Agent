"""清理过期的开放接口请求级审计流水。

用法：
    python scripts/purge_open_api_request_logs.py            # 清理 30 天前的流水
    python scripts/purge_open_api_request_logs.py --days 7   # 自定义保留天数
    python scripts/purge_open_api_request_logs.py --dry-run  # 只统计，不删除
"""

import argparse
import asyncio
import sys

from idca.domains.open_api.request_log import purge_requests
from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(days: int, dry_run: bool) -> None:
    await require_schema()
    async with get_session_factory()() as session:
        deleted = await purge_requests(session, days=days, dry_run=dry_run)
        if not dry_run and deleted:
            await record_audit(
                session,
                event="open_api_request_logs_purged",
                context=AuditContext(trace_id="purge-open-api-request-logs"),
                tenant_id=get_settings().default_tenant_id,
                actor_email="ops-script",
                detail={"days": days, "deleted": deleted},
            )
    prefix = "预演" if dry_run else "完成"
    print(f"开放接口请求流水清理{prefix}：保留 {days} 天，删除 {deleted} 条。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="清理过期的开放接口请求级审计流水")
    parser.add_argument(
        "--days",
        type=int,
        default=get_settings().open_api_request_log_days,
        help="保留天数，默认取配置 open_api_request_log_days（30）",
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run))
    except (SchemaNotReadyError, ValueError) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)