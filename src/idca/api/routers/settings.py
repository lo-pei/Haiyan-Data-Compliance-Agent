from fastapi import APIRouter, Query, Request

from idca.api.deps import (
    SessionDep,
    SettingsReadUser,
    SettingsWriteUser,
    audit_context,
)
from idca.api.schemas import (
    ApiResponse,
    ApprovalGroupItem,
    ApprovalGroupsRead,
    ApprovalGroupsUpdate,
    AttachmentLimitsRead,
    AttachmentLimitsUpdate,
    ClassificationMatrixRead,
    ClassificationRestorePreviewRead,
    ClassificationRuleChange,
    ClassificationRuleTestRead,
    ClassificationRuleTestRequest,
    ClassificationRuleVersionPage,
    ClassificationRuleVersionRead,
    ClassificationSettingsRead,
    ClassificationSettingsUpdate,
    IncidentEmailTemplate,
    IncidentEmailTemplatePreviewRead,
    IncidentEmailTemplatePreviewRequest,
    IncidentEmailTemplateRead,
    IncidentEmailTemplateTestRead,
    IncidentEmailTemplateTestRequest,
    IncidentEmailTemplateUpdate,
    LawApproversRead,
    LawApproversUpdate,
    RemediationAlertRecipientsRead,
    RemediationAlertRecipientsUpdate,
    RemediationApproversRead,
    RemediationApproversUpdate,
    RemediationEmailTemplatePreviewRead,
    RemediationEmailTemplatePreviewRequest,
    RemediationEmailTemplatesRead,
    RemediationEmailTemplatesUpdate,
    RemediationEmailTemplateTestRead,
    RemediationEmailTemplateTestRequest,
    RemediationReopenApprovalRead,
    RemediationReopenApprovalUpdate,
    RemediationReopenLimitRead,
    RemediationReopenLimitUpdate,
    ReportCoverItem,
    ReportCoverRead,
    ReportCoverUpdate,
    ReportSettingsRead,
    ReportSettingsUpdate,
    ReportWordLayoutOption,
    ReportWordLayoutRead,
    ReportWordLayoutUpdate,
)
from idca.domains.compliance.incident_alerts import (
    DEFAULT_EMAIL_BODY,
    DEFAULT_EMAIL_SUBJECT,
    EMAIL_TEMPLATE_PLACEHOLDERS,
    MAX_EMAIL_BODY_LENGTH,
    MAX_EMAIL_SUBJECT_LENGTH,
    build_email,
    template_fields,
    test_payload,
)
from idca.domains.compliance.remediation import MAX_APPROVERS
from idca.domains.compliance.remediation_alerts import MAX_ALERT_RECIPIENTS
from idca.domains.law.updates import MAX_LAW_APPROVER_CODES
from idca.domains.reviews.report import WORD_LAYOUTS
from idca.domains.settings.service import (
    MAX_APPROVAL_GROUPS,
    MAX_COVER_NOTE,
    MAX_COVER_RECIPIENT,
    SettingsService,
)
from idca.knowledge.classification import (
    available_matrices,
    classify_preview,
    matrix_info,
)
from idca.platform import email as email_channel
from idca.platform.audit import record_audit
from idca.platform.config import get_settings
from idca.platform.email import (
    MAX_TEMPLATE_BODY_LENGTH,
    MAX_TEMPLATE_SUBJECT_LENGTH,
    TEMPLATE_EVENTS,
    TEMPLATE_PLACEHOLDERS,
    email_content,
    template_sample_payload,
    validate_email_template,
)
from idca.platform.errors import InvalidPayloadError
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


def _classification_read(
    matrix_id: str, row: TenantSettings, custom_rules: list[dict] | None = None
) -> ClassificationSettingsRead:
    info = matrix_info(matrix_id)
    return ClassificationSettingsRead(
        matrix=matrix_id,
        name=info["name"],
        standard=info["standard"],
        description=info["description"],
        version=info["version"],
        templates=[ClassificationMatrixRead(**item) for item in available_matrices()],
        custom_rules=custom_rules or [],
        updated_by=row.updated_by or "",
        updated_at=row.updated_at,
    )


@router.get("/classification", response_model=ApiResponse[ClassificationSettingsRead])
async def read_classification_settings(
    request: Request, session: SessionDep, user: SettingsReadUser
) -> ApiResponse[ClassificationSettingsRead]:
    """读取当前租户使用的分级矩阵与全部内置模板。"""
    service = SettingsService(session)
    matrix_id = await service.classification_matrix(user.tenant_id)
    custom_rules = await service.classification_custom_rules(user.tenant_id)
    row = await service.get_report(user.tenant_id)
    return ApiResponse(
        data=_classification_read(matrix_id, row, custom_rules), trace_id=_trace(request)
    )


@router.put("/classification", response_model=ApiResponse[ClassificationSettingsRead])
async def update_classification_settings(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: ClassificationSettingsUpdate,
) -> ApiResponse[ClassificationSettingsRead]:
    """切换分级矩阵、保存自定义规则；只影响之后的导入/同步，已有数据需重新识别。"""
    service = SettingsService(session)
    previous = await service.classification_matrix(user.tenant_id)
    matrix_id, custom_rules = await service.update_classification(
        user.tenant_id,
        user.email,
        payload.matrix,
        [rule.model_dump() for rule in payload.custom_rules]
        if payload.custom_rules is not None
        else None,
        actor_id=user.id,
    )
    row = await service.get_report(user.tenant_id)
    await record_audit(
        session,
        event="classification_matrix_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "matrix": matrix_id,
            "previous": previous,
            "custom_rule_count": len(custom_rules),
            "custom_rule_ids": [rule.get("id", "") for rule in custom_rules][:20],
        },
    )
    return ApiResponse(
        data=_classification_read(matrix_id, row, custom_rules), trace_id=_trace(request)
    )


@router.get(
    "/classification/history",
    response_model=ApiResponse[ClassificationRuleVersionPage],
)
async def list_classification_rule_history(
    request: Request,
    session: SessionDep,
    user: SettingsReadUser,
    limit: int = Query(default=10, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
) -> ApiResponse[ClassificationRuleVersionPage]:
    """自定义规则的保存历史：每次内容变化一版，时间倒序；不含完整规则快照。"""
    rows, total = await SettingsService(session).classification_rule_versions(
        user.tenant_id, limit=limit, offset=offset
    )
    page = ClassificationRuleVersionPage(
        items=[
            ClassificationRuleVersionRead(
                version=row.version,
                matrix_id=row.matrix_id or "",
                rule_count=len(row.rules or []),
                changes=[ClassificationRuleChange(**item) for item in row.changes or []],
                actor_email=row.actor_email or "",
                created_at=row.created_at,
            )
            for row in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(data=page, trace_id=_trace(request))


@router.get(
    "/classification/history/{version}/preview",
    response_model=ApiResponse[ClassificationRestorePreviewRead],
)
async def preview_classification_rule_version(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    version: int,
) -> ApiResponse[ClassificationRestorePreviewRead]:
    """恢复预览：当前规则与目标版本快照的差异，不写数据、不改配置。"""
    data = await SettingsService(session).preview_classification_restore(
        user.tenant_id, version
    )
    return ApiResponse(
        data=ClassificationRestorePreviewRead(**data), trace_id=_trace(request)
    )


@router.post(
    "/classification/history/{version}/restore",
    response_model=ApiResponse[ClassificationSettingsRead],
)
async def restore_classification_rules(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    version: int,
) -> ApiResponse[ClassificationSettingsRead]:
    """恢复到某一版自定义规则；恢复动作按一次新变更留档并写审计。"""
    service = SettingsService(session)
    matrix_id, custom_rules = await service.restore_classification_rules(
        user.tenant_id, user.email, version, actor_id=user.id
    )
    row = await service.get_report(user.tenant_id)
    await record_audit(
        session,
        event="classification_rules_restored",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "restored_version": version,
            "matrix": matrix_id,
            "custom_rule_count": len(custom_rules),
            "custom_rule_ids": [rule.get("id", "") for rule in custom_rules][:20],
        },
    )
    return ApiResponse(
        data=_classification_read(matrix_id, row, custom_rules), trace_id=_trace(request)
    )


@router.post(
    "/classification/test",
    response_model=ApiResponse[ClassificationRuleTestRead],
)
async def test_classification_rule(
    request: Request,
    session: SessionDep,
    user: SettingsReadUser,
    payload: ClassificationRuleTestRequest,
) -> ApiResponse[ClassificationRuleTestRead]:
    """按当前租户已保存的规则试跑一次识别，只读不写库。"""
    service = SettingsService(session)
    matrix_id = await service.classification_matrix(user.tenant_id)
    custom_rules = await service.classification_custom_rules(user.tenant_id)
    data = ClassificationRuleTestRead(
        **classify_preview(
            payload.name,
            payload.comment,
            payload.sample,
            matrix_id=matrix_id,
            custom_rule_items=custom_rules,
        )
    )
    return ApiResponse(data=data, trace_id=_trace(request))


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
            "section": "report",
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


async def _limits_read(
    service: SettingsService, tenant_id: str
) -> AttachmentLimitsRead:
    row = await service.get_report(tenant_id)
    quota, limit, effective_quota, effective_limit = await service.attachment_limits(
        tenant_id
    )
    defaults = get_settings()
    return AttachmentLimitsRead(
        quota_mb=quota,
        limit=limit,
        effective_quota_mb=effective_quota,
        effective_limit=effective_limit,
        global_quota_mb=defaults.remediation_attachment_quota_mb,
        global_limit=defaults.remediation_attachment_limit,
        updated_by=row.updated_by or "",
        updated_at=row.updated_at,
    )


@router.get("/attachments", response_model=ApiResponse[AttachmentLimitsRead])
async def read_attachment_limits(
    request: Request, session: SessionDep, user: SettingsReadUser
) -> ApiResponse[AttachmentLimitsRead]:
    """读取整改附件上限：未覆盖的项回落全局部署配置。"""
    service = SettingsService(session)
    data = await _limits_read(service, user.tenant_id)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.put("/attachments", response_model=ApiResponse[AttachmentLimitsRead])
async def update_attachment_limits(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: AttachmentLimitsUpdate,
) -> ApiResponse[AttachmentLimitsRead]:
    """保存整改附件上限；留空表示清除覆盖，0 表示不限制。"""
    service = SettingsService(session)
    await service.update_attachment_limits(
        user.tenant_id,
        user.email,
        quota_mb=payload.quota_mb,
        limit=payload.limit,
    )
    data = await _limits_read(service, user.tenant_id)
    await record_audit(
        session,
        event="settings_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "section": "attachments",
            "quota_mb": payload.quota_mb,
            "limit": payload.limit,
            "quota_overridden": payload.quota_mb is not None,
            "limit_overridden": payload.limit is not None,
        },
    )
    return ApiResponse(data=data, trace_id=_trace(request))


async def _approvers_read(
    service: SettingsService, tenant_id: str
) -> RemediationApproversRead:
    row = await service.get_report(tenant_id)
    override, effective, global_map = await service.remediation_approvers(tenant_id)
    return RemediationApproversRead(
        by_severity=override,
        effective_by_severity=effective,
        global_by_severity=global_map,
        max_approvers=MAX_APPROVERS,
        updated_by=row.updated_by or "",
        updated_at=row.updated_at,
    )


@router.get(
    "/remediation-approvers", response_model=ApiResponse[RemediationApproversRead]
)
async def read_remediation_approvers(
    request: Request, session: SessionDep, user: SettingsReadUser
) -> ApiResponse[RemediationApproversRead]:
    """读取自动会签人：`by_severity` 为空表示未覆盖、创建任务时回落全局配置。"""
    service = SettingsService(session)
    data = await _approvers_read(service, user.tenant_id)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.put(
    "/remediation-approvers", response_model=ApiResponse[RemediationApproversRead]
)
async def update_remediation_approvers(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: RemediationApproversUpdate,
) -> ApiResponse[RemediationApproversRead]:
    """保存自动会签人；整表替换，留空档位（或整体空值）表示该档不自动带出、回落全局。"""
    service = SettingsService(session)
    await service.update_remediation_approvers(
        user.tenant_id,
        user.email,
        by_severity=payload.by_severity,
    )
    data = await _approvers_read(service, user.tenant_id)
    await record_audit(
        session,
        event="settings_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "section": "remediation_approvers",
            "overridden": payload.by_severity is not None,
            "counts": {
                severity: len(emails)
                for severity, emails in (data.by_severity or {}).items()
            },
        },
    )
    return ApiResponse(data=data, trace_id=_trace(request))


async def _law_approvers_read(
    service: SettingsService, tenant_id: str
) -> LawApproversRead:
    row = await service.get_report(tenant_id)
    override, effective = await service.law_approvers(tenant_id)
    return LawApproversRead(
        by_law=override,
        effective_by_law=effective,
        max_approvers=MAX_APPROVERS,
        max_laws=MAX_LAW_APPROVER_CODES,
        updated_by=row.updated_by or "",
        updated_at=row.updated_at,
    )


@router.get("/law-approvers", response_model=ApiResponse[LawApproversRead])
async def read_law_approvers(
    request: Request, session: SessionDep, user: SettingsReadUser
) -> ApiResponse[LawApproversRead]:
    """读取法规更新会签人：按法规代码映射，`"*"` 为默认组。"""
    service = SettingsService(session)
    data = await _law_approvers_read(service, user.tenant_id)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.put("/law-approvers", response_model=ApiResponse[LawApproversRead])
async def update_law_approvers(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: LawApproversUpdate,
) -> ApiResponse[LawApproversRead]:
    """保存法规更新会签人；整表替换，`None` 清除覆盖、提交更新单不再自动带出。"""
    service = SettingsService(session)
    try:
        await service.update_law_approvers(
            user.tenant_id, user.email, by_law=payload.by_law
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    data = await _law_approvers_read(service, user.tenant_id)
    await record_audit(
        session,
        event="settings_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "section": "law_approvers",
            "overridden": payload.by_law is not None,
            "counts": {
                code: len(emails)
                for code, emails in (data.by_law or {}).items()
            },
        },
    )
    return ApiResponse(data=data, trace_id=_trace(request))


async def _approval_groups_read(
    service: SettingsService, tenant_id: str
) -> ApprovalGroupsRead:
    row = await service.get_report(tenant_id)
    override, effective = await service.approval_groups(tenant_id)
    return ApprovalGroupsRead(
        groups=None
        if override is None
        else [ApprovalGroupItem(**group) for group in override],
        effective_groups=[ApprovalGroupItem(**group) for group in effective],
        max_groups=MAX_APPROVAL_GROUPS,
        max_members=MAX_APPROVERS,
        updated_by=row.updated_by or "",
        updated_at=row.updated_at,
    )


@router.get("/approval-groups", response_model=ApiResponse[ApprovalGroupsRead])
async def read_approval_groups(
    request: Request, session: SessionDep, user: SettingsReadUser
) -> ApiResponse[ApprovalGroupsRead]:
    """读取审批组：`groups` 为空表示未配置，创建单据时继续手填会签人即可。"""
    service = SettingsService(session)
    data = await _approval_groups_read(service, user.tenant_id)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.put("/approval-groups", response_model=ApiResponse[ApprovalGroupsRead])
async def update_approval_groups(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: ApprovalGroupsUpdate,
) -> ApiResponse[ApprovalGroupsRead]:
    """保存审批组；整表替换，`null` 表示清空。审批组只是模板，不影响已创建的单据。"""
    service = SettingsService(session)
    groups = (
        None
        if payload.groups is None
        else [group.model_dump() for group in payload.groups]
    )
    try:
        await service.update_approval_groups(
            user.tenant_id, user.email, groups=groups
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    data = await _approval_groups_read(service, user.tenant_id)
    await record_audit(
        session,
        event="settings_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "section": "approval_groups",
            "overridden": groups is not None,
            "groups": [group.name for group in data.groups or []],
            "counts": {
                group.name: len(group.members) for group in data.groups or []
            },
        },
    )
    return ApiResponse(data=data, trace_id=_trace(request))


async def _report_cover_read(
    service: SettingsService, tenant_id: str
) -> ReportCoverRead:
    row = await service.get_report(tenant_id)
    override, effective = await service.report_cover(tenant_id)
    return ReportCoverRead(
        cover=None if override is None else ReportCoverItem(**override),
        effective_cover=ReportCoverItem(**effective),
        max_recipient=MAX_COVER_RECIPIENT,
        max_note=MAX_COVER_NOTE,
        updated_by=row.updated_by or "",
        updated_at=row.updated_at,
    )


@router.get("/report-cover", response_model=ApiResponse[ReportCoverRead])
async def read_report_cover(
    request: Request, session: SessionDep, user: SettingsReadUser
) -> ApiResponse[ReportCoverRead]:
    """读取封面附加文案：`cover` 为空表示未配置，封面只显示标题与元信息。"""
    service = SettingsService(session)
    data = await _report_cover_read(service, user.tenant_id)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.put("/report-cover", response_model=ApiResponse[ReportCoverRead])
async def update_report_cover(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: ReportCoverUpdate,
) -> ApiResponse[ReportCoverRead]:
    """保存封面附加文案；`null` 或两项都为空表示清除，之后导出的报告按新文案生成封面。"""
    service = SettingsService(session)
    cover = None if payload.cover is None else payload.cover.model_dump()
    try:
        await service.update_report_cover(user.tenant_id, user.email, cover=cover)
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    data = await _report_cover_read(service, user.tenant_id)
    await record_audit(
        session,
        event="settings_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "section": "report_cover",
            "overridden": data.cover is not None,
            # 审计只记是否覆盖与长度，不记录客户自由文本
            "has_recipient": bool(data.effective_cover.recipient),
            "note_lines": len(
                [line for line in data.effective_cover.note.splitlines() if line.strip()]
            ),
            "note_chars": len(data.effective_cover.note),
        },
    )
    return ApiResponse(data=data, trace_id=_trace(request))


def _word_layout_options() -> list[ReportWordLayoutOption]:
    return [
        ReportWordLayoutOption(
            key=item.key, label=item.label, description=item.description
        )
        for item in WORD_LAYOUTS.values()
    ]


async def _report_word_layout_read(
    service: SettingsService, tenant_id: str
) -> ReportWordLayoutRead:
    row = await service.get_report(tenant_id)
    configured, effective = await service.report_word_layout(tenant_id)
    return ReportWordLayoutRead(
        layout=configured,
        effective_layout=effective,
        options=_word_layout_options(),
        updated_by=row.updated_by or "",
        updated_at=row.updated_at,
    )


@router.get(
    "/report-word-layout", response_model=ApiResponse[ReportWordLayoutRead]
)
async def read_report_word_layout(
    request: Request, session: SessionDep, user: SettingsReadUser
) -> ApiResponse[ReportWordLayoutRead]:
    """读取 Word 导出报告版式：`layout` 为空表示未配置，导出使用经典版式。"""
    service = SettingsService(session)
    data = await _report_word_layout_read(service, user.tenant_id)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.put(
    "/report-word-layout", response_model=ApiResponse[ReportWordLayoutRead]
)
async def update_report_word_layout(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: ReportWordLayoutUpdate,
) -> ApiResponse[ReportWordLayoutRead]:
    """保存 Word 版式；`null` 或空串表示清除，之后导出的 Word 报告按新版式生成。"""
    service = SettingsService(session)
    try:
        await service.update_report_word_layout(
            user.tenant_id, user.email, layout=payload.layout
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    data = await _report_word_layout_read(service, user.tenant_id)
    await record_audit(
        session,
        event="settings_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "section": "report_word_layout",
            "overridden": data.layout is not None,
            # 审计只记版式 key（内置枚举值），不涉及自由文本
            "layout": data.effective_layout,
        },
    )
    return ApiResponse(data=data, trace_id=_trace(request))


async def _alert_recipients_read(
    service: SettingsService, tenant_id: str
) -> RemediationAlertRecipientsRead:
    row = await service.get_report(tenant_id)
    override, effective, global_map = await service.remediation_alert_recipients(
        tenant_id
    )
    return RemediationAlertRecipientsRead(
        by_severity=override,
        effective_by_severity=effective,
        global_by_severity=global_map,
        max_recipients=MAX_ALERT_RECIPIENTS,
        updated_by=row.updated_by or "",
        updated_at=row.updated_at,
    )


@router.get(
    "/remediation-alert-recipients",
    response_model=ApiResponse[RemediationAlertRecipientsRead],
)
async def read_remediation_alert_recipients(
    request: Request, session: SessionDep, user: SettingsReadUser
) -> ApiResponse[RemediationAlertRecipientsRead]:
    """读取整改告警接收人：`by_severity` 为空表示未覆盖、通知时回落全局配置。"""
    service = SettingsService(session)
    data = await _alert_recipients_read(service, user.tenant_id)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.put(
    "/remediation-alert-recipients",
    response_model=ApiResponse[RemediationAlertRecipientsRead],
)
async def update_remediation_alert_recipients(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: RemediationAlertRecipientsUpdate,
) -> ApiResponse[RemediationAlertRecipientsRead]:
    """保存整改告警接收人；整表替换，留空档位（或整体空值）表示该档不接收通知、不回落全局。"""
    service = SettingsService(session)
    await service.update_remediation_alert_recipients(
        user.tenant_id,
        user.email,
        by_severity=payload.by_severity,
    )
    data = await _alert_recipients_read(service, user.tenant_id)
    await record_audit(
        session,
        event="settings_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "section": "remediation_alert_recipients",
            "overridden": payload.by_severity is not None,
            "counts": {
                severity: len(emails)
                for severity, emails in (data.by_severity or {}).items()
            },
        },
    )
    return ApiResponse(data=data, trace_id=_trace(request))


async def _reopen_limit_read(
    service: SettingsService, tenant_id: str
) -> RemediationReopenLimitRead:
    row = await service.get_report(tenant_id)
    limit, effective, global_limit = await service.remediation_reopen_limit(tenant_id)
    return RemediationReopenLimitRead(
        limit=limit,
        effective_limit=effective,
        global_limit=global_limit,
        updated_by=row.updated_by or "",
        updated_at=row.updated_at,
    )


@router.get(
    "/remediation-reopen", response_model=ApiResponse[RemediationReopenLimitRead]
)
async def read_remediation_reopen_limit(
    request: Request, session: SessionDep, user: SettingsReadUser
) -> ApiResponse[RemediationReopenLimitRead]:
    """读取整改任务重开次数上限：`limit` 为空表示未覆盖、回落全局；0 表示不限制。"""
    service = SettingsService(session)
    data = await _reopen_limit_read(service, user.tenant_id)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.put(
    "/remediation-reopen", response_model=ApiResponse[RemediationReopenLimitRead]
)
async def update_remediation_reopen_limit(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: RemediationReopenLimitUpdate,
) -> ApiResponse[RemediationReopenLimitRead]:
    """保存整改任务重开次数上限；留空表示清除覆盖、回落全局配置。"""
    service = SettingsService(session)
    await service.update_remediation_reopen_limit(
        user.tenant_id, user.email, limit=payload.limit
    )
    data = await _reopen_limit_read(service, user.tenant_id)
    await record_audit(
        session,
        event="settings_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "section": "remediation_reopen",
            "limit": payload.limit,
            "overridden": payload.limit is not None,
        },
    )
    return ApiResponse(data=data, trace_id=_trace(request))


async def _reopen_approval_read(
    service: SettingsService, tenant_id: str
) -> RemediationReopenApprovalRead:
    row = await service.get_report(tenant_id)
    required, effective, global_required = await service.remediation_reopen_approval(
        tenant_id
    )
    return RemediationReopenApprovalRead(
        required=required,
        effective=effective,
        global_required=global_required,
        updated_by=row.updated_by or "",
        updated_at=row.updated_at,
    )


@router.get(
    "/remediation-reopen-approval",
    response_model=ApiResponse[RemediationReopenApprovalRead],
)
async def read_remediation_reopen_approval(
    request: Request, session: SessionDep, user: SettingsReadUser
) -> ApiResponse[RemediationReopenApprovalRead]:
    """读取重开审批开关：`required` 为空表示未覆盖、回落全局配置。"""
    service = SettingsService(session)
    data = await _reopen_approval_read(service, user.tenant_id)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.put(
    "/remediation-reopen-approval",
    response_model=ApiResponse[RemediationReopenApprovalRead],
)
async def update_remediation_reopen_approval(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: RemediationReopenApprovalUpdate,
) -> ApiResponse[RemediationReopenApprovalRead]:
    """保存重开审批开关；留空表示清除覆盖、回落全局配置。"""
    service = SettingsService(session)
    await service.update_remediation_reopen_approval(
        user.tenant_id, user.email, required=payload.required
    )
    data = await _reopen_approval_read(service, user.tenant_id)
    await record_audit(
        session,
        event="settings_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "section": "remediation_reopen_approval",
            "required": payload.required,
            "overridden": payload.required is not None,
        },
    )
    return ApiResponse(data=data, trace_id=_trace(request))


async def _email_templates_read(
    service: SettingsService, tenant_id: str
) -> RemediationEmailTemplatesRead:
    row = await service.get_report(tenant_id)
    templates, effective, defaults = await service.remediation_email_templates(
        tenant_id
    )
    return RemediationEmailTemplatesRead(
        templates=templates,
        effective=effective,
        defaults=defaults,
        events=list(TEMPLATE_EVENTS),
        placeholders={
            event: list(items) for event, items in TEMPLATE_PLACEHOLDERS.items()
        },
        max_subject_length=MAX_TEMPLATE_SUBJECT_LENGTH,
        max_body_length=MAX_TEMPLATE_BODY_LENGTH,
        updated_by=row.updated_by or "",
        updated_at=row.updated_at,
    )


@router.get(
    "/remediation-email-templates",
    response_model=ApiResponse[RemediationEmailTemplatesRead],
)
async def read_remediation_email_templates(
    request: Request, session: SessionDep, user: SettingsReadUser
) -> ApiResponse[RemediationEmailTemplatesRead]:
    """读取整改通知邮件模板：`templates` 为空表示未覆盖、邮件按内置默认模板渲染。"""
    service = SettingsService(session)
    data = await _email_templates_read(service, user.tenant_id)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.put(
    "/remediation-email-templates",
    response_model=ApiResponse[RemediationEmailTemplatesRead],
)
async def update_remediation_email_templates(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: RemediationEmailTemplatesUpdate,
) -> ApiResponse[RemediationEmailTemplatesRead]:
    """保存整改通知邮件模板；整体留空（null）表示清除覆盖、回落内置默认模板。"""
    service = SettingsService(session)
    templates = (
        None
        if payload.templates is None
        else {
            event: {"subject": template.subject, "body": template.body}
            for event, template in payload.templates.items()
        }
    )
    await service.update_remediation_email_templates(
        user.tenant_id, user.email, templates=templates
    )
    data = await _email_templates_read(service, user.tenant_id)
    await record_audit(
        session,
        event="settings_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "section": "remediation_email_templates",
            "overridden": templates is not None,
            "events": sorted(templates or {}),
        },
    )
    return ApiResponse(data=data, trace_id=_trace(request))


def _render_remediation_template(
    event: str, subject: str, body: str
) -> tuple[str, str]:
    """校验并渲染整改模板草稿：事件未知或占位符越界转 422。"""
    try:
        validate_email_template(event, subject, body)
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    return email_content(
        template_sample_payload(event),
        {event: {"subject": subject, "body": body}},
    )


@router.post(
    "/remediation-email-templates/preview",
    response_model=ApiResponse[RemediationEmailTemplatePreviewRead],
)
async def preview_remediation_email_template(
    request: Request,
    user: SettingsWriteUser,
    payload: RemediationEmailTemplatePreviewRequest,
) -> ApiResponse[RemediationEmailTemplatePreviewRead]:
    """用固定样例任务渲染模板草稿：只返回预览，不保存、不发送、不写审计。"""
    subject, body = _render_remediation_template(
        payload.event.strip(), payload.subject, payload.body
    )
    return ApiResponse(
        data=RemediationEmailTemplatePreviewRead(subject=subject, body=body),
        trace_id=_trace(request),
    )


@router.post(
    "/remediation-email-templates/test",
    response_model=ApiResponse[RemediationEmailTemplateTestRead],
)
async def test_remediation_email_template(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: RemediationEmailTemplateTestRequest,
) -> ApiResponse[RemediationEmailTemplateTestRead]:
    """用当前生效模板向指定邮箱发送样例邮件，便于核对渲染效果。"""
    event = payload.event.strip()
    if event not in TEMPLATE_EVENTS:
        raise InvalidPayloadError("不支持的邮件模板事件")
    to = payload.to.strip()
    if "@" not in to:
        raise InvalidPayloadError("请输入有效的收件人邮箱")
    service = SettingsService(session)
    _, effective, _ = await service.remediation_email_templates(user.tenant_id)
    template = effective.get(event)
    subject, body = email_content(
        template_sample_payload(event),
        {event: template} if template else {},
    )
    delivered, error = await email_channel.send_email([to], subject, body)
    await record_audit(
        session,
        event="remediation_template_test_sent",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "event": event,
            "to": to,
            "delivered": delivered,
            "error": error[:200],
        },
    )
    return ApiResponse(
        data=RemediationEmailTemplateTestRead(delivered=delivered, error=error),
        trace_id=_trace(request),
    )


def _validate_incident_email_template(template: IncidentEmailTemplate) -> None:
    """校验安全事件邮件模板占位符：只允许 {{name}} 白名单字段。"""
    for text in (template.subject, template.body):
        for field in template_fields(text):
            if field not in EMAIL_TEMPLATE_PLACEHOLDERS:
                raise InvalidPayloadError(f"未知占位符：{{{{{field}}}}}")


async def _incident_email_template_read(
    service: SettingsService, tenant_id: str
) -> IncidentEmailTemplateRead:
    row = await service.get_report(tenant_id)
    template, effective = await service.incident_email_template(tenant_id)
    defaults = {"subject": DEFAULT_EMAIL_SUBJECT, "body": DEFAULT_EMAIL_BODY}
    return IncidentEmailTemplateRead(
        template=IncidentEmailTemplate(**template) if template else None,
        effective=IncidentEmailTemplate(**effective),
        defaults=IncidentEmailTemplate(**defaults),
        placeholders=list(EMAIL_TEMPLATE_PLACEHOLDERS),
        max_subject_length=MAX_EMAIL_SUBJECT_LENGTH,
        max_body_length=MAX_EMAIL_BODY_LENGTH,
        updated_by=row.updated_by or "",
        updated_at=row.updated_at,
    )


@router.get(
    "/incident-email-template",
    response_model=ApiResponse[IncidentEmailTemplateRead],
)
async def read_incident_email_template(
    request: Request, session: SessionDep, user: SettingsReadUser
) -> ApiResponse[IncidentEmailTemplateRead]:
    """读取安全事件通知邮件模板；`template` 为空表示未覆盖、按内置默认渲染。"""
    service = SettingsService(session)
    data = await _incident_email_template_read(service, user.tenant_id)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.put(
    "/incident-email-template",
    response_model=ApiResponse[IncidentEmailTemplateRead],
)
async def update_incident_email_template(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: IncidentEmailTemplateUpdate,
) -> ApiResponse[IncidentEmailTemplateRead]:
    """保存安全事件通知邮件模板；`template=null` 表示清除覆盖、回落内置默认。"""
    if payload.template is not None:
        _validate_incident_email_template(payload.template)
    service = SettingsService(session)
    template = (
        None
        if payload.template is None
        else {"subject": payload.template.subject, "body": payload.template.body}
    )
    await service.update_incident_email_template(
        user.tenant_id, user.email, template=template
    )
    data = await _incident_email_template_read(service, user.tenant_id)
    await record_audit(
        session,
        event="settings_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "section": "incident_email_template",
            "overridden": template is not None,
        },
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post(
    "/incident-email-template/test",
    response_model=ApiResponse[IncidentEmailTemplateTestRead],
)
async def test_incident_email_template(
    request: Request,
    session: SessionDep,
    user: SettingsWriteUser,
    payload: IncidentEmailTemplateTestRequest,
) -> ApiResponse[IncidentEmailTemplateTestRead]:
    """用当前生效模板向指定邮箱发送测试邮件，便于核对渲染效果。"""
    to = payload.to.strip()
    if "@" not in to:
        raise InvalidPayloadError("请输入有效的收件人邮箱")
    service = SettingsService(session)
    _, template = await service.incident_email_template(user.tenant_id)
    subject, body = build_email(test_payload(), template)
    delivered, error = await email_channel.send_email([to], subject, body)
    await record_audit(
        session,
        event="incident_template_test_sent",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"to": to, "delivered": delivered, "error": error[:200]},
    )
    return ApiResponse(
        data=IncidentEmailTemplateTestRead(delivered=delivered, error=error),
        trace_id=_trace(request),
    )


@router.post(
    "/incident-email-template/preview",
    response_model=ApiResponse[IncidentEmailTemplatePreviewRead],
)
async def preview_incident_email_template(
    request: Request,
    user: SettingsWriteUser,
    payload: IncidentEmailTemplatePreviewRequest,
) -> ApiResponse[IncidentEmailTemplatePreviewRead]:
    """用固定样例事件渲染模板草稿：只返回预览，不保存、不发送、不写审计。"""
    _validate_incident_email_template(payload)
    subject, body = build_email(
        test_payload(), {"subject": payload.subject, "body": payload.body}
    )
    return ApiResponse(
        data=IncidentEmailTemplatePreviewRead(subject=subject, body=body),
        trace_id=_trace(request),
    )
