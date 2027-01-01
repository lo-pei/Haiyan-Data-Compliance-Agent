import csv
import io
import logging
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse

from idca.api.deps import (
    RevisionCheckReadUser,
    RevisionCheckWriteUser,
    SessionDep,
    WorkflowReadUser,
    WorkflowWriteUser,
    audit_context,
)
from idca.api.schemas import (
    ApiResponse,
    AttachmentUsageRead,
    RemediationApprovalRead,
    RemediationAttachmentRead,
    RemediationBatchTransferItem,
    RemediationBatchTransferRead,
    RemediationBatchTransferRequest,
    RemediationCreate,
    RemediationEventRead,
    RemediationPage,
    RemediationRead,
    RemediationReopenDecision,
    RemediationReopenRequestRead,
    RemediationStatsRead,
    RemediationTransition,
    RemediationUpdate,
    RevisionCheckAmend,
    RevisionCheckConfirm,
    RevisionCheckCreate,
    RevisionCheckPage,
    RevisionCheckRead,
    RevisionDispositionUpdate,
)
from idca.domains.compliance import remediation as service
from idca.domains.compliance import remediation_notify
from idca.domains.reviews.revision_checks import RevisionCheckService
from idca.domains.settings.service import SettingsService
from idca.platform.audit import record_audit
from idca.platform.config import get_settings
from idca.platform.errors import (
    ForbiddenError,
    InvalidPayloadError,
    NotFoundError,
    PayloadTooLargeError,
)
from idca.platform.models import RemediationTask

router = APIRouter(prefix="/remediation", tags=["remediation"])

# 单次导出上限：与审计日志导出一致，超出按当前排序截断
EXPORT_LIMIT = 5000
EXPORT_HEADER = [
    "任务编号",
    "标题",
    "来源",
    "来源单号",
    "严重程度",
    "状态",
    "责任人",
    "会签人数",
    "会签通过阈值",
    "重开次数",
    "截止时间",
    "创建时间",
]
# 整改任务来源与领域层 SOURCES 保持一致，供列表/导出筛选校验
SERVICE_SOURCES = service.SOURCES


def _csv_time(value) -> str:
    return value.isoformat(sep=" ", timespec="seconds") if value else ""


def _task_row(item: RemediationTask) -> list:
    """导出行：CSV 与 Excel 共用同列同序，避免两种格式口径漂移。"""
    return [
        item.id,
        item.title,
        item.source,
        item.source_id or "",
        item.severity,
        item.status,
        item.owner_email or "",
        len(item.approvers or []),
        item.approval_threshold or 1,
        item.reopen_count or 0,
        _csv_time(item.due_at),
        _csv_time(item.created_at),
    ]


def _to_csv(items: list[RemediationTask]) -> str:
    """带 BOM 的 UTF-8 CSV，Excel 直接打开不乱码。"""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(EXPORT_HEADER)
    for item in items:
        writer.writerow(_task_row(item))
    return "\ufeff" + buffer.getvalue()


def _to_xlsx(items: list[RemediationTask]) -> bytes:
    """与 CSV 同列同序的 Excel：首行加粗冻结，列宽按内容估算并封顶。"""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "整改任务"
    sheet.append(EXPORT_HEADER)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    widths = [len(title) for title in EXPORT_HEADER]
    for item in items:
        row = _task_row(item)
        sheet.append(row)
        for index, value in enumerate(row):
            widths[index] = max(widths[index], len(str(value)))
    sheet.freeze_panes = "A2"
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = min(
            max(width + 2, 10), 48
        )
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
logger = logging.getLogger(__name__)


def _read(
    item: RemediationTask,
    events: list | None = None,
    approvals: list | None = None,
    attachments: list | None = None,
    pending_reopen=None,
) -> RemediationRead:
    payload = RemediationRead.model_validate(item)
    payload.overdue = service.is_overdue(item)
    payload.events = [RemediationEventRead.model_validate(event) for event in events or []]
    payload.approvals = [
        RemediationApprovalRead.model_validate(approval) for approval in approvals or []
    ]
    payload.attachments = [
        RemediationAttachmentRead.model_validate(attachment)
        for attachment in attachments or []
    ]
    if pending_reopen is not None:
        payload.pending_reopen = True
        payload.pending_reopen_request = RemediationReopenRequestRead.model_validate(
            pending_reopen
        )
    return payload


@router.post("/tasks", response_model=ApiResponse[RemediationRead], status_code=201)
async def create_task(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    payload: RemediationCreate,
) -> ApiResponse[RemediationRead]:
    """创建整改任务：初始状态 open，同时写一条创建事件。"""
    approvers = payload.approvers
    group_name = (payload.approver_group or "").strip()
    if group_name:
        if payload.approvers:
            raise InvalidPayloadError("不能同时指定审批组与手填会签人")
        members = await SettingsService(session).approval_group_members(
            user.tenant_id, group_name
        )
        if members is None:
            raise InvalidPayloadError(f"审批组不存在：{group_name}")
        approvers = members
    item = await service.create_task(
        session,
        tenant_id=user.tenant_id,
        created_by=user.email,
        title=payload.title,
        source=payload.source,
        source_id=payload.source_id,
        finding_id=payload.finding_id,
        severity=payload.severity,
        owner_email=payload.owner_email,
        due_at=payload.due_at,
        description=payload.description,
        approvers=approvers,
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
            "approvers_source": (
                "group" if group_name else ("manual" if payload.approvers else "auto")
            ),
            "approver_group": group_name,
            "approval_threshold": item.approval_threshold,
        },
    )
    events = await service.list_events(session, user.tenant_id, item.id)
    approvals = await service.list_approvals(session, user.tenant_id, item.id)
    attachments = await service.list_attachments(session, user.tenant_id, item.id)
    return ApiResponse(
        data=_read(item, events, approvals, attachments),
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


@router.get("/attachments/usage", response_model=ApiResponse[AttachmentUsageRead])
async def attachment_usage(
    request: Request, session: SessionDep, user: WorkflowReadUser
) -> ApiResponse[AttachmentUsageRead]:
    """租户整改附件用量与生效上限（配额 MB 为 0 表示不限制）。"""
    data = await service.attachment_usage(session, user.tenant_id)
    return ApiResponse(
        data=AttachmentUsageRead(**data),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/tasks", response_model=ApiResponse[RemediationPage])
async def list_tasks(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    status: str | None = None,
    owner_email: str | None = None,
    source: str | None = None,
    source_id: Annotated[str | None, Query(max_length=36)] = None,
    overdue: bool = False,
    reopen_pending: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[RemediationPage]:
    if source and source not in SERVICE_SOURCES:
        raise InvalidPayloadError("来源不在可选范围")
    items, total = await service.list_tasks(
        session,
        user.tenant_id,
        status=status,
        owner_email=owner_email,
        source=source or None,
        source_id=(source_id or "").strip() or None,
        overdue=overdue,
        reopen_pending=reopen_pending,
        limit=limit,
        offset=offset,
    )
    pending_ids = await service.pending_reopen_task_ids(
        session, user.tenant_id, [item.id for item in items]
    )
    payloads = []
    for item in items:
        payload = _read(item)
        payload.pending_reopen = item.id in pending_ids
        payloads.append(payload)
    return ApiResponse(
        data=RemediationPage(
            items=payloads,
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/tasks/export")
async def export_tasks(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    status: str | None = None,
    owner_email: str | None = None,
    source: str | None = None,
    source_id: Annotated[str | None, Query(max_length=36)] = None,
    overdue: bool = False,
    reopen_pending: bool = False,
    export_format: Annotated[str, Query(alias="format", pattern="^(csv|xlsx)$")] = "csv",
) -> Response:
    """按当前筛选导出任务（最多 5000 条，CSV / Excel），排序与任务列表一致。"""
    if source and source not in SERVICE_SOURCES:
        raise InvalidPayloadError("来源不在可选范围")
    items, _ = await service.list_tasks(
        session,
        user.tenant_id,
        status=status,
        owner_email=owner_email,
        source=source or None,
        source_id=(source_id or "").strip() or None,
        overdue=overdue,
        reopen_pending=reopen_pending,
        limit=EXPORT_LIMIT,
        offset=0,
    )
    await record_audit(
        session,
        event="remediation_tasks_exported",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "status": status or "",
            "owner_email": owner_email or "",
            "source": source or "",
            "source_id": (source_id or "").strip(),
            "overdue": overdue,
            "reopen_pending": reopen_pending,
            "format": export_format,
            "count": len(items),
        },
    )
    if export_format == "xlsx":
        content: bytes | str = _to_xlsx(items)
        media_type = (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        filename_text = "整改任务.xlsx"
    else:
        content = _to_csv(items)
        media_type = "text/csv; charset=utf-8"
        filename_text = "整改任务.csv"
    filename = quote(filename_text)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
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
    attachments = await service.list_attachments(session, user.tenant_id, item.id)
    pending = await service.pending_reopen_request(session, user.tenant_id, item.id)
    return ApiResponse(
        data=_read(item, events, approvals, attachments, pending),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.patch("/tasks/{task_id}", response_model=ApiResponse[RemediationRead])
async def update_task(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    task_id: str,
    payload: RemediationUpdate,
) -> ApiResponse[RemediationRead]:
    """转派责任人或调整期限；只处理显式传入的字段。转派成功后会通知新责任人。"""
    item = await service.get_task(session, user.tenant_id, task_id)
    if item is None:
        raise NotFoundError("整改任务不存在")
    previous_owner = item.owner_email
    fields = payload.model_fields_set
    try:
        item = await service.update_task(
            session,
            item,
            actor_email=user.email,
            owner_email=payload.owner_email if "owner_email" in fields else None,
            due_at=payload.due_at,
            change_due="due_at" in fields,
            note=payload.note,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc

    await record_audit(
        session,
        event="remediation_task_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "task_id": item.id,
            "owner_email": item.owner_email,
            "due_at": item.due_at.isoformat() if item.due_at else None,
            "note": payload.note[:200],
        },
    )

    if previous_owner and item.owner_email != previous_owner:
        try:
            await remediation_notify.notify_transfer(
                session,
                item,
                previous_owner=previous_owner,
                actor_email=user.email,
                trace_id=getattr(request.state, "trace_id", ""),
            )
        except Exception:  # noqa: BLE001 通知失败不影响转派结果
            logger.warning("整改转派通知失败：task=%s", item.id, exc_info=True)

    events = await service.list_events(session, user.tenant_id, item.id)
    approvals = await service.list_approvals(session, user.tenant_id, item.id)
    attachments = await service.list_attachments(session, user.tenant_id, item.id)
    return ApiResponse(
        data=_read(item, events, approvals, attachments),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/tasks/batch-transfer",
    response_model=ApiResponse[RemediationBatchTransferRead],
)
async def batch_transfer_tasks(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    payload: RemediationBatchTransferRequest,
) -> ApiResponse[RemediationBatchTransferRead]:
    """批量转派：逐条处理，已关闭或责任人未变化的任务跳过并给出原因。"""
    target = payload.owner_email.strip()
    if not target:
        raise InvalidPayloadError("接收人不能为空")
    task_ids = list(dict.fromkeys(payload.task_ids))
    results: list[RemediationBatchTransferItem] = []
    updated_ids: list[str] = []
    for task_id in task_ids:
        item = await service.get_task(session, user.tenant_id, task_id)
        if item is None:
            results.append(
                RemediationBatchTransferItem(
                    task_id=task_id, result="skipped", reason="任务不存在"
                )
            )
            continue
        if item.status in {"verified", "closed"}:
            results.append(
                RemediationBatchTransferItem(
                    task_id=task_id,
                    result="skipped",
                    reason="已完成或已关闭的任务不能转派",
                    previous_owner=item.owner_email or "",
                    owner_email=item.owner_email or "",
                )
            )
            continue
        previous_owner = item.owner_email or ""
        if previous_owner == target:
            results.append(
                RemediationBatchTransferItem(
                    task_id=task_id,
                    result="skipped",
                    reason="责任人未变化",
                    previous_owner=previous_owner,
                    owner_email=target,
                )
            )
            continue
        item = await service.update_task(
            session,
            item,
            actor_email=user.email,
            owner_email=target,
            note=payload.note,
        )
        if previous_owner:
            try:
                await remediation_notify.notify_transfer(
                    session,
                    item,
                    previous_owner=previous_owner,
                    actor_email=user.email,
                    trace_id=getattr(request.state, "trace_id", ""),
                )
            except Exception:  # noqa: BLE001 单条通知失败不影响批量转派
                logger.warning("整改批量转派通知失败：task=%s", item.id, exc_info=True)
        updated_ids.append(item.id)
        results.append(
            RemediationBatchTransferItem(
                task_id=item.id,
                result="updated",
                previous_owner=previous_owner,
                owner_email=target,
            )
        )

    await record_audit(
        session,
        event="remediation_task_batch_transferred",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "task_ids": task_ids,
            "owner_email": target,
            "updated": len(updated_ids),
            "skipped": len(task_ids) - len(updated_ids),
            "updated_task_ids": updated_ids,
            "note": payload.note[:200],
        },
    )
    return ApiResponse(
        data=RemediationBatchTransferRead(
            requested=len(task_ids),
            updated=len(updated_ids),
            skipped=len(task_ids) - len(updated_ids),
            items=results,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/tasks/{task_id}/attachments",
    response_model=ApiResponse[RemediationAttachmentRead],
    status_code=201,
)
async def upload_attachment(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    task_id: str,
    file: Annotated[UploadFile, File()],
) -> ApiResponse[RemediationAttachmentRead]:
    """上传整改留证材料：校验格式与大小，落盘后把元信息写入附件表。"""
    item = await service.get_task(session, user.tenant_id, task_id)
    if item is None:
        raise NotFoundError("整改任务不存在")

    data = await file.read()
    if len(data) > get_settings().max_upload_mb * 1024 * 1024:
        raise PayloadTooLargeError()
    try:
        attachment = await service.add_attachment(
            session,
            item,
            filename=file.filename or "unnamed",
            content_type=file.content_type or "",
            data=data,
            uploaded_by=user.email,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc

    await record_audit(
        session,
        event="remediation_attachment_uploaded",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "task_id": item.id,
            "attachment_id": attachment.id,
            "filename": attachment.filename,
            "size_bytes": attachment.size_bytes,
            "sha256": attachment.sha256,
        },
    )
    return ApiResponse(
        data=RemediationAttachmentRead.model_validate(attachment),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get(
    "/tasks/{task_id}/attachments",
    response_model=ApiResponse[list[RemediationAttachmentRead]],
)
async def list_attachments(
    request: Request, session: SessionDep, user: WorkflowReadUser, task_id: str
) -> ApiResponse[list[RemediationAttachmentRead]]:
    item = await service.get_task(session, user.tenant_id, task_id)
    if item is None:
        raise NotFoundError("整改任务不存在")
    rows = await service.list_attachments(session, user.tenant_id, item.id)
    return ApiResponse(
        data=[RemediationAttachmentRead.model_validate(row) for row in rows],
        trace_id=getattr(request.state, "trace_id", ""),
    )


# 在线预览白名单：扩展名（小写）→ 服务端决定的媒体类型。
# 不信任上传时记录的 content_type——内联返回必须由服务端定类型，杜绝 content-type 伪造。
PREVIEW_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
}


@router.get("/tasks/{task_id}/attachments/{attachment_id}")
async def download_attachment(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    task_id: str,
    attachment_id: str,
    inline: bool = False,
) -> FileResponse:
    """下载附件；`inline=1` 时按白名单以可预览方式内联返回（PDF/图片/纯文本）。

    内联响应的媒体类型由扩展名决定并带 nosniff，PDF 另加 CSP sandbox；
    白名单外的类型一律拒绝在线预览（422），只能下载。
    """
    item = await service.get_task(session, user.tenant_id, task_id)
    if item is None:
        raise NotFoundError("整改任务不存在")
    attachment = await service.get_attachment(
        session, user.tenant_id, item.id, attachment_id
    )
    if attachment is None:
        raise NotFoundError("附件不存在")
    path = Path(attachment.storage_path)
    if not attachment.storage_path or not path.is_file():
        raise NotFoundError("附件文件不存在")
    if inline:
        media_type = PREVIEW_MEDIA_TYPES.get(path.suffix.lower())
        if media_type is None:
            raise InvalidPayloadError("该附件类型不支持在线预览，请下载查看")
        headers = {"X-Content-Type-Options": "nosniff"}
        if media_type == "application/pdf":
            headers["Content-Security-Policy"] = "sandbox"
        return FileResponse(
            path,
            filename=attachment.filename,
            media_type=media_type,
            content_disposition_type="inline",
            headers=headers,
        )
    return FileResponse(
        path,
        filename=attachment.filename,
        media_type=attachment.content_type or "application/octet-stream",
    )


@router.delete(
    "/tasks/{task_id}/attachments/{attachment_id}",
    response_model=ApiResponse[dict],
)
async def delete_attachment(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    task_id: str,
    attachment_id: str,
) -> ApiResponse[dict]:
    item = await service.get_task(session, user.tenant_id, task_id)
    if item is None:
        raise NotFoundError("整改任务不存在")
    attachment = await service.get_attachment(
        session, user.tenant_id, item.id, attachment_id
    )
    if attachment is None:
        raise NotFoundError("附件不存在")
    detail = {
        "task_id": item.id,
        "attachment_id": attachment.id,
        "filename": attachment.filename,
        "size_bytes": attachment.size_bytes,
    }
    await service.delete_attachment(session, attachment)
    await record_audit(
        session,
        event="remediation_attachment_deleted",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail=detail,
    )
    return ApiResponse(
        data={"deleted": True, "attachment_id": detail["attachment_id"]},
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
    """按状态机流转：开始 → 提交复验 → 通过/驳回 → 关闭。

    开启重开审批时，reopen 只登记待审批申请，任务保持已关闭；通过后另行重开。
    """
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
    pending = None
    reopen_requested = payload.action == "reopen" and item.status == "closed"
    if reopen_requested:
        pending = await service.pending_reopen_request(
            session, user.tenant_id, item.id
        )
    detail = {
        "task_id": item.id,
        "action": payload.action,
        "from_status": previous,
        "to_status": item.status,
        "approval_threshold": item.approval_threshold,
    }
    if reopen_requested:
        detail["reopen_requested"] = True
        detail["request_id"] = pending.id if pending else None
    await record_audit(
        session,
        event=(
            "remediation_reopen_requested"
            if reopen_requested
            else "remediation_task_transitioned"
        ),
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail=detail,
    )
    events = await service.list_events(session, user.tenant_id, item.id)
    approvals = await service.list_approvals(session, user.tenant_id, item.id)
    attachments = await service.list_attachments(session, user.tenant_id, item.id)
    return ApiResponse(
        data=_read(item, events, approvals, attachments, pending),
        trace_id=getattr(request.state, "trace_id", ""),
    )


async def _reopen_decision(
    request: Request,
    session,
    user,
    request_id: str,
    payload: RemediationReopenDecision,
    *,
    approve: bool,
) -> ApiResponse[RemediationRead]:
    row = await service.get_reopen_request(session, user.tenant_id, request_id)
    if row is None:
        raise NotFoundError("重开申请不存在")
    item = await service.get_task(session, user.tenant_id, row.task_id)
    if item is None:
        raise NotFoundError("整改任务不存在")
    try:
        if approve:
            item = await service.approve_reopen_request(
                session, item, row, actor_email=user.email, note=payload.note
            )
        else:
            item = await service.reject_reopen_request(
                session, item, row, actor_email=user.email, note=payload.note
            )
    except service.NotApproverError as exc:
        raise ForbiddenError(str(exc)) from exc
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    await record_audit(
        session,
        event=(
            "remediation_reopen_request_approved"
            if approve
            else "remediation_reopen_request_rejected"
        ),
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "task_id": item.id,
            "request_id": row.id,
            "reopen_count": item.reopen_count,
            "note": payload.note[:200],
        },
    )
    events = await service.list_events(session, user.tenant_id, item.id)
    approvals = await service.list_approvals(session, user.tenant_id, item.id)
    attachments = await service.list_attachments(session, user.tenant_id, item.id)
    return ApiResponse(
        data=_read(item, events, approvals, attachments),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/reopen-requests/{request_id}/approve",
    response_model=ApiResponse[RemediationRead],
)
async def approve_reopen_request(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    request_id: str,
    payload: RemediationReopenDecision,
) -> ApiResponse[RemediationRead]:
    """通过重开申请：任务回到 open 并累计重开次数；申请人不能审批自己的申请。"""
    return await _reopen_decision(
        request, session, user, request_id, payload, approve=True
    )


@router.post(
    "/reopen-requests/{request_id}/reject",
    response_model=ApiResponse[RemediationRead],
)
async def reject_reopen_request(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    request_id: str,
    payload: RemediationReopenDecision,
) -> ApiResponse[RemediationRead]:
    """驳回重开申请：任务保持已关闭，驳回理由必填。"""
    return await _reopen_decision(
        request, session, user, request_id, payload, approve=False
    )


@router.post(
    "/tasks/{task_id}/revision-checks",
    response_model=ApiResponse[RevisionCheckRead],
    status_code=201,
)
async def create_revision_check(
    request: Request,
    session: SessionDep,
    user: RevisionCheckWriteUser,
    task_id: str,
    payload: RevisionCheckCreate,
) -> ApiResponse[RevisionCheckRead]:
    """关联修订稿的新审查并输出逐项比对线索。

    仅登记关联，不执行规则、不创建审查、不改写整改任务或原复核结论；
    同一任务对同一新审查重复提交幂等返回已有记录（仍为 201，不重复落行）。
    """
    checker = RevisionCheckService(session)
    check, created = await checker.create(
        tenant_id=user.tenant_id,
        task_id=task_id,
        new_review_id=payload.new_review_id,
        created_by=user.email,
    )
    if created:
        # 只记关联 id，不写文档名/证据/意见等正文内容
        await record_audit(
            session,
            event="revision_check_created",
            context=audit_context(request),
            tenant_id=user.tenant_id,
            actor_id=user.id,
            actor_email=user.email,
            detail={
                "task_id": check.task_id,
                "original_review_id": check.original_review_id,
                "new_review_id": check.new_review_id,
                "revision_check_id": check.id,
            },
        )
    data = await checker.read(user.tenant_id, check)
    return ApiResponse(
        data=RevisionCheckRead.model_validate(data),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get(
    "/tasks/{task_id}/revision-checks",
    response_model=ApiResponse[RevisionCheckPage],
)
async def list_revision_checks(
    request: Request,
    session: SessionDep,
    user: RevisionCheckReadUser,
    task_id: str,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> ApiResponse[RevisionCheckPage]:
    """某整改任务的修订稿复查记录，新→旧；状态按新审查实时状态派生。"""
    checker = RevisionCheckService(session)
    checks, total = await checker.list_checks(
        user.tenant_id, task_id, limit=limit
    )
    items = [
        RevisionCheckRead.model_validate(await checker.read(user.tenant_id, check))
        for check in checks
    ]
    return ApiResponse(
        data=RevisionCheckPage(items=items, total=total),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get(
    "/revision-checks/{check_id}",
    response_model=ApiResponse[RevisionCheckRead],
)
async def get_revision_check(
    request: Request,
    session: SessionDep,
    user: RevisionCheckReadUser,
    check_id: str,
) -> ApiResponse[RevisionCheckRead]:
    """单条修订稿复查记录；不存在或跨租户统一 404。"""
    checker = RevisionCheckService(session)
    check = await checker.get(user.tenant_id, check_id)
    data = await checker.read(user.tenant_id, check)
    return ApiResponse(
        data=RevisionCheckRead.model_validate(data),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/revision-checks/{check_id}/confirm",
    response_model=ApiResponse[RevisionCheckRead],
)
async def confirm_revision_check(
    request: Request,
    session: SessionDep,
    user: RevisionCheckWriteUser,
    check_id: str,
    payload: RevisionCheckConfirm,
) -> ApiResponse[RevisionCheckRead]:
    """人工确认一条修订稿复查：仅 ready 且未确认过可确认一次。

    确认只写入复查行自身的确认字段，不改整改任务状态、验收字段、原 finding
    决策/意见或新审查；审计只记元数据，不记录确认意见正文。
    """
    tenant_id = user.tenant_id
    actor_id = user.id
    actor_email = user.email
    checker = RevisionCheckService(session)
    check = await checker.confirm(
        tenant_id=tenant_id,
        check_id=check_id,
        decision=payload.decision,
        note=payload.note,
        confirmed_by=actor_email,
    )
    # 只记关联 id 与结论元数据，绝不写 note 正文
    await record_audit(
        session,
        event="revision_check_confirmed",
        context=audit_context(request),
        tenant_id=tenant_id,
        actor_id=actor_id,
        actor_email=actor_email,
        detail={
            "revision_check_id": check.id,
            "task_id": check.task_id,
            "original_review_id": check.original_review_id,
            "new_review_id": check.new_review_id,
            "decision": check.confirmed_decision,
        },
    )
    data = await checker.read(tenant_id, check)
    return ApiResponse(
        data=RevisionCheckRead.model_validate(data),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post(
    "/revision-checks/{check_id}/amend",
    response_model=ApiResponse[RevisionCheckRead],
)
async def amend_revision_check(
    request: Request,
    session: SessionDep,
    user: RevisionCheckWriteUser,
    check_id: str,
    payload: RevisionCheckAmend,
) -> ApiResponse[RevisionCheckRead]:
    """追加式更正已保存的整单人工确认：仅已确认且 ready 的复查可更正。

    每次更正追加一条 revision_check_amendments 记录（保留更正前结论/意见与更正
    理由），并把复查行上的 confirmed_* 更新为当前有效确认；不改整改任务状态、
    验收字段、原 finding 决策/意见或新审查。审计只记元数据与字数，不记录正文。
    """
    tenant_id = user.tenant_id
    actor_id = user.id
    actor_email = user.email
    checker = RevisionCheckService(session)
    check, amendment = await checker.amend(
        tenant_id=tenant_id,
        check_id=check_id,
        decision=payload.decision,
        note=payload.note,
        reason=payload.reason,
        amended_by=actor_email,
    )
    note_text = (amendment.note or "").strip()
    reason_text = (amendment.reason or "").strip()
    await record_audit(
        session,
        event="revision_check_amended",
        context=audit_context(request),
        tenant_id=tenant_id,
        actor_id=actor_id,
        actor_email=actor_email,
        detail={
            "revision_check_id": check.id,
            "amendment_id": amendment.id,
            "task_id": check.task_id,
            "original_review_id": check.original_review_id,
            "new_review_id": check.new_review_id,
            "previous_decision": amendment.previous_decision,
            "decision": check.confirmed_decision,
            "has_note": bool(note_text),
            "note_chars": len(note_text),
            "has_reason": bool(reason_text),
            "reason_chars": len(reason_text),
        },
    )
    data = await checker.read(tenant_id, check)
    return ApiResponse(
        data=RevisionCheckRead.model_validate(data),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.put(
    "/revision-checks/{check_id}/dispositions/{finding_id}",
    response_model=ApiResponse[RevisionCheckRead],
)
async def set_revision_disposition(
    request: Request,
    session: SessionDep,
    user: RevisionCheckWriteUser,
    check_id: str,
    finding_id: str,
    payload: RevisionDispositionUpdate,
) -> ApiResponse[RevisionCheckRead]:
    """新增或更新一条旧问题的逐项人工处置（upsert）。

    仅 ready 且未整单确认时可写；只写处置表，不改整单确认、任务、finding 或
    审查；审计只记元数据（是否有说明、说明字数），绝不记录说明原文。
    """
    tenant_id = user.tenant_id
    actor_id = user.id
    actor_email = user.email
    checker = RevisionCheckService(session)
    check, created = await checker.set_disposition(
        tenant_id=tenant_id,
        check_id=check_id,
        finding_id=finding_id,
        decision=payload.decision,
        note=payload.note,
        decided_by=actor_email,
    )
    note_text = (payload.note or "").strip()
    await record_audit(
        session,
        event="revision_finding_disposition_saved",
        context=audit_context(request),
        tenant_id=tenant_id,
        actor_id=actor_id,
        actor_email=actor_email,
        detail={
            "revision_check_id": check.id,
            "finding_id": finding_id,
            "decision": payload.decision,
            "has_note": bool(note_text),
            "note_chars": len(note_text),
            "created": created,
        },
    )
    data = await checker.read(tenant_id, check)
    return ApiResponse(
        data=RevisionCheckRead.model_validate(data),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.delete(
    "/revision-checks/{check_id}/dispositions/{finding_id}",
    response_model=ApiResponse[RevisionCheckRead],
)
async def delete_revision_disposition(
    request: Request,
    session: SessionDep,
    user: RevisionCheckWriteUser,
    check_id: str,
    finding_id: str,
) -> ApiResponse[RevisionCheckRead]:
    """清除一条逐项人工处置；本就不存在时幂等成功且不写审计。

    与保存相同的前置校验：仅 ready 且未整单确认时可清；删除只写审计元数据
    （原结论），不记录说明原文。
    """
    tenant_id = user.tenant_id
    actor_id = user.id
    actor_email = user.email
    checker = RevisionCheckService(session)
    check, removed, previous_decision = await checker.delete_disposition(
        tenant_id=tenant_id,
        check_id=check_id,
        finding_id=finding_id,
    )
    if removed:
        await record_audit(
            session,
            event="revision_finding_disposition_removed",
            context=audit_context(request),
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_email=actor_email,
            detail={
                "revision_check_id": check.id,
                "finding_id": finding_id,
                "previous_decision": previous_decision,
            },
        )
    data = await checker.read(tenant_id, check)
    return ApiResponse(
        data=RevisionCheckRead.model_validate(data),
        trace_id=getattr(request.state, "trace_id", ""),
    )
