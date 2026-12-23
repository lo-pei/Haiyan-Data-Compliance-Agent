"""对话助手运行时（CR-368）：SSE 事件契约、只读工具与租户隔离。"""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from conftest import TENANT_A, auth_header
from sqlalchemy import delete, select

from idca.domains.assistant import runtime as assistant_runtime
from idca.domains.assistant.tools import (
    TOOL_SPECS,
    ToolContext,
    execute_tool,
)
from idca.domains.law.service import (
    builtin_corpus_file,
    load_corpus_file,
    normalize_corpus,
)
from idca.llm import LLMError
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory
from idca.platform.models import AuditLog, Document, LawArticle, Review

ASSISTANT_RUNS = "/api/v1/assistant/runs"


@pytest.fixture(autouse=True)
def _fast_runtime(monkeypatch):
    # 本地规划器的展示停顿只为浏览器可见性，测试里归零以保持用例快速。
    monkeypatch.setattr(assistant_runtime, "_PHASE_PAUSE_SECONDS", 0.0)
    monkeypatch.setattr(assistant_runtime, "_CHUNK_PAUSE_SECONDS", 0.0)
    # 默认用例断言本地规划器契约；不依赖开发机 .env 是否配置了真实模型。
    base_settings = get_settings()
    monkeypatch.setattr(
        assistant_runtime,
        "get_settings",
        lambda: base_settings.model_copy(
            update={"assistant_llm_enabled": False, "llm_enabled": False}
        ),
    )


def _events(response) -> list[dict]:
    events: list[dict] = []
    for line in response.text.splitlines():
        if not line.startswith("data:"):
            continue
        events.append(json.loads(line[len("data:") :].strip()))
    return events


def _blocks(events: list[dict], event_type: str) -> list[dict]:
    return [
        block
        for event in events
        if event.get("type") == event_type
        for block in event["message"]["content"]
    ]


async def test_assistant_stream_contract_and_audit(client, tokens):
    response = await client.post(
        ASSISTANT_RUNS,
        json={
            "messages": [{"role": "user", "text": "你好"}],
            "session_id": "s-assistant-test",
        },
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")

    events = _events(response)
    types = [event["type"] for event in events]
    assert types[0] == "system"
    assert events[0]["subtype"] == "init"
    assert events[0]["model"] == "idca-local-planner"
    assert events[0]["permission_mode"] == "read_only"
    assert "workspace_overview" in events[0]["tools"]
    assert types[-1] == "result"

    blocks = _blocks(events, "assistant")
    assert [block["type"] for block in blocks] == [
        "thinking",
        "tool_use",
        "thinking",
        "text",
    ]
    tool_use = blocks[1]
    assert tool_use["name"] == "workspace_overview"
    assert tool_use["title"] == "查看合规工作区概览"
    assert tool_use["input"] == {}

    results = _blocks(events, "user")
    assert len(results) == 1
    tool_result = results[0]
    assert tool_result["type"] == "tool_result"
    assert tool_result["tool_use_id"] == tool_use["id"]
    assert tool_result["is_error"] is False
    assert "文档" in tool_result["content"]
    assert isinstance(tool_result["data"]["document_count"], int)

    deltas = [
        event["event"]["delta"]["text"]
        for event in events
        if event["type"] == "stream_event"
    ]
    result = events[-1]
    assert result["subtype"] == "success"
    assert result["is_error"] is False
    assert result["session_id"] == "s-assistant-test"
    assert result["engine"] == "local"
    assert result["result"] == "".join(deltas) == blocks[-1]["text"]
    assert result["reply"]["title"] == "还没识别到具体流程"
    assert result["reply"]["body"].startswith("可以换个说法再描述一次")
    assert result["reply"]["body"].count("当前工作区") == 1
    assert result["reply"]["actions"][0]["href"] == "/workbench"
    assert result["tool_calls"] == [
        {"name": "workspace_overview", "ok": True, "code": ""}
    ]

    async with get_session_factory()() as db:
        rows = list(
            await db.scalars(
                select(AuditLog).where(
                    AuditLog.tenant_id == TENANT_A,
                    AuditLog.event == "assistant_run_completed",
                )
            )
        )
    matched = [row for row in rows if row.detail.get("run_id") == result["run_id"]]
    assert len(matched) == 1
    detail = matched[0].detail
    assert detail["intent"] == "fallback"
    assert detail["tool"] == "workspace_overview"
    assert detail["tool_ok"] is True
    # 审计只留元数据：不写用户原文/回复正文。
    assert "text" not in detail
    assert detail["chars_in"] == len("你好")


async def test_assistant_law_intent_calls_law_search_tool(client, tokens):
    payload = load_corpus_file(builtin_corpus_file("PIPL"))
    row = next(
        item for item in normalize_corpus(payload) if item["article_no"] == "第十七条"
    )
    async with get_session_factory()() as db:
        existing = await db.scalar(
            select(LawArticle).where(
                LawArticle.law_code == "PIPL", LawArticle.article_no == "第十七条"
            )
        )
        inserted = existing is None
        if inserted:
            db.add(LawArticle(**row))
            await db.commit()
    try:
        response = await client.post(
            ASSISTANT_RUNS,
            json={"messages": [{"role": "user", "text": "请检索个人信息保护法第十七条的条文"}]},
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 200, response.text
        events = _events(response)
        blocks = _blocks(events, "assistant")
        tool_use = next(block for block in blocks if block["type"] == "tool_use")
        assert tool_use["name"] == "search_law_articles"
        assert tool_use["input"]["limit"] == 3
        tool_result = _blocks(events, "user")[0]
        assert tool_result["is_error"] is False
        assert tool_result["data"]["total"] == 1
        assert tool_result["data"]["hits"][0]["law_code"] == "PIPL"
        assert tool_result["data"]["hits"][0]["article_no"] == "第十七条"
        result = events[-1]
        assert result["type"] == "result"
        assert result["reply"]["title"] == "法规检索与问答"
        assert "共命中" in result["reply"]["body"]
        assert "第十七条" in result["reply"]["body"]
        assert "个人信息保护法" in result["reply"]["body"]
        assert "以官方发布文本为准" in result["reply"]["body"]
    finally:
        if inserted:
            async with get_session_factory()() as db:
                await db.execute(
                    delete(LawArticle).where(
                        LawArticle.law_code == "PIPL",
                        LawArticle.article_no == "第十七条",
                    )
                )
                await db.commit()


async def test_assistant_request_requires_auth_and_valid_user_tail(client, tokens):
    payload = {"messages": [{"role": "user", "text": "你好"}]}
    # tokens fixture 登录过，AsyncClient 会带上 Cookie；无凭证请求先清掉 Cookie。
    client.cookies.clear()
    assert (await client.post(ASSISTANT_RUNS, json=payload)).status_code == 401

    assert (
        await client.post(
            ASSISTANT_RUNS,
            json={"messages": [{"role": "assistant", "text": "你好"}]},
            headers=auth_header(tokens["admin"]),
        )
    ).status_code == 422
    assert (
        await client.post(
            ASSISTANT_RUNS,
            json={"messages": [{"role": "user", "text": "   "}]},
            headers=auth_header(tokens["admin"]),
        )
    ).status_code == 422
    assert (
        await client.post(
            ASSISTANT_RUNS,
            json={**payload, "tenant_id": TENANT_A},
            headers=auth_header(tokens["admin"]),
        )
    ).status_code == 422


async def test_tool_gate_denies_missing_permission_and_bad_arguments(session):
    ctx = ToolContext(tenant_id=TENANT_A, user_id="u", user_email="u@test.local")
    denied = await execute_tool(session, ctx, "workspace_overview", {})
    assert denied.ok is False
    assert denied.code == "permission_denied"
    assert "review:read" in denied.summary

    assert (await execute_tool(session, ctx, "no_such_tool", {})).code == "unknown_tool"
    bad = await execute_tool(session, ctx, "search_law_articles", {"query": "", "limit": 3})
    assert bad.ok is False
    assert bad.code == "invalid_arguments"
    assert all(spec.read_only for spec in TOOL_SPECS.values())


async def test_workspace_overview_is_tenant_and_permission_scoped(session):
    tenant = f"assistant-tenant-{uuid4().hex[:12]}"
    other = f"assistant-other-{uuid4().hex[:12]}"
    doc_a = Document(tenant_id=tenant, filename="tenant-a.pdf")
    doc_b = Document(tenant_id=other, filename="tenant-b.pdf")
    session.add_all([doc_a, doc_b])
    await session.flush()
    session.add(
        Review(
            tenant_id=tenant,
            document_id=doc_a.id,
            document_filename="tenant-a.pdf",
            status="completed",
            findings_count=2,
        )
    )
    session.add(
        Review(
            tenant_id=other,
            document_id=doc_b.id,
            document_filename="tenant-b.pdf",
            status="completed",
            findings_count=9,
        )
    )
    await session.commit()
    ctx = ToolContext(
        tenant_id=tenant,
        user_id="u",
        user_email="u@test.local",
        permissions=frozenset({"review:read"}),
    )
    outcome = await execute_tool(session, ctx, "workspace_overview", {})
    assert outcome.ok is True
    assert outcome.data["document_count"] == 1
    assert outcome.data["review_total"] == 1
    assert outcome.data["review_status_counts"] == {"completed": 1}
    assert outcome.data["recent_reviews"][0]["document_filename"] == "tenant-a.pdf"
    assert outcome.data["recent_reviews"][0]["findings_count"] == 2


class _FakeAgentClient:
    model = "fake-agent-model"

    def __init__(self, replies: list[object]) -> None:
        self.replies = list(replies)
        self.calls: list[dict] = []

    async def complete_chat(self, messages, *, tools=None):
        self.calls.append({"messages": list(messages), "tools": tools})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


async def test_assistant_model_planner_runs_tool_loop(client, tokens, monkeypatch):
    fake = _FakeAgentClient(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "workspace_overview", "arguments": "{}"},
                    }
                ],
            },
            {"role": "assistant", "content": "根据工具返回的结果，当前工作区可以继续推进审查。"},
        ]
    )
    monkeypatch.setattr(
        assistant_runtime,
        "get_settings",
        lambda: SimpleNamespace(assistant_llm_enabled=True, assistant_max_turns=3),
    )
    monkeypatch.setattr(assistant_runtime, "build_llm_client", lambda: fake)
    response = await client.post(
        ASSISTANT_RUNS,
        json={"messages": [{"role": "user", "text": "看看当前合规进展"}]},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    events = _events(response)
    systems = [event for event in events if event["type"] == "system"]
    assert len(systems) == 1
    assert systems[0]["provider"] == "model-tool-loop"
    assert systems[0]["model"] == "fake-agent-model"
    blocks = _blocks(events, "assistant")
    tool_uses = [block for block in blocks if block["type"] == "tool_use"]
    assert tool_uses[0]["name"] == "workspace_overview"
    assert tool_uses[0]["input"] == {}
    tool_results = _blocks(events, "user")
    assert tool_results[0]["tool_use_id"] == "call_1"
    assert tool_results[0]["is_error"] is False
    result = events[-1]
    assert result["type"] == "result"
    assert result["engine"] == "llm"
    assert result["model"] == "fake-agent-model"
    assert result["reply"]["title"] == "海晏答复"
    assert result["reply"]["body"] == "根据工具返回的结果，当前工作区可以继续推进审查。"
    assert len(fake.calls) == 2
    first_tools = fake.calls[0]["tools"]
    tool_names = {item["function"]["name"] for item in first_tools}
    assert {"workspace_overview", "search_law_articles"} <= tool_names
    second_messages = fake.calls[1]["messages"]
    assert second_messages[-1]["role"] == "tool"
    assert second_messages[-1]["tool_call_id"] == "call_1"
    fed_back = json.loads(second_messages[-1]["content"])
    assert fed_back["ok"] is True
    assert "文档" in fed_back["summary"]


class _FakeReasoningClient(_FakeAgentClient):
    supports_streaming = True

    async def stream_chat(self, messages, *, tools=None, cancel_event=None):
        self.calls.append({"messages": list(messages), "tools": tools})
        yield {
            "type": "reasoning",
            "text": "⚠️ 先理解用户是在打招呼，不需要调用工具。",
        }
        yield {"type": "text", "text": "你好，请问有什么可以帮你？"}
        yield {
            "type": "done",
            "message": {"role": "assistant", "content": "你好，请问有什么可以帮你？"},
            "usage": None,
            "finish_reason": "stop",
        }


async def test_assistant_captures_real_reasoning_not_generic_steps(
    client, tokens, monkeypatch
):
    fake = _FakeReasoningClient([])
    monkeypatch.setattr(
        assistant_runtime,
        "get_settings",
        lambda: SimpleNamespace(
            assistant_llm_enabled=True,
            assistant_llm_stream_enabled=True,
            assistant_max_turns=3,
        ),
    )
    monkeypatch.setattr(assistant_runtime, "build_llm_client", lambda: fake)
    response = await client.post(
        ASSISTANT_RUNS,
        json={"messages": [{"role": "user", "text": "你好"}]},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    events = _events(response)
    thoughts = [
        block["thinking"]
        for block in _blocks(events, "assistant")
        if block["type"] == "thinking"
    ]
    assert any("先理解用户是在打招呼" in text for text in thoughts)
    assert not any("⚠️" in text for text in thoughts)
    assert not any("正在让模型规划第" in text for text in thoughts)
    result = events[-1]
    assert result["reply"]["body"] == "你好，请问有什么可以帮你？"


async def test_assistant_model_planner_falls_back_to_local(client, tokens, monkeypatch):
    fake = _FakeAgentClient([LLMError("model down")])
    monkeypatch.setattr(
        assistant_runtime,
        "get_settings",
        lambda: SimpleNamespace(assistant_llm_enabled=True, assistant_max_turns=3),
    )
    monkeypatch.setattr(assistant_runtime, "build_llm_client", lambda: fake)
    response = await client.post(
        ASSISTANT_RUNS,
        json={"messages": [{"role": "user", "text": "你好"}]},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    events = _events(response)
    thoughts = [
        block["thinking"]
        for block in _blocks(events, "assistant")
        if block["type"] == "thinking"
    ]
    assert any("切换为本地流程规划" in text for text in thoughts)
    result = events[-1]
    assert result["engine"] == "local"
    assert result["reply"]["title"] == "还没识别到具体流程"
    assert result["subtype"] == "success"

def test_skill_and_project_context_prompts_are_wired():
    from idca.domains.assistant.runtime import (
        RunContext,
        _MODEL_SYSTEM_PROMPT,
        _project_context_suffix,
        _skill_prompt_suffix,
    )

    context = RunContext(
        skills=(
            {"name": "文档审查", "description": "逐条审查隐私政策"},
            {"name": "技能创建器", "description": "创建自定义技能"},
        ),
        project_context="【当前项目文件夹】\n- 说明.md\n这是用户资料。",
    )
    assert "由王勃森团队开发的数据合规 agent" in _MODEL_SYSTEM_PROMPT
    assert "简单问候" in _MODEL_SYSTEM_PROMPT
    assert "系统内置软件" in _MODEL_SYSTEM_PROMPT
    assert "严禁使用任何 emoji" in _MODEL_SYSTEM_PROMPT
    assert "最多两级" in _MODEL_SYSTEM_PROMPT
    assert "生成合规报告、分析、清单等交付物文件" in _MODEL_SYSTEM_PROMPT
    assert "不能修改或删除工作区里的原始文档" in _MODEL_SYSTEM_PROMPT
    skill_suffix = _skill_prompt_suffix(context)
    assert "必须基于本清单如实、具体地回答" in skill_suffix
    assert "分组小标题 + 无序列表" in skill_suffix
    assert "文档审查" in skill_suffix
    assert "技能创建器" in skill_suffix
    project_suffix = _project_context_suffix(context)
    assert "【当前项目文件夹】" in project_suffix
    assert "说明.md" in project_suffix

def test_strip_decorative_emoji_keeps_plain_symbols():
    from idca.domains.assistant.text_style import strip_decorative_emoji

    assert strip_decorative_emoji("⚠️ 注意：请核对条款。") == "注意：请核对条款。"
    assert strip_decorative_emoji("✅ 已完成\n🔹 要点一") == "已完成\n要点一"
    plain = "正常文本 → 数字 123、标点（）与 --- 分隔线。"
    assert strip_decorative_emoji(plain) == plain

