from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Query, Request, Response, status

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
from idca.llm import build_semantic_channel
from idca.platform.errors import AppError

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
    review = await ReviewService(session, semantic=build_semantic_channel()).create(
        tenant_id=user.tenant_id,
        document_id=payload.document_id,
        created_by=user.id,
    )
    return ApiResponse(data=ReviewRead.model_validate(review), trace_id=_trace(request))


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
    return ApiResponse(data=ReviewRead.model_validate(review), trace_id=_trace(request))


@router.get("/{review_id}/findings", response_model=ApiResponse[list[FindingRead]])
async def list_findings(
    request: Request, session: SessionDep, user: ReviewReadUser, review_id: str
) -> ApiResponse[list[FindingRead]]:
    review = await ReviewService(session).get(user.tenant_id, review_id)
    return ApiResponse(
        data=[FindingRead.model_validate(finding) for finding in review.findings],
        trace_id=_trace(request),
    )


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
