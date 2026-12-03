"""重试失败的通知投递：按到期时间逐条重发，结果写回记录。

用法：
    python scripts/retry_alert_deliveries.py             # 重投到期失败记录（默认最多 50 条）
    python scripts/retry_alert_deliveries.py --limit 10  # 限制本次条数
    python scripts/retry_alert_deliveries.py --dry-run   # 只统计到期条数，不发送
"""

import argparse
import asyncio
import sys

from idca.platform.alert_delivery import retry_due
from idca.platform.audit import AuditContext, record_audit
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(limit: int, dry_run: bool) -> None:
    await require_schema()
    async with get_session_factory()() as session:
        report = await retry_due(session, limit=limit, dry_run=dry_run)
        if not dry_run and report["attempted"]:
            await record_audit(
                session,
                event="alert_delivery_retried",
                context=AuditContext(trace_id="retry-alert-deliveries"),
                actor_email="ops-script",
                detail=report,
            )
    prefix = "预演" if dry_run else "完成"
    print(
        f"通知重投{prefix}：到期 {report['due']} 条，尝试 {report['attempted']} 条，"
        f"成功 {report['succeeded']} 条，失败 {report['failed']} 条。"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="重试失败的通知投递")
    parser.add_argument("--limit", type=int, default=50, help="本次最多重投的条数")
    parser.add_argument("--dry-run", action="store_true", help="只统计不发送")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.limit, args.dry_run))
    except SchemaNotReadyError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
