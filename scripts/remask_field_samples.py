"""历史字段样例一次性脱敏。

用法：
    python scripts/remask_field_samples.py             # 全租户重掩码
    python scripts/remask_field_samples.py --tenant <id>  # 只处理指定租户
    python scripts/remask_field_samples.py --dry-run   # 只统计将变更条数

背景：v0.40.0 之前的导入/同步把原始样例值直接写库，之后的路径在入库前已掩码。
本脚本按当前规则重新掩码存量 `data_fields.sample`，已掩码片段保持不变，可重复执行。
"""

import argparse
import asyncio
import sys

from idca.domains.assets.remask import remask_field_samples
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(tenant_id: str, dry_run: bool) -> None:
    await require_schema()
    async with get_session_factory()() as session:
        counts = await remask_field_samples(
            session, tenant_id=tenant_id, dry_run=dry_run
        )
    action = "将更新" if dry_run else "已更新"
    scope = f"租户 {tenant_id}" if tenant_id else "全部租户"
    print(
        f"{scope}：扫描 {counts['scanned']} 个字段，{action} {counts['changed']} 个，"
        f"已掩码或无需处理 {counts['scanned'] - counts['changed']} 个。"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="历史字段样例一次性脱敏")
    parser.add_argument("--tenant", default="", help="只处理指定租户 ID")
    parser.add_argument("--dry-run", action="store_true", help="只统计不写库")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.tenant, args.dry_run))
    except SchemaNotReadyError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
