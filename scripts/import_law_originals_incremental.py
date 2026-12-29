#!/usr/bin/env python
"""CR-20261229-005：增量录入用户提供的历史版本原件（如桌面「录入」文件夹）。

- 只导入 sha256 不在 law_originals 且本批不重复的文件；同批重复（如「 (1)」）自动去重；
- 解析 DOCX 公布说明/正文/文末施行日期，创建原件库 Markdown（临时版本后缀，随后由
  normalize_law_versions.py 统一为事件后缀）；
- 写入 law_originals（原字节、sha256、promulgation、history_json、note_id）；
- 原件复制归档到 var/archive/law-originals-source/补充-20261229-录入/；
- 后续须依次运行 normalize_law_versions.py --apply、embed_law_promulgation.py --apply、
  backfill_law_md_metadata.py --apply、export_law_catalog.py、export_law_maintenance.py、同步源分库。
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import re
import shutil
import sqlite3
import sys
import uuid
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import import_law_originals as mo  # noqa: E402
from idca.platform.security import create_access_token  # noqa: E402

DB = ROOT / "var" / "idca.db"
KNOWLEDGE = ROOT / "knowledge"


def iso(date: str) -> str:
    return f"{date[:4]}-{date[4:6]}-{date[6:8]}" if len(date) == 8 else ""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default=r"C:\Users\lenovo\OneDrive\Desktop\录入")
    parser.add_argument("--email", default="lopei20020126@gmail.com")
    parser.add_argument("--api-base", default="http://127.0.0.1:8000")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    source_dir = Path(args.source)
    if not source_dir.exists():
        raise SystemExit(f"源目录不存在：{source_dir}")

    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    rows = [dict(r) for r in cur.execute("select * from law_originals")]
    bases = [dict(r) for r in cur.execute("select id,name,dir_name from knowledge_local_bases")]
    by_base = {b["id"]: b for b in bases}
    user = cur.execute("select id,tenant_id,email from users where email=?", (args.email,)).fetchone()
    if not user:
        raise SystemExit("用户不存在")
    user_id, tenant_id, email = user["id"], user["tenant_id"], user["email"]
    roles = [r[0] for r in cur.execute("select r.code from roles r join user_roles ur on ur.role_id=r.id where ur.user_id=?", (user_id,))]
    existing_hashes = {r["sha256"]: r["file_name"] for r in rows}
    existing_by_base = {}
    for r in rows:
        existing_by_base.setdefault(r["base_title"], []).append(r)
    root = KNOWLEDGE / "00000000-0000-0000-0000-000000000001" / "291d5917-8712-4ca5-9ebd-03fed41b64a9"

    # 现有最大 ORIG 序号（从原件库 Markdown 的「统一编号」读取）
    max_seq = 0
    for b in bases:
        if not b["name"].startswith("法条查询 · 法律原件"):
            continue
        for p in (root / b["dir_name"]).rglob("*.md"):
            m = re.search(r"^\|\s*统一编号\s*\|\s*ORIG-(\d+)\s*\|", p.read_text(encoding="utf-8"), re.M)
            if m:
                max_seq = max(max_seq, int(m.group(1)))

    # 候选文件：排除 Office 临时文件；同批重复 hash 只保留一个（优先不带 " (1)" / 较短名）
    candidates = sorted(
        [p for p in source_dir.rglob("*") if p.is_file() and not p.name.startswith("~$") and p.suffix.lower() in (".doc", ".docx")],
        key=lambda p: (" (" in p.stem, len(p.name), p.name),
    )
    batch_hashes: set[str] = set()
    new_files: list[dict] = []
    skipped: list[tuple[str, str]] = []
    for path in candidates:
        raw = path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        if sha in existing_hashes:
            skipped.append((path.name, f"已在库：{existing_hashes[sha]}"))
            continue
        if sha in batch_hashes:
            skipped.append((path.name, "本批重复文件"))
            continue
        batch_hashes.add(sha)
        match = re.match(r"^(.*?)_(\d{8})", path.stem)
        if not match:
            skipped.append((path.name, "文件名不符合 法律名_YYYYMMDD"))
            continue
        base_title = mo.TITLE_OVERRIDES.get(match.group(1).strip(), match.group(1).strip())
        doc_date = iso(match.group(2))
        parsed = mo.parse_docx_source(path, path.name)
        history = mo.parse_history_events(parsed["promulgation"])
        # 临时版本后缀（按本文件解析出的日期事件；随后 canonical 规范化会统一改）
        event = next((e for e in history if e["date"] == doc_date), None)
        label = event["label"] if event else "制定"
        new_files.append(
            {
                "path": path,
                "file_name": path.name,
                "base_title": base_title,
                "doc_date": doc_date,
                "raw": raw,
                "sha256": sha,
                "parsed": parsed,
                "history": history,
                "label": label,
            }
        )
    print(f"source={source_dir} unique_new={len(new_files)} skipped={len(skipped)}")
    for name, reason in skipped:
        print(f"  [skip] {name}: {reason}")
    for item in new_files:
        print(f"  [new] {item['file_name']} | {item['base_title']} | {item['doc_date']} | {item['label']}")
    if not args.apply:
        return

    # 备份
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    backup_dir = ROOT / "var" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    db_backup = backup_dir / f"idca-before-import-luru-{stamp}.db"
    shutil.copy2(DB, db_backup)
    archive_dir = ROOT / "var" / "archive" / "law-originals-source" / "补充-20261229-录入"
    archive_dir.mkdir(parents=True, exist_ok=True)
    for item in new_files:
        shutil.copy2(item["path"], archive_dir / item["file_name"])

    token, _ = create_access_token(user_id=user_id, tenant_id=tenant_id, roles=roles)
    headers = {"Authorization": f"Bearer {token}"}

    async def run_async() -> None:
        nonlocal max_seq
        async with httpx.AsyncClient(base_url=args.api_base, timeout=httpx.Timeout(300.0)) as client:
            bases_resp = await client.get("/api/v1/knowledge/workspace/bases", headers=headers)
            bases_resp.raise_for_status()
            api_bases = bases_resp.json()["data"]["items"]
            by_name = {b["name"]: b for b in api_bases}
            for item in new_files:
                base_title = item["base_title"]
                group = existing_by_base.get(base_title, [])
                if group:
                    old_note_parts = group[0]["note_id"].split(":", 2)
                    target_base = by_base[old_note_parts[1]]
                    old_rel = base64.urlsafe_b64decode(old_note_parts[2] + "=" * (-len(old_note_parts[2]) % 4)).decode()
                    folder = str(Path(old_rel).parent).replace("\\", "/")
                else:
                    target_base = next(b for b in bases if b["name"] == "法条查询 · 法律原件（二）")
                    folder = "中国/法律"
                max_seq += 1
                temp_title = f"{base_title}（{item['doc_date'][:4]}年{item['label']}）"
                parsed = item["parsed"]
                effective = parsed["effective"]
                if effective and effective < item["doc_date"]:
                    effective = ""
                content = mo.build_note_content(
                    title=temp_title,
                    file_name=item["file_name"],
                    date=item["doc_date"],
                    issuer=parsed["issuer"],
                    effective=effective,
                    body=parsed["body"],
                    seq=max_seq,
                    version_note=parsed["version_note"],
                ).replace("来源：桌面「法律(2)」文件夹原件", "来源：用户录入原件（2026-12-29 补充）")
                base_payload = {
                    "notes": [
                        {
                            "title": temp_title,
                            "folder": folder,
                            "content": content,
                            "tags": ["法条查询", "法律原件", "中国", "法律", "现行", "全文"],
                            "aliases": [],
                        }
                    ],
                    "overwrite": False,
                }
                base_id = by_name[target_base["name"]]["id"]
                resp = await client.post(
                    f"/api/v1/knowledge/workspace/bases/{base_id}/notes/import",
                    headers=headers,
                    json=base_payload,
                    timeout=300,
                )
                resp.raise_for_status()
                data = resp.json()["data"]
                created = data.get("created", [])
                if not created:
                    print("  [warn] note not created:", temp_title, data.get("skipped"))
                    continue
                note_id = created[0]["id"]
                row_id = str(uuid.uuid4())
                item["row_id"] = row_id
                item["note_id"] = note_id
                item["temp_title"] = temp_title
                cur.execute(
                    """insert into law_originals
                    (id,tenant_id,user_id,title,base_title,file_name,ext,mime,sha256,size_bytes,doc_date,note_id,history_json,promulgation_text,content)
                    values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        row_id,
                        tenant_id,
                        user_id,
                        base_title,
                        base_title,
                        item["file_name"],
                        item["path"].suffix.lower(),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        item["sha256"],
                        len(item["raw"]),
                        item["doc_date"],
                        note_id,
                        json.dumps(item["history"], ensure_ascii=False),
                        item["parsed"]["promulgation"],
                        sqlite3.Binary(item["raw"]),
                    ),
                )
                cur.execute(
                    "update law_originals set created_at=datetime('now') where id=? and created_at is null",
                    (row_id,),
                )
                con.commit()
                print(f"  [inserted] {item['file_name']} → {temp_title} | {note_id}")

    asyncio.run(run_async())
    con.close()
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": str(source_dir),
        "db_backup": str(db_backup),
        "archive_dir": str(archive_dir),
        "new": [{k: v for k, v in item.items() if k not in ("raw", "parsed", "path")} for item in new_files],
        "skipped": skipped,
    }
    (ROOT / "var" / "law-incremental-import-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"DONE new={len(new_files)} skipped={len(skipped)} report=var/law-incremental-import-report.json")


if __name__ == "__main__":
    main()
