"""导入法规语料（默认导入内置的《个人信息保护法》摘录）。

用法：
    python scripts/import_law_articles.py                     # 导入内置语料
    python scripts/import_law_articles.py --file my_law.yaml  # 导入自定义语料
    python scripts/import_law_articles.py --dry-run           # 只统计，不写库
"""

import argparse
import asyncio
import sys
from pathlib import Path

from idca.domains.law.service import BUILTIN_CORPUS, import_corpus, load_corpus_file
from idca.platform.audit import record_audit
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(path: Path, dry_run: bool) -> None:
    payload = load_corpus_file(path)
    await require_schema()
    async with get_session_factory()() as session:
        try:
            counts = await import_corpus(session, payload, dry_run=dry_run)
        except ValueError as exc:
            print(f"[错误] 语料格式不合法：{exc}", file=sys.stderr)
            raise SystemExit(2) from exc
        if not dry_run:
            await record_audit(
                session,
                event="law_articles_imported",
                tenant_id=get_settings().default_tenant_id,
                actor_email="ops-script",
                detail={
                    "file": path.name,
                    "law_code": str(payload.get("law_code") or ""),
                    "corpus_version": str(payload.get("corpus_version") or ""),
                    **counts,
                },
            )

    action = "预演" if dry_run else "导入"
    print(
        f"{action}完成：新增 {counts['inserted']} 条、更新 {counts['updated']} 条、"
        f"未变 {counts['unchanged']} 条（{path.name}）。"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="导入法规语料")
    parser.add_argument(
        "--file", type=Path, default=BUILTIN_CORPUS, help="语料 YAML 路径，默认内置语料"
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计不写库")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.file, args.dry_run))
    except SchemaNotReadyError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
    except FileNotFoundError:
        print(f"[错误] 语料文件不存在：{args.file}", file=sys.stderr)
        sys.exit(2)
