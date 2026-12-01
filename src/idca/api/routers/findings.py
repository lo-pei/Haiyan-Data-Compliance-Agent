from fastapi import APIRouter, Request

from idca.api.deps import ReviewDecideUser, SessionDep
from idca.api.schemas import ApiResponse, FindingDecisionRequest, FindingRead
from idca.domains.reviews.service import ReviewService

router = APIRouter(prefix="/findings", tags=["findings"])


@router.post("/{finding_id}/decisions", response_model=ApiResponse[FindingRead])
async def decide_finding(
    request: Request,
    session: SessionDep,
    user: ReviewDecideUser,
    finding_id: str,
    payload: FindingDecisionRequest,
) -> ApiResponse[FindingRead]:
    finding = await ReviewService(session).decide(
        tenant_id=user.tenant_id,
        finding_id=finding_id,
        decision=payload.decision,
        note=payload.note,
        user_id=user.id,
    )
    return ApiResponse(
        data=FindingRead.model_validate(finding),
        trace_id=getattr(request.state, "trace_id", ""),
    )
