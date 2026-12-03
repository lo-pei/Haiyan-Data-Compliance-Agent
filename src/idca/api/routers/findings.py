from fastapi import APIRouter, Request

from idca.api.deps import ReviewDecideUser, SessionDep, audit_context
from idca.api.schemas import ApiResponse, FindingDecisionRequest, FindingRead
from idca.domains.reviews.service import ReviewService
from idca.platform.audit import record_audit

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
        user_email=user.email,
    )
    response_data = FindingRead.model_validate(finding)
    await record_audit(
        session,
        event="finding_decided",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "finding_id": finding.id,
            "review_id": finding.review_id,
            "rule_id": finding.rule_id,
            "decision": finding.status,
        },
    )
    return ApiResponse(data=response_data, trace_id=getattr(request.state, "trace_id", ""))
