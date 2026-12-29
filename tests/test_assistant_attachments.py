"""对话助手（P0-2b）：已解析附件问答的契约、校验、检索工具与强制本地运行时。"""

import hashlib
import json
from uuid import uuid4

import pytest
from conftest import TENANT_A, TENANT_B, auth_header
from pydantic import ValidationError
from sqlalchemy import delete, select, update

from idca.domains.assistant import runtime as assistant_runtime
from idca.domains.assistant.attachments import RELATIVE_SCORE_THRESHOLD
from idca.domains.assistant.contracts import (
    MAX_ATTACHED_DOCUMENTS,
    AssistantMessageIn,
    AssistantRunRequest,
)
from idca.domains.assistant.run_service import prepare_run
from idca.domains.assistant.runtime import AgentPrincipal, RunContext
from idca.domains.assistant.sessions import release_session_lock
from idca.domains.assistant.tools import (
    TOOL_SPECS,
    ToolContext,
    execute_tool,
    openai_tool_definitions,
)
from idca.platform.audit import AuditContext
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory
from idca.platform.errors import InvalidPayloadError
from idca.platform.models import (
    AssistantRun,
    AssistantRunEvent,
    AssistantSession,
    AuditLog,
    Document,
    Segment,
)

ASSISTANT_RUNS = "/api/v1/assistant/runs"
SAME_NAME = "员工隐私政策.txt"
LONG_FILLER_HEAD = "前置说明：" + "填充说明文字。" * 40
LONG_FILLER_TAIL = "后续说明文字。" * 40


@pytest.fixture(autouse=True)
def _fast_runtime(monkeypatch):
    # 本地规划器的展示停顿只为浏览器可见性，测试里归零以保持用例快速。
    monkeypatch.setattr(assistant_runtime, "_PHASE_PAUSE_SECONDS", 0.0)
    monkeypatch.setattr(assistant_runtime, "_CHUNK_PAUSE_SECONDS", 0.0)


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


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def _add_document(
    session,
    *,
    tenant_id: str,
    filename: str,
    segments: list[tuple[str, str]],
    status: str = "parsed",
    char_count: int | None = None,
) -> Document:
    full_text = "\n".join(text for _, text in segments)
    document = Document(
        tenant_id=tenant_id,
        filename=filename,
        content_type="text/plain",
        sha256=_sha256(full_text),
        status=status,
        char_count=len(full_text) if char_count is None else char_count,
    )
    session.add(document)
    await session.flush()
    offset = 0
    for index, (heading, text) in enumerate(segments):
        session.add(
            Segment(
                tenant_id=tenant_id,
                document_id=document.id,
                index=index,
                heading=heading,
                text=text,
                char_start=offset,
                char_end=offset + len(text),
            )
        )
        offset += len(text) + 1
    await session.commit()
    return document


async def _seed_attachment_documents() -> dict[str, Document]:
    async with get_session_factory()() as db:
        doc_a = await _add_document(
            db,
            tenant_id=TENANT_A,
            filename=SAME_NAME,
            segments=[
                ("第一条 总则", "本文件的测试短语是蓝鲸出海，数据出境前应完成安全评估。"),
                (
                    "第二条 留存",
                    LONG_FILLER_HEAD + "本文件的测试短语是蓝鲸出海。" + LONG_FILLER_TAIL,
                ),
            ],
        )
        doc_b = await _add_document(
            db,
            tenant_id=TENANT_A,
            filename=SAME_NAME,
            segments=[
                ("第一条 总则", "本文件的测试短语是赤兔留痕，个人信息处理者应告知用户。"),
                (
                    "第二条 留存",
                    LONG_FILLER_HEAD + "本文件的测试短语是赤兔留痕。" + LONG_FILLER_TAIL,
                ),
            ],
        )
        doc_c = await _add_document(
            db,
            tenant_id=TENANT_A,
            filename="未附带.txt",
            segments=[("秘密条款", "本文件的测试短语是独角兽条款，蓝鲸出海。")],
        )
        doc_d = await _add_document(
            db,
            tenant_id=TENANT_B,
            filename="另一租户文件.txt",
            segments=[("第一条 总则", "本文件的测试短语是蓝鲸出海，这是另一租户文件。")],
        )
        return {"a": doc_a, "b": doc_b, "c": doc_c, "d": doc_d}


async def _cleanup_documents(doc_ids: list[str]) -> None:
    if not doc_ids:
        return
    async with get_session_factory()() as db:
        await db.execute(delete(Segment).where(Segment.document_id.in_(doc_ids)))
        await db.execute(delete(Document).where(Document.id.in_(doc_ids)))
        await db.commit()


async def _cleanup_sessions(session_ids: list[str]) -> None:
    if not session_ids:
        return
    async with get_session_factory()() as db:
        run_ids = list(
            await db.scalars(
                select(AssistantRun.id).where(AssistantRun.session_id.in_(session_ids))
            )
        )
        if run_ids:
            await db.execute(
                delete(AssistantRunEvent).where(AssistantRunEvent.run_id.in_(run_ids))
            )
        await db.execute(
            delete(AssistantRun).where(AssistantRun.session_id.in_(session_ids))
        )
        await db.execute(
            delete(AssistantSession).where(AssistantSession.id.in_(session_ids))
        )
        await db.commit()


def _tool_ctx(
    *,
    tenant_id: str = TENANT_A,
    document_ids: tuple[str, ...] = (),
    permissions: frozenset[str] = frozenset({"document:read"}),
) -> ToolContext:
    return ToolContext(
        tenant_id=tenant_id,
        user_id="att-user",
        user_email="att-user@test.local",
        permissions=permissions,
        hook_state={},
        document_ids=document_ids,
    )


class _ForbiddenLLM:
    """被误选时会留下调用痕迹并失败；用于证明附件运行不调用生成模型。"""

    model = "should-not-be-used"
    supports_streaming = True

    def __init__(self) -> None:
        self.calls = 0

    async def complete_chat(self, messages, *, tools=None):
        self.calls += 1
        raise AssertionError("附带文件时不应调用生成模型")

    async def stream_chat(self, messages, *, tools=None, cancel_event=None):
        self.calls += 1
        raise AssertionError("附带文件时不应调用生成模型")
        yield {}  # pragma: no cover


def _forbid_llm(monkeypatch):
    base_settings = get_settings()
    fake = _ForbiddenLLM()
    selected: list[tuple] = []
    original_select = assistant_runtime._select_engine

    def _spy_select(*args, **kwargs):
        selected.append(args)
        return original_select(*args, **kwargs)

    monkeypatch.setattr(
        assistant_runtime,
        "get_settings",
        lambda: base_settings.model_copy(
            update={
                "assistant_llm_enabled": True,
                "llm_enabled": True,
                "assistant_llm_stream_enabled": True,
            }
        ),
    )
    monkeypatch.setattr(assistant_runtime, "build_llm_client", lambda *a, **k: fake)
    monkeypatch.setattr(assistant_runtime, "_select_engine", _spy_select)
    return fake, selected


def test_assistant_run_request_document_ids_schema():
    assert AssistantRunRequest(text="你好").document_ids == []
    # 旧客户端只发 messages 仍然兼容。
    legacy = AssistantRunRequest(messages=[AssistantMessageIn(role="user", text="你好")])
    assert legacy.document_ids == []

    ids = [f"doc-{index}" for index in range(MAX_ATTACHED_DOCUMENTS)]
    # 两侧空白规范化，顺序保持不变。
    parsed = AssistantRunRequest(
        text="你好", document_ids=[f"  {item}  " for item in ids]
    )
    assert parsed.document_ids == ids

    too_many = [f"doc-{index}" for index in range(MAX_ATTACHED_DOCUMENTS + 1)]
    with pytest.raises(ValidationError):
        AssistantRunRequest(text="你好", document_ids=too_many)
    for bad in ([""], ["   "], ["doc-1", "doc-1"], ["doc-1", " doc-1 "], ["x" * 65]):
        with pytest.raises(ValidationError):
            AssistantRunRequest(text="你好", document_ids=bad)
    with pytest.raises(ValidationError):
        AssistantRunRequest(text="你好", document_ids="doc-1")
    with pytest.raises(ValidationError):
        AssistantRunRequest(text="你好", document_ids=["doc-1"], document_id="doc-2")


async def test_prepare_run_validates_attachment_scope_and_keeps_order(client, tokens):
    me = (
        await client.get("/api/v1/auth/me", headers=auth_header(tokens["reviewer"]))
    ).json()["data"]
    principal = AgentPrincipal(
        tenant_id=TENANT_A,
        user_id=me["id"],
        user_email=me["email"],
        permissions=frozenset({"document:read", "review:read"}),
    )
    session_ids: list[str] = []
    doc_ids: list[str] = []
    async with get_session_factory()() as db:
        good1 = await _add_document(
            db,
            tenant_id=TENANT_A,
            filename="顺序一.txt",
            segments=[("第一条", "第一份文件正文，测试短语是青松。")],
        )
        good2 = await _add_document(
            db,
            tenant_id=TENANT_A,
            filename="顺序二.txt",
            segments=[("第一条", "第二份文件正文，测试短语是翠竹。")],
        )
        unparsed = await _add_document(
            db,
            tenant_id=TENANT_A,
            filename="未解析.txt",
            segments=[("第一条", "解析尚未完成的正文。")],
            status="uploaded",
        )
        empty = await _add_document(
            db,
            tenant_id=TENANT_A,
            filename="空正文.txt",
            segments=[("第一条", "有片段但字符计数为零。")],
            char_count=0,
        )
        other_tenant = await _add_document(
            db,
            tenant_id=TENANT_B,
            filename="他租户机密.txt",
            segments=[("第一条", "另一租户的正文，不能泄露。")],
        )
        doc_ids = [
            good1.id,
            good2.id,
            unparsed.id,
            empty.id,
            other_tenant.id,
        ]
    try:
        sid = f"att-prep-{uuid4().hex[:10]}"
        session_ids.append(sid)
        text = "请基于这两份文件回答：测试短语是什么？"
        async with get_session_factory()() as db:
            prepared = await prepare_run(
                db,
                payload=AssistantRunRequest(
                    text=text,
                    session_id=sid,
                    document_ids=[good2.id, good1.id],
                ),
                principal=principal,
            )
            assert prepared.document_ids == (good2.id, good1.id)
            assert prepared.payload.document_ids == [good2.id, good1.id]
            assert prepared.payload.messages is not None
            assert prepared.payload.messages[-1].text == text
            await release_session_lock(db, session_id=sid, run_id=prepared.run_id)

        # 兼容入口（messages）同样保留 document_ids。
        sid_msgs = f"att-prep-{uuid4().hex[:10]}"
        session_ids.append(sid_msgs)
        async with get_session_factory()() as db:
            prepared_msgs = await prepare_run(
                db,
                payload=AssistantRunRequest(
                    messages=[AssistantMessageIn(role="user", text="按附带文件回答")],
                    session_id=sid_msgs,
                    document_ids=[good1.id],
                ),
                principal=principal,
            )
            assert prepared_msgs.document_ids == (good1.id,)
            assert prepared_msgs.payload.document_ids == [good1.id]
            await release_session_lock(
                db, session_id=sid_msgs, run_id=prepared_msgs.run_id
            )

        rejected = (
            (other_tenant.id, "不存在或无权访问"),
            (unparsed.id, "尚未解析完成"),
            (empty.id, "没有可检索的文本内容"),
        )
        for bad_id, expected in rejected:
            rejected_sid = f"att-rej-{uuid4().hex[:10]}"
            session_ids.append(rejected_sid)
            async with get_session_factory()() as db:
                with pytest.raises(InvalidPayloadError) as excinfo:
                    await prepare_run(
                        db,
                        payload=AssistantRunRequest(
                            text="请回答",
                            session_id=rejected_sid,
                            document_ids=[good1.id, bad_id],
                        ),
                        principal=principal,
                    )
                assert expected in excinfo.value.message
                if bad_id == other_tenant.id:
                    # 跨租户文件只按「不存在或无权访问」拒绝，不泄露文件名。
                    assert other_tenant.filename not in excinfo.value.message
            async with get_session_factory()() as db:
                row = await db.scalar(
                    select(AssistantSession).where(
                        AssistantSession.id == rejected_sid
                    )
                )
                assert row is not None and row.active_run_id is None
                runs = list(
                    await db.scalars(
                        select(AssistantRun).where(
                            AssistantRun.session_id == rejected_sid
                        )
                    )
                )
                assert runs == []
    finally:
        await _cleanup_sessions(session_ids)
        await _cleanup_documents(doc_ids)


async def test_search_attached_documents_registry_and_args(client):
    spec = TOOL_SPECS["search_attached_documents"]
    assert spec.read_only is True
    assert spec.permission == "document:read"
    names = {item["function"]["name"] for item in openai_tool_definitions()}
    assert "search_attached_documents" in names
    schema = spec.input_schema()
    assert set(schema["properties"]) == {"query", "limit"}
    assert "document_id" not in schema["properties"]

    principal = AgentPrincipal(
        tenant_id=TENANT_A,
        user_id="att-user",
        user_email="att-user@test.local",
        permissions=frozenset({"document:read"}),
    )
    ctx = principal.tool_context(
        permission_profile="view", document_ids=("doc-1", "doc-2")
    )
    assert ctx.document_ids == ("doc-1", "doc-2")
    async with get_session_factory()() as db:
        for args in (
            {"query": "", "limit": 3},
            {"query": "   ", "limit": 3},
            {"query": "测" * 501, "limit": 3},
            {"query": "测试", "limit": 0},
            {"query": "测试", "limit": 6},
            {"query": "测试", "document_id": "doc-1"},
        ):
            outcome = await execute_tool(db, ctx, "search_attached_documents", args)
            assert outcome.ok is False
            assert outcome.code == "invalid_arguments"

        no_permission = principal.tool_context(document_ids=("doc-1",))
        denied = await execute_tool(
            db,
            ToolContext(
                tenant_id=TENANT_A,
                user_id="att-user",
                user_email="att-user@test.local",
                permissions=frozenset(),
                document_ids=("doc-1",),
            ),
            "search_attached_documents",
            {"query": "测试"},
        )
        assert denied.ok is False
        assert denied.code == "permission_denied"
        assert "document:read" in denied.summary
        assert no_permission.document_ids == ("doc-1",)


def test_attachment_tool_is_only_advertised_to_attached_runs():
    plain = RunContext(run_id="run-plain", session_id="s-plain")
    attached = RunContext(
        run_id="run-attached", session_id="s-attached", document_ids=("doc-1",)
    )
    plain_tools = assistant_runtime._tool_names_for_context(plain)
    attached_tools = assistant_runtime._tool_names_for_context(attached)
    assert "workspace_overview" in plain_tools
    assert "search_attached_documents" not in plain_tools
    assert "search_attached_documents" in attached_tools
    assert assistant_runtime._normalize_context(
        AssistantRunRequest(text="你好"), None
    ).document_ids == ()


async def test_search_attached_documents_cites_exact_quotes_for_same_name_versions(
    client,
):
    docs = await _seed_attachment_documents()
    doc_ids = [doc.id for doc in docs.values()]
    try:
        async with get_session_factory()() as db:
            seg_rows = list(
                await db.scalars(
                    select(Segment).where(Segment.document_id.in_(doc_ids))
                )
            )
        segments = {(row.document_id, row.index): row for row in seg_rows}
        ctx = _tool_ctx(document_ids=(docs["a"].id, docs["b"].id))
        async with get_session_factory()() as db:
            # 两个同名版本都包含通用短语：同分，两者都应被引用。
            equal = await execute_tool(
                db,
                ctx,
                "search_attached_documents",
                {"query": "本文件的测试短语是什么", "limit": 3},
            )
            assert equal.ok is True, equal.summary
            hits = equal.data["hits"]
            assert len(hits) == 3  # limit 是总命中数上限
            assert {hit["document_id"] for hit in hits} == {
                docs["a"].id,
                docs["b"].id,
            }
            assert equal.data["matched_document_count"] == 2
            assert equal.data["cited_document_count"] == 2
            assert equal.data["excluded_below_threshold_count"] == 0
            assert equal.data["threshold_applied"] is True
            assert equal.data["relative_score_filtered"] is False
            assert equal.data["total_documents"] == 2
            assert [hit["score"] for hit in hits] == sorted(
                (hit["score"] for hit in hits), reverse=True
            )
            for hit in hits:
                assert hit["filename"] == SAME_NAME
                source = docs["a"] if hit["document_id"] == docs["a"].id else docs["b"]
                assert hit["sha256"] == source.sha256
                assert hit["sha256_short"] == source.sha256[:8]
                assert hit["char_count"] == source.char_count
                segment = segments[(hit["document_id"], hit["segment_index"])]
                assert hit["heading"] == segment.heading
                assert hit["char_range_scope"] == "segment_text"
                assert (
                    segment.text[hit["char_start"] : hit["char_end"]]
                    == hit["quote"]
                )
                assert hit["quote"] in segment.text
                assert hit["segment_char_start"] == segment.char_start
                assert hit["segment_char_end"] == segment.char_end
                assert hit["score"] > 0
            a_hits = [hit for hit in hits if hit["document_id"] == docs["a"].id]
            b_hits = [hit for hit in hits if hit["document_id"] == docs["b"].id]
            assert a_hits and all("蓝鲸出海" in hit["quote"] for hit in a_hits)
            assert b_hits and all("赤兔留痕" in hit["quote"] for hit in b_hits)
            # 长段落只摘录其中连续一段，且偏移精确对应原文。
            assert any(
                len(segments[(hit["document_id"], hit["segment_index"])].text) > 400
                and len(hit["quote"]) <= 200
                for hit in hits
            )
            assert docs["a"].sha256[:8] in equal.summary
            assert docs["b"].sha256[:8] in equal.summary
            assert "本地原文摘录" in equal.summary
            assert "未调用生成模型" in equal.summary
            assert "最高分 50%" in equal.summary
            assert "无文件被剔除" in equal.summary

            # 带唯一词的问题只引用正确版本：低相关同名文件被相对阈值剔除。
            only_a = await execute_tool(
                db,
                ctx,
                "search_attached_documents",
                {"query": "测试短语 蓝鲸出海", "limit": 3},
            )
            assert only_a.ok is True, only_a.summary
            a_only_hits = only_a.data["hits"]
            assert len(a_only_hits) == 2
            assert all(
                hit["document_id"] == docs["a"].id and "蓝鲸出海" in hit["quote"]
                for hit in a_only_hits
            )
            assert docs["b"].id not in {
                hit["document_id"] for hit in a_only_hits
            }
            assert only_a.data["matched_document_count"] == 2
            assert only_a.data["excluded_below_threshold_count"] == 1
            assert only_a.data["relative_score_filtered"] is True
            assert only_a.data["threshold_ratio"] == RELATIVE_SCORE_THRESHOLD
            assert only_a.data["score_threshold"] > 0
            assert all(
                hit["score"] >= only_a.data["score_threshold"]
                for hit in a_only_hits
            )
            assert "1 份低相关文件未列入引用" in only_a.summary
            assert docs["b"].sha256[:8] not in only_a.summary

            only_b = await execute_tool(
                db,
                ctx,
                "search_attached_documents",
                {"query": "测试短语 赤兔留痕", "limit": 3},
            )
            assert only_b.ok is True, only_b.summary
            assert all(
                hit["document_id"] == docs["b"].id and "赤兔留痕" in hit["quote"]
                for hit in only_b.data["hits"]
            )
            assert only_b.data["excluded_below_threshold_count"] == 1
            assert docs["a"].sha256[:8] not in only_b.summary

            limited = await execute_tool(
                db,
                ctx,
                "search_attached_documents",
                {"query": "本文件的测试短语是什么", "limit": 1},
            )
            assert limited.ok is True
            assert len(limited.data["hits"]) == 1
            assert limited.data["cited_document_count"] == 1
    finally:
        await _cleanup_documents(doc_ids)


async def test_search_attached_documents_scope_errors_and_no_match(client):
    docs = await _seed_attachment_documents()
    doc_ids = [doc.id for doc in docs.values()]
    try:
        async with get_session_factory()() as db:
            no_attach = await execute_tool(
                db,
                _tool_ctx(document_ids=()),
                "search_attached_documents",
                {"query": "蓝鲸出海"},
            )
            assert no_attach.ok is False
            assert no_attach.code == "no_attached_documents"
            assert "未附带" in no_attach.summary
            assert "已解析文件" in no_attach.summary
            assert no_attach.data["hits"] == []

            ctx = _tool_ctx(document_ids=(docs["a"].id, docs["b"].id))
            no_hit = await execute_tool(
                db,
                ctx,
                "search_attached_documents",
                {"query": "紫电青霜"},
            )
            assert no_hit.ok is True
            assert no_hit.data["hits"] == []
            assert (
                "未在已附带的 2 份已解析文件中找到相关原文段落"
                in no_hit.summary
            )

            # 同租户但未附带的文件（C）不会被检索。
            unattached = await execute_tool(
                db,
                ctx,
                "search_attached_documents",
                {"query": "独角兽条款"},
            )
            assert unattached.ok is True
            assert unattached.data["hits"] == []
            assert (
                "未在已附带的 2 份已解析文件中找到相关原文段落"
                in unattached.summary
            )

            # 跨租户文件即使被硬塞进 document_ids 也不可读，且不回显文件名。
            cross = await execute_tool(
                db,
                _tool_ctx(document_ids=(docs["d"].id,)),
                "search_attached_documents",
                {"query": "蓝鲸出海"},
            )
            assert cross.ok is False
            assert cross.code == "attachments_unavailable"
            assert cross.data["hits"] == []
            assert docs["d"].filename not in cross.summary
            assert "已不存在或无权访问" in cross.summary

            missing = await execute_tool(
                db,
                _tool_ctx(document_ids=(f"att-missing-{uuid4().hex}",)),
                "search_attached_documents",
                {"query": "蓝鲸出海"},
            )
            assert missing.ok is False
            assert missing.code == "attachments_unavailable"
            assert "已不存在或无权访问" in missing.summary

            # 运行中文件状态失效：工具返回可读错误而不是抛 500。
            await db.execute(
                update(Document)
                .where(Document.id == docs["a"].id)
                .values(status="uploaded")
            )
            await db.commit()
            stale = await execute_tool(
                db,
                ctx,
                "search_attached_documents",
                {"query": "蓝鲸出海"},
            )
            assert stale.ok is False
            assert stale.code == "attachments_unavailable"
            assert "已不再处于已解析状态" in stale.summary
            assert stale.data["hits"] == []
    finally:
        await _cleanup_documents(doc_ids)


async def test_attached_run_forces_local_even_when_llm_enabled(
    client, tokens, monkeypatch
):
    docs = await _seed_attachment_documents()
    doc_ids = [doc.id for doc in docs.values()]
    fake, selected = _forbid_llm(monkeypatch)
    sid = f"att-run-{uuid4().hex[:10]}"
    try:
        text = "本文件的测试短语是什么"
        response = await client.post(
            ASSISTANT_RUNS,
            json={
                "text": text,
                "session_id": sid,
                "document_ids": [docs["a"].id, docs["b"].id],
            },
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 200, response.text
        events = _events(response)
        types = [event["type"] for event in events]
        assert types[0] == "system"
        assert events[0]["subtype"] == "init"
        assert events[0]["provider"] == "local"
        assert events[0]["model"] == "idca-local-planner"
        assert "search_attached_documents" in events[0]["tools"]
        assert types[-1] == "result"

        blocks = _blocks(events, "assistant")
        assert [block["type"] for block in blocks] == [
            "thinking",
            "tool_use",
            "thinking",
            "text",
        ]
        tool_use = blocks[1]
        assert tool_use["name"] == "search_attached_documents"
        assert tool_use["input"] == {"query": text, "limit": 3}
        tool_result = _blocks(events, "user")[0]
        assert tool_result["is_error"] is False
        assert tool_result["data"]["total_documents"] == 2
        assert len(tool_result["data"]["hits"]) == 3

        deltas = [
            event["event"]["delta"]["text"]
            for event in events
            if event["type"] == "stream_event"
        ]
        result = events[-1]
        assert (
            "".join(deltas)
            == result["result"]
            == result["reply"]["body"]
            == blocks[-1]["text"]
        )
        assert result["subtype"] == "success"
        assert result["engine"] == "local"
        assert result["intent"] == "attached_documents"
        assert result["reply"]["title"] == "基于已解析文件回答"
        assert result["reply"]["actions"] == []
        body = result["reply"]["body"]
        assert "本地摘录式检索（不调用生成模型）" in body
        assert "未调用生成模型" in body
        assert SAME_NAME in body
        assert docs["a"].sha256[:8] in body
        assert docs["b"].sha256[:8] in body
        assert "蓝鲸出海" in body and "赤兔留痕" in body
        assert "第 0 段（0 开始）" in body
        assert "标题：第一条 总则" in body
        assert "相关度筛选：已启用" in body
        assert result["tool_calls"] == [
            {"name": "search_attached_documents", "ok": True, "code": ""}
        ]

        thoughts = [
            block["thinking"] for block in blocks if block["type"] == "thinking"
        ]
        assert any("不调用生成模型" in item for item in thoughts)
        assert all("已生成法律结论" not in item for item in thoughts)
        assert fake.calls == 0
        assert selected == []

        async with get_session_factory()() as db:
            rows = list(
                await db.scalars(
                    select(AuditLog).where(
                        AuditLog.tenant_id == TENANT_A,
                        AuditLog.event == "assistant_run_completed",
                    )
                )
            )
        matched = [
            row for row in rows if row.detail.get("run_id") == result["run_id"]
        ]
        assert len(matched) == 1
        detail = matched[0].detail
        assert detail["intent"] == "attached_documents"
        assert detail["tool"] == "search_attached_documents"
        assert detail["attachment_count"] == 2
        detail_text = json.dumps(detail, ensure_ascii=False)
        assert "蓝鲸出海" not in detail_text
        assert "赤兔留痕" not in detail_text
        assert "quote" not in detail
        assert "document_ids" not in detail
    finally:
        await _cleanup_sessions([sid])
        await _cleanup_documents(doc_ids)


async def test_attached_run_filters_low_relevance_same_name_version(
    client, tokens, monkeypatch
):
    docs = await _seed_attachment_documents()
    doc_ids = [doc.id for doc in docs.values()]
    fake, selected = _forbid_llm(monkeypatch)
    sid = f"att-run-{uuid4().hex[:10]}"
    try:
        response = await client.post(
            ASSISTANT_RUNS,
            json={
                "text": "测试短语 蓝鲸出海",
                "session_id": sid,
                "document_ids": [docs["a"].id, docs["b"].id],
            },
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 200, response.text
        events = _events(response)
        tool_result = _blocks(events, "user")[0]
        assert tool_result["is_error"] is False
        hits = tool_result["data"]["hits"]
        assert hits and all(hit["document_id"] == docs["a"].id for hit in hits)
        assert tool_result["data"]["excluded_below_threshold_count"] == 1
        assert tool_result["data"]["relative_score_filtered"] is True
        result = events[-1]
        assert result["engine"] == "local"
        assert result["intent"] == "attached_documents"
        body = result["reply"]["body"]
        assert docs["a"].sha256[:8] in body
        assert docs["b"].sha256[:8] not in body
        assert "蓝鲸出海" in body
        assert "赤兔留痕" not in body
        assert "1 份低相关文件未列入引用" in body
        assert fake.calls == 0 and selected == []
    finally:
        await _cleanup_sessions([sid])
        await _cleanup_documents(doc_ids)


async def test_attached_run_rejects_invalid_document_via_api(client, tokens):
    docs = await _seed_attachment_documents()
    doc_ids = [doc.id for doc in docs.values()]
    sid = f"att-rej-{uuid4().hex[:10]}"
    try:
        response = await client.post(
            ASSISTANT_RUNS,
            json={
                "text": "请基于这份文件回答",
                "session_id": sid,
                "document_ids": [docs["d"].id],
            },
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 422, response.text
        assert "不存在或无权访问" in response.text
        assert docs["d"].filename not in response.text
        async with get_session_factory()() as db:
            row = await db.scalar(
                select(AssistantSession).where(AssistantSession.id == sid)
            )
            assert row is not None and row.active_run_id is None
            runs = list(
                await db.scalars(
                    select(AssistantRun).where(AssistantRun.session_id == sid)
                )
            )
            assert runs == []
    finally:
        await _cleanup_sessions([sid])
        await _cleanup_documents(doc_ids)


async def test_attached_runtime_reports_no_hit_and_tool_failure(client, monkeypatch):
    docs = await _seed_attachment_documents()
    doc_ids = [doc.id for doc in docs.values()]
    fake, selected = _forbid_llm(monkeypatch)
    principal = AgentPrincipal(
        tenant_id=TENANT_A,
        user_id="att-user",
        user_email="att-user@test.local",
        permissions=frozenset({"document:read"}),
    )
    try:
        # 无命中：诚实说明，不编造。
        payload = AssistantRunRequest(
            messages=[AssistantMessageIn(role="user", text="紫电青霜")],
            document_ids=[docs["a"].id, docs["b"].id],
        )
        events = [
            event
            async for event in assistant_runtime.stream_assistant_run(
                payload,
                principal,
                AuditContext(),
                context=RunContext(
                    run_id="run-att-nohit", session_id="s-att-nohit"
                ),
            )
        ]
        result = events[-1]
        assert result["engine"] == "local"
        assert result["intent"] == "attached_documents"
        assert (
            "未在已附带的 2 份已解析文件中找到相关原文段落"
            in result["reply"]["body"]
        )
        assert result["reply"]["actions"] == []
        no_hit_tool = _blocks(events, "user")[0]
        assert no_hit_tool["is_error"] is False
        assert no_hit_tool["data"]["hits"] == []

        # 即使问题命中法规检索关键词，附带文件时仍强制附件本地摘录意图。
        law_payload = AssistantRunRequest(
            messages=[
                AssistantMessageIn(role="user", text="请检索个人信息保护法第十七条")
            ],
            document_ids=[docs["a"].id],
        )
        law_events = [
            event
            async for event in assistant_runtime.stream_assistant_run(
                law_payload,
                principal,
                AuditContext(),
                context=RunContext(
                    run_id="run-att-law", session_id="s-att-law"
                ),
            )
        ]
        law_tool_use = [
            block
            for block in _blocks(law_events, "assistant")
            if block["type"] == "tool_use"
        ]
        assert law_tool_use and law_tool_use[0]["name"] == "search_attached_documents"
        assert law_events[-1]["intent"] == "attached_documents"
        assert law_events[-1]["reply"]["title"] == "基于已解析文件回答"

        # 运行中引用的文件已失效：工具返回 ok=False 的可读错误，回答说明原因。
        missing_payload = AssistantRunRequest(
            messages=[AssistantMessageIn(role="user", text="这份文件讲了什么")],
            document_ids=[f"att-missing-{uuid4().hex}"],
        )
        failed_events = [
            event
            async for event in assistant_runtime.stream_assistant_run(
                missing_payload,
                principal,
                AuditContext(),
                context=RunContext(
                    run_id="run-att-missing", session_id="s-att-missing"
                ),
            )
        ]
        failed_result = failed_events[-1]
        assert failed_result["engine"] == "local"
        assert failed_result["intent"] == "attached_documents"
        assert failed_result["reply"]["actions"] == []
        failed_tool = _blocks(failed_events, "user")[0]
        assert failed_tool["is_error"] is True
        assert failed_tool["code"] == "attachments_unavailable"
        assert "未能完成本地原文检索" in failed_result["reply"]["body"]
        assert "未调用生成模型" in failed_result["reply"]["body"]
        assert "已不存在或无权访问" in failed_result["reply"]["body"]

        # 即使直接调用模型规划器并显式传入客户端，也必须强制本地且不调用模型。
        direct_fake = _ForbiddenLLM()
        model_events = [
            event
            async for event in assistant_runtime.stream_model_assistant_run(
                AssistantRunRequest(
                    messages=[
                        AssistantMessageIn(
                            role="user", text="本文件的测试短语是什么"
                        )
                    ],
                    document_ids=[docs["a"].id],
                ),
                principal,
                AuditContext(),
                direct_fake,
                context=RunContext(
                    run_id="run-att-model",
                    session_id="s-att-model",
                    document_ids=(docs["a"].id,),
                ),
            )
        ]
        assert direct_fake.calls == 0
        assert model_events[0]["provider"] == "local"
        assert model_events[-1]["intent"] == "attached_documents"
        assert model_events[-1]["reply"]["title"] == "基于已解析文件回答"
        assert fake.calls == 0
        assert selected == []
    finally:
        await _cleanup_documents(doc_ids)
