"""为归档 S3 桶配置生命周期规则（到期删除、清理未完成分片）。

用法：
    python scripts/set_s3_lifecycle.py --days 365
    python scripts/set_s3_lifecycle.py --days 180 --prefix prod/reviews --dry-run

说明：
- 桶与凭据取 `IDCA_REVIEW_ARCHIVE_S3_*`；
- 生命周期只能延迟删除对象，归档留存与审计仍以本地策略为准；
- `--dry-run` 只打印将要提交的 XML，不发请求。
"""

import argparse
import asyncio
import sys

from idca.domains.reviews.remote_policy import apply_lifecycle, lifecycle_xml
from idca.domains.reviews.retention import s3_target
from idca.platform.config import get_settings


async def main(days: int, prefix: str | None, noncurrent_days: int, dry_run: bool) -> None:
    settings = get_settings()
    resolved_prefix = settings.review_archive_s3_prefix if prefix is None else prefix
    target = s3_target(settings)

    if dry_run:
        xml = lifecycle_xml(
            prefix=resolved_prefix, days=days, noncurrent_days=noncurrent_days
        )
        print(xml.decode("utf-8"))
        return

    if target is None:
        print("[错误] 未配置 IDCA_REVIEW_ARCHIVE_S3_BUCKET，无法写入生命周期", file=sys.stderr)
        raise SystemExit(2)
    await apply_lifecycle(
        target,
        days=days,
        prefix=resolved_prefix,
        noncurrent_days=noncurrent_days,
        timeout=settings.review_archive_upload_timeout_seconds,
    )
    print(
        f"已写入生命周期：桶 {target.bucket}、前缀 {resolved_prefix or '(全部)'}、"
        f"{days} 天后过期。"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="配置归档 S3 桶生命周期")
    parser.add_argument(
        "--days", type=int, default=0, help="对象过期天数（默认取本地归档留存天数）"
    )
    parser.add_argument("--prefix", default=None, help="限定前缀，默认取 S3 前缀配置")
    parser.add_argument(
        "--noncurrent-days", type=int, default=0, help="非当前版本过期天数，0 不设置"
    )
    parser.add_argument("--dry-run", action="store_true", help="只打印 XML 不发请求")
    args = parser.parse_args()

    settings = get_settings()
    days = args.days or settings.review_archive_retention_days
    if days <= 0:
        print("[错误] 未指定 --days，且本地归档留存天数为 0", file=sys.stderr)
        sys.exit(2)
    try:
        asyncio.run(main(days, args.prefix, args.noncurrent_days, args.dry_run))
    except ValueError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
