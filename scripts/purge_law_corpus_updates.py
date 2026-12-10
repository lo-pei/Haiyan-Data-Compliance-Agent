"""清理超过留存期的法规语料更新单（只删已终结单据）。

用法：
    python scripts/purge_law_corpus_updates.py            # 保留天数取配置（默认 0 关闭）
    python scripts/purge_law_corpus_updates.py --days 365  # 覆盖保留天数
    python scripts/purge_law_corpus_updates.py --dry-run  # 只统计命中条数，不删除

只清理 applied / discarded / rolled_back 且超过保留期的更新单；待审（pending）
一律保留，仍被来源监听 `draft_update_id` 引用的更新单跳过。会签与回滚会签行
随更新单一并删除。
"""

import argparse
import asyncio
import sys

from idca.domains.law.retention import purge_corpus_updates
from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(days: int | None, dry_run: bool) -> None:
    settings = get_settings()
    retention = settings.law_update_retention_days if days is None else days
    if retention <= 0:
        print("保留天数为 0，跳过清理。")
        return
    await require_schema()
    async with get_session_factory()() as session:
        deleted = await purge_corpus_updates(session, days=retention, dry_run=dry_run)
        if not dry_run and deleted:
            await record_audit(
                session,
                event="law_corpus_updates_purged",
                context=AuditContext(trace_id="purge-law-corpus-updates"),
                tenant_id=settings.default_tenant_id,
                actor_email="ops-script",
                detail={
                    "days": retention,
                    "deleted": deleted,
                    "scope": "applied/discarded/rolled_back",
                },
            )
    action = "命中" if dry_run else "删除"
    print(f"保留 {retention} 天：{action} {deleted} 张已终结的语料更新单。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="清理超过留存期的法规语料更新单")
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="保留天数，覆盖 IDCA_LAW_UPDATE_RETENTION_DAYS",
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不删除")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run))
    except (SchemaNotReadyError, ValueError) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)