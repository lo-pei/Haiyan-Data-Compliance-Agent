"""重试失败的归档投递：只处理本地仍存在的文件，结果追加新记录。"""

import argparse
import asyncio
import sys
from pathlib import Path

from idca.domains.reviews.archive import ArchiveDeliveryError
from idca.domains.reviews.archive_retention import retry_failed_deliveries
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(limit: int, dry_run: bool, archive_dir: Path | None) -> None:
    root = archive_dir or Path(get_settings().review_archive_dir)
    await require_schema()
    async with get_session_factory()() as session:
        report = await retry_failed_deliveries(
            session, archive_dir=root, limit=limit, dry_run=dry_run
        )
    prefix = "预演" if dry_run else "完成"
    print(
        f"失败投递重试{prefix}：尝试 {report.attempted} 个，成功 {report.succeeded} 个，"
        f"失败 {report.failed} 个，本地文件缺失跳过 {report.skipped} 个。"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="重试失败的归档投递")
    parser.add_argument("--limit", type=int, default=50, help="本次最多重试的文件数")
    parser.add_argument("--dry-run", action="store_true", help="只统计不投递")
    parser.add_argument(
        "--archive-dir", type=Path, default=None, help="归档目录，默认取 IDCA_REVIEW_ARCHIVE_DIR"
    )
    args = parser.parse_args()
    try:
        asyncio.run(main(args.limit, args.dry_run, args.archive_dir))
    except (SchemaNotReadyError, ArchiveDeliveryError) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
