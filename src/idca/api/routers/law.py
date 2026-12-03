from typing import Annotated

from fastapi import APIRouter, Query, Request

from idca.api.deps import LawReadUser, LawWriteUser, SessionDep, audit_context
from idca.api.schemas import (
    ApiResponse,
    LawArticlePage,
    LawArticleRead,
    LawAskRead,
    LawAskRequest,
    LawCatalogRead,
    LawCitationRead,
    LawCorpusApplyRead,
    LawCorpusDiscard,
    LawCorpusUpdateCreate,
    LawCorpusUpdatePage,
    LawCorpusUpdateRead,
)
from idca.domains.law import service
from idca.domains.law import updates as update_service
from idca.llm import LAW_QA_PROMPT_VERSION, LawQaChannel, LLMError, build_llm_client
from idca.platform.audit import record_audit
from idca.platform.errors import InvalidPayloadError, ModelUnavailableError, NotFoundError

router = APIRouter(prefix="/law", tags=["law"])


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
    """单轮法规问答：先检索条文，再让模型只在条文范围内作答，并校验引用。"""
    trace_id = getattr(request.state, "trace_id", "")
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
            },
        )

    if not articles:
        result = LawAskRead(
            status="refused",
            refusal_reason="法规库未检索到相关条文，暂不能回答",
            prompt_version=LAW_QA_PROMPT_VERSION,
        )
        await _audit(result)
        return ApiResponse(data=result, trace_id=trace_id)

    client = build_llm_client()
    if client is None:
        raise ModelUnavailableError("未配置语义模型，暂不能生成问答；可改用条文检索接口")

    try:
        answer, refusal = await LawQaChannel(client).ask(payload.question, articles)
    except LLMError as exc:
        raise ModelUnavailableError("模型调用失败，请稍后重试") from exc

    if answer is None:
        result = LawAskRead(
            status="refused",
            refusal_reason=refusal,
            prompt_version=LAW_QA_PROMPT_VERSION,
            retrieved=retrieved,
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
        )
    await _audit(result)
    return ApiResponse(data=result, trace_id=trace_id)


@router.post("/updates", response_model=ApiResponse[LawCorpusUpdateRead], status_code=201)
async def create_corpus_update(
    request: Request,
    session: SessionDep,
    user: LawWriteUser,
    payload: LawCorpusUpdateCreate,
) -> ApiResponse[LawCorpusUpdateRead]:
    """提交一份新语料：与现行条文比对后生成待审更新单，不动条文表。"""
    try:
        corpus = update_service.parse_payload(payload.payload, payload.yaml)
        item = await update_service.create_update(
            session, corpus, note=payload.note, created_by=user.email
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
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
        },
    )
    return ApiResponse(
        data=LawCorpusUpdateRead.model_validate(item),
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
    return ApiResponse(
        data=LawCorpusUpdatePage(
            items=[LawCorpusUpdateRead.model_validate(item) for item in items],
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
        data=LawCorpusUpdateRead.model_validate(item),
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
            update=LawCorpusUpdateRead.model_validate(item), index=index
        ),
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
        item = await update_service.discard_update(session, item, note=payload.note)
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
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
        data=LawCorpusUpdateRead.model_validate(item),
        trace_id=getattr(request.state, "trace_id", ""),
    )
