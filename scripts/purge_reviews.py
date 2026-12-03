"""按保留期清理已结束的审查记录，删除前先按租户归档。

用法：
    python scripts/purge_reviews.py                 # 保留天数取 IDCA_REVIEW_RETENTION_DAYS
    python scripts/purge_reviews.py --days 365      # 覆盖保留天数
    python scripts/purge_reviews.py --dry-run       # 只统计命中条数，不归档不删除
    python scripts/purge_reviews.py --archive-dir var/archives/reviews
    python scripts/purge_reviews.py --no-archive    # 显式跳过归档（不可恢复，慎用）

默认归档到 IDCA_REVIEW_ARCHIVE_DIR（默认 var/review-archives）：每个租户一份
gzip NDJSON，根目录写 `manifest-*.json`（条数、字节数、SHA-256 清单）。
加密支持密钥环/密钥文件/KMS 地址，投递支持 HTTP 网关或 S3 SigV4，逐文件写
`archive_deliveries` 记录；归档或投递失败则不删除任何记录。
删除按租户写审计 `reviews_purged`（操作者 ops-script）。
只删 completed/failed 的审查及其风险项、证据、复核历史、任务行；原始文档与进行中审查不受影响。
"""

import argparse
import asyncio
import sys
from pathlib import Path

from idca.domains.reviews.retention import purge_reviews
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(
    days: int | None, dry_run: bool, archive_dir: Path | None, no_archive: bool
) -> None:
    settings = get_settings()
    retention = settings.review_retention_days if days is None else days
    if retention <= 0:
        print("保留天数为 0，跳过清理。")
        return
    target = None if no_archive else (archive_dir or Path(settings.review_archive_dir))
    await require_schema()
    async with get_session_factory()() as session:
        report = await purge_reviews(
            session, retention_days=retention, archive_dir=target, dry_run=dry_run
        )
    if dry_run:
        print(f"保留 {retention} 天：命中 {report.deleted} 条审查记录（dry-run 不归档）。")
        return
    if report.archived:
        print(
            f"已归档 {report.archived} 条至 {len(report.archive_paths)} 个租户文件，"
            f"清单 {report.manifest_path}"
        )
        if report.signature_path is not None:
            print(f"清单签名 {report.signature_path}")
        if report.key_id:
            print(f"归档加密密钥 {report.key_id}")
        if report.delivered:
            print(f"已投递 {report.delivered} 个文件到对象存储（HTTP / S3）")
    elif no_archive and report.deleted:
        print("已按 --no-archive 跳过归档，以下记录不可恢复。")
    print(f"保留 {retention} 天：删除 {report.deleted} 条审查记录。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="按保留期清理已结束的审查记录（删除前归档）")
    parser.add_argument(
        "--days", type=int, default=None, help="保留天数，覆盖 IDCA_REVIEW_RETENTION_DAYS"
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    parser.add_argument(
        "--archive-dir",
        type=Path,
        default=None,
        help="归档目录，默认取 IDCA_REVIEW_ARCHIVE_DIR",
    )
    parser.add_argument(
        "--no-archive", action="store_true", help="显式跳过归档，直接删除（不可恢复）"
    )
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run, args.archive_dir, args.no_archive))
    except SchemaNotReadyError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
    except OSError as exc:
        # 归档或投递失败时不删任何行：保留数据比完成清理更重要
        print(f"[错误] 归档或投递失败，未删除任何记录：{exc}", file=sys.stderr)
        sys.exit(2)
