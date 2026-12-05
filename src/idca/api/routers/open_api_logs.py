"""开放接口请求级审计流水查询。"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request

from idca.api.deps import AuditReadUser, SessionDep, audit_context
from idca.api.schemas import (
    ApiResponse,
    OpenApiRequestLogPage,
    OpenApiRequestLogRead,
)
from idca.domains.open_api.request_log import list_requests
from idca.platform.audit import record_audit

router = APIRouter(prefix="/open-api-request-logs", tags=["audit"])


@router.get("", response_model=ApiResponse[OpenApiRequestLogPage])
async def list_open_api_request_logs(
    request: Request,
    session: SessionDep,
    user: AuditReadUser,
    api_key_id: str | None = None,
    status_code: int | None = Query(default=None, ge=100, le=599),
    since: datetime | None = None,
    until: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[OpenApiRequestLogPage]:
    """按租户查询请求流水，支持按 Key、状态码与时间范围过滤，时间倒序。"""
    items, total = await list_requests(
        session,
        user.tenant_id,
        key_id=api_key_id,
        status_code=status_code,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    data = OpenApiRequestLogPage(
        items=[OpenApiRequestLogRead.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )
    # 请求级审计同属敏感数据：谁在什么时候按什么条件查过，必须留痕
    await record_audit(
        session,
        event="open_api_request_logs_read",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "api_key_id": api_key_id or "",
            "status_code": status_code if status_code is not None else "",
            "since": since.isoformat() if since else "",
            "until": until.isoformat() if until else "",
            "limit": limit,
            "offset": offset,
            "total": total,
        },
    )
    return ApiResponse(data=data, trace_id=getattr(request.state, "trace_id", ""))