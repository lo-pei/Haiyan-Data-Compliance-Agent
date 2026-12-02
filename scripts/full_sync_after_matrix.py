"""切换分级矩阵后，对数据库源执行全量同步。

全量同步会忽略表结构指纹，重新采样全部表并按租户当前矩阵识别，用于让已有
资产的自动分级与新矩阵保持一致；人工确认结果仍不会被覆盖。CSV / 手工源没有
远端可重采样，脚本会跳过并提示重新导入元数据。

用法：
    python scripts/full_sync_after_matrix.py --dry-run
    python scripts/full_sync_after_matrix.py
    python scripts/full_sync_after_matrix.py --tenant <tenant_id>
    python scripts/full_sync_after_matrix.py --tenant <tenant_id> --source <source_id>
"""

import argparse
import asyncio
import sys

from idca.domains.assets.scheduler import full_sync_sources
from idca.platform.db import SchemaNotReadyError, require_schema


async def run(tenant_id: str, source_id: str, dry_run: bool) -> int:
    await require_schema()
    results = await full_sync_sources(
        tenant_id=tenant_id, source_id=source_id, dry_run=dry_run
    )
    if not results:
        print("没有匹配的数据源。")
        return 0

    failures = 0
    for item in results:
        label = f"{item['name']}（{item['kind']}）· 矩阵 {item['matrix_name']}"
        if item.get("skipped"):
            print(f"[跳过] {label}：{item['reason']}")
        elif item.get("dry_run"):
            print(f"[dry-run] {label}")
        elif not item["ok"]:
            failures += 1
            print(f"[失败] {label}：{item['error']}")
        else:
            counts = item["counts"]
            print(
                f"[完成] {label}：新增资产 {counts['assets_created']}、"
                f"字段 {counts['fields_created']}，更新 {counts['fields_updated']}，"
                f"跳过未变表 {counts['tables_skipped']}，"
                f"清理资产 {counts['assets_removed']} / 字段 {counts['fields_removed']}，"
                f"敏感字段 {counts['sensitive_fields']}"
            )

    synced = sum(
        1
        for item in results
        if item["ok"] and not item.get("skipped") and not item.get("dry_run")
    )
    skipped = sum(1 for item in results if item.get("skipped"))
    print(
        f"共 {len(results)} 个数据源：完成 {synced}、跳过 {skipped}、失败 {failures}。"
    )
    if dry_run:
        print("dry-run 未执行同步；去掉 --dry-run 后按上述清单执行。")
    return 1 if failures else 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="切换分级矩阵后对数据库源执行全量同步"
    )
    parser.add_argument("--tenant", default="", help="只处理指定租户 ID，默认全部租户")
    parser.add_argument("--source", default="", help="只处理指定数据源 ID")
    parser.add_argument("--dry-run", action="store_true", help="只列出将处理的数据源")
    args = parser.parse_args()
    try:
        sys.exit(asyncio.run(run(args.tenant, args.source, args.dry_run)))
    except SchemaNotReadyError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
