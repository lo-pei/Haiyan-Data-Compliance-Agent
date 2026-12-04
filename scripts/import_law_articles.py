"""导入法规语料（默认导入内置的全部法规：个保法 74 条、数安法 55 条、网安法 81 条）。

用法：
    python scripts/import_law_articles.py                     # 导入全部内置语料
    python scripts/import_law_articles.py --file my_law.yaml  # 导入自定义语料
    python scripts/import_law_articles.py --dry-run           # 只统计，不写库
"""

import argparse
import asyncio
import sys
from pathlib import Path

from idca.domains.law.service import (
    builtin_corpus_files,
    import_corpus,
    load_corpus_file,
)
from idca.platform.audit import record_audit
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


async def main(path: Path | None, dry_run: bool) -> None:
    paths = [path] if path is not None else builtin_corpus_files()
    if not paths:
        print("[错误] 未找到内置语料文件", file=sys.stderr)
        raise SystemExit(2)
    await require_schema()
    action = "预演" if dry_run else "导入"
    total = {"inserted": 0, "updated": 0, "unchanged": 0}
    async with get_session_factory()() as session:
        for corpus_path in paths:
            payload = load_corpus_file(corpus_path)
            try:
                counts = await import_corpus(session, payload, dry_run=dry_run)
            except ValueError as exc:
                print(f"[错误] 语料格式不合法（{corpus_path.name}）：{exc}", file=sys.stderr)
                raise SystemExit(2) from exc
            if not dry_run:
                await record_audit(
                    session,
                    event="law_articles_imported",
                    tenant_id=get_settings().default_tenant_id,
                    actor_email="ops-script",
                    detail={
                        "file": corpus_path.name,
                        "law_code": str(payload.get("law_code") or ""),
                        "corpus_version": str(payload.get("corpus_version") or ""),
                        **counts,
                    },
                )
            for key in total:
                total[key] += counts[key]
            print(
                f"{action}完成：新增 {counts['inserted']} 条、更新 {counts['updated']} 条、"
                f"未变 {counts['unchanged']} 条（{corpus_path.name}）。"
            )
    if len(paths) > 1:
        print(
            f"{action}合计：新增 {total['inserted']} 条、更新 {total['updated']} 条、"
            f"未变 {total['unchanged']} 条（共 {len(paths)} 份语料）。"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="导入法规语料")
    parser.add_argument(
        "--file", type=Path, default=None, help="语料 YAML 路径，缺省导入全部内置语料"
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