from fastapi import APIRouter, Request

from idca.api.deps import (
    SessionDep,
    SettingsReadUser,
    SettingsWriteUser,
    audit_context,
)
from idca.api.schemas import ApiResponse, ReportSettingsRead, ReportSettingsUpdate
from idca.domains.settings.service import SettingsService
from idca.platform.audit import record_audit
from idca.platform.models import TenantSettings

router = APIRouter(prefix="/settings", tags=["settings"])


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


def _read(row: TenantSettings) -> ReportSettingsRead:
    # 未落库的配置对象取不到列默认值，统一按空值处理
    return ReportSettingsRead(
        report_org_name=row.report_org_name or "",
        report_title=row.report_title or "",
        report_confidential=row.report_confidential or "",
        default_template=row.default_template or "standard",
        template_branding=row.report_template_branding or {},
        updated_by=row.updated_by or "",
        updated_at=row.updated_at,
    )


@router.get("/report", response_model=ApiResponse[ReportSettingsRead])
async def read_report_settings(
    request: Request, session: SessionDep, user: SettingsReadUser
) -> ApiResponse[ReportSettingsRead]:
    """读取报告配置的生效值；租户未配置时与全局配置一致。"""
    service = SettingsService(session)
    row = await service.get_report(user.tenant_id)
    branding = await service.branding(user.tenant_id)
    data = _read(row)
    # 生效值：租户留空的项由全局配置补齐，页面据此展示真正会写进报告的内容
    data.report_org_name = branding.org_name
    data.report_title = branding.title
    data.report_confidential = branding.confidential
    return ApiResponse(data=data, trace_id=_trace(request))


@router.put("/report", response_model=ApiResponse[ReportSettingsRead])
async def update_report_settings(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: ReportSettingsUpdate,
) -> ApiResponse[ReportSettingsRead]:
    service = SettingsService(session)
    row = await service.update_report(
        user.tenant_id,
        user.email,
        report_org_name=payload.report_org_name,
        report_title=payload.report_title,
        report_confidential=payload.report_confidential,
        default_template=payload.default_template,
        template_branding={
            name: item.model_dump() for name, item in payload.template_branding.items()
        },
    )
    branding = await service.branding(user.tenant_id)
    data = _read(row)
    data.report_org_name = branding.org_name
    data.report_title = branding.title
    data.report_confidential = branding.confidential
    await record_audit(
        session,
        event="settings_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            # 只记录是否覆盖，避免把客户自由文本整体写进审计
            "report_org_name": payload.report_org_name.strip(),
            "report_title": payload.report_title.strip(),
            "default_template": payload.default_template,
            "confidential_overridden": bool(payload.report_confidential.strip()),
            "template_overrides": sorted(
                name
                for name, item in payload.template_branding.items()
                if item.title.strip() or item.confidential.strip()
            ),
        },
    )
    return ApiResponse(data=data, trace_id=_trace(request))
