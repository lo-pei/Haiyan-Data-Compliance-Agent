"""按保留期清理数据源同步历史。

用法：
    python scripts/purge_sync_history.py            # 保留天数取配置（默认 90）
    python scripts/purge_sync_history.py --days 30  # 覆盖保留天数
    python scripts/purge_sync_history.py --dry-run  # 只统计命中条数，不删除

只删 `data_source_syncs` 中的历史明细；数据源、资产、字段与现网告警计数不受影响。
"""

import argparse
import asyncio
import sys

from idca.domains.assets.retention import purge_sync_history
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(days: int | None, dry_run: bool) -> None:
    retention = (
        get_settings().asset_sync_history_retention_days if days is None else days
    )
    if retention <= 0:
        print("保留天数为 0，跳过清理。")
        return
    await require_schema()
    async with get_session_factory()() as session:
        affected = await purge_sync_history(
            session, retention_days=retention, dry_run=dry_run
        )
    action = "命中" if dry_run else "删除"
    print(f"保留 {retention} 天：{action} {affected} 条同步历史。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="按保留期清理数据源同步历史")
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="保留天数，覆盖 IDCA_ASSET_SYNC_HISTORY_RETENTION_DAYS",
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run))
    except SchemaNotReadyError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
