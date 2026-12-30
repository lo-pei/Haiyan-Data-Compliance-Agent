"""知识库后端（云端模式）：隔离、CRUD、双链、历史、导入、检索、RAG 与纯函数单测。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import uuid4

from conftest import TENANT_A, auth_header
from sqlalchemy import func, insert, select

import idca.api.routers.knowledge as knowledge_router
from idca.domains.knowledge import contracts as kb_contracts
from idca.domains.knowledge import markdown as kb_markdown
from idca.domains.knowledge.contracts import (
    InvalidPayloadError,
    normalize_aliases,
    normalize_folder,
    normalize_tags,
    normalize_title,
)
from idca.domains.knowledge.markdown import (
    ChunkRecord,
    SearchNote,
    backlink_context,
    backlink_context_for,
    build_link_targets,
    build_snippet,
    chunk_markdown,
    extract_wikilinks,
    make_excerpt,
    query_terms,
    resolve_outgoing_links,
    retrieve_chunks,
    rewrite_wikilinks,
    rewrite_wikilinks_with_count,
    search_notes,
    tokenize,
)
from idca.llm import LLMError
from idca.llm.knowledge_rag import (
    PROMPT_PATH,
    PROMPT_VERSION,
    KnowledgeRagChannel,
    build_user_message,
    extract_answer_refs,
    normalize_ws,
    verify_citations,
    verify_quote,
)
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory
from idca.platform.models import (
    AuditLog,
    KnowledgeBase,
    KnowledgeChunk,
    KnowledgeNote,
    KnowledgeNoteRevision,
    User,
)

API = "/api/v1/knowledge"
REVIEWER = "reviewer@idca.local"
ADMIN = "admin@idca.local"


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------


def _uniq(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8]}"


def _h(token: str) -> dict[str, str]:
    return auth_header(token)


async def _create_base(client, token: str, name: str | None = None, description: str = "") -> dict:
    response = await client.post(
        f"{API}/bases",
        json={"name": name or _uniq("知识库"), "description": description},
        headers=_h(token),
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _create_note(client, token: str, kb_id: str, **fields) -> dict:
    response = await client.post(
        f"{API}/bases/{kb_id}/notes", json=fields, headers=_h(token)
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _get_note(client, token: str, kb_id: str, note_id: str) -> dict:
    response = await client.get(
        f"{API}/bases/{kb_id}/notes/{note_id}", headers=_h(token)
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _audit_rows(event: str, tenant_id: str = TENANT_A) -> list[AuditLog]:
    async with get_session_factory()() as db:
        return list(
            await db.scalars(
                select(AuditLog)
                .where(AuditLog.tenant_id == tenant_id, AuditLog.event == event)
                .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            )
        )


async def _db_counts(kb_id: str) -> tuple[int, int, int]:
    """返回 (notes, revisions, chunks) 行数（直接查库，验证级联清理）。"""

    async with get_session_factory()() as db:
        notes = await db.scalar(
            select(func.count())
            .select_from(KnowledgeNote)
            .where(KnowledgeNote.kb_id == kb_id)
        )
        revisions = await db.scalar(
            select(func.count())
            .select_from(KnowledgeNoteRevision)
            .where(KnowledgeNoteRevision.kb_id == kb_id)
        )
        chunks = await db.scalar(
            select(func.count())
            .select_from(KnowledgeChunk)
            .where(KnowledgeChunk.kb_id == kb_id)
        )
    return int(notes or 0), int(revisions or 0), int(chunks or 0)


class _MockLLM:
    """可编程的模型客户端：记录调用参数，返回预设 payload 或抛预设异常。"""

    def __init__(self, payload=None, exc: Exception | None = None) -> None:
        self.payload = payload
        self.exc = exc
        self.calls: list[tuple[str, str]] = []

    async def complete_json(self, system: str, user: str) -> dict:
        self.calls.append((system, user))
        if self.exc is not None:
            raise self.exc
        return self.payload


# ---------------------------------------------------------------------------
# 1. 认证、元信息、任意登录角色
# ---------------------------------------------------------------------------


async def test_auth_required_meta_and_any_logged_in_role(client, tokens, monkeypatch):
    monkeypatch.setattr(knowledge_router, "build_llm_client", lambda: None)

    # 未登录一律 401
    client.cookies.clear()  # tokens fixture 登录时会写入 httpOnly Cookie
    unauth = [
        ("get", f"{API}/meta", None),
        ("get", f"{API}/bases", None),
        ("post", f"{API}/bases", {"name": "x"}),
        ("get", f"{API}/bases/any/notes", None),
        ("post", f"{API}/bases/any/notes", {"title": "x"}),
        ("post", f"{API}/bases/any/notes/import", {"notes": [{"title": "x"}]}),
        ("get", f"{API}/bases/any/search", None),
        ("post", f"{API}/bases/any/ask", {"question": "x"}),
    ]
    for method, url, body in unauth:
        params = {"q": "x"} if url.endswith("/search") else None
        response = await client.request(method.upper(), url, json=body, params=params)
        assert response.status_code == 401, (method, url, response.status_code, response.text)

    # meta 字段与 build_llm_client 实时联动
    response = await client.get(f"{API}/meta", headers=_h(tokens["reviewer"]))
    assert response.status_code == 200, response.text
    meta = response.json()["data"]
    assert meta == {
        "llm_configured": False,
        "rag_prompt_version": "knowledge-rag-v1",
        "max_bases_per_user": 50,
        "max_notes_per_kb": 500,
        "max_note_chars": 200000,
        "max_import_notes": 100,
    }
    monkeypatch.setattr(knowledge_router, "build_llm_client", lambda: object())
    response = await client.get(f"{API}/meta", headers=_h(tokens["reviewer"]))
    assert response.json()["data"]["llm_configured"] is True
    assert PROMPT_VERSION == kb_contracts.RAG_PROMPT_VERSION == "knowledge-rag-v1"

    # 任意登录角色（reviewer / tenant_admin / auditor / 跨租户账号）都可创建知识库
    for role in ("auditor", "admin", "reviewer", "outsider"):
        base = await _create_base(client, tokens[role], name=_uniq(f"角色-{role}"))
        assert base["name"].startswith(f"角色-{role}")
        listed = await client.get(f"{API}/bases", headers=_h(tokens[role]))
        assert listed.status_code == 200
        assert base["id"] in [item["id"] for item in listed.json()["data"]["items"]]


# ---------------------------------------------------------------------------
# 2. 知识库 CRUD / 校验 / 排序
# ---------------------------------------------------------------------------


async def test_base_crud_validation_and_order(client, tokens):
    h = _h(tokens["reviewer"])
    name = _uniq("Base-CRUD")
    response = await client.post(
        f"{API}/bases",
        json={"name": f"  {name}  ", "description": "  描述  "},
        headers=h,
    )
    assert response.status_code == 200, response.text
    base = response.json()["data"]
    assert base["name"] == name and base["description"] == "描述"
    assert base["note_count"] == 0 and base["char_count"] == 0
    assert base["created_at"] and base["updated_at"]
    kb_id = base["id"]

    # 同用户下大小写不敏感重名 → 422
    response = await client.post(f"{API}/bases", json={"name": name.lower()}, headers=h)
    assert response.status_code == 422 and response.json()["code"] == 1008
    assert "同名" in response.json()["message"]

    # 名称校验
    for bad in ("", "   ", "x" * 61, "bad\nname", "bad\x00name", "bad\tname"):
        response = await client.post(f"{API}/bases", json={"name": bad}, headers=h)
        assert response.status_code == 422, bad
    response = await client.post(
        f"{API}/bases", json={"name": _uniq("b"), "description": "d" * 201}, headers=h
    )
    assert response.status_code == 422
    response = await client.post(f"{API}/bases", json={}, headers=h)
    assert response.status_code == 422

    second = await _create_base(client, tokens["reviewer"], name=_uniq("Base-Second"))

    # PATCH：至少一字段；空更新 422
    response = await client.patch(f"{API}/bases/{kb_id}", json={}, headers=h)
    assert response.status_code == 422
    response = await client.patch(f"{API}/bases/{kb_id}", json={"name": None}, headers=h)
    assert response.status_code == 422
    response = await client.patch(f"{API}/bases/{kb_id}", json={"name": " "}, headers=h)
    assert response.status_code == 422
    response = await client.patch(
        f"{API}/bases/{kb_id}", json={"description": "d" * 201}, headers=h
    )
    assert response.status_code == 422
    # 改名撞另一个库（大小写不敏感）→ 422
    response = await client.patch(
        f"{API}/bases/{kb_id}", json={"name": second["name"].upper()}, headers=h
    )
    assert response.status_code == 422
    # 只改描述 → updated_at 刷新，应排到列表最前
    response = await client.patch(
        f"{API}/bases/{kb_id}", json={"description": "更新后的描述"}, headers=h
    )
    assert response.status_code == 200, response.text
    updated = response.json()["data"]
    assert updated["description"] == "更新后的描述" and updated["name"] == name
    assert updated["updated_at"] > base["updated_at"]

    listed = (await client.get(f"{API}/bases", headers=h)).json()["data"]["items"]
    ids = [item["id"] for item in listed]
    assert kb_id in ids and second["id"] in ids
    assert ids.index(kb_id) < ids.index(second["id"])
    # updated_at 倒序
    stamps = [item["updated_at"] for item in listed]
    assert stamps == sorted(stamps, reverse=True)

    # 同时改名称与描述
    new_name = _uniq("Base-Renamed")
    response = await client.patch(
        f"{API}/bases/{kb_id}",
        json={"name": new_name, "description": ""},
        headers=h,
    )
    assert response.status_code == 200
    assert response.json()["data"]["name"] == new_name
    assert response.json()["data"]["description"] == ""

    # 删除
    response = await client.delete(f"{API}/bases/{second['id']}", headers=h)
    assert response.status_code == 200
    assert response.json()["data"] == {"deleted": True}
    response = await client.get(f"{API}/bases/{second['id']}/notes", headers=h)
    assert response.status_code == 404
    response = await client.delete(f"{API}/bases/{second['id']}", headers=h)
    assert response.status_code == 404
    ids_after = [
        item["id"]
        for item in (await client.get(f"{API}/bases", headers=h)).json()["data"]["items"]
    ]
    assert second["id"] not in ids_after and kb_id in ids_after

    # 审计存在
    events = {row.event for row in await _audit_rows("knowledge_base_created")}
    assert "knowledge_base_created" in events
    rows = await _audit_rows("knowledge_base_deleted")
    assert any(row.detail.get("kb_id") == second["id"] for row in rows)


# ---------------------------------------------------------------------------
# 3. 账号 / 租户 / 嵌套资源隔离
# ---------------------------------------------------------------------------


async def test_isolation_between_accounts_tenants_and_nested_resources(client, tokens):
    owner = _h(tokens["reviewer"])
    base = await _create_base(client, tokens["reviewer"], name=_uniq("隔离"))
    kb = base["id"]
    note = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title=_uniq("秘密笔记"),
        content="秘密内容：个人信息处理规则",
    )
    nid = note["id"]
    response = await client.put(
        f"{API}/bases/{kb}/notes/{nid}",
        json={"content": "更新后的秘密内容", "expected_version": 1},
        headers=owner,
    )
    assert response.status_code == 200
    revision = (
        await client.get(f"{API}/bases/{kb}/notes/{nid}/revisions", headers=owner)
    ).json()["data"]["items"][0]

    checks = [
        ("get", f"{API}/bases/{kb}/notes", None),
        ("post", f"{API}/bases/{kb}/notes", {"title": "越权新建"}),
        ("post", f"{API}/bases/{kb}/notes/import", {"notes": [{"title": "越权导入"}]}),
        ("get", f"{API}/bases/{kb}/notes/{nid}", None),
        ("put", f"{API}/bases/{kb}/notes/{nid}", {"content": "越权修改"}),
        ("delete", f"{API}/bases/{kb}/notes/{nid}", None),
        ("get", f"{API}/bases/{kb}/notes/{nid}/revisions", None),
        ("get", f"{API}/bases/{kb}/notes/{nid}/revisions/{revision['id']}", None),
        ("post", f"{API}/bases/{kb}/notes/{nid}/revisions/{revision['id']}/restore", None),
        ("get", f"{API}/bases/{kb}/search", None),
        ("post", f"{API}/bases/{kb}/ask", {"question": "秘密内容是什么"}),
        ("patch", f"{API}/bases/{kb}", {"name": "越权改名"}),
        ("delete", f"{API}/bases/{kb}", None),
    ]
    # admin：同租户另一账号；outsider：另一租户
    for token in (tokens["admin"], tokens["outsider"]):
        h = _h(token)
        for method, url, body in checks:
            params = {"q": "秘密"} if url.endswith("/search") else None
            response = await client.request(
                method.upper(), url, json=body, params=params, headers=h
            )
            assert response.status_code == 404, (
                method,
                url,
                response.status_code,
                response.text,
            )
            assert "秘密" not in response.text

    # 所有者数据未被越权请求影响
    still = await _get_note(client, tokens["reviewer"], kb, nid)
    assert still["content"] == "更新后的秘密内容" and still["version"] == 2
    assert len(still["backlinks"]) == 0
    revisions = (
        await client.get(f"{API}/bases/{kb}/notes/{nid}/revisions", headers=owner)
    ).json()["data"]
    assert revisions["total"] == 1

    # 不同账号可以拥有同名知识库（命名空间按账号隔离）
    same_name_base = await _create_base(client, tokens["admin"], name=base["name"])
    assert same_name_base["id"] != kb

    # 未知 ID 一律 404
    unknown = str(uuid4())
    for method, url, body in [
        ("get", f"{API}/bases/{unknown}/notes", None),
        ("patch", f"{API}/bases/{unknown}", {"name": "x"}),
        ("delete", f"{API}/bases/{unknown}", None),
        ("get", f"{API}/bases/{kb}/notes/{unknown}", None),
        ("put", f"{API}/bases/{kb}/notes/{unknown}", {"content": "x"}),
        ("delete", f"{API}/bases/{kb}/notes/{unknown}", None),
        ("get", f"{API}/bases/{kb}/notes/{nid}/revisions/{unknown}", None),
        ("post", f"{API}/bases/{kb}/notes/{nid}/revisions/{unknown}/restore", None),
    ]:
        response = await client.request(
            method.upper(), url, json=body, headers=owner
        )
        assert response.status_code == 404, (method, url, response.status_code)

    # 嵌套资源必须属于路径上的 kb / note
    other_kb = (await _create_base(client, tokens["reviewer"], name=_uniq("隔离二")))["id"]
    response = await client.get(f"{API}/bases/{other_kb}/notes/{nid}", headers=owner)
    assert response.status_code == 404
    response = await client.put(
        f"{API}/bases/{other_kb}/notes/{nid}", json={"content": "x"}, headers=owner
    )
    assert response.status_code == 404
    response = await client.delete(f"{API}/bases/{other_kb}/notes/{nid}", headers=owner)
    assert response.status_code == 404
    response = await client.get(
        f"{API}/bases/{other_kb}/notes/{nid}/revisions", headers=owner
    )
    assert response.status_code == 404
    # 把 note 的 revision 挂到另一个 note 路径下 → 404
    note2 = await _create_note(client, tokens["reviewer"], kb, title="另一篇", content="内容")
    response = await client.get(
        f"{API}/bases/{kb}/notes/{note2['id']}/revisions/{revision['id']}",
        headers=owner,
    )
    assert response.status_code == 404
    response = await client.post(
        f"{API}/bases/{kb}/notes/{note2['id']}/revisions/{revision['id']}/restore",
        headers=owner,
    )
    assert response.status_code == 404
    response = await client.post(
        f"{API}/bases/{other_kb}/notes/{nid}/revisions/{revision['id']}/restore",
        headers=owner,
    )
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# 4. 删除级联与计数
# ---------------------------------------------------------------------------


async def test_delete_base_cascades_and_stats(client, tokens):
    h = _h(tokens["reviewer"])
    base = await _create_base(client, tokens["reviewer"], name=_uniq("级联"))
    kb = base["id"]
    first = await _create_note(
        client, tokens["reviewer"], kb, title="级联A", content="# 一\n\n" + "内容" * 50
    )
    second = await _create_note(
        client, tokens["reviewer"], kb, title="级联B", content="第二篇 " * 30, tags=["标签"]
    )
    # 更新一次 → 1 条 revision，chunks 重建
    updated_content = "# 一\n\n新内容 " * 20
    response = await client.put(
        f"{API}/bases/{kb}/notes/{first['id']}",
        json={"content": updated_content, "expected_version": 1},
        headers=h,
    )
    assert response.status_code == 200
    notes_n, revisions_n, chunks_n = await _db_counts(kb)
    assert notes_n == 2 and revisions_n == 1 and chunks_n >= 2

    # 列表的 note_count / char_count 与库内一致
    listed = {
        item["id"]: item
        for item in (await client.get(f"{API}/bases", headers=h)).json()["data"]["items"]
    }[kb]
    assert listed["note_count"] == 2
    assert listed["char_count"] == len(updated_content) + len("第二篇 " * 30)

    response = await client.delete(f"{API}/bases/{kb}", headers=h)
    assert response.status_code == 200
    assert response.json()["data"] == {"deleted": True}
    assert await _db_counts(kb) == (0, 0, 0)
    async with get_session_factory()() as db:
        assert await db.get(KnowledgeBase, kb) is None
        assert await db.get(KnowledgeNote, first["id"]) is None
        assert await db.get(KnowledgeNote, second["id"]) is None
    for url in (
        f"{API}/bases/{kb}/notes",
        f"{API}/bases/{kb}/notes/{first['id']}",
        f"{API}/bases/{kb}/search",
    ):
        params = {"q": "内容"} if url.endswith("/search") else None
        response = await client.get(url, params=params, headers=h)
        assert response.status_code == 404

    rows = await _audit_rows("knowledge_base_deleted")
    row = next(r for r in rows if r.detail.get("kb_id") == kb)
    assert row.detail["notes_deleted"] == 2
    assert row.detail["revisions_deleted"] == 1
    assert row.detail["chunks_deleted"] == chunks_n


# ---------------------------------------------------------------------------
# 5. 笔记 CRUD / 规范化 / 校验 / 并发版本 / 过滤
# ---------------------------------------------------------------------------


async def test_note_crud_normalization_validation_and_filters(client, tokens):
    h = _h(tokens["reviewer"])
    base = await _create_base(client, tokens["reviewer"], name=_uniq("笔记CRUD"))
    kb = base["id"]

    # 创建：标题 / 文件夹 / 标签 / 别名 / CRLF 规范化
    response = await client.post(
        f"{API}/bases/{kb}/notes",
        json={
            "title": "  Alpha  ",
            "folder": "\\合规\\制度//",
            "content": "# 概览\r\n\r\n个人信息保护要求。\r\n",
            "tags": ["#隐私", " 隐私 ", "Compliance", "compliance", "  ", "#"],
            "aliases": ["PIPL", "pipl", "  ", "个保法"],
            "extra_frontmatter": "source: test\r\nauthor: me",
        },
        headers=h,
    )
    assert response.status_code == 200, response.text
    alpha = response.json()["data"]
    assert alpha["title"] == "Alpha"
    assert alpha["folder"] == "合规/制度"
    assert alpha["content"] == "# 概览\n\n个人信息保护要求。\n"
    assert alpha["tags"] == ["隐私", "Compliance"]
    assert alpha["aliases"] == ["PIPL", "个保法"]
    assert alpha["extra_frontmatter"] == "source: test\nauthor: me"
    assert alpha["version"] == 1
    assert alpha["char_count"] == len(alpha["content"])
    assert alpha["excerpt"] and len(alpha["excerpt"]) <= 140
    assert "个人信息保护要求" in alpha["excerpt"] and "#" not in alpha["excerpt"]
    assert alpha["links"] == [] and alpha["backlinks"] == []

    await _create_note(
        client, tokens["reviewer"], kb, title="Beta", content="归档内容", tags=["其他"]
    )
    await _create_note(
        client, tokens["reviewer"], kb, title="Gamma", folder="合规", content="", tags=["隐私"]
    )

    # 列表：按 folder、title 排序；支持 folder / tag 精确过滤
    listed = (await client.get(f"{API}/bases/{kb}/notes", headers=h)).json()["data"]
    assert listed["total"] == 3
    assert [item["title"] for item in listed["items"]] == ["Beta", "Gamma", "Alpha"]
    summary = listed["items"][0]
    assert set(summary) == {
        "id",
        "kb_id",
        "title",
        "folder",
        "tags",
        "aliases",
        "excerpt",
        "char_count",
        "publish_date",
        "effective_date",
        "links",
        "created_at",
        "updated_at",
        "version",
    }
    assert summary["excerpt"] and len(summary["excerpt"]) <= 140
    assert summary["char_count"] == len("归档内容")

    async def _titles(**params) -> list[str]:
        response = await client.get(f"{API}/bases/{kb}/notes", params=params, headers=h)
        assert response.status_code == 200, response.text
        return [item["title"] for item in response.json()["data"]["items"]]

    assert await _titles(folder="合规") == ["Gamma"]
    assert await _titles(folder="") == ["Beta"]
    assert await _titles(folder="/合规/制度/") == ["Alpha"]
    assert await _titles(tag="隐私") == ["Gamma", "Alpha"]
    assert await _titles(tag="#COMPLIANCE") == ["Alpha"]
    assert await _titles(tag="不存在") == []
    assert await _titles(folder="合规", tag="隐私") == ["Gamma"]
    response = await client.get(
        f"{API}/bases/{kb}/notes", params={"folder": "a/../b"}, headers=h
    )
    assert response.status_code == 422

    # 详情包含正文 / extra_frontmatter / backlinks
    detail = await _get_note(client, tokens["reviewer"], kb, alpha["id"])
    assert detail["content"] == alpha["content"]
    assert detail["extra_frontmatter"] == alpha["extra_frontmatter"]
    assert detail["backlinks"] == []

    # 库统计
    stats = {
        item["id"]: item
        for item in (await client.get(f"{API}/bases", headers=h)).json()["data"]["items"]
    }[kb]
    assert stats["note_count"] == 3
    assert stats["char_count"] == len(alpha["content"]) + len("归档内容")

    # 标题末尾点 / 空格规范化
    trailing = await _create_note(client, tokens["reviewer"], kb, title="  Trailing.  ")
    assert trailing["title"] == "Trailing"

    # 同库大小写不敏感重名
    for title in ("alpha", "ALPHA", "beta"):
        response = await client.post(
            f"{API}/bases/{kb}/notes", json={"title": title}, headers=h
        )
        assert response.status_code == 422, title
        assert "同名" in response.json()["message"]

    # 非法标题
    for bad in (
        "",
        "   ",
        "a/b",
        "a\\b",
        "a:b",
        "a*b",
        "a?b",
        'a"b',
        "a<b",
        "a>b",
        "a|b",
        ".",
        "..",
        "...",
        "a" * 121,
        "bad\x00title",
        "bad\ntitle",
        "bad\ttitle",
    ):
        response = await client.post(
            f"{API}/bases/{kb}/notes", json={"title": bad}, headers=h
        )
        assert response.status_code == 422, repr(bad)
    response = await client.post(f"{API}/bases/{kb}/notes", json={"content": "x"}, headers=h)
    assert response.status_code == 422
    response = await client.post(
        f"{API}/bases/{kb}/notes", json={"title": 123}, headers=h
    )
    assert response.status_code == 422

    # 非法文件夹
    bad_folders = [
        "a/../b",
        "a/./b",
        "a/ /b",
        "a/b/c/d/e/f/g",
        "a" * 61,
        "bad:name",
        "bad?name",
        "bad*name",
        'bad"name',
        "bad<name",
        "bad>name",
        "bad|name",
        "bad\nname",
        "/".join(["a" * 60] * 4),  # 243 > 200
    ]
    for bad in bad_folders:
        response = await client.post(
            f"{API}/bases/{kb}/notes", json={"title": _uniq("f"), "folder": bad}, headers=h
        )
        assert response.status_code == 422, repr(bad)

    # 标签 / 别名 / 正文 / extra_frontmatter 上限
    response = await client.post(
        f"{API}/bases/{kb}/notes",
        json={"title": _uniq("t"), "tags": [f"tag{i}" for i in range(21)]},
        headers=h,
    )
    assert response.status_code == 422
    response = await client.post(
        f"{API}/bases/{kb}/notes",
        json={"title": _uniq("t"), "tags": ["t" * 41]},
        headers=h,
    )
    assert response.status_code == 422
    response = await client.post(
        f"{API}/bases/{kb}/notes",
        json={"title": _uniq("t"), "tags": "not-a-list"},
        headers=h,
    )
    assert response.status_code == 422
    response = await client.post(
        f"{API}/bases/{kb}/notes",
        json={"title": _uniq("t"), "aliases": [f"a{i}" for i in range(11)]},
        headers=h,
    )
    assert response.status_code == 422
    response = await client.post(
        f"{API}/bases/{kb}/notes",
        json={"title": _uniq("t"), "aliases": ["a" * 81]},
        headers=h,
    )
    assert response.status_code == 422
    response = await client.post(
        f"{API}/bases/{kb}/notes",
        json={"title": _uniq("t"), "content": "字" * 200_001},
        headers=h,
    )
    assert response.status_code == 422
    response = await client.post(
        f"{API}/bases/{kb}/notes",
        json={"title": _uniq("t"), "extra_frontmatter": "x" * 10_001},
        headers=h,
    )
    assert response.status_code == 422

    # PUT：空更新 / 只带 expected_version / 非法字段 → 422
    alpha_url = f"{API}/bases/{kb}/notes/{alpha['id']}"
    for body in (
        {},
        {"expected_version": 1},
        {"title": None},
        {"title": ""},
        {"title": "a/b"},
        {"content": None},
        {"tags": None},
        {"tags": ["x" * 41]},
        {"aliases": None},
        {"folder": "a/../b"},
        {"extra_frontmatter": None},
    ):
        response = await client.put(alpha_url, json=body, headers=h)
        assert response.status_code == 422, body
    # 重名（大小写不敏感）
    response = await client.put(alpha_url, json={"title": "beta"}, headers=h)
    assert response.status_code == 422

    # expected_version 冲突 → 409 / 1012；不修改数据
    response = await client.put(
        alpha_url, json={"content": "不应写入", "expected_version": 99}, headers=h
    )
    assert response.status_code == 409
    error = response.json()
    assert error["code"] == 1012
    assert error["message"] == "笔记已被其他设备修改，请刷新后重试"
    unchanged = await _get_note(client, tokens["reviewer"], kb, alpha["id"])
    assert unchanged["content"] == alpha["content"] and unchanged["version"] == 1
    assert (
        await client.get(f"{alpha_url}/revisions", headers=h)
    ).json()["data"]["total"] == 0

    # 正确 expected_version → 200，version+1；不传 / 传 null 不校验
    response = await client.put(
        alpha_url,
        json={"content": "第二版", "expected_version": 1, "tags": ["#新", "新", "二"]},
        headers=h,
    )
    assert response.status_code == 200, response.text
    updated = response.json()["data"]
    assert updated["version"] == 2 and updated["content"] == "第二版"
    assert updated["tags"] == ["新", "二"] and updated["title"] == "Alpha"
    response = await client.put(alpha_url, json={"content": "第三版"}, headers=h)
    assert response.status_code == 200 and response.json()["data"]["version"] == 3
    response = await client.put(
        alpha_url, json={"content": "第四版", "expected_version": None}, headers=h
    )
    assert response.status_code == 200 and response.json()["data"]["version"] == 4
    # folder=None 等价根目录；别名规范化
    response = await client.put(
        alpha_url,
        json={"folder": None, "aliases": [" Alias ", "alias", "", "第二个"]},
        headers=h,
    )
    assert response.status_code == 200
    final = response.json()["data"]
    assert final["folder"] == "" and final["aliases"] == ["Alias", "第二个"]
    assert final["version"] == 5
    assert (
        await client.get(f"{alpha_url}/revisions", headers=h)
    ).json()["data"]["total"] == 4

    # 更新审计：不含正文 / 标题原文
    rows = await _audit_rows("knowledge_note_updated")
    row = next(
        r
        for r in rows
        if r.detail.get("note_id") == alpha["id"] and r.detail.get("version") == 2
    )
    assert row.detail["fields"] == ["content", "tags"]
    assert row.detail["title_changed"] is False
    dumped = json.dumps(row.detail, ensure_ascii=False)
    assert "第二版" not in dumped and "Alpha" not in dumped


# ---------------------------------------------------------------------------
# 6. 双链 / 反链 / 改名联动
# ---------------------------------------------------------------------------


async def test_wikilinks_backlinks_and_rename(client, tokens):
    h = _h(tokens["reviewer"])
    kb = (await _create_base(client, tokens["reviewer"], name=_uniq("双链")))["id"]
    target = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="目标笔记",
        content="# 目标\n\n这是目标笔记的正文。",
        tags=["链接"],
    )
    source_content = (
        "参考 [[目标笔记]] 与 [[目标笔记#第二节|别名显示]]。\n\n"
        "也引用 [[不存在]] 和 [[目标笔记]] 重复。\n\n"
        "```\n[[目标笔记]] 在代码块里不改\n```\n\n"
        "行内 `[[目标笔记]]` 也不改。\n"
    )
    source = await _create_note(
        client, tokens["reviewer"], kb, title="来源笔记", content=source_content
    )
    # 出链：已解析到同库笔记（按标题去重、保持顺序）；未解析 target_id=None
    assert source["links"] == [
        {"title": "目标笔记", "target_id": target["id"]},
        {"title": "不存在", "target_id": None},
    ]

    # 反链：目标笔记详情含来源笔记及所在行上下文
    target_detail = await _get_note(client, tokens["reviewer"], kb, target["id"])
    assert len(target_detail["backlinks"]) == 1
    backlink = target_detail["backlinks"][0]
    assert backlink["note_id"] == source["id"] and backlink["title"] == "来源笔记"
    assert "[[目标笔记]]" in backlink["context"] and len(backlink["context"]) <= 160

    # 改名：校验新标题唯一
    response = await client.put(
        f"{API}/bases/{kb}/notes/{target['id']}",
        json={"title": "来源笔记"},
        headers=h,
    )
    assert response.status_code == 422
    # 改名：同库（含自身）链接自动改写，保留 #heading / |alias 原文；代码内不改
    response = await client.put(
        f"{API}/bases/{kb}/notes/{target['id']}",
        json={"title": "新目标", "expected_version": 1},
        headers=h,
    )
    assert response.status_code == 200, response.text
    renamed = response.json()["data"]
    assert renamed["title"] == "新目标" and renamed["version"] == 2

    source_after = await _get_note(client, tokens["reviewer"], kb, source["id"])
    assert source_after["version"] == 2
    assert source_after["updated_at"] > source["updated_at"]
    assert "[[新目标]] 与 [[新目标#第二节|别名显示]]" in source_after["content"]
    assert "[[不存在]] 和 [[新目标]] 重复" in source_after["content"]
    assert "[[目标笔记]] 在代码块里不改" in source_after["content"]
    assert "`[[目标笔记]]` 也不改" in source_after["content"]
    assert "[[目标笔记]] 与" not in source_after["content"]
    assert source_after["links"][0] == {"title": "新目标", "target_id": target["id"]}
    # 被改写的来源笔记 chunks 已重建
    async with get_session_factory()() as db:
        chunks = list(
            await db.scalars(
                select(KnowledgeChunk)
                .where(KnowledgeChunk.note_id == source["id"])
                .order_by(KnowledgeChunk.chunk_index.asc())
            )
        )
    joined_chunks = "\n".join(c.content or "" for c in chunks)
    assert "[[新目标]]" in joined_chunks
    # 代码块 / 行内代码里的旧标题链接原样保留（不改写）
    assert "[[目标笔记]] 在代码块里不改" in joined_chunks

    # 改名后反链按新标题重新解析
    target_after = await _get_note(client, tokens["reviewer"], kb, target["id"])
    assert [b["note_id"] for b in target_after["backlinks"]] == [source["id"]]

    # 审计：链接更新数
    rows = await _audit_rows("knowledge_note_updated")
    row = next(
        r
        for r in rows
        if r.detail.get("note_id") == target["id"] and r.detail.get("title_changed") is True
    )
    assert row.detail["links_updated_notes"] == 1
    assert row.detail["links_rewritten"] == 3
    assert row.detail["version"] == 2
    dumped = json.dumps(row.detail, ensure_ascii=False)
    assert "目标笔记" not in dumped and "新目标" not in dumped

    # 仅改 folder 等字段：不动其他笔记
    unrelated = await _create_note(
        client, tokens["reviewer"], kb, title="无关笔记", content="没有链接", folder=""
    )
    response = await client.put(
        f"{API}/bases/{kb}/notes/{source['id']}", json={"folder": "资料"}, headers=h
    )
    assert response.status_code == 200
    assert response.json()["data"]["folder"] == "资料"
    assert response.json()["data"]["version"] == 3
    unrelated_after = await _get_note(client, tokens["reviewer"], kb, unrelated["id"])
    assert unrelated_after["version"] == 1
    assert unrelated_after["updated_at"] == unrelated["updated_at"]
    assert unrelated_after["folder"] == ""

    # 自身链接：改名 + 同时改正文时，新正文里的旧标题链接也改写
    self_ref = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="自引用",
        content="见 [[自引用#锚点|这里]] 与 [[自引用]]",
    )
    response = await client.put(
        f"{API}/bases/{kb}/notes/{self_ref['id']}",
        json={
            "title": "自引用改名",
            "content": "见 [[自引用#锚点|这里]] 与 [[自引用]] 以及 [[自引用改名]]",
        },
        headers=h,
    )
    assert response.status_code == 200, response.text
    self_after = response.json()["data"]
    assert self_after["version"] == 2 and self_after["title"] == "自引用改名"
    assert "[[自引用改名#锚点|这里]]" in self_after["content"]
    assert "[[自引用改名]] 以及 [[自引用改名]]" in self_after["content"]
    assert self_after["links"][0]["target_id"] == self_ref["id"]

    # 大小写不同的链接目标也能解析 / 改写
    latin = await _create_note(
        client, tokens["reviewer"], kb, title="API Guide", content="api guide body"
    )
    linker = await _create_note(
        client, tokens["reviewer"], kb, title="Linker", content="see [[api guide#Intro|the guide]]"
    )
    assert linker["links"] == [{"title": "API Guide", "target_id": latin["id"]}]
    response = await client.put(
        f"{API}/bases/{kb}/notes/{latin['id']}", json={"title": "API Handbook"}, headers=h
    )
    assert response.status_code == 200
    linker_after = await _get_note(client, tokens["reviewer"], kb, linker["id"])
    assert linker_after["content"] == "see [[API Handbook#Intro|the guide]]"
    assert linker_after["version"] == 2
    assert linker_after["links"] == [{"title": "API Handbook", "target_id": latin["id"]}]


# ---------------------------------------------------------------------------
# 6b. 别名双链：别名解析 / 反链 / 标题优先 / 改名不改写别名链接
# ---------------------------------------------------------------------------


async def test_alias_wikilinks_resolve_backlinks_and_survive_rename(client, tokens):
    h = _h(tokens["reviewer"])
    kb = (await _create_base(client, tokens["reviewer"], name=_uniq("别名双链")))["id"]
    law = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="个人信息保护法",
        aliases=["PIPL", "个保法"],
        content="# 概览\n\n参见 [[PIPL]] 与 [[个保法#第二章|第二章]]。",
    )
    # 自身出链：别名链接解析到自身（规范标题 + target_id）
    assert law["links"] == [
        {"title": "个人信息保护法", "target_id": law["id"]},
        {"title": "个人信息保护法", "target_id": law["id"]},
    ]
    reader = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="解读",
        content="依据 [[PIPL]] 与 [[pipl#第二章|别名链接]]，另见 [[个保法]]。\n\n第二行 [[PIPL]]。",
    )
    # 别名（含大小写变体、#heading、|alias）解析为规范标题与 target_id；按链接目标去重
    assert reader["links"] == [
        {"title": "个人信息保护法", "target_id": law["id"]},
        {"title": "个人信息保护法", "target_id": law["id"]},
    ]
    upper = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="别名引用",
        content="[[个保法]] 与 [[个保法#x|显示]]",
    )
    assert upper["links"] == [{"title": "个人信息保护法", "target_id": law["id"]}]

    # 反链：正文指向标题或任一等价别名（含 [[别名#heading|显示]]）都算；每篇一条上下文
    detail = await _get_note(client, tokens["reviewer"], kb, law["id"])
    assert [(b["note_id"], b["title"]) for b in detail["backlinks"]] == [
        (upper["id"], "别名引用"),
        (reader["id"], "解读"),
    ]
    reader_backlink = next(b for b in detail["backlinks"] if b["note_id"] == reader["id"])
    assert "PIPL" in reader_backlink["context"] and len(reader_backlink["context"]) <= 160
    # 列表摘要的 links 同样解析别名
    listed = {
        item["id"]: item
        for item in (await client.get(f"{API}/bases/{kb}/notes", headers=h)).json()["data"][
            "items"
        ]
    }
    assert listed[reader["id"]]["links"][0]["target_id"] == law["id"]

    # 标题优先：别名不得覆盖任何笔记标题
    title_owner = await _create_note(
        client, tokens["reviewer"], kb, title="PIPL", content="这是标题为 PIPL 的笔记"
    )
    by_title = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="标题优先验证",
        content="[[PIPL]] 与 [[个保法]]",
    )
    assert by_title["links"] == [
        {"title": "PIPL", "target_id": title_owner["id"]},
        {"title": "个人信息保护法", "target_id": law["id"]},
    ]
    title_owner_detail = await _get_note(client, tokens["reviewer"], kb, title_owner["id"])
    title_owner_backlinks = {b["note_id"] for b in title_owner_detail["backlinks"]}
    assert by_title["id"] in title_owner_backlinks
    # law 的反链仍含 by_title（经由别名 [[个保法]]），而不是因为 [[PIPL]]（已归 title_owner）
    law_detail = await _get_note(client, tokens["reviewer"], kb, law["id"])
    assert by_title["id"] in {b["note_id"] for b in law_detail["backlinks"]}
    # 只写了 [[PIPL]] 的笔记：该别名已被标题拥有者遮蔽 → 只反链到 title_owner，不算 law 的反链
    shadowed = await _create_note(
        client, tokens["reviewer"], kb, title="仅标题优先引用", content="仅见 [[PIPL]]"
    )
    law_mid = await _get_note(client, tokens["reviewer"], kb, law["id"])
    assert shadowed["id"] not in {b["note_id"] for b in law_mid["backlinks"]}
    owner_mid = await _get_note(client, tokens["reviewer"], kb, title_owner["id"])
    assert shadowed["id"] in {b["note_id"] for b in owner_mid["backlinks"]}

    # 改名：指向旧标题的链接改写；指向别名的链接原样保留（仍指向该笔记）
    direct = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="直链",
        content="[[个人信息保护法]] 与 [[PIPL]] 与 [[个保法#第二章|显示]]",
    )
    response = await client.put(
        f"{API}/bases/{kb}/notes/{law['id']}",
        json={"title": "个人信息保护法（2025修订）", "expected_version": 1},
        headers=h,
    )
    assert response.status_code == 200, response.text
    renamed = response.json()["data"]
    assert renamed["title"] == "个人信息保护法（2025修订）" and renamed["version"] == 2

    direct_after = await _get_note(client, tokens["reviewer"], kb, direct["id"])
    assert direct_after["version"] == 2
    assert direct_after["content"] == (
        "[[个人信息保护法（2025修订）]] 与 [[PIPL]] 与 [[个保法#第二章|显示]]"
    )
    assert direct_after["links"] == [
        {"title": "个人信息保护法（2025修订）", "target_id": law["id"]},
        {"title": "PIPL", "target_id": title_owner["id"]},
        {"title": "个人信息保护法（2025修订）", "target_id": law["id"]},
    ]
    # 只含别名链接的笔记不被改写、不升版本
    reader_after = await _get_note(client, tokens["reviewer"], kb, reader["id"])
    assert reader_after["version"] == 1
    assert reader_after["content"] == reader["content"]
    assert reader_after["updated_at"] == reader["updated_at"]
    by_title_after = await _get_note(client, tokens["reviewer"], kb, by_title["id"])
    assert by_title_after["version"] == 1 and by_title_after["content"] == by_title["content"]
    # 改名后别名仍指向该笔记：反链仍命中
    law_after = await _get_note(client, tokens["reviewer"], kb, law["id"])
    backlink_ids = {b["note_id"] for b in law_after["backlinks"]}
    assert {reader["id"], upper["id"], by_title["id"], direct["id"]} <= backlink_ids
    assert shadowed["id"] not in backlink_ids
    assert direct_after["links"][0]["target_id"] == law["id"]


# ---------------------------------------------------------------------------
# 7. 历史版本 / 分页 / 恢复 / 恢复时改名
# ---------------------------------------------------------------------------


async def test_revision_history_restore_and_rename_on_restore(client, tokens):
    h = _h(tokens["reviewer"])
    kb = (await _create_base(client, tokens["reviewer"], name=_uniq("历史")))["id"]
    note = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="历史笔记",
        folder="旧目录",
        content="# 旧\n\n第一版正文",
        tags=["v1"],
        aliases=["旧别名"],
        extra_frontmatter="k: v1",
    )
    nid = note["id"]
    note_url = f"{API}/bases/{kb}/notes/{nid}"

    response = await client.put(
        note_url,
        json={"content": "# 新\n\n第二版正文", "tags": ["v2"], "expected_version": 1},
        headers=h,
    )
    assert response.status_code == 200 and response.json()["data"]["version"] == 2
    response = await client.put(
        note_url,
        json={"content": "# 新\n\n第三版正文", "folder": "新目录", "expected_version": 2},
        headers=h,
    )
    assert response.status_code == 200 and response.json()["data"]["version"] == 3

    # 列表：2 条 revision，saved_at 倒序（先 version 2 再 version 1）
    listed = (await client.get(f"{note_url}/revisions", headers=h)).json()["data"]
    assert listed["total"] == 2 and len(listed["items"]) == 2
    assert [item["version"] for item in listed["items"]] == [2, 1]
    latest = listed["items"][0]
    assert latest["saved_by"] == REVIEWER
    assert latest["title"] == "历史笔记" and latest["tags"] == ["v2"]
    assert latest["char_count"] == len("# 新\n\n第二版正文")
    assert set(latest) == {
        "id",
        "note_id",
        "version",
        "title",
        "tags",
        "saved_by",
        "saved_at",
        "char_count",
    }
    assert listed["items"][1]["tags"] == ["v1"]
    assert listed["items"][1]["char_count"] == len("# 旧\n\n第一版正文")

    # 分页
    page = (
        await client.get(f"{note_url}/revisions", params={"limit": 1, "offset": 1}, headers=h)
    ).json()["data"]
    assert page["total"] == 2 and [item["version"] for item in page["items"]] == [1]
    for params in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
        response = await client.get(f"{note_url}/revisions", params=params, headers=h)
        assert response.status_code == 422, params

    # 详情
    rev_v1 = listed["items"][1]
    detail = (
        await client.get(f"{note_url}/revisions/{rev_v1['id']}", headers=h)
    ).json()["data"]
    assert detail["version"] == 1 and detail["title"] == "历史笔记"
    assert detail["folder"] == "旧目录" and detail["content"] == "# 旧\n\n第一版正文"
    assert detail["tags"] == ["v1"] and detail["aliases"] == ["旧别名"]
    assert detail["extra_frontmatter"] == "k: v1" and detail["char_count"] == rev_v1["char_count"]

    # 恢复 version 1：先快照当前（v3），再恢复内容；version+1
    response = await client.post(f"{note_url}/revisions/{rev_v1['id']}/restore", headers=h)
    assert response.status_code == 200, response.text
    restored = response.json()["data"]
    assert restored["version"] == 4
    assert restored["title"] == "历史笔记" and restored["folder"] == "旧目录"
    assert restored["content"] == "# 旧\n\n第一版正文"
    assert restored["tags"] == ["v1"] and restored["aliases"] == ["旧别名"]
    assert restored["extra_frontmatter"] == "k: v1"

    listed = (await client.get(f"{note_url}/revisions", headers=h)).json()["data"]
    assert listed["total"] == 3
    assert [item["version"] for item in listed["items"]] == [3, 2, 1]
    snapshot_v3 = listed["items"][0]
    assert snapshot_v3["saved_by"] == REVIEWER
    snapshot_detail = (
        await client.get(f"{note_url}/revisions/{snapshot_v3['id']}", headers=h)
    ).json()["data"]
    assert snapshot_detail["content"] == "# 新\n\n第三版正文"
    assert snapshot_detail["folder"] == "新目录"

    # 当前版本（v4）再次可恢复：恢复刚才 v3 的快照 → version 5，内容回到第三版
    response = await client.post(
        f"{note_url}/revisions/{snapshot_v3['id']}/restore", headers=h
    )
    assert response.status_code == 200, response.text
    again = response.json()["data"]
    assert again["version"] == 5 and again["content"] == "# 新\n\n第三版正文"
    assert again["folder"] == "新目录" and again["tags"] == ["v2"]
    listed = (await client.get(f"{note_url}/revisions", headers=h)).json()["data"]
    assert listed["total"] == 4
    assert [item["version"] for item in listed["items"]] == [4, 3, 2, 1]
    v4_snapshot = (
        await client.get(f"{note_url}/revisions/{listed['items'][0]['id']}", headers=h)
    ).json()["data"]
    assert v4_snapshot["content"] == "# 旧\n\n第一版正文" and v4_snapshot["folder"] == "旧目录"

    # 未知 revision → 404
    response = await client.post(
        f"{note_url}/revisions/{uuid4()}/restore", headers=h
    )
    assert response.status_code == 404
    response = await client.get(f"{note_url}/revisions/{uuid4()}", headers=h)
    assert response.status_code == 404

    rows = await _audit_rows("knowledge_note_restored")
    row = next(r for r in rows if r.detail.get("revision_id") == rev_v1["id"])
    assert row.detail["note_id"] == nid
    assert row.detail["version"] == 4
    assert "第一版正文" not in json.dumps(row.detail, ensure_ascii=False)

    # 恢复时标题冲突 → 422，且不产生快照 / 不改数据
    conflict_kb = (await _create_base(client, tokens["reviewer"], name=_uniq("恢复冲突")))["id"]
    x = await _create_note(
        client, tokens["reviewer"], conflict_kb, title="旧标题", content="x v1"
    )
    x_url = f"{API}/bases/{conflict_kb}/notes/{x['id']}"
    response = await client.put(x_url, json={"title": "新标题"}, headers=h)
    assert response.status_code == 200
    old_rev = (await client.get(f"{x_url}/revisions", headers=h)).json()["data"]["items"][0]
    assert old_rev["title"] == "旧标题"
    linker = await _create_note(
        client,
        tokens["reviewer"],
        conflict_kb,
        title="引用者",
        content="参考 [[新标题]] 与 [[新标题#章节|显示]]。",
    )
    blocker = await _create_note(
        client, tokens["reviewer"], conflict_kb, title="旧标题", content="占位"
    )
    response = await client.post(f"{x_url}/revisions/{old_rev['id']}/restore", headers=h)
    assert response.status_code == 422
    assert "同名" in response.json()["message"]
    x_now = await _get_note(client, tokens["reviewer"], conflict_kb, x["id"])
    assert x_now["title"] == "新标题" and x_now["version"] == 2
    linker_now = await _get_note(client, tokens["reviewer"], conflict_kb, linker["id"])
    assert linker_now["version"] == 1 and "[[新标题]]" in linker_now["content"]
    assert (
        await client.get(f"{x_url}/revisions", headers=h)
    ).json()["data"]["total"] == 1

    # 删除占位笔记后恢复成功：标题回退，并改写其它笔记里指向“新标题”的链接
    response = await client.delete(
        f"{API}/bases/{conflict_kb}/notes/{blocker['id']}", headers=h
    )
    assert response.status_code == 200
    response = await client.post(f"{x_url}/revisions/{old_rev['id']}/restore", headers=h)
    assert response.status_code == 200, response.text
    x_restored = response.json()["data"]
    assert x_restored["title"] == "旧标题" and x_restored["version"] == 3
    assert x_restored["content"] == "x v1"
    linker_after = await _get_note(client, tokens["reviewer"], conflict_kb, linker["id"])
    assert linker_after["version"] == 2
    assert linker_after["content"] == "参考 [[旧标题]] 与 [[旧标题#章节|显示]]。"
    assert linker_after["updated_at"] > linker["updated_at"]
    assert linker_after["links"][0] == {"title": "旧标题", "target_id": x["id"]}
    # x 的反链现在来自引用者
    assert [b["note_id"] for b in x_restored["backlinks"]] == [linker["id"]]
    rows = await _audit_rows("knowledge_note_restored")
    row = next(
        r
        for r in rows
        if r.detail.get("note_id") == x["id"] and r.detail.get("title_changed") is True
    )
    assert row.detail["links_updated_notes"] == 1 and row.detail["links_rewritten"] == 2


# ---------------------------------------------------------------------------
# 7b. 历史保留上限 50 条 / 删除笔记级联清理
# ---------------------------------------------------------------------------


async def test_revision_history_caps_at_50_and_note_delete_cascades(client, tokens):
    h = _h(tokens["reviewer"])
    kb = (await _create_base(client, tokens["reviewer"], name=_uniq("历史上限")))["id"]
    note = await _create_note(
        client, tokens["reviewer"], kb, title="高频更新", content="v1"
    )
    nid = note["id"]
    # 52 次更新 → 产生 v1..v52 共 52 条快照，只保留最新 50 条（v3..v52）
    for version in range(2, 54):
        response = await client.put(
            f"{API}/bases/{kb}/notes/{nid}",
            json={"content": f"v{version}", "expected_version": version - 1},
            headers=h,
        )
        assert response.status_code == 200, (version, response.text)
    assert response.json()["data"]["version"] == 53

    listed = (
        await client.get(
            f"{API}/bases/{kb}/notes/{nid}/revisions",
            params={"limit": 100},
            headers=h,
        )
    ).json()["data"]
    assert listed["total"] == 50 and len(listed["items"]) == 50
    assert [item["version"] for item in listed["items"]] == list(range(52, 2, -1))
    assert listed["items"][0]["char_count"] == len("v52")
    assert listed["items"][-1]["version"] == 3
    assert listed["items"][-1]["char_count"] == len("v3")
    # 保留的最旧版本 v3 仍可读取（快照 v3 的内容是当时状态 "v3"）
    oldest_id = listed["items"][-1]["id"]
    oldest = (
        await client.get(
            f"{API}/bases/{kb}/notes/{nid}/revisions/{oldest_id}", headers=h
        )
    ).json()["data"]
    assert oldest["content"] == "v3"

    # 删除笔记：revisions / chunks 显式清理，不残留
    response = await client.delete(f"{API}/bases/{kb}/notes/{nid}", headers=h)
    assert response.status_code == 200
    assert response.json()["data"] == {"deleted": True}
    assert await _db_counts(kb) == (0, 0, 0)
    assert (await client.get(f"{API}/bases/{kb}/notes/{nid}", headers=h)).status_code == 404
    assert (
        await client.get(f"{API}/bases/{kb}/notes/{nid}/revisions", headers=h)
    ).status_code == 404
    rows = await _audit_rows("knowledge_note_deleted")
    row = next(r for r in rows if r.detail.get("note_id") == nid)
    assert row.detail["revisions_deleted"] == 50
    assert row.detail["chunks_deleted"] >= 1
    assert "v53" not in json.dumps(row.detail, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 8. 批量导入
# ---------------------------------------------------------------------------


async def test_import_notes_skip_overwrite_and_audit(client, tokens):
    h = _h(tokens["reviewer"])
    kb = (await _create_base(client, tokens["reviewer"], name=_uniq("导入")))["id"]
    existing = await _create_note(
        client, tokens["reviewer"], kb, title="Existing", content="原始正文", tags=["旧"]
    )
    marker = "导入机密正文标记" + uuid4().hex[:6]
    batch = {
        "notes": [
            {
                "title": "新笔记一",
                "folder": "导入/目录",
                "content": f"# 标题\n\n{marker} 第一段内容",
                "tags": ["#导入", "新"],
            },
            {"title": "existing", "content": "覆盖尝试但不 overwrite"},
            {"title": "非法/标题", "content": "不会入库"},
            {"title": "新笔记一", "content": "批内重复"},
            {"title": "新笔记二", "content": "第二篇新笔记内容", "aliases": ["别名二"]},
            {"title": "坏标签", "content": "x", "tags": ["t" * 41]},
            "not-a-dict",
            {"content": "缺标题"},
        ]
    }
    response = await client.post(
        f"{API}/bases/{kb}/notes/import", json=batch, headers=h
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 8
    assert data["created_count"] == 2 and data["skipped_count"] == 6
    assert data["overwritten_count"] == 0
    assert [item["title"] for item in data["created"]] == ["新笔记一", "新笔记二"]
    first = data["created"][0]
    assert first["folder"] == "导入/目录" and first["tags"] == ["导入", "新"]
    assert first["version"] == 1 and marker in first["excerpt"]
    assert data["created"][1]["aliases"] == ["别名二"]

    skipped = data["skipped"]
    assert [item["title"] for item in skipped] == [
        "existing",
        "非法/标题",
        "新笔记一",
        "坏标签",
        "",
        "",
    ]
    assert all(item["reason"] for item in skipped)
    assert "同名" in skipped[0]["reason"]
    assert "批内" in skipped[2]["reason"]
    assert "标题" in skipped[1]["reason"]
    assert "标签" in skipped[3]["reason"]

    # 未覆盖：原笔记保持不变
    still = await _get_note(client, tokens["reviewer"], kb, existing["id"])
    assert still["version"] == 1 and still["content"] == "原始正文"
    assert await _db_counts(kb) == (3, 0, 3)

    rows = await _audit_rows("knowledge_note_imported")
    row = next(r for r in rows if r.detail.get("kb_id") == kb)
    assert row.detail == {
        "kb_id": kb,
        "total": 8,
        "created_count": 2,
        "skipped_count": 6,
        "overwritten_count": 0,
        "trace_id": row.detail["trace_id"],
    }
    dumped = json.dumps(row.detail, ensure_ascii=False)
    assert marker not in dumped and "新笔记一" not in dumped

    # overwrite=true：同标题（大小写不敏感）走更新逻辑，version+1、写 revision、重建 chunks
    response = await client.post(
        f"{API}/bases/{kb}/notes/import",
        json={
            "notes": [
                {
                    "title": "EXISTING",
                    "content": "覆盖后的正文",
                    "folder": "覆盖",
                    "tags": ["新"],
                },
                {"title": "新笔记三", "content": "第三篇"},
            ],
            "overwrite": True,
        },
        headers=h,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 2 and data["created_count"] == 2 and data["skipped_count"] == 0
    assert data["overwritten_count"] == 1
    assert [item["title"] for item in data["created"]] == ["EXISTING", "新笔记三"]
    overwritten = data["created"][0]
    assert overwritten["id"] == existing["id"] and overwritten["version"] == 2
    assert overwritten["folder"] == "覆盖" and overwritten["tags"] == ["新"]
    after = await _get_note(client, tokens["reviewer"], kb, existing["id"])
    assert after["title"] == "EXISTING" and after["content"] == "覆盖后的正文"
    assert after["version"] == 2 and after["folder"] == "覆盖"
    revs = (
        await client.get(
            f"{API}/bases/{kb}/notes/{existing['id']}/revisions", headers=h
        )
    ).json()["data"]
    assert revs["total"] == 1 and revs["items"][0]["version"] == 1
    rev_detail = (
        await client.get(
            f"{API}/bases/{kb}/notes/{existing['id']}/revisions/{revs['items'][0]['id']}",
            headers=h,
        )
    ).json()["data"]
    assert rev_detail["content"] == "原始正文" and rev_detail["title"] == "Existing"
    async with get_session_factory()() as db:
        chunks = list(
            await db.scalars(
                select(KnowledgeChunk).where(KnowledgeChunk.note_id == existing["id"])
            )
        )
    assert chunks and any("覆盖后的正文" in (c.content or "") for c in chunks)
    assert all("原始正文" not in (c.content or "") for c in chunks)

    # overwrite=true 时批内重复仍记入 skipped
    response = await client.post(
        f"{API}/bases/{kb}/notes/import",
        json={
            "notes": [
                {"title": "EXISTING", "content": "二次覆盖"},
                {"title": "existing", "content": "批内重复"},
            ],
            "overwrite": True,
        },
        headers=h,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 2 and data["created_count"] == 1 and data["skipped_count"] == 1
    assert data["overwritten_count"] == 1
    assert data["created"][0]["version"] == 3
    assert "批内" in data["skipped"][0]["reason"]
    final_existing = await _get_note(client, tokens["reviewer"], kb, existing["id"])
    assert final_existing["content"] == "二次覆盖"

    # 批量大小 / 结构校验
    response = await client.post(f"{API}/bases/{kb}/notes/import", json={"notes": []}, headers=h)
    assert response.status_code == 422
    response = await client.post(
        f"{API}/bases/{kb}/notes/import",
        json={"notes": [{"title": f"t{i}"} for i in range(101)]},
        headers=h,
    )
    assert response.status_code == 422
    response = await client.post(
        f"{API}/bases/{kb}/notes/import", json={"notes": "x"}, headers=h
    )
    assert response.status_code == 422
    response = await client.post(
        f"{API}/bases/{kb}/notes/import",
        json={"notes": [{"title": "x"}]},
        headers=_h(tokens["admin"]),
    )
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# 9. 关键词检索
# ---------------------------------------------------------------------------


async def test_search_ranking_snippets_and_validation(client, tokens):
    h = _h(tokens["reviewer"])
    kb = (await _create_base(client, tokens["reviewer"], name=_uniq("搜索")))["id"]
    title_note = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="个人信息保护手册",
        content="这是关于数据合规的总览，介绍合规体系。",
        tags=["总览"],
    )
    body_note = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="制度总览",
        content="公司制度说明。\n\n"
        + "前言" * 30
        + "在处理个人信息时，应当遵循合法正当必要原则，并取得个人同意。"
        + "后记" * 30,
        tags=["制度"],
    )
    tag_note = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="术语表",
        content="这里解释一些缩写与术语。",
        tags=["个人信息", "术语"],
    )
    other_note = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="差旅报销",
        content="差旅费用报销流程说明。",
        tags=["行政"],
    )
    en_note = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="Data Retention Policy",
        content=(
            "The company keeps personal data only as long as necessary "
            "for data retention purposes."
        ),
        tags=["policy"],
    )

    response = await client.get(
        f"{API}/bases/{kb}/search", params={"q": "  个人信息  "}, headers=h
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["query"] == "个人信息"
    assert data["total"] == 3 and len(data["items"]) == 3
    ids = [item["note_id"] for item in data["items"]]
    assert set(ids) == {title_note["id"], body_note["id"], tag_note["id"]}
    assert other_note["id"] not in ids and en_note["id"] not in ids
    scores = [item["score"] for item in data["items"]]
    assert scores == sorted(scores, reverse=True)
    by_id = {item["note_id"]: item for item in data["items"]}
    for note in (title_note, body_note, tag_note):
        item = by_id[note["id"]]
        assert set(item) == {"note_id", "title", "folder", "tags", "snippet", "score"}
        assert "个人信息" in item["snippet"], item["snippet"]
        assert len(item["snippet"]) <= 160
        assert item["score"] > 0
    # 正文命中带上下文（命中词前后约 140 字），不是整篇原文
    body_snippet = by_id[body_note["id"]]["snippet"]
    assert "在处理个人信息时" in body_snippet
    assert len(body_snippet) < len(body_note["content"])
    # 标题命中 / 标签命中也能召回
    assert by_id[title_note["id"]]["title"] == "个人信息保护手册"
    assert "标签" in by_id[tag_note["id"]]["snippet"]

    # limit：items 截断、total 为命中总数
    page = (
        await client.get(
            f"{API}/bases/{kb}/search", params={"q": "个人信息", "limit": 2}, headers=h
        )
    ).json()["data"]
    assert page["total"] == 3 and len(page["items"]) == 2
    page1 = (
        await client.get(
            f"{API}/bases/{kb}/search", params={"q": "个人信息", "limit": 1}, headers=h
        )
    ).json()["data"]
    assert len(page1["items"]) == 1 and page1["items"][0]["note_id"] == ids[0]

    # 英文按词（大小写不敏感、整词匹配）
    response = await client.get(
        f"{API}/bases/{kb}/search", params={"q": "DATA retention"}, headers=h
    )
    assert response.status_code == 200
    en = response.json()["data"]
    assert en["total"] == 1 and en["items"][0]["note_id"] == en_note["id"]
    assert "data retention" in en["items"][0]["snippet"].lower()
    # "data" 不会命中 "database" 之类的子串（整词）
    await _create_note(
        client, tokens["reviewer"], kb, title="Database Notes", content="database internals"
    )
    response = await client.get(
        f"{API}/bases/{kb}/search", params={"q": "data"}, headers=h
    )
    data_ids = [item["note_id"] for item in response.json()["data"]["items"]]
    assert en_note["id"] in data_ids
    assert all(item["title"] != "Database Notes" for item in response.json()["data"]["items"])

    # 无命中 → 空 items
    response = await client.get(
        f"{API}/bases/{kb}/search", params={"q": "量子纠缠"}, headers=h
    )
    assert response.status_code == 200
    assert response.json()["data"]["items"] == [] and response.json()["data"]["total"] == 0

    # 校验：空 q / 全空白 / 超长 / limit 越界 / 缺 q
    for params in (
        {"q": ""},
        {"q": "   "},
        {"q": "字" * 201},
        {"q": "个人信息", "limit": 0},
        {"q": "个人信息", "limit": 31},
        {"q": "个人信息", "limit": "abc"},
    ):
        response = await client.get(f"{API}/bases/{kb}/search", params=params, headers=h)
        assert response.status_code == 422, params
    response = await client.get(f"{API}/bases/{kb}/search", headers=h)
    assert response.status_code == 422
    # 未知 kb / 他人 kb → 404
    response = await client.get(
        f"{API}/bases/{uuid4()}/search", params={"q": "个人信息"}, headers=h
    )
    assert response.status_code == 404
    response = await client.get(
        f"{API}/bases/{kb}/search", params={"q": "个人信息"}, headers=_h(tokens["admin"])
    )
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# 10. RAG：未启用模型 → 摘录式；无命中 → insufficient；审计不泄露
# ---------------------------------------------------------------------------


async def test_ask_extractive_fallback_no_hit_and_audit(client, tokens, monkeypatch):
    monkeypatch.setattr(knowledge_router, "build_llm_client", lambda: None)
    h = _h(tokens["reviewer"])
    kb = (await _create_base(client, tokens["reviewer"], name=_uniq("问答摘录")))["id"]
    note1 = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="个人信息处理原则",
        content="# 原则\n\n个人信息处理应当遵循合法、正当、必要和诚信原则，不得过度收集。\n\n"
        "## 同意\n\n处理个人信息应当取得个人的同意。",
        tags=["隐私"],
    )
    await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="数据留存",
        content="# 留存\n\n个人信息保存期限应当为实现处理目的所必要的最短时间。",
        tags=["留存"],
    )
    await _create_note(
        client, tokens["reviewer"], kb, title="差旅报销", content="差旅报销流程与审批说明。"
    )

    question = "个人信息处理应遵循哪些原则？"
    response = await client.post(
        f"{API}/bases/{kb}/ask",
        json={"question": question, "top_k": 5},
        headers=h,
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["question"] == question
    assert data["status"] == "answered" and data["engine"] == "extractive"
    assert data["model"] == "" and data["prompt_version"] == "knowledge-rag-v1"
    assert data["degraded_reason"] == "未启用语义模型，已返回原文摘录"
    assert data["retrieved_count"] >= 2
    assert 1 <= len(data["citations"]) <= 3
    assert [c["index"] for c in data["citations"]] == list(
        range(1, len(data["citations"]) + 1)
    )
    assert data["answer"].startswith(
        "以下为知识库中与问题最相关的原文摘录（未调用模型生成结论）："
    )
    listed = (await client.get(f"{API}/bases/{kb}/notes", headers=h)).json()["data"]["items"]
    notes = {
        item["id"]: await _get_note(client, tokens["reviewer"], kb, item["id"])
        for item in listed
    }
    for citation in data["citations"]:
        assert set(citation) == {
            "index",
            "note_id",
            "note_title",
            "folder",
            "heading",
            "quote",
            "score",
            "chunk_index",
        }
        note = notes[citation["note_id"]]
        assert citation["note_title"] == note["title"]
        assert citation["folder"] == note["folder"]
        assert citation["quote"] and len(citation["quote"]) <= 200
        # quote 必须是笔记正文的连续子串（可核验）
        assert citation["quote"] in note["content"]
        assert citation["score"] > 0
        assert isinstance(citation["chunk_index"], int) and citation["chunk_index"] >= 0
        assert f"《{citation['note_title']}》" in data["answer"]
        if "\n" not in citation["quote"]:
            assert citation["quote"] in data["answer"]
    assert note1["id"] in [c["note_id"] for c in data["citations"]]
    assert "差旅报销" not in data["answer"]
    assert data["citations"][0]["heading"] == "原则"

    # 审计：仅元信息，不含问题原文 / 笔记正文
    rows = await _audit_rows("knowledge_question_answered")
    row = next(r for r in rows if r.detail.get("kb_id") == kb and r.detail.get("retrieved"))
    assert row.tenant_id == TENANT_A and row.actor_email == REVIEWER
    detail = row.detail
    assert detail["question_chars"] == len(question)
    assert detail["top_k"] == 5 and detail["retrieved"] == data["retrieved_count"]
    assert detail["status"] == "answered" and detail["engine"] == "extractive"
    assert detail["citations"] == [c["note_id"] for c in data["citations"]]
    dumped = json.dumps(detail, ensure_ascii=False)
    assert question not in dumped
    assert "合法、正当、必要" not in dumped and "差旅报销" not in dumped
    assert "个人信息处理原则" not in dumped

    # 无命中 → insufficient，不调用模型、无引用
    response = await client.post(
        f"{API}/bases/{kb}/ask",
        json={"question": "量子纠缠与超导材料有什么关系？"},
        headers=h,
    )
    assert response.status_code == 200, response.text
    empty = response.json()["data"]
    assert empty["status"] == "insufficient" and empty["engine"] == "extractive"
    assert empty["answer"] == "知识库中没有找到与该问题相关的内容，暂不能回答。"
    assert empty["citations"] == [] and empty["retrieved_count"] == 0
    assert empty["degraded_reason"] == "" and empty["model"] == ""
    assert empty["prompt_version"] == "knowledge-rag-v1"

    # 校验：问题空 / 超长 / top_k 越界
    for body in (
        {"question": ""},
        {"question": "   "},
        {"question": "问" * 1001},
        {"question": "个人信息", "top_k": 0},
        {"question": "个人信息", "top_k": 11},
        {"question": "个人信息", "top_k": "abc"},
        {},
    ):
        response = await client.post(f"{API}/bases/{kb}/ask", json=body, headers=h)
        assert response.status_code == 422, body
    # 未知 kb / 他人 kb → 404
    response = await client.post(
        f"{API}/bases/{uuid4()}/ask", json={"question": "个人信息"}, headers=h
    )
    assert response.status_code == 404
    response = await client.post(
        f"{API}/bases/{kb}/ask", json={"question": "个人信息"}, headers=_h(tokens["outsider"])
    )
    assert response.status_code == 404
    # 审计未记录问题原文
    assert not any("量子纠缠" in json.dumps(r.detail, ensure_ascii=False) for r in rows)


# ---------------------------------------------------------------------------
# 11. RAG：模型成功 / 引用核验 / 各种回退 / insufficient
# ---------------------------------------------------------------------------


async def test_ask_llm_success_citation_verification_and_fallbacks(
    client, tokens, monkeypatch
):
    h = _h(tokens["reviewer"])
    kb = (await _create_base(client, tokens["reviewer"], name=_uniq("问答模型")))["id"]
    note1 = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="个人信息处理原则",
        content="# 原则\n\n个人信息处理应当遵循合法、正当、必要和诚信原则。\n\n"
        "## 同意\n\n处理个人信息应当取得个人的同意。",
        tags=["隐私"],
    )
    note2 = await _create_note(
        client,
        tokens["reviewer"],
        kb,
        title="数据留存",
        content="# 留存\n\n个人信息保存期限应当为实现处理目的所必要的最短时间。",
        tags=["留存"],
    )
    question = "个人信息处理应遵循什么原则？"
    quote1 = "个人信息处理应当遵循合法、正当、必要和诚信原则。"
    quote2 = "处理个人信息应当取得个人的同意。"
    model = get_settings().llm_model

    valid_payload = {
        "answer": (
            "根据知识库，个人信息处理应遵循合法、正当、必要和诚信原则[1]，"
            "并应取得个人同意[2]。"
        ),
        "citations": [
            {"ref": 1, "quote": quote1},
            {"ref": 2, "quote": quote2},
            {"ref": 99, "quote": quote1},  # 越界 ref → 丢弃
            {"ref": 2, "quote": "这是模型编造的引用内容"},  # 伪造 quote → 丢弃
            {"ref": 0, "quote": quote1},  # 非法 ref → 丢弃
            {"ref": True, "quote": quote2},  # bool 不是合法 ref
            {"ref": 2, "quote": "   "},  # 空 quote
            "garbage",
        ],
        "insufficient": False,
    }
    mock = _MockLLM(valid_payload)
    monkeypatch.setattr(knowledge_router, "build_llm_client", lambda: mock)

    response = await client.post(
        f"{API}/bases/{kb}/ask", json={"question": question, "top_k": 5}, headers=h
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "answered" and data["engine"] == "llm"
    assert data["model"] == model and data["degraded_reason"] == ""
    assert data["prompt_version"] == "knowledge-rag-v1"
    assert data["answer"] == valid_payload["answer"]
    assert data["retrieved_count"] == 3
    # 仅保留 2 条可核验引用，顺序与编号连续
    assert [c["index"] for c in data["citations"]] == [1, 2]
    assert [c["quote"] for c in data["citations"]] == [quote1, quote2]
    assert [c["chunk_index"] for c in data["citations"]] == [0, 1]
    assert [c["heading"] for c in data["citations"]] == ["原则", "原则 / 同意"]
    assert all(c["note_id"] == note1["id"] for c in data["citations"])
    assert all(c["note_title"] == "个人信息处理原则" for c in data["citations"])
    assert all(c["folder"] == "" and c["score"] > 0 for c in data["citations"])
    assert note2["id"] not in [c["note_id"] for c in data["citations"]]

    # 模型入参：系统提示 + 带编号片段的用户消息，总长度受控
    assert len(mock.calls) == 1
    system, user = mock.calls[0]
    assert system == PROMPT_PATH.read_text(encoding="utf-8")
    assert "JSON" in system and "检索片段" in system and "quote" in system
    assert "## 问题" in user and question in user
    assert "[1]" in user and "[2]" in user and "[3]" in user
    assert "个人信息处理原则" in user and "原则 / 同意" in user
    assert len(user) <= 5000 and len(system) + len(user) <= 6000

    # 审计：engine=llm，citations 只含 note_id
    rows = await _audit_rows("knowledge_question_answered")
    row = next(
        r
        for r in rows
        if r.detail.get("kb_id") == kb and r.detail.get("engine") == "llm"
    )
    assert row.detail["status"] == "answered"
    assert row.detail["citations"] == [note1["id"], note1["id"]]
    dumped = json.dumps(row.detail, ensure_ascii=False)
    assert question not in dumped and quote1 not in dumped and "合法、正当" not in dumped

    # 引用 index 取模型 ref（对应回答里的 [n] 标注）：仅 ref=2 有效时 index=2，仍能定位
    mock_ref = _MockLLM(
        {
            "answer": "仅引用第二段[2]。",
            "citations": [{"ref": 9, "quote": quote1}, {"ref": 2, "quote": quote2}],
            "insufficient": False,
        }
    )
    monkeypatch.setattr(knowledge_router, "build_llm_client", lambda: mock_ref)
    response = await client.post(
        f"{API}/bases/{kb}/ask", json={"question": question}, headers=h
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["engine"] == "llm" and data["status"] == "answered"
    assert [c["index"] for c in data["citations"]] == [2]
    assert data["citations"][0]["quote"] == quote2
    assert data["citations"][0]["chunk_index"] == 1
    assert data["citations"][0]["heading"] == "原则 / 同意"

    # --- 回退：伪造 quote / 越界 ref / 空 answer / 非 dict / LLMError / 其它异常 ---
    # 引用全部不可核验时，正文里的 [n] 即悬空标注 → 回退摘录式
    fallback_cases = [
        (
            _MockLLM(
                {
                    "answer": "编造结论[1]",
                    "citations": [{"ref": 1, "quote": "完全不存在于原文的伪造引用"}],
                    "insufficient": False,
                }
            ),
            "模型回答引用了未核验的片段，已返回原文摘录",
        ),
        (
            _MockLLM(
                {
                    "answer": "越界引用[9]",
                    "citations": [{"ref": 9, "quote": quote1}],
                    "insufficient": False,
                }
            ),
            "模型回答引用了未核验的片段，已返回原文摘录",
        ),
        (
            _MockLLM(
                {
                    "answer": "引用不匹配[2]",
                    "citations": [{"ref": 2, "quote": quote1}],
                    "insufficient": False,
                }
            ),
            "模型回答引用了未核验的片段，已返回原文摘录",
        ),
        (
            _MockLLM({"answer": "", "citations": [], "insufficient": False}),
            "模型输出无法解析，已返回原文摘录",
        ),
        (
            _MockLLM(["not", "a", "dict"]),
            "模型输出无法解析，已返回原文摘录",
        ),
        (
            _MockLLM(exc=LLMError("boom")),
            "模型调用失败，已返回原文摘录",
        ),
        (
            _MockLLM(exc=RuntimeError("boom")),
            "模型调用失败，已返回原文摘录",
        ),
    ]
    for client_mock, expected_reason in fallback_cases:
        monkeypatch.setattr(knowledge_router, "build_llm_client", lambda c=client_mock: c)
        response = await client.post(
            f"{API}/bases/{kb}/ask", json={"question": question}, headers=h
        )
        assert response.status_code == 200, response.text
        fallback = response.json()["data"]
        assert fallback["engine"] == "extractive", fallback
        assert fallback["status"] == "answered"
        assert fallback["model"] == ""
        assert fallback["degraded_reason"] == expected_reason
        assert fallback["answer"].startswith(
            "以下为知识库中与问题最相关的原文摘录（未调用模型生成结论）："
        )
        assert fallback["retrieved_count"] == 3
        assert 1 <= len(fallback["citations"]) <= 3
        assert [c["index"] for c in fallback["citations"]] == list(
            range(1, len(fallback["citations"]) + 1)
        )
        for citation in fallback["citations"]:
            assert citation["quote"] in (note1["content"] + "\n" + note2["content"])
            assert len(citation["quote"]) <= 200

    # --- 悬空 [n] 标注 / 无标注：按「无证据不出结论」回退摘录式 ---
    marker_fallback_cases = [
        # 部分引用有效，但正文 [3] 无对应可核验引用
        (
            {
                "answer": "见[1]与[3]。",
                "citations": [{"ref": 1, "quote": quote1}],
                "insufficient": False,
            },
            "模型回答引用了未核验的片段，已返回原文摘录",
        ),
        # 引用全部无效 + 正文标注 → 悬空标注
        (
            {
                "answer": "见[1]与[3]。",
                "citations": [{"ref": 1, "quote": "伪造引用"}],
                "insufficient": False,
            },
            "模型回答引用了未核验的片段，已返回原文摘录",
        ),
        # 引用有效但正文完全没有任何 [n] 标注 → 不可核验
        (
            {
                "answer": "根据资料，个人信息处理应遵循合法、正当、必要和诚信原则。",
                "citations": [{"ref": 1, "quote": quote1}],
                "insufficient": False,
            },
            "模型回答未标注引用，已返回原文摘录",
        ),
        # 无标注且无引用
        (
            {
                "answer": "根据资料，个人信息处理应遵循合法原则。",
                "citations": [],
                "insufficient": False,
            },
            "模型回答未标注引用，已返回原文摘录",
        ),
    ]
    for payload, expected_reason in marker_fallback_cases:
        marker_mock = _MockLLM(payload)
        monkeypatch.setattr(knowledge_router, "build_llm_client", lambda c=marker_mock: c)
        response = await client.post(
            f"{API}/bases/{kb}/ask", json={"question": question}, headers=h
        )
        assert response.status_code == 200, response.text
        fallback = response.json()["data"]
        assert fallback["engine"] == "extractive", fallback
        assert fallback["status"] == "answered" and fallback["model"] == ""
        assert fallback["degraded_reason"] == expected_reason
        assert fallback["answer"].startswith(
            "以下为知识库中与问题最相关的原文摘录（未调用模型生成结论）："
        )
        assert fallback["retrieved_count"] == 3
        for citation in fallback["citations"]:
            assert citation["quote"] in (note1["content"] + "\n" + note2["content"])

    # --- 标注与引用一一对应时保留 llm；非标注方括号 / Markdown 链接不误判 ---
    marker_ok_cases = [
        # 相邻标注 [1][2] 都要识别；citations 顺序可与正文顺序不同
        (
            {
                "answer": "先看第二段[2]，再看第一段[1][2]。",
                "citations": [
                    {"ref": 2, "quote": quote2},
                    {"ref": 1, "quote": quote1},
                ],
                "insufficient": False,
            },
            [2, 1],
        ),
        # [x] 非标注、[1](url) 是 Markdown 链接、\[9\] 是转义 → 均不当作标注
        (
            {
                "answer": "参见[1](https://example.com)与[x]，转义\\[9\\]不是标注；结论见[1]。",
                "citations": [{"ref": 1, "quote": quote1}],
                "insufficient": False,
            },
            [1],
        ),
    ]
    for payload, expected_indexes in marker_ok_cases:
        ok_mock = _MockLLM(payload)
        monkeypatch.setattr(knowledge_router, "build_llm_client", lambda c=ok_mock: c)
        response = await client.post(
            f"{API}/bases/{kb}/ask", json={"question": question}, headers=h
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["engine"] == "llm" and data["status"] == "answered", data
        assert data["degraded_reason"] == ""
        assert data["answer"] == payload["answer"]
        assert [c["index"] for c in data["citations"]] == expected_indexes
        for citation in data["citations"]:
            assert citation["quote"] in (quote1, quote2)
            assert citation["note_id"] == note1["id"]

    # --- insufficient=true：保留可核验引用（可为空），answer 空时用默认文案 ---
    mock_insufficient = _MockLLM(
        {
            "answer": "知识库中的资料不足以判断该问题的具体适用情形。",
            "citations": [
                {"ref": 1, "quote": quote1},
                {"ref": 2, "quote": "伪造引用"},
            ],
            "insufficient": True,
        }
    )
    monkeypatch.setattr(knowledge_router, "build_llm_client", lambda: mock_insufficient)
    response = await client.post(
        f"{API}/bases/{kb}/ask", json={"question": question}, headers=h
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "insufficient" and data["engine"] == "llm"
    assert data["model"] == model and data["degraded_reason"] == ""
    assert data["answer"] == "知识库中的资料不足以判断该问题的具体适用情形。"
    assert [c["quote"] for c in data["citations"]] == [quote1]
    assert data["citations"][0]["index"] == 1
    assert data["retrieved_count"] == 3

    mock_insufficient_empty = _MockLLM(
        {"answer": "", "citations": [], "insufficient": True}
    )
    monkeypatch.setattr(
        knowledge_router, "build_llm_client", lambda: mock_insufficient_empty
    )
    response = await client.post(
        f"{API}/bases/{kb}/ask", json={"question": question}, headers=h
    )
    data = response.json()["data"]
    assert data["status"] == "insufficient" and data["engine"] == "llm"
    assert data["answer"] == "知识库中检索到的内容不足以回答该问题。"
    assert data["citations"] == [] and data["model"] == model
    assert data["degraded_reason"] == ""

    # --- 引用核验：空白归一化后是连续子串才有效 ---
    mini = (await _create_base(client, tokens["reviewer"], name=_uniq("问答空白")))["id"]
    await _create_note(
        client,
        tokens["reviewer"],
        mini,
        title="告知规则",
        content="# 告知\n\n处理个人信息应当\n取得个人同意。",
    )
    normalized_quote = "处理个人信息应当 取得个人同意。"
    mock_norm = _MockLLM(
        {
            "answer": "处理个人信息应当取得个人同意[1]。",
            "citations": [{"ref": 1, "quote": normalized_quote}],
            "insufficient": False,
        }
    )
    monkeypatch.setattr(knowledge_router, "build_llm_client", lambda: mock_norm)
    response = await client.post(
        f"{API}/bases/{mini}/ask", json={"question": "告知同意"}, headers=h
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["engine"] == "llm" and data["status"] == "answered"
    assert [c["quote"] for c in data["citations"]] == [normalized_quote]
    assert data["citations"][0]["heading"] == "告知"

    # 去掉空白后“拼起来”的 quote 不是连续原文 → 核验失败 → 回退
    mock_join = _MockLLM(
        {
            "answer": "处理个人信息应当取得个人同意[1]。",
            "citations": [{"ref": 1, "quote": "处理个人信息应当取得个人同意。"}],
            "insufficient": False,
        }
    )
    monkeypatch.setattr(knowledge_router, "build_llm_client", lambda: mock_join)
    response = await client.post(
        f"{API}/bases/{mini}/ask", json={"question": "告知同意"}, headers=h
    )
    data = response.json()["data"]
    assert data["engine"] == "extractive"
    assert data["degraded_reason"] == "模型回答引用了未核验的片段，已返回原文摘录"
    assert data["citations"] and data["citations"][0]["quote"] in (
        "处理个人信息应当\n取得个人同意。"
    )


# ---------------------------------------------------------------------------
# 12. 上限：50 个知识库 / 500 篇笔记 / 2,000,000 字总内容
# ---------------------------------------------------------------------------


async def test_limits_bases_notes_and_total_chars(client, tokens):
    # --- 每用户最多 50 个知识库（auditor 只读角色同样适用） ---
    auditor = _h(tokens["auditor"])
    existing = (await client.get(f"{API}/bases", headers=auditor)).json()["data"]["items"]
    for index in range(len(existing), 50):
        response = await client.post(
            f"{API}/bases", json={"name": f"上限库-{index:02d}"}, headers=auditor
        )
        assert response.status_code == 200, response.text
    response = await client.post(f"{API}/bases", json={"name": "第51个库"}, headers=auditor)
    assert response.status_code == 422 and "上限" in response.json()["message"]
    assert (
        len((await client.get(f"{API}/bases", headers=auditor)).json()["data"]["items"])
        == 50
    )

    # --- 每 KB 最多 500 篇（直接铺 499 篇空笔记，避免 500 次 HTTP） ---
    admin = _h(tokens["admin"])
    async with get_session_factory()() as db:
        admin_user = await db.scalar(select(User).where(User.email == ADMIN))
    assert admin_user is not None
    kb = (await _create_base(client, tokens["admin"], name=_uniq("笔记上限")))["id"]
    now = datetime.now(UTC)
    async with get_session_factory()() as db:
        await db.execute(
            insert(KnowledgeNote),
            [
                {
                    "id": str(uuid4()),
                    "tenant_id": TENANT_A,
                    "user_id": admin_user.id,
                    "kb_id": kb,
                    "title": f"种子{i:03d}",
                    "folder": "",
                    "content": "",
                    "tags": [],
                    "aliases": [],
                    "extra_frontmatter": "",
                    "version": 1,
                    "created_at": now,
                    "updated_at": now,
                }
                for i in range(499)
            ],
        )
        await db.commit()
    response = await client.post(
        f"{API}/bases/{kb}/notes", json={"title": "第500篇", "content": ""}, headers=admin
    )
    assert response.status_code == 200, response.text
    response = await client.post(
        f"{API}/bases/{kb}/notes", json={"title": "第501篇", "content": ""}, headers=admin
    )
    assert response.status_code == 422 and "上限" in response.json()["message"]
    response = await client.post(
        f"{API}/bases/{kb}/notes/import",
        json={"notes": [{"title": "导入第501篇", "content": "x"}]},
        headers=admin,
    )
    data = response.json()["data"]
    assert data["created_count"] == 0 and data["skipped_count"] == 1
    assert "上限" in data["skipped"][0]["reason"]
    # 覆盖已有笔记不占新名额
    response = await client.post(
        f"{API}/bases/{kb}/notes/import",
        json={"notes": [{"title": "种子000", "content": "覆盖种子"}], "overwrite": True},
        headers=admin,
    )
    data = response.json()["data"]
    assert data["created_count"] == 1 and data["skipped_count"] == 0
    assert data["created"][0]["version"] == 2

    # --- 每 KB 总内容 ≤ 2,000,000 字（新建 / 更新 / 导入覆盖均检查） ---
    kb2 = (await _create_base(client, tokens["admin"], name=_uniq("内容上限")))["id"]
    small = await _create_note(
        client, tokens["admin"], kb2, title="小笔记", content="小"
    )
    async with get_session_factory()() as db:
        await db.execute(
            insert(KnowledgeNote),
            [
                {
                    "id": str(uuid4()),
                    "tenant_id": TENANT_A,
                    "user_id": admin_user.id,
                    "kb_id": kb2,
                    "title": f"大笔记{i}",
                    "folder": "",
                    "content": "字" * (200_000 if i < 9 else 199_999),
                    "tags": [],
                    "aliases": [],
                    "extra_frontmatter": "",
                    "version": 1,
                    "created_at": now,
                    "updated_at": now,
                }
                for i in range(10)
            ],
        )
        await db.commit()
    # 1 + 9×200,000 + 199,999 = 2,000,000：新建 1 字即超限
    response = await client.post(
        f"{API}/bases/{kb2}/notes", json={"title": "超出", "content": "多"}, headers=admin
    )
    assert response.status_code == 422 and "总内容" in response.json()["message"]
    # 更新：小笔记 1 字 → 2 字会超限；保持 1 字允许
    small_url = f"{API}/bases/{kb2}/notes/{small['id']}"
    response = await client.put(small_url, json={"content": "两字"}, headers=admin)
    assert response.status_code == 422 and "总内容" in response.json()["message"]
    response = await client.put(small_url, json={"content": "同"}, headers=admin)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["version"] == 2
    # 导入覆盖：把大笔记换成 200,000 字 → 2,000,001 超限 → skipped；覆盖小笔记为 1 字 → 允许
    response = await client.post(
        f"{API}/bases/{kb2}/notes/import",
        json={
            "notes": [
                {"title": "大笔记9", "content": "字" * 200_000},
                {"title": "小笔记", "content": "改"},
            ],
            "overwrite": True,
        },
        headers=admin,
    )
    data = response.json()["data"]
    assert data["total"] == 2 and data["created_count"] == 1 and data["skipped_count"] == 1
    assert data["skipped"][0]["title"] == "大笔记9"
    assert "总内容" in data["skipped"][0]["reason"]
    assert data["created"][0]["title"] == "小笔记" and data["created"][0]["version"] == 3


# ---------------------------------------------------------------------------
# 13. 全流程审计事件与不泄露
# ---------------------------------------------------------------------------


async def test_full_flow_audit_events_and_no_content_leak(client, tokens, monkeypatch):
    monkeypatch.setattr(knowledge_router, "build_llm_client", lambda: None)
    h = _h(tokens["reviewer"])
    secret = "机密正文标记" + uuid4().hex[:10]
    qsecret = "机密提问标记" + uuid4().hex[:10]
    base = await _create_base(client, tokens["reviewer"], name=_uniq("审计"))
    kb = base["id"]
    note = await _create_note(
        client, tokens["reviewer"], kb, title="审计笔记", content=f"# 节\n\n{secret} 内容"
    )
    nid = note["id"]
    response = await client.put(
        f"{API}/bases/{kb}/notes/{nid}",
        json={"content": f"# 节\n\n{secret} 更新内容", "tags": ["审计"]},
        headers=h,
    )
    assert response.status_code == 200
    revision = (
        await client.get(f"{API}/bases/{kb}/notes/{nid}/revisions", headers=h)
    ).json()["data"]["items"][0]
    response = await client.post(
        f"{API}/bases/{kb}/notes/{nid}/revisions/{revision['id']}/restore", headers=h
    )
    assert response.status_code == 200
    response = await client.post(
        f"{API}/bases/{kb}/notes/import",
        json={"notes": [{"title": "导入审计", "content": f"{secret} 导入"}]},
        headers=h,
    )
    assert response.status_code == 200
    response = await client.post(
        f"{API}/bases/{kb}/ask",
        json={"question": f"{qsecret} 关于{secret}的问题"},
        headers=h,
    )
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "answered"
    response = await client.patch(
        f"{API}/bases/{kb}", json={"description": "更新审计"}, headers=h
    )
    assert response.status_code == 200
    notes = (await client.get(f"{API}/bases/{kb}/notes", headers=h)).json()["data"]["items"]
    imported = next(item for item in notes if item["title"] == "导入审计")
    response = await client.delete(
        f"{API}/bases/{kb}/notes/{imported['id']}", headers=h
    )
    assert response.status_code == 200
    response = await client.delete(f"{API}/bases/{kb}", headers=h)
    assert response.status_code == 200

    expected = {
        "knowledge_base_created",
        "knowledge_base_updated",
        "knowledge_base_deleted",
        "knowledge_note_created",
        "knowledge_note_updated",
        "knowledge_note_deleted",
        "knowledge_note_imported",
        "knowledge_note_restored",
        "knowledge_question_answered",
    }
    async with get_session_factory()() as db:
        rows = list(
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.tenant_id == TENANT_A,
                    AuditLog.actor_email == REVIEWER,
                    AuditLog.event.in_(expected),
                )
            )
        )
    assert expected <= {row.event for row in rows}
    for row in rows:
        assert row.actor_id and row.tenant_id == TENANT_A
        dumped = json.dumps(row.detail, ensure_ascii=False)
        assert secret not in dumped and qsecret not in dumped
        assert "审计笔记" not in dumped and "导入审计" not in dumped
        assert "更新审计" not in dumped and "关于" not in dumped


# ---------------------------------------------------------------------------
# 14. 纯函数：校验 / 链接 / 分块 / 检索 / 引用核验 / 提示词
# ---------------------------------------------------------------------------


def test_normalization_helpers():
    assert normalize_title("  Hello.  ") == "Hello"
    assert normalize_title("a" * 120) == "a" * 120
    assert normalize_folder("\\a\\b//c/") == "a/b/c"
    assert normalize_folder("  ") == "" and normalize_folder(None) == ""
    assert normalize_folder("a / b") == "a/b"
    assert normalize_tags([" #Tag ", "tag", "", "#", "B"]) == ["Tag", "B"]
    assert normalize_aliases([" A ", "a", "", "B"]) == ["A", "B"]
    for bad in ("", "..", ".", "a/b", "a" * 121, "a\nb"):
        try:
            normalize_title(bad)
        except InvalidPayloadError:
            pass
        else:  # pragma: no cover - 断言失败路径
            raise AssertionError(f"标题应被拒绝：{bad!r}")
    for bad in ("a/../b", "a/./b", "a" * 61, "a/b/c/d/e/f/g", "a:b"):
        try:
            normalize_folder(bad)
        except InvalidPayloadError:
            pass
        else:  # pragma: no cover
            raise AssertionError(f"文件夹应被拒绝：{bad!r}")


def test_wikilink_extract_rewrite_and_context():
    text = (
        "[[Alpha]] 与 [[Alpha#章节|别名]]，还有 [[ Beta | 显示 ]] 和 [[Gamma#OnlyHeading]]。\n"
        "`[[InlineCode]]` 与 ``[[DoubleTick]]`` 不算；\n"
        "```md\n[[Fenced]]\n# 不是标题\n```\n"
        "~~~\n[[TildeFenced]]\n~~~\n"
        "[[#仅锚点]] [[alpha]] [[a|b|c]]\n"
    )
    assert extract_wikilinks(text) == ["Alpha", "Beta", "Gamma", "a"]
    assert extract_wikilinks("没有链接") == []

    rewrite_src = (
        "[[Alpha]] [[alpha#章节|别名]] [[Alpha#只标题]] `[[Alpha]]`\n"
        "```\n[[Alpha]]\n```\n"
        "[[Beta]] [[Alpha|自定义|管道]]"
    )
    expected = (
        "[[NewTitle]] [[NewTitle#章节|别名]] [[NewTitle#只标题]] `[[Alpha]]`\n"
        "```\n[[Alpha]]\n```\n"
        "[[Beta]] [[NewTitle|自定义|管道]]"
    )
    rewritten, count = rewrite_wikilinks_with_count(rewrite_src, "alpha", "NewTitle")
    assert rewritten == expected and count == 4
    assert rewrite_wikilinks(rewrite_src, "alpha", "NewTitle") == expected
    # 无匹配 → 原样返回
    assert rewrite_wikilinks("[[Beta]]", "Alpha", "NewTitle") == "[[Beta]]"
    assert rewrite_wikilinks_with_count("", "Alpha", "NewTitle") == ("", 0)

    # 反链上下文：普通行 / 超长行开窗 / 多行
    multiline = "第一行\n含 [[目标]] 的第二行\n第三行"
    assert backlink_context(multiline, "目标") == "含 [[目标]] 的第二行"
    long_line = "前言" * 100 + " [[目标]] " + "后文" * 100
    context = backlink_context(long_line, "目标", limit=160)
    assert context and len(context) <= 160 and "[[目标]]" in context
    assert context.startswith("…") and context.endswith("…")
    assert backlink_context("没有链接", "目标") is None
    assert backlink_context("`[[目标]]` 在代码里", "目标") is None


def test_alias_link_targets_backlink_context_and_answer_marker_extraction():
    # 标题优先：别名不得覆盖任何笔记标题；别名之间先到先得；空别名跳过
    targets = build_link_targets(
        [
            ("Alpha", "n1", ["Beta", "", "  ", "alpha", "Gamma", "Gamma"]),
            ("Beta", "n2", ["Gamma"]),
            ("", "n3", []),
        ]
    )
    assert targets["alpha"] == ("Alpha", "n1")
    assert targets["beta"] == ("Beta", "n2")  # 标题优先于 Alpha 的别名
    assert targets["gamma"] == ("Alpha", "n1")  # 先出现的别名先到先得
    assert "" not in targets
    assert "gamma" in targets
    # 别名链接解析出 target_id，标题字段返回规范标题
    links = resolve_outgoing_links(
        "[[Beta]] [[Gamma]] [[ALPHA]] [[gamma#h|x]] [[缺失]]", targets
    )
    assert links == [
        {"title": "Beta", "target_id": "n2"},
        {"title": "Alpha", "target_id": "n1"},
        {"title": "Alpha", "target_id": "n1"},
        {"title": "缺失", "target_id": None},
    ]
    # 反链：标题或任意等价别名（含 #heading / |alias）都能命中，大小写不敏感
    content = "见 [[beta#章节|显示]] 与 [[ALPHA]]。"
    assert backlink_context_for(content, ["Alpha", "Beta"]) == content
    assert backlink_context_for(content, ["alpha"]) == content
    assert backlink_context_for(content, ["Gamma"]) is None
    assert backlink_context_for(content, ["", "  "]) is None
    # 多个命中的行只取首个链接所在行
    multi = "第一行 [[Beta]]\n第二行 [[Alpha]]"
    assert backlink_context_for(multi, ["Alpha", "Beta"]) == "第一行 [[Beta]]"
    assert backlink_context_for(multi, ["Alpha"]) == "第二行 [[Alpha]]"

    # 回答标注：[n] 纯数字方括号；排除 [x]、Markdown 链接 [n](url)、转义 \[n\]、带空格
    answer = (
        "见[1]与[3]，相邻[1][2]；[x] 非标注；[4](https://example.com) 是链接；"
        "转义\\[5\\] 不算；[ 6 ] 与 [7.] 也不算。"
    )
    assert extract_answer_refs(answer) == [1, 3, 1, 2]
    assert extract_answer_refs("没有标注") == []
    assert extract_answer_refs("") == []


def test_chunk_markdown_headings_offsets_and_code_fence():
    content = (
        "前言部分，没有标题。\n\n"
        "# 一级标题\n\n"
        "一级正文，介绍个人信息。\n\n"
        "## 二级标题\n\n"
        "二级正文第一段。\n\n"
        "### 三级标题\n\n"
        "三级正文。\n\n"
        "## 回到二级\n\n"
        "```python\n# 这不是标题\nprint('hello')\n```\n\n"
        "结束段落。\n"
    )
    chunks = chunk_markdown(content)
    assert [c.heading for c in chunks] == [
        "",
        "一级标题",
        "一级标题 / 二级标题",
        "一级标题 / 二级标题 / 三级标题",
        "一级标题 / 回到二级",
    ]
    for chunk in chunks:
        assert chunk.content and chunk.content == content[chunk.char_start : chunk.char_end]
        assert 0 <= chunk.char_start < chunk.char_end <= len(content)
        assert chunk.heading != "" or chunk is chunks[0]
        assert len(chunk.heading) <= 300
        assert chunk.content.strip() == chunk.content
    assert chunks[0].content == "前言部分，没有标题。"
    assert chunks[1].content == "一级正文，介绍个人信息。"
    assert chunks[2].content == "二级正文第一段。"
    assert "这不是标题" in chunks[-1].content and "print('hello')" in chunks[-1].content
    assert "# 这不是标题" not in chunks[-1].heading
    # 空 / 纯空白 / 只有标题 → 无 chunk
    assert chunk_markdown("") == []
    assert chunk_markdown("   \n\n\t ") == []
    assert chunk_markdown("# 只有标题\n\n## 也是标题\n") == []
    # 标题路径上限 300 字
    h1, h2, h3, h4 = "一" * 80, "二" * 80, "三" * 80, "四" * 80
    deep = f"# {h1}\n\nA\n\n## {h2}\n\nB\n\n### {h3}\n\nC\n\n#### {h4}\n\nD\n"
    deep_chunks = chunk_markdown(deep)
    assert all(len(c.heading) <= 300 for c in deep_chunks)
    assert deep_chunks[-1].heading == f"{h1} / {h2} / {h3} / {h4}"[:300]


def test_chunk_markdown_long_sections_overlap_and_bounds():
    para = "".join(
        f"第{i}条：个人信息处理应当遵循合法、正当、必要和诚信原则，不得过度收集。"
        for i in range(1, 30)
    )
    content = "# 长章节\n\n" + para
    chunks = chunk_markdown(content)
    assert len(chunks) >= 3
    assert all(c.heading == "长章节" for c in chunks)
    for chunk in chunks:
        assert 0 < len(chunk.content) <= 800
        assert content[chunk.char_start : chunk.char_end] == chunk.content
        assert chunk.content.strip() == chunk.content
    for prev, nxt in zip(chunks, chunks[1:], strict=False):
        assert nxt.char_start > prev.char_start
        assert nxt.char_start < prev.char_end
        overlap = prev.char_end - nxt.char_start
        assert 60 <= overlap <= 75, overlap
    assert chunks[0].char_start == content.index("第1条")
    assert chunks[-1].char_end == len(content.rstrip())
    # 软目标：正常标点文本块长在 300–600 之间
    assert all(len(c.content) <= 600 for c in chunks[:-1])

    # 无任何标点的超长文本：硬切 800，重叠 75，仍可连续引用
    hard = "甲" * 2000
    hard_chunks = chunk_markdown(hard)
    assert len(hard_chunks) == 3
    assert [len(c.content) for c in hard_chunks] == [800, 800, 550]
    assert [c.char_start for c in hard_chunks] == [0, 725, 1450]
    for chunk in hard_chunks:
        assert hard[chunk.char_start : chunk.char_end] == chunk.content
    assert hard_chunks[1].char_start == hard_chunks[0].char_end - 75
    assert hard_chunks[2].char_start == hard_chunks[1].char_end - 75


def _rec(
    chunk_id: str,
    note_id: str,
    title: str,
    content: str,
    *,
    heading: str = "",
    tags: list[str] | None = None,
    chunk_index: int = 0,
) -> ChunkRecord:
    return ChunkRecord(
        chunk_id=chunk_id,
        note_id=note_id,
        note_title=title,
        folder="",
        tags=list(tags or []),
        heading=heading,
        content=content,
        chunk_index=chunk_index,
    )


def test_tokenize_and_query_terms():
    tokens = tokenize("个人信息保护法是什么？")
    assert {"个人", "人信", "信息", "息保", "保护", "护法"}.issubset(set(tokens))
    assert "什么" not in tokens
    assert tokenize("What is the Data Retention policy?") == ["data", "retention", "policy"]
    assert tokenize("a I gdpr") == ["gdpr"]  # 单字母英文丢弃
    assert tokenize("税") == ["税"]  # 单字中文保留
    assert query_terms("个人信息") == ["个人", "人信", "信息"]
    # 全是停用词时回退为去标点的原短语
    assert query_terms("什么？") == ["什么"]
    assert query_terms("   ") == []


def test_retrieve_chunks_idf_ranking_boosts_and_ties():
    chunks = [
        _rec("c1", "n1", "差旅制度", "差旅费用报销需要提交发票。"),
        _rec("c2", "n2", "数据留存", "个人信息保存期限应当为实现处理目的所必要的最短时间。"),
        _rec("c3", "n3", "制度总览", "本制度说明公司治理结构。", heading="个人信息保护"),
        _rec("c4", "n4", "合规手册", "公司应当建立合规体系。", tags=["个人信息"]),
        _rec("c5", "n5", "无关", "完全无关的文本内容。"),
    ]
    hits = retrieve_chunks(chunks, "个人信息保存期限是多久？", limit=10)
    assert hits and hits[0].chunk_id == "c2"
    assert all(hit.score > 0 for hit in hits)
    assert "c5" not in [hit.chunk_id for hit in hits]
    # 得分倒序
    scores = [hit.score for hit in hits]
    assert scores == sorted(scores, reverse=True)
    # 只返回 score>0 的块；limit 生效
    assert len(retrieve_chunks(chunks, "个人信息", limit=1)) == 1
    assert retrieve_chunks(chunks, "", limit=5) == []
    assert retrieve_chunks(chunks, "量子纠缠", limit=5) == []
    assert retrieve_chunks(chunks, "个人信息", limit=0) == []

    # 标题 / heading / 标签加分：c3（heading 命中）与 c4（标签命中）排在仅正文一次命中的 c2 前；
    # c3 与 c4 同分，按 note_title（"制度总览" < "合规手册"）打破并列
    personal = retrieve_chunks(chunks, "个人信息", limit=10)
    assert [hit.chunk_id for hit in personal] == ["c3", "c4", "c2"]
    assert personal[0].heading == "个人信息保护"

    # 标题命中：查询“数据留存”只命中 c2（标题加权，正文未出现）
    assert [hit.chunk_id for hit in retrieve_chunks(chunks, "数据留存", limit=5)] == ["c2"]

    # 同分并列：按 chunk_index 升序
    tie_chunks = [
        _rec("t1", "nt", "同分笔记", "个人信息", chunk_index=1),
        _rec("t0", "nt", "同分笔记", "个人信息", chunk_index=0),
    ]
    tie_hits = retrieve_chunks(tie_chunks, "个人信息", limit=5)
    assert [hit.chunk_index for hit in tie_hits] == [0, 1]

    # 英文按词（整词）：data 命中，ai 不应命中 said
    en_chunks = [
        _rec("e1", "ne1", "Policy", "We keep personal data for data retention."),
        _rec("e2", "ne2", "Other", "He said nothing about it."),
    ]
    en_hits = retrieve_chunks(en_chunks, "What is the data retention policy?", limit=5)
    assert [hit.chunk_id for hit in en_hits] == ["e1"]
    assert retrieve_chunks(en_chunks, "ai", limit=5) == []


def test_search_notes_title_tag_body_and_snippet():
    n1 = SearchNote(
        note_id="n1",
        title="个人信息保护手册",
        content="总览内容",
        chunks=[_rec("a", "n1", "个人信息保护手册", "总览内容")],
    )
    n2 = SearchNote(
        note_id="n2",
        title="制度",
        content="处理个人信息应遵循原则",
        chunks=[_rec("b", "n2", "制度", "处理个人信息应遵循原则")],
    )
    n3 = SearchNote(
        note_id="n3",
        title="术语",
        tags=["个人信息"],
        content="术语说明",
        chunks=[_rec("c", "n3", "术语", "术语说明", tags=["个人信息"])],
    )
    n4 = SearchNote(note_id="n4", title="空笔记", content="", chunks=[])
    n5 = SearchNote(
        note_id="n5", title="无关", content="差旅", chunks=[_rec("e", "n5", "无关", "差旅")]
    )
    hits = search_notes([n1, n2, n3, n4, n5], "个人信息")
    assert {hit.note_id for hit in hits} == {"n1", "n2", "n3"}
    by_id = {hit.note_id: hit for hit in hits}
    for note_id in ("n1", "n2", "n3"):
        assert "个人信息" in by_id[note_id].snippet
        assert len(by_id[note_id].snippet) <= 160
    assert "标签：个人信息" in by_id["n3"].snippet
    assert [hit.score for hit in hits] == sorted([hit.score for hit in hits], reverse=True)
    assert search_notes([n1, n2, n3, n4, n5], "量子") == []
    assert search_notes([n1, n2, n3, n4, n5], "个人信息", limit=2) == hits[:2]
    # 空正文笔记也能按标题命中（无 chunk）
    empty_hit = search_notes(
        [SearchNote(note_id="ne", title="空正文个人信息", content="", chunks=[])], "个人信息"
    )
    assert [hit.note_id for hit in empty_hit] == ["ne"]
    assert "个人信息" in empty_hit[0].snippet

    # snippet：正文命中附近约 140 字，带省略号，不整篇返回
    long_content = "开头" * 200 + "命中关键词" + "结尾" * 200
    snippet = build_snippet(long_content, "", "标题", [], ["关键词"])
    assert "命中关键词" in snippet and len(snippet) <= 160
    assert snippet.startswith("…") and snippet.endswith("…")
    # 摘要：去 Markdown、≤140
    excerpt = make_excerpt("# 标题\n\n**加粗**与[链接](http://x) 和 `code`\n\n- 列表项", 140)
    assert "#" not in excerpt and "**" not in excerpt and "http" not in excerpt
    assert "标题" in excerpt and "加粗" in excerpt and "链接" in excerpt
    assert len(make_excerpt("字" * 500, 140)) == 140
    assert make_excerpt("", 140) == ""


def test_quote_verification_and_llm_message_bounds():
    content = "处理个人信息应当\n取得个人同意。"
    assert normalize_ws("  a \n\t b  ") == "a b"
    assert verify_quote("处理个人信息应当 取得个人同意。", content) is True
    assert verify_quote("处理个人信息应当\n取得个人同意。", content) is True
    # 去掉空白拼起来的句子不是连续原文
    assert verify_quote("处理个人信息应当取得个人同意。", content) is False
    assert verify_quote("编造内容", content) is False
    assert verify_quote("", content) is False
    assert verify_quote(None, content) is False

    hits = [
        _rec("c1", "n1", "T", content),
        _rec("c2", "n2", "T2", "另一段原文。"),
    ]
    verified = verify_citations(
        [
            {"ref": 1, "quote": "处理个人信息应当 取得个人同意。"},
            {"ref": 2, "quote": "另一段原文。"},
            {"ref": 3, "quote": "越界引用"},
            {"ref": 0, "quote": "另一段原文。"},
            {"ref": True, "quote": "另一段原文。"},
            {"ref": "2", "quote": "另一段原文。"},
            {"ref": 2, "quote": "编造内容"},
            {"ref": 1, "quote": "  处理个人信息应当 取得个人同意。 "},  # 重复 → 去重
            {"ref": 1, "quote": ""},
            "bad",
            None,
        ],
        hits,
    )
    assert [(item.ref, item.quote, item.chunk_index) for item in verified] == [
        (1, "处理个人信息应当 取得个人同意。", 0),
        (2, "另一段原文。", 1),
    ]
    assert verify_citations("not-a-list", hits) == []

    # 用户消息：带编号片段；超长问题 + 10 段长文仍 ≤ 5000 字且保留结尾 JSON 提示
    many = [
        _rec(
            f"c{i}",
            f"n{i}",
            f"笔记{i}",
            "长内容" * 300,
            heading="章节",
            chunk_index=i,
        )
        for i in range(10)
    ]
    message = build_user_message("问" * 1000, many)
    assert len(message) <= 5000
    assert "## 问题" in message and "[1]" in message and "[10]" in message
    assert "后文略" in message
    assert message.rstrip().endswith("JSON。")
    # 问题不超长时每段预算充足，保留完整 chunk 文本
    short = build_user_message("问题", many)
    assert len(short) <= 5000 and "长内容" in short
    # 片段短、数量少时不应截断
    few = [
        _rec("a", "na", "笔记A", "短内容" * 10),
        _rec("b", "nb", "笔记B", "另一段" * 10),
    ]
    compact = build_user_message("问题", few)
    assert len(compact) <= 5000 and "后文略" not in compact
    assert "短内容" * 10 in compact and "另一段" * 10 in compact

    # 提示词文件与版本
    prompt = PROMPT_PATH.read_text(encoding="utf-8")
    assert PROMPT_PATH.name == "knowledge_rag_v1.md"
    assert PROMPT_VERSION == "knowledge-rag-v1"
    for needle in ("检索片段", "JSON", "quote", "insufficient", "[1]", "连续原文"):
        assert needle in prompt, needle
    assert kb_markdown.EXTRACTIVE_PREFIX.startswith("以下为知识库中与问题最相关的原文摘录")
    assert kb_markdown.NO_HIT_ANSWER == "知识库中没有找到与该问题相关的内容，暂不能回答。"


def test_rag_channel_parse_requires_all_markers_backed():
    hits = [
        _rec("c1", "n1", "T1", "甲原文。"),
        _rec("c2", "n2", "T2", "乙原文。"),
    ]
    ok = KnowledgeRagChannel.parse(
        {
            "answer": "见[1]与[2]。",
            "citations": [{"ref": 1, "quote": "甲原文。"}, {"ref": 2, "quote": "乙原文。"}],
            "insufficient": False,
        },
        hits,
    )
    assert ok.error == "" and ok.insufficient is False and ok.answer == "见[1]与[2]。"
    assert [(c.ref, c.quote, c.chunk_index) for c in ok.citations] == [
        (1, "甲原文。", 0),
        (2, "乙原文。", 1),
    ]
    # 悬空标注 [3]：ref=3 不存在 → 整段不可用（由路由回退摘录式）
    dangling = KnowledgeRagChannel.parse(
        {
            "answer": "见[1]与[3]。",
            "citations": [{"ref": 1, "quote": "甲原文。"}],
            "insufficient": False,
        },
        hits,
    )
    assert dangling.answer is None and dangling.error == "模型回答引用了未核验的片段"
    # ref=2 的 quote 被丢弃（伪造）→ 正文 [2] 悬空 → 回退
    lost_quote = KnowledgeRagChannel.parse(
        {
            "answer": "见[1]与[2]。",
            "citations": [
                {"ref": 1, "quote": "甲原文。"},
                {"ref": 2, "quote": "伪造的乙原文"},
            ],
            "insufficient": False,
        },
        hits,
    )
    assert lost_quote.answer is None and lost_quote.error == "模型回答引用了未核验的片段"
    # 完全没有任何 [n] 标注 → 不可核验 → 回退
    unmarked = KnowledgeRagChannel.parse(
        {
            "answer": "根据资料，甲原文如此。",
            "citations": [{"ref": 1, "quote": "甲原文。"}],
            "insufficient": False,
        },
        hits,
    )
    assert unmarked.answer is None and unmarked.error == "模型回答未标注引用"
    # 相邻标注 [1][2] 均识别；同一 ref 的重复引用只保留第一条
    adjacent = KnowledgeRagChannel.parse(
        {
            "answer": "见[1][2]。",
            "citations": [
                {"ref": 1, "quote": "甲原文。"},
                {"ref": 1, "quote": "甲原文。"},
                {"ref": 2, "quote": "乙原文。"},
            ],
            "insufficient": False,
        },
        hits,
    )
    assert adjacent.answer == "见[1][2]。"
    assert [(c.ref, c.quote) for c in adjacent.citations] == [
        (1, "甲原文。"),
        (2, "乙原文。"),
    ]
    # 非标注方括号 / Markdown 链接不参与悬空校验
    markdown_link = KnowledgeRagChannel.parse(
        {
            "answer": "见[1](https://example.com)、[x] 与 \\[9\\]，结论见[1]。",
            "citations": [{"ref": 1, "quote": "甲原文。"}],
            "insufficient": False,
        },
        hits,
    )
    assert markdown_link.error == "" and markdown_link.answer is not None
    # insufficient=true 是正常拒答：可不带标注、可无可核验引用
    refusal = KnowledgeRagChannel.parse(
        {"answer": "资料不足以回答。", "citations": [], "insufficient": True}, hits
    )
    assert refusal.insufficient is True and refusal.answer == "资料不足以回答。"
    assert refusal.error == "" and refusal.citations == []
