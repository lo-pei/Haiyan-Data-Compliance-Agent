"""清理过期的归档投递记录（archive_deliveries）。"""

import argparse
import asyncio
import sys

from idca.domains.reviews.archive_retention import purge_delivery_records
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(days: int | None, dry_run: bool) -> None:
    settings = get_settings()
    retention = (
        settings.archive_delivery_retention_days if days is None else days
    )
    if retention <= 0:
        print("投递记录留存天数为 0，跳过清理。")
        return
    await require_schema()
    async with get_session_factory()() as session:
        count = await purge_delivery_records(
            session, retention_days=retention, dry_run=dry_run
        )
    action = "命中" if dry_run else "删除"
    print(f"投递记录留存 {retention} 天：{action} {count} 条。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="清理过期归档投递记录")
    parser.add_argument(
        "--days", type=int, default=None, help="留存天数，覆盖 IDCA_ARCHIVE_DELIVERY_RETENTION_DAYS"
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run))
    except SchemaNotReadyError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
