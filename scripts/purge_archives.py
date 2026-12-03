"""清理本地归档文件：按修改时间删除过期文件，默认长期保留。"""

import argparse
import asyncio
import sys
from pathlib import Path

from idca.domains.reviews.archive_retention import purge_archives
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(days: int | None, dry_run: bool, archive_dir: Path | None) -> None:
    settings = get_settings()
    retention = (
        settings.review_archive_retention_days if days is None else days
    )
    if retention <= 0:
        print("归档留存天数为 0，跳过清理。")
        return
    root = archive_dir or Path(settings.review_archive_dir)
    await require_schema()
    async with get_session_factory()() as session:
        report = await purge_archives(
            session, retention_days=retention, archive_dir=root, dry_run=dry_run
        )
    if dry_run:
        print(
            f"归档留存 {retention} 天：命中 {report.deleted_files} 个文件"
            f"（{report.deleted_bytes} 字节，dry-run 不删除）。"
        )
        return
    print(
        f"归档留存 {retention} 天：删除 {report.deleted_files} 个文件"
        f"（{report.deleted_bytes} 字节，{len(report.tenants)} 个租户）。"
    )
    for tenant_id, count in sorted(report.tenants.items()):
        print(f"  {tenant_id}: {count}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="清理过期本地归档文件")
    parser.add_argument(
        "--days", type=int, default=None, help="留存天数，覆盖 IDCA_REVIEW_ARCHIVE_RETENTION_DAYS"
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    parser.add_argument(
        "--archive-dir", type=Path, default=None, help="归档目录，默认取 IDCA_REVIEW_ARCHIVE_DIR"
    )
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run, args.archive_dir))
    except SchemaNotReadyError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
