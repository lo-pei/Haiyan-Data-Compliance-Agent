"""知识库本地优先工作区 API（CR-400）：总知识库（账号目录）/ 分知识库 / 云端同步。

- 前缀 `/api/v1/knowledge/workspace`；旧云端端点 `/api/v1/knowledge` 保持不变。
- 全部端点只要求登录（`CurrentUser`）：任意登录角色只能读写「自己账号」的知识库
  （tenant_id + user_id 双重限定），跨账号 / 跨租户 / 未知 id 一律 404。
- 文件落盘在 `<knowledge_root>/<tenant_id>/<user_id>/<分知识库目录>/`；总知识库本身
  不是数据库记录，而是账号目录。
- 写操作与问答均写审计（`record_audit`），detail 只含 ID、长度、计数、布尔等元数据；
  检索不写审计。手动同步失败：记录 `sync_error` 后抛 `KnowledgeSyncError`（502 / 1013）。
"""

from __future__ import annotations

import logging
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Query, Request, Response

from idca.api.deps import CurrentUser, SessionDep, audit_context
from idca.api.schemas import ApiResponse
from idca.domains.knowledge import law_docx, law_originals, local_store
from idca.domains.knowledge.contracts import (
    MAX_SEARCH_LIMIT,
    KnowledgeAskRead,
    KnowledgeAskRequest,
    KnowledgeImportRead,
    KnowledgeNoteCreate,
    KnowledgeNoteDetail,
    KnowledgeNoteImportRequest,
    KnowledgeNoteListRead,
    KnowledgeNoteUpdate,
    KnowledgeQaRecordDetailRead,
    KnowledgeQaRecordListRead,
    KnowledgeSearchRead,
    LocalBaseCreate,
    LocalBaseRead,
    LocalBaseUpdate,
    LocalPullRead,
    LocalWorkspaceRead,
    WorkspaceMetaRead,
    normalize_question,
)
from idca.platform.audit import record_audit
from idca.platform.errors import KnowledgeSyncError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/knowledge/workspace", tags=["knowledge"])

Actor = tuple[str, str, str]


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


def _actor(user: Any) -> Actor:
    """在调用领域层前固定操作者身份：领域层回滚会过期 ORM 对象，之后不再读 user。"""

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
# 元信息与分知识库
# ---------------------------------------------------------------------------


@router.get("/meta", response_model=ApiResponse[WorkspaceMetaRead])
async def get_workspace_meta(
    request: Request, user: CurrentUser, session: SessionDep
) -> ApiResponse[WorkspaceMetaRead]:
    """总知识库根路径 / 账号目录 / 上限；必要时初始化默认分知识库并迁移旧云端库。"""

    data = await local_store.get_meta(session, user=user)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.get("/bases", response_model=ApiResponse[LocalWorkspaceRead])
async def list_local_bases(
    request: Request, user: CurrentUser, session: SessionDep
) -> ApiResponse[LocalWorkspaceRead]:
    """列出发分知识库（先 ensure：建目录、迁移旧云端库、登记未登记目录、建默认库、统计）。"""

    data = await local_store.list_bases(session, user=user)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post("/bases", response_model=ApiResponse[LocalBaseRead])
async def create_local_base(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    payload: LocalBaseCreate,
) -> ApiResponse[LocalBaseRead]:
    actor = _actor(user)
    data, detail = await local_store.create_base(session, user=user, payload=payload)
    await _audit(
        session, request, actor=actor, event="knowledge_base_created", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.patch("/bases/{base_id}", response_model=ApiResponse[LocalBaseRead])
async def update_local_base(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str,
    payload: LocalBaseUpdate,
) -> ApiResponse[LocalBaseRead]:
    actor = _actor(user)
    data, detail = await local_store.update_base(
        session, user=user, base_id=base_id, payload=payload
    )
    await _audit(
        session, request, actor=actor, event="knowledge_base_updated", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.delete("/bases/{base_id}", response_model=ApiResponse[dict])
async def delete_local_base(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str,
) -> ApiResponse[dict]:
    actor = _actor(user)
    data, detail = await local_store.delete_base(session, user=user, base_id=base_id)
    await _audit(
        session, request, actor=actor, event="knowledge_base_deleted", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post("/bases/{base_id}/sync", response_model=ApiResponse[LocalBaseRead])
async def sync_local_base(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str,
) -> ApiResponse[LocalBaseRead]:
    """手动对账：成功刷新 last_synced_at 清 sync_error；失败置 sync_error 并 502。"""

    actor = _actor(user)
    try:
        data, detail = await local_store.sync_base(
            session, user=user, base_id=base_id
        )
    except KnowledgeSyncError:
        await _audit(
            session,
            request,
            actor=actor,
            event="knowledge_base_updated",
            detail={
                "local": True,
                "base_id": base_id,
                "action": "sync",
                "ok": False,
                "synced": False,
                "sync_enabled": True,
                "sync_error": True,
            },
        )
        raise
    await _audit(
        session, request, actor=actor, event="knowledge_base_updated", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post("/bases/{base_id}/pull", response_model=ApiResponse[LocalPullRead])
async def pull_local_base(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str,
) -> ApiResponse[LocalPullRead]:
    """从云端副本恢复本地：同名覆盖、补回缺失、本地独有保留。"""

    actor = _actor(user)
    data, detail = await local_store.pull_base(session, user=user, base_id=base_id)
    await _audit(
        session, request, actor=actor, event="knowledge_base_updated", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


# ---------------------------------------------------------------------------
# 笔记
# ---------------------------------------------------------------------------


@router.get(
    "/bases/{base_id}/notes", response_model=ApiResponse[KnowledgeNoteListRead]
)
async def list_local_notes(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str,
    folder: str | None = Query(
        default=None, description="按文件夹精确过滤；空串为根目录"
    ),
    tag: str | None = Query(
        default=None, description="按标签精确过滤（不区分大小写）"
    ),
) -> ApiResponse[KnowledgeNoteListRead]:
    data = await local_store.list_notes(
        session, user=user, base_id=base_id, folder=folder, tag=tag
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post(
    "/bases/{base_id}/notes/import",
    response_model=ApiResponse[KnowledgeImportRead],
)
async def import_local_notes(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str,
    payload: KnowledgeNoteImportRequest,
) -> ApiResponse[KnowledgeImportRead]:
    """批量导入 1–100 篇：逐条校验，非法 / 重名记入 skipped；审计只记计数。"""

    actor = _actor(user)
    data, detail = await local_store.import_notes(
        session, user=user, base_id=base_id, payload=payload
    )
    await _audit(
        session, request, actor=actor, event="knowledge_note_imported", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post(
    "/bases/{base_id}/notes", response_model=ApiResponse[KnowledgeNoteDetail]
)
async def create_local_note(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str,
    payload: KnowledgeNoteCreate,
) -> ApiResponse[KnowledgeNoteDetail]:
    actor = _actor(user)
    data, detail = await local_store.create_note(
        session, user=user, base_id=base_id, payload=payload
    )
    await _audit(
        session, request, actor=actor, event="knowledge_note_created", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.get(
    "/bases/{base_id}/notes/{note_id}",
    response_model=ApiResponse[KnowledgeNoteDetail],
)
async def get_local_note(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str,
    note_id: str,
) -> ApiResponse[KnowledgeNoteDetail]:
    data = await local_store.get_note_detail(
        session, user=user, base_id=base_id, note_id=note_id
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.get("/bases/{base_id}/notes/{note_id}/export/docx")
async def export_local_note_docx(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str,
    note_id: str,
) -> Response:
    """把当前账号的法规笔记导出为 DOCX；已录入原件的法规优先返回原件字节。"""
    detail = await local_store.get_note_detail(
        session, user=user, base_id=base_id, note_id=note_id
    )
    original = await law_originals.find_original_for_note(
        session, user=user, note_id=detail.id
    )
    if original is not None and original.content:
        filename = original.file_name or law_docx.docx_filename(detail.title or "法律法规")
        return Response(
            content=original.content,
            media_type=original.mime
            or "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
                "Content-Length": str(len(original.content)),
                "Cache-Control": "no-store",
                "X-Export-Source": "original",
            },
        )
    fallback_promulgation = law_docx.promulgation_fallback(detail.content or "")
    content = law_docx.build_law_docx(
        detail.content or "",
        detail.title or "法律法规",
        fallback_promulgation,
    )
    # 未录入原件的法规：按国家法规数据库命名规范 {标题}_{YYYYMMDD}.docx
    filename = law_docx.docx_filename(
        detail.title or "法律法规",
        law_docx.publish_date_from_content(detail.content or ""),
    )
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
            "Content-Length": str(len(content)),
            "Cache-Control": "no-store",
        },
    )


@router.get("/bases/{base_id}/notes/{note_id}/original-info")
async def get_local_note_original_info(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str,
    note_id: str,
) -> ApiResponse[dict]:
    """原件元信息：历史沿革时间线 + 同法各版本 note_id（供历史沿革点击跳转）。"""
    detail = await local_store.get_note_detail(
        session, user=user, base_id=base_id, note_id=note_id
    )
    original = await law_originals.get_original_info(
        session, user=user, note_id=detail.id
    )
    source_promulgation = ""
    if original is None:
        source_promulgation = await law_originals.find_promulgation_by_title(
            session, user=user, title=detail.title or ""
        )
    return ApiResponse(
        data={"original": original, "source_promulgation": source_promulgation},
        trace_id=_trace(request),
    )


@router.put(
    "/bases/{base_id}/notes/{note_id}",
    response_model=ApiResponse[KnowledgeNoteDetail],
)
async def update_local_note(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str,
    note_id: str,
    payload: KnowledgeNoteUpdate,
) -> ApiResponse[KnowledgeNoteDetail]:
    """更新本地笔记；改名 / 移动后 id 会变（响应返回新 id）；expected_version 被忽略。"""

    actor = _actor(user)
    data, detail = await local_store.update_note(
        session, user=user, base_id=base_id, note_id=note_id, payload=payload
    )
    await _audit(
        session, request, actor=actor, event="knowledge_note_updated", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.delete(
    "/bases/{base_id}/notes/{note_id}", response_model=ApiResponse[dict]
)
async def delete_local_note(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str,
    note_id: str,
) -> ApiResponse[dict]:
    actor = _actor(user)
    data, detail = await local_store.delete_note(
        session, user=user, base_id=base_id, note_id=note_id
    )
    await _audit(
        session, request, actor=actor, event="knowledge_note_deleted", detail=detail
    )
    return ApiResponse(data=data, trace_id=_trace(request))


# ---------------------------------------------------------------------------
# 检索与本地摘录问答（不调用云端模型）
# ---------------------------------------------------------------------------


@router.get(
    "/bases/{base_id}/search",
    response_model=ApiResponse[KnowledgeSearchRead],
    response_model_exclude_none=True,
)
async def search_local_notes(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str,
    q: str = Query(..., description="关键词（1–200 字）"),
    limit: int = Query(default=12, ge=1, le=MAX_SEARCH_LIMIT),
    mode: Literal["fuzzy", "phrase"] = Query(default="fuzzy"),
) -> ApiResponse[KnowledgeSearchRead]:
    data = await local_store.search_local_notes(
        session, user=user, base_id=base_id, query=q, limit=limit, mode=mode
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post("/bases/{base_id}/ask", response_model=ApiResponse[KnowledgeAskRead])
async def ask_local_base(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str,
    payload: KnowledgeAskRequest,
) -> ApiResponse[KnowledgeAskRead]:
    """本机检索 + 原文摘录：不调用云端模型，固定 engine=local-extractive。"""

    actor = _actor(user)
    question = normalize_question(payload.question)
    result = await local_store.ask_base(
        session, user=user, base_id=base_id, question=question, top_k=payload.top_k
    )
    # 问答成功后自动保存记录与引用快照（answered / insufficient 都保存；无引用也保存）
    record_id = await local_store.save_qa_record(
        session,
        user=user,
        base_id=base_id,
        question=question,
        result=result,
        top_k=payload.top_k,
    )
    result = result.model_copy(update={"record_id": record_id})
    await _audit(
        session,
        request,
        actor=actor,
        event="knowledge_question_answered",
        detail={
            "local": True,
            "base_id": base_id,
            "record_id": record_id,
            "question_chars": len(question),
            "top_k": payload.top_k,
            "retrieved": result.retrieved_count,
            "status": result.status,
            "engine": result.engine,
            "prompt_version": result.prompt_version,
            "citations": [item.note_id for item in result.citations],
            "degraded": bool(result.degraded_reason),
        },
    )
    return ApiResponse(data=result, trace_id=_trace(request))


# ---------------------------------------------------------------------------
# 问答记录：历史列表 / 详情（实时引用对比）/ 删除
# ---------------------------------------------------------------------------


@router.get("/qa-records", response_model=ApiResponse[KnowledgeQaRecordListRead])
async def list_local_qa_records(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str | None = Query(
        default=None, description="按分知识库 id 过滤（不传 / 空串为全部）"
    ),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
) -> ApiResponse[KnowledgeQaRecordListRead]:
    """本人问答记录分页（created_at desc, id desc）；不校验分知识库是否仍存在。"""

    data = await local_store.list_qa_records(
        session, user=user, base_id=base_id, limit=limit, offset=offset
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.get(
    "/qa-records/{record_id}",
    response_model=ApiResponse[KnowledgeQaRecordDetailRead],
)
async def get_local_qa_record(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    record_id: str,
) -> ApiResponse[KnowledgeQaRecordDetailRead]:
    """本人问答记录详情：读取时实时与当前本地笔记对比（只读，不写审计）。"""

    data = await local_store.get_qa_record_detail(
        session, user=user, record_id=record_id
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.get("/qa-records/{record_id}/export")
async def export_local_qa_record(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    record_id: str,
    format: Literal["md", "json"] = Query(
        default="md", description="导出格式：md（Markdown）或 json"
    ),
) -> Response:
    """导出本人一条问答记录（Markdown / JSON）：只输出保存时的回答与引用快照。

    不读取当前笔记、不做实时对比、不修改数据；写审计
    `knowledge_qa_record_exported`（只记记录标识、格式与引用数，不含问答原文）。
    """

    actor = _actor(user)
    content, media_type, detail = await local_store.export_qa_record(
        session, user=user, record_id=record_id, fmt=format
    )
    await _audit(
        session,
        request,
        actor=actor,
        event="knowledge_qa_record_exported",
        detail=detail,
    )
    extension = "json" if format == "json" else "md"
    filename = quote(f"知识库问答-{record_id[:8]}.{extension}")
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.delete("/qa-records", response_model=ApiResponse[dict])
async def delete_local_qa_records(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    base_id: str | None = Query(
        default=None, description="只删除该分知识库的记录（不传 / 空串为全部）"
    ),
) -> ApiResponse[dict]:
    """批量删除本人问答记录（可按分知识库限定），返回删除条数；审计只记范围与条数。"""

    actor = _actor(user)
    data, detail = await local_store.delete_qa_records(
        session, user=user, base_id=base_id
    )
    await _audit(
        session,
        request,
        actor=actor,
        event="knowledge_qa_records_deleted",
        detail=detail,
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.delete("/qa-records/{record_id}", response_model=ApiResponse[dict])
async def delete_local_qa_record(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    record_id: str,
) -> ApiResponse[dict]:
    """本人问答记录硬删除；审计只记 id / base_id / 引用数，不含问答原文。"""

    actor = _actor(user)
    data, detail = await local_store.delete_qa_record(
        session, user=user, record_id=record_id
    )
    await _audit(
        session,
        request,
        actor=actor,
        event="knowledge_qa_record_deleted",
        detail=detail,
    )
    return ApiResponse(data=data, trace_id=_trace(request))
