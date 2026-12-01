from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Query, Request, Response, status

from idca.api.deps import ReviewReadUser, ReviewWriteUser, SessionDep
from idca.api.schemas import (
    ApiResponse,
    FindingRead,
    ReviewCreate,
    ReviewPage,
    ReviewRead,
    ReviewSummary,
)
from idca.domains.reviews.report import build_docx, build_markdown
from idca.domains.reviews.service import ReviewService
from idca.knowledge.profile import is_coverage_gap
from idca.llm import build_semantic_channel
from idca.platform.db import get_session_factory
from idca.platform.errors import AppError
from idca.platform.models import Review

router = APIRouter(prefix="/reviews", tags=["reviews"])


async def run_review_job(tenant_id: str, review_id: str) -> None:
    """后台审查任务：独立会话执行，失败时把原因写回审查记录。"""
    try:
        async with get_session_factory()() as session:
            await ReviewService(session, semantic=build_semantic_channel()).execute(
                tenant_id, review_id
            )
    except Exception as exc:  # noqa: BLE001 任何失败都必须落到记录上，不能静默丢任务
        async with get_session_factory()() as session:
            review = await session.get(Review, review_id)
            if review is None:
                return
            review.status = "failed"
            review.error = str(exc)[:500]
            await session.commit()


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


def _findings_read(review: Review) -> list[FindingRead]:
    """逐条标注是否为覆盖缺口，前端与报告共用后端口径。"""
    profile = review.document_profile or {}
    items: list[FindingRead] = []
    for finding in review.findings:
        item = FindingRead.model_validate(finding)
        item.is_gap = is_coverage_gap(finding.category, profile)
        items.append(item)
    return items


def _review_read(review: Review) -> ReviewRead:
    findings = _findings_read(review)
    data = ReviewRead.model_validate(review)
    data.findings = findings
    data.gap_count = sum(1 for item in findings if item.is_gap)
    return data


@router.post("", status_code=status.HTTP_201_CREATED, response_model=ApiResponse[ReviewRead])
async def create_review(
    request: Request,
    background: BackgroundTasks,
    session: SessionDep,
    user: ReviewWriteUser,
    payload: ReviewCreate,
) -> ApiResponse[ReviewRead]:
    review = await ReviewService(session).create(
        tenant_id=user.tenant_id,
        document_id=payload.document_id,
        created_by=user.id,
    )
    background.add_task(run_review_job, user.tenant_id, review.id)
    return ApiResponse(data=_review_read(review), trace_id=_trace(request))


@router.get("", response_model=ApiResponse[ReviewPage])
async def list_reviews(
    request: Request,
    session: SessionDep,
    user: ReviewReadUser,
    document_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[ReviewPage]:
    items, total = await ReviewService(session).list_review_summaries(
        user.tenant_id, limit=limit, offset=offset, document_id=document_id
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


@router.get("/{review_id}", response_model=ApiResponse[ReviewRead])
async def get_review(
    request: Request, session: SessionDep, user: ReviewReadUser, review_id: str
) -> ApiResponse[ReviewRead]:
    review = await ReviewService(session).get(user.tenant_id, review_id)
    return ApiResponse(data=_review_read(review), trace_id=_trace(request))


@router.get("/{review_id}/findings", response_model=ApiResponse[list[FindingRead]])
async def list_findings(
    request: Request, session: SessionDep, user: ReviewReadUser, review_id: str
) -> ApiResponse[list[FindingRead]]:
    review = await ReviewService(session).get(user.tenant_id, review_id)
    return ApiResponse(data=_findings_read(review), trace_id=_trace(request))


@router.get("/{review_id}/report")
async def download_report(
    request: Request,
    session: SessionDep,
    user: ReviewReadUser,
    review_id: str,
    format: str = "md",
) -> Response:
    review = await ReviewService(session).get(user.tenant_id, review_id)
    stem = Path(review.document_filename or "report").stem

    if format == "md":
        content = build_markdown(review).encode("utf-8")
        media_type = "text/markdown; charset=utf-8"
        suffix = "md"
    elif format == "docx":
        content = build_docx(review)
        media_type = (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        suffix = "docx"
    else:
        raise AppError("不支持的报告格式，可选 md 或 docx")

    filename = quote(f"{stem}-合规审查报告.{suffix}")
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )
