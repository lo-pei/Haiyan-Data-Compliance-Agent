import csv
import io
import json
from datetime import datetime
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import func, select

from idca.api.deps import AuditReadUser, SessionDep, audit_context
from idca.api.schemas import (
    ApiResponse,
    AuditEventCountRead,
    AuditLogPage,
    AuditLogRead,
)
from idca.platform.audit import list_audit_logs, record_audit
from idca.platform.models import AuditLog

router = APIRouter(prefix="/audit-logs", tags=["audit"])

EXPORT_LIMIT = 5000
CSV_HEADER = [
    "时间",
    "事件",
    "操作者邮箱",
    "操作者ID",
    "IP",
    "追踪ID",
    "User-Agent",
    "详情",
]


def _to_csv(items: list[AuditLog]) -> str:
    """带 BOM 的 UTF-8 CSV，Excel 直接打开不乱码。"""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(CSV_HEADER)
    for item in items:
        writer.writerow(
            [
                item.created_at.isoformat(sep=" ", timespec="seconds")
                if item.created_at
                else "",
                item.event,
                item.actor_email,
                item.actor_id,
                item.ip,
                item.trace_id,
                item.user_agent,
                json.dumps(item.detail or {}, ensure_ascii=False, separators=(",", ":")),
            ]
        )
    return "\ufeff" + buffer.getvalue()


@router.get("", response_model=ApiResponse[AuditLogPage])
async def list_audit_logs_endpoint(
    request: Request,
    session: SessionDep,
    user: AuditReadUser,
    event: str | None = None,
    actor_email: str | None = None,
    ip: str | None = None,
    trace_id: str | None = None,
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
        ip=ip,
        trace_id=trace_id,
        since=since,
        until=until,
        limit=limit,
        offset=offset,
    )
    data = AuditLogPage(
        items=[AuditLogRead.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )
    # 审计流水本身也是敏感数据：谁在什么时候按什么条件查过，必须留痕
    await record_audit(
        session,
        event="audit_logs_read",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "event": event or "",
            "actor_email": actor_email or "",
            # 前缀 filter_ 避免与 record_audit 自动并入的请求级 trace_id 冲突
            "filter_ip": ip or "",
            "filter_trace_id": trace_id or "",
            "since": since.isoformat() if since else "",
            "until": until.isoformat() if until else "",
            "limit": limit,
            "offset": offset,
            "total": total,
        },
    )
    return ApiResponse(data=data, trace_id=getattr(request.state, "trace_id", ""))


@router.get("/events", response_model=ApiResponse[list[AuditEventCountRead]])
async def list_audit_event_counts(
    request: Request, session: SessionDep, user: AuditReadUser
) -> ApiResponse[list[AuditEventCountRead]]:
    """租户内出现过的审计事件与次数，供筛选下拉使用（名称升序）。

    只读元数据、不写审计读留痕（与反馈统计同口径），避免下拉自身刷屏。
    """
    rows = await session.execute(
        select(AuditLog.event, func.count())
        .where(AuditLog.tenant_id == user.tenant_id)
        .group_by(AuditLog.event)
        .order_by(AuditLog.event.asc())
    )
    data = [
        AuditEventCountRead(event=event, count=int(count or 0))
        for event, count in rows
    ]
    return ApiResponse(data=data, trace_id=getattr(request.state, "trace_id", ""))


@router.get("/export")
async def export_audit_logs(
    request: Request,
    session: SessionDep,
    user: AuditReadUser,
    event: str | None = None,
    actor_email: str | None = None,
    ip: str | None = None,
    trace_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> Response:
    """按当前筛选导出 CSV，单次最多 EXPORT_LIMIT 条，按时间倒序。"""
    items, _ = await list_audit_logs(
        session,
        user.tenant_id,
        event=event,
        actor_email=actor_email,
        ip=ip,
        trace_id=trace_id,
        since=since,
        until=until,
        limit=EXPORT_LIMIT,
        offset=0,
    )
    await record_audit(
        session,
        event="audit_logs_exported",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "event": event or "",
            "actor_email": actor_email or "",
            "filter_ip": ip or "",
            "filter_trace_id": trace_id or "",
            "since": since.isoformat() if since else "",
            "until": until.isoformat() if until else "",
            "count": len(items),
        },
    )
    filename = quote("审计日志.csv")
    return Response(
        content=_to_csv(items),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )
