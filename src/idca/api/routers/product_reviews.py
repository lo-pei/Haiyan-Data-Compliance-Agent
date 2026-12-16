from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Query, Request, Response

from idca.api.deps import ReviewReadUser, ReviewWriteUser, SessionDep, audit_context
from idca.api.schemas import (
    ApiResponse,
    ProductContentReviewSummary,
    ProductObservationRead,
    ProductReviewCreate,
    ProductReviewerNoteAckBatchRequest,
    ProductReviewerNoteAckRequest,
    ProductReviewerNoteIgnoreBatchRequest,
    ProductReviewerNoteRead,
    ProductReviewerNoteUnacknowledgeBatchRequest,
    ProductReviewerNoteUnignoreBatchRequest,
    ProductReviewerRunRead,
    ProductReviewPage,
    ProductReviewRead,
    ProductReviewSummaryRead,
)
from idca.domains.compliance import product as service
from idca.domains.settings.service import SettingsService
from idca.llm import build_reviewer_channel
from idca.platform.audit import record_audit
from idca.platform.errors import InvalidPayloadError, ModelUnavailableError

router = APIRouter(prefix="/product-reviews", tags=["product-reviews"])


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


def _detail_read(detail: service.ProductDetail) -> ProductReviewRead:
    product = detail.product
    summary = service.review_summary(detail)
    return ProductReviewRead(
        id=product.id,
        title=product.title,
        input_url=product.input_url,
        final_url=product.final_url,
        source_kind=product.source_kind,
        fetch_status=product.fetch_status,
        fetch_error=product.fetch_error,
        http_status=product.http_status,
        fetched_at=product.fetched_at,
        html_sha256=product.html_sha256,
        snapshot_bytes=product.snapshot_bytes,
        page_title=product.page_title,
        page_text_chars=product.page_text_chars,
        content_warning=product.content_warning,
        policy_found=product.policy_found,
        policy_url=product.policy_url,
        policy_status=product.policy_status,
        document_id=product.document_id,
        review_id=product.review_id,
        status=product.status,
        verdict=product.verdict,
        verdict_label=service.VERDICT_LABELS.get(product.verdict, ""),
        verdict_basis=product.verdict_basis or {},
        reviewer_status=product.reviewer_status,
        reviewer_model=product.reviewer_model,
        reviewer_prompt_version=product.reviewer_prompt_version,
        reviewer_error=product.reviewer_error,
        reviewer_reviewed_at=product.reviewer_reviewed_at,
        observations=[
            ProductObservationRead.model_validate(item) for item in detail.observations
        ],
        review_summary=ProductContentReviewSummary(**summary) if summary else None,
        reviewer_notes=[
            ProductReviewerNoteRead.model_validate(note) for note in detail.reviewer_notes
        ],
        created_by=product.created_by,
        created_at=product.created_at,
        updated_at=product.updated_at,
    )


def _summary_read(product) -> ProductReviewSummaryRead:
    return ProductReviewSummaryRead(
        id=product.id,
        title=product.title,
        input_url=product.input_url,
        source_kind=product.source_kind,
        fetch_status=product.fetch_status,
        policy_status=product.policy_status,
        status=product.status,
        verdict=product.verdict,
        verdict_label=service.VERDICT_LABELS.get(product.verdict, ""),
        reviewer_status=product.reviewer_status,
        created_at=product.created_at,
    )


@router.post("", response_model=ApiResponse[ProductReviewRead], status_code=201)
async def create_product_review(
    request: Request,
    session: SessionDep,
    user: ReviewWriteUser,
    payload: ProductReviewCreate,
) -> ApiResponse[ProductReviewRead]:
    """创建产品审查：抓取取证 + 页面观测，可审文本转入既有审查流水线。"""
    svc = service.ProductService(session)
    product_id = await svc.create(
        tenant_id=user.tenant_id,
        created_by=user.email,
        created_by_id=user.id,
        title=payload.title,
        url=payload.url,
        pasted_text=payload.pasted_text,
    )
    detail = await svc.get(user.tenant_id, product_id)
    product = detail.product
    await record_audit(
        session,
        event="product_review_created",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "product_review_id": product.id,
            "source_kind": product.source_kind,
            "policy_status": product.policy_status,
            "review_id": product.review_id,
        },
    )
    return ApiResponse(data=_detail_read(detail), trace_id=_trace(request))


@router.get("", response_model=ApiResponse[ProductReviewPage])
async def list_product_reviews(
    request: Request,
    session: SessionDep,
    user: ReviewReadUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    status: Annotated[
        str | None, Query(pattern="^(pending|running|completed|failed)$")
    ] = None,
    keyword: Annotated[str | None, Query(max_length=100)] = None,
    verdict: Annotated[
        str | None, Query(pattern="^(high_risk|attention|no_issue|pending)$")
    ] = None,
    fetch_status: Annotated[str | None, Query(pattern="^(ok|failed|skipped)$")] = None,
    reviewer_status: Annotated[str | None, Query(pattern="^(none|ok|failed)$")] = None,
) -> ApiResponse[ProductReviewPage]:
    # pending 表示结论未定稿（verdict 为空串），供页面筛出未完成/失败记录
    verdict_value = "" if verdict == "pending" else verdict
    rows, total = await service.ProductService(session).list_products(
        user.tenant_id,
        status=status,
        keyword=keyword,
        verdict=verdict_value,
        fetch_status=fetch_status,
        reviewer_status=reviewer_status,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(
        data=ProductReviewPage(
            items=[_summary_read(row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=_trace(request),
    )


@router.get("/{product_id}", response_model=ApiResponse[ProductReviewRead])
async def get_product_review(
    request: Request,
    session: SessionDep,
    user: ReviewReadUser,
    product_id: str,
) -> ApiResponse[ProductReviewRead]:
    detail = await service.ProductService(session).get(user.tenant_id, product_id)
    return ApiResponse(data=_detail_read(detail), trace_id=_trace(request))


@router.post(
    "/{product_id}/reviewer-notes", response_model=ApiResponse[ProductReviewerRunRead]
)
async def trigger_product_reviewer(
    request: Request,
    session: SessionDep,
    user: ReviewWriteUser,
    product_id: str,
) -> ApiResponse[ProductReviewerRunRead]:
    """独立复核：对结论/观测/finding/报告草稿逐条给出意见（只出意见，不改主结论）。"""
    channel = build_reviewer_channel()
    if channel is None:
        raise ModelUnavailableError(
            "独立复核未启用或未配置模型（设置 IDCA_REVIEWER_ENABLED 后重试）"
        )
    svc = service.ProductService(session)
    run = await svc.run_reviewer(user.tenant_id, product_id, channel=channel)
    counts = {"support": 0, "question": 0, "supplement": 0}
    for note in run.notes:
        counts[note.stance] = counts.get(note.stance, 0) + 1
    await record_audit(
        session,
        event="product_reviewer_triggered",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "product_review_id": product_id,
            "run_id": run.run_id,
            "model": run.model,
            "prompt_version": run.prompt_version,
            "notes_count": len(run.notes),
            **counts,
        },
    )
    return ApiResponse(
        data=ProductReviewerRunRead(
            run_id=run.run_id,
            model=run.model,
            prompt_version=run.prompt_version,
            notes=[
                ProductReviewerNoteRead.model_validate(note) for note in run.notes
            ],
        ),
        trace_id=_trace(request),
    )


@router.post(
    "/{product_id}/reviewer-notes/{note_id}/acknowledge",
    response_model=ApiResponse[ProductReviewerNoteRead],
)
async def acknowledge_product_reviewer_note(
    request: Request,
    session: SessionDep,
    user: ReviewWriteUser,
    product_id: str,
    note_id: str,
    payload: ProductReviewerNoteAckRequest | None = None,
) -> ApiResponse[ProductReviewerNoteRead]:
    """把一条复核意见标记为「已处理」：只留痕，不改变主结论。"""
    reason = (payload.reason if payload else "").strip()
    note = await service.ProductService(session).acknowledge_note(
        user.tenant_id,
        product_id,
        note_id,
        actor_email=user.email,
        reason=reason,
    )
    detail: dict = {
        "product_review_id": product_id,
        "note_id": note.id,
        "run_id": note.run_id,
    }
    if reason:
        detail["reason"] = reason
    await record_audit(
        session,
        event="product_reviewer_note_acknowledged",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail=detail,
    )
    return ApiResponse(
        data=ProductReviewerNoteRead.model_validate(note), trace_id=_trace(request)
    )


@router.post(
    "/{product_id}/reviewer-notes/acknowledge-batch",
    response_model=ApiResponse[list[ProductReviewerNoteRead]],
)
async def acknowledge_product_reviewer_notes(
    request: Request,
    session: SessionDep,
    user: ReviewWriteUser,
    product_id: str,
    payload: ProductReviewerNoteAckBatchRequest,
) -> ApiResponse[list[ProductReviewerNoteRead]]:
    """批量标记复核意见为「已处理」：整批校验后一次提交，只留痕不改结论。"""
    reason = (payload.reason or "").strip()
    try:
        notes = await service.ProductService(session).acknowledge_notes(
            user.tenant_id,
            product_id,
            payload.note_ids,
            actor_email=user.email,
            reason=reason,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    detail: dict = {
        "product_review_id": product_id,
        "note_ids": [note.id for note in notes],
        "run_ids": sorted({note.run_id for note in notes}),
        "count": len(notes),
    }
    if reason:
        detail["reason"] = reason
    await record_audit(
        session,
        event="product_reviewer_notes_acknowledged",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail=detail,
    )
    return ApiResponse(
        data=[ProductReviewerNoteRead.model_validate(note) for note in notes],
        trace_id=_trace(request),
    )


@router.post(
    "/{product_id}/reviewer-notes/ignore-batch",
    response_model=ApiResponse[list[ProductReviewerNoteRead]],
)
async def ignore_product_reviewer_notes(
    request: Request,
    session: SessionDep,
    user: ReviewWriteUser,
    product_id: str,
    payload: ProductReviewerNoteIgnoreBatchRequest,
) -> ApiResponse[list[ProductReviewerNoteRead]]:
    """批量标记复核意见为「忽略」：整批校验后一次提交，只留痕不改结论。"""
    reason = (payload.reason or "").strip()
    try:
        notes = await service.ProductService(session).ignore_notes(
            user.tenant_id,
            product_id,
            payload.note_ids,
            actor_email=user.email,
            reason=reason,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    detail: dict = {
        "product_review_id": product_id,
        "note_ids": [note.id for note in notes],
        "run_ids": sorted({note.run_id for note in notes}),
        "count": len(notes),
    }
    if reason:
        detail["reason"] = reason
    await record_audit(
        session,
        event="product_reviewer_notes_ignored",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail=detail,
    )
    return ApiResponse(
        data=[ProductReviewerNoteRead.model_validate(note) for note in notes],
        trace_id=_trace(request),
    )


@router.post(
    "/{product_id}/reviewer-notes/unignore-batch",
    response_model=ApiResponse[list[ProductReviewerNoteRead]],
)
async def unignore_product_reviewer_notes(
    request: Request,
    session: SessionDep,
    user: ReviewWriteUser,
    product_id: str,
    payload: ProductReviewerNoteUnignoreBatchRequest,
) -> ApiResponse[list[ProductReviewerNoteRead]]:
    """撤销复核意见的「忽略」标记：整批校验后一次提交，未忽略的幂等跳过。"""
    try:
        notes = await service.ProductService(session).unignore_notes(
            user.tenant_id,
            product_id,
            payload.note_ids,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    await record_audit(
        session,
        event="product_reviewer_notes_unignored",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "product_review_id": product_id,
            "note_ids": [note.id for note in notes],
            "run_ids": sorted({note.run_id for note in notes}),
            "count": len(notes),
        },
    )
    return ApiResponse(
        data=[ProductReviewerNoteRead.model_validate(note) for note in notes],
        trace_id=_trace(request),
    )


@router.post(
    "/{product_id}/reviewer-notes/unacknowledge-batch",
    response_model=ApiResponse[list[ProductReviewerNoteRead]],
)
async def unacknowledge_product_reviewer_notes(
    request: Request,
    session: SessionDep,
    user: ReviewWriteUser,
    product_id: str,
    payload: ProductReviewerNoteUnacknowledgeBatchRequest,
) -> ApiResponse[list[ProductReviewerNoteRead]]:
    """撤销复核意见的「已处理」标记：整批校验后一次提交，未处理的幂等跳过。"""
    try:
        notes = await service.ProductService(session).unacknowledge_notes(
            user.tenant_id,
            product_id,
            payload.note_ids,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    await record_audit(
        session,
        event="product_reviewer_notes_unacknowledged",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "product_review_id": product_id,
            "note_ids": [note.id for note in notes],
            "run_ids": sorted({note.run_id for note in notes}),
            "count": len(notes),
        },
    )
    return ApiResponse(
        data=[ProductReviewerNoteRead.model_validate(note) for note in notes],
        trace_id=_trace(request),
    )


@router.post("/{product_id}/retry", response_model=ApiResponse[ProductReviewRead])
async def retry_product_review(
    request: Request,
    session: SessionDep,
    user: ReviewWriteUser,
    product_id: str,
) -> ApiResponse[ProductReviewRead]:
    """重试失败的产品审查：原文档可复用则重建审查，否则重新抓取取证。"""
    svc = service.ProductService(session)
    await svc.retry(
        user.tenant_id, product_id, created_by=user.email, created_by_id=user.id
    )
    detail = await svc.get(user.tenant_id, product_id)
    product = detail.product
    await record_audit(
        session,
        event="product_review_retried",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "product_review_id": product.id,
            "status": product.status,
            "review_id": product.review_id,
        },
    )
    return ApiResponse(data=_detail_read(detail), trace_id=_trace(request))


@router.get("/{product_id}/report")
async def export_product_report(
    request: Request,
    session: SessionDep,
    user: ReviewReadUser,
    product_id: str,
    format: Annotated[str, Query(pattern="^(md|docx|pdf)$")] = "md",
) -> Response:
    """导出产品审查报告：Markdown、Word 或 PDF，并写审计。"""
    svc = service.ProductService(session)
    detail = await svc.get(user.tenant_id, product_id)
    product = detail.product
    if product.status == "failed":
        raise InvalidPayloadError("该产品审查失败，请先重试后再导出报告")
    if product.status != "completed":
        raise InvalidPayloadError("内容审查尚未完成，请稍后再导出报告")

    settings_service = SettingsService(session)
    if format == "docx":
        branding = await settings_service.branding(user.tenant_id)
        _, layout = await settings_service.report_word_layout(user.tenant_id)
        content = service.report_docx(detail, branding=branding, layout=layout)
        media_type = (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        suffix = "docx"
    elif format == "pdf":
        branding = await settings_service.branding(user.tenant_id)
        content = service.report_pdf(detail, branding=branding)
        media_type = "application/pdf"
        suffix = "pdf"
    else:
        content = service.report_markdown(detail).encode("utf-8")
        media_type = "text/markdown; charset=utf-8"
        suffix = "md"

    await record_audit(
        session,
        event="product_review_exported",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "product_review_id": product.id,
            "format": format,
            "verdict": product.verdict,
            "reviewer_status": product.reviewer_status,
        },
    )
    filename = f"{product.title[:40]}-产品合规审查报告.{suffix}"
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"
        },
    )