from datetime import datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Query, Request, Response, status

from idca.api.deps import (
    ReviewDecideUser,
    ReviewReadUser,
    ReviewWriteUser,
    SessionDep,
    audit_context,
)
from idca.api.presenters import findings_read as _findings_read
from idca.api.presenters import review_read as _review_read
from idca.api.schemas import (
    ApiResponse,
    ArchiveDeliveryPage,
    ArchiveDeliveryRead,
    BatchDecisionRequest,
    BatchReviewCreate,
    BatchReviewItem,
    BatchReviewResult,
    BatchReviewSkip,
    FindingDecisionPage,
    FindingDecisionRead,
    FindingDecisionRestoreBatch,
    FindingRead,
    ReviewCreate,
    ReviewPage,
    ReviewRead,
    ReviewStatsRead,
    ReviewSummary,
)
from idca.domains.reviews.report import TEMPLATES, build_docx, build_markdown, build_pdf
from idca.domains.reviews.service import ReviewService
from idca.domains.settings.service import SettingsService
from idca.platform.audit import record_audit
from idca.platform.errors import AppError, InvalidPayloadError

router = APIRouter(prefix="/reviews", tags=["reviews"])


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ApiResponse[ReviewRead])
async def create_review(
    request: Request,
    session: SessionDep,
    user: ReviewWriteUser,
    payload: ReviewCreate,
) -> ApiResponse[ReviewRead]:
    review = await ReviewService(session).create(
        tenant_id=user.tenant_id,
        document_id=payload.document_id,
        created_by=user.id,
    )
    response_data = _review_read(review)
    await record_audit(
        session,
        event="review_created",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "review_id": review.id,
            "document_id": review.document_id,
            "document_filename": review.document_filename,
            "rule_set_version": review.rule_set_version,
        },
    )
    return ApiResponse(data=response_data, trace_id=_trace(request))


@router.get("", response_model=ApiResponse[ReviewPage])
async def list_reviews(
    request: Request,
    session: SessionDep,
    user: ReviewReadUser,
    document_id: str | None = None,
    status: Annotated[
        str | None, Query(pattern="^(pending|running|completed|failed)$")
    ] = None,
    keyword: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[ReviewPage]:
    items, total = await ReviewService(session).list_review_summaries(
        user.tenant_id,
        limit=limit,
        offset=offset,
        document_id=document_id,
        status=status,
        keyword=keyword,
    )
    return ApiResponse(
        data=ReviewPage(
            items=[ReviewSummary.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=_trace(request),
    )


@router.get("/stats", response_model=ApiResponse[ReviewStatsRead])
async def review_stats(
    request: Request, session: SessionDep, user: ReviewReadUser
) -> ApiResponse[ReviewStatsRead]:
    data = await ReviewService(session).stats(user.tenant_id)
    return ApiResponse(data=ReviewStatsRead(**data), trace_id=_trace(request))


@router.get("/archive-deliveries", response_model=ApiResponse[ArchiveDeliveryPage])
async def list_archive_deliveries(
    request: Request,
    session: SessionDep,
    user: ReviewReadUser,
    status: str | None = Query(default=None, pattern="^(success|failed)$"),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[ArchiveDeliveryPage]:
    items, total = await ReviewService(session).list_archive_deliveries(
        user.tenant_id, limit=limit, offset=offset, status=status
    )
    return ApiResponse(
        data=ArchiveDeliveryPage(
            items=[ArchiveDeliveryRead.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=_trace(request),
    )


@router.post("/batch", response_model=ApiResponse[BatchReviewResult])
async def create_reviews_batch(
    request: Request,
    session: SessionDep,
    user: ReviewWriteUser,
    payload: BatchReviewCreate,
) -> ApiResponse[BatchReviewResult]:
    created, skipped = await ReviewService(session).create_batch(
        tenant_id=user.tenant_id,
        document_ids=payload.document_ids,
        created_by=user.id,
    )
    data = BatchReviewResult(
        created=[BatchReviewItem(**item) for item in created],
        skipped=[BatchReviewSkip(**item) for item in skipped],
    )
    await record_audit(
        session,
        event="reviews_batch_created",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "count": len(created),
            "skipped": len(skipped),
            "review_ids": [item["id"] for item in created],
        },
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post("/{review_id}/retry", response_model=ApiResponse[ReviewRead])
async def retry_review(
    request: Request,
    session: SessionDep,
    user: ReviewWriteUser,
    review_id: str,
) -> ApiResponse[ReviewRead]:
    review = await ReviewService(session).retry(user.tenant_id, review_id)
    response_data = _review_read(review)
    await record_audit(
        session,
        event="review_retried",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "review_id": review.id,
            "attempts": review.job.attempts if review.job else 0,
        },
    )
    return ApiResponse(data=response_data, trace_id=_trace(request))


@router.post("/{review_id}/decisions", response_model=ApiResponse[ReviewRead])
async def decide_findings(
    request: Request,
    session: SessionDep,
    user: ReviewDecideUser,
    review_id: str,
    payload: BatchDecisionRequest,
) -> ApiResponse[ReviewRead]:
    review = await ReviewService(session).decide_many(
        tenant_id=user.tenant_id,
        review_id=review_id,
        finding_ids=payload.finding_ids,
        decision=payload.decision,
        note=payload.note,
        user_id=user.id,
        user_email=user.email,
    )
    response_data = _review_read(review)
    await record_audit(
        session,
        event="findings_decided_batch",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "review_id": review.id,
            "decision": payload.decision,
            "count": len(payload.finding_ids),
            "finding_ids": payload.finding_ids,
        },
    )
    return ApiResponse(data=response_data, trace_id=_trace(request))


@router.get("/{review_id}", response_model=ApiResponse[ReviewRead])
async def get_review(
    request: Request, session: SessionDep, user: ReviewReadUser, review_id: str
) -> ApiResponse[ReviewRead]:
    review = await ReviewService(session).get(user.tenant_id, review_id)
    # 结论就绪后的详情读取留痕；运行中的轮询不写，避免审计流水被淹没
    if review.status in {"completed", "failed"}:
        await record_audit(
            session,
            event="review_viewed",
            context=audit_context(request),
            tenant_id=user.tenant_id,
            actor_id=user.id,
            actor_email=user.email,
            detail={
                "review_id": review.id,
                "status": review.status,
                "findings_count": review.findings_count,
                "document_id": review.document_id,
            },
        )
    return ApiResponse(data=_review_read(review), trace_id=_trace(request))


@router.get("/{review_id}/findings", response_model=ApiResponse[list[FindingRead]])
async def list_findings(
    request: Request, session: SessionDep, user: ReviewReadUser, review_id: str
) -> ApiResponse[list[FindingRead]]:
    review = await ReviewService(session).get(user.tenant_id, review_id)
    return ApiResponse(data=_findings_read(review), trace_id=_trace(request))


@router.get("/{review_id}/decisions", response_model=ApiResponse[FindingDecisionPage])
async def list_review_decisions(
    request: Request,
    session: SessionDep,
    user: ReviewReadUser,
    review_id: str,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    decision: Annotated[str | None, Query(pattern="^(accepted|rejected)$")] = None,
    actor: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> ApiResponse[FindingDecisionPage]:
    """复核历史：每次采纳/驳回一行，时间倒序，用于追溯谁在什么时候改了什么。"""
    if since and until and since > until:
        raise InvalidPayloadError("开始时间不能晚于结束时间")
    items, total = await ReviewService(session).list_decisions(
        user.tenant_id,
        review_id,
        limit=limit,
        offset=offset,
        decision=decision,
        actor=(actor or "").strip()[:255] or None,
        since=since,
        until=until,
    )
    return ApiResponse(
        data=FindingDecisionPage(
            items=[FindingDecisionRead.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=_trace(request),
    )


@router.post(
    "/{review_id}/decisions/{decision_id}/restore",
    response_model=ApiResponse[ReviewRead],
)
async def restore_review_decision(
    request: Request,
    session: SessionDep,
    user: ReviewDecideUser,
    review_id: str,
    decision_id: str,
) -> ApiResponse[ReviewRead]:
    """恢复到某条历史结论：按原结论重写风险项状态，并追加一行恢复记录。"""
    review = await ReviewService(session).restore_decision(
        user.tenant_id, review_id, decision_id, user.id, user.email
    )
    response_data = _review_read(review)
    await record_audit(
        session,
        event="finding_decision_restored",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "review_id": review.id,
            "decision_id": decision_id,
        },
    )
    return ApiResponse(data=response_data, trace_id=_trace(request))


@router.post(
    "/{review_id}/decisions/restore-batch",
    response_model=ApiResponse[ReviewRead],
)
async def restore_review_decisions_batch(
    request: Request,
    session: SessionDep,
    user: ReviewDecideUser,
    review_id: str,
    payload: FindingDecisionRestoreBatch,
) -> ApiResponse[ReviewRead]:
    """批量恢复历史结论：整批校验后逐条重写风险项并各追加一行恢复记录。

    任一记录不存在（含跨审查）→ 404；任一目标风险项已被重跑重建 → 400 且不落
    任何更改；重复 id 自动去重；同一风险项的多个历史按传入顺序依次应用。
    """
    ids = list(dict.fromkeys(payload.decision_ids))
    review = await ReviewService(session).restore_decisions_batch(
        user.tenant_id, review_id, ids, user.id, user.email
    )
    response_data = _review_read(review)
    await record_audit(
        session,
        event="finding_decisions_restored_batch",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"review_id": review.id, "count": len(ids)},
    )
    return ApiResponse(data=response_data, trace_id=_trace(request))


@router.get("/{review_id}/report")
async def download_report(
    request: Request,
    session: SessionDep,
    user: ReviewReadUser,
    review_id: str,
    format: str = "md",
    template: str | None = None,
) -> Response:
    review = await ReviewService(session).get(user.tenant_id, review_id)
    stem = Path(review.document_filename or "report").stem
    settings_service = SettingsService(session)
    # 未指定模板时用租户默认模板，抬头与保密声明同样取租户生效值
    template = template or await settings_service.default_template(user.tenant_id)
    if template not in TEMPLATES:
        raise AppError(f"不支持的报告模板：{template}，可选 standard / executive / audit")
    branding = await settings_service.branding(user.tenant_id, template)

    # Word 版式只作用于 DOCX；md / pdf 不受影响
    word_layout_key = ""
    if format == "md":
        content = build_markdown(review, template=template, branding=branding).encode("utf-8")
        media_type = "text/markdown; charset=utf-8"
        suffix = "md"
    elif format == "docx":
        _, word_layout_key = await settings_service.report_word_layout(user.tenant_id)
        content = build_docx(
            review, template=template, branding=branding, layout=word_layout_key
        )
        media_type = (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        suffix = "docx"
    elif format == "pdf":
        content = build_pdf(review, template=template, branding=branding)
        media_type = "application/pdf"
        suffix = "pdf"
    else:
        raise AppError("不支持的报告格式，可选 md、docx 或 pdf")

    detail = {"review_id": review.id, "format": format, "template": template}
    if word_layout_key:
        # 记录本次导出实际使用的 Word 版式，便于追溯
        detail["word_layout"] = word_layout_key
    await record_audit(
        session,
        event="report_exported",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail=detail,
    )

    filename = quote(f"{stem}-{TEMPLATES[template]}.{suffix}")
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )
