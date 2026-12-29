"""知识库 API：账号级个人知识库（云端模式）。

- 所有 `/api/v1/knowledge...` 端点只要求登录（`CurrentUser`），不新增权限码；
  任意登录角色都只能读写「自己账号」的知识库（tenant_id + user_id 双重限定）。
- 本地文件夹模式由前端 File System Access 实现，不在本路由范围。
- 写操作均写审计；审计 detail 只记 ID、长度、计数、布尔与版本，不含正文 / 问题原文。
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Query, Request

from idca.api.deps import CurrentUser, SessionDep, audit_context
from idca.api.schemas import ApiResponse
from idca.domains.knowledge import rag as rag_service
from idca.domains.knowledge import service
from idca.domains.knowledge.contracts import (
    MAX_BASES_PER_USER,
    MAX_IMPORT_NOTES,
    MAX_NOTE_CHARS,
    MAX_NOTES_PER_KB,
    MAX_SEARCH_LIMIT,
    RAG_PROMPT_VERSION,
    KnowledgeAskRead,
    KnowledgeAskRequest,
    KnowledgeBaseCreate,
    KnowledgeBaseListRead,
    KnowledgeBaseRead,
    KnowledgeBaseUpdate,
    KnowledgeImportRead,
    KnowledgeMetaRead,
    KnowledgeNoteCreate,
    KnowledgeNoteDetail,
    KnowledgeNoteImportRequest,
    KnowledgeNoteListRead,
    KnowledgeNoteUpdate,
    KnowledgeRevisionDetail,
    KnowledgeRevisionListRead,
    KnowledgeSearchRead,
    normalize_question,
)
from idca.domains.knowledge.markdown import query_terms
from idca.llm import build_llm_client
from idca.llm.knowledge_rag import KnowledgeRagChannel
from idca.platform.audit import record_audit
from idca.platform.config import get_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

Actor = tuple[str, str, str]


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


def _actor(user: Any) -> Actor:
    """在调用服务层前固定操作者身份：服务层回滚会过期 ORM 对象，之后不再读 user。"""

    return user.tenant_id, user.id, user.email


async def _audit(
    session: Any,
    request: Request,
    *,
    actor: Actor,
    event: str,
    detail: dict[str, Any],
) -> None:
    tenant_id, actor_id, actor_email = actor
    await record_audit(
        session,
        event=event,
        context=audit_context(request),
        tenant_id=tenant_id,
        actor_id=actor_id,
        actor_email=actor_email,
        detail=detail,
    )


# ---------------------------------------------------------------------------
# 元信息
# ---------------------------------------------------------------------------


@router.get("/meta", response_model=ApiResponse[KnowledgeMetaRead])
async def get_knowledge_meta(
    request: Request, user: CurrentUser
) -> ApiResponse[KnowledgeMetaRead]:
    """知识库能力与上限；`llm_configured` 实时读取 `build_llm_client()`。"""

    data = KnowledgeMetaRead(
        llm_configured=build_llm_client() is not None,
        rag_prompt_version=RAG_PROMPT_VERSION,
        max_bases_per_user=MAX_BASES_PER_USER,
        max_notes_per_kb=MAX_NOTES_PER_KB,
        max_note_chars=MAX_NOTE_CHARS,
        max_import_notes=MAX_IMPORT_NOTES,
    )
    return ApiResponse(data=data, trace_id=_trace(request))


# ---------------------------------------------------------------------------
# 知识库
# ---------------------------------------------------------------------------


@router.get("/bases", response_model=ApiResponse[KnowledgeBaseListRead])
async def list_knowledge_bases(
    request: Request, user: CurrentUser, session: SessionDep
) -> ApiResponse[KnowledgeBaseListRead]:
    data = await service.list_bases(session, user=user)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post("/bases", response_model=ApiResponse[KnowledgeBaseRead])
async def create_knowledge_base(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    payload: KnowledgeBaseCreate,
) -> ApiResponse[KnowledgeBaseRead]:
    actor = _actor(user)
    data, detail = await service.create_base(session, user=user, payload=payload)
    await _audit(
        session, request, actor=actor, event="knowledge_base_created", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.patch("/bases/{kb_id}", response_model=ApiResponse[KnowledgeBaseRead])
async def update_knowledge_base(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    kb_id: str,
    payload: KnowledgeBaseUpdate,
) -> ApiResponse[KnowledgeBaseRead]:
    actor = _actor(user)
    data, detail = await service.update_base(
        session, user=user, kb_id=kb_id, payload=payload
    )
    await _audit(
        session, request, actor=actor, event="knowledge_base_updated", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.delete("/bases/{kb_id}", response_model=ApiResponse[dict])
async def delete_knowledge_base(
    request: Request, user: CurrentUser, session: SessionDep, kb_id: str
) -> ApiResponse[dict]:
    actor = _actor(user)
    data, detail = await service.delete_base(session, user=user, kb_id=kb_id)
    await _audit(
        session, request, actor=actor, event="knowledge_base_deleted", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


# ---------------------------------------------------------------------------
# 笔记
# ---------------------------------------------------------------------------


@router.get(
    "/bases/{kb_id}/notes", response_model=ApiResponse[KnowledgeNoteListRead]
)
async def list_knowledge_notes(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    kb_id: str,
    folder: str | None = Query(default=None, description="按文件夹精确过滤；空串为根目录"),
    tag: str | None = Query(default=None, description="按标签精确过滤（不区分大小写）"),
) -> ApiResponse[KnowledgeNoteListRead]:
    data = await service.list_notes(
        session, user=user, kb_id=kb_id, folder=folder, tag=tag
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post(
    "/bases/{kb_id}/notes/import", response_model=ApiResponse[KnowledgeImportRead]
)
async def import_knowledge_notes(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    kb_id: str,
    payload: KnowledgeNoteImportRequest,
) -> ApiResponse[KnowledgeImportRead]:
    """批量导入 1–100 篇：逐条校验，非法 / 重名记入 skipped；审计只记计数。"""

    actor = _actor(user)
    data, detail = await service.import_notes(
        session, user=user, kb_id=kb_id, payload=payload
    )
    await _audit(
        session, request, actor=actor, event="knowledge_note_imported", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post("/bases/{kb_id}/notes", response_model=ApiResponse[KnowledgeNoteDetail])
async def create_knowledge_note(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    kb_id: str,
    payload: KnowledgeNoteCreate,
) -> ApiResponse[KnowledgeNoteDetail]:
    actor = _actor(user)
    data, detail = await service.create_note(
        session, user=user, kb_id=kb_id, payload=payload
    )
    await _audit(
        session, request, actor=actor, event="knowledge_note_created", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.get(
    "/bases/{kb_id}/notes/{note_id}",
    response_model=ApiResponse[KnowledgeNoteDetail],
)
async def get_knowledge_note(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    kb_id: str,
    note_id: str,
) -> ApiResponse[KnowledgeNoteDetail]:
    data = await service.get_note_detail(
        session, user=user, kb_id=kb_id, note_id=note_id
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.put(
    "/bases/{kb_id}/notes/{note_id}",
    response_model=ApiResponse[KnowledgeNoteDetail],
)
async def update_knowledge_note(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    kb_id: str,
    note_id: str,
    payload: KnowledgeNoteUpdate,
) -> ApiResponse[KnowledgeNoteDetail]:
    actor = _actor(user)
    data, detail = await service.update_note(
        session, user=user, kb_id=kb_id, note_id=note_id, payload=payload
    )
    await _audit(
        session, request, actor=actor, event="knowledge_note_updated", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.delete(
    "/bases/{kb_id}/notes/{note_id}", response_model=ApiResponse[dict]
)
async def delete_knowledge_note(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    kb_id: str,
    note_id: str,
) -> ApiResponse[dict]:
    actor = _actor(user)
    data, detail = await service.delete_note(
        session, user=user, kb_id=kb_id, note_id=note_id
    )
    await _audit(
        session, request, actor=actor, event="knowledge_note_deleted", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


# ---------------------------------------------------------------------------
# 历史版本与恢复
# ---------------------------------------------------------------------------


@router.get(
    "/bases/{kb_id}/notes/{note_id}/revisions",
    response_model=ApiResponse[KnowledgeRevisionListRead],
)
async def list_knowledge_note_revisions(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    kb_id: str,
    note_id: str,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ApiResponse[KnowledgeRevisionListRead]:
    data = await service.list_revisions(
        session,
        user=user,
        kb_id=kb_id,
        note_id=note_id,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.get(
    "/bases/{kb_id}/notes/{note_id}/revisions/{revision_id}",
    response_model=ApiResponse[KnowledgeRevisionDetail],
)
async def get_knowledge_note_revision(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    kb_id: str,
    note_id: str,
    revision_id: str,
) -> ApiResponse[KnowledgeRevisionDetail]:
    data = await service.get_revision(
        session, user=user, kb_id=kb_id, note_id=note_id, revision_id=revision_id
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post(
    "/bases/{kb_id}/notes/{note_id}/revisions/{revision_id}/restore",
    response_model=ApiResponse[KnowledgeNoteDetail],
)
async def restore_knowledge_note_revision(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    kb_id: str,
    note_id: str,
    revision_id: str,
) -> ApiResponse[KnowledgeNoteDetail]:
    actor = _actor(user)
    data, detail = await service.restore_revision(
        session, user=user, kb_id=kb_id, note_id=note_id, revision_id=revision_id
    )
    await _audit(
        session, request, actor=actor, event="knowledge_note_restored", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


# ---------------------------------------------------------------------------
# 检索与 RAG 问答
# ---------------------------------------------------------------------------


@router.get(
    "/bases/{kb_id}/search",
    response_model=ApiResponse[KnowledgeSearchRead],
    response_model_exclude_none=True,
)
async def search_knowledge_base(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    kb_id: str,
    q: str = Query(..., description="关键词 / 自然语言问题（1–200 字）"),
    limit: int = Query(default=12, ge=1, le=MAX_SEARCH_LIMIT),
) -> ApiResponse[KnowledgeSearchRead]:
    data = await service.search_kb_notes(
        session, user=user, kb_id=kb_id, query=q, limit=limit
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post("/bases/{kb_id}/ask", response_model=ApiResponse[KnowledgeAskRead])
async def ask_knowledge_base(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    kb_id: str,
    payload: KnowledgeAskRequest,
) -> ApiResponse[KnowledgeAskRead]:
    """RAG 问答：先检索 chunks，再调模型（未启用 / 失败 / 引用不可核验时摘录式回退）。"""

    actor = _actor(user)
    question = normalize_question(payload.question)
    hits = await service.retrieve_kb_hits(
        session, user=user, kb_id=kb_id, question=question, top_k=payload.top_k
    )
    terms = query_terms(question)
    if not hits:
        result = rag_service.no_hit_result(question)
    else:
        # 在路由模块内解析 build_llm_client，便于测试 monkeypatch
        client = build_llm_client()
        if client is None:
            result = rag_service.extractive_result(
                question,
                hits,
                terms,
                degraded_reason="未启用语义模型，已返回原文摘录",
            )
        else:
            model = get_settings().llm_model
            try:
                rag_answer = await KnowledgeRagChannel(client).ask(question, hits)
            except Exception as exc:  # 模型 / 网络 / 解析异常统一回退摘录式
                logger.warning("知识库问答模型调用失败：%s", type(exc).__name__)
                result = rag_service.extractive_result(
                    question,
                    hits,
                    terms,
                    degraded_reason="模型调用失败，已返回原文摘录",
                )
            else:
                if rag_answer.insufficient or rag_answer.answer is not None:
                    result = rag_service.llm_result(
                        question, rag_answer, hits, model=model
                    )
                else:
                    reason = f"{rag_answer.error or '模型输出无法解析'}，已返回原文摘录"
                    result = rag_service.extractive_result(
                        question, hits, terms, degraded_reason=reason
                    )
    await _audit(
        session,
        request,
        actor=actor,
        event="knowledge_question_answered",
        detail={
            "kb_id": kb_id,
            "question_chars": len(question),
            "top_k": payload.top_k,
            "retrieved": len(hits),
            "status": result.status,
            "engine": result.engine,
            "citations": [item.note_id for item in result.citations],
            "degraded": bool(result.degraded_reason),
        },
    )
    return ApiResponse(data=result, trace_id=_trace(request))
