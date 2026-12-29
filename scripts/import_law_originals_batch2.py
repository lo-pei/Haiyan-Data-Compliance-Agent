#!/usr/bin/env python
"""CR-20261229-006：处理桌面「录入2」批次。

- 8 个文件与库内散列一致 / 已存在 → 跳过；
- 水法：旧行 `中华人民共和国水法.docx`（标注 1988-01-21）实际正文是 2026 修订版（102 条、2027-03-22 施行），
  用用户提供的 `中华人民共和国水法_20261106.docx` 替换该行（日期/文件名/字节/公布说明），原 1988 年制定版本回到待补；
- 检察公益诉讼法：旧行 `中华人民共和国检察公益诉讼法.docx`（缺日期后缀、旧排版），用
  `中华人民共和国检察公益诉讼法_20261106.docx` 替换文件名/字节/SHA；不新增重复笔记；
- 新增 3 个历史版本：台湾同胞投资保护法 2016、城市房地产管理法 2009、节约能源法 2016（原件库 + md）。
"""
from __future__ import annotations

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
SOURCE = Path(r"C:\Users\lenovo\OneDrive\Desktop\录入2")


def iso(d: str) -> str:
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}"


def main() -> None:
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    rows = [dict(r) for r in cur.execute("select * from law_originals")]
    bases = [dict(r) for r in cur.execute("select id,name,dir_name from knowledge_local_bases")]
    bmap = {b["id"]: b for b in bases}
    user = cur.execute("select id,tenant_id,email from users where email='lopei20020126@gmail.com'").fetchone()
    user_id, tenant_id = user["id"], user["tenant_id"]
    roles = [r[0] for r in cur.execute("select r.code from roles r join user_roles ur on ur.role_id=r.id where ur.user_id=?", (user_id,))]
    root = KNOWLEDGE / "00000000-0000-0000-0000-000000000001" / "291d5917-8712-4ca5-9ebd-03fed41b64a9"
    by_hash = {r["sha256"]: r for r in rows}
    by_name = {r["file_name"]: r for r in rows}
    files = sorted([p for p in SOURCE.glob("*") if p.is_file() and not p.name.startswith("~$") and p.suffix.lower() in (".doc", ".docx")])
    print(f"source files={len(files)}")

    replacements: list[tuple[dict, Path, dict]] = []
    fresh: list[tuple[Path, str, str, dict, list[dict]]] = []
    skipped: list[tuple[str, str]] = []
    for path in files:
        raw = path.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        if sha in by_hash:
            skipped.append((path.name, f"已在库：{by_hash[sha]['file_name']}"))
            continue
        m = re.match(r"^(.*?)_(\d{8})$", path.stem)
        if not m:
            skipped.append((path.name, "文件名不符合 法律名_YYYYMMDD"))
            continue
        base, date = m.group(1).strip(), iso(m.group(2))
        parsed = mo.parse_docx_source(path, path.name)
        history = mo.parse_history_events(parsed["promulgation"])
        if base == "中华人民共和国水法" and date == "2026-11-06" and "中华人民共和国水法.docx" in by_name:
            replacements.append((by_name["中华人民共和国水法.docx"], path, {"parsed": parsed, "history": history, "sha": sha, "raw": raw}))
        elif base == "中华人民共和国检察公益诉讼法" and "中华人民共和国检察公益诉讼法.docx" in by_name:
            replacements.append((by_name["中华人民共和国检察公益诉讼法.docx"], path, {"parsed": parsed, "history": history, "sha": sha, "raw": raw}))
        else:
            fresh.append((path, base, date, parsed, history))

    print("replacements:")
    for old, path, info in replacements:
        print(f"  [replace] {old['file_name']} ({old['doc_date']}) → {path.name} ({info['sha'][:12]})")
    print("fresh:")
    for path, base, date, parsed, history in fresh:
        print(f"  [new] {path.name} | {base} | {date} | {parsed['effective']}")
    print("skipped:")
    for name, why in skipped:
        print(f"  [skip] {name}: {why}")

    # backup DB + original bases
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    backup = ROOT / "var" / "backups"
    backup.mkdir(parents=True, exist_ok=True)
    db_backup = backup / f"idca-before-luru2-{stamp}.db"
    shutil.copy2(DB, db_backup)
    archive = ROOT / "var" / "archive" / "law-originals-source" / "补充-20261229-录入2"
    archive.mkdir(parents=True, exist_ok=True)
    for _, path, _ in replacements:
        shutil.copy2(path, archive / path.name)
    for path, *_ in fresh:
        shutil.copy2(path, archive / path.name)

    # 1) 替换误命名/旧格式行（保持 note_id 不变）
    for old, path, info in replacements:
        parsed = info["parsed"]
        if old["base_title"] == "中华人民共和国水法":
            new_date = "2026-11-06"
        else:
            new_date = old["doc_date"]
        cur.execute(
            """update law_originals set file_name=?, doc_date=?, sha256=?, size_bytes=?, content=?, promulgation_text=?, history_json=?, ext=?, mime=? where id=?""",
            (
                path.name,
                new_date,
                info["sha"],
                len(info["raw"]),
                sqlite3.Binary(info["raw"]),
                parsed["promulgation"],
                json.dumps(info["history"], ensure_ascii=False),
                path.suffix.lower(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                old["id"],
            ),
        )
        con.commit()
        print(f"  [replaced-row] {old['file_name']} → {path.name} doc_date={new_date} note_id kept={old['note_id']}")

    # 2) 新历史版本：创建笔记 + 插入 law_originals
    max_seq = 0
    for b in bases:
        if not b["name"].startswith("法条查询 · 法律原件"):
            continue
        for p in (root / b["dir_name"]).rglob("*.md"):
            mm = re.search(r"^\|\s*统一编号\s*\|\s*ORIG-(\d+)\s*\|", p.read_text(encoding="utf-8"), re.M)
            if mm:
                max_seq = max(max_seq, int(mm.group(1)))
    token, _ = create_access_token(user_id=user_id, tenant_id=tenant_id, roles=roles)
    headers = {"Authorization": f"Bearer {token}"}
    report_new: list[dict] = []

    async def run() -> None:
        nonlocal max_seq
        async with httpx.AsyncClient(base_url="http://127.0.0.1:8000", timeout=httpx.Timeout(300.0)) as client:
            api_bases = (await client.get("/api/v1/knowledge/workspace/bases", headers=headers)).json()["data"]["items"]
            by_api_name = {b["name"]: b for b in api_bases}
            for path, base, date, parsed, history in fresh:
                group = [r for r in rows if r["base_title"] == base]
                if group:
                    bid = group[0]["note_id"].split(":", 2)[1]
                    target_base = bmap[bid]
                    old_rel = base64.urlsafe_b64decode(group[0]["note_id"].split(":", 2)[2] + "=" * (-len(group[0]["note_id"].split(":", 2)[2]) % 4)).decode()
                    folder = str(Path(old_rel).parent).replace("\\", "/")
                else:
                    target_base = next(b for b in bases if b["name"] == "法条查询 · 法律原件（二）")
                    folder = "中国/法律"
                event = next((e for e in history if e["date"] == date), None)
                label = event["label"] if event else "制定"
                max_seq += 1
                title = f"{base}（{date[:4]}年{label}）"
                effective = parsed["effective"] if parsed["effective"] and parsed["effective"] >= date else ""
                content = mo.build_note_content(
                    title=title, file_name=path.name, date=date, issuer=parsed["issuer"],
                    effective=effective, body=parsed["body"], seq=max_seq, version_note=parsed["version_note"],
                ).replace("来源：桌面「法律(2)」文件夹原件", "来源：用户录入原件（2026-12-29 补充）")
                payload = {"notes": [{"title": title, "folder": folder, "content": content, "tags": ["法条查询", "法律原件", "中国", "法律", "现行", "全文"], "aliases": []}], "overwrite": False}
                base_id = by_api_name[target_base["name"]]["id"]
                resp = await client.post(f"/api/v1/knowledge/workspace/bases/{base_id}/notes/import", headers=headers, json=payload, timeout=300)
                resp.raise_for_status()
                created = resp.json()["data"].get("created", [])
                if not created:
                    print("  [warn] not created", title, resp.text[:200])
                    continue
                note_id = created[0]["id"]
                row_id = str(uuid.uuid4())
                cur.execute(
                    """insert into law_originals
                    (id,tenant_id,user_id,title,base_title,file_name,ext,mime,sha256,size_bytes,doc_date,note_id,history_json,promulgation_text,content)
                    values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (row_id, tenant_id, user_id, base, base, path.name, path.suffix.lower(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", hashlib.sha256(info_raw := path.read_bytes()).hexdigest(), len(info_raw), date, note_id, json.dumps(history, ensure_ascii=False), parsed["promulgation"], sqlite3.Binary(info_raw)),
                )
                con.commit()
                report_new.append({"row_id": row_id, "file_name": path.name, "base_title": base, "doc_date": date, "note_id": note_id, "note_title": title})
                print(f"  [inserted] {path.name} → {title} | {note_id}")

    asyncio.run(run())
    con.close()
    report = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "db_backup": str(db_backup),
        "archive_dir": str(archive),
        "replacements": [{"old": {"file_name": old["file_name"], "doc_date": old["doc_date"], "note_id": old["note_id"]}, "new_file": path.name, "sha256": info["sha"]} for old, path, info in replacements],
        "new": report_new,
        "skipped": skipped,
    }
    (ROOT / "var" / "law-luru2-import-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("DONE replacements=", len(replacements), "new=", len(report_new), "skipped=", len(skipped))


if __name__ == "__main__":
    main()
