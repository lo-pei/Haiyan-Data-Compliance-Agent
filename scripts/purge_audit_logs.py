"""按保留期清理审计日志。

用法：
    python scripts/purge_audit_logs.py            # 保留天数取 IDCA_AUDIT_RETENTION_DAYS（默认 180）
    python scripts/purge_audit_logs.py --days 30  # 覆盖保留天数
    python scripts/purge_audit_logs.py --dry-run  # 只统计命中条数，不删除
"""

import argparse
import asyncio
import sys

from idca.platform.audit import purge_audit_logs
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(days: int | None, dry_run: bool) -> None:
    retention = get_settings().audit_retention_days if days is None else days
    if retention <= 0:
        print("保留天数为 0，跳过清理。")
        return
    await require_schema()
    async with get_session_factory()() as session:
        affected = await purge_audit_logs(
            session, retention_days=retention, dry_run=dry_run
        )
    action = "命中" if dry_run else "删除"
    print(f"保留 {retention} 天：{action} {affected} 条审计流水。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="按保留期清理审计日志")
    parser.add_argument(
        "--days", type=int, default=None, help="保留天数，覆盖 IDCA_AUDIT_RETENTION_DAYS"
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run))
    except SchemaNotReadyError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
