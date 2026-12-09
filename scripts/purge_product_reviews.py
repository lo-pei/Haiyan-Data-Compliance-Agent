"""清理过期的产品审查（含 HTML 快照、页面观测与复核意见）。

关联的文档与审查记录不动，由审查留存策略单独管理。

用法：
    python scripts/purge_product_reviews.py            # 按配置保留期清理
    python scripts/purge_product_reviews.py --days 180 # 自定义保留天数
    python scripts/purge_product_reviews.py --dry-run  # 只统计，不删除
"""

import argparse
import asyncio
import sys

from idca.domains.compliance.product import purge_products
from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(days: int, dry_run: bool) -> None:
    await require_schema()
    async with get_session_factory()() as session:
        deleted = await purge_products(session, days=days, dry_run=dry_run)
        if not dry_run and deleted:
            await record_audit(
                session,
                event="product_reviews_purged",
                context=AuditContext(trace_id="purge-product-reviews"),
                tenant_id=get_settings().default_tenant_id,
                actor_email="ops-script",
                detail={"days": days, "deleted": deleted},
            )
    prefix = "预演" if dry_run else "完成"
    print(f"产品审查清理{prefix}：保留 {days} 天，删除 {deleted} 条（关联文档与审查记录不动）。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="清理过期的产品审查（快照/观测/复核意见）")
    parser.add_argument(
        "--days",
        type=int,
        default=get_settings().product_review_retention_days,
        help="保留天数，默认取配置 product_review_retention_days（0 表示长期保留）",
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run))
    except (SchemaNotReadyError, ValueError) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)