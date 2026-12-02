"""按保留期清理已结束的审查任务行。

用法：
    python scripts/purge_review_jobs.py            # 保留天数取 IDCA_REVIEW_JOB_RETENTION_DAYS
    python scripts/purge_review_jobs.py --days 7   # 覆盖保留天数
    python scripts/purge_review_jobs.py --dry-run  # 只统计命中条数，不删除

只删 done/failed 且有结束时间的任务行；queued/running 与审查记录本身不受影响。
"""

import argparse
import asyncio
import sys

from idca.domains.reviews.worker import purge_finished_jobs
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(days: int | None, dry_run: bool) -> None:
    retention = get_settings().review_job_retention_days if days is None else days
    if retention <= 0:
        print("保留天数为 0，跳过清理。")
        return
    await require_schema()
    async with get_session_factory()() as session:
        affected = await purge_finished_jobs(
            session, retention_days=retention, dry_run=dry_run
        )
    action = "命中" if dry_run else "删除"
    print(f"保留 {retention} 天：{action} {affected} 条审查任务。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="按保留期清理已结束的审查任务")
    parser.add_argument(
        "--days", type=int, default=None, help="保留天数，覆盖 IDCA_REVIEW_JOB_RETENTION_DAYS"
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run))
    except SchemaNotReadyError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
