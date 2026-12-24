#!/usr/bin/env python
"""CR-450：建立「案例数据库」知识库并录入现有可用案例。

数据来源（均为本机已有资料）：
- WorkBuddy AI 教学案例《铭远诉华宸买卖合同纠纷案》（case.view.md，全文）；
- 桌面「法律英语」课程资料库的 9 个判例（判决原文 PDF/官方影印本 + 引注/法院/年份）。
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sqlite3
from pathlib import Path

import httpx

from idca.platform.security import create_access_token

ROOT = Path(__file__).resolve().parents[1]
CASE_VIEW = Path(r"C:\Users\lenovo\WorkBuddy AI\2026-12-12-13-28-12\output\20261212-132814\sources\case.view.md")
BASE_NAME = "案例查询 · 典型案例"

LEGAL_ENGLISH_CASES = [
    ("马伯里诉麦迪逊案（Marbury v. Madison）", "司法审查 / 宪法", "美国联邦最高法院", "5 U.S. 137 (1803)", "1803", "美国", "宪法判例"),
    ("罗伊诉韦德案（Roe v. Wade）", "堕胎权 / 宪法隐私权", "美国联邦最高法院", "410 U.S. 113 (1973)", "1973", "美国", "宪法判例"),
    ("多布斯诉杰克逊妇女健康组织案（Dobbs v. Jackson Women's Health Organization）", "堕胎权 / 先例推翻", "美国联邦最高法院", "597 U.S. 215 (2022)", "2022", "美国", "宪法判例"),
    ("巴布科克诉杰克逊案（Babcock v. Jackson）", "冲突法 / 侵权法律适用", "纽约州上诉法院", "12 N.Y.2d 473 (1963)", "1963", "美国", "冲突法判例"),
    ("纽迈尔诉库内纳案（Neumeier v. Kuehner）", "冲突法 / 侵权法律适用", "纽约州上诉法院", "31 N.Y.2d 121 (1972)", "1972", "美国", "冲突法判例"),
    ("乔伊维集团等诉莫雷诺等案（Joyvio Group Co., Ltd. v. Quiroga Moreno）", "跨境合同 / 管辖与送达", "英格兰及威尔士高等法院商事法庭", "[2024] EWHC 2493 (Comm)", "2024", "英国", "商事判例"),
    ("国际鞋业公司诉华盛顿州案（International Shoe Co. v. Washington）", "属人管辖 / 正当程序", "美国联邦最高法院", "326 U.S. 310 (1945)", "1945", "美国", "管辖权判例"),
    ("戴姆勒股份公司诉鲍曼案（Daimler AG v. Bauman）", "属人管辖 / 公司", "美国联邦最高法院", "571 U.S. 117 (2014)", "2014", "美国", "管辖权判例"),
    ("北卡罗来纳州诉阿尔福德案（North Carolina v. Alford）", "刑事认罪 / 答辩", "美国联邦最高法院", "400 U.S. 25 (1970)", "1970", "美国", "刑事判例"),
]


def build_note(title: str, meta: list[tuple[str, str]], body: str, source_line: str) -> str:
    lines = [f"> 案例查询 · 案例数据库 ｜ {source_line}", ">", f"# {title}", "", "| 字段 | 内容 |", "| --- | --- |"]
    lines += [f"| {key} | {value} |" for key, value in meta]
    lines += ["", "## 案件全文", "", body.strip(), ""]
    return "\n".join(lines)


def build_cases() -> list[dict]:
    cases: list[dict] = []
    if CASE_VIEW.exists():
        raw = CASE_VIEW.read_text(encoding="utf-8")
        body_lines = raw.splitlines()
        while body_lines and (not body_lines[0].strip() or body_lines[0].lstrip().startswith("#")):
            body_lines.pop(0)
        body = "\n".join(body_lines).strip()
        title = "铭远诉华宸买卖合同纠纷案"
        meta = [
            ("法域", "中国"),
            ("案由", "买卖合同 / 委托合同纠纷"),
            ("审理法院", "未公开（教学案例，据真实二审在办案件改编）"),
            ("案号 / 引注", "未公开"),
            ("裁判日期", "未公开"),
            ("案件类型", "民事 · 教学案例"),
            ("来源", "WorkBuddy AI 教学案例《期转现模式下的货物交付之争》"),
        ]
        cases.append({
            "title": title,
            "content": build_note(title, meta, body, "来源：WorkBuddy AI 教学案例（case.view.md）"),
            "tags": ["案例查询", "案例数据库", "中国", "买卖合同", "教学案例"],
        })
    for title, cause, court, citation, year, jurisdiction, kind in LEGAL_ENGLISH_CASES:
        meta = [
            ("法域", jurisdiction),
            ("案由", cause),
            ("审理法院", court),
            ("案号 / 引注", citation),
            ("裁判日期", year),
            ("案件类型", kind),
            ("来源", "桌面「法律英语」课程资料库 · 判例原文-9案"),
        ]
        body = (
            f"本案例已录入案例数据库。判决原文收录于桌面「法律英语 / 判例原文-9案」资料夹：\n\n"
            f"- 案件：{title}\n- 法院：{court}\n- 引注：{citation}\n- 年份：{year}\n\n"
            "判决原文为 PDF / 官方影印本（或官方 HTML 转录）；案情摘要、双语笔记与课堂讨论材料见「法律英语」资料库对应案件目录。"
        )
        cases.append({
            "title": title,
            "content": build_note(title, meta, body, "来源：桌面「法律英语」课程资料库（判例原文-9案）"),
            "tags": ["案例查询", "案例数据库", jurisdiction, kind],
        })
    return cases


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", default="lopei20020126@gmail.com")
    parser.add_argument("--api-base", default="http://127.0.0.1:8000")
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args()

    con = sqlite3.connect(ROOT / "var" / "idca.db")
    user = con.execute(
        "select id, tenant_id, email from users where email = ?", (args.email,)
    ).fetchone()
    con.close()
    if not user:
        raise SystemExit("用户不存在")
    user_id, tenant_id, _ = user
    con = sqlite3.connect(ROOT / "var" / "idca.db")
    roles = [
        row[0]
        for row in con.execute(
            "select r.code from roles r join user_roles ur on ur.role_id = r.id where ur.user_id = ?",
            (user_id,),
        ).fetchall()
    ]
    con.close()
    token, _ = create_access_token(user_id=user_id, tenant_id=tenant_id, roles=roles)
    headers = {"Authorization": f"Bearer {token}"}

    cases = build_cases()
    async with httpx.AsyncClient(base_url=args.api_base, timeout=120) as client:
        bases = (await client.get("/api/v1/knowledge/workspace/bases", headers=headers)).json()["data"]["items"]
        existing = next((b for b in bases if b["name"] == BASE_NAME), None)
        if existing is not None and args.replace:
            deleted = await client.delete(
                f"/api/v1/knowledge/workspace/bases/{existing['id']}", headers=headers
            )
            print("deleted old case base:", deleted.status_code)
            existing = None
        if existing is None:
            created = await client.post(
                "/api/v1/knowledge/workspace/bases",
                headers=headers,
                json={
                    "name": BASE_NAME,
                    "description": "裁判案例与教学案例数据库：按案由、法院、年份检索。",
                    "sync_enabled": False,
                },
            )
            created.raise_for_status()
            base = created.json()["data"]
            print("created base:", base["name"], base["id"])
        else:
            base = existing
            print("reuse base:", base["name"])
        response = await client.post(
            f"/api/v1/knowledge/workspace/bases/{base['id']}/notes/import",
            headers=headers,
            json={
                "notes": [
                    {
                        "title": case["title"],
                        "content": case["content"],
                        "folder": "案例/典型案例",
                        "tags": case["tags"],
                        "aliases": [],
                    }
                    for case in cases
                ],
                "overwrite": False,
            },
            timeout=120,
        )
        response.raise_for_status()
        data = response.json()["data"]
        print("imported:", data.get("created_count"), "skipped:", data.get("skipped_count"))
        for skipped in data.get("skipped", [])[:5]:
            print("  skipped:", skipped)


if __name__ == "__main__":
    asyncio.run(main())
