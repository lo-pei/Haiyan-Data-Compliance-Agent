from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Path, Query, Request, Response

from idca.api.deps import (
    CurrentUser,
    LawImpactNoticeActionUser,
    LawImpactNoticeGenerateUser,
    LawImpactReadUser,
    LawReadUser,
    LawWriteUser,
    SessionDep,
    audit_context,
)
from idca.api.schemas import (
    ApiResponse,
    LawArticlePage,
    LawArticleRead,
    LawAskRead,
    LawAskRequest,
    LawCatalogRead,
    LawCitationRead,
    LawCorpusApplyRead,
    LawCorpusApprovalRead,
    LawCorpusDecision,
    LawCorpusDiscard,
    LawCorpusRollbackRead,
    LawCorpusUpdateCreate,
    LawCorpusUpdatePage,
    LawCorpusUpdateRead,
    LawImpactNoticeActionRequest,
    LawImpactNoticeGenerateRead,
    LawImpactNoticeListRead,
    LawImpactNoticeRead,
    LawQaCitationSnapshotRead,
    LawQaFeedbackRequest,
    LawQaFeedbackStatsRead,
    LawQaRecordDetail,
    LawQaRecordPage,
    LawQaRecordRead,
    LawQaReferenceCheckRead,
    LawQaSessionPage,
    LawQaSessionRead,
    LawQaSessionRename,
    LawQaSessionSummaryRead,
    LawSourceChangeAck,
    LawSourceChangeAckRead,
    LawSourceChangePage,
    LawSourceChangeRead,
    LawSourceCheckRead,
    LawSourceCreate,
    LawSourcePage,
    LawSourceRead,
    LawSourceUpdate,
    LawUpdateImpactRead,
)
from idca.domains.law import impact as impact_service
from idca.domains.law import impact_notices as notice_service
from idca.domains.law import qa_citations, qa_history, service
from idca.domains.law import updates as update_service
from idca.domains.law import watch as watch_service
from idca.domains.settings.service import SettingsService
from idca.llm import LAW_QA_PROMPT_VERSION, LawQaChannel, LLMError, build_llm_client
from idca.platform.audit import record_audit
from idca.platform.errors import (
    ForbiddenError,
    InvalidPayloadError,
    ModelUnavailableError,
    NotFoundError,
)
from idca.platform.models import new_id

router = APIRouter(prefix="/law", tags=["law"])


def _as_utc(value: datetime | None) -> datetime | None:
    """不带时区的时间按 UTC 处理，与记录里的 `created_at` 可直接比较。"""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _can_read_impact_notices(user) -> bool:
    """列表读取权限：超级管理员或同时具备法规/审查/整改读权限。

    缺任一权限时由接口返回 200 空列表（不 403、不泄露是否存在），与
    ``LawImpactReadUser`` 的三权限交集口径一致。
    """
    if user.is_superuser:
        return True
    granted = {perm for role in user.roles for perm in role.permissions or []}
    return {"law:read", "review:read", "workflow:read"} <= granted


def _qa_record_detail(item) -> LawQaRecordDetail:
    """问答记录详情的序列化：result.record_id 为空时补当前记录 id。

    记录落库时可能尚未拿到 id（先保存再赋 record_id），导致库里的 result.record_id
    为空；这里只在响应里补齐，不覆盖已有非空值，也不改动数据库。
    """
    data = LawQaRecordDetail.model_validate(item)
    result = dict(data.result or {})
    if not str(result.get("record_id") or "").strip():
        result["record_id"] = data.id
    data.result = result
    return data


async def _update_read(
    session,
    item,
    approvals: list | None = None,
    tenant_id: str = "",
    rollback_approvals: list | None = None,
) -> LawCorpusUpdateRead:
    payload = LawCorpusUpdateRead.model_validate(item)
    rows = approvals if approvals is not None else await update_service.list_approvals(
        session, item.id
    )
    payload.approvals = [LawCorpusApprovalRead.model_validate(row) for row in rows]
    rollback_rows = (
        rollback_approvals
        if rollback_approvals is not None
        else await update_service.list_rollback_approvals(session, item.id)
    )
    payload.rollback_approvals = [
        LawCorpusApprovalRead.model_validate(row) for row in rollback_rows
    ]
    if tenant_id:
        # 删除条文的问答引用按当前租户现算：更新单共享，问答记录隔离
        check = await update_service.qa_reference_check(
            session,
            tenant_id,
            item.law_code,
            [entry.article_no for entry in payload.diff.removed],
        )
        payload.qa_references = LawQaReferenceCheckRead(**check)
    return payload


@router.get("/articles", response_model=ApiResponse[LawArticlePage])
async def search_articles(
    request: Request,
    session: SessionDep,
    user: LawReadUser,
    q: str = "",
    law: str = "",
    article: str = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[LawArticlePage]:
    """按关键词 / 法规代码 / 条文号检索条文，按相关度排序。"""
    items, total = await service.search_articles(
        session,
        q=q,
        law_code=law,
        article_no=article,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(
        data=LawArticlePage(
            items=[LawArticleRead.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/laws", response_model=ApiResponse[list[LawCatalogRead]])
async def list_laws(
    request: Request, session: SessionDep, user: LawReadUser
) -> ApiResponse[list[LawCatalogRead]]:
    """已入库的法规清单与语料版本，语料未导入时返回空列表。"""
    items = await service.list_laws(session)
    return ApiResponse(
        data=[LawCatalogRead(**item) for item in items],
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/articles/{article_id}", response_model=ApiResponse[LawArticleRead])
async def get_article(
    request: Request, session: SessionDep, user: LawReadUser, article_id: str
) -> ApiResponse[LawArticleRead]:
    item = await service.get_article(session, article_id)
    if item is None:
        raise NotFoundError("条文不存在")
    return ApiResponse(
        data=LawArticleRead.model_validate(item),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post("/ask", response_model=ApiResponse[LawAskRead])
async def ask_law(
    request: Request,
    session: SessionDep,
    user: LawReadUser,
    payload: LawAskRequest,
) -> ApiResponse[LawAskRead]:
    """法规问答：先检索条文，再让模型只在条文范围内作答，并校验引用。

    可选 `session_id` 支持连续追问：同一会话内加载最近 4 轮问答作为上下文，
    引用仍只允许来自本轮检索到的条文。
    """
    trace_id = getattr(request.state, "trace_id", "")
    session_id = payload.session_id.strip() or new_id()
    history: list[dict] = []
    if payload.session_id.strip():
        recent = await qa_history.list_session_records(
            session, user.tenant_id, session_id, limit=4, ascending=False
        )
        history = [
            {
                "question": item.question,
                "status": item.status,
                "conclusion": item.conclusion,
                "refusal_reason": item.refusal_reason,
            }
            for item in reversed(recent)
        ]
    articles, _ = await service.retrieve_for_question(
        session,
        question=payload.question,
        law_code=payload.law,
        limit=payload.top_k,
    )
    retrieved = [LawArticleRead.model_validate(item) for item in articles]

    async def _audit(result: LawAskRead) -> None:
        await record_audit(
            session,
            event="law_question_answered",
            context=audit_context(request),
            tenant_id=user.tenant_id,
            actor_id=user.id,
            actor_email=user.email,
            detail={
                "law_code": payload.law.upper(),
                "question_chars": len(payload.question),
                "top_k": payload.top_k,
                "retrieved": len(articles),
                "status": result.status,
                # 问题原文可能含业务信息，审计只留条号与计数
                "citations": [item.article_no for item in result.basis],
                "confidence": round(result.confidence, 2),
                "refusal_reason": result.refusal_reason[:100],
                "session_id": session_id,
                "history_turns": len(history),
            },
        )

    async def _save(result: LawAskRead) -> None:
        record = await qa_history.save_record(
            session,
            tenant_id=user.tenant_id,
            created_by=user.email,
            question=payload.question,
            law_code=payload.law,
            result=result.model_dump(mode="json"),
            session_id=session_id,
        )
        result.record_id = record.id

    if not articles:
        result = LawAskRead(
            status="refused",
            refusal_reason="法规库未检索到相关条文，暂不能回答",
            prompt_version=LAW_QA_PROMPT_VERSION,
            session_id=session_id,
        )
        await _save(result)
        await _audit(result)
        return ApiResponse(data=result, trace_id=trace_id)

    client = build_llm_client()
    if client is None:
        raise ModelUnavailableError("未配置语义模型，暂不能生成问答；可改用条文检索接口")

    try:
        answer, refusal = await LawQaChannel(client).ask(
            payload.question, articles, history
        )
    except LLMError as exc:
        raise ModelUnavailableError("模型调用失败，请稍后重试") from exc

    if answer is None:
        result = LawAskRead(
            status="refused",
            refusal_reason=refusal,
            prompt_version=LAW_QA_PROMPT_VERSION,
            retrieved=retrieved,
            session_id=session_id,
        )
    else:
        result = LawAskRead(
            status="answered",
            conclusion=answer.conclusion,
            basis=[
                LawCitationRead(
                    article_no=item.article_no,
                    law_name=item.law_name,
                    article_id=item.article_id,
                    quote=item.quote,
                    reason=item.reason,
                )
                for item in answer.citations
            ],
            conditions=answer.conditions,
            exceptions=answer.exceptions,
            advice=answer.advice,
            confidence=answer.confidence,
            prompt_version=LAW_QA_PROMPT_VERSION,
            retrieved=retrieved,
            session_id=session_id,
        )
    await _save(result)
    await _audit(result)
    return ApiResponse(data=result, trace_id=trace_id)


@router.get("/qa-records", response_model=ApiResponse[LawQaRecordPage])
async def list_qa_records(
    request: Request,
    session: SessionDep,
    user: LawReadUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    status: Annotated[str | None, Query(pattern="^(answered|refused)$")] = None,
    law_code: str | None = None,
    keyword: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> ApiResponse[LawQaRecordPage]:
    """租户内的问答记录，时间倒序；支持按状态、法规、关键词与提问时间筛选。"""
    since = _as_utc(since)
    until = _as_utc(until)
    if since and until and since > until:
        raise InvalidPayloadError("开始时间不能晚于结束时间")
    items, total = await qa_history.list_records(
        session,
        user.tenant_id,
        status=status,
        law_code=law_code,
        keyword=keyword,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(
        data=LawQaRecordPage(
            items=[LawQaRecordRead.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get(
    "/qa-records/feedback-stats",
    response_model=ApiResponse[LawQaFeedbackStatsRead],
)
async def get_qa_feedback_stats(
    request: Request,
    session: SessionDep,
    user: LawReadUser,
    since: datetime | None = None,
    until: datetime | None = None,
) -> ApiResponse[LawQaFeedbackStatsRead]:
    """问答反馈汇总：按法规 / Prompt 版本分组，可按提问时间范围过滤。

    须声明在 `/qa-records/{record_id}` 之前，避免被路径参数吞掉。
    """
    since = _as_utc(since)
    until = _as_utc(until)
    if since and until and since > until:
        raise InvalidPayloadError("开始时间不能晚于结束时间")
    stats = await qa_history.feedback_stats(
        session, user.tenant_id, since=since, until=until
    )
    return ApiResponse(
        data=LawQaFeedbackStatsRead(**stats),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get(
    "/qa-sessions",
    response_model=ApiResponse[LawQaSessionPage],
)
async def list_qa_sessions(
    request: Request,
    session: SessionDep,
    user: LawReadUser,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[LawQaSessionPage]:
    """按最近更新时间列出多轮会话摘要；不含会话编号为空的历史单轮记录。"""
    items, total = await qa_history.list_sessions(
        session, user.tenant_id, limit=limit, offset=offset
    )
    return ApiResponse(
        data=LawQaSessionPage(
            items=[LawQaSessionSummaryRead(**item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get(
    "/qa-sessions/{session_id}",
    response_model=ApiResponse[LawQaSessionRead],
)
async def get_qa_session(
    request: Request,
    session: SessionDep,
    user: LawReadUser,
    session_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,36}$")],
) -> ApiResponse[LawQaSessionRead]:
    """读取一次多轮会话的全部问答记录（时间升序），供页面恢复对话。"""
    items = await qa_history.list_session_records(
        session, user.tenant_id, session_id, limit=50, ascending=True
    )
    if not items:
        raise NotFoundError("会话不存在")
    return ApiResponse(
        data=LawQaSessionRead(
            session_id=session_id,
            items=[_qa_record_detail(item) for item in items],
            total=len(items),
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.delete("/qa-sessions/{session_id}", response_model=ApiResponse[dict])
async def delete_qa_session(
    request: Request,
    session: SessionDep,
    user: LawWriteUser,
    session_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,36}$")],
) -> ApiResponse[dict]:
    """删除整段多轮会话的全部问答记录（硬删除，写审计，不入归档）。

    按留存期的大批量清理走 `scripts/purge_law_qa_records.py`（删除前先归档）；
    审计只记会话编号与删除条数，问题与结论原文不入审计。
    """
    deleted = await qa_history.delete_session(session, user.tenant_id, session_id)
    if deleted == 0:
        raise NotFoundError("会话不存在")
    await record_audit(
        session,
        event="law_qa_session_deleted",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"session_id": session_id, "records": deleted},
    )
    return ApiResponse(
        data={"deleted": True, "session_id": session_id, "records": deleted},
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.put("/qa-sessions/{session_id}/title", response_model=ApiResponse[dict])
async def rename_qa_session(
    request: Request,
    session: SessionDep,
    user: LawWriteUser,
    session_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,36}$")],
    payload: LawQaSessionRename,
) -> ApiResponse[dict]:
    """重命名会话（覆盖首问标题）：只改展示标题，不改问答记录。"""
    title = payload.title.strip()
    if not title:
        raise InvalidPayloadError("标题不能为空白")
    try:
        clean = await qa_history.set_session_title(
            session, user.tenant_id, session_id, title, actor=user.email
        )
    except LookupError as exc:
        raise NotFoundError(str(exc)) from exc
    await record_audit(
        session,
        event="law_qa_session_renamed",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        # 标题可能含业务信息：审计只记长度，不记原文
        detail={"session_id": session_id, "title_chars": len(clean)},
    )
    return ApiResponse(
        data={"session_id": session_id, "title": clean},
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.delete("/qa-sessions/{session_id}/title", response_model=ApiResponse[dict])
async def clear_qa_session_title(
    request: Request,
    session: SessionDep,
    user: LawWriteUser,
    session_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,36}$")],
) -> ApiResponse[dict]:
    """清除会话标题覆盖，回到首问标题（幂等，没有覆盖也返回 200）。"""
    cleared = await qa_history.clear_session_title(session, user.tenant_id, session_id)
    await record_audit(
        session,
        event="law_qa_session_title_cleared",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"session_id": session_id, "cleared": cleared},
    )
    return ApiResponse(
        data={"session_id": session_id, "cleared": cleared},
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/qa-sessions/{session_id}/report")
async def export_qa_session_report(
    request: Request,
    session: SessionDep,
    user: LawReadUser,
    session_id: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,36}$")],
) -> Response:
    """导出整段多轮会话 Markdown：会话信息与逐轮问答，便于评审留档。

    审计 `law_qa_session_exported` 只记会话编号与轮次，不含问题与结论原文。
    """
    records = await qa_history.list_session_records(
        session, user.tenant_id, session_id, limit=50, ascending=True
    )
    if not records:
        raise NotFoundError("会话不存在")
    content = qa_history.session_report_markdown(records)
    await record_audit(
        session,
        event="law_qa_session_exported",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"session_id": session_id, "records": len(records)},
    )
    filename = quote(f"法规问答会话-{session_id[:8]}.md")
    return Response(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.post(
    "/qa-records/{record_id}/feedback",
    response_model=ApiResponse[LawQaRecordDetail],
)
async def submit_qa_feedback(
    request: Request,
    session: SessionDep,
    user: LawReadUser,
    record_id: str,
    payload: LawQaFeedbackRequest,
) -> ApiResponse[LawQaRecordDetail]:
    """记录用户对答案的评价（有用 / 没用），同一记录以最后一次为准。

    `reason` 只接受 `qa_history.FEEDBACK_REASONS` 内的差评原因代码；好评时忽略。
    """
    reason = payload.reason.strip()
    if reason and reason not in qa_history.FEEDBACK_REASONS:
        raise InvalidPayloadError("反馈原因不在可选范围")
    item = await qa_history.record_feedback(
        session,
        user.tenant_id,
        record_id,
        useful=payload.useful,
        note=payload.note,
        reason=reason,
        actor=user.email,
    )
    if item is None:
        raise NotFoundError("问答记录不存在")
    await record_audit(
        session,
        event="law_qa_feedback_recorded",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "record_id": item.id,
            "feedback": item.feedback,
            # 原因代码是固定枚举，可安全入审计；反馈原文可能含业务信息，只留长度
            "reason": item.feedback_reason,
            "note_chars": len(item.feedback_note),
            "status": item.status,
        },
    )
    return ApiResponse(
        data=LawQaRecordDetail.model_validate(item),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/qa-records/{record_id}", response_model=ApiResponse[LawQaRecordDetail])
async def get_qa_record(
    request: Request, session: SessionDep, user: LawReadUser, record_id: str
) -> ApiResponse[LawQaRecordDetail]:
    item = await qa_history.get_record(session, user.tenant_id, record_id)
    if item is None:
        raise NotFoundError("问答记录不存在")
    return ApiResponse(
        data=_qa_record_detail(item),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get(
    "/qa-records/{record_id}/citations",
    response_model=ApiResponse[LawQaCitationSnapshotRead],
)
async def get_qa_record_citations(
    request: Request, session: SessionDep, user: LawReadUser, record_id: str
) -> ApiResponse[LawQaCitationSnapshotRead]:
    """问答时条文快照与现行语料对比，并核验 basis 引文原句。

    只读接口：按租户取问答记录，不回写快照、不写审计。
    """
    item = await qa_history.get_record(session, user.tenant_id, record_id)
    if item is None:
        raise NotFoundError("问答记录不存在")
    data = await qa_citations.citation_snapshot(session, item, record_id=record_id)
    return ApiResponse(
        data=LawQaCitationSnapshotRead(**data),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.delete("/qa-records/{record_id}", response_model=ApiResponse[dict])
async def delete_qa_record(
    request: Request, session: SessionDep, user: LawWriteUser, record_id: str
) -> ApiResponse[dict]:
    """删除一条问答记录（用户显式动作，写审计；不留归档）。

    按留存期的大批量清理走 `scripts/purge_law_qa_records.py`（删除前先归档）；
    审计只记记录标识与元信息，问题与结论原文不入审计。
    """
    item = await qa_history.delete_record(session, user.tenant_id, record_id)
    if item is None:
        raise NotFoundError("问答记录不存在")
    await record_audit(
        session,
        event="law_qa_record_deleted",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "record_id": item.id,
            "law_code": item.law_code,
            "status": item.status,
            "had_feedback": bool(item.feedback),
        },
    )
    return ApiResponse(
        data={"deleted": True, "record_id": item.id},
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/qa-records/{record_id}/report")
async def export_qa_report(
    request: Request, session: SessionDep, user: LawReadUser, record_id: str
) -> Response:
    """导出问答记录 Markdown：问题、结论、依据与元信息。"""
    item = await qa_history.get_record(session, user.tenant_id, record_id)
    if item is None:
        raise NotFoundError("问答记录不存在")
    content = qa_history.report_markdown(item)
    await record_audit(
        session,
        event="law_qa_report_exported",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"record_id": item.id, "status": item.status},
    )
    filename = quote(f"法规问答-{item.id[:8]}.md")
    return Response(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.post("/updates", response_model=ApiResponse[LawCorpusUpdateRead], status_code=201)
async def create_corpus_update(
    request: Request,
    session: SessionDep,
    user: LawWriteUser,
    payload: LawCorpusUpdateCreate,
) -> ApiResponse[LawCorpusUpdateRead]:
    """提交一份新语料：与现行条文比对后生成待审更新单，不动条文表。"""
    approvers = payload.approvers
    group_name = (payload.approver_group or "").strip()
    if group_name:
        if payload.approvers is not None:
            raise InvalidPayloadError("不能同时指定审批组与手填会签人")
        members = await SettingsService(session).approval_group_members(
            user.tenant_id, group_name
        )
        if members is None:
            raise InvalidPayloadError(f"审批组不存在：{group_name}")
        approvers = members
    try:
        corpus = update_service.parse_payload(payload.payload, payload.yaml)
        item = await update_service.create_update(
            session,
            corpus,
            note=payload.note,
            created_by=user.email,
            tenant_id=user.tenant_id,
            approvers=approvers,
            approval_threshold=payload.approval_threshold,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    if group_name:
        approvers_source = "group"
    elif payload.approvers is None:
        approvers_source = "tenant_config" if item.approvers else "none"
    elif payload.approvers:
        approvers_source = "manual"
    else:
        approvers_source = "explicit_none"
    await record_audit(
        session,
        event="law_corpus_update_created",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "update_id": item.id,
            "law_code": item.law_code,
            "corpus_version": item.corpus_version,
            "previous_version": item.previous_version,
            "added": len(item.diff.get("added", [])),
            "updated": len(item.diff.get("updated", [])),
            "removed": len(item.diff.get("removed", [])),
            "affected_rules": [rule["rule_id"] for rule in item.affected_rules],
            "approver_count": len(item.approvers or []),
            "approvers_source": approvers_source,
            "approver_group": group_name,
            "approval_threshold": item.approval_threshold,
        },
    )
    return ApiResponse(
        data=await _update_read(session, item, tenant_id=user.tenant_id),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/updates", response_model=ApiResponse[LawCorpusUpdatePage])
async def list_corpus_updates(
    request: Request,
    session: SessionDep,
    user: LawReadUser,
    status: str = "",
    law: str = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[LawCorpusUpdatePage]:
    items, total = await update_service.list_updates(
        session, status=status, law_code=law, limit=limit, offset=offset
    )
    approvals = await update_service.approvals_map(session, [item.id for item in items])
    rollback_approvals = await update_service.rollback_approvals_map(
        session, [item.id for item in items]
    )
    return ApiResponse(
        data=LawCorpusUpdatePage(
            items=[
                await _update_read(
                    session,
                    item,
                    approvals.get(item.id, []),
                    rollback_approvals=rollback_approvals.get(item.id, []),
                )
                for item in items
            ],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/updates/{update_id}", response_model=ApiResponse[LawCorpusUpdateRead])
async def get_corpus_update(
    request: Request, session: SessionDep, user: LawReadUser, update_id: str
) -> ApiResponse[LawCorpusUpdateRead]:
    item = await update_service.get_update(session, update_id)
    if item is None:
        raise NotFoundError("语料更新单不存在")
    return ApiResponse(
        data=await _update_read(session, item, tenant_id=user.tenant_id),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get(
    "/updates/{update_id}/impact", response_model=ApiResponse[LawUpdateImpactRead]
)
async def get_corpus_update_impact(
    request: Request,
    session: SessionDep,
    user: LawImpactReadUser,
    update_id: str,
    review_limit: Annotated[int | None, Query(ge=1, le=100)] = None,
    review_offset: Annotated[int, Query(ge=0)] = 0,
    task_limit: Annotated[int | None, Query(ge=1, le=500)] = None,
    task_offset: Annotated[int, Query(ge=0)] = 0,
    possible_limit: Annotated[int | None, Query(ge=1, le=50)] = None,
    possible_offset: Annotated[int, Query(ge=0)] = 0,
    finding_limit: Annotated[int | None, Query(ge=1, le=500)] = None,
) -> ApiResponse[LawUpdateImpactRead]:
    """更新单对当前租户历史审查/整改任务的只读精确影响清单。

    只按已保存的 citation_snapshot 条文引用匹配（updated + removed，不含 added），
    不发通知、不建待办、不改任何业务数据、不写审计。``reviews`` / ``tasks`` 与
    「可能相关」折叠区均支持分页（``review_limit/review_offset``、``task_limit/
    task_offset``、``possible_limit/possible_offset``，默认 50/200/20）；每审查
    ``matched_findings`` 最多 ``finding_limit``（默认 100）条并以
    ``matched_finding_count`` 返回全量。``summary`` 与 ``possible_related`` 计数
    始终为全量；不传 limit 时读模块常量。
    """
    item = await update_service.get_update(session, update_id)
    if item is None:
        raise NotFoundError("语料更新单不存在")
    data = await impact_service.build_impact(
        session,
        item,
        user.tenant_id,
        max_reviews=(
            review_limit
            if review_limit is not None
            else impact_service.IMPACT_REVIEW_LIST_LIMIT
        ),
        max_tasks=(
            task_limit if task_limit is not None else impact_service.IMPACT_TASK_LIST_LIMIT
        ),
        review_offset=review_offset,
        task_offset=task_offset,
        possible_offset=possible_offset,
        possible_limit=(
            possible_limit
            if possible_limit is not None
            else impact_service.POSSIBLE_RELATED_REVIEW_LIMIT
        ),
        max_findings_per_review=(
            finding_limit
            if finding_limit is not None
            else impact_service.IMPACT_FINDINGS_PER_REVIEW_LIMIT
        ),
    )
    return ApiResponse(
        data=LawUpdateImpactRead(**data),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/updates/{update_id}/impact-notices",
    response_model=ApiResponse[LawImpactNoticeGenerateRead],
)
async def generate_corpus_update_impact_notices(
    request: Request,
    session: SessionDep,
    user: LawImpactNoticeGenerateUser,
    update_id: str,
) -> ApiResponse[LawImpactNoticeGenerateRead]:
    """按更新单为当前租户生成/刷新精确复查提示（同一更新单 + 审查合并去重）。

    复用影响清单的精确匹配结果：每个受影响审查一条提示；open / snoozed 仅在
    派生字段变化时刷新，review_scheduled / no_action / withdrawn 不重开。
    已弃用或已回滚的更新单返回 409，不再生成。
    """
    item = await update_service.get_update(session, update_id)
    if item is None:
        raise NotFoundError("语料更新单不存在")
    if item.status in notice_service.WITHDRAWN_UPDATE_STATUSES:
        raise notice_service.ImpactNoticeConflictError(
            "更新单已弃用或已回滚，不能再生成复查提示"
        )
    result = await notice_service.generate_notices(
        session, item, tenant_id=user.tenant_id, actor_email=user.email
    )
    # 仅在本租户确有新建/刷新时写审计；全为 unchanged/skipped 不写
    if result["created"] + result["refreshed"] > 0:
        await record_audit(
            session,
            event=notice_service.EVENT_GENERATED,
            context=audit_context(request),
            tenant_id=user.tenant_id,
            actor_id=user.id,
            actor_email=user.email,
            detail={
                "update_id": result["update_id"],
                "law_code": result["law_code"],
                "created": result["created"],
                "refreshed": result["refreshed"],
                "unchanged": result["unchanged"],
                "skipped": result["skipped"],
            },
        )
    rows = await notice_service.list_update_notices(
        session, user.tenant_id, result["update_id"]
    )
    payloads = await notice_service.serialize_notices(session, rows)
    return ApiResponse(
        data=LawImpactNoticeGenerateRead(
            update_id=result["update_id"],
            created=result["created"],
            refreshed=result["refreshed"],
            unchanged=result["unchanged"],
            skipped=result["skipped"],
            notices=[LawImpactNoticeRead.model_validate(payload) for payload in payloads],
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get(
    "/impact-notices",
    response_model=ApiResponse[LawImpactNoticeListRead],
)
async def list_law_impact_notices(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    update_id: str = "",
    scope: Literal["active", "all"] = "active",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[LawImpactNoticeListRead]:
    """当前租户的复查提示列表。

    仅当超级管理员或同时具备 law:read + review:read + workflow:read 时返回数据，
    否则 200 空列表（不 403、不泄露）；始终按当前租户过滤。scope=active 只返回
    待处理（open）与已到提醒时间（或未设提醒时间）的 snoozed；scope=all 返回全部。
    """
    trace_id = getattr(request.state, "trace_id", "")
    if not _can_read_impact_notices(user):
        return ApiResponse(
            data=LawImpactNoticeListRead(items=[], total=0),
            trace_id=trace_id,
        )
    target_update = update_id.strip()
    if target_update:
        target = await update_service.get_update(session, target_update)
        if target is None:
            raise NotFoundError("语料更新单不存在")
    rows, total = await notice_service.list_notices(
        session,
        user.tenant_id,
        update_id=target_update,
        scope=scope,
        limit=limit,
        offset=offset,
    )
    payloads = await notice_service.serialize_notices(session, rows)
    return ApiResponse(
        data=LawImpactNoticeListRead(
            items=[LawImpactNoticeRead.model_validate(item) for item in payloads],
            total=total,
        ),
        trace_id=trace_id,
    )


@router.post(
    "/impact-notices/{notice_id}/action",
    response_model=ApiResponse[LawImpactNoticeRead],
)
async def act_law_impact_notice(
    request: Request,
    session: SessionDep,
    user: LawImpactNoticeActionUser,
    notice_id: str,
    payload: LawImpactNoticeActionRequest,
) -> ApiResponse[LawImpactNoticeRead]:
    """负责人对复查提示做一次性动作：安排复查 / 无需处理（需说明）/ 稍后提醒。

    提示指定了负责人（关联整改任务 owner_email）时仅负责人或超级管理员可执行，
    其余 403；未指定负责人时由具备 law:read + review:read + workflow:write 的成员处理。
    只更新提示行自身的 status/note/acted_by/acted_at/remind_at，不改更新单、
    审查、finding 或整改任务；审计只记元数据与 note 长度，不记原文。
    """
    notice = await notice_service.act_on_notice(
        session,
        tenant_id=user.tenant_id,
        notice_id=notice_id,
        action=payload.action,
        note=payload.note,
        remind_at=payload.remind_at,
        actor_email=user.email,
        actor_is_superuser=user.is_superuser,
    )
    await record_audit(
        session,
        event=notice_service.EVENT_ACTION,
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail=notice_service.action_audit_detail(notice, payload.action),
    )
    data = await notice_service.read_notice_payload(session, notice)
    return ApiResponse(
        data=LawImpactNoticeRead.model_validate(data),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post("/updates/{update_id}/apply", response_model=ApiResponse[LawCorpusApplyRead])
async def apply_corpus_update(
    request: Request, session: SessionDep, user: LawWriteUser, update_id: str
) -> ApiResponse[LawCorpusApplyRead]:
    """应用更新单：重写条文表（检索索引）并记录新语料版本。"""
    item = await update_service.get_update(session, update_id)
    if item is None:
        raise NotFoundError("语料更新单不存在")
    try:
        index = await update_service.apply_update(session, item, actor_email=user.email)
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    await record_audit(
        session,
        event="law_corpus_update_applied",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "update_id": item.id,
            "law_code": item.law_code,
            "previous_version": item.previous_version,
            **index,
        },
    )
    return ApiResponse(
        data=LawCorpusApplyRead(
            update=await _update_read(session, item), index=index
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/updates/{update_id}/approve", response_model=ApiResponse[LawCorpusUpdateRead]
)
async def approve_corpus_update(
    request: Request,
    session: SessionDep,
    user: LawWriteUser,
    update_id: str,
    payload: LawCorpusDecision,
) -> ApiResponse[LawCorpusUpdateRead]:
    """更新单会签：通过或驳回；驳回即弃用，需重新提交新语料。"""
    item = await update_service.get_update(session, update_id)
    if item is None:
        raise NotFoundError("语料更新单不存在")
    try:
        item = await update_service.decide_approval(
            session,
            item,
            action=payload.action,
            actor_email=user.email,
            note=payload.note,
            actor_id=user.id,
            context=audit_context(request),
        )
    except update_service.NotUpdateApproverError as exc:
        raise ForbiddenError(str(exc)) from exc
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    # 会签驳回使更新单真正变为 discarded 时，服务层已统一撤回未处理提示并写逐租户审计
    await record_audit(
        session,
        event=(
            "law_corpus_update_approved"
            if payload.action == "approve"
            else "law_corpus_update_rejected"
        ),
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "update_id": item.id,
            "law_code": item.law_code,
            "corpus_version": item.corpus_version,
            "status": item.status,
            "note": payload.note[:100],
        },
    )
    return ApiResponse(
        data=await _update_read(session, item),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/updates/{update_id}/rollback", response_model=ApiResponse[LawCorpusRollbackRead]
)
async def rollback_corpus_update(
    request: Request, session: SessionDep, user: LawWriteUser, update_id: str
) -> ApiResponse[LawCorpusRollbackRead]:
    """回滚最近一次应用的更新单：配置了会签人的先登记申请，未配置的立即执行。"""
    item = await update_service.get_update(session, update_id)
    if item is None:
        raise NotFoundError("语料更新单不存在")
    try:
        result, executed = await update_service.request_rollback(
            session,
            item,
            actor_email=user.email,
            actor_id=user.id,
            context=audit_context(request),
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    # 直接回滚真正执行成功（rolled_back）时服务层已统一撤回未处理提示；进入会签不撤
    await record_audit(
        session,
        event=(
            "law_corpus_update_rolled_back"
            if executed
            else "law_corpus_update_rollback_requested"
        ),
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "update_id": item.id,
            "law_code": item.law_code,
            "corpus_version": item.corpus_version,
            "approver_count": len(item.approvers or []),
            "approval_threshold": item.approval_threshold,
            **({"via": "direct", **result} if executed else {}),
        },
    )
    return ApiResponse(
        data=LawCorpusRollbackRead(
            update=await _update_read(session, item),
            result=result,
            pending=not executed,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/updates/{update_id}/rollback/approve",
    response_model=ApiResponse[LawCorpusRollbackRead],
)
async def approve_corpus_rollback(
    request: Request,
    session: SessionDep,
    user: LawWriteUser,
    update_id: str,
    payload: LawCorpusDecision,
) -> ApiResponse[LawCorpusRollbackRead]:
    """回滚会签：通过累计到阈值即自动执行回滚；任一驳回取消本次回滚申请。"""
    item = await update_service.get_update(session, update_id)
    if item is None:
        raise NotFoundError("语料更新单不存在")
    try:
        item, result = await update_service.decide_rollback(
            session,
            item,
            action=payload.action,
            actor_email=user.email,
            note=payload.note,
            actor_id=user.id,
            context=audit_context(request),
        )
    except update_service.NotUpdateApproverError as exc:
        raise ForbiddenError(str(exc)) from exc
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    # 回滚会签达到阈值并真正执行回滚（result 非空）时服务层已统一撤回未处理提示；
    # 普通通过未达阈值、驳回取消申请均不撤
    await record_audit(
        session,
        event=(
            "law_corpus_update_rollback_approved"
            if payload.action == "approve"
            else "law_corpus_update_rollback_rejected"
        ),
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "update_id": item.id,
            "law_code": item.law_code,
            "status": item.status,
            "note": payload.note[:100],
        },
    )
    if result is not None:
        await record_audit(
            session,
            event="law_corpus_update_rolled_back",
            context=audit_context(request),
            tenant_id=user.tenant_id,
            actor_id=user.id,
            actor_email=user.email,
            detail={
                "update_id": item.id,
                "law_code": item.law_code,
                "corpus_version": item.corpus_version,
                "via": "countersign",
                **result,
            },
        )
    return ApiResponse(
        data=LawCorpusRollbackRead(
            update=await _update_read(session, item),
            result=result or {},
            pending=item.rollback_requested_at is not None,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/updates/{update_id}/rollback/cancel",
    response_model=ApiResponse[LawCorpusUpdateRead],
)
async def cancel_corpus_rollback(
    request: Request, session: SessionDep, user: LawWriteUser, update_id: str
) -> ApiResponse[LawCorpusUpdateRead]:
    """撤回待会签的回滚申请；更新单保持已应用，之后可重新申请。"""
    item = await update_service.get_update(session, update_id)
    if item is None:
        raise NotFoundError("语料更新单不存在")
    try:
        item = await update_service.cancel_rollback(session, item)
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    await record_audit(
        session,
        event="law_corpus_update_rollback_cancelled",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"update_id": item.id, "law_code": item.law_code},
    )
    return ApiResponse(
        data=await _update_read(session, item),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post("/updates/{update_id}/discard", response_model=ApiResponse[LawCorpusUpdateRead])
async def discard_corpus_update(
    request: Request,
    session: SessionDep,
    user: LawWriteUser,
    update_id: str,
    payload: LawCorpusDiscard,
) -> ApiResponse[LawCorpusUpdateRead]:
    item = await update_service.get_update(session, update_id)
    if item is None:
        raise NotFoundError("语料更新单不存在")
    try:
        item = await update_service.discard_update(
            session,
            item,
            note=payload.note,
            actor_email=user.email,
            actor_id=user.id,
            context=audit_context(request),
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    # 弃用待审更新单时，服务层已统一跨租户撤回未处理提示并写逐租户审计
    await record_audit(
        session,
        event="law_corpus_update_discarded",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"update_id": item.id, "law_code": item.law_code, "note": payload.note[:100]},
    )
    return ApiResponse(
        data=await _update_read(session, item),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/sources", response_model=ApiResponse[LawSourcePage])
async def list_law_sources(
    request: Request,
    session: SessionDep,
    user: LawReadUser,
    status: str = "",
    law: str = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[LawSourcePage]:
    """法规来源监听清单：状态、最近检查与连续失败次数。"""
    items, total = await watch_service.list_sources(
        session, status=status, law_code=law, limit=limit, offset=offset
    )
    return ApiResponse(
        data=LawSourcePage(
            items=[LawSourceRead.model_validate(watch_service.source_read(item)) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post("/sources", response_model=ApiResponse[LawSourceRead], status_code=201)
async def create_law_source(
    request: Request,
    session: SessionDep,
    user: LawWriteUser,
    payload: LawSourceCreate,
) -> ApiResponse[LawSourceRead]:
    """登记一个法规来源；只建配置，不立即抓取，避免保存动作阻塞在远端。"""
    try:
        item = await watch_service.create_source(
            session,
            law_code=payload.law_code,
            law_name=payload.law_name,
            url=payload.url,
            check_interval_minutes=payload.check_interval_minutes,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    await record_audit(
        session,
        event="law_source_created",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "source_id": item.id,
            "law_code": item.law_code,
            "url": item.url,
            "check_interval_minutes": item.check_interval_minutes,
        },
    )
    return ApiResponse(
        data=LawSourceRead.model_validate(watch_service.source_read(item)),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/sources/{source_id}", response_model=ApiResponse[LawSourceRead])
async def get_law_source(
    request: Request, session: SessionDep, user: LawReadUser, source_id: str
) -> ApiResponse[LawSourceRead]:
    item = await watch_service.get_source(session, source_id)
    if item is None:
        raise NotFoundError("法规来源不存在")
    return ApiResponse(
        data=LawSourceRead.model_validate(watch_service.source_read(item)),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.patch("/sources/{source_id}", response_model=ApiResponse[LawSourceRead])
async def update_law_source(
    request: Request,
    session: SessionDep,
    user: LawWriteUser,
    source_id: str,
    payload: LawSourceUpdate,
) -> ApiResponse[LawSourceRead]:
    """改地址/间隔或停用；换地址会清空指纹，下次检查重新建立基线。"""
    item = await watch_service.get_source(session, source_id)
    if item is None:
        raise NotFoundError("法规来源不存在")
    fields = payload.model_dump(exclude_unset=True)
    try:
        item = await watch_service.update_source(session, item, **fields)
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    await record_audit(
        session,
        event="law_source_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "source_id": item.id,
            "law_code": item.law_code,
            "fields": sorted(fields),
            "enabled": item.enabled,
        },
    )
    return ApiResponse(
        data=LawSourceRead.model_validate(watch_service.source_read(item)),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post("/sources/{source_id}/check", response_model=ApiResponse[LawSourceCheckRead])
async def check_law_source(
    request: Request, session: SessionDep, user: LawWriteUser, source_id: str
) -> ApiResponse[LawSourceCheckRead]:
    """立即抓取一次：首次只建立基线，指纹变化置 changed 并写审计。"""
    item = await watch_service.get_source(session, source_id)
    if item is None:
        raise NotFoundError("法规来源不存在")
    result = await watch_service.check_source(
        session, item, trigger="manual"
    )
    await watch_service.audit_check_result(
        session, item, result, context=audit_context(request), actor_email=user.email
    )
    await watch_service.notify_check_result(item, result, session=session)
    await watch_service.maybe_draft_corpus_update(
        session, item, result, context=audit_context(request), actor_email=user.email
    )
    return ApiResponse(
        data=LawSourceCheckRead(
            source=LawSourceRead.model_validate(watch_service.source_read(item)),
            changed=result["changed"],
            first_baseline=result["first_baseline"],
            previous_status=result["previous_status"],
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get(
    "/sources/{source_id}/changes", response_model=ApiResponse[LawSourceChangePage]
)
async def list_law_source_changes(
    request: Request,
    session: SessionDep,
    user: LawReadUser,
    source_id: str,
    acknowledged: bool | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[LawSourceChangePage]:
    """来源变化历史：每次指纹变化一条，含条号、时间与有上限的逐字差异。

    `diff` 可能为空对象（无上一次正文快照或超出存储上限）；`acknowledged` 筛选
    待确认（false）/已确认（true）；`since` / `until` 按发现时间闭区间过滤；
    `pending_total` 始终返回该来源待确认总数，不随筛选变化。
    """
    item = await watch_service.get_source(session, source_id)
    if item is None:
        raise NotFoundError("法规来源不存在")
    rows, total = await watch_service.list_changes(
        session,
        source_id,
        acknowledged=acknowledged,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    pending_total = await watch_service.pending_change_count(session, source_id)
    return ApiResponse(
        data=LawSourceChangePage(
            items=[
                LawSourceChangeRead.model_validate(watch_service.change_read(row))
                for row in rows
            ],
            total=total,
            limit=limit,
            offset=offset,
            pending_total=pending_total,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/sources/{source_id}/changes/ack-all",
    response_model=ApiResponse[LawSourceChangeAckRead],
)
async def acknowledge_all_law_source_changes(
    request: Request,
    session: SessionDep,
    user: LawWriteUser,
    source_id: str,
) -> ApiResponse[LawSourceChangeAckRead]:
    """确认该来源的全部待确认变化（跨页，含当前页未勾选的记录）。

    无待确认时幂等返回 0；全部清空后来源回到正常，写审计
    `law_source_changes_acknowledged`（detail 带 `mode=all`）。
    """
    item = await watch_service.get_source(session, source_id)
    if item is None:
        raise NotFoundError("法规来源不存在")
    acknowledged = await watch_service.acknowledge_all_changes(
        session, item, actor_email=user.email
    )
    pending_total = await watch_service.pending_change_count(session, item.id)
    await record_audit(
        session,
        event="law_source_changes_acknowledged",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "source_id": item.id,
            "law_code": item.law_code,
            "mode": "all",
            "acknowledged": acknowledged,
            "pending_total": pending_total,
            "source_status": item.status,
        },
    )
    return ApiResponse(
        data=LawSourceChangeAckRead(
            acknowledged=acknowledged,
            pending_total=pending_total,
            source=LawSourceRead.model_validate(watch_service.source_read(item)),
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/sources/{source_id}/changes/ack",
    response_model=ApiResponse[LawSourceChangeAckRead],
)
async def acknowledge_law_source_changes(
    request: Request,
    session: SessionDep,
    user: LawWriteUser,
    source_id: str,
    payload: LawSourceChangeAck,
) -> ApiResponse[LawSourceChangeAckRead]:
    """批量确认所选变化记录：只置确认时间；全部待确认清空时来源回到正常。"""
    item = await watch_service.get_source(session, source_id)
    if item is None:
        raise NotFoundError("法规来源不存在")
    try:
        acknowledged, pending_total = await watch_service.acknowledge_changes(
            session, item, payload.ids, actor_email=user.email
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    await record_audit(
        session,
        event="law_source_changes_acknowledged",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "source_id": item.id,
            "law_code": item.law_code,
            "requested": len(payload.ids),
            "acknowledged": acknowledged,
            "pending_total": pending_total,
            "source_status": item.status,
        },
    )
    return ApiResponse(
        data=LawSourceChangeAckRead(
            acknowledged=acknowledged,
            pending_total=pending_total,
            source=LawSourceRead.model_validate(watch_service.source_read(item)),
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post("/sources/{source_id}/ack", response_model=ApiResponse[LawSourceRead])
async def acknowledge_law_source(
    request: Request, session: SessionDep, user: LawWriteUser, source_id: str
) -> ApiResponse[LawSourceRead]:
    """确认已处理来源变化：状态回到 ok，等下一次指纹变化再提醒。"""
    item = await watch_service.get_source(session, source_id)
    if item is None:
        raise NotFoundError("法规来源不存在")
    try:
        item = await watch_service.acknowledge_source(
            session, item, actor_email=user.email
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    await record_audit(
        session,
        event="law_source_acknowledged",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"source_id": item.id, "law_code": item.law_code},
    )
    return ApiResponse(
        data=LawSourceRead.model_validate(watch_service.source_read(item)),
        trace_id=getattr(request.state, "trace_id", ""),
    )
