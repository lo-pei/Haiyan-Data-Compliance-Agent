"""为归档 S3 桶配置跨区复制（可同时开启版本控制）。

用法：
    python scripts/set_s3_replication.py --role-arn arn:aws:iam::123:role/idca-repl \
        --dest-bucket idca-archive-dr --prefix prod/reviews
    python scripts/set_s3_replication.py --role-arn ... --dest-bucket ... --no-versioning --dry-run

说明：
- 源桶与目标桶的凭据都取 `IDCA_REVIEW_ARCHIVE_S3_*`（目标桶需在同账号或已授权该角色）；
- 复制要求源桶开启版本控制，脚本默认一并开启，`--no-versioning` 可跳过；
- `--dry-run` 只打印将要提交的 XML，不发请求。
"""

import argparse
import asyncio
import sys

from idca.domains.reviews.remote_policy import (
    apply_replication,
    replication_xml,
    versioning_xml,
)
from idca.domains.reviews.retention import s3_target
from idca.platform.config import get_settings


async def main(
    role_arn: str, dest_bucket: str, prefix: str | None, with_versioning: bool, dry_run: bool
) -> None:
    settings = get_settings()
    resolved_prefix = settings.review_archive_s3_prefix if prefix is None else prefix

    if dry_run:
        if with_versioning:
            print(versioning_xml(enabled=True).decode("utf-8"))
        print(
            replication_xml(
                role_arn=role_arn, dest_bucket=dest_bucket, prefix=resolved_prefix
            ).decode("utf-8")
        )
        return

    target = s3_target(settings)
    if target is None:
        print("[错误] 未配置 IDCA_REVIEW_ARCHIVE_S3_BUCKET，无法写入复制规则", file=sys.stderr)
        raise SystemExit(2)
    await apply_replication(
        target,
        role_arn=role_arn,
        dest_bucket=dest_bucket,
        prefix=resolved_prefix,
        enable_versioning=with_versioning,
        timeout=settings.review_archive_upload_timeout_seconds,
    )
    print(
        f"已写入复制规则：{target.bucket} → {dest_bucket}（前缀 "
        f"{resolved_prefix or '(全部)'}，版本控制{'已开启' if with_versioning else '未改动'}）。"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="配置归档 S3 桶跨区复制")
    parser.add_argument("--role-arn", required=True, help="复制角色 ARN")
    parser.add_argument("--dest-bucket", required=True, help="目标桶名或 ARN")
    parser.add_argument("--prefix", default=None, help="限定前缀，默认取 S3 前缀配置")
    parser.add_argument("--no-versioning", action="store_true", help="不开启源桶版本控制")
    parser.add_argument("--dry-run", action="store_true", help="只打印 XML 不发请求")
    args = parser.parse_args()
    try:
        asyncio.run(
            main(
                args.role_arn,
                args.dest_bucket,
                args.prefix,
                not args.no_versioning,
                args.dry_run,
            )
        )
    except ValueError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
