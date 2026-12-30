"""本地优先知识库（CR-400）后端验收：总知识库 / 分知识库 / 本地 CRUD / 同步 / 迁移 / 隔离 / 审计。

覆盖 docs/知识库本地优先重构-20261222.md §6 的后端验收点：
- 路径基于 IDCA_KNOWLEDGE_ROOT（tmp_path）与 tenant/user；默认库、未登记目录、隐藏 / .trash 忽略；
- 本地 CRUD：.md 写盘、frontmatter 往返、标题 / 目录校验、改名改文件 + 改写双链、
  移动、删除、导入跳过 / 覆盖、搜索、摘录式问答（local-extractive，无命中 insufficient）；
- 同步：默认关闭不建云端副本；开启 → 云端副本 / chunk 与本地一致；增改删 / 改名 / 导入自动镜像；
  关闭 → 云端副本删除、本地保留；重开 → 重建；手动 sync；pull 覆盖 / 补回 / 保留本地独有；
- 迁移：预置旧云端 KB + notes → 首次 list 后成为已同步本地分知识库；不重复迁移；
- 隔离：跨账号 / 跨租户 404；未登录 401 且不泄露根路径；审计只记元数据；旧云端 API 行为不变。
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest_asyncio
from conftest import TENANT_A, TENANT_B, auth_header
from sqlalchemy import delete, func, select

from idca.domains.knowledge import local_frontmatter, local_store
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory, init_db
from idca.platform.models import (
    AuditLog,
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeLocalBase,
    KnowledgeNote,
    KnowledgeNoteRevision,
    KnowledgeQaRecord,
    User,
)

WS = "/api/v1/knowledge/workspace"
OLD = "/api/v1/knowledge"
DEFAULT_BASE = "默认知识库"
LOCAL_REASON = "本地知识库仅在本机检索，不调用云端模型"

REVIEWER_EMAIL = "reviewer@idca.local"
ADMIN_EMAIL = "admin@idca.local"
AUDITOR_EMAIL = "auditor@idca.local"
OUTSIDER_EMAIL = "outsider@idca.local"

_USER_IDS: dict[str, str] = {}


# ---------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def ws_root(tmp_path, monkeypatch):
    """每个用例独立的 IDCA_KNOWLEDGE_ROOT（tmp_path/knowledge），并清 get_settings 缓存。"""

    root = tmp_path / "knowledge"
    monkeypatch.setenv("IDCA_KNOWLEDGE_ROOT", str(root))
    get_settings.cache_clear()
    yield root
    get_settings.cache_clear()


async def _reset_knowledge_state() -> None:
    """清空测试库里的知识库相关表：每个用例从干净的本地登记 / 云端副本 / 笔记开始。"""

    await init_db()
    async with get_session_factory()() as db:
        for model in (
            KnowledgeQaRecord,
            KnowledgeChunk,
            KnowledgeNoteRevision,
            KnowledgeNote,
            KnowledgeBase,
            KnowledgeLocalBase,
        ):
            await db.execute(delete(model))
        await db.commit()


@pytest_asyncio.fixture(autouse=True)
async def _clean_knowledge_tables():
    await _reset_knowledge_state()
    yield
    await _reset_knowledge_state()


def _h(token: str) -> dict[str, str]:
    return auth_header(token)


def _uniq(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8]}"


async def _user_id(email: str) -> str:
    if email not in _USER_IDS:
        async with get_session_factory()() as db:
            value = await db.scalar(select(User.id).where(User.email == email))
            assert value, email
            _USER_IDS[email] = str(value)
    return _USER_IDS[email]


async def _account_dir(root: Path, email: str, tenant_id: str = TENANT_A) -> Path:
    return root / tenant_id / await _user_id(email)


async def _get_bases(client, token: str) -> dict:
    response = await client.get(f"{WS}/bases", headers=_h(token))
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _default_base(client, token: str) -> dict:
    data = await _get_bases(client, token)
    for item in data["items"]:
        if item["name"] == DEFAULT_BASE:
            return item
    raise AssertionError(f"未找到默认知识库：{[item['name'] for item in data['items']]}")


async def _base_by_id(client, token: str, base_id: str) -> dict:
    data = await _get_bases(client, token)
    for item in data["items"]:
        if item["id"] == base_id:
            return item
    raise AssertionError(f"未找到分知识库 {base_id}")


async def _create_base(
    client,
    token: str,
    name: str | None = None,
    *,
    description: str = "",
    sync_enabled: bool = False,
) -> dict:
    response = await client.post(
        f"{WS}/bases",
        json={
            "name": name or _uniq("分库"),
            "description": description,
            "sync_enabled": sync_enabled,
        },
        headers=_h(token),
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _create_note(client, token: str, base_id: str, **fields) -> dict:
    response = await client.post(
        f"{WS}/bases/{base_id}/notes", json=fields, headers=_h(token)
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _list_notes(client, token: str, base_id: str, **params) -> dict:
    response = await client.get(
        f"{WS}/bases/{base_id}/notes", params=params, headers=_h(token)
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _get_note(client, token: str, base_id: str, note_id: str) -> dict:
    response = await client.get(
        f"{WS}/bases/{base_id}/notes/{note_id}", headers=_h(token)
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _audit_for_base(base_id: str, *, tenant_id: str = TENANT_A) -> list[AuditLog]:
    async with get_session_factory()() as db:
        rows = list(
            await db.scalars(
                select(AuditLog)
                .where(AuditLog.tenant_id == tenant_id)
                .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
            )
        )
    return [row for row in rows if (row.detail or {}).get("base_id") == base_id]


async def _cloud_counts(kb_id: str) -> tuple[int, int, int, int]:
    """返回云端副本 (base, notes, chunks, revisions) 行数。"""

    async with get_session_factory()() as db:
        base = await db.scalar(
            select(func.count())
            .select_from(KnowledgeBase)
            .where(KnowledgeBase.id == kb_id)
        )
        notes = await db.scalar(
            select(func.count())
            .select_from(KnowledgeNote)
            .where(KnowledgeNote.kb_id == kb_id)
        )
        chunks = await db.scalar(
            select(func.count())
            .select_from(KnowledgeChunk)
            .where(KnowledgeChunk.kb_id == kb_id)
        )
        revisions = await db.scalar(
            select(func.count())
            .select_from(KnowledgeNoteRevision)
            .where(KnowledgeNoteRevision.kb_id == kb_id)
        )
    return int(base or 0), int(notes or 0), int(chunks or 0), int(revisions or 0)


async def _old_create_base(
    client, token: str, name: str, description: str = ""
) -> dict:
    """用旧云端 API 预置知识库（模拟升级前的历史数据）。"""

    response = await client.post(
        f"{OLD}/bases",
        json={"name": name, "description": description},
        headers=_h(token),
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _old_create_note(client, token: str, kb_id: str, **fields) -> dict:
    response = await client.post(
        f"{OLD}/bases/{kb_id}/notes", json=fields, headers=_h(token)
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _cloud_notes(kb_id: str) -> list[KnowledgeNote]:
    async with get_session_factory()() as db:
        return list(
            await db.scalars(
                select(KnowledgeNote)
                .where(KnowledgeNote.kb_id == kb_id)
                .order_by(KnowledgeNote.title.asc(), KnowledgeNote.id.asc())
            )
        )


async def _cloud_chunks(kb_id: str) -> list[KnowledgeChunk]:
    async with get_session_factory()() as db:
        return list(
            await db.scalars(
                select(KnowledgeChunk)
                .where(KnowledgeChunk.kb_id == kb_id)
                .order_by(KnowledgeChunk.note_id.asc(), KnowledgeChunk.chunk_index.asc())
            )
        )


async def _local_base_rows(tenant_id: str = TENANT_A) -> list[KnowledgeLocalBase]:
    async with get_session_factory()() as db:
        return list(
            await db.scalars(
                select(KnowledgeLocalBase).where(
                    KnowledgeLocalBase.tenant_id == tenant_id
                )
            )
        )


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _frontmatter_text(raw: str) -> str:
    assert raw.startswith("---\n"), raw[:40]
    end = raw.index("\n---\n", 4)
    return raw[4:end] + "\n"


# ---------------------------------------------------------------------------
# 0. 纯函数：frontmatter / 标题 / 文件名 / 本地 note id
# ---------------------------------------------------------------------------


def test_local_frontmatter_pure_helpers():
    # 普通标题不写 title；tags → aliases → extra → title 顺序
    raw = local_frontmatter.render_note_text(
        title="合规指引",
        stem="合规指引",
        content="# 正文\n\nhello\n",
        tags=["合规", "隐私"],
        aliases=["指引"],
        extra={"author": "张三", "year": 2026},
    )
    assert raw.startswith(
        "---\ntags:\n- 合规\n- 隐私\naliases:\n- 指引\nauthor: 张三\nyear: 2026\n---\n\n"
    )
    assert "title:" not in _frontmatter_text(raw)
    parsed = local_frontmatter.parse_note_text(raw)
    assert parsed.title is None
    assert parsed.tags == ["合规", "隐私"] and parsed.aliases == ["指引"]
    assert parsed.extra_frontmatter == "author: 张三\nyear: 2026\n"
    assert parsed.body == "# 正文\n\nhello\n"

    # 标题与 stem 不同 → 写 title；保留名 / 隐藏名 / 尾部点空格
    assert local_frontmatter.file_stem_for_title("CON") == "_CON"
    assert local_frontmatter.file_stem_for_title("nul.txt") == "_nul.txt"
    assert local_frontmatter.file_stem_for_title(".hidden") == "_.hidden"
    assert local_frontmatter.file_stem_for_title("标题.") == "标题"
    reserved = local_frontmatter.render_note_text(
        title="CON", stem="_CON", content="正文"
    )
    assert "title: CON\n" in reserved
    assert local_frontmatter.parse_note_text(reserved).title == "CON"
    assert local_frontmatter.parse_note_text(reserved).body == "正文"

    # 空正文带 frontmatter；正文以换行开头也能精确往返
    no_content = local_frontmatter.render_note_text(
        title="A", stem="A", content="", tags=["t"]
    )
    assert no_content == "---\ntags:\n- t\n---\n"
    assert local_frontmatter.parse_note_text(no_content).body == ""
    leading = local_frontmatter.render_note_text(
        title="A", stem="A", content="\n\n 缩进正文\n", tags=["t"]
    )
    assert local_frontmatter.parse_note_text(leading).body == "\n\n 缩进正文\n"

    # tags / aliases 接受单个字符串或列表；保留键不进入 extra
    single = "---\ntags: 合规\naliases: 别名一\nowner: 李四\n---\n\n正文"
    parsed_single = local_frontmatter.parse_note_text(single)
    assert parsed_single.tags == ["合规"]
    assert parsed_single.aliases == ["别名一"]
    assert parsed_single.extra_frontmatter == "owner: 李四\n"
    assert parsed_single.body == "正文"

    # YAML 解析失败 / 非映射 / 无结束分隔符 → 整份文件当正文，不崩溃
    for broken in (
        "---\ntags: [未闭合\n---\n\n正文",
        "---\n- 列表\n- 不是映射\n---\n正文",
        "---\ntags: [a]\n没有结束分隔符\n正文",
    ):
        parsed_broken = local_frontmatter.parse_note_text(broken)
        assert parsed_broken.title is None and parsed_broken.tags == []
        assert parsed_broken.body == broken

    # BOM / CRLF：正文换行统一为 LF
    crlf = "\ufeff---\ntitle: 真标题\ntags:\n- 合规\n---\r\n\r\n第一行\r\n第二行\r\n"
    parsed_crlf = local_frontmatter.parse_note_text(crlf)
    assert parsed_crlf.title == "真标题"
    assert parsed_crlf.body == "第一行\n第二行\n"

    # 非法 frontmatter title → None（读取时回退文件名）
    bad_title = local_frontmatter.parse_note_text(
        "---\ntitle: 'bad/title'\n---\n正文"
    )
    assert bad_title.title is None

    # 外部非法文件名 stem → 清洗 / 截断为合法标题
    assert local_frontmatter.title_from_stem("a:b?c") == "abc"
    assert local_frontmatter.title_from_stem("   ") == "未命名笔记"
    assert len(local_frontmatter.title_from_stem("x" * 300)) == 120

    # note id：local:<base_id>:<base64url(rel_without_ext)>（无 padding，可还原）
    import base64

    note_id = local_store.note_id_for("base-1", "子目录/另一篇")
    prefix = "local:base-1:"
    assert note_id.startswith(prefix)
    token = note_id[len(prefix) :]
    assert "=" not in token and "+" not in token and "/" not in token
    padded = token + "=" * (-len(token) % 4)
    assert base64.urlsafe_b64decode(padded).decode("utf-8") == "子目录/另一篇"

    # 目录名清洗
    assert local_store.sanitize_dir_name("a/b:c") == "a_b_c"
    assert local_store.sanitize_dir_name("CON") == "_CON"
    assert local_store.sanitize_dir_name("..") == "知识库"
    assert local_store.sanitize_dir_name(".hidden") == "_.hidden"
    assert local_store.sanitize_dir_name("node_modules") == "node_modules-base"
    assert len(local_store.sanitize_dir_name("长" * 300)) == 120


# ---------------------------------------------------------------------------
# 1. 认证、meta、默认分知识库、账号目录隔离
# ---------------------------------------------------------------------------


async def test_auth_meta_and_default_base(ws_root, client, tokens):
    # 未登录一律 401，且响应体不泄露根路径
    client.cookies.clear()  # tokens fixture 登录时会写入 httpOnly Cookie
    unauth = [
        ("get", f"{WS}/meta", None),
        ("get", f"{WS}/bases", None),
        ("post", f"{WS}/bases", {"name": "x"}),
        ("patch", f"{WS}/bases/any", {"name": "x"}),
        ("delete", f"{WS}/bases/any", None),
        ("post", f"{WS}/bases/any/sync", None),
        ("post", f"{WS}/bases/any/pull", None),
        ("get", f"{WS}/bases/any/notes", None),
        ("post", f"{WS}/bases/any/notes", {"title": "x"}),
        ("post", f"{WS}/bases/any/notes/import", {"notes": [{"title": "x"}]}),
        ("get", f"{WS}/bases/any/notes/n1", None),
        ("put", f"{WS}/bases/any/notes/n1", {"content": "x"}),
        ("delete", f"{WS}/bases/any/notes/n1", None),
        ("get", f"{WS}/bases/any/search", None),
        ("post", f"{WS}/bases/any/ask", {"question": "x"}),
    ]
    for method, url, body in unauth:
        params = {"q": "x"} if url.endswith("/search") else None
        response = await client.request(
            method.upper(), url, json=body, params=params
        )
        assert response.status_code == 401, (method, url, response.status_code, response.text)
        assert str(ws_root) not in response.text
        assert response.json()["data"] is None

    # 首访 meta：自动建账号目录与默认分知识库
    response = await client.get(f"{WS}/meta", headers=_h(tokens["reviewer"]))
    assert response.status_code == 200, response.text
    meta = response.json()["data"]
    account = await _account_dir(ws_root, REVIEWER_EMAIL)
    assert meta["root"] == str(ws_root.resolve())
    assert meta["account_dir"] == str(account.resolve())
    assert meta["storage_mode"] == "local-first"
    assert meta["default_base_name"] == DEFAULT_BASE
    assert meta["root_configured"] == str(ws_root)
    limits = meta["limits"]
    assert limits["max_notes_per_kb"] == 500
    assert limits["max_note_chars"] == 200000
    assert limits["max_kb_total_chars"] == 2000000
    assert limits["max_import_notes"] == 100
    assert limits["max_scan_depth"] == 8
    assert limits["max_scan_notes"] == 500
    assert limits["max_note_file_bytes"] == 1048576
    assert limits["max_bases_per_user"] == 50
    assert account.is_dir()
    assert (account / DEFAULT_BASE).is_dir()

    # GET bases：默认库（本地、不同步、空）
    data = await _get_bases(client, tokens["reviewer"])
    assert data["root"] == str(ws_root.resolve())
    assert data["account_dir"] == str(account.resolve())
    assert data["storage_mode"] == "local-first"
    assert data["default_base_name"] == DEFAULT_BASE
    assert data["synced_count"] == 0 and data["local_count"] == 1
    assert len(data["items"]) == 1
    base = data["items"][0]
    assert base["name"] == DEFAULT_BASE and base["dir_name"] == DEFAULT_BASE
    assert base["description"] == "" and base["sync_enabled"] is False
    assert base["last_synced_at"] is None and base["sync_error"] == ""
    assert base["note_count"] == 0 and base["char_count"] == 0
    assert base["created_at"] and base["updated_at"]
    assert str(account.resolve()) in base["id"] or base["id"]

    # 幂等：再次 GET 不重复建库
    again = await _get_bases(client, tokens["reviewer"])
    assert [item["id"] for item in again["items"]] == [base["id"]]
    assert len(list(account.iterdir())) == 1 and (account / DEFAULT_BASE).is_dir()

    # 同租户其它账号 / 跨租户账号各有独立账号目录与默认库
    for key, email, tenant in (
        ("auditor", AUDITOR_EMAIL, TENANT_A),
        ("outsider", OUTSIDER_EMAIL, TENANT_B),
    ):
        other = await _get_bases(client, tokens[key])
        other_account = await _account_dir(ws_root, email, tenant)
        assert other["account_dir"] == str(other_account.resolve())
        assert len(other["items"]) == 1
        assert other["items"][0]["id"] != base["id"]
        assert other["items"][0]["name"] == DEFAULT_BASE
        assert (other_account / DEFAULT_BASE).is_dir()
        # 自己的默认库为空，看不到 reviewer 的任何内容
        assert other["items"][0]["note_count"] == 0
    assert not (ws_root / TENANT_A / await _user_id(AUDITOR_EMAIL)).samefile(
        account
    )


# ---------------------------------------------------------------------------
# 2. 未登记目录自动登记；隐藏 / .trash / node_modules / 深度 / 大文件忽略
# ---------------------------------------------------------------------------


async def test_unregistered_dirs_hidden_trash_and_scan_guards(ws_root, client, tokens):
    token = tokens["reviewer"]
    account = await _account_dir(ws_root, REVIEWER_EMAIL)
    await _get_bases(client, token)  # 先 ensure：建默认库
    default_dir = account / DEFAULT_BASE

    # 根目录手工放入的未登记目录（不同步）
    manual = account / "手工项目"
    _write(
        manual / "计划.md",
        "---\ntags: [手工, 合规]\naliases: [项目计划]\nstatus: active\n---\n\n"
        "# 计划\n\n正文内容。\n",
    )
    _write(manual / "子目录" / "另一篇.markdown", "另一篇正文")
    _write(manual / "文件名.md", "---\ntitle: frontmatter 标题\n---\n\n正文")
    # 隐藏 / .trash / node_modules / 非 md / 过大文件 / 坏 YAML
    _write(manual / ".hidden.md", "隐藏文件")
    _write(manual / ".obsidian" / "x.md", "隐藏目录")
    _write(manual / "node_modules" / "pkg" / "readme.md", "依赖目录")
    _write(manual / "notes.txt", "不是 markdown")
    _write(manual / "超大.md", "x" * (1_048_576 + 10))
    _write(manual / "坏格式.md", "---\ntags: [未闭合\n---\n\n整份当正文")
    _write(manual / "空目录占位.txt", "占位")
    # 深度：8 层目录可扫描；第 9 层忽略
    deep_ok = manual.joinpath(*[f"d{i}" for i in range(1, 9)])
    _write(deep_ok / "第8层.md", "第8层正文")
    deep_skip = manual.joinpath(*[f"d{i}" for i in range(1, 10)])
    _write(deep_skip / "第9层.md", "第9层正文")
    # 根目录的裸文件不属于任何分知识库
    _write(account / "根目录裸文件.md", "不属于任何分库")
    # .trash 不参与登记 / 扫描
    _write(account / ".trash" / "旧库-20260101T000000Z" / "旧笔记.md", "回收站")
    # 默认库里的隐藏 / 临时文件忽略
    _write(default_dir / ".隐藏.md", "隐藏")
    _write(default_dir / ".临时.md.idca-tmp-abc", "临时文件")

    data = await _get_bases(client, token)
    names = [item["name"] for item in data["items"]]
    assert DEFAULT_BASE in names and "手工项目" in names
    assert ".trash" not in names and ".obsidian" not in names and "node_modules" not in names
    assert "根目录裸文件.md" not in names
    manual_base = next(item for item in data["items"] if item["name"] == "手工项目")
    assert manual_base["dir_name"] == "手工项目"
    assert manual_base["sync_enabled"] is False
    assert manual_base["description"] == ""
    # 扫描到：计划.md、子目录/另一篇.markdown、文件名.md、坏格式.md、第8层.md（共 5 篇）
    assert manual_base["note_count"] == 5, manual_base
    assert manual_base["char_count"] > 0
    assert data["synced_count"] == 0

    listed = await _list_notes(client, token, manual_base["id"])
    titles = {item["title"]: item for item in listed["items"]}
    assert set(titles) == {
        "计划",
        "另一篇",
        "frontmatter 标题",
        "坏格式",
        "第8层",
    }
    assert listed["total"] == 5
    plan = titles["计划"]
    assert plan["folder"] == ""
    assert plan["tags"] == ["手工", "合规"] and plan["aliases"] == ["项目计划"]
    assert titles["另一篇"]["folder"] == "子目录"
    assert titles["frontmatter 标题"]["folder"] == ""
    assert titles["第8层"]["folder"] == "/".join(f"d{i}" for i in range(1, 9))
    # 扫描顺序：按 folder、title 排序
    order = [(item["folder"], item["title"]) for item in listed["items"]]
    assert order == sorted(order, key=lambda pair: (pair[0].casefold(), pair[1].casefold()))

    # 坏 YAML：整份文件当正文；plan 的 extra_frontmatter 往返
    broken = await _get_note(client, token, manual_base["id"], titles["坏格式"]["id"])
    assert broken["content"].startswith("---\ntags: [未闭合\n---")
    assert broken["extra_frontmatter"] == ""
    plan_detail = await _get_note(client, token, manual_base["id"], plan["id"])
    assert plan_detail["extra_frontmatter"] == "status: active\n"
    assert plan_detail["content"] == "# 计划\n\n正文内容。\n"
    assert plan["id"].startswith(f"local:{manual_base['id']}:")
    # mtime UTC 与文件一致
    stat = (manual / "计划.md").stat()
    expected = datetime.fromtimestamp(stat.st_mtime, tz=UTC)
    assert abs((datetime.fromisoformat(plan["created_at"]) - expected).total_seconds()) < 1
    assert plan["version"] == 1

    # 再次列出：不再重复登记
    data2 = await _get_bases(client, token)
    manual_items = [item for item in data2["items"] if item["name"] == "手工项目"]
    assert len(manual_items) == 1 and manual_items[0]["id"] == manual_base["id"]
    rows = [row for row in await _local_base_rows() if row.name == "手工项目"]
    assert len(rows) == 1
    # 其它账号不受影响：仍只有自己的默认库
    other = await _get_bases(client, tokens["auditor"])
    assert [item["name"] for item in other["items"]] == [DEFAULT_BASE]


# ---------------------------------------------------------------------------
# 3. 本地笔记 CRUD：写盘 / frontmatter 往返 / 改名改写双链 / 移动 / 删除 / 校验
# ---------------------------------------------------------------------------


async def test_local_note_crud_frontmatter_rename_links(ws_root, client, tokens):
    token = tokens["reviewer"]
    base = await _default_base(client, token)
    base_id = base["id"]
    account = await _account_dir(ws_root, REVIEWER_EMAIL)
    base_dir = account / DEFAULT_BASE

    # 新建：tags / aliases / extra_frontmatter 往返
    note = await _create_note(
        client,
        token,
        base_id,
        title="合规指引",
        content="# 合规指引\n\n第二章 数据出境\n\n正文第一段。\n",
        tags=["合规", "#隐私", "合规"],
        aliases=["指引"],
        extra_frontmatter="author: 张三\nstatus: draft\n",
    )
    note_id = note["id"]
    assert note_id.startswith(f"local:{base_id}:")
    assert note["kb_id"] == base_id
    assert note["title"] == "合规指引" and note["folder"] == ""
    assert note["tags"] == ["合规", "隐私"] and note["aliases"] == ["指引"]
    assert note["extra_frontmatter"] == "author: 张三\nstatus: draft\n"
    assert note["content"] == "# 合规指引\n\n第二章 数据出境\n\n正文第一段。\n"
    assert note["char_count"] == len(note["content"])
    assert note["excerpt"] and note["version"] == 1
    assert note["backlinks"] == []
    path = base_dir / "合规指引.md"
    assert path.is_file()
    raw = _read(path)
    fm = _frontmatter_text(raw)
    assert "tags:\n- 合规\n- 隐私\n" in fm
    assert "aliases:\n- 指引\n" in fm
    assert "author: 张三\nstatus: draft\n" in fm
    assert "title:" not in fm
    assert raw.endswith("---\n\n# 合规指引\n\n第二章 数据出境\n\n正文第一段。\n")
    # 文件 mtime（UTC）与响应一致
    assert datetime.fromisoformat(note["updated_at"]).tzinfo is not None
    assert abs(
        (
            datetime.fromisoformat(note["updated_at"])
            - datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
        ).total_seconds()
    ) < 1

    # 第二篇：含 wikilink（#heading / |别名）与行内代码、围栏代码
    link_content = (
        "参见 [[合规指引#第二章|指引]] 和 [[合规指引]]。\n"
        "行内代码 `[[合规指引]]` 不改；\n"
        "```\n[[合规指引]]\n```\n"
        "未知链接 [[不存在的笔记]]。\n"
    )
    other = await _create_note(
        client, token, base_id, title="数据出境", content=link_content, folder="参考"
    )
    other_id = other["id"]
    assert other["folder"] == "参考"
    assert (base_dir / "参考" / "数据出境.md").is_file()
    assert [(link["title"], link["target_id"]) for link in other["links"]] == [
        ("合规指引", note_id),
        ("不存在的笔记", None),
    ]
    detail = await _get_note(client, token, base_id, note_id)
    assert len(detail["backlinks"]) == 1
    backlink = detail["backlinks"][0]
    assert backlink["note_id"] == other_id and backlink["title"] == "数据出境"
    assert "[[合规指引#第二章|指引]]" in backlink["context"]

    # 更新：改标题 + 改目录 + 改正文/标签/别名/extra；expected_version 被忽略
    response = await client.put(
        f"{WS}/bases/{base_id}/notes/{note_id}",
        json={
            "title": "合规指引v2",
            "folder": "法规/隐私",
            "content": "# 合规指引v2\n\n新版正文，链接 [[数据出境]]。\n",
            "tags": ["合规"],
            "aliases": ["新指引"],
            "extra_frontmatter": "author: 李四\n",
            "expected_version": 999,
        },
        headers=_h(token),
    )
    assert response.status_code == 200, response.text
    renamed = response.json()["data"]
    new_id = renamed["id"]
    assert new_id != note_id
    assert renamed["title"] == "合规指引v2" and renamed["folder"] == "法规/隐私"
    assert renamed["tags"] == ["合规"] and renamed["aliases"] == ["新指引"]
    assert renamed["extra_frontmatter"] == "author: 李四\n"
    assert "title:" not in _frontmatter_text(_read(base_dir / "法规" / "隐私" / "合规指引v2.md"))
    assert not (base_dir / "合规指引.md").exists()
    # 旧 id 立即失效（改名 / 移动后 id 会变）
    old_lookup = await client.get(
        f"{WS}/bases/{base_id}/notes/{note_id}", headers=_h(token)
    )
    assert old_lookup.status_code == 404
    assert renamed["links"] == [
        {"title": "数据出境", "target_id": other_id}
    ]
    # 第二篇中的 wikilink 被改写：保留 #heading / |别名，代码区不改
    other_after = await _get_note(client, token, base_id, other_id)
    assert other_after["content"] == (
        "参见 [[合规指引v2#第二章|指引]] 和 [[合规指引v2]]。\n"
        "行内代码 `[[合规指引]]` 不改；\n"
        "```\n[[合规指引]]\n```\n"
        "未知链接 [[不存在的笔记]]。\n"
    )
    assert other_after["links"][0]["target_id"] == new_id
    detail2 = await _get_note(client, token, base_id, new_id)
    assert [item["note_id"] for item in detail2["backlinks"]] == [other_id]
    assert "[[合规指引v2#第二章|指引]]" in detail2["backlinks"][0]["context"]

    # 仅移动（不改标题）：文件移动、空目录清理、id 变化、正文保留
    temp_note = await _create_note(
        client, token, base_id, title="临时笔记", folder="临时/子目录", content="临时正文"
    )
    moved_resp = await client.put(
        f"{WS}/bases/{base_id}/notes/{temp_note['id']}",
        json={"folder": ""},
        headers=_h(token),
    )
    assert moved_resp.status_code == 200, moved_resp.text
    moved = moved_resp.json()["data"]
    assert moved["folder"] == "" and moved["id"] != temp_note["id"]
    assert (base_dir / "临时笔记.md").is_file()
    assert not (base_dir / "临时").exists()
    assert moved["content"] == "临时正文"

    # Windows 保留名 / 隐藏名 / 尾部点：文件名加前缀，frontmatter 写 title，读取标题以 title 优先
    con = await _create_note(client, token, base_id, title="CON", content="保留名正文")
    assert con["title"] == "CON"
    assert con["id"].startswith(f"local:{base_id}:")
    assert (base_dir / "_CON.md").is_file()
    assert "title: CON\n" in _frontmatter_text(_read(base_dir / "_CON.md"))
    listed = await _list_notes(client, token, base_id)
    assert "CON" in [item["title"] for item in listed["items"]]
    # 再改名 CON → CON2：文件 CON2.md，不再需要 title
    con2_resp = await client.put(
        f"{WS}/bases/{base_id}/notes/{con['id']}",
        json={"title": "CON2"},
        headers=_h(token),
    )
    assert con2_resp.status_code == 200, con2_resp.text
    assert (base_dir / "CON2.md").is_file() and not (base_dir / "_CON.md").exists()
    assert _read(base_dir / "CON2.md") == "保留名正文"
    hidden_title = await _create_note(
        client, token, base_id, title=".hidden", content="隐藏标题正文"
    )
    assert hidden_title["title"] == ".hidden"
    assert (base_dir / "_.hidden.md").is_file()
    assert "title: .hidden\n" in _frontmatter_text(_read(base_dir / "_.hidden.md"))
    listed = await _list_notes(client, token, base_id)
    assert ".hidden" in [item["title"] for item in listed["items"]]

    # 校验：重名（不区分大小写）/ 非法标题 / 非法目录 / 隐藏目录 / extra YAML 非法 / 空更新
    before = len(list(base_dir.rglob("*.md")))
    for bad_body, fragment in (
        ({"title": "合规指引v2"}, "同名"),
        ({"title": "合规指引V2"}, "同名"),
        ({"title": "bad/title"}, "标题"),
        ({"title": "a:b"}, "标题"),
        ({"title": ""}, "标题"),
        ({"title": "x" * 121}, "标题"),
        ({"title": "目录校验", "folder": "../逃逸"}, "文件夹"),
        ({"title": "目录校验", "folder": "a/../b"}, "文件夹"),
        ({"title": "目录校验", "folder": ".hidden"}, "隐藏目录"),
        ({"title": "目录校验", "folder": "node_modules"}, "node_modules"),
        ({"title": "目录校验", "folder": "a/b/c/d/e/f/g"}, "层级"),
        ({"title": "目录校验", "extra_frontmatter": "a: [未闭合"}, "YAML"),
        ({"title": "目录校验", "extra_frontmatter": "- 列表\n- 不是映射"}, "键值映射"),
        ({"folder": "x"}, "标题"),
    ):
        resp = await client.post(
            f"{WS}/bases/{base_id}/notes", json=bad_body, headers=_h(token)
        )
        assert resp.status_code == 422, (bad_body, resp.status_code, resp.text)
        body = resp.json()
        if "code" in body:  # 领域层校验错误 = 1008；pydantic 缺字段 / 类型错误用 FastAPI 默认 422
            assert body["code"] == 1008
            assert fragment in body["message"], (bad_body, body["message"])
    assert len(list(base_dir.rglob("*.md"))) == before

    # PUT 校验：空更新 / 仅 expected_version / None 标题 / 重名（改到其他笔记标题）
    cur_id = new_id
    for bad_body in (
        {},
        {"expected_version": 3},
        {"title": None},
        {"title": "数据出境"},
        {"title": "bad\\title"},
        {"folder": ".trash"},
        {"tags": "不是列表"},
        {"extra_frontmatter": "a: ["},
        {"content": "x" * 200_001},
    ):
        resp = await client.put(
            f"{WS}/bases/{base_id}/notes/{cur_id}", json=bad_body, headers=_h(token)
        )
        assert resp.status_code == 422, (bad_body, resp.status_code, resp.text)

    # 目录冲突：目录链上是同名文件 → 422
    _write(base_dir / "阻塞文件", "不是目录")
    conflict = await client.post(
        f"{WS}/bases/{base_id}/notes",
        json={"title": "冲突笔记", "folder": "阻塞文件/子目录"},
        headers=_h(token),
    )
    assert conflict.status_code == 422 and "目录冲突" in conflict.json()["message"]

    # folder / tag 过滤 + 排序
    all_notes = await _list_notes(client, token, base_id)
    folders = {item["folder"] for item in all_notes["items"]}
    assert "" in folders and "法规/隐私" in folders and "参考" in folders
    root_only = await _list_notes(client, token, base_id, folder="")
    assert all(item["folder"] == "" for item in root_only["items"])
    assert "参考" not in [item["title"] for item in root_only["items"]]
    nested = await _list_notes(client, token, base_id, folder="法规/隐私")
    assert [item["title"] for item in nested["items"]] == ["合规指引v2"]
    tagged = await _list_notes(client, token, base_id, tag="#合规")
    assert [item["id"] for item in tagged["items"]] == [new_id]
    ordered = await _list_notes(client, token, base_id)
    order_keys = [
        (item["folder"].casefold(), item["title"].casefold())
        for item in ordered["items"]
    ]
    assert order_keys == sorted(order_keys)

    # 删除：文件删除、空目录清理、再查 404、重复删 404
    await _create_note(client, token, base_id, title="待删除", folder="将被清理/更深")
    to_delete = next(
        item
        for item in (await _list_notes(client, token, base_id))["items"]
        if item["title"] == "待删除"
    )
    del_resp = await client.delete(
        f"{WS}/bases/{base_id}/notes/{to_delete['id']}", headers=_h(token)
    )
    assert del_resp.status_code == 200 and del_resp.json()["data"] == {"deleted": True}
    assert not (base_dir / "将被清理").exists()
    missing = await client.get(
        f"{WS}/bases/{base_id}/notes/{to_delete['id']}", headers=_h(token)
    )
    assert missing.status_code == 404 and missing.json()["code"] == 2001
    again_del = await client.delete(
        f"{WS}/bases/{base_id}/notes/{to_delete['id']}", headers=_h(token)
    )
    assert again_del.status_code == 404

    # 外部的 .markdown 文件：只改内容时保留原路径与 id
    ext = base_dir / "外部笔记.markdown"
    _write(ext, "---\ntags:\n- 外部\n---\n\n外部正文")
    ext_item = next(
        item
        for item in (await _list_notes(client, token, base_id))["items"]
        if item["title"] == "外部笔记"
    )
    assert ext_item["tags"] == ["外部"]
    ext_resp = await client.put(
        f"{WS}/bases/{base_id}/notes/{ext_item['id']}",
        json={"content": "外部正文已更新"},
        headers=_h(token),
    )
    assert ext_resp.status_code == 200, ext_resp.text
    assert ext_resp.json()["data"]["id"] == ext_item["id"]
    assert ext.is_file() and "外部正文已更新" in _read(ext)
    # 外部文件 frontmatter title 优先于文件名
    ext_titled = base_dir / "英文文件名.md"
    _write(ext_titled, "---\ntitle: 中文标题\n---\n\n正文")
    listed = await _list_notes(client, token, base_id)
    assert "中文标题" in [item["title"] for item in listed["items"]]

    # 仅大小写不同的改名 / 目录变更（Windows 大小写不敏感）：实际文件 / 目录名对齐新大小写
    case_note = await _create_note(
        client, token, base_id, title="CaseNote", folder="FolderA", content="大小写正文"
    )
    assert (base_dir / "FolderA" / "CaseNote.md").is_file()
    case_resp = await client.put(
        f"{WS}/bases/{base_id}/notes/{case_note['id']}",
        json={"title": "casenote", "folder": "foldera"},
        headers=_h(token),
    )
    assert case_resp.status_code == 200, case_resp.text
    case_after = case_resp.json()["data"]
    assert case_after["title"] == "casenote" and case_after["folder"] == "foldera"
    assert case_after["id"] != case_note["id"]
    names = os.listdir(base_dir)
    assert "foldera" in names and "FolderA" not in names
    assert os.listdir(base_dir / "foldera") == ["casenote.md"]
    assert _read(base_dir / "foldera" / "casenote.md") == "大小写正文"
    listed = await _list_notes(client, token, base_id)
    case_items = [item for item in listed["items"] if item["id"] == case_after["id"]]
    assert len(case_items) == 1
    assert case_items[0]["title"] == "casenote" and case_items[0]["folder"] == "foldera"


# ---------------------------------------------------------------------------
# 4. 导入 / 搜索 / 本地摘录问答
# ---------------------------------------------------------------------------


async def test_import_search_and_local_ask(ws_root, client, tokens, monkeypatch):
    token = tokens["reviewer"]
    base = await _default_base(client, token)
    base_id = base["id"]
    account = await _account_dir(ws_root, REVIEWER_EMAIL)
    base_dir = account / DEFAULT_BASE

    await _create_note(client, token, base_id, title="已存在笔记", content="旧正文")

    # 批量导入：合法新建 / 非法 / 批内重复 / 已存在（overwrite=false）→ skipped
    payload = {
        "notes": [
            {
                "title": "隐私政策",
                "folder": "政策",
                "content": "# 隐私政策\n\n我们依据《个人信息保护法》处理个人信息。\n",
                "tags": ["隐私", "政策"],
                "aliases": ["隐私声明"],
                "extra_frontmatter": "version: 2\n",
            },
            {"title": "数据安全评估", "content": "开展数据出境安全评估并留存记录。"},
            {"title": "bad/title", "content": "标题非法"},
            {"content": "缺少标题"},
            "不是对象",
            {"title": "隐私政策", "content": "批内同名"},
            {"title": "已存在笔记", "content": "默认不覆盖"},
        ],
        "overwrite": False,
    }
    imported = await client.post(
        f"{WS}/bases/{base_id}/notes/import", json=payload, headers=_h(token)
    )
    assert imported.status_code == 200, imported.text
    result = imported.json()["data"]
    assert result["total"] == 7
    assert result["created_count"] == 2 and result["overwritten_count"] == 0
    assert [item["title"] for item in result["created"]] == ["隐私政策", "数据安全评估"]
    assert result["skipped_count"] == 5
    skipped_titles = [item["title"] for item in result["skipped"]]
    reasons = " | ".join(item["reason"] for item in result["skipped"])
    assert skipped_titles.count("隐私政策") == 1 and "批内" in reasons
    assert "已存在同名笔记" in reasons and "标题" in reasons and "缺少标题" in reasons
    assert "笔记格式不合法" in reasons
    policy_path = base_dir / "政策" / "隐私政策.md"
    assert policy_path.is_file()
    raw = _read(policy_path)
    assert "aliases:\n- 隐私声明\n" in _frontmatter_text(raw)
    assert "version: 2\n" in _frontmatter_text(raw)
    assert "# 隐私政策" in raw
    # 已存在笔记未被覆盖
    existing = next(
        item
        for item in (await _list_notes(client, token, base_id))["items"]
        if item["title"] == "已存在笔记"
    )
    assert existing["excerpt"].startswith("旧正文")
    # 磁盘上只新增 2 篇（已存在笔记 + 隐私政策 + 数据安全评估 = 3）
    assert len(list(base_dir.rglob("*.md"))) == 3

    # overwrite=true：覆盖同标题（含移动到新目录 / 改正文 / 换目录），批内重复仍 skipped；新标题新建
    overwrite_payload = {
        "notes": [
            {"title": "已存在笔记", "folder": "归档", "content": "新正文", "tags": ["更新"]},
            {"title": "隐私政策", "content": "覆盖后的隐私政策正文"},
            {"title": "隐私政策", "content": "重复批内条目"},
            {"title": "新导入笔记", "content": "新增内容", "folder": "政策"},
        ],
        "overwrite": True,
    }
    over = await client.post(
        f"{WS}/bases/{base_id}/notes/import", json=overwrite_payload, headers=_h(token)
    )
    assert over.status_code == 200, over.text
    over_result = over.json()["data"]
    assert over_result["total"] == 4
    assert over_result["created_count"] == 3 and over_result["overwritten_count"] == 2
    assert over_result["skipped_count"] == 1
    assert over_result["skipped"][0]["title"] == "隐私政策"
    assert "批内" in over_result["skipped"][0]["reason"]
    assert (base_dir / "归档" / "已存在笔记.md").is_file()
    overwritten_item = next(
        item for item in over_result["created"] if item["title"] == "已存在笔记"
    )
    assert overwritten_item["folder"] == "归档" and overwritten_item["tags"] == ["更新"]
    assert "新正文" in _read(base_dir / "归档" / "已存在笔记.md")
    policy_item = next(item for item in over_result["created"] if item["title"] == "隐私政策")
    assert policy_item["folder"] == ""  # 未传 folder → 根目录，文件从 政策/ 移出
    assert (base_dir / "隐私政策.md").is_file()
    assert not (base_dir / "政策" / "隐私政策.md").exists()
    assert "覆盖后的隐私政策正文" in _read(base_dir / "隐私政策.md")
    assert (base_dir / "政策" / "新导入笔记.md").is_file()
    assert len(list(base_dir.rglob("*.md"))) == 4
    # 被覆盖笔记的新旧 id 不同（移动导致）
    assert overwritten_item["id"] != existing["id"]

    # 导入参数边界：0 篇 / 101 篇 → 422
    empty = await client.post(
        f"{WS}/bases/{base_id}/notes/import", json={"notes": []}, headers=_h(token)
    )
    assert empty.status_code == 422
    too_many = await client.post(
        f"{WS}/bases/{base_id}/notes/import",
        json={"notes": [{"title": f"批量-{i}"} for i in range(101)]},
        headers=_h(token),
    )
    assert too_many.status_code == 422

    # 搜索：标题 / 别名 / 标签 / 正文
    note = await _create_note(
        client,
        token,
        base_id,
        title="数据出境合规指引",
        folder="法规",
        content="# 数据出境合规指引\n\n向境外提供个人信息应满足安全评估、标准合同等条件。\n",
        tags=["跨境", "合规"],
        aliases=["数据出境", "出境指引"],
    )
    search = await client.get(
        f"{WS}/bases/{base_id}/search",
        params={"q": "安全评估", "limit": 10},
        headers=_h(token),
    )
    assert search.status_code == 200, search.text
    search_data = search.json()["data"]
    assert search_data["query"] == "安全评估" and search_data["total"] >= 1
    hit = next(item for item in search_data["items"] if item["note_id"] == note["id"])
    assert hit["title"] == "数据出境合规指引" and hit["folder"] == "法规"
    assert hit["tags"] == ["跨境", "合规"] and hit["score"] > 0
    assert "安全评估" in hit["snippet"]

    # 仅别名命中（正文 / 标题 / 标签都不含查询词）
    alias_note = await _create_note(
        client,
        token,
        base_id,
        title="跨境传输操作手册",
        content="本手册说明内部流程与审批要求。",
        aliases=["数据出境"],
    )
    alias_search = await client.get(
        f"{WS}/bases/{base_id}/search",
        params={"q": "数据出境", "limit": 20},
        headers=_h(token),
    )
    alias_ids = [item["note_id"] for item in alias_search.json()["data"]["items"]]
    assert alias_note["id"] in alias_ids and note["id"] in alias_ids
    alias_hit = next(
        item for item in alias_search.json()["data"]["items"] if item["note_id"] == alias_note["id"]
    )
    # 输出 tags 是真实标签，不把别名混进 tags
    assert alias_hit["tags"] == []
    assert alias_hit["snippet"]

    # 仅标签命中
    tag_search = await client.get(
        f"{WS}/bases/{base_id}/search",
        params={"q": "跨境"},
        headers=_h(token),
    )
    tag_ids = [item["note_id"] for item in tag_search.json()["data"]["items"]]
    assert note["id"] in tag_ids
    # limit 截断但 total 是命中总数
    limited = await client.get(
        f"{WS}/bases/{base_id}/search",
        params={"q": "数据出境", "limit": 1},
        headers=_h(token),
    )
    limited_data = limited.json()["data"]
    assert len(limited_data["items"]) == 1
    assert limited_data["total"] == alias_search.json()["data"]["total"]
    # 无命中
    none = await client.get(
        f"{WS}/bases/{base_id}/search",
        params={"q": "量子纠缠火星殖民预算"},
        headers=_h(token),
    )
    assert none.json()["data"]["items"] == [] and none.json()["data"]["total"] == 0
    # 参数校验
    for bad_params in (
        {"q": ""},
        {"q": "   "},
        {"q": "x" * 201},
        {"q": "x", "limit": 0},
        {"q": "x", "limit": 31},
        {},
    ):
        bad = await client.get(
            f"{WS}/bases/{base_id}/search", params=bad_params, headers=_h(token)
        )
        assert bad.status_code == 422, bad_params

    # 本地摘录问答：不调用云端模型
    def _boom(*args, **kwargs):
        raise AssertionError("本地知识库问答不得调用云端模型")

    monkeypatch.setattr("idca.llm.build_llm_client", _boom)
    import idca.api.routers.knowledge as old_knowledge_router

    monkeypatch.setattr(old_knowledge_router, "build_llm_client", _boom)
    assert not hasattr(local_store, "build_llm_client")

    ask_resp = await client.post(
        f"{WS}/bases/{base_id}/ask",
        json={"question": "数据出境需要满足哪些条件？", "top_k": 5},
        headers=_h(token),
    )
    assert ask_resp.status_code == 200, ask_resp.text
    answer = ask_resp.json()["data"]
    assert answer["question"] == "数据出境需要满足哪些条件？"
    assert answer["status"] == "answered"
    assert answer["engine"] == "local-extractive"
    assert answer["model"] == ""
    assert answer["prompt_version"] == "local-rag-v1"
    assert answer["degraded_reason"] == LOCAL_REASON
    assert 1 <= len(answer["citations"]) <= 3
    assert answer["retrieved_count"] >= len(answer["citations"])
    citation = next(
        item for item in answer["citations"] if item["note_id"] == note["id"]
    )
    assert citation["note_title"] == "数据出境合规指引"
    assert citation["folder"] == "法规"
    assert citation["quote"] and citation["quote"] in note["content"]
    assert "原文摘录" in answer["answer"] or "《数据出境合规指引》" in answer["answer"]
    assert [item["index"] for item in answer["citations"]] == list(
        range(1, len(answer["citations"]) + 1)
    )

    # 无命中：insufficient，固定 engine / prompt_version / degraded_reason，不调用模型
    miss = await client.post(
        f"{WS}/bases/{base_id}/ask",
        json={"question": "量子纠缠与火星殖民的预算", "top_k": 3},
        headers=_h(token),
    )
    assert miss.status_code == 200, miss.text
    miss_data = miss.json()["data"]
    assert miss_data["status"] == "insufficient"
    assert miss_data["citations"] == [] and miss_data["retrieved_count"] == 0
    assert miss_data["engine"] == "local-extractive"
    assert miss_data["prompt_version"] == "local-rag-v1"
    assert miss_data["degraded_reason"] == LOCAL_REASON
    assert miss_data["model"] == ""
    assert "没有找到" in miss_data["answer"]

    # ask 参数校验
    for bad_body in (
        {"question": ""},
        {"question": "   "},
        {"question": "x" * 1001},
        {"question": "合法问题", "top_k": 0},
        {"question": "合法问题", "top_k": 11},
        {},
    ):
        bad = await client.post(
            f"{WS}/bases/{base_id}/ask", json=bad_body, headers=_h(token)
        )
        assert bad.status_code == 422, bad_body

    # 搜索不写审计；ask 写一条 knowledge_question_answered（只记元数据）
    before_audits = await _audit_for_base(base_id)
    before_ask = len(
        [row for row in before_audits if row.event == "knowledge_question_answered"]
    )
    assert before_ask == 2  # 上面两次 ask（命中 + 无命中）
    for q in ("安全评估", "跨境"):
        await client.get(
            f"{WS}/bases/{base_id}/search", params={"q": q}, headers=_h(token)
        )
    after_audits = await _audit_for_base(base_id)
    after_ask = len(
        [row for row in after_audits if row.event == "knowledge_question_answered"]
    )
    assert after_ask == before_ask
    assert len(after_audits) == len(before_audits)  # 搜索不写任何审计
    ask_rows = [row for row in after_audits if row.event == "knowledge_question_answered"]
    last = ask_rows[-1]
    assert last.detail["local"] is True and last.detail["base_id"] == base_id
    assert last.detail["engine"] == "local-extractive"
    assert last.detail["question_chars"] == len("量子纠缠与火星殖民的预算")
    serialized = json.dumps(last.detail, ensure_ascii=False)
    assert "量子纠缠与火星殖民的预算" not in serialized
    assert "安全评估" not in serialized


# ---------------------------------------------------------------------------
# 5. 同步生命周期：默认关闭 / 开启镜像 / 自动镜像 / 关闭删副本 / 重开重建 / 改名 / 失败重试 / 删除
# ---------------------------------------------------------------------------


async def test_sync_lifecycle_mirror_toggle_rename_failures_and_delete(
    ws_root, client, tokens, monkeypatch
):
    from idca.domains.knowledge.markdown import chunk_markdown

    token = tokens["reviewer"]
    account = await _account_dir(ws_root, REVIEWER_EMAIL)

    # 默认库（不同步）：本地新建不建云端副本
    default = await _default_base(client, token)
    await _create_note(client, token, default["id"], title="本地独有", content="不同步内容")
    assert await _cloud_counts(default["id"]) == (0, 0, 0, 0)
    assert (account / DEFAULT_BASE / "本地独有.md").is_file()

    # 新建分知识库并开启同步：同 id 云端副本 + 空库镜像
    synced = await _create_base(
        client, token, name="同步项目", description="同步说明", sync_enabled=True
    )
    sid = synced["id"]
    assert synced["sync_enabled"] is True and synced["sync_error"] == ""
    assert synced["last_synced_at"] is not None
    assert (account / "同步项目").is_dir()
    assert await _cloud_counts(sid) == (1, 0, 0, 0)
    async with get_session_factory()() as db:
        cloud_base = await db.get(KnowledgeBase, sid)
        assert cloud_base is not None
        assert cloud_base.name == "同步项目" and cloud_base.description == "同步说明"
        assert cloud_base.tenant_id == TENANT_A
        assert cloud_base.user_id == await _user_id(REVIEWER_EMAIL)

    # 本地新建 → 自动镜像（folder / tags / aliases / extra / chunks 与本地一致）
    first_synced_at = datetime.fromisoformat(synced["last_synced_at"])
    guide = await _create_note(
        client,
        token,
        sid,
        title="出境指引",
        folder="法规",
        content="# 出境指引\n\n数据出境应开展安全评估。\n",
        tags=["跨境"],
        aliases=["出境"],
        extra_frontmatter="owner: 合规部\n",
    )
    faq = await _create_note(
        client,
        token,
        sid,
        title="常见问题",
        content="参见 [[出境指引]] 了解安全评估。",
    )
    assert (account / "同步项目" / "法规" / "出境指引.md").is_file()
    by_title = {note.title: note for note in await _cloud_notes(sid)}
    assert set(by_title) == {"出境指引", "常见问题"}
    cloud_guide = by_title["出境指引"]
    cloud_guide_id = cloud_guide.id
    cloud_faq_id = by_title["常见问题"].id
    assert cloud_guide.folder == "法规" and cloud_guide.content == guide["content"]
    assert cloud_guide.tags == ["跨境"] and cloud_guide.aliases == ["出境"]
    assert cloud_guide.extra_frontmatter == "owner: 合规部\n" and cloud_guide.version == 1
    chunks = [c for c in await _cloud_chunks(sid) if c.note_id == cloud_guide_id]
    expected_chunks = chunk_markdown(guide["content"], note_title="出境指引")
    assert [c.content for c in chunks] == [p.content for p in expected_chunks]
    assert [c.heading for c in chunks] == [p.heading for p in expected_chunks]
    assert [c.chunk_index for c in chunks] == list(range(len(expected_chunks)))
    base_now = await _base_by_id(client, token, sid)
    assert base_now["note_count"] == 2
    assert base_now["char_count"] == len(guide["content"]) + len(faq["content"])
    assert datetime.fromisoformat(base_now["last_synced_at"]) >= first_synced_at

    # 本地更新 + 改名 + 移动：本地文件改名 + 同库双链改写；云端副本同步更新
    # （按标题 casefold 对账：改名 = 旧云端笔记删除 + 新标题新建）
    response = await client.put(
        f"{WS}/bases/{sid}/notes/{guide['id']}",
        json={
            "title": "出境合规指引",
            "folder": "制度/出境",
            "content": "# 出境合规指引\n\n最新版：数据出境应完成安全评估与标准合同。\n",
            "tags": ["跨境", "合规"],
        },
        headers=_h(token),
    )
    assert response.status_code == 200, response.text
    updated_guide = response.json()["data"]
    assert updated_guide["title"] == "出境合规指引" and updated_guide["folder"] == "制度/出境"
    assert (account / "同步项目" / "制度" / "出境" / "出境合规指引.md").is_file()
    assert not (account / "同步项目" / "法规" / "出境指引.md").exists()
    faq_now = await _get_note(client, token, sid, faq["id"])
    assert faq_now["content"] == "参见 [[出境合规指引]] 了解安全评估。"
    by_title = {note.title: note for note in await _cloud_notes(sid)}
    assert set(by_title) == {"出境合规指引", "常见问题"}
    cloud_guide = by_title["出境合规指引"]
    # 对账按标题 casefold 匹配：本地改名后，旧云端笔记（旧标题）删除、新标题新建
    assert cloud_guide.id != cloud_guide_id
    renamed_cloud_guide_id = cloud_guide.id
    assert cloud_guide.folder == "制度/出境"
    assert cloud_guide.content == updated_guide["content"]
    assert cloud_guide.tags == ["跨境", "合规"] and cloud_guide.version == 1
    cloud_faq = by_title["常见问题"]
    assert cloud_faq.id == cloud_faq_id
    assert cloud_faq.content == "参见 [[出境合规指引]] 了解安全评估。"
    async with get_session_factory()() as db:
        old_rev_count = await db.scalar(
            select(func.count())
            .select_from(KnowledgeNoteRevision)
            .where(
                KnowledgeNoteRevision.kb_id == sid,
                KnowledgeNoteRevision.note_id == cloud_guide_id,
            )
        )
        old_chunk_count = await db.scalar(
            select(func.count())
            .select_from(KnowledgeChunk)
            .where(KnowledgeChunk.note_id == cloud_guide_id)
        )
    assert int(old_rev_count or 0) == 0 and int(old_chunk_count or 0) == 0
    chunks = [c for c in await _cloud_chunks(sid) if c.note_id == renamed_cloud_guide_id]
    assert "最新版" in "".join(c.content for c in chunks)

    # 本地删除 → 云端同步删除（chunks / revisions 一并清理）
    del_resp = await client.delete(
        f"{WS}/bases/{sid}/notes/{faq['id']}", headers=_h(token)
    )
    assert del_resp.status_code == 200 and del_resp.json()["data"] == {"deleted": True}
    assert not (account / "同步项目" / "常见问题.md").exists()
    assert {note.title for note in await _cloud_notes(sid)} == {"出境合规指引"}
    async with get_session_factory()() as db:
        faq_chunks = await db.scalar(
            select(func.count())
            .select_from(KnowledgeChunk)
            .where(KnowledgeChunk.note_id == cloud_faq_id)
        )
        faq_revs = await db.scalar(
            select(func.count())
            .select_from(KnowledgeNoteRevision)
            .where(KnowledgeNoteRevision.note_id == cloud_faq_id)
        )
    assert int(faq_chunks or 0) == 0 and int(faq_revs or 0) == 0

    # 导入 → 写文件后对账一次：新建的进入云端，skipped 不进入
    imported = await client.post(
        f"{WS}/bases/{sid}/notes/import",
        json={
            "notes": [
                {"title": "制度文件", "folder": "制度", "content": "制度正文", "tags": ["制度"]},
                {"title": "记录表", "content": "记录表正文"},
                {"title": "bad/title", "content": "非法"},
            ]
        },
        headers=_h(token),
    )
    assert imported.status_code == 200, imported.text
    imp = imported.json()["data"]
    assert imp["created_count"] == 2 and imp["skipped_count"] == 1
    assert {note.title for note in await _cloud_notes(sid)} == {
        "出境合规指引",
        "制度文件",
        "记录表",
    }
    chunk_contents = [c.content for c in await _cloud_chunks(sid)]
    assert "制度正文" in chunk_contents and "记录表正文" in chunk_contents

    # 外部手工改文件 / 增删：云端尚未感知；「立即同步」以本地为源对账
    _write(
        account / "同步项目" / "制度" / "出境" / "出境合规指引.md",
        "---\ntags:\n- 跨境\n---\n\n外部修改后的正文。\n",
    )
    _write(account / "同步项目" / "外部新增.md", "外部新增正文")
    (account / "同步项目" / "记录表.md").unlink()
    assert "外部修改后的正文。" not in "".join(
        note.content for note in await _cloud_notes(sid)
    )
    sync_resp = await client.post(f"{WS}/bases/{sid}/sync", headers=_h(token))
    assert sync_resp.status_code == 200, sync_resp.text
    sync_data = sync_resp.json()["data"]
    assert sync_data["sync_error"] == "" and sync_data["last_synced_at"] is not None
    by_title = {note.title: note for note in await _cloud_notes(sid)}
    assert set(by_title) == {"出境合规指引", "制度文件", "外部新增"}
    assert by_title["出境合规指引"].content == "外部修改后的正文。\n"
    assert by_title["出境合规指引"].tags == ["跨境"]
    assert by_title["外部新增"].content == "外部新增正文"
    sync_audits = [
        row
        for row in await _audit_for_base(sid)
        if row.event == "knowledge_base_updated"
        and row.detail.get("action") == "sync"
        and row.detail.get("ok") is True
    ]
    assert sync_audits[-1].detail["created"] == 1
    assert sync_audits[-1].detail["updated"] == 1
    assert sync_audits[-1].detail["deleted"] == 1
    assert sync_audits[-1].detail["unchanged"] >= 1
    # 幂等：再次 sync 无变化
    sync_again = await client.post(f"{WS}/bases/{sid}/sync", headers=_h(token))
    assert sync_again.status_code == 200
    idle_audit = [
        row
        for row in await _audit_for_base(sid)
        if row.event == "knowledge_base_updated"
        and row.detail.get("action") == "sync"
        and row.detail.get("ok") is True
    ][-1]
    assert idle_audit.detail["created"] == 0
    assert idle_audit.detail["updated"] == 0
    assert idle_audit.detail["deleted"] == 0

    # 同步失败：不回滚本地文件；记录 sync_error；手动 sync 抛 502 / 1013
    original_mirror = local_store._mirror_to_cloud

    async def _boom(*args, **kwargs):
        raise RuntimeError("模拟云端不可用")

    monkeypatch.setattr(local_store, "_mirror_to_cloud", _boom)
    before_fail = await _base_by_id(client, token, sid)
    failed = await client.post(f"{WS}/bases/{sid}/sync", headers=_h(token))
    assert failed.status_code == 502, failed.text
    assert failed.json()["code"] == 1013
    assert "同步失败" in failed.json()["message"]
    after_fail = await _base_by_id(client, token, sid)
    assert "模拟云端不可用" in after_fail["sync_error"]
    assert after_fail["last_synced_at"] == before_fail["last_synced_at"]
    assert (account / "同步项目" / "外部新增.md").is_file()
    fail_audits = [
        row
        for row in await _audit_for_base(sid)
        if row.event == "knowledge_base_updated"
        and row.detail.get("action") == "sync"
        and row.detail.get("ok") is False
    ]
    assert fail_audits and fail_audits[-1].detail["synced"] is False

    # 本地写接口仍成功；记录 sync_error；云端暂未收到
    await _create_note(client, token, sid, title="失败期间新增", content="本地照常保存")
    assert (account / "同步项目" / "失败期间新增.md").is_file()
    state = await _base_by_id(client, token, sid)
    assert state["sync_error"] != "" and state["note_count"] == 4
    assert "失败期间新增" not in {note.title for note in await _cloud_notes(sid)}

    # 重试恢复：清 sync_error，补推本地新增
    monkeypatch.setattr(local_store, "_mirror_to_cloud", original_mirror)
    retry = await client.post(f"{WS}/bases/{sid}/sync", headers=_h(token))
    assert retry.status_code == 200, retry.text
    retry_data = retry.json()["data"]
    assert retry_data["sync_error"] == "" and retry_data["last_synced_at"] is not None
    assert "失败期间新增" in {note.title for note in await _cloud_notes(sid)}

    # PATCH 开启同步时镜像失败：接口 200，sync_enabled=true 且带 sync_error；之后手动 sync 可恢复
    local_base = await _create_base(client, token, name="开启失败重试")
    await _create_note(client, token, local_base["id"], title="待同步笔记", content="开启后应上云")
    monkeypatch.setattr(local_store, "_mirror_to_cloud", _boom)
    enable_failed = await client.patch(
        f"{WS}/bases/{local_base['id']}", json={"sync_enabled": True}, headers=_h(token)
    )
    assert enable_failed.status_code == 200, enable_failed.text
    enable_data = enable_failed.json()["data"]
    assert enable_data["sync_enabled"] is True and enable_data["sync_error"] != ""
    assert enable_data["last_synced_at"] is None
    assert (account / "开启失败重试" / "待同步笔记.md").is_file()
    assert await _cloud_counts(local_base["id"]) == (0, 0, 0, 0)
    monkeypatch.setattr(local_store, "_mirror_to_cloud", original_mirror)
    retry2 = await client.post(f"{WS}/bases/{local_base['id']}/sync", headers=_h(token))
    assert retry2.status_code == 200, retry2.text
    retry2_data = retry2.json()["data"]
    assert retry2_data["sync_error"] == "" and retry2_data["last_synced_at"] is not None
    assert (await _cloud_counts(local_base["id"]))[:2] == (1, 1)
    # 同步开启状态下改名：目录改名 + 云端副本名称同步（同 id）
    rename2 = await client.patch(
        f"{WS}/bases/{local_base['id']}",
        json={"name": "开启失败重试改名"},
        headers=_h(token),
    )
    assert rename2.status_code == 200, rename2.text
    assert rename2.json()["data"]["dir_name"] == "开启失败重试改名"
    async with get_session_factory()() as db:
        renamed_cloud = await db.get(KnowledgeBase, local_base["id"])
        assert renamed_cloud is not None and renamed_cloud.name == "开启失败重试改名"
    assert {n.title for n in await _cloud_notes(local_base["id"])} == {"待同步笔记"}

    # 关闭同步：删除云端副本（notes / chunks / revisions / base），本地文件保留
    pre_disable = await _cloud_counts(sid)
    assert pre_disable[:2] == (1, 4)
    disable = await client.patch(
        f"{WS}/bases/{sid}", json={"sync_enabled": False}, headers=_h(token)
    )
    assert disable.status_code == 200, disable.text
    disabled = disable.json()["data"]
    assert disabled["sync_enabled"] is False
    assert disabled["last_synced_at"] is None and disabled["sync_error"] == ""
    assert disabled["note_count"] == 4 and disabled["char_count"] > 0
    assert await _cloud_counts(sid) == (0, 0, 0, 0)
    assert (account / "同步项目" / "外部新增.md").is_file()
    assert (account / "同步项目" / "失败期间新增.md").is_file()
    disable_audit = [
        row
        for row in await _audit_for_base(sid)
        if row.event == "knowledge_base_updated"
        and row.detail.get("sync_enabled_changed") is True
    ][-1]
    assert disable_audit.detail["cloud_deleted"] is True
    assert disable_audit.detail["sync_enabled"] is False
    assert disable_audit.detail["cloud_notes_deleted"] == pre_disable[1]
    assert disable_audit.detail["cloud_chunks_deleted"] == pre_disable[2]
    assert disable_audit.detail["cloud_revisions_deleted"] == pre_disable[3]

    # 关闭状态下本地新增不同步；重新开启 → 重建云端副本并全量镜像
    await _create_note(client, token, sid, title="关闭后新增", content="本地新增，不上云")
    assert await _cloud_counts(sid) == (0, 0, 0, 0)
    reenable = await client.patch(
        f"{WS}/bases/{sid}", json={"sync_enabled": True}, headers=_h(token)
    )
    assert reenable.status_code == 200, reenable.text
    re_data = reenable.json()["data"]
    assert re_data["sync_enabled"] is True
    assert re_data["sync_error"] == "" and re_data["last_synced_at"] is not None
    assert (await _cloud_counts(sid))[:2] == (1, 5)
    assert {note.title for note in await _cloud_notes(sid)} == {
        "出境合规指引",
        "制度文件",
        "外部新增",
        "失败期间新增",
        "关闭后新增",
    }

    # 改名分知识库：目录改名 + 云端副本名 / 说明同步（同 id）
    rename = await client.patch(
        f"{WS}/bases/{sid}",
        json={"name": "同步项目改名", "description": "改名后的说明"},
        headers=_h(token),
    )
    assert rename.status_code == 200, rename.text
    renamed = rename.json()["data"]
    assert renamed["id"] == sid and renamed["name"] == "同步项目改名"
    assert renamed["dir_name"] == "同步项目改名"
    assert renamed["description"] == "改名后的说明"
    assert renamed["note_count"] == 5 and renamed["sync_enabled"] is True
    assert not (account / "同步项目").exists()
    assert (account / "同步项目改名" / "关闭后新增.md").is_file()
    async with get_session_factory()() as db:
        cloud_base = await db.get(KnowledgeBase, sid)
        assert cloud_base is not None
        assert cloud_base.name == "同步项目改名"
        assert cloud_base.description == "改名后的说明"
    assert {note.title for note in await _cloud_notes(sid)} == {
        "出境合规指引",
        "制度文件",
        "外部新增",
        "失败期间新增",
        "关闭后新增",
    }
    rename_audit = [
        row
        for row in await _audit_for_base(sid)
        if row.event == "knowledge_base_updated"
        and row.detail.get("name_changed") is True
    ][-1]
    assert rename_audit.detail["dir_renamed"] is True
    assert rename_audit.detail["name_changed"] is True

    # 分知识库校验：非法名称 / 说明 / 重名 / 空更新 / 未知 id / 未开启同步
    for bad in (
        {"name": ""},
        {"name": "   "},
        {"name": "x" * 61},
        {"name": "bad\nname"},
        {"name": "新库", "description": "d" * 201},
    ):
        r = await client.post(f"{WS}/bases", json=bad, headers=_h(token))
        assert r.status_code == 422, (bad, r.status_code, r.text)
    dup = await client.post(
        f"{WS}/bases", json={"name": "同步项目改名"}, headers=_h(token)
    )
    assert dup.status_code == 422 and "同名" in dup.json()["message"]
    for bad_patch in (
        {},
        {"name": None},
        {"name": " "},
        {"sync_enabled": None},
        {"name": "默认知识库"},
        {"description": "d" * 201},
    ):
        r = await client.patch(f"{WS}/bases/{sid}", json=bad_patch, headers=_h(token))
        assert r.status_code == 422, (bad_patch, r.status_code, r.text)
    for method, url, body in (
        ("patch", f"{WS}/bases/{uuid4()}", {"name": "x"}),
        ("delete", f"{WS}/bases/{uuid4()}", None),
        ("post", f"{WS}/bases/{uuid4()}/sync", None),
        ("post", f"{WS}/bases/{uuid4()}/pull", None),
    ):
        r = await client.request(method.upper(), url, json=body, headers=_h(token))
        assert r.status_code == 404, (method, url, r.status_code)
    local_only = await _create_base(client, token, name="仅本地不同步")
    r = await client.post(f"{WS}/bases/{local_only['id']}/sync", headers=_h(token))
    assert r.status_code == 422 and "未开启" in r.json()["message"]
    r = await client.post(f"{WS}/bases/{local_only['id']}/pull", headers=_h(token))
    assert r.status_code == 422 and "未开启" in r.json()["message"]

    # 删除同步分知识库：目录移入 .trash（保留文件），云端副本与本地行删除
    before_del_cloud = await _cloud_counts(sid)
    del_base = await client.delete(f"{WS}/bases/{sid}", headers=_h(token))
    assert del_base.status_code == 200 and del_base.json()["data"] == {"deleted": True}
    assert not (account / "同步项目改名").exists()
    trashed = [
        path
        for path in (account / ".trash").iterdir()
        if path.name.startswith("同步项目改名-")
    ]
    assert len(trashed) == 1 and trashed[0].is_dir()
    assert (trashed[0] / "关闭后新增.md").is_file()
    assert (trashed[0] / "制度" / "出境" / "出境合规指引.md").is_file()
    assert "外部修改后的正文。" in _read(trashed[0] / "制度" / "出境" / "出境合规指引.md")
    assert await _cloud_counts(sid) == (0, 0, 0, 0)
    listed_after = await _get_bases(client, token)
    assert sid not in [item["id"] for item in listed_after["items"]]
    assert ".trash" not in [item["dir_name"] for item in listed_after["items"]]
    del_audit = [
        row for row in await _audit_for_base(sid) if row.event == "knowledge_base_deleted"
    ][-1]
    assert del_audit.detail["notes_moved"] == 5
    assert del_audit.detail["cloud_deleted"] is True
    assert del_audit.detail["cloud_notes_deleted"] == before_del_cloud[1]
    assert del_audit.detail["cloud_chunks_deleted"] == before_del_cloud[2]
    assert del_audit.detail["cloud_revisions_deleted"] == before_del_cloud[3]
    assert del_audit.detail["trash"] is True and del_audit.detail["local"] is True
    for method, url, body in (
        ("get", f"{WS}/bases/{sid}/notes", None),
        ("patch", f"{WS}/bases/{sid}", {"name": "x"}),
        ("post", f"{WS}/bases/{sid}/sync", None),
        ("delete", f"{WS}/bases/{sid}", None),
    ):
        r = await client.request(method.upper(), url, json=body, headers=_h(token))
        assert r.status_code == 404, (method, url, r.status_code)

    # 删除仅本地分库：同样移入 .trash，无云端影响
    local_del = await _create_base(client, token, name="本地待删")
    await _create_note(client, token, local_del["id"], title="本地笔记", content="保留在回收站")
    r = await client.delete(f"{WS}/bases/{local_del['id']}", headers=_h(token))
    assert r.status_code == 200
    assert any(
        path.name.startswith("本地待删-") for path in (account / ".trash").iterdir()
    )
    assert await _cloud_counts(local_del["id"]) == (0, 0, 0, 0)
    del_audit2 = [
        row
        for row in await _audit_for_base(local_del["id"])
        if row.event == "knowledge_base_deleted"
    ][-1]
    assert del_audit2.detail["notes_moved"] == 1 and del_audit2.detail["cloud_deleted"] is False


# ---------------------------------------------------------------------------
# 6. 从云端恢复（pull）：同名覆盖 / 补回缺失 / 本地独有保留 / 校验
# ---------------------------------------------------------------------------


async def test_pull_restores_from_cloud(ws_root, client, tokens):
    token = tokens["reviewer"]
    account = await _account_dir(ws_root, REVIEWER_EMAIL)
    base = await _create_base(client, token, name="可恢复库", sync_enabled=True)
    bid = base["id"]
    bdir = account / "可恢复库"
    await _create_note(
        client,
        token,
        bid,
        title="笔记A",
        folder="制度",
        content="云端版本A",
        tags=["云端"],
        aliases=["A别名"],
        extra_frontmatter="source: cloud\n",
    )
    await _create_note(client, token, bid, title="笔记B", content="云端版本B")
    await _create_note(client, token, bid, title="笔记C", content="云端版本C")
    assert {n.title for n in await _cloud_notes(bid)} == {"笔记A", "笔记B", "笔记C"}

    # 本地偏离云端：A 被外部改写并移动到别的目录；B 被外部删除；新增本地独有 D
    (bdir / "制度" / "笔记A.md").unlink()
    _write(
        bdir / "本地目录" / "笔记A.md",
        "---\ntags:\n- 本地\n---\n\n本地版本A",
    )
    (bdir / "笔记B.md").unlink()
    _write(bdir / "本地独有D.md", "本地独有内容")
    assert {n.title for n in await _cloud_notes(bid)} == {"笔记A", "笔记B", "笔记C"}

    resp = await client.post(f"{WS}/bases/{bid}/pull", headers=_h(token))
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    # A / C 同名覆盖（C 内容一致也按云端重写），B 补回新建，D 本地独有保留
    assert data["created"] == 1 and data["overwritten"] == 2 and data["kept_local"] == 1
    assert data["base"]["id"] == bid and data["base"]["note_count"] == 4
    assert data["base"]["last_synced_at"] is not None
    assert data["base"]["sync_error"] == ""

    # 同名覆盖：A 回到云端 folder，正文 / 标签 / 别名 / extra 全部恢复；旧位置清理
    assert not (bdir / "本地目录").exists()
    a_raw = _read(bdir / "制度" / "笔记A.md")
    assert "云端版本A" in a_raw and "source: cloud\n" in a_raw
    assert "本地版本A" not in a_raw and "- 本地" not in a_raw
    # 补回缺失：B 重新出现
    assert _read(bdir / "笔记B.md") == "云端版本B"
    # 已有且一致：C 保留；本地独有：D 保留且未被推上云
    assert _read(bdir / "笔记C.md") == "云端版本C"
    assert _read(bdir / "本地独有D.md") == "本地独有内容"
    listed = await _list_notes(client, token, bid)
    by_title = {item["title"]: item for item in listed["items"]}
    assert set(by_title) == {"笔记A", "笔记B", "笔记C", "本地独有D"}
    assert by_title["笔记A"]["folder"] == "制度"
    assert by_title["笔记A"]["tags"] == ["云端"]
    assert by_title["笔记A"]["aliases"] == ["A别名"]
    detail_a = await _get_note(client, token, bid, by_title["笔记A"]["id"])
    assert detail_a["content"] == "云端版本A"
    assert detail_a["extra_frontmatter"] == "source: cloud\n"
    assert {n.title for n in await _cloud_notes(bid)} == {"笔记A", "笔记B", "笔记C"}

    # 审计：knowledge_base_updated + action=pull（只计数）
    pull_audits = [
        row
        for row in await _audit_for_base(bid)
        if row.event == "knowledge_base_updated" and row.detail.get("action") == "pull"
    ]
    assert len(pull_audits) == 1
    assert pull_audits[0].detail["created"] == 1
    assert pull_audits[0].detail["overwritten"] == 2
    assert pull_audits[0].detail["kept_local"] == 1
    assert "本地独有内容" not in json.dumps(pull_audits[0].detail, ensure_ascii=False)

    # 校验：仅本地（未开启同步）→ 422；未知 base → 404；云端副本缺失 → 422
    local_only = await _create_base(client, token, name="仅本地")
    r = await client.post(f"{WS}/bases/{local_only['id']}/pull", headers=_h(token))
    assert r.status_code == 422
    r = await client.post(f"{WS}/bases/{uuid4()}/pull", headers=_h(token))
    assert r.status_code == 404
    gone = await _create_base(client, token, name="云端已丢失", sync_enabled=True)
    async with get_session_factory()() as db:
        await db.execute(delete(KnowledgeBase).where(KnowledgeBase.id == gone["id"]))
        await db.commit()
    r = await client.post(f"{WS}/bases/{gone['id']}/pull", headers=_h(token))
    assert r.status_code == 422 and "云端副本不存在" in r.json()["message"]
    # sync 可以重建被清理的云端副本
    r = await client.post(f"{WS}/bases/{gone['id']}/sync", headers=_h(token))
    assert r.status_code == 200, r.text
    assert (await _cloud_counts(gone["id"]))[0] == 1


# ---------------------------------------------------------------------------
# 7. 旧云端知识库自动迁移为已同步分知识库
# ---------------------------------------------------------------------------


async def test_legacy_cloud_migration_to_synced_local_bases(ws_root, client, tokens):
    token = tokens["reviewer"]
    account = await _account_dir(ws_root, REVIEWER_EMAIL)

    # 预置旧云端知识库 + 笔记（folder / tags / aliases / extra / 双链 / 保留名标题）
    legacy_a = await _old_create_base(client, token, "旧库A", "旧说明A")
    legacy_b = await _old_create_base(client, token, "旧库B", "")
    aid, bid = legacy_a["id"], legacy_b["id"]
    await _old_create_note(
        client,
        token,
        aid,
        title="数据出境指引",
        folder="合规/出境",
        content="# 数据出境指引\n\n开展安全评估，参见 [[安全评估清单]]。\n",
        tags=["跨境", "合规"],
        aliases=["出境指引"],
        extra_frontmatter="owner: 合规部\nversion: 2\n",
    )
    await _old_create_note(
        client,
        token,
        aid,
        title="安全评估清单",
        folder="合规/出境",
        content="安全评估所需材料清单。",
    )
    await _old_create_note(client, token, aid, title="CON", content="保留名标题正文")
    await _old_create_note(
        client, token, aid, title="常见问题", content="常见问题解答。", tags=["FAQ"]
    )
    await _old_create_note(client, token, bid, title="仅一篇", content="旧库B唯一内容")
    assert not ws_root.exists()

    # 首次访问工作区：旧云端库迁移为已同步分知识库（同 id），不建默认库
    data = await _get_bases(client, token)
    assert data["synced_count"] == 2 and data["local_count"] == 0
    items = data["items"]
    by_id = {item["id"]: item for item in items}
    assert set(by_id) == {aid, bid}
    for cloud_base, desc, count in ((legacy_a, "旧说明A", 4), (legacy_b, "", 1)):
        item = by_id[cloud_base["id"]]
        assert item["name"] == cloud_base["name"] and item["description"] == desc
        assert item["sync_enabled"] is True and item["sync_error"] == ""
        assert item["last_synced_at"] is not None
        assert item["dir_name"] == cloud_base["name"]
        assert item["note_count"] == count
    assert DEFAULT_BASE not in [item["name"] for item in items]
    assert account.is_dir()

    # 文件存在、内容一致
    a_dir = account / "旧库A"
    guide_path = a_dir / "合规" / "出境" / "数据出境指引.md"
    assert guide_path.is_file()
    raw = _read(guide_path)
    fm = _frontmatter_text(raw)
    assert "tags:\n- 跨境\n- 合规\n" in fm
    assert "aliases:\n- 出境指引\n" in fm
    assert "owner: 合规部\nversion: 2\n" in fm
    assert "title:" not in fm
    assert raw.endswith("---\n\n# 数据出境指引\n\n开展安全评估，参见 [[安全评估清单]]。\n")
    con_path = a_dir / "_CON.md"
    assert con_path.is_file()
    assert "title: CON\n" in _frontmatter_text(_read(con_path))
    assert (a_dir / "合规" / "出境" / "安全评估清单.md").is_file()
    assert (a_dir / "常见问题.md").is_file()
    assert _read(account / "旧库B" / "仅一篇.md") == "旧库B唯一内容"

    # 云端副本保留不动（旧 API 仍可用；有 chunks、无新增 revisions）
    old_list = (await client.get(f"{OLD}/bases", headers=_h(token))).json()["data"]["items"]
    assert {item["id"] for item in old_list} >= {aid, bid}
    cloud_a = await _cloud_counts(aid)
    assert cloud_a[0] == 1 and cloud_a[1] == 4 and cloud_a[2] > 0 and cloud_a[3] == 0
    old_notes = (
        await client.get(f"{OLD}/bases/{aid}/notes", headers=_h(token))
    ).json()["data"]
    assert old_notes["total"] == 4
    assert await _cloud_counts(bid) == (1, 1, (await _cloud_counts(bid))[2], 0)

    # 本地笔记：标题 / 目录 / tags / aliases / extra / 双链 / 反链 与云端一致
    local_a_notes = await _list_notes(client, token, aid)
    assert local_a_notes["total"] == 4
    by_title = {item["title"]: item for item in local_a_notes["items"]}
    assert set(by_title) == {"数据出境指引", "安全评估清单", "CON", "常见问题"}
    guide = by_title["数据出境指引"]
    assert guide["folder"] == "合规/出境"
    assert guide["tags"] == ["跨境", "合规"] and guide["aliases"] == ["出境指引"]
    assert guide["links"] == [
        {"title": "安全评估清单", "target_id": by_title["安全评估清单"]["id"]}
    ]
    guide_detail = await _get_note(client, token, aid, guide["id"])
    assert guide_detail["content"] == "# 数据出境指引\n\n开展安全评估，参见 [[安全评估清单]]。\n"
    assert guide_detail["extra_frontmatter"] == "owner: 合规部\nversion: 2\n"
    checklist_detail = await _get_note(
        client, token, aid, by_title["安全评估清单"]["id"]
    )
    assert [item["note_id"] for item in checklist_detail["backlinks"]] == [guide["id"]]
    assert by_title["CON"]["folder"] == ""
    assert by_title["常见问题"]["tags"] == ["FAQ"]

    # 本地登记行：同 id / sync_enabled=True / dir_name 同名
    rows = {row.id: row for row in await _local_base_rows()}
    assert set(rows) == {aid, bid}
    assert rows[aid].sync_enabled is True and rows[aid].dir_name == "旧库A"
    assert rows[bid].sync_enabled is True and rows[bid].dir_name == "旧库B"

    # 不重复迁移：再次 list 结果一致、文件不重写、登记行不增
    guide_mtime = guide_path.stat().st_mtime_ns
    first_synced = {item["id"]: item["last_synced_at"] for item in items}
    data2 = await _get_bases(client, token)
    assert {item["id"] for item in data2["items"]} == {aid, bid}
    assert {item["id"]: item["last_synced_at"] for item in data2["items"]} == first_synced
    assert guide_path.stat().st_mtime_ns == guide_mtime
    assert {row.id for row in await _local_base_rows()} == {aid, bid}

    # 后续由旧 API 新建的云端库：下次 ensure 也会自动迁移（同 id、已同步、写 .md）
    legacy_c = await _old_create_base(client, token, "旧库C", "后建")
    await _old_create_note(client, token, legacy_c["id"], title="后建笔记", content="后建内容")
    data3 = await _get_bases(client, token)
    by_id3 = {item["id"]: item for item in data3["items"]}
    assert set(by_id3) == {aid, bid, legacy_c["id"]}
    assert by_id3[legacy_c["id"]]["sync_enabled"] is True
    assert (account / "旧库C" / "后建笔记.md").is_file()
    assert (await _cloud_counts(legacy_c["id"]))[1] == 1


async def test_migration_avoids_unregistered_folder_and_name_collision(
    ws_root, client, tokens
):
    token = tokens["reviewer"]
    account = await _account_dir(ws_root, REVIEWER_EMAIL)

    # 旧云端库「项目A」与本地未登记目录「项目A」同名：不覆盖本地文件，各归其位
    old_a = await _old_create_base(client, token, "项目A")
    await _old_create_note(client, token, old_a["id"], title="云端笔记", content="云端内容")
    _write(account / "项目A" / "本地笔记.md", "本地内容")

    data = await _get_bases(client, token)
    names = [item["name"] for item in data["items"]]
    assert "项目A" in names and "项目A-2" in names
    migrated = next(item for item in data["items"] if item["name"] == "项目A")
    registered = next(item for item in data["items"] if item["name"] == "项目A-2")
    assert migrated["id"] == old_a["id"]
    assert migrated["sync_enabled"] is True and migrated["dir_name"] == "项目A-2"
    assert registered["sync_enabled"] is False and registered["dir_name"] == "项目A"
    assert registered["id"] != old_a["id"]
    # 本地原目录与文件原样保留，云端笔记写入新目录
    assert _read(account / "项目A" / "本地笔记.md") == "本地内容"
    assert _read(account / "项目A-2" / "云端笔记.md") == "云端内容"
    migrated_titles = [
        item["title"] for item in (await _list_notes(client, token, migrated["id"]))["items"]
    ]
    registered_titles = [
        item["title"]
        for item in (await _list_notes(client, token, registered["id"]))["items"]
    ]
    assert migrated_titles == ["云端笔记"]
    assert registered_titles == ["本地笔记"]
    assert (await _cloud_counts(old_a["id"]))[0] == 1

    # 本地已有同名分知识库：跳过迁移旧云端库（不崩溃）；删除本地库后下次 ensure 再迁移
    local_dup = await _create_base(client, token, name="重名库")
    old_dup = await _old_create_base(client, token, "重名库")
    await _old_create_note(client, token, old_dup["id"], title="云端独有", content="x")
    data2 = await _get_bases(client, token)
    same_name = [item for item in data2["items"] if item["name"] == "重名库"]
    assert [item["id"] for item in same_name] == [local_dup["id"]]
    assert old_dup["id"] not in [item["id"] for item in data2["items"]]
    assert await _cloud_counts(old_dup["id"]) == (
        1,
        1,
        (await _cloud_counts(old_dup["id"]))[2],
        0,
    )
    # 云端库仍可通过旧 API 访问
    old_bases = (await client.get(f"{OLD}/bases", headers=_h(token))).json()["data"]["items"]
    assert old_dup["id"] in [item["id"] for item in old_bases]
    # 删除本地同名库后，旧云端库在下次 ensure 时被迁移（同 id、已同步）
    r = await client.delete(f"{WS}/bases/{local_dup['id']}", headers=_h(token))
    assert r.status_code == 200
    data3 = await _get_bases(client, token)
    migrated2 = next(item for item in data3["items"] if item["name"] == "重名库")
    assert migrated2["id"] == old_dup["id"] and migrated2["sync_enabled"] is True
    assert (account / "重名库" / "云端独有.md").is_file()


# ---------------------------------------------------------------------------
# 8. 隔离：跨账号 / 跨租户 404，不能读写他人目录；根路径不泄露给未登录
# ---------------------------------------------------------------------------


async def test_isolation_cross_account_and_tenant(ws_root, client, tokens):
    reviewer = tokens["reviewer"]
    admin = tokens["admin"]
    outsider = tokens["outsider"]
    reviewer_account = await _account_dir(ws_root, REVIEWER_EMAIL)
    admin_account = await _account_dir(ws_root, ADMIN_EMAIL)
    outsider_account = await _account_dir(ws_root, OUTSIDER_EMAIL, TENANT_B)
    assert len({reviewer_account, admin_account, outsider_account}) == 3

    base = await _create_base(client, reviewer, name=_uniq("隔离库"))
    bid = base["id"]
    note = await _create_note(
        client, reviewer, bid, title="机密笔记", content="机密正文-ISOLATION-MARKER"
    )
    note_path = reviewer_account / base["dir_name"] / "机密笔记.md"
    assert note_path.is_file()

    admin_bases = await _get_bases(client, admin)
    outsider_bases = await _get_bases(client, outsider)
    assert bid not in [item["id"] for item in admin_bases["items"]]
    assert bid not in [item["id"] for item in outsider_bases["items"]]
    admin_default = next(item for item in admin_bases["items"] if item["name"] == DEFAULT_BASE)
    outsider_default = next(
        item for item in outsider_bases["items"] if item["name"] == DEFAULT_BASE
    )
    assert admin_default["id"] != outsider_default["id"]

    attacks = [
        ("get", f"{WS}/bases/{bid}/notes", None, None),
        ("post", f"{WS}/bases/{bid}/notes", {"title": "越权"}, None),
        ("post", f"{WS}/bases/{bid}/notes/import", {"notes": [{"title": "越权导入"}]}, None),
        ("get", f"{WS}/bases/{bid}/notes/{note['id']}", None, None),
        ("put", f"{WS}/bases/{bid}/notes/{note['id']}", {"content": "越权"}, None),
        ("delete", f"{WS}/bases/{bid}/notes/{note['id']}", None, None),
        ("get", f"{WS}/bases/{bid}/search", None, {"q": "机密"}),
        ("post", f"{WS}/bases/{bid}/ask", {"question": "机密正文是什么"}, None),
        ("patch", f"{WS}/bases/{bid}", {"name": "越权重命名"}, None),
        ("patch", f"{WS}/bases/{bid}", {"sync_enabled": True}, None),
        ("post", f"{WS}/bases/{bid}/sync", None, None),
        ("post", f"{WS}/bases/{bid}/pull", None, None),
        ("delete", f"{WS}/bases/{bid}", None, None),
    ]
    for attacker in (admin, outsider):
        for method, url, body, params in attacks:
            r = await client.request(
                method.upper(), url, json=body, params=params, headers=_h(attacker)
            )
            assert r.status_code == 404, (method, url, r.status_code, r.text[:200])
            assert r.json()["code"] == 2001
            assert "ISOLATION-MARKER" not in r.text
            assert str(reviewer_account) not in r.text
        # 攻击者自己的账号目录里没有 reviewer 的文件
        attacker_account = (
            admin_account if attacker == admin else outsider_account
        )
        assert not (attacker_account / base["dir_name"]).exists()
        assert not any(
            path.name == "机密笔记.md" for path in attacker_account.rglob("*.md")
        )
    # admin 访问自己的默认库正常；outsider 跨租户访问 admin 的默认库 → 404
    own = await client.get(
        f"{WS}/bases/{admin_default['id']}/notes", headers=_h(admin)
    )
    assert own.status_code == 200 and own.json()["data"]["total"] == 0
    cross = await client.get(
        f"{WS}/bases/{admin_default['id']}/notes", headers=_h(outsider)
    )
    assert cross.status_code == 404 and cross.json()["code"] == 2001

    # 受害者的分知识库 / 笔记 / 文件完好无损
    still = await _base_by_id(client, reviewer, bid)
    assert still["name"] == base["name"] and still["sync_enabled"] is False
    assert note_path.is_file() and "ISOLATION-MARKER" in _read(note_path)
    still_note = await _get_note(client, reviewer, bid, note["id"])
    assert still_note["content"] == "机密正文-ISOLATION-MARKER"
    assert await _cloud_counts(bid) == (0, 0, 0, 0)

    # 同租户跨账号：各自的默认库同名但 id 不同；拿对方的 base id / note id 一律 404
    reviewer_default = await _default_base(client, reviewer)
    assert reviewer_default["id"] != admin_default["id"]
    admin_note = await _create_note(
        client, admin, admin_default["id"], title="管理员笔记", content="管理员正文"
    )
    for method, url, body in (
        ("get", f"{WS}/bases/{admin_default['id']}/notes/{admin_note['id']}", None),
        ("get", f"{WS}/bases/{reviewer_default['id']}/notes/{admin_note['id']}", None),
        ("put", f"{WS}/bases/{reviewer_default['id']}/notes/{admin_note['id']}", {"content": "x"}),
        ("delete", f"{WS}/bases/{reviewer_default['id']}/notes/{admin_note['id']}", None),
        ("get", f"{WS}/bases/{bid}/notes/{admin_note['id']}", None),
    ):
        r = await client.request(method.upper(), url, json=body, headers=_h(reviewer))
        assert r.status_code == 404, (method, url, r.status_code, r.text[:200])
        assert r.json()["code"] == 2001
        r2 = await client.request(method.upper(), url, json=body, headers=_h(admin))
        # admin 访问自己的默认库 + 自己的 note 是允许的；其它仍是 404
        expected = 200 if url.startswith(f"{WS}/bases/{admin_default['id']}/") else 404
        assert r2.status_code == expected, (method, url, r2.status_code, r2.text[:200])

    # 同账号内：用 A 分库的路径访问 B 分库的笔记 id → 404
    second = await _create_base(client, reviewer, name="隔离库二")
    r = await client.get(
        f"{WS}/bases/{second['id']}/notes/{note['id']}", headers=_h(reviewer)
    )
    assert r.status_code == 404 and r.json()["code"] == 2001
    r = await client.put(
        f"{WS}/bases/{second['id']}/notes/{note['id']}",
        json={"content": "跨库写入"},
        headers=_h(reviewer),
    )
    assert r.status_code == 404

    # 根路径只对已登录账号可见：未登录 401 响应不含根路径 / 账号目录
    client.cookies.clear()
    for url in (f"{WS}/meta", f"{WS}/bases"):
        r = await client.get(url)
        assert r.status_code == 401
        assert str(ws_root) not in r.text and "account_dir" not in r.text
    # 登录后 meta 只返回自己的账号目录，不返回他人目录
    meta = (await client.get(f"{WS}/meta", headers=_h(reviewer))).json()["data"]
    assert meta["account_dir"] == str(reviewer_account.resolve())
    assert str(admin_account.resolve()) not in json.dumps(meta, ensure_ascii=False)
    assert str(outsider_account.resolve()) not in json.dumps(meta, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 9. 审计只记元数据（不含正文 / 题目原文 / 标题全文）；search 不写；写操作与 ask 都写
# ---------------------------------------------------------------------------


async def test_audit_records_metadata_only(ws_root, client, tokens):
    token = tokens["reviewer"]
    title_marker = "机密标题-TITLEMARKER"
    content_marker = "机密正文-CONTENTMARKER1"
    updated_marker = "更新后机密正文-CONTENTMARKER2"
    import_marker = "导入机密正文-CONTENTMARKER3"
    question_marker = "问题原文-QUESTIONMARKER"

    base = await _create_base(client, token, name="审计分库-元数据")
    bid = base["id"]
    note = await _create_note(
        client,
        token,
        bid,
        title=title_marker,
        content=f"{content_marker}\n\n机密正文第一段。",
        tags=["审计"],
        aliases=["审计别名"],
        extra_frontmatter="owner: 审计部\n",
    )
    upd = await client.put(
        f"{WS}/bases/{bid}/notes/{note['id']}",
        json={"content": f"{updated_marker}\n\n更新后的正文。", "tags": ["审计", "更新"]},
        headers=_h(token),
    )
    assert upd.status_code == 200, upd.text
    imported = await client.post(
        f"{WS}/bases/{bid}/notes/import",
        json={"notes": [{"title": "导入笔记", "content": f"{import_marker} 导入正文"}]},
        headers=_h(token),
    )
    assert imported.status_code == 200, imported.text
    asked = await client.post(
        f"{WS}/bases/{bid}/ask",
        json={"question": f"{question_marker} 机密正文", "top_k": 3},
        headers=_h(token),
    )
    assert asked.status_code == 200, asked.text

    # 只读端点 / 搜索：不写审计
    before_reads = len(await _audit_for_base(bid))
    await client.get(f"{WS}/meta", headers=_h(token))
    await client.get(f"{WS}/bases", headers=_h(token))
    await client.get(f"{WS}/bases/{bid}/notes", headers=_h(token))
    await client.get(f"{WS}/bases/{bid}/notes/{note['id']}", headers=_h(token))
    await client.get(
        f"{WS}/bases/{bid}/search", params={"q": "机密正文"}, headers=_h(token)
    )
    assert len(await _audit_for_base(bid)) == before_reads

    # 删除笔记 + 删除分知识库（清理后再看审计）
    d1 = await client.delete(
        f"{WS}/bases/{bid}/notes/{note['id']}", headers=_h(token)
    )
    assert d1.status_code == 200
    d2 = await client.delete(f"{WS}/bases/{bid}", headers=_h(token))
    assert d2.status_code == 200

    rows = await _audit_for_base(bid)
    events = [row.event for row in rows]
    assert events == [
        "knowledge_base_created",
        "knowledge_note_created",
        "knowledge_note_updated",
        "knowledge_note_imported",
        "knowledge_question_answered",
        "knowledge_note_deleted",
        "knowledge_base_deleted",
    ], events
    for row in rows:
        detail = row.detail or {}
        assert detail["local"] is True
        assert detail["base_id"] == bid
        assert row.actor_email == REVIEWER_EMAIL
        assert row.trace_id  # 请求追踪 ID
        serialized = json.dumps(detail, ensure_ascii=False)
        for marker in (
            title_marker,
            content_marker,
            updated_marker,
            import_marker,
            question_marker,
            "机密正文",
            "审计别名",
            "审计部",
        ):
            assert marker not in serialized, (row.event, marker, serialized)
    by_event = {row.event: row.detail for row in rows}
    created = by_event["knowledge_base_created"]
    assert created["name_chars"] == len("审计分库-元数据")
    assert created["sync_enabled"] is False and created["synced"] is False
    note_created = by_event["knowledge_note_created"]
    assert note_created["note_id"] == note["id"]
    assert note_created["title_chars"] == len(title_marker)
    assert note_created["content_chars"] == len(f"{content_marker}\n\n机密正文第一段。")
    assert note_created["tags"] == 1 and note_created["aliases"] == 1
    assert note_created["version"] == 1
    note_updated = by_event["knowledge_note_updated"]
    assert note_updated["note_id"] == note["id"]
    assert note_updated["content_changed"] is True
    assert sorted(note_updated["fields"]) == ["content", "tags"]
    assert note_updated["version"] == 1
    imported_detail = by_event["knowledge_note_imported"]
    assert imported_detail["total"] == 1
    assert imported_detail["created_count"] == 1
    assert imported_detail["skipped_count"] == 0
    assert imported_detail["overwritten_count"] == 0
    asked_detail = by_event["knowledge_question_answered"]
    assert asked_detail["engine"] == "local-extractive"
    assert asked_detail["prompt_version"] == "local-rag-v1"
    assert asked_detail["question_chars"] == len(f"{question_marker} 机密正文")
    assert asked_detail["status"] == "answered" and asked_detail["retrieved"] >= 1
    assert asked_detail["degraded"] is True
    # citations 只含本地 id（local:<base>:<b64>），不含正文
    assert all(str(cid).startswith(f"local:{bid}:") for cid in asked_detail["citations"])
    deleted_note = by_event["knowledge_note_deleted"]
    assert deleted_note["note_id"] == note["id"] and deleted_note["synced"] is False
    deleted_base = by_event["knowledge_base_deleted"]
    # 删除分知识库时只剩导入的那 1 篇（被删的笔记已不在）
    assert deleted_base["notes_moved"] == 1 and deleted_base["cloud_deleted"] is False
    assert deleted_base["trash"] is True


# ---------------------------------------------------------------------------
# 10. 上限与校验：篇数 / 单篇字数 / 总字数 / 标签 / 别名 / extra / 分库数量
# ---------------------------------------------------------------------------


async def test_limits_validation_and_external_oversize(ws_root, client, tokens):
    token = tokens["reviewer"]
    account = await _account_dir(ws_root, REVIEWER_EMAIL)
    await _default_base(client, token)

    # ---- 单篇上限 200,000 字 ----
    length_base = await _create_base(client, token, name="长度库")
    ldir = account / "长度库"
    ok_resp = await client.post(
        f"{WS}/bases/{length_base['id']}/notes",
        json={"title": "恰好上限", "content": "x" * 200_000},
        headers=_h(token),
    )
    assert ok_resp.status_code == 200, ok_resp.text[:200]
    assert (ldir / "恰好上限.md").is_file()
    too_long = await client.post(
        f"{WS}/bases/{length_base['id']}/notes",
        json={"title": "超出上限", "content": "x" * 200_001},
        headers=_h(token),
    )
    assert too_long.status_code == 422
    assert "200000" in too_long.json()["message"]
    assert not (ldir / "超出上限.md").exists()
    put_long = await client.put(
        f"{WS}/bases/{length_base['id']}/notes/{ok_resp.json()['data']['id']}",
        json={"content": "y" * 200_001},
        headers=_h(token),
    )
    assert put_long.status_code == 422
    assert _read(ldir / "恰好上限.md") == "x" * 200_000

    # ---- 标签 / 别名 / extra_frontmatter 上限 ----
    check_base = await _create_base(client, token, name="校验库")
    for body, fragment in (
        ({"title": "标签过多", "tags": [f"t{i}" for i in range(21)]}, "标签数量"),
        ({"title": "标签过长", "tags": ["x" * 41]}, "单个标签"),
        ({"title": "别名过多", "aliases": [f"a{i}" for i in range(11)]}, "别名数量"),
        ({"title": "别名过长", "aliases": ["x" * 81]}, "单个别名"),
        ({"title": "附加过长", "extra_frontmatter": "k: " + "v" * 10_001}, "extra_frontmatter"),
    ):
        r = await client.post(
            f"{WS}/bases/{check_base['id']}/notes", json=body, headers=_h(token)
        )
        assert r.status_code == 422, (body.get("title"), r.status_code, r.text[:200])
        assert fragment in r.json()["message"], (body.get("title"), r.json()["message"])
    assert not any((account / "校验库").rglob("*.md"))

    # ---- 单库 ≤ 500 篇：第 501 篇新建被拒；导入可覆盖已有；外部文件超过 500 只扫描前 500 ----
    bulk = await _create_base(client, token, name="五百篇库")
    bdir = account / "五百篇库"
    for index in range(500):
        _write(bdir / f"批量-{index:03d}.md", "x")
    listed = await _list_notes(client, token, bulk["id"])
    assert listed["total"] == 500
    state = await _base_by_id(client, token, bulk["id"])
    assert state["note_count"] == 500 and state["char_count"] == 500
    r = await client.post(
        f"{WS}/bases/{bulk['id']}/notes",
        json={"title": "第501篇"},
        headers=_h(token),
    )
    assert r.status_code == 422 and "上限" in r.json()["message"]
    imp = await client.post(
        f"{WS}/bases/{bulk['id']}/notes/import",
        json={
            "notes": [
                {"title": "新篇", "content": "超上限不建"},
                {"title": "批量-000", "content": "覆盖后的正文"},
                {"title": "批量-001", "content": "不覆盖"},
            ],
            "overwrite": True,
        },
        headers=_h(token),
    )
    assert imp.status_code == 200, imp.text
    imp_data = imp.json()["data"]
    # overwrite=true：已有同名两篇被覆盖（满 500 篇仍允许覆盖），新建「新篇」因上限 skipped
    assert imp_data["created_count"] == 2
    assert imp_data["overwritten_count"] == 2
    assert imp_data["skipped_count"] == 1
    reasons = " | ".join(item["reason"] for item in imp_data["skipped"])
    assert "上限" in reasons
    assert _read(bdir / "批量-000.md") == "覆盖后的正文"
    assert _read(bdir / "批量-001.md") == "不覆盖"
    assert not (bdir / "新篇.md").exists()
    # 外部放入第 501 个文件：扫描封顶 500 篇（按名称排序，批量-499 之后的文件被忽略）
    _write(bdir / "批量-999.md", "超出扫描上限")
    state = await _base_by_id(client, token, bulk["id"])
    assert state["note_count"] == 500
    # 超 1MB 的外部文件跳过
    _write(bdir / "超大外部.md", "x" * (1_048_576 + 1))
    titles = {item["title"] for item in (await _list_notes(client, token, bulk["id"]))["items"]}
    assert "超大外部" not in titles

    # ---- 单库总字数 ≤ 2,000,000：10 × 199,000 后还能加 10,000；再加 1 字被拒 ----
    total_base = await _create_base(client, token, name="总字数库")
    tdir = account / "总字数库"
    for index in range(10):
        _write(tdir / f"长篇-{index}.md", "长" * 199_000)
    state = await _base_by_id(client, token, total_base["id"])
    assert state["note_count"] == 10 and state["char_count"] == 1_990_000
    over_total = await client.post(
        f"{WS}/bases/{total_base['id']}/notes",
        json={"title": "超总字数", "content": "x" * 10_001},
        headers=_h(token),
    )
    assert over_total.status_code == 422
    assert "总内容" in over_total.json()["message"]
    fill = await client.post(
        f"{WS}/bases/{total_base['id']}/notes",
        json={"title": "补足总字数", "content": "x" * 10_000},
        headers=_h(token),
    )
    assert fill.status_code == 200, fill.text[:200]
    state = await _base_by_id(client, token, total_base["id"])
    assert state["note_count"] == 11 and state["char_count"] == 2_000_000
    fill_id = fill.json()["data"]["id"]
    over_update = await client.put(
        f"{WS}/bases/{total_base['id']}/notes/{fill_id}",
        json={"content": "x" * 10_001},
        headers=_h(token),
    )
    assert over_update.status_code == 422
    assert "总内容" in over_update.json()["message"]
    imp_over = await client.post(
        f"{WS}/bases/{total_base['id']}/notes/import",
        json={"notes": [{"title": "导入超总字数", "content": "z" * 10_001}]},
        headers=_h(token),
    )
    imp_over_data = imp_over.json()["data"]
    assert imp_over_data["created_count"] == 0 and imp_over_data["skipped_count"] == 1
    assert "总内容" in imp_over_data["skipped"][0]["reason"]

    # ---- 每账号 ≤ 50 个分知识库（含默认库）----
    existing_count = len((await _get_bases(client, token))["items"])
    for index in range(50 - existing_count):
        await _create_base(client, token, name=f"上限库-{index:02d}")
    data = await _get_bases(client, token)
    assert len(data["items"]) == 50
    r = await client.post(f"{WS}/bases", json={"name": "第51个"}, headers=_h(token))
    assert r.status_code == 422 and "上限" in r.json()["message"]
    assert not (account / "第51个").exists()


async def test_law_phrase_search_dates_and_phrase_mode(ws_root, client, tokens):
    """CR-20261229-004：法规库短语检索（不把「网络安全法」拆成网络/安全 OR 召回）；
    摘要带公布/施行日期。"""
    token = tokens["reviewer"]
    base = await _create_base(client, token, name=_uniq("法规短语检索"))
    base_id = base["id"]
    title_note = await _create_note(
        client,
        token,
        base_id,
        title="中华人民共和国网络安全法（2025年第一次修正）",
        content=(
            "# 中华人民共和国网络安全法（2025年第一次修正）\n\n"
            "| 字段 | 内容 |\n| --- | --- |\n"
            "| 公布 / 施行 | 2025-10-28 / 2026-01-01 |\n\n"
            "## 条文全文\n\n（2016年11月7日……通过　根据2025年10月28日……修正）\n\n"
            "第一条　为了保障网络安全，制定本法。"
        ),
        tags=["法条查询", "中国", "法律", "现行", "全文"],
    )
    body_note = await _create_note(
        client,
        token,
        base_id,
        title="数据合规实施指引",
        content="本指引依据《中华人民共和国网络安全法》制定，用于内部合规。",
    )
    noise_note = await _create_note(
        client,
        token,
        base_id,
        title="中华人民共和国安全生产法",
        content="第一条　为了加强安全生产工作，防止和减少生产安全事故，制定本法。",
    )
    other_title_note = await _create_note(
        client,
        token,
        base_id,
        title="网络安全法培训手册",
        content="内部培训材料。",
    )

    response = await client.get(
        f"{WS}/bases/{base_id}/search",
        params={"q": "网络安全法", "mode": "phrase", "limit": 30},
        headers=_h(token),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 3, [(i["title"], i["match_type"]) for i in data["items"]]
    by_id = {item["note_id"]: item for item in data["items"]}
    assert set(by_id) == {title_note["id"], body_note["id"], other_title_note["id"]}
    assert noise_note["id"] not in by_id
    assert by_id[title_note["id"]]["match_type"] == "title"
    assert by_id[other_title_note["id"]]["match_type"] == "title"
    assert by_id[body_note["id"]]["match_type"] == "body"
    types = [item["match_type"] for item in data["items"]]
    assert types.index("body") > types.index("title")

    # 默认 fuzzy 模式保持旧行为（「安全」二元词能命中安全生产法）
    fuzzy = await client.get(
        f"{WS}/bases/{base_id}/search",
        params={"q": "网络安全法", "limit": 30},
        headers=_h(token),
    )
    assert fuzzy.status_code == 200, fuzzy.text
    assert noise_note["id"] in {item["note_id"] for item in fuzzy.json()["data"]["items"]}

    # 摘要带公布 / 施行日期（供检索结果展示）
    listed = (await _list_notes(client, token, base_id))["items"]
    listed_by_id = {item["id"]: item for item in listed}
    assert listed_by_id[title_note["id"]]["publish_date"] == "2025-10-28"
    assert listed_by_id[title_note["id"]]["effective_date"] == "2026-01-01"
    assert listed_by_id[noise_note["id"]]["publish_date"] == ""
    assert listed_by_id[noise_note["id"]]["effective_date"] == ""


async def test_phrase_search_abbreviation_keeps_original_title(ws_root, client, tokens):
    """CR-20261229-007：检索「全人常」可命中原始长标题，但返回仍是原始元数据（仅前端显示层缩写）。"""
    token = tokens["reviewer"]
    base = await _create_base(client, token, name=_uniq("全人常简称检索"))
    raw_title = "全国人民代表大会常务委员会关于修改《中华人民共和国网络安全法》的决定"
    note = await _create_note(
        client,
        token,
        base["id"],
        title=raw_title,
        content="第一条　为了维护国家安全，制定本决定。",
    )
    for query in ("全人常", "全国人大常委会", "全国人民代表大会常务委员会"):
        response = await client.get(
            f"{WS}/bases/{base['id']}/search",
            params={"q": query, "mode": "phrase", "limit": 30},
            headers=_h(token),
        )
        assert response.status_code == 200, response.text
        items = response.json()["data"]["items"]
        hit = next((item for item in items if item["note_id"] == note["id"]), None)
        assert hit is not None, (query, items)
        assert hit["match_type"] == "title"
        assert hit["title"] == raw_title
