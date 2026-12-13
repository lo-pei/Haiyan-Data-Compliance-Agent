from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Query, Request, Response

from idca.api.deps import SessionDep, WorkflowReadUser, WorkflowWriteUser, audit_context
from idca.api.schemas import (
    ApiResponse,
    DpiaCompareRead,
    DpiaCreate,
    DpiaPage,
    DpiaRead,
    DpiaTemplateRead,
)
from idca.domains.compliance import dpia as service
from idca.domains.settings.service import SettingsService
from idca.platform.audit import record_audit
from idca.platform.errors import InvalidPayloadError, NotFoundError

router = APIRouter(prefix="/dpia", tags=["dpia"])


@router.get("/template", response_model=ApiResponse[DpiaTemplateRead])
async def get_template(
    request: Request, user: WorkflowReadUser
) -> ApiResponse[DpiaTemplateRead]:
    """问卷模板：场景、必答项与选项分值，前端据此渲染。"""
    template = service.load_template()
    return ApiResponse(
        data=DpiaTemplateRead.model_validate(template),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.post("", response_model=ApiResponse[DpiaRead], status_code=201)
async def create_assessment(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    payload: DpiaCreate,
) -> ApiResponse[DpiaRead]:
    """提交评估：按场景校验答案、计算风险等级并生成结论；可基于上一次评估再评估。"""
    try:
        item = await service.create_assessment(
            session,
            tenant_id=user.tenant_id,
            created_by=user.email,
            title=payload.title,
            scenario=payload.scenario,
            answers=payload.answers,
            previous_id=payload.previous_id,
        )
    except LookupError as exc:
        raise NotFoundError(str(exc)) from exc
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc

    await record_audit(
        session,
        event="dpia_created",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "assessment_id": item.id,
            "scenario": item.scenario,
            "score": item.score,
            "risk_level": item.risk_level,
            "status": item.status,
            "missing": len(item.mandatory_missing or []),
            "version": item.version,
            "previous_id": item.previous_id,
        },
    )
    return ApiResponse(
        data=DpiaRead.model_validate(item), trace_id=getattr(request.state, "trace_id", "")
    )


@router.get("", response_model=ApiResponse[DpiaPage])
async def list_assessments(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[DpiaPage]:
    items, total = await service.list_assessments(
        session, user.tenant_id, limit=limit, offset=offset
    )
    return ApiResponse(
        data=DpiaPage(
            items=[DpiaRead.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/{assessment_id}", response_model=ApiResponse[DpiaRead])
async def get_assessment(
    request: Request, session: SessionDep, user: WorkflowReadUser, assessment_id: str
) -> ApiResponse[DpiaRead]:
    item = await service.get_assessment(session, user.tenant_id, assessment_id)
    if item is None:
        raise NotFoundError("评估不存在")
    return ApiResponse(
        data=DpiaRead.model_validate(item), trace_id=getattr(request.state, "trace_id", "")
    )


@router.get("/{assessment_id}/compare", response_model=ApiResponse[DpiaCompareRead])
async def compare_assessment(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    assessment_id: str,
    with_id: Annotated[str, Query(alias="with", min_length=1, max_length=36)],
) -> ApiResponse[DpiaCompareRead]:
    """版本对比：答案差异、得分差与风险方向，基准为路径中的评估。"""
    try:
        data = await service.compare_assessments(
            session, user.tenant_id, assessment_id, with_id
        )
    except LookupError as exc:
        raise NotFoundError(str(exc)) from exc
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    return ApiResponse(
        data=DpiaCompareRead(**data), trace_id=getattr(request.state, "trace_id", "")
    )


@router.get("/{assessment_id}/report")
async def export_report(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    assessment_id: str,
    format: Annotated[str, Query(pattern="^(md|docx|pdf)$")] = "md",
) -> Response:
    """导出评估报告：Markdown、Word 或 PDF，并写审计。"""
    item = await service.get_assessment(session, user.tenant_id, assessment_id)
    if item is None:
        raise NotFoundError("评估不存在")
    if format == "docx":
        settings_service = SettingsService(session)
        branding = await settings_service.branding(user.tenant_id)
        _, word_layout_key = await settings_service.report_word_layout(user.tenant_id)
        content = service.report_docx(item, branding=branding, layout=word_layout_key)
        media_type = (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        )
        suffix = "docx"
    elif format == "pdf":
        branding = await SettingsService(session).branding(user.tenant_id)
        content = service.report_pdf(item, branding=branding)
        media_type = "application/pdf"
        suffix = "pdf"
    else:
        content = service.report_markdown(item)
        media_type = "text/markdown; charset=utf-8"
        suffix = "md"
    await record_audit(
        session,
        event="dpia_report_exported",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "assessment_id": item.id,
            "risk_level": item.risk_level,
            "format": suffix,
        },
    )
    filename = quote(f"DPIA-{item.title}.{suffix}")
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )
