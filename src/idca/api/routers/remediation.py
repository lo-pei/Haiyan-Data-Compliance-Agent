from typing import Annotated

from fastapi import APIRouter, Query, Request

from idca.api.deps import SessionDep, WorkflowReadUser, WorkflowWriteUser, audit_context
from idca.api.schemas import (
    ApiResponse,
    RemediationApprovalRead,
    RemediationCreate,
    RemediationEventRead,
    RemediationPage,
    RemediationRead,
    RemediationStatsRead,
    RemediationTransition,
)
from idca.domains.compliance import remediation as service
from idca.platform.audit import record_audit
from idca.platform.errors import ForbiddenError, InvalidPayloadError, NotFoundError
from idca.platform.models import RemediationTask

router = APIRouter(prefix="/remediation", tags=["remediation"])


def _read(
    item: RemediationTask, events: list | None = None, approvals: list | None = None
) -> RemediationRead:
    payload = RemediationRead.model_validate(item)
    payload.overdue = service.is_overdue(item)
    payload.events = [RemediationEventRead.model_validate(event) for event in events or []]
    payload.approvals = [
        RemediationApprovalRead.model_validate(approval) for approval in approvals or []
    ]
    return payload


@router.post("/tasks", response_model=ApiResponse[RemediationRead], status_code=201)
async def create_task(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    payload: RemediationCreate,
) -> ApiResponse[RemediationRead]:
    """创建整改任务：初始状态 open，同时写一条创建事件。"""
    item = await service.create_task(
        session,
        tenant_id=user.tenant_id,
        created_by=user.email,
        title=payload.title,
        source=payload.source,
        source_id=payload.source_id,
        severity=payload.severity,
        owner_email=payload.owner_email,
        due_at=payload.due_at,
        description=payload.description,
        approvers=payload.approvers,
        approval_threshold=payload.approval_threshold,
    )
    await record_audit(
        session,
        event="remediation_task_created",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "task_id": item.id,
            "source": item.source,
            "source_id": item.source_id,
            "severity": item.severity,
            "owner_email": item.owner_email,
            "approver_count": len(item.approvers or []),
            "approval_threshold": item.approval_threshold,
        },
    )
    events = await service.list_events(session, user.tenant_id, item.id)
    approvals = await service.list_approvals(session, user.tenant_id, item.id)
    return ApiResponse(
        data=_read(item, events, approvals),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/tasks/stats", response_model=ApiResponse[RemediationStatsRead])
async def task_stats(
    request: Request, session: SessionDep, user: WorkflowReadUser
) -> ApiResponse[RemediationStatsRead]:
    """各状态任务数与逾期数，供页面顶部指标使用。"""
    data = await service.stats(session, user.tenant_id)
    return ApiResponse(
        data=RemediationStatsRead(**data), trace_id=getattr(request.state, "trace_id", "")
    )


@router.get("/tasks", response_model=ApiResponse[RemediationPage])
async def list_tasks(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    status: str | None = None,
    owner_email: str | None = None,
    overdue: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[RemediationPage]:
    items, total = await service.list_tasks(
        session,
        user.tenant_id,
        status=status,
        owner_email=owner_email,
        overdue=overdue,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(
        data=RemediationPage(
            items=[_read(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/tasks/{task_id}", response_model=ApiResponse[RemediationRead])
async def get_task(
    request: Request, session: SessionDep, user: WorkflowReadUser, task_id: str
) -> ApiResponse[RemediationRead]:
    item = await service.get_task(session, user.tenant_id, task_id)
    if item is None:
        raise NotFoundError("整改任务不存在")
    events = await service.list_events(session, user.tenant_id, item.id)
    approvals = await service.list_approvals(session, user.tenant_id, item.id)
    return ApiResponse(
        data=_read(item, events, approvals),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/tasks/{task_id}/transition", response_model=ApiResponse[RemediationRead]
)
async def transition_task(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    task_id: str,
    payload: RemediationTransition,
) -> ApiResponse[RemediationRead]:
    """按状态机流转：开始 → 提交复验 → 通过/驳回 → 关闭。"""
    item = await service.get_task(session, user.tenant_id, task_id)
    if item is None:
        raise NotFoundError("整改任务不存在")
    previous = item.status
    try:
        item = await service.transition(
            session,
            item,
            action=payload.action,
            actor_email=user.email,
            note=payload.note,
        )
    except service.NotApproverError as exc:
        raise ForbiddenError(str(exc)) from exc
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    await record_audit(
        session,
        event="remediation_task_transitioned",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "task_id": item.id,
            "action": payload.action,
            "from_status": previous,
            "to_status": item.status,
            "approval_threshold": item.approval_threshold,
        },
    )
    events = await service.list_events(session, user.tenant_id, item.id)
    approvals = await service.list_approvals(session, user.tenant_id, item.id)
    return ApiResponse(
        data=_read(item, events, approvals),
        trace_id=getattr(request.state, "trace_id", ""),
    )
