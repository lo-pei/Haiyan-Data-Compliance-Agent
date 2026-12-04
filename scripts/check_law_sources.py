"""法规来源变更监听命令行：按到期时间检查来源，或用 cron 定时触发。

用法：
    python scripts/check_law_sources.py                 # 检查所有到期来源
    python scripts/check_law_sources.py --force         # 忽略间隔，全部检查一遍
    python scripts/check_law_sources.py --source <id>   # 只查指定来源（含已停用）
    python scripts/check_law_sources.py --dry-run       # 只列出到期来源，不抓取
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime

from idca.domains.law import watch as watch_service
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def _list_due(source_id: str, force: bool) -> None:
    now = datetime.now(UTC)
    async with get_session_factory()() as session:
        items, total = await watch_service.list_sources(session, limit=100, offset=0)
    if source_id:
        items = [item for item in items if item.id == source_id]
    due = [
        item
        for item in items
        if force or source_id or watch_service.is_due(item, now)
    ]
    print(f"来源共 {total} 个，本次到期 {len(due)} 个：")
    for item in due:
        failures = f"，失败 {item.consecutive_failures} 次" if item.consecutive_failures else ""
        next_at = watch_service.next_attempt_at(item)
        upcoming = (
            f"，下次 {next_at.isoformat(timespec='minutes')}" if next_at is not None else ""
        )
        print(
            f"  - {item.id} {item.law_code} {item.url}"
            f"（状态 {item.status}，间隔 {item.check_interval_minutes} 分钟{failures}{upcoming}）"
        )


async def _run(source_id: str, force: bool, limit: int) -> int:
    summary = await watch_service.run_due_sources(
        force=force, source_id=source_id, limit=limit
    )
    print(
        f"检查 {summary['checked']} 个来源：变化 {summary['changed']} 个，"
        f"自动建单 {summary['drafted']} 个，失败 {summary['failed']} 个。"
    )
    async with get_session_factory()() as session:
        items, _ = await watch_service.list_sources(session, limit=100, offset=0)
    for item in items:
        if item.status == "ok":
            continue
        print(f"  [{item.status}] {item.law_code} {item.url} {item.error}".rstrip())
    return 1 if summary["failed"] else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="法规来源变更监听")
    parser.add_argument("--source", default="", help="只检查指定来源 ID（含已停用）")
    parser.add_argument("--force", action="store_true", help="忽略检查间隔，立即检查")
    parser.add_argument("--dry-run", action="store_true", help="只列出到期来源，不抓取")
    parser.add_argument("--limit", type=int, default=10, help="单次最多检查的来源数")
    args = parser.parse_args()

    try:
        asyncio.run(require_schema())
        if args.dry_run:
            asyncio.run(_list_due(args.source, args.force))
            return
        code = asyncio.run(_run(args.source, args.force, max(1, args.limit)))
    except SchemaNotReadyError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
    sys.exit(code)


if __name__ == "__main__":
    main()
