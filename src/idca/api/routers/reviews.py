from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from idca.api.deps import ReviewReadUser, ReviewWriteUser, SessionDep
from idca.api.schemas import ApiResponse, FindingRead, ReviewCreate, ReviewRead
from idca.domains.reviews.service import ReviewService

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
    return ApiResponse(data=ReviewRead.model_validate(review), trace_id=_trace(request))


@router.get("", response_model=ApiResponse[list[ReviewRead]])
async def list_reviews(
    request: Request,
    session: SessionDep,
    user: ReviewReadUser,
    document_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[list[ReviewRead]]:
    reviews = await ReviewService(session).list_reviews(
        user.tenant_id, limit=limit, offset=offset, document_id=document_id
    )
    return ApiResponse(
        data=[ReviewRead.model_validate(review) for review in reviews],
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
