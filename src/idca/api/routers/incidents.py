from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Query, Request, Response

from idca.api.deps import SessionDep, WorkflowReadUser, WorkflowWriteUser, audit_context
from idca.api.schemas import (
    ApiResponse,
    IncidentCreate,
    IncidentNotifyChannelRead,
    IncidentNotifyRead,
    IncidentPage,
    IncidentRead,
    IncidentStatsRead,
    IncidentUpdate,
)
from idca.domains.compliance import incident_alerts
from idca.domains.compliance import incidents as service
from idca.platform.audit import record_audit
from idca.platform.errors import InvalidPayloadError, NotFoundError
from idca.platform.models import DataIncident

router = APIRouter(prefix="/incidents", tags=["incidents"])


def _read(item: DataIncident) -> IncidentRead:
    payload = IncidentRead.model_validate(item)
    payload.sla = service.sla_state(item)
    return payload


@router.post("", response_model=ApiResponse[IncidentRead], status_code=201)
async def create_incident(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    payload: IncidentCreate,
) -> ApiResponse[IncidentRead]:
    """登记事件：自动判定通知义务并开始 72 小时计时。"""
    item = await service.create_incident(
        session,
        tenant_id=user.tenant_id,
        created_by=user.email,
        title=payload.title,
        discovered_at=payload.discovered_at,
        occurred_at=payload.occurred_at,
        categories=payload.categories,
        affected_count=payload.affected_count,
        severity=payload.severity,
        description=payload.description,
        measures=payload.measures,
    )
    await record_audit(
        session,
        event="incident_created",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "incident_id": item.id,
            "severity": item.severity,
            "affected_count": item.affected_count,
            "notify_regulator": item.notify_regulator,
            "notify_individuals": item.notify_individuals,
        },
    )
    return ApiResponse(
        data=_read(item), trace_id=getattr(request.state, "trace_id", "")
    )


@router.get("", response_model=ApiResponse[IncidentPage])
async def list_incidents(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    status: str | None = None,
    category: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[IncidentPage]:
    items, total = await service.list_incidents(
        session,
        user.tenant_id,
        status=status,
        category=category,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(
        data=IncidentPage(
            items=[_read(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/stats", response_model=ApiResponse[IncidentStatsRead])
async def incident_stats(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
) -> ApiResponse[IncidentStatsRead]:
    """事件看板：状态/严重度计数、待上报逾期与近 N 天（1~90，默认 7）登记趋势。

    须声明在 `/{incident_id}` 之前，避免被路径参数吞掉。
    """
    data = await service.stats(session, user.tenant_id, days=days)
    return ApiResponse(
        data=IncidentStatsRead(**data),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/{incident_id}", response_model=ApiResponse[IncidentRead])
async def get_incident(
    request: Request, session: SessionDep, user: WorkflowReadUser, incident_id: str
) -> ApiResponse[IncidentRead]:
    item = await service.get_incident(session, user.tenant_id, incident_id)
    if item is None:
        raise NotFoundError("事件不存在")
    return ApiResponse(data=_read(item), trace_id=getattr(request.state, "trace_id", ""))


@router.patch("/{incident_id}", response_model=ApiResponse[IncidentRead])
async def update_incident(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    incident_id: str,
    payload: IncidentUpdate,
) -> ApiResponse[IncidentRead]:
    """更新处置进展；标记已通知即记录首次通知时间。"""
    item = await service.get_incident(session, user.tenant_id, incident_id)
    if item is None:
        raise NotFoundError("事件不存在")
    item = await service.update_incident(
        session,
        item,
        status=payload.status,
        measures=payload.measures,
        description=payload.description,
        notified_regulator=payload.notified_regulator,
        notified_individuals=payload.notified_individuals,
    )
    await record_audit(
        session,
        event="incident_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "incident_id": item.id,
            "status": item.status,
            "notified_regulator": payload.notified_regulator,
            "notified_individuals": payload.notified_individuals,
        },
    )
    return ApiResponse(data=_read(item), trace_id=getattr(request.state, "trace_id", ""))


@router.post("/{incident_id}/notify", response_model=ApiResponse[IncidentNotifyRead])
async def notify_incident(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    incident_id: str,
) -> ApiResponse[IncidentNotifyRead]:
    """按配置向 Webhook / 邮件接收人发送事件通知，并逐通道记录投递结果。"""
    item = await service.get_incident(session, user.tenant_id, incident_id)
    if item is None:
        raise NotFoundError("事件不存在")
    try:
        results = await incident_alerts.notify_incident(session, item)
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    await record_audit(
        session,
        event="incident_notified",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "incident_id": item.id,
            "channels": [
                {"channel": result["channel"], "delivered": result["delivered"]}
                for result in results
            ],
        },
    )
    return ApiResponse(
        data=IncidentNotifyRead(
            channels=[IncidentNotifyChannelRead(**result) for result in results]
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/{incident_id}/report")
async def export_report(
    request: Request, session: SessionDep, user: WorkflowReadUser, incident_id: str
) -> Response:
    """导出监管报送材料草稿（Markdown），并写审计。"""
    item = await service.get_incident(session, user.tenant_id, incident_id)
    if item is None:
        raise NotFoundError("事件不存在")
    content = service.report_markdown(item)
    await record_audit(
        session,
        event="incident_report_exported",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"incident_id": item.id, "severity": item.severity},
    )
    filename = quote(f"事件报告-{item.title}.md")
    return Response(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )
