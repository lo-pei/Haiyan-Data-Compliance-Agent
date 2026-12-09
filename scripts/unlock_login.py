"""解锁被登录保护锁定的账号（运维脚本）。

锁定是账号级防护，误锁/被恶意锁平时需要一个无需改库的出口：
清零失败次数与锁定时间，并写 `account_unlocked` 审计。

用法：
    python scripts/unlock_login.py --list-locked
    python scripts/unlock_login.py --email user@example.com
    python scripts/unlock_login.py --email user@example.com --dry-run
"""

import argparse
import asyncio
import sys

from idca.domains.auth.service import AuthService
from idca.platform.audit import AuditContext
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(email: str | None, list_locked: bool, dry_run: bool) -> int:
    await require_schema()
    async with get_session_factory()() as session:
        service = AuthService(session, AuditContext(trace_id="unlock-login"))
        if list_locked:
            users = await service.list_locked_accounts()
            if not users:
                print("当前没有处于锁定期的账号。")
                return 0
            for user in users:
                until = user.locked_until
                stamp = until.strftime("%Y-%m-%d %H:%M") if until else "—"
                print(f"{user.email} · 锁定至 {stamp} · 失败 {user.failed_attempts} 次")
            return 0

        if not email:
            print("[错误] 需提供 --email 或 --list-locked", file=sys.stderr)
            return 2
        user, needs_unlock = await service.unlock_login(email, dry_run=dry_run)
        if user is None:
            print(f"[提示] 未找到账号：{email.strip().lower()}")
            return 1
        if not needs_unlock:
            print(f"账号当前无需解锁：{user.email}")
            return 0
        if dry_run:
            print(f"预演：账号处于锁定/失败计数状态，将清零（未修改）：{user.email}")
            return 0
        print(f"已解锁：{user.email}（失败次数与锁定时间已清零，审计 account_unlocked）")
        return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="解锁被登录保护锁定的账号")
    parser.add_argument("--email", type=str, default=None, help="要解锁的账号邮箱")
    parser.add_argument("--list-locked", action="store_true", help="列出当前锁定的账号")
    parser.add_argument("--dry-run", action="store_true", help="只判断不修改")
    args = parser.parse_args()
    try:
        sys.exit(asyncio.run(main(args.email, args.list_locked, args.dry_run)))
    except SchemaNotReadyError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)