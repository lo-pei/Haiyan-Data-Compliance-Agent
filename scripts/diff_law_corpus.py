"""法规语料更新流水线命令行：差异预演、提交更新单、应用或弃用。

用法：
    python scripts/diff_law_corpus.py --file new.yaml              # 只比对，不写库
    python scripts/diff_law_corpus.py --file new.yaml --submit     # 生成待审更新单
    python scripts/diff_law_corpus.py --apply <update_id>          # 应用待审更新单
    python scripts/diff_law_corpus.py --discard <update_id> --note "语料来源存疑"
"""

import argparse
import asyncio
import sys
from pathlib import Path

from idca.domains.law import updates as update_service
from idca.domains.law.service import load_corpus_file
from idca.platform.audit import record_audit
from idca.platform.config import get_settings
from idca.platform.db import SchemaNotReadyError, get_session_factory, require_schema


def _print_diff(preview: dict) -> None:
    diff = preview["diff"]
    print(
        f"法规 {preview['law_code']} {preview['law_name']}："
        f"现行版本 {preview['previous_version'] or '（未入库）'} → "
        f"提交版本 {preview['corpus_version']}"
    )
    print(
        f"差异：新增 {len(diff['added'])} 条、变化 {len(diff['updated'])} 条、"
        f"删除 {len(diff['removed'])} 条、未变 {diff['unchanged']} 条"
    )
    for bucket, label in (("added", "新增"), ("updated", "变化"), ("removed", "删除")):
        for item in diff[bucket]:
            detail = "、".join(item["fields"])
            print(f"  [{label}] {item['article_no']}（{item['topic'] or '无要点'}）{detail}")
    rules = preview["affected_rules"]
    if rules:
        print(f"影响规则 {len(rules)} 条：")
        for rule in rules:
            print(
                f"  - {rule['rule_id']} {rule['name']}"
                f"（{rule['article']}；命中 {', '.join(rule['changed_articles'])}）"
            )
    else:
        status = preview.get("affected_rules_status") or diff.get("affected_rules_status")
        if status == "unmapped":
            print("影响规则：暂未建立该法规的规则映射，不能据此视为零影响。")
        elif status == "no_match":
            print("影响规则：已核对，无关联规则。")
        else:
            print("影响规则：无（旧记录未记录核对状态）。")
    unresolved = preview.get("unresolved_rules") or []
    if unresolved:
        print(f"待核对规则引用 {len(unresolved)} 条（未归到任何法规）：")
        for entry in unresolved:
            refs = "、".join(
                f"{item.get('law_code') or item.get('law') or '未知'}·{item.get('article') or '?'}"
                for item in entry.get("unresolved_references", [])
            )
            print(f"  - {entry['rule_id']} {entry['name']}（{refs}）")
    removed_rules = diff.get("removed_references") or []
    if removed_rules:
        print(f"删除条文仍被规则引用 {len(removed_rules)} 条：")
        for rule in removed_rules:
            print(
                f"  - {rule['rule_id']} {rule['name']}"
                f"（命中 {', '.join(rule.get('changed_articles', []))}）"
            )


async def _diff(path: Path, submit: bool, note: str) -> None:
    payload = load_corpus_file(path)
    await require_schema()
    async with get_session_factory()() as session:
        try:
            preview = await update_service.preview_update(session, payload)
        except ValueError as exc:
            print(f"[错误] 语料格式不合法：{exc}", file=sys.stderr)
            raise SystemExit(2) from exc
        _print_diff(preview)
        if not submit:
            print("预演结束：未写入数据库（加 --submit 可生成待审更新单）。")
            return
        if not preview["changed"]:
            print("[错误] 语料与现行条文一致，未生成更新单。", file=sys.stderr)
            raise SystemExit(2)
        item = await update_service.create_update(
            session,
            payload,
            note=note,
            created_by="ops-script",
            # 传租户让「会签人自动带出」生效，避免脚本建单绕过租户会签配置（CR-323）
            tenant_id=get_settings().default_tenant_id,
        )
        await record_audit(
            session,
            event="law_corpus_update_created",
            tenant_id=get_settings().default_tenant_id,
            actor_email="ops-script",
            detail={
                "update_id": item.id,
                "law_code": item.law_code,
                "corpus_version": item.corpus_version,
                "source": "script",
            },
        )
    print(f"已生成待审更新单：{item.id}（状态 pending，等待人工确认后应用）。")


async def _apply(update_id: str) -> None:
    await require_schema()
    async with get_session_factory()() as session:
        item = await update_service.get_update(session, update_id)
        if item is None:
            print(f"[错误] 更新单不存在：{update_id}", file=sys.stderr)
            raise SystemExit(2)
        try:
            index = await update_service.apply_update(session, item, actor_email="ops-script")
        except ValueError as exc:
            print(f"[错误] {exc}", file=sys.stderr)
            raise SystemExit(2) from exc
        await record_audit(
            session,
            event="law_corpus_update_applied",
            tenant_id=get_settings().default_tenant_id,
            actor_email="ops-script",
            detail={"update_id": item.id, "law_code": item.law_code, "source": "script", **index},
        )
    print(
        f"已应用：条文 {index['articles']} 条，新增 {index['added']}、变化 {index['updated']}、"
        f"删除 {index['removed']}，语料版本 {index['corpus_version']}。"
    )


async def _discard(update_id: str, note: str) -> None:
    await require_schema()
    async with get_session_factory()() as session:
        item = await update_service.get_update(session, update_id)
        if item is None:
            print(f"[错误] 更新单不存在：{update_id}", file=sys.stderr)
            raise SystemExit(2)
        try:
            item = await update_service.discard_update(session, item, note=note)
        except ValueError as exc:
            print(f"[错误] {exc}", file=sys.stderr)
            raise SystemExit(2) from exc
    print(f"已弃用更新单：{item.id}。")


def main() -> None:
    parser = argparse.ArgumentParser(description="法规语料更新流水线")
    parser.add_argument("--file", type=Path, help="新语料 YAML 路径")
    parser.add_argument("--submit", action="store_true", help="生成待审更新单（默认只预演）")
    parser.add_argument("--note", default="", help="更新单备注或弃用原因")
    parser.add_argument("--apply", dest="apply_id", default="", help="应用指定更新单")
    parser.add_argument("--discard", dest="discard_id", default="", help="弃用指定更新单")
    args = parser.parse_args()

    try:
        if args.apply_id:
            asyncio.run(_apply(args.apply_id))
        elif args.discard_id:
            asyncio.run(_discard(args.discard_id, args.note))
        elif args.file:
            asyncio.run(_diff(args.file, args.submit, args.note))
        else:
            parser.print_help()
    except SchemaNotReadyError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        sys.exit(2)
    except FileNotFoundError:
        print(f"[错误] 语料文件不存在：{args.file}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
