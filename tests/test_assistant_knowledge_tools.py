"""对话助手（CR-387）：云端个人知识库只读检索 / 读取工具。"""

from uuid import uuid4

from conftest import TENANT_A, auth_header

from idca.domains.assistant.tools import (
    TOOL_SPECS,
    ToolContext,
    execute_tool,
    openai_tool_definitions,
)
from idca.platform.db import get_session_factory

API = "/api/v1/knowledge"


def _ctx(user_id: str, *, permissions: frozenset[str] = frozenset({"document:read"})):
    return ToolContext(
        tenant_id=TENANT_A,
        user_id=user_id,
        user_email=f"{user_id}@test.local",
        permissions=permissions,
        hook_state={},
    )


async def _create_kb_fixture(client, tokens, token: str):
    reviewer = auth_header(tokens["reviewer"])
    base = (
        await client.post(
            f"{API}/bases",
            json={"name": f"助手知识库-{token}", "description": "助手工具测试"},
            headers=reviewer,
        )
    ).json()["data"]
    note = (
        await client.post(
            f"{API}/bases/{base['id']}/notes",
            json={
                "title": f"跨境合同审查手册-{token}",
                "content": (
                    f"跨境合同审查手册 {token}\n\n"
                    "数据出境前需完成个人信息保护影响评估（PIA），并留存评估报告。\n"
                    "本笔记仅属于 reviewer 的云端知识库。"
                ),
                "folder": "合规/出境",
                "tags": ["出境", "手册"],
            },
            headers=reviewer,
        )
    ).json()["data"]
    return reviewer, base, note


async def test_knowledge_tool_registry_is_read_only_and_document_scoped():
    assert set(TOOL_SPECS) >= {
        "workspace_overview",
        "search_law_articles",
        "search_knowledge_base",
        "read_knowledge_note",
    }
    search = TOOL_SPECS["search_knowledge_base"]
    read = TOOL_SPECS["read_knowledge_note"]
    assert search.read_only is True and read.read_only is True
    assert search.permission == "document:read"
    assert read.permission == "document:read"
    names = {
        item["function"]["name"] for item in openai_tool_definitions()
    }
    assert {"search_knowledge_base", "read_knowledge_note"} <= names
    assert "本地" in search.description  # 明确不覆盖浏览器本地知识库


async def test_search_and_read_own_cloud_knowledge_base(client, tokens):
    token = uuid4().hex[:10]
    reviewer, base, note = await _create_kb_fixture(client, tokens, token)
    try:
        me = (await client.get("/api/v1/auth/me", headers=reviewer)).json()["data"]
        ctx = _ctx(me["id"])
        async with get_session_factory()() as session:
            found = await execute_tool(
                session,
                ctx,
                "search_knowledge_base",
                {"query": token, "limit": 3},
            )
            assert found.ok is True, found.summary
            assert found.data["searched_bases"] >= 1
            hits = found.data["hits"]
            assert any(hit["note_id"] == note["id"] for hit in hits)
            hit = next(hit for hit in hits if hit["note_id"] == note["id"])
            assert hit["kb_id"] == base["id"]
            assert hit["kb_name"] == base["name"]
            assert "跨境合同审查手册" in hit["title"]
            assert hit["folder"] == "合规/出境"
            assert "出境" in hit["tags"]
            assert hit["snippet"]
            assert "跨境合同审查手册" in found.summary

            scoped = await execute_tool(
                session,
                ctx,
                "search_knowledge_base",
                {"query": token, "kb_id": base["id"], "limit": 1},
            )
            assert scoped.ok is True
            assert scoped.data["searched_bases"] == 1
            assert scoped.data["hits"][0]["note_id"] == note["id"]

            detail = await execute_tool(
                session,
                ctx,
                "read_knowledge_note",
                {"kb_id": base["id"], "note_id": note["id"]},
            )
            assert detail.ok is True
            assert detail.data["title"] == note["title"]
            assert detail.data["content_chars"] == len(note["content"])
            assert detail.data["truncated"] is False
            assert token in detail.summary
            assert "个人信息保护影响评估" in detail.summary
    finally:
        await client.delete(f"{API}/bases/{base['id']}", headers=reviewer)


async def test_knowledge_tools_are_isolated_to_own_account(client, tokens):
    token = uuid4().hex[:10]
    reviewer, base, note = await _create_kb_fixture(client, tokens, token)
    try:
        admin = auth_header(tokens["admin"])
        admin_me = (await client.get("/api/v1/auth/me", headers=admin)).json()["data"]
        reviewer_me = (await client.get("/api/v1/auth/me", headers=reviewer)).json()["data"]
        assert admin_me["id"] != reviewer_me["id"]

        async with get_session_factory()() as session:
            admin_ctx = _ctx(admin_me["id"])
            searched = await execute_tool(
                session,
                admin_ctx,
                "search_knowledge_base",
                {"query": token},
            )
            assert searched.ok is True
            assert not any(
                hit["note_id"] == note["id"] for hit in searched.data["hits"]
            )
            assert (
                "还没有云端知识库" in searched.summary
                or "未在当前账号的云端知识库中检索到" in searched.summary
            )

            by_id = await execute_tool(
                session,
                admin_ctx,
                "search_knowledge_base",
                {"query": token, "kb_id": base["id"]},
            )
            assert by_id.ok is False
            assert by_id.code == "not_found"
            assert "不存在或无权访问" in by_id.summary

            note_read = await execute_tool(
                session,
                admin_ctx,
                "read_knowledge_note",
                {"kb_id": base["id"], "note_id": note["id"]},
            )
            assert note_read.ok is False
            assert note_read.code == "not_found"

            nobody_ctx = _ctx(admin_me["id"], permissions=frozenset())
            denied = await execute_tool(
                session,
                nobody_ctx,
                "search_knowledge_base",
                {"query": token},
            )
            assert denied.ok is False
            assert denied.code == "permission_denied"
            assert "document:read" in denied.summary
    finally:
        await client.delete(f"{API}/bases/{base['id']}", headers=reviewer)


async def test_no_cloud_base_returns_helpful_empty_result(client, tokens):
    # 使用一个没有云端知识库的账号（auditor 在测试库中没有创建过知识库）
    auditor = auth_header(tokens["auditor"])
    me = (await client.get("/api/v1/auth/me", headers=auditor)).json()["data"]
    async with get_session_factory()() as session:
        # 该账号若之前由其它测试建过库，只验证结果仍是空/无命中而不是报错
        outcome = await execute_tool(
            session,
            _ctx(me["id"]),
            "search_knowledge_base",
            {"query": "不存在的唯一查询词-zzzz"},
        )
        assert outcome.ok is True
        assert outcome.data["hits"] == []
        if outcome.data["searched_bases"] == 0:
            assert "还没有云端知识库" in outcome.summary
        else:
            assert "未在当前账号的云端知识库中检索到" in outcome.summary
