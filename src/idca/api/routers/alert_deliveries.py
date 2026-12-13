"""通知投递记录查询与手动重投。"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request

from idca.api.deps import SessionDep, WorkflowReadUser, WorkflowWriteUser, audit_context
from idca.api.schemas import (
    AlertDeliveryChannelStat,
    AlertDeliveryDailyPoint,
    AlertDeliveryDetail,
    AlertDeliveryEventStat,
    AlertDeliveryPage,
    AlertDeliveryRead,
    AlertDeliveryReasonStat,
    AlertDeliveryRetryBatchRead,
    AlertDeliveryRetryBatchRequest,
    AlertDeliveryStatsRead,
    ApiResponse,
)
from idca.platform import alert_delivery as service
from idca.platform.audit import record_audit
from idca.platform.errors import InvalidPayloadError, NotFoundError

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
    reason: str | None = None,
    channel: Annotated[str | None, Query(pattern="^(webhook|email)$")] = None,
    related_id: Annotated[str | None, Query(max_length=64)] = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[AlertDeliveryPage]:
    since = _as_utc(since)
    until = _as_utc(until)
    if since and until and since > until:
        raise InvalidPayloadError("开始时间不能晚于结束时间")
    if reason and reason not in service.FAILURE_REASONS:
        raise InvalidPayloadError("失败原因不在可选范围")
    items, total = await service.list_records(
        session,
        user.tenant_id,
        status=status,
        event=event or None,
        reason=reason or None,
        channel=channel or None,
        related_id=(related_id or "").strip() or None,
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


@router.get("/stats", response_model=ApiResponse[AlertDeliveryStatsRead])
async def delivery_stats(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    days: Annotated[int, Query(ge=1, le=30)] = service.STATS_DEFAULT_DAYS,
    since: datetime | None = None,
    until: datetime | None = None,
) -> ApiResponse[AlertDeliveryStatsRead]:
    """投递成功率与失败事件：默认近 N 天，也支持显式起止（最长 90 天）。"""
    try:
        data = await service.delivery_stats(
            session,
            user.tenant_id,
            days=days,
            since=_as_utc(since),
            until=_as_utc(until),
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    return ApiResponse(
        data=AlertDeliveryStatsRead(
            window_days=data["window_days"],
            since=data["since"],
            until=data["until"],
            total=data["total"],
            sent=data["sent"],
            failed=data["failed"],
            success_rate=data["success_rate"],
            by_event=[AlertDeliveryEventStat(**item) for item in data["by_event"]],
            by_channel=[
                AlertDeliveryChannelStat(**item) for item in data["by_channel"]
            ],
            daily=[AlertDeliveryDailyPoint(**item) for item in data["daily"]],
            by_reason=[AlertDeliveryReasonStat(**item) for item in data["by_reason"]],
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/retry-batch", response_model=ApiResponse[AlertDeliveryRetryBatchRead]
)
async def retry_deliveries_batch(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    payload: AlertDeliveryRetryBatchRequest,
) -> ApiResponse[AlertDeliveryRetryBatchRead]:
    """批量重投失败记录：先整体校验再发送，任一条不合规则整批不发。"""
    ids = list(dict.fromkeys(payload.ids))
    items = []
    for delivery_id in ids:
        item = await service.get_record(session, user.tenant_id, delivery_id)
        if item is None:
            raise NotFoundError(f"投递记录不存在：{delivery_id}")
        if item.status != "failed":
            raise InvalidPayloadError("只有失败的投递可以重投")
        items.append(item)

    result = await service.retry_many(session, items)
    await record_audit(
        session,
        event="alert_deliveries_retried",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "delivery_ids": ids,
            "attempted": result["attempted"],
            "succeeded": result["succeeded"],
            "failed": result["failed"],
        },
    )
    return ApiResponse(
        data=AlertDeliveryRetryBatchRead(**result),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/{delivery_id}", response_model=ApiResponse[AlertDeliveryDetail])
async def get_delivery(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    delivery_id: str,
) -> ApiResponse[AlertDeliveryDetail]:
    """投递详情：附带原始载荷与签名，便于排查失败原因或核对推送内容。"""
    item = await service.get_record(session, user.tenant_id, delivery_id)
    if item is None:
        raise NotFoundError("投递记录不存在")
    # ORM 上的 payload 是原始 JSON 字符串，不能直接交给同名字段，先解析再组装
    detail = AlertDeliveryDetail(
        **AlertDeliveryRead.model_validate(item).model_dump(),
        payload=service.payload_dict(item),
    )
    return ApiResponse(
        data=detail,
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
    item = await service.get_record(session, user.tenant_id, delivery_id)
    if item is None:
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
