"""通知投递记录查询与手动重投。"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request

from idca.api.deps import SessionDep, WorkflowReadUser, WorkflowWriteUser, audit_context
from idca.api.schemas import AlertDeliveryPage, AlertDeliveryRead, ApiResponse
from idca.platform import alert_delivery as service
from idca.platform.audit import record_audit
from idca.platform.errors import InvalidPayloadError, NotFoundError
from idca.platform.models import AlertDelivery

router = APIRouter(prefix="/alert-deliveries", tags=["alert-deliveries"])


def _as_utc(value: datetime | None) -> datetime | None:
    """不带时区的时间按 UTC 处理，与记录里的 `created_at` 可直接比较。"""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


@router.get("", response_model=ApiResponse[AlertDeliveryPage])
async def list_deliveries(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    status: Annotated[str | None, Query(pattern="^(sent|failed)$")] = None,
    event: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[AlertDeliveryPage]:
    since = _as_utc(since)
    until = _as_utc(until)
    if since and until and since > until:
        raise InvalidPayloadError("开始时间不能晚于结束时间")
    items, total = await service.list_records(
        session,
        user.tenant_id,
        status=status,
        event=event or None,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(
        data=AlertDeliveryPage(
            items=[AlertDeliveryRead.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/{delivery_id}/retry", response_model=ApiResponse[AlertDeliveryRead]
)
async def retry_delivery(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    delivery_id: str,
) -> ApiResponse[AlertDeliveryRead]:
    """手动重投一条失败记录；已成功的记录拒绝重投。"""
    item = await session.get(AlertDelivery, delivery_id)
    if item is None or item.tenant_id != user.tenant_id:
        raise NotFoundError("投递记录不存在")
    if item.status != "failed":
        raise InvalidPayloadError("只有失败的投递可以重投")

    updated = await service.retry_one(session, item)
    await record_audit(
        session,
        event="alert_delivery_retried",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "delivery_id": updated.id,
            "event": updated.event,
            "delivered": updated.status == "sent",
            "attempts": updated.attempts,
        },
    )
    return ApiResponse(
        data=AlertDeliveryRead.model_validate(updated),
        trace_id=getattr(request.state, "trace_id", ""),
    )
