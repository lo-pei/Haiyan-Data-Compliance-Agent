from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Query, Request, Response

from idca.api.deps import SessionDep, WorkflowReadUser, WorkflowWriteUser, audit_context
from idca.api.schemas import (
    ApiResponse,
    CrossBorderCompareRead,
    CrossBorderCreate,
    CrossBorderExemptionRead,
    CrossBorderPage,
    CrossBorderQuestion,
    CrossBorderRead,
    CrossBorderTemplateRead,
)
from idca.domains.compliance import cross_border as service
from idca.domains.settings.service import SettingsService
from idca.knowledge import cross_border as kb
from idca.platform.audit import record_audit
from idca.platform.errors import InvalidPayloadError, NotFoundError

router = APIRouter(prefix="/cross-border", tags=["cross-border"])


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


@router.get("/template", response_model=ApiResponse[CrossBorderTemplateRead])
async def get_template(
    request: Request, user: WorkflowReadUser
) -> ApiResponse[CrossBorderTemplateRead]:
    """出境评估问卷：问题、选项、豁免情形与版本，前端据此渲染。"""
    return ApiResponse(
        data=CrossBorderTemplateRead(
            questionnaire_version=kb.QUESTIONNAIRE_VERSION,
            rule_version=kb.RULE_VERSION,
            questions=[
                CrossBorderQuestion.model_validate(question) for question in kb.QUESTIONS
            ],
            exemptions=[
                CrossBorderExemptionRead.model_validate(item) for item in kb.EXEMPTIONS
            ],
        ),
        trace_id=_trace(request),
    )


@router.post("", response_model=ApiResponse[CrossBorderRead], status_code=201)
async def create_assessment(
    request: Request,
    session: SessionDep,
    user: WorkflowWriteUser,
    payload: CrossBorderCreate,
) -> ApiResponse[CrossBorderRead]:
    """提交出境评估：严格校验答案，按规则表判定路径并列出义务与缺项；可基于上一次评估再评估。"""
    try:
        item = await service.create_assessment(
            session,
            tenant_id=user.tenant_id,
            created_by=user.email,
            title=payload.title,
            answers=payload.answers,
            previous_id=payload.previous_id,
        )
    except LookupError as exc:
        raise NotFoundError(str(exc)) from exc
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc

    exemptions = payload.answers.get("exemptions") or []
    await record_audit(
        session,
        event="cross_border_created",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "assessment_id": item.id,
            "route": item.route,
            "status": item.status,
            "missing": len(item.missing or []),
            "exemptions": len(exemptions) if isinstance(exemptions, list) else 0,
            "non_sensitive_volume": payload.answers.get("non_sensitive_volume", ""),
            "has_important_data": payload.answers.get("has_important_data", ""),
            "version": item.version,
            "previous_id": item.previous_id,
        },
    )
    return ApiResponse(data=CrossBorderRead.model_validate(item), trace_id=_trace(request))


@router.get("", response_model=ApiResponse[CrossBorderPage])
async def list_assessments(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    status: Annotated[str | None, Query(pattern="^(completed|draft)$")] = None,
    route: Annotated[
        str | None,
        Query(
            pattern=(
                "^(security_assessment|standard_contract_or_certification"
                "|exempt|boundary)$"
            )
        ),
    ] = None,
) -> ApiResponse[CrossBorderPage]:
    items, total = await service.list_assessments(
        session,
        user.tenant_id,
        limit=limit,
        offset=offset,
        status=status,
        route=route,
    )
    return ApiResponse(
        data=CrossBorderPage(
            items=[CrossBorderRead.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=_trace(request),
    )


@router.get("/{assessment_id}", response_model=ApiResponse[CrossBorderRead])
async def get_assessment(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    assessment_id: str,
) -> ApiResponse[CrossBorderRead]:
    item = await service.get_assessment(session, user.tenant_id, assessment_id)
    if item is None:
        raise NotFoundError("出境评估不存在")
    return ApiResponse(data=CrossBorderRead.model_validate(item), trace_id=_trace(request))


@router.get("/{assessment_id}/compare", response_model=ApiResponse[CrossBorderCompareRead])
async def compare_assessment(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    assessment_id: str,
    with_id: Annotated[str, Query(alias="with", min_length=1, max_length=36)],
) -> ApiResponse[CrossBorderCompareRead]:
    """版本对比：逐题答案差异与路径变化，基准为路径中的评估。"""
    try:
        data = await service.compare_assessments(
            session, user.tenant_id, assessment_id, with_id
        )
    except LookupError as exc:
        raise NotFoundError(str(exc)) from exc
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    return ApiResponse(
        data=CrossBorderCompareRead(**data), trace_id=_trace(request)
    )


@router.get("/{assessment_id}/report")
async def export_report(
    request: Request,
    session: SessionDep,
    user: WorkflowReadUser,
    assessment_id: str,
    format: Annotated[str, Query(pattern="^(md|docx|pdf)$")] = "md",
) -> Response:
    """导出出境评估报告：Markdown、Word 或 PDF，并写审计。"""
    item = await service.get_assessment(session, user.tenant_id, assessment_id)
    if item is None:
        raise NotFoundError("出境评估不存在")

    if format == "docx":
        settings_service = SettingsService(session)
        branding = await settings_service.branding(user.tenant_id)
        _, layout = await settings_service.report_word_layout(user.tenant_id)
        content = service.report_docx(item, branding=branding, layout=layout)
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
        content = service.report_markdown(item).encode("utf-8")
        media_type = "text/markdown; charset=utf-8"
        suffix = "md"

    await record_audit(
        session,
        event="cross_border_report_exported",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"assessment_id": item.id, "format": format, "route": item.route},
    )
    filename = f"{item.title[:40]}-数据出境评估报告.{suffix}"
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"
        },
    )