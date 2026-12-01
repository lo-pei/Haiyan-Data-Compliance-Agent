from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request

from idca.api.deps import AuditReadUser, SessionDep
from idca.api.schemas import ApiResponse, AuditLogPage, AuditLogRead
from idca.platform.audit import list_audit_logs

router = APIRouter(prefix="/audit-logs", tags=["audit"])


@router.get("", response_model=ApiResponse[AuditLogPage])
async def list_audit_logs_endpoint(
    request: Request,
    session: SessionDep,
    user: AuditReadUser,
    event: str | None = None,
    actor_email: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[AuditLogPage]:
    items, total = await list_audit_logs(
        session,
        user.tenant_id,
        event=event,
        actor_email=actor_email,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(
        data=AuditLogPage(
            items=[AuditLogRead.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )
