"""按留存期清理对话助手的服务端会话（连带 runs / run events）。

用法：
    python scripts/purge_assistant_sessions.py --dry-run
    python scripts/purge_assistant_sessions.py --days 30
默认天数取 IDCA_ASSISTANT_SESSION_RETENTION_DAYS（90），按会话 updated_at 判断；
清理后按租户写 assistant_sessions_purged 审计（不含对话正文）。
"""

import argparse
import asyncio
import sys

from idca.domains.assistant.sessions import purge_sessions
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(days: int, dry_run: bool) -> None:
    await require_schema()
    async with get_session_factory()() as session:
        report = await purge_sessions(session, days=days, dry_run=dry_run)
    if dry_run:
        print(
            f"助手会话清理预演：保留 {days} 天，命中 {report['deleted']} 个会话"
            f"（runs {report['runs']}，events {report['events']}；dry-run 不删除）。"
        )
        return
    print(
        f"助手会话清理完成：保留 {days} 天，删除 {report['deleted']} 个会话、"
        f"{report['runs']} 条运行、{report['events']} 条事件。"
    )


if __name__ == "__main__":
    settings = get_settings()
    parser = argparse.ArgumentParser(description="按留存期清理对话助手服务端会话")
    parser.add_argument(
        "--days",
        type=int,
        default=settings.assistant_session_retention_days,
        help=f"保留天数，默认 {settings.assistant_session_retention_days}",
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计，不删除")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.days, args.dry_run))
    except (SchemaNotReadyError, ValueError) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
