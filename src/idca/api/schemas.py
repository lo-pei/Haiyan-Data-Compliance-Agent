import re
from datetime import UTC, datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from idca.platform.email import (
    MAX_TEMPLATE_BODY_LENGTH,
    MAX_TEMPLATE_SUBJECT_LENGTH,
    validate_email_template,
)
from idca.platform.models import User

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    """统一响应包，错误同样使用该结构。"""

    code: int = 0
    message: str = "ok"
    data: T | None = None
    trace_id: str = ""


class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    tenant_id: str
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    status: str
    declared_scope: str = "auto"
    page_count: int
    char_count: int
    error: str | None = None
    created_at: datetime


class SegmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    index: int
    heading: str
    text: str
    char_start: int
    char_end: int


class HealthRead(BaseModel):
    status: str
    version: str
    edition: str
    env: str


class LoginRequest(BaseModel):
    email: str
    password: str


class UserRead(BaseModel):
    id: str
    tenant_id: str
    email: str
    display_name: str
    roles: list[str]
    is_superuser: bool
    # 账号资料扩展（CR-356）：头像 data URL、绑定手机号 / 微信（未验证的自述信息）
    avatar: str = ""
    phone: str = ""
    wechat: str = ""

    @classmethod
    def from_user(cls, user: User) -> "UserRead":
        return cls(
            id=user.id,
            tenant_id=user.tenant_id,
            email=user.email,
            display_name=user.display_name,
            roles=[role.code for role in user.roles],
            is_superuser=user.is_superuser,
            avatar=user.avatar or "",
            phone=user.phone or "",
            wechat=user.wechat or "",
        )


class TokenRead(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserRead


class ChangePasswordRequest(BaseModel):
    """修改自己的密码：需提供当前密码（CR-331）。"""

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


class AccountDeleteRequest(BaseModel):
    """删除自己的账号：需当前密码 + 明确确认短语（个人信息删除权）。"""

    password: str = Field(min_length=1, max_length=128)
    confirm_text: str = Field(min_length=1, max_length=32)


class ProfileUpdateRequest(BaseModel):
    """更新自己的资料（CR-331/CR-356）：全部可选，仅更新显式传入的字段。"""

    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    email: str | None = Field(default=None, min_length=3, max_length=255)
    phone: str | None = Field(default=None, max_length=30)
    wechat: str | None = Field(default=None, max_length=60)


class AvatarUpdateRequest(BaseModel):
    """上传头像：data URL（data:image/(png|jpeg|webp);base64,…），解码后 ≤200KB（CR-356）。"""

    avatar: str = Field(min_length=1, max_length=400_000)


class AccountQuotaRead(BaseModel):
    """账号当日额度：优化提示词的每日上限 / 已用 / 剩余（剩余 -1 表示不限额）（CR-356）。"""

    optimize_daily_quota: int = 0
    optimize_used_today: int = 0
    optimize_remaining: int = -1


class AssistantPrefsRead(BaseModel):
    """账号级「助手偏好」：优化提示词时注入元提示的风格依据（CR-352）。"""

    persona_prompt: str = ""
    personality: str = ""
    behavior_style: str = ""


class AssistantPrefsUpdate(BaseModel):
    """保存自己的助手偏好：三个字段均可为空串（表示清空）。"""

    persona_prompt: str = Field(default="", max_length=500)
    personality: str = Field(default="", max_length=200)
    behavior_style: str = Field(default="", max_length=200)


class RoleRead(BaseModel):
    code: str
    name: str


class AdminUserRead(BaseModel):
    id: str
    email: str
    display_name: str
    roles: list[str]
    role_names: list[str] = []
    is_superuser: bool
    is_active: bool
    is_locked: bool = False
    created_at: datetime | None = None

    @classmethod
    def from_user(
        cls, user: User, *, role_names: dict[str, str] | None = None, is_locked: bool = False
    ) -> "AdminUserRead":
        names = role_names or {}
        codes = [role.code for role in user.roles]
        return cls(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            roles=codes,
            role_names=[names.get(code, code) for code in codes],
            is_superuser=user.is_superuser,
            is_active=user.is_active,
            is_locked=is_locked,
            created_at=user.created_at,
        )


class AdminUserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    display_name: str = Field(default="", max_length=100)
    password: str = Field(min_length=1, max_length=128)
    role_codes: list[str] = Field(min_length=1, max_length=6)


class AdminUserUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=100)
    role_codes: list[str] | None = Field(default=None, max_length=6)
    is_active: bool | None = None


class PasswordResetRequest(BaseModel):
    new_password: str = Field(min_length=1, max_length=128)


class AdminUserPage(BaseModel):
    items: list[AdminUserRead] = []
    total: int = 0
    limit: int = 20
    offset: int = 0


class ReviewCreate(BaseModel):
    document_id: str


class EvidenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    quote: str
    char_start: int
    char_end: int


class FindingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    rule_id: str
    rule_name: str
    category: str
    severity: str
    law: str
    article: str
    # 引用快照：法规代码与审查时捕获的法条引用（旧数据为空串 / 空对象）
    law_code: str = ""
    citation_snapshot: dict = Field(default_factory=dict)
    source: str
    confidence: float
    suggestion: str
    conflict: bool
    semantic_reason: str
    status: str
    decision_note: str
    decided_by: str
    decided_at: datetime | None
    segment_index: int | None
    char_start: int
    char_end: int
    is_gap: bool = False
    # 由本结论生成的整改任务（读时装配，未转整改时为空串）
    remediation_task_id: str = ""
    remediation_status: str = ""
    evidences: list[EvidenceRead]


class FindingCitationCurrent(BaseModel):
    """对比接口里的现行法条：available=False 时文本字段为空，message 说明原因。"""

    available: bool = False
    law_code: str = ""
    law_name: str = ""
    article_no: str = ""
    article_text: str = ""
    topic: str = ""
    corpus_version: str = ""
    effective_date: str = ""
    source_url: str = ""
    message: str = ""


class FindingCitationRead(BaseModel):
    """审查时快照与现行法条的对比结果。"""

    snapshot: dict = Field(default_factory=dict)
    current: FindingCitationCurrent
    changed: bool | None = None
    # 发生变化的字段名，固定顺序：article_text/topic/effective_date/corpus_version/source_url
    changes: list[str] = Field(default_factory=list)
    # same / changed / snapshot_missing / current_unavailable
    status: str = "snapshot_missing"


class FindingDecisionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    review_id: str
    finding_id: str
    rule_id: str
    rule_name: str
    decision: str
    note: str
    actor_id: str
    actor_email: str
    restored_from: str = ""
    created_at: datetime


class FindingDecisionPage(BaseModel):
    items: list[FindingDecisionRead]
    total: int
    limit: int
    offset: int


class FindingDecisionRestoreBatch(BaseModel):
    """批量恢复复核历史：1–100 个决策 id，服务端去重后按传入顺序应用。"""

    decision_ids: list[str] = Field(min_length=1, max_length=100)


class ArchiveDeliveryRead(BaseModel):
    """归档投递记录：一个文件一行，成功与失败都在内。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    archive_file: str
    target_url: str
    backend: str
    status: str
    attempts: int
    bytes: int
    error: str
    created_at: datetime


class ArchiveDeliveryPage(BaseModel):
    items: list[ArchiveDeliveryRead]
    total: int
    limit: int
    offset: int


class ReviewJobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: str
    attempts: int
    progress: int = 0
    error: str | None = None
    enqueued_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    # 失败退避重排后的最早可执行时刻；为空表示立即可领取
    next_run_at: datetime | None = None


class ReviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    document_id: str
    document_filename: str
    status: str
    rule_set_version: str
    semantic_status: str
    semantic_model: str = ""
    semantic_prompt_version: str = ""
    document_profile: dict
    findings_count: int
    gap_count: int = 0
    pending_count: int
    accepted_count: int
    rejected_count: int
    error: str | None = None
    created_at: datetime
    findings: list[FindingRead]
    job: ReviewJobRead | None = None


class ReviewSummary(BaseModel):
    """轻量列表项：不返回 findings。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    document_id: str
    document_filename: str
    status: str
    rule_set_version: str
    semantic_status: str
    document_profile: dict
    findings_count: int
    gap_count: int
    pending_count: int
    accepted_count: int
    rejected_count: int
    error: str | None = None
    created_at: datetime
    job: ReviewJobRead | None = None


class ReviewPage(BaseModel):
    items: list[ReviewSummary]
    total: int
    limit: int
    offset: int


class ReportSnapshotCreate(BaseModel):
    """冻结报告请求：format 缺省 md；template 为空（None/空串）用租户默认模板。"""

    format: str = "md"
    template: str | None = None


class ReportSnapshotRead(BaseModel):
    """报告冻结版本元数据；不返回正文 content（下载端点返回保存的原始字节）。"""

    id: str
    review_id: str
    version: int
    format: str
    template: str
    template_label: str
    filename: str
    media_type: str
    sha256: str
    size_bytes: int
    created_by: str
    created_at: datetime


class ReportSnapshotPage(BaseModel):
    items: list[ReportSnapshotRead]
    total: int
    limit: int
    offset: int


class ReportExportTrendPoint(BaseModel):
    """导出趋势中的一天：UTC 日期与当日导出次数。"""

    date: str
    count: int = 0


class ReportExportAlert(BaseModel):
    """导出量告警：阈值为 0 表示未启用，始终不告警。"""

    threshold: int = 0
    count: int = 0
    triggered: bool = False


class ReviewStatsRead(BaseModel):
    total: int
    running: int
    queued: int = 0
    completed: int
    failed: int
    documents: int
    # 队列指标：近 24 小时平均等待、近 1 小时完成数、队首已等待时长（秒）
    avg_wait_seconds: float = 0.0
    throughput_1h: int = 0
    oldest_wait_seconds: int = 0
    # 报告导出指标：近 24 小时导出次数与按模板分布
    report_exports_24h: int = 0
    report_exports_by_template: dict[str, int] = Field(default_factory=dict)
    # 导出趋势：近 7 天按 UTC 自然日计数，升序，最后一条为今天
    report_exports_trend: list[ReportExportTrendPoint] = Field(default_factory=list)
    # 导出量告警：近 24 小时次数达到阈值即 triggered
    report_export_alert: ReportExportAlert = Field(default_factory=ReportExportAlert)
    # 由审查结论转出的整改任务（source=review），用于工作台看板
    remediation_total: int = 0
    remediation_open: int = 0


class BatchReviewCreate(BaseModel):
    document_ids: list[str] = Field(min_length=1, max_length=50)


class BatchReviewItem(BaseModel):
    id: str
    document_id: str
    document_filename: str
    status: str


class BatchReviewSkip(BaseModel):
    document_id: str
    reason: str


class BatchReviewResult(BaseModel):
    created: list[BatchReviewItem]
    skipped: list[BatchReviewSkip]


class FindingDecisionRequest(BaseModel):
    decision: Literal["accepted", "rejected", "pending"]
    note: str = ""


class BatchDecisionRequest(BaseModel):
    """一次复核多条风险项；上限与列表分页上限保持一致，避免单请求过大。"""

    finding_ids: list[str] = Field(min_length=1, max_length=100)
    decision: Literal["accepted", "rejected", "pending"]
    note: str = ""


class RuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    category: str
    severity: str
    law: str
    article: str
    suggestion: str


class RuleCatalogRead(BaseModel):
    version: str
    count: int
    rules: list[RuleRead]


class AuditLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    event: str
    actor_id: str
    actor_email: str
    ip: str
    user_agent: str
    trace_id: str
    detail: dict
    created_at: datetime


class AuditLogPage(BaseModel):
    items: list[AuditLogRead]
    total: int
    limit: int
    offset: int


class AuditEventCountRead(BaseModel):
    """租户内出现过的审计事件与次数（供筛选下拉）。"""

    event: str
    count: int


class OpenApiRequestLogRead(BaseModel):
    """开放接口请求级审计流水：不含请求体与查询参数，只留方法与路径。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    tenant_id: str
    key_id: str
    method: str
    path: str
    status_code: int
    duration_ms: int
    ip: str
    user_agent: str
    trace_id: str
    created_at: datetime


class OpenApiRequestLogPage(BaseModel):
    items: list[OpenApiRequestLogRead]
    total: int
    limit: int
    offset: int


class TemplateBranding(BaseModel):
    """单个报告模板的标题与保密声明覆盖；空值表示沿用租户通用配置。"""

    title: str = Field(default="", max_length=120)
    confidential: str = Field(default="", max_length=120)


class ReportSettingsRead(BaseModel):
    """报告配置的生效值：租户覆盖优先，空值已在服务端回落全局配置。"""

    report_org_name: str
    report_title: str
    report_confidential: str
    default_template: str
    # 分模板覆盖的原始值（未回落），空对象表示三套模板都沿用通用配置
    template_branding: dict[str, TemplateBranding] = Field(default_factory=dict)
    updated_by: str = ""
    updated_at: datetime | None = None


class ReportSettingsUpdate(BaseModel):
    """留空表示不覆盖，回落到全局 `IDCA_REPORT_*` 配置。"""

    report_org_name: str = Field(default="", max_length=120)
    report_title: str = Field(default="", max_length=120)
    report_confidential: str = Field(default="", max_length=120)
    default_template: Literal["standard", "executive", "audit"] = "standard"
    template_branding: dict[
        Literal["standard", "executive", "audit"], TemplateBranding
    ] = Field(default_factory=dict)


class AttachmentLimitsRead(BaseModel):
    """整改附件上限：`None` 表示未覆盖、回落全局部署配置；0 表示不限制。"""

    quota_mb: int | None = None
    limit: int | None = None
    # 生效值：覆盖优先，未覆盖的项取全局配置
    effective_quota_mb: int
    effective_limit: int
    global_quota_mb: int
    global_limit: int
    updated_by: str = ""
    updated_at: datetime | None = None


class AttachmentUsageRead(BaseModel):
    """租户整改附件用量与生效上限：`quota_mb = 0` 表示不限制（字节与占比为 None）。"""

    attachment_count: int
    used_bytes: int
    quota_mb: int
    quota_bytes: int | None = None
    limit: int
    usage_ratio: float | None = None


class AttachmentLimitsUpdate(BaseModel):
    """留空（null）表示清除覆盖、回落全局配置；0 表示不限制。"""

    quota_mb: int | None = Field(default=None, ge=0, le=102400)
    limit: int | None = Field(default=None, ge=0, le=1000)


class RemediationApproversRead(BaseModel):
    """自动会签人：`by_severity` 为租户覆盖原始值（`None` 表示未覆盖、回落全局）。"""

    by_severity: dict[str, list[str]] | None = None
    # 生效映射与全局映射固定包含 high/medium/low 三档
    effective_by_severity: dict[str, list[str]]
    global_by_severity: dict[str, list[str]]
    max_approvers: int
    updated_by: str = ""
    updated_at: datetime | None = None


class RemediationApproversUpdate(BaseModel):
    """按严重程度（high/medium/low）的自动会签人；整体 `None` 表示清除覆盖、回落全局。"""

    by_severity: dict[Literal["high", "medium", "low"], list[str]] | None = None

    @model_validator(mode="after")
    def _check_lengths(self) -> "RemediationApproversUpdate":
        # 与 remediation.MAX_APPROVERS 保持一致；重复项与空串在服务层再归一
        for severity, emails in (self.by_severity or {}).items():
            if len(emails) > 10:
                raise ValueError(f"{severity} 的会签人最多 10 位")
        return self


class LawApproversRead(BaseModel):
    """法规更新会签人：`by_law` 为租户覆盖原始值（`None` 表示未配置、不自动带出）。"""

    by_law: dict[str, list[str]] | None = None
    effective_by_law: dict[str, list[str]]
    max_approvers: int
    max_laws: int
    updated_by: str = ""
    updated_at: datetime | None = None


class LawApproversUpdate(BaseModel):
    """按法规代码的会签人；整体 `None` 表示清除覆盖（不再自动带出）。"""

    by_law: dict[str, list[str]] | None = None

    @model_validator(mode="after")
    def _check_by_law(self) -> "LawApproversUpdate":
        if self.by_law is None:
            return self
        # 局部导入：保持 schemas 不依赖领域模块的导入图，避免潜在循环
        from idca.domains.law.updates import (
            MAX_APPROVERS,
            MAX_LAW_APPROVER_CODES,
            normalize_law_code_key,
        )

        if len(self.by_law) > MAX_LAW_APPROVER_CODES:
            raise ValueError(f"最多配置 {MAX_LAW_APPROVER_CODES} 个法规的会签人")
        for code, emails in self.by_law.items():
            normalized = normalize_law_code_key(code)
            if len(emails) > MAX_APPROVERS:
                raise ValueError(f"法规 {normalized} 的会签人最多 {MAX_APPROVERS} 位")
        return self


class ApprovalGroupItem(BaseModel):
    """审批组：命名的一组会签人，创建更新单/整改任务时可整体带出。"""

    name: str = Field(min_length=1, max_length=60)
    members: list[str] = Field(default_factory=list, max_length=10)


class ApprovalGroupsRead(BaseModel):
    """审批组：`groups` 为租户配置（`None` 表示未配置、无审批组可用）。"""

    groups: list[ApprovalGroupItem] | None = None
    effective_groups: list[ApprovalGroupItem] = Field(default_factory=list)
    max_groups: int
    max_members: int
    updated_by: str = ""
    updated_at: datetime | None = None


class ApprovalGroupsUpdate(BaseModel):
    """审批组整表替换；`None` 表示清空、不配置审批组。"""

    groups: list[ApprovalGroupItem] | None = None

    @model_validator(mode="after")
    def _check_groups(self) -> "ApprovalGroupsUpdate":
        # 与服务层 MAX_APPROVAL_GROUPS 保持一致；重名与成员归一再服务层校验
        if self.groups is not None and len(self.groups) > 20:
            raise ValueError("最多配置 20 个审批组")
        return self


class ReportCoverItem(BaseModel):
    """报告封面附加文案：报送对象一行 + 附加说明（可多行）。"""

    recipient: str = ""
    note: str = ""


class ReportCoverRead(BaseModel):
    """封面附加文案：`cover` 为租户配置（`None` 表示未配置、封面不显示附加文案）。"""

    cover: ReportCoverItem | None = None
    effective_cover: ReportCoverItem
    max_recipient: int
    max_note: int
    updated_by: str = ""
    updated_at: datetime | None = None


class ReportCoverUpdate(BaseModel):
    """封面附加文案保存；`None` 或两项都为空表示清除配置。"""

    cover: ReportCoverItem | None = None


class ReportWordLayoutOption(BaseModel):
    """内置 Word 版式选项：`key` 用于保存，`label` / `description` 供设置页展示。"""

    key: str
    label: str
    description: str


class ReportWordLayoutRead(BaseModel):
    """Word 导出报告版式：`layout` 为租户配置（`None` 表示未配置、使用经典版式）。"""

    layout: str | None = None
    effective_layout: str = "classic"
    options: list[ReportWordLayoutOption] = Field(default_factory=list)
    updated_by: str = ""
    updated_at: datetime | None = None


class ReportWordLayoutUpdate(BaseModel):
    """Word 版式保存；`None` 或空串表示清除配置。"""

    layout: str | None = None


class RemediationAlertRecipientsRead(BaseModel):
    """整改告警接收人：`by_severity` 为租户覆盖原始值（`None` 表示未覆盖、回落全局）。"""

    by_severity: dict[str, list[str]] | None = None
    # 生效映射与全局映射固定包含 high/medium/low 三档
    effective_by_severity: dict[str, list[str]]
    global_by_severity: dict[str, list[str]]
    max_recipients: int
    updated_by: str = ""
    updated_at: datetime | None = None


class RemediationAlertRecipientsUpdate(BaseModel):
    """按严重程度（high/medium/low）的整改告警接收人；整体 `None` 表示清除覆盖、回落全局。"""

    by_severity: dict[Literal["high", "medium", "low"], list[str]] | None = None

    @model_validator(mode="after")
    def _check_lengths(self) -> "RemediationAlertRecipientsUpdate":
        # 与 remediation_alerts.MAX_ALERT_RECIPIENTS 保持一致；重复项与空串在服务层再归一
        for severity, emails in (self.by_severity or {}).items():
            if len(emails) > 10:
                raise ValueError(f"{severity} 的接收人最多 10 位")
        return self


class RemediationReopenLimitRead(BaseModel):
    """整改任务重开次数上限：`limit` 为租户覆盖原始值（`None` 表示未覆盖、回落全局）。"""

    limit: int | None = None
    effective_limit: int
    global_limit: int
    updated_by: str = ""
    updated_at: datetime | None = None


class RemediationReopenLimitUpdate(BaseModel):
    """留空（null）表示清除覆盖、回落全局配置；0 表示不限制。"""

    limit: int | None = Field(default=None, ge=0, le=100)


class RemediationReopenApprovalRead(BaseModel):
    """重开审批开关：`required` 为租户覆盖原始值（`None` 表示未覆盖、回落全局）。"""

    required: bool | None = None
    effective: bool
    global_required: bool
    updated_by: str = ""
    updated_at: datetime | None = None


class RemediationReopenApprovalUpdate(BaseModel):
    """留空（null）表示清除覆盖、回落全局配置。"""

    required: bool | None = None


class RemediationEmailTemplate(BaseModel):
    """单个通知事件的邮件模板：`{{placeholder}}` 渲染，可用占位符按事件白名单校验。"""

    subject: str = Field(min_length=1, max_length=MAX_TEMPLATE_SUBJECT_LENGTH)
    body: str = Field(min_length=1, max_length=MAX_TEMPLATE_BODY_LENGTH)

    @model_validator(mode="after")
    def _check_text(self) -> "RemediationEmailTemplate":
        self.subject = self.subject.strip()
        self.body = self.body.strip()
        if not self.subject or not self.body:
            raise ValueError("邮件主题与正文不能为空")
        return self


class RemediationEmailTemplatesRead(BaseModel):
    """整改通知邮件模板：`templates` 为租户覆盖原始值（`None` 表示未覆盖、回落内置默认）。"""

    templates: dict[str, RemediationEmailTemplate] | None = None
    # 生效模板与内置默认模板固定包含 reminded/escalated/transferred 三个事件
    effective: dict[str, RemediationEmailTemplate]
    defaults: dict[str, RemediationEmailTemplate]
    events: list[str]
    placeholders: dict[str, list[str]]
    max_subject_length: int
    max_body_length: int
    updated_by: str = ""
    updated_at: datetime | None = None


class RemediationEmailTemplatesUpdate(BaseModel):
    """整改通知邮件模板（按事件）；整体 `None` 表示清除覆盖、回落内置默认模板。"""

    templates: dict[
        Literal[
            "remediation_task_reminded",
            "remediation_task_escalated",
            "remediation_task_transferred",
        ],
        RemediationEmailTemplate,
    ] | None = None

    @model_validator(mode="after")
    def _check_placeholders(self) -> "RemediationEmailTemplatesUpdate":
        for event, template in (self.templates or {}).items():
            # 占位符白名单按事件校验，不合法由 pydantic 统一转为 422
            validate_email_template(event, template.subject, template.body)
        return self


class RemediationEmailTemplatePreviewRequest(BaseModel):
    """模板预览请求：指定事件与草稿主题/正文，只渲染不保存、不发送。"""

    event: str = Field(min_length=1, max_length=64)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4000)


class RemediationEmailTemplatePreviewRead(BaseModel):
    subject: str
    body: str


class RemediationEmailTemplateTestRequest(BaseModel):
    event: str = Field(min_length=1, max_length=64)
    to: str = Field(min_length=3, max_length=255)


class RemediationEmailTemplateTestRead(BaseModel):
    delivered: bool
    error: str = ""


class IncidentEmailTemplate(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4000)


class IncidentEmailTemplateRead(BaseModel):
    """安全事件通知邮件模板：`template` 为租户覆盖原始值（`None` 表示未覆盖）。"""

    template: IncidentEmailTemplate | None = None
    effective: IncidentEmailTemplate
    defaults: IncidentEmailTemplate
    placeholders: list[str]
    max_subject_length: int
    max_body_length: int
    updated_by: str = ""
    updated_at: datetime | None = None


class IncidentEmailTemplateUpdate(BaseModel):
    """安全事件通知邮件模板；`template=None` 表示清除覆盖、回落内置默认。"""

    template: IncidentEmailTemplate | None = None


class IncidentEmailTemplateTestRequest(BaseModel):
    to: str = Field(min_length=3, max_length=255)


class IncidentEmailTemplateTestRead(BaseModel):
    delivered: bool
    error: str = ""


class IncidentEmailTemplatePreviewRequest(IncidentEmailTemplate):
    """模板预览请求：提交草稿主题与正文，只渲染不保存、不发送。"""


class IncidentEmailTemplatePreviewRead(BaseModel):
    subject: str
    body: str


class ClassificationCustomRule(BaseModel):
    """租户自定义识别规则：任一条命中即按其级别与类别入库，优先于内置模板。"""

    id: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(default="", max_length=120)
    category: str = Field(min_length=1, max_length=50)
    level: Literal["public", "internal", "personal", "sensitive", "unknown"]
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)
    regex: str = Field(default="", max_length=300)
    keywords: list[str] = Field(default_factory=list, max_length=20)
    # 停用的规则保留配置但不参与识别
    enabled: bool = True

    @model_validator(mode="after")
    def check_rule(self) -> "ClassificationCustomRule":
        if not self.regex.strip() and not self.keywords:
            raise ValueError("自定义规则至少提供 regex 或 keywords")
        if self.regex.strip():
            try:
                re.compile(self.regex)
            except re.error as exc:
                raise ValueError(f"正则无法编译：{exc}") from exc
        return self


class ClassificationMatrixRead(BaseModel):
    """一套内置分级矩阵模板的元数据。"""

    id: str
    name: str
    standard: str
    description: str
    version: str
    rule_count: int


class ClassificationSettingsRead(BaseModel):
    matrix: str
    name: str
    standard: str
    description: str
    version: str
    templates: list[ClassificationMatrixRead] = Field(default_factory=list)
    custom_rules: list[ClassificationCustomRule] = Field(default_factory=list)
    updated_by: str = ""
    updated_at: datetime | None = None


class ClassificationSettingsUpdate(BaseModel):
    matrix: str = Field(min_length=1, max_length=40)
    # 不传表示保留现有自定义规则；传空数组表示清空
    custom_rules: list[ClassificationCustomRule] | None = Field(
        default=None, max_length=20
    )

    @model_validator(mode="after")
    def check_unique_ids(self) -> "ClassificationSettingsUpdate":
        if self.custom_rules:
            ids = [rule.id for rule in self.custom_rules]
            if len(set(ids)) != len(ids):
                raise ValueError("自定义规则 id 不能重复")
        return self


class ClassificationRuleChange(BaseModel):
    """一次保存中某条规则的变更：新增 / 修改 / 删除。"""

    action: Literal["added", "changed", "removed"]
    id: str
    name: str = ""


class ClassificationRuleVersionRead(BaseModel):
    """自定义规则的一次保存快照；只列变更摘要，不返回整份规则。"""

    version: int
    matrix_id: str
    rule_count: int
    changes: list[ClassificationRuleChange] = Field(default_factory=list)
    actor_email: str = ""
    created_at: datetime


class ClassificationRuleVersionPage(BaseModel):
    items: list[ClassificationRuleVersionRead] = Field(default_factory=list)
    total: int
    limit: int
    offset: int


class ClassificationRestorePreviewRead(BaseModel):
    """恢复某一版规则前的差异预览：当前规则 → 目标快照。"""

    version: int
    current_matrix_id: str
    target_matrix_id: str
    matrix_changed: bool
    current_rule_count: int
    target_rule_count: int
    changes: list[ClassificationRuleChange] = Field(default_factory=list)


class ClassificationRuleTestRequest(BaseModel):
    """按当前租户已保存的自定义规则试跑一次识别，不写库。"""

    name: str = Field(min_length=1, max_length=120)
    comment: str = Field(default="", max_length=200)
    sample: str = Field(default="", max_length=200)


class ClassificationRuleTestRead(BaseModel):
    matrix: str
    level: str
    category: str
    rule_id: str
    rule_name: str
    confidence: float
    # custom=自定义规则命中，builtin=内置矩阵命中，default=都没命中
    source: Literal["custom", "builtin", "default"]


DataLevel = Literal["public", "internal", "personal", "sensitive", "unknown"]


class DataSourceConfig(BaseModel):
    """数据库连接器配置：凭据不落库，只保存 DSN 所在的环境变量名。"""

    dsn_env: str = Field(default="", max_length=120)
    schema_name: str = Field(default="", alias="schema", max_length=64)
    max_tables: int = Field(default=50, ge=1, le=200)
    sample_rows: int = Field(default=3, ge=1, le=10)
    # 自动同步间隔（分钟），0 表示关闭；由进程内 worker 巡检到期源
    sync_interval_minutes: int = Field(default=0, ge=0, le=1440)

    model_config = ConfigDict(populate_by_name=True)


class DataSourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=255)
    kind: Literal["csv", "manual", "postgresql", "mysql", "sqlite"] = "csv"
    config: DataSourceConfig = Field(default_factory=DataSourceConfig)


class DataSourceRead(BaseModel):
    id: str
    name: str
    kind: str
    description: str
    config: dict = Field(default_factory=dict)
    status: str = "ready"
    last_synced_at: datetime | None = None
    last_attempt_at: datetime | None = None
    last_error: str = ""
    # 连续失败次数：成功同步清零，用于告警提示
    consecutive_failures: int = 0
    # 下次自动同步时间：失败后按次数倍增退避；未配置间隔或从未同步为 null
    next_attempt_at: datetime | None = None
    asset_count: int = 0
    field_count: int = 0
    created_at: datetime | None = None


class DataSourceSyncRead(BaseModel):
    id: str
    source_id: str
    trigger: str
    full: bool
    ok: bool
    started_at: datetime
    duration_ms: int
    error: str = ""
    counts: dict = Field(default_factory=dict)


class DataSourceSyncPage(BaseModel):
    items: list[DataSourceSyncRead] = Field(default_factory=list)
    total: int = 0
    limit: int = 20
    offset: int = 0


class SyncAlertRead(BaseModel):
    source_id: str
    name: str
    kind: str
    status: str
    consecutive_failures: int
    last_error: str = ""
    last_attempt_at: datetime | None = None
    next_attempt_at: datetime | None = None
    # 告警处理：确认后带操作者，静默条目默认不在清单中
    acknowledged_at: datetime | None = None
    acknowledged_by: str = ""
    silenced_until: datetime | None = None
    silenced: bool = False


class AlertSilenceUpdate(BaseModel):
    # 0 表示解除静默
    hours: int = Field(ge=0, le=720)


class ClassificationRead(BaseModel):
    level: str
    level_label: str
    category: str
    rule_id: str
    confidence: float
    matrix_id: str = ""
    matrix_version: str = ""
    source: str
    status: str
    reviewed_by: str = ""
    reviewed_at: datetime | None = None


class DataFieldRead(BaseModel):
    id: str
    asset_id: str
    asset_name: str
    name: str
    data_type: str
    comment: str
    sample: str
    classification: ClassificationRead


class DataAssetRead(BaseModel):
    id: str
    name: str
    description: str
    field_count: int = 0
    fields: list[DataFieldRead] = Field(default_factory=list)


class DataSourceDetail(BaseModel):
    source: DataSourceRead
    assets: list[DataAssetRead] = Field(default_factory=list)


class DataFieldPage(BaseModel):
    items: list[DataFieldRead]
    total: int
    limit: int
    offset: int


class DataImportResult(BaseModel):
    source_id: str
    assets_created: int
    fields_created: int
    fields_updated: int
    sensitive_fields: int
    skipped_rows: int


class DataSourceSyncResult(BaseModel):
    source_id: str
    assets_created: int
    fields_created: int
    fields_updated: int
    sensitive_fields: int
    skipped_rows: int = 0
    # 增量同步：结构未变而跳过的表数、远端已删除的资产/字段数
    tables_skipped: int = 0
    assets_removed: int = 0
    fields_removed: int = 0
    trigger: str = "manual"
    last_synced_at: datetime | None = None


class DataMapField(BaseModel):
    id: str
    name: str
    level: str


class DataMapAsset(BaseModel):
    id: str
    name: str
    field_count: int
    by_level: dict[str, int] = Field(default_factory=dict)
    sensitive_ratio: float = 0.0
    fields: list[DataMapField] = Field(default_factory=list)


class DataMapSource(BaseModel):
    id: str
    name: str
    kind: str
    description: str
    config: dict = Field(default_factory=dict)
    status: str = "ready"
    last_synced_at: datetime | None = None
    last_error: str = ""
    consecutive_failures: int = 0
    next_attempt_at: datetime | None = None
    field_count: int = 0
    by_level: dict[str, int] = Field(default_factory=dict)
    assets: list[DataMapAsset] = Field(default_factory=list)


class DataMapRead(BaseModel):
    sources: list[DataMapSource] = Field(default_factory=list)
    # 字段级热力超过上限时只保留聚合
    fields_truncated: bool = False


class AssetStatsRead(BaseModel):
    sources: int
    assets: int
    fields: int
    unknown_fields: int
    by_level: dict[str, int] = Field(default_factory=dict)
    matrix_id: str = ""
    matrix_name: str = ""
    matrix_standard: str = ""
    matrix_version: str = ""


class ClassificationUpdate(BaseModel):
    level: DataLevel
    category: str = Field(default="", max_length=50)


class ClassificationBatchUpdate(BaseModel):
    field_ids: list[str] = Field(min_length=1, max_length=100)
    level: DataLevel
    category: str = Field(default="", max_length=50)


class ClassificationBatchResult(BaseModel):
    updated: int
    level: str


class LawArticleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    law_code: str
    law_name: str
    article_no: str
    topic: str = ""
    content: str
    effective_date: str = ""
    source_url: str = ""
    corpus_version: str = ""


class LawArticlePage(BaseModel):
    items: list[LawArticleRead] = Field(default_factory=list)
    total: int
    limit: int
    offset: int


class LawCatalogRead(BaseModel):
    law_code: str
    law_name: str
    article_count: int
    corpus_version: str = ""
    effective_date: str = ""
    source_url: str = ""


class LawAskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    law: str = Field(default="PIPL", max_length=32)
    top_k: int = Field(default=5, ge=1, le=8)
    # 多轮会话编号：留空表示新会话，由后端生成
    session_id: str = Field(default="", max_length=36, pattern=r"^[A-Za-z0-9_-]*$")


class LawCitationRead(BaseModel):
    article_no: str
    law_name: str
    article_id: str = ""
    quote: str = ""
    reason: str = ""


class LawAskRead(BaseModel):
    status: Literal["answered", "refused"]
    refusal_reason: str = ""
    conclusion: str = ""
    basis: list[LawCitationRead] = Field(default_factory=list)
    conditions: str = ""
    exceptions: str = ""
    advice: str = ""
    confidence: float = 0.0
    prompt_version: str = ""
    retrieved: list[LawArticleRead] = Field(default_factory=list)
    # 本次问答落库后的记录 ID，便于前端跳转或导出
    record_id: str = ""
    # 多轮会话编号：首轮由后端生成，后续追问携带
    session_id: str = ""


class LawQaRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    question: str
    law_code: str = ""
    session_id: str = ""
    prompt_version: str = ""
    status: Literal["answered", "refused"]
    refusal_reason: str = ""
    conclusion: str = ""
    created_by: str = ""
    created_at: datetime
    feedback: str = ""
    feedback_note: str = ""
    feedback_reason: str = ""
    feedback_by: str = ""
    feedback_at: datetime | None = None


class LawQaRecordDetail(LawQaRecordRead):
    result: dict = Field(default_factory=dict)


class LawQaFeedbackRequest(BaseModel):
    """问答记录反馈：有用 / 没用，可附原因，覆盖上一次反馈。

    `reason` 是差评原因分类代码（见 `qa_history.FEEDBACK_REASONS`）；好评时
    忽略并清空，未知代码由路由校验拒绝。
    """

    useful: bool
    note: str = Field(default="", max_length=500)
    reason: str = Field(default="", max_length=32)


class LawQaRecordPage(BaseModel):
    items: list[LawQaRecordRead] = Field(default_factory=list)
    total: int = 0
    limit: int
    offset: int


class LawQaSessionRead(BaseModel):
    """一次多轮会话的全部记录（时间升序），`result` 含每轮完整答案快照。"""

    session_id: str
    items: list[LawQaRecordDetail] = Field(default_factory=list)
    total: int = 0


class LawQaSessionSummaryRead(BaseModel):
    """会话列表摘要：首条问题作标题（可被重命名覆盖），最后一条记录决定状态与时间。"""

    session_id: str
    title: str = ""
    # 标题是否来自人工重命名（false 表示取首条问题）
    custom_title: bool = False
    law_code: str = ""
    turns: int = 0
    last_status: Literal["answered", "refused"] = "answered"
    created_at: datetime
    updated_at: datetime


class LawQaSessionRename(BaseModel):
    """会话重命名：1–60 字符，去空格后不能为空。"""

    title: str = Field(min_length=1, max_length=60)


class LawQaSessionPage(BaseModel):
    items: list[LawQaSessionSummaryRead] = Field(default_factory=list)
    total: int = 0
    limit: int
    offset: int


class LawQaCitationCurrentRead(BaseModel):
    """现行语料里的对应条文；查不到时 available=False，文本字段为空，message 说明原因。"""

    available: bool = False
    article_id: str = ""
    content: str = ""
    topic: str = ""
    corpus_version: str = ""
    effective_date: str = ""
    source_url: str = ""
    message: str = ""


class LawQaCitationArticleRead(BaseModel):
    """问答时 retrieved 里的条文快照（LawArticleRead 形状，article_id 取自 id）。"""

    article_id: str = ""
    law_code: str = ""
    law_name: str = ""
    article_no: str = ""
    topic: str = ""
    content: str = ""
    corpus_version: str = ""
    effective_date: str = ""
    source_url: str = ""


class LawQaCitationDiffRead(BaseModel):
    """单条条文快照与现行语料的对比结果。"""

    law_code: str = ""
    law_name: str = ""
    article_no: str = ""
    snapshot: LawQaCitationArticleRead
    current: LawQaCitationCurrentRead
    # 现行条文不存在时为 None（无法判断是否变化）
    changed: bool | None = None
    # same / changed / current_unavailable
    status: Literal["same", "changed", "current_unavailable"] = "same"
    # 发生变化的字段名，固定顺序：content/topic/corpus_version/effective_date/source_url
    changes: list[str] = Field(default_factory=list)


class LawQaBasisCitationCheckRead(BaseModel):
    """问答 basis 引用原句在问答时条文快照中的核验结果。"""

    article_no: str = ""
    law_name: str = ""
    article_id: str = ""
    quote: str = ""
    reason: str = ""
    snapshot_found: bool = False
    snapshot_article_no: str = ""
    quote_verified: bool | None = None
    note: str = ""


class LawQaCitationSnapshotRead(BaseModel):
    """问答时引用快照与现行法规语料的对比结果。"""

    record_id: str = ""
    snapshot_available: bool = False
    # same / changed / snapshot_missing
    status: Literal["same", "changed", "snapshot_missing"] = "snapshot_missing"
    total: int = 0
    # 仅 status=changed 的项数（现行条文缺失不计入）
    changed_count: int = 0
    # 仅 status=current_unavailable 的项数
    unavailable_count: int = 0
    items: list[LawQaCitationDiffRead] = Field(default_factory=list)
    basis: list[LawQaBasisCitationCheckRead] = Field(default_factory=list)
    message: str = ""


class LawQaFeedbackLawStat(BaseModel):
    """按法规分组的反馈计数，法规代号为空表示未限定法规的提问。"""

    law_code: str = ""
    total: int = 0
    helpful: int = 0
    unhelpful: int = 0
    helpful_ratio: float = 0.0


class LawQaFeedbackPromptStat(BaseModel):
    """按 Prompt 版本分组的反馈计数，空版本表示迁移前的未记录数据。"""

    prompt_version: str = ""
    total: int = 0
    helpful: int = 0
    unhelpful: int = 0
    helpful_ratio: float = 0.0


class LawQaFeedbackReasonStat(BaseModel):
    """差评原因分组计数，`reason` 为空表示未注明原因。"""

    reason: str = ""
    label: str = ""
    count: int = 0


class LawQaFeedbackStatsRead(BaseModel):
    """问答反馈汇总：未评价记录只计入 unrated，不参与好评率。"""

    total: int = 0
    helpful: int = 0
    unhelpful: int = 0
    unrated: int = 0
    helpful_ratio: float = 0.0
    by_law: list[LawQaFeedbackLawStat] = Field(default_factory=list)
    by_prompt: list[LawQaFeedbackPromptStat] = Field(default_factory=list)
    by_reason: list[LawQaFeedbackReasonStat] = Field(default_factory=list)


class LawCorpusUpdateCreate(BaseModel):
    """语料更新单：直接传结构化 payload，或传整份 YAML 文本，二选一。"""

    payload: dict | None = None
    yaml: str | None = Field(default=None, max_length=200_000)
    note: str = Field(default="", max_length=500)
    # 可选会签：不传时按租户「法规更新会签人」配置自动带出（未配置则无会签）；
    # 显式传空列表表示本次不需要会签
    approvers: list[str] | None = Field(default=None, max_length=10)
    # 可选审批组：按名称整体带出会签人，与手填 approvers 互斥
    approver_group: str | None = Field(default=None, max_length=60)
    approval_threshold: int | None = Field(default=None, ge=1, le=10)


class LawCorpusDiffItem(BaseModel):
    article_no: str
    topic: str = ""
    fields: list[str] = Field(default_factory=list)
    # 字段级新旧值（正文过长会截断），仅变化项有
    changes: dict = Field(default_factory=dict)
    # 正文统一 diff 片段，仅 content 变化时有
    content_diff: list[str] = Field(default_factory=list)
    # 结构化款/项差异与并排视图数据，仅 content 变化时有；旧更新单为空对象
    structured_diff: dict = Field(default_factory=dict)


class LawAffectedReferenceRead(BaseModel):
    law_code: str = ""
    law: str = ""
    article: str = ""
    changed_articles: list[str] = Field(default_factory=list)


class LawAffectedRuleRead(BaseModel):
    rule_id: str
    name: str
    article: str
    severity: str
    changed_articles: list[str] = Field(default_factory=list)
    # CR-20261230-002：按法规代码匹配后的可展开依据（同条多法不串联）
    law: str = ""
    law_code: str = ""
    matched_references: list[LawAffectedReferenceRead] = Field(default_factory=list)


class LawCorpusDiffRead(BaseModel):
    added: list[LawCorpusDiffItem] = Field(default_factory=list)
    updated: list[LawCorpusDiffItem] = Field(default_factory=list)
    removed: list[LawCorpusDiffItem] = Field(default_factory=list)
    unchanged: int = 0
    # 删除条文仍被内置规则引用的清单：删除后这些规则失去条文依据
    removed_references: list[LawAffectedRuleRead] = Field(default_factory=list)
    # 规则影响核对状态：matched / no_match / unmapped；旧更新单可能为空
    affected_rules_status: str | None = None
    removed_references_status: str | None = None


class LawQaReferenceCheckRead(BaseModel):
    """租户内问答记录对本次删除条文的引用情况。

    `qa_records` 为引用到这些条文的问答条数；`truncated` 表示只扫描了最近
    5000 条记录，更早的记录可能未计入。
    """

    article_nos: list[str] = Field(default_factory=list)
    qa_records: int = 0
    scanned: int = 0
    truncated: bool = False


class LawCorpusApprovalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    approver_email: str
    decision: str
    note: str = ""
    decided_at: datetime | None = None


class LawCorpusUpdateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    law_code: str
    law_name: str = ""
    corpus_version: str = ""
    previous_version: str = ""
    status: str
    note: str = ""
    diff: LawCorpusDiffRead = Field(default_factory=LawCorpusDiffRead)
    affected_rules: list[LawAffectedRuleRead] = Field(default_factory=list)
    # 本租户问答记录对删除条文的引用统计；仅详情/创建接口现算，列表不返回
    qa_references: LawQaReferenceCheckRead | None = None
    approvers: list[str] = Field(default_factory=list)
    approval_threshold: int = 1
    approvals: list[LawCorpusApprovalRead] = Field(default_factory=list)
    created_by: str = ""
    applied_by: str = ""
    applied_at: datetime | None = None
    rolled_back_by: str = ""
    rolled_back_at: datetime | None = None
    # 回滚会签：申请人与申请时间；非空表示回滚申请待会签
    rollback_requested_by: str = ""
    rollback_requested_at: datetime | None = None
    rollback_approvals: list[LawCorpusApprovalRead] = Field(default_factory=list)
    created_at: datetime


class LawCorpusDecision(BaseModel):
    action: Literal["approve", "reject"]
    note: str = Field(default="", max_length=500)


class LawCorpusUpdatePage(BaseModel):
    items: list[LawCorpusUpdateRead] = Field(default_factory=list)
    total: int
    limit: int
    offset: int


class LawCorpusDiscard(BaseModel):
    note: str = Field(default="", max_length=500)


class LawCorpusApplyRead(BaseModel):
    update: LawCorpusUpdateRead
    # 应用后重算的索引状态：条数、差异计数与新版本
    index: dict = Field(default_factory=dict)


class LawCorpusRollbackRead(BaseModel):
    update: LawCorpusUpdateRead
    # 回滚结果：恢复条数、删除的新增条文数、恢复后的语料版本；进入会签时为空
    result: dict = Field(default_factory=dict)
    # 是否需要会签：True 表示回滚已登记为申请，等会签达到阈值后自动执行
    pending: bool = False


class LawImpactFindingRead(BaseModel):
    """法规更新影响清单中的一条历史审查结论（只读，来自已保存的引用快照）。"""

    finding_id: str
    rule_id: str
    rule_name: str = ""
    severity: str = ""
    law: str = ""
    article: str = ""
    # Finding.status：pending / accepted / rejected
    decision_status: str
    decision_note: str = ""
    # 审查时引用快照里的条号与快照状态（快照未写状态时为空串）
    snapshot_article_no: str = ""
    snapshot_status: str = ""


class LawImpactReviewRead(BaseModel):
    review_id: str
    document_filename: str = ""
    review_status: str = ""
    created_at: datetime
    # 该审查精确命中的结论总数（matched_findings 可能被展示上限截断，仍为全量计数）
    matched_finding_count: int = 0
    # 只包含与本次更新单精确匹配的结论（可能仅前 N 条，见 matched_finding_count）
    matched_findings: list[LawImpactFindingRead] = Field(default_factory=list)


class LawImpactTaskRead(BaseModel):
    task_id: str
    title: str
    status: str
    owner_email: str = ""
    due_at: datetime | None = None
    finding_id: str
    # 由关联 finding 反查的审查与规则信息
    review_id: str
    rule_id: str
    rule_name: str = ""


class LawUpdateImpactSummary(BaseModel):
    # 仅取 diff.updated + diff.removed 的条号（去重保序），added 不计入
    changed_articles: list[str] = Field(default_factory=list)
    affected_review_count: int = 0
    affected_finding_count: int = 0
    affected_task_count: int = 0
    # status 不在 verified / closed 的整改任务数
    active_task_count: int = 0


class LawImpactPossibleFindingRead(BaseModel):
    """「可能相关」折叠区的一条旧结论（仅线索、未核实）。"""

    finding_id: str
    rule_id: str = ""
    rule_name: str = ""
    severity: str = ""
    law: str = ""
    article: str = ""
    decision_status: str = ""
    decision_note: str = ""
    # law_article=法规与条号线索；rule_mapping=命中本次变更的影响规则映射
    match_reason: str = ""
    match_detail: str = ""
    matched_articles: list[str] = Field(default_factory=list)


class LawImpactPossibleReviewRead(BaseModel):
    review_id: str
    document_filename: str = ""
    review_status: str = ""
    created_at: datetime
    candidates: list[LawImpactPossibleFindingRead] = Field(default_factory=list)


class LawUpdateImpactPossibleRelated(BaseModel):
    """只读「可能相关」折叠区：不进入精确计数、不生成复查提示。"""

    note: str = ""
    review_count: int = 0
    finding_count: int = 0
    truncated: bool = False
    reviews: list[LawImpactPossibleReviewRead] = Field(default_factory=list)


class LawUpdateImpactRead(BaseModel):
    """法规更新单 → 当前租户历史审查/整改任务的只读精确影响清单。"""

    update_id: str
    law_code: str
    law_name: str = ""
    update_status: str
    summary: LawUpdateImpactSummary
    reviews: list[LawImpactReviewRead] = Field(default_factory=list)
    tasks: list[LawImpactTaskRead] = Field(default_factory=list)
    possible_related: LawUpdateImpactPossibleRelated = Field(
        default_factory=LawUpdateImpactPossibleRelated
    )
    notes: list[str] = Field(default_factory=list)


class LawImpactNoticeRuleRead(BaseModel):
    """复查提示中的一条规则摘要（来自匹配 finding，按 finding 顺序去重）。"""

    rule_id: str
    rule_name: str = ""
    article: str = ""


class LawImpactNoticeRead(BaseModel):
    """一条按「更新单 + 项目（审查）」合并、去重的精确复查提示。

    法规名称、语料版本与更新单状态从当前 LawCorpusUpdate 反查；时间统一输出
    带时区的 UTC（SQLite 读回的 naive 时间按 UTC 处理）。
    """

    id: str
    update_id: str
    law_code: str = ""
    law_name: str = ""
    corpus_version: str = ""
    previous_version: str = ""
    update_status: str = ""
    review_id: str
    document_filename: str = ""
    finding_ids: list[str] = Field(default_factory=list)
    task_ids: list[str] = Field(default_factory=list)
    rule_summaries: list[LawImpactNoticeRuleRead] = Field(default_factory=list)
    assignee_emails: list[str] = Field(default_factory=list)
    # open / review_scheduled / no_action / snoozed / withdrawn
    status: str
    note: str = ""
    acted_by: str = ""
    acted_at: datetime | None = None
    remind_at: datetime | None = None
    created_by: str = ""
    created_at: datetime
    updated_at: datetime

    @field_validator("acted_at", "remind_at", "created_at", "updated_at")
    @classmethod
    def _utc_datetime(cls, value: datetime | None) -> datetime | None:
        """对外始终输出带时区的 UTC 时间；naive 值（如 SQLite 读回）按 UTC 处理。"""
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class LawImpactNoticeListRead(BaseModel):
    items: list[LawImpactNoticeRead] = Field(default_factory=list)
    total: int = 0


class LawImpactNoticeGenerateRead(BaseModel):
    """生成/刷新结果：计数语义 + 当前租户该更新单的全部提示（新→旧）。"""

    update_id: str
    created: int = 0
    refreshed: int = 0
    unchanged: int = 0
    skipped: int = 0
    notices: list[LawImpactNoticeRead] = Field(default_factory=list)


class LawImpactNoticeActionRequest(BaseModel):
    action: Literal["schedule_review", "no_action", "snooze"]
    note: str = Field(default="", max_length=1000)
    remind_at: datetime | None = None


class LawSourceCreate(BaseModel):
    """新增法规来源监听：地址需为 http(s)，间隔 15 分钟~7 天。"""

    law_code: str = Field(min_length=1, max_length=32)
    law_name: str = Field(default="", max_length=128)
    url: str = Field(min_length=8, max_length=1024)
    check_interval_minutes: int = Field(default=1440, ge=15, le=10080)


class LawSourceUpdate(BaseModel):
    law_name: str | None = Field(default=None, max_length=128)
    url: str | None = Field(default=None, min_length=8, max_length=1024)
    check_interval_minutes: int | None = Field(default=None, ge=15, le=10080)
    enabled: bool | None = None


class LawSourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    law_code: str
    law_name: str = ""
    url: str
    status: str
    error: str = ""
    check_interval_minutes: int
    consecutive_failures: int = 0
    enabled: bool = True
    last_checked_at: datetime | None = None
    last_changed_at: datetime | None = None
    # 下次检查时间：失败后按连续次数倍增退避；停用或从未检查为 null
    next_attempt_at: datetime | None = None
    # 逐段指纹覆盖的条数与最近一次变化涉及的条号（人工确认后清空）
    segment_count: int = 0
    changed_sections: list[str] = Field(default_factory=list)
    # 变化后自动生成的待审更新单（开关关闭或条件不满足时为空）
    draft_update_id: str = ""
    created_at: datetime


class LawSourcePage(BaseModel):
    items: list[LawSourceRead] = Field(default_factory=list)
    total: int
    limit: int
    offset: int


class LawSourceCheckRead(BaseModel):
    source: LawSourceRead
    changed: bool
    first_baseline: bool
    previous_status: str


class LawSourceChangeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    source_id: str
    law_code: str = ""
    # 受影响条号；为空表示整页变化但未识别出条文标题
    changed_sections: list[str] = Field(default_factory=list)
    # 受影响条号的逐字差异（有上限）；无旧正文快照或超限时为空对象
    diff: dict = Field(default_factory=dict)
    # manual（页面/接口触发）/ auto（巡检触发）
    trigger: str = "auto"
    detected_at: datetime
    acknowledged_at: datetime | None = None
    acknowledged_by: str = ""


class LawSourceChangePage(BaseModel):
    items: list[LawSourceChangeRead] = Field(default_factory=list)
    total: int
    limit: int
    offset: int
    # 该来源待确认条数：与筛选无关，供页面在收起状态提示待办
    pending_total: int = 0


class LawSourceChangeAck(BaseModel):
    """批量确认所选变化：一次 1~100 条，已确认的记录按幂等处理。"""

    ids: list[str] = Field(min_length=1, max_length=100)


class LawSourceChangeAckRead(BaseModel):
    # 本次新置为已确认的条数（此前已确认的不重复计数）
    acknowledged: int
    # 该来源剩余的待确认条数：为 0 时来源状态回到 ok
    pending_total: int
    source: LawSourceRead


class DpiaOptionRead(BaseModel):
    key: str
    label: str
    score: int = 0


class DpiaQuestionRead(BaseModel):
    id: str
    text: str
    required: bool = True
    advice: str = ""
    options: list[DpiaOptionRead] = Field(default_factory=list)


class DpiaScenarioRead(BaseModel):
    code: str
    name: str
    base_score: int = 0
    questions: list[str] = Field(default_factory=list)


class DpiaTemplateRead(BaseModel):
    version: str = ""
    thresholds: dict[str, int] = Field(default_factory=dict)
    scenarios: list[DpiaScenarioRead] = Field(default_factory=list)
    questions: list[DpiaQuestionRead] = Field(default_factory=list)


class DpiaCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    scenario: str = Field(default="general", max_length=40)
    answers: dict[str, str] = Field(default_factory=dict)
    # 再评估：指向上一次评估，版本号自动 +1
    previous_id: str | None = Field(default=None, max_length=36)


class DpiaRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    scenario: str
    scenario_name: str = ""
    answers: dict[str, str] = Field(default_factory=dict)
    score: int
    risk_level: str
    mandatory_missing: list[dict] = Field(default_factory=list)
    conclusion: str = ""
    status: str
    previous_id: str | None = None
    version: int = 1
    created_by: str = ""
    created_at: datetime


class DpiaPage(BaseModel):
    items: list[DpiaRead] = Field(default_factory=list)
    total: int
    limit: int
    offset: int


class DpiaVersionBrief(BaseModel):
    id: str
    title: str
    version: int
    score: int
    risk_level: str
    status: str
    created_at: datetime


class DpiaAnswerChange(BaseModel):
    id: str
    text: str
    base_key: str = ""
    base_label: str = ""
    target_key: str = ""
    target_label: str = ""
    base_score: int = 0
    target_score: int = 0


class DpiaCompareRead(BaseModel):
    base: DpiaVersionBrief
    target: DpiaVersionBrief
    score_delta: int
    risk_changed: bool
    risk_direction: str
    changes: list[DpiaAnswerChange] = Field(default_factory=list)
    unchanged: int = 0


class IncidentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    discovered_at: datetime
    occurred_at: datetime | None = None
    categories: list[str] = Field(default_factory=list, max_length=10)
    affected_count: int = Field(default=0, ge=0)
    severity: Literal["high", "medium", "low"] = "medium"
    description: str = Field(default="", max_length=4000)
    measures: str = Field(default="", max_length=4000)


class IncidentUpdate(BaseModel):
    status: Literal["reported", "assessing", "notifying", "closed"] | None = None
    measures: str | None = Field(default=None, max_length=4000)
    description: str | None = Field(default=None, max_length=4000)
    notified_regulator: bool | None = None
    notified_individuals: bool | None = None


class IncidentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    discovered_at: datetime
    occurred_at: datetime | None = None
    categories: list[str] = Field(default_factory=list)
    affected_count: int
    severity: str
    description: str = ""
    measures: str = ""
    status: str
    notify_regulator: bool = False
    notify_individuals: bool = False
    notified_regulator_at: datetime | None = None
    notified_individuals_at: datetime | None = None
    created_by: str = ""
    created_at: datetime
    # 72 小时时限状态，由服务层按 UTC 计算
    sla: dict = Field(default_factory=dict)


class IncidentPage(BaseModel):
    items: list[IncidentRead] = Field(default_factory=list)
    total: int
    limit: int
    offset: int


class IncidentNotifyChannelRead(BaseModel):
    channel: str
    delivered: bool
    error: str = ""


class IncidentNotifyRead(BaseModel):
    """事件通知结果：逐通道返回是否送达与错误摘要。"""

    channels: list[IncidentNotifyChannelRead] = Field(default_factory=list)


class IncidentTrendPoint(BaseModel):
    """事件登记趋势的一天：UTC 日期与当日登记数。"""

    date: str
    count: int


class IncidentStatsRead(BaseModel):
    """事件看板：状态/严重度/类别计数、通知义务履行与近 N 天登记趋势。"""

    total: int
    by_status: dict[str, int]
    by_severity: dict[str, int]
    by_category: dict[str, int] = Field(default_factory=dict)
    notify_required: int
    notified_regulator: int
    overdue_regulator: int
    # 事件整改联动：来源为事件的整改任务数与已覆盖事件数（读时聚合）
    remediation_tasks: int = 0
    incidents_with_remediation: int = 0
    trend: list[IncidentTrendPoint] = Field(default_factory=list)


class RemediationCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    source: Literal["manual", "review", "dpia", "incident"] = "manual"
    source_id: str = Field(default="", max_length=36)
    # 由审查结论生成时传风险项 id，便于反查与幂等判重
    finding_id: str = Field(default="", max_length=36)
    severity: Literal["high", "medium", "low"] = "medium"
    owner_email: str = Field(default="", max_length=255)
    due_at: datetime | None = None
    description: str = Field(default="", max_length=4000)
    # 可选会签：留空时保持原「单人复验」语义
    approvers: list[str] = Field(default_factory=list, max_length=10)
    # 可选审批组：按名称整体带出会签人，与手填 approvers 互斥
    approver_group: str | None = Field(default=None, max_length=60)
    approval_threshold: int | None = Field(default=None, ge=1, le=10)


class ReviewRemediationOptions(BaseModel):
    """复核结论转整改的可选项：责任人、期限与附加说明，均可留空。"""

    owner_email: str = Field(default="", max_length=255)
    due_at: datetime | None = None
    note: str = Field(default="", max_length=2000)


class ReviewRemediationBatch(ReviewRemediationOptions):
    """批量转整改：1–100 个风险项，服务端去重后逐条处理。"""

    finding_ids: list[str] = Field(min_length=1, max_length=100)


class ReviewRemediationItem(BaseModel):
    finding_id: str
    rule_id: str = ""
    rule_name: str = ""
    task_id: str = ""
    status: str = ""
    # created=新建；existing=已有任务（幂等）；skipped=未采纳/已驳回/不存在
    result: Literal["created", "existing", "skipped"]
    reason: str = ""


class ReviewRemediationResult(BaseModel):
    requested: int = 0
    created: int = 0
    existing: int = 0
    skipped: int = 0
    items: list[ReviewRemediationItem] = Field(default_factory=list)


class RemediationTransition(BaseModel):
    action: Literal["start", "submit", "approve", "reject", "close", "reopen"]
    note: str = Field(default="", max_length=2000)


class RemediationUpdate(BaseModel):
    # 仅更新显式传入的字段；owner_email 传空串表示清空，due_at 传 null 表示移除期限
    owner_email: str | None = Field(default=None, max_length=255)
    due_at: datetime | None = None
    note: str = Field(default="", max_length=2000)


class RemediationBatchTransferRequest(BaseModel):
    """批量转派：1~50 个任务转给同一责任人，重复 ID 自动去重。"""

    task_ids: list[str] = Field(min_length=1, max_length=50)
    owner_email: str = Field(min_length=1, max_length=255)
    note: str = Field(default="", max_length=2000)


class RemediationBatchTransferItem(BaseModel):
    task_id: str
    # updated=已转派；skipped 时 reason 给出原因（不存在/已完成或关闭/责任人未变化）
    result: Literal["updated", "skipped"]
    reason: str = ""
    previous_owner: str = ""
    owner_email: str = ""


class RemediationBatchTransferRead(BaseModel):
    requested: int = 0
    updated: int = 0
    skipped: int = 0
    items: list[RemediationBatchTransferItem] = Field(default_factory=list)


class RemediationApprovalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    approver_email: str
    decision: str
    note: str = ""
    decided_at: datetime | None = None


class RemediationReopenRequestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    task_id: str
    requested_by: str
    reason: str
    status: Literal["pending", "approved", "rejected"]
    decided_by: str = ""
    decided_at: datetime | None = None
    decision_note: str = ""
    created_at: datetime


class RemediationReopenDecision(BaseModel):
    """重开申请审批意见：通过可留空，驳回必须填写理由（服务层校验）。"""

    note: str = Field(default="", max_length=2000)


class RemediationEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    action: str
    from_status: str
    to_status: str
    actor_email: str
    note: str
    created_at: datetime


class AlertDeliveryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    channel: str
    event: str
    target: str
    status: Literal["sent", "failed"]
    attempts: int
    last_error: str = ""
    related_id: str = ""
    payload_digest: str = ""
    next_attempt_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class AlertDeliveryDetail(AlertDeliveryRead):
    """投递详情：附带重发用的原始载荷，便于排查失败原因。"""

    payload: dict = Field(default_factory=dict)


class AlertDeliveryRetryBatchRequest(BaseModel):
    """批量手动重投：1~20 条，必须全部为失败记录。"""

    ids: list[str] = Field(min_length=1, max_length=20)


class AlertDeliveryRetryResult(BaseModel):
    id: str
    delivered: bool
    attempts: int
    error: str = ""


class AlertDeliveryRetryBatchRead(BaseModel):
    attempted: int = 0
    succeeded: int = 0
    failed: int = 0
    items: list[AlertDeliveryRetryResult] = Field(default_factory=list)


class AlertDeliveryEventStat(BaseModel):
    event: str
    sent: int = 0
    failed: int = 0
    total: int = 0


class AlertDeliveryChannelStat(BaseModel):
    channel: str
    sent: int = 0
    failed: int = 0
    total: int = 0


class AlertDeliveryDailyPoint(BaseModel):
    date: str
    sent: int = 0
    failed: int = 0
    total: int = 0


class AlertDeliveryReasonStat(BaseModel):
    reason: str
    count: int = 0


class AlertDeliveryStatsRead(BaseModel):
    window_days: int
    since: str | None = None
    until: str | None = None
    total: int
    sent: int
    failed: int
    success_rate: float | None = None
    by_event: list[AlertDeliveryEventStat] = []
    by_channel: list[AlertDeliveryChannelStat] = []
    daily: list[AlertDeliveryDailyPoint] = []
    by_reason: list[AlertDeliveryReasonStat] = []


class AlertDeliveryPage(BaseModel):
    items: list[AlertDeliveryRead] = Field(default_factory=list)
    total: int = 0
    limit: int
    offset: int


class RemediationAttachmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str
    content_type: str = ""
    size_bytes: int
    sha256: str
    uploaded_by: str = ""
    created_at: datetime


class RemediationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    source: str
    source_id: str = ""
    finding_id: str = ""
    severity: str
    owner_email: str = ""
    due_at: datetime | None = None
    description: str = ""
    status: str
    verification_note: str = ""
    verified_by: str = ""
    verified_at: datetime | None = None
    approvers: list[str] = Field(default_factory=list)
    approval_threshold: int = 1
    reminder_sent_at: datetime | None = None
    escalated_at: datetime | None = None
    reopen_count: int = 0
    # 是否存在待审批的重开申请；详情同时返回申请内容，列表只带布尔标记
    pending_reopen: bool = False
    pending_reopen_request: RemediationReopenRequestRead | None = None
    created_by: str = ""
    created_at: datetime
    updated_at: datetime
    overdue: bool = False
    events: list[RemediationEventRead] = Field(default_factory=list)
    approvals: list[RemediationApprovalRead] = Field(default_factory=list)
    attachments: list[RemediationAttachmentRead] = Field(default_factory=list)


class RemediationPage(BaseModel):
    items: list[RemediationRead] = Field(default_factory=list)
    total: int
    limit: int
    offset: int


class RemediationStatsRead(BaseModel):
    open: int = 0
    in_progress: int = 0
    pending_review: int = 0
    verified: int = 0
    closed: int = 0
    overdue: int = 0
    due_soon: int = 0
    escalated: int = 0
    # 重开统计：reopened 为曾重开过的任务数，reopen_total 为累计重开次数，
    # reopen_pending 为待审批的重开申请数
    reopened: int = 0
    reopen_total: int = 0
    reopen_pending: int = 0
    # 按来源计数（manual/review/dpia/incident），读时聚合
    by_source: dict[str, int] = Field(default_factory=dict)


class RevisionCheckCreate(BaseModel):
    """创建修订稿复查：只传修订稿的新审查 id，不在此接口执行规则或创建审查。"""

    new_review_id: str = Field(min_length=1)


class RevisionCheckConfirm(BaseModel):
    """人工确认修订稿复查：note 去除首尾空白后必须非空且不超过 2000 字。"""

    decision: Literal["resolved", "still_open", "insufficient"]
    note: str

    @field_validator("note")
    @classmethod
    def _validate_note(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("确认意见不能为空")
        if len(text) > 2000:
            raise ValueError("确认意见不能超过 2000 字")
        return text


class RevisionCheckAmend(BaseModel):
    """更正经整单确认：note 与 reason 去除首尾空白后必须非空（reason 上限 500 字）。"""

    decision: Literal["resolved", "still_open", "insufficient"]
    note: str
    reason: str

    @field_validator("note")
    @classmethod
    def _validate_note(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("确认意见不能为空")
        if len(text) > 2000:
            raise ValueError("确认意见不能超过 2000 字")
        return text

    @field_validator("reason")
    @classmethod
    def _validate_reason(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("更正理由不能为空")
        if len(text) > 500:
            raise ValueError("更正理由不能超过 500 字")
        return text


class RevisionReviewInfo(BaseModel):
    """关联的审查摘要：原审查与修订稿新审查共用。"""

    id: str
    document_filename: str
    status: str
    rule_set_version: str


class RevisionEvidenceFinding(BaseModel):
    """新审查中的风险项（matched 与 new_findings 共用），仅带首条证据片段。"""

    finding_id: str
    rule_id: str
    rule_name: str
    category: str
    severity: str
    law: str
    article: str
    evidence_quote: str = ""
    segment_index: int | None = None


class RevisionOriginalFinding(BaseModel):
    """原审查中的风险项：保留原复核状态与意见，供人工逐项确认。"""

    finding_id: str
    rule_id: str
    rule_name: str
    category: str
    severity: str
    law: str
    article: str
    law_code: str = ""
    status: str
    decision_note: str = ""
    evidence_quote: str = ""
    segment_index: int | None = None
    is_task_finding: bool = False


class RevisionOldFindingResult(BaseModel):
    """旧问题比对结果：still_present / possibly_resolved / rule_unavailable。"""

    original: RevisionOriginalFinding
    outcome: Literal["still_present", "possibly_resolved", "rule_unavailable"]
    outcome_label: str
    note: str
    matched: RevisionEvidenceFinding | None = None


class RevisionComparisonSummary(BaseModel):
    original_total: int = 0
    still_present: int = 0
    possibly_resolved: int = 0
    rule_unavailable: int = 0
    new_total: int = 0


class RevisionComparison(BaseModel):
    """逐项比对清单：只是复查线索，不改变任何整改/复核状态。"""

    rule_set_changed: bool = False
    rule_set_warning: str = ""
    summary: RevisionComparisonSummary
    old_findings: list[RevisionOldFindingResult] = Field(default_factory=list)
    new_findings: list[RevisionEvidenceFinding] = Field(default_factory=list)
    disclaimer: str = ""


class RevisionConfirmationRead(BaseModel):
    """已人工确认的复查结论；标签固定，时间带 UTC 时区。"""

    decision: Literal["resolved", "still_open", "insufficient"]
    decision_label: str
    note: str
    confirmed_by: str
    confirmed_at: datetime


class RevisionCheckAmendmentRead(BaseModel):
    """整单确认的一次追加式更正：保留更正前后结论、意见与更正理由。"""

    id: str
    previous_decision: Literal["resolved", "still_open", "insufficient"]
    previous_decision_label: str
    previous_note: str = ""
    decision: Literal["resolved", "still_open", "insufficient"]
    decision_label: str
    note: str = ""
    reason: str = ""
    amended_by: str = ""
    created_at: datetime


class RevisionDispositionUpdate(BaseModel):
    """逐项人工处置：note 去除首尾空白后可为空且不超过 1000 字。"""

    decision: Literal["resolved", "still_open", "insufficient"]
    note: str = ""

    @field_validator("note")
    @classmethod
    def _validate_note(cls, value: str) -> str:
        text = value.strip()
        if len(text) > 1000:
            raise ValueError("处置说明不能超过 1000 字")
        return text


class RevisionDispositionRead(BaseModel):
    """单条旧问题的人工处置：标签固定，时间带 UTC 时区。"""

    finding_id: str
    decision: Literal["resolved", "still_open", "insufficient"]
    decision_label: str
    note: str = ""
    decided_by: str = ""
    decided_at: datetime


class RevisionDispositionSummary(BaseModel):
    """逐项处置统计：total 为原问题数，undisposed 为尚未处置的原问题数。"""

    total: int = 0
    resolved: int = 0
    still_open: int = 0
    insufficient: int = 0
    undisposed: int = 0


class RevisionCheckRead(BaseModel):
    id: str
    task_id: str
    task_finding_id: str = ""
    original_review: RevisionReviewInfo
    new_review: RevisionReviewInfo
    created_by: str = ""
    created_at: datetime
    # 由新审查的实时状态派生：pending / ready / new_review_failed
    status: Literal["pending", "ready", "new_review_failed"]
    message: str = ""
    comparison: RevisionComparison | None = None
    # 未确认时为 null；已确认时给出结论、标签、完整意见、确认人与 UTC 时间
    confirmation: RevisionConfirmationRead | None = None
    # 整单确认的追加式更正记录（按更正时间正序）；无更正时为空列表
    amendments: list[RevisionCheckAmendmentRead] = Field(default_factory=list)
    # 逐项人工处置：按原问题顺序仅列已保存项；整单确认后只读
    dispositions: list[RevisionDispositionRead] = Field(default_factory=list)
    disposition_summary: RevisionDispositionSummary = Field(
        default_factory=RevisionDispositionSummary
    )


class RevisionCheckPage(BaseModel):
    items: list[RevisionCheckRead] = Field(default_factory=list)
    total: int = 0


class ApiKeyCreate(BaseModel):
    name: str = Field(default="", max_length=100)
    # 只读权限范围；缺省为 review:read + report:read，只能从开放接口白名单中选
    permissions: list[str] | None = None
    expires_at: datetime | None = None
    # 限流覆盖：缺省（null）用全局配置，0 表示该 Key 关闭该类限制
    rate_limit_qps: int | None = Field(default=None, ge=0, le=1000)
    daily_quota: int | None = Field(default=None, ge=0, le=1_000_000)


class ApiKeyLimitsUpdate(BaseModel):
    """限流覆盖更新：只更新请求中出现的字段，显式传 null 表示回落全局配置。"""

    rate_limit_qps: int | None = Field(default=None, ge=0, le=1000)
    daily_quota: int | None = Field(default=None, ge=0, le=1_000_000)


class ApiKeyRead(BaseModel):
    """Key 管理视图：不含明文与哈希，仅展示前缀。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    key_prefix: str
    permissions: list[str]
    created_by: str
    created_by_email: str
    created_at: datetime
    last_used_at: datetime | None = None
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    rate_limit_qps: int | None = None
    daily_quota: int | None = None


class ApiKeyCreatedRead(ApiKeyRead):
    # 明文只在创建响应中出现一次，之后任何接口都不再返回
    key: str


class ApiKeyUsageRead(ApiKeyRead):
    """Key 列表视图：附带当日用量与生效每日配额。

    `usage_today` 为当日（UTC 日界）已放行请求数；`daily_limit` 为 Key 级
    覆盖回落全局后的生效值，0 表示不限制。用量取自库内跨副本共享的
    `api_key_usage` 计数，只在列表接口返回。
    """

    usage_today: int = 0
    daily_limit: int = 0


class ApiKeyUsagePoint(BaseModel):
    """用量趋势单点：一个 UTC 日与当日已用次数（缺日由服务端补 0）。"""

    day: str
    count: int


class OpenApiMetaRead(BaseModel):
    """开放接口版本元信息（公开端点，无需 API Key）。"""

    version: str
    deprecated: bool
    # 配置原值（ISO 8601），便于集成方展示计划停用时间
    sunset_at: str
    # 实际下发的 Sunset 头（HTTP-date）；未配置、非法或未弃用时为空串
    sunset_header: str
    app_version: str
    docs: str


class ProductReviewCreate(BaseModel):
    """产品审查创建：网址与粘贴正文至少提供一项。"""

    title: str
    url: str = ""
    pasted_text: str = ""


class ProductObservationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    label: str
    status: str
    severity: str
    evidence: str = ""
    detail: dict = {}
    heuristic: str = ""
    false_positive_hint: str = ""


class ProductReviewSummaryRead(BaseModel):
    id: str
    title: str
    input_url: str
    source_kind: str
    fetch_status: str
    policy_status: str
    status: str
    verdict: str
    verdict_label: str = ""
    reviewer_status: str
    created_at: datetime


class ProductReviewPage(BaseModel):
    items: list[ProductReviewSummaryRead]
    total: int
    limit: int
    offset: int


class ProductContentReviewSummary(BaseModel):
    review_id: str
    status: str
    findings_count: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0
    gap_count: int = 0
    semantic_status: str = ""
    rule_set_version: str = ""
    error: str | None = None


class ProductReviewerNoteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: str
    model: str = ""
    prompt_version: str = ""
    target_type: str
    target_key: str
    stance: str
    comment: str
    quote: str = ""
    acknowledged_at: datetime | None = None
    acknowledged_by: str = ""
    acknowledged_reason: str = ""
    ignored_at: datetime | None = None
    ignored_by: str = ""
    ignored_reason: str = ""
    created_at: datetime


class ProductReviewerRunRead(BaseModel):
    run_id: str
    model: str = ""
    prompt_version: str = ""
    notes: list[ProductReviewerNoteRead] = []


class ProductReviewerNoteAckRequest(BaseModel):
    """单条「已处理」标记的可选原因（≤200 字）。"""

    reason: str = Field(default="", max_length=200)


class ProductReviewerNoteAckBatchRequest(BaseModel):
    note_ids: list[str] = Field(min_length=1, max_length=100)
    reason: str = Field(default="", max_length=200)


class ProductReviewerNoteIgnoreBatchRequest(BaseModel):
    note_ids: list[str] = Field(min_length=1, max_length=100)
    reason: str = Field(default="", max_length=200)


class ProductReviewerNoteUnignoreBatchRequest(BaseModel):
    note_ids: list[str] = Field(min_length=1, max_length=100)


class ProductReviewerNoteUnacknowledgeBatchRequest(BaseModel):
    note_ids: list[str] = Field(min_length=1, max_length=100)


class CrossBorderQuestionOption(BaseModel):
    key: str
    label: str


class CrossBorderQuestion(BaseModel):
    id: str
    text: str
    required: bool = True
    type: str
    options: list[CrossBorderQuestionOption] = []
    advice: str = ""
    max_length: int | None = None


class CrossBorderExemptionRead(BaseModel):
    key: str
    text: str
    citation: str


class CrossBorderTemplateRead(BaseModel):
    questionnaire_version: str
    rule_version: str
    questions: list[CrossBorderQuestion]
    exemptions: list[CrossBorderExemptionRead]


class CrossBorderCreate(BaseModel):
    title: str
    answers: dict[str, str | list[str]] = {}
    previous_id: str | None = Field(default=None, max_length=36)


class CrossBorderVersionBrief(BaseModel):
    id: str
    title: str
    version: int
    route: str
    route_label: str
    status: str
    created_at: datetime


class CrossBorderAnswerChange(BaseModel):
    id: str
    text: str
    base_value: str
    target_value: str


class CrossBorderCompareRead(BaseModel):
    base: CrossBorderVersionBrief
    target: CrossBorderVersionBrief
    route_changed: bool
    changes: list[CrossBorderAnswerChange]
    unchanged: int


class CrossBorderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    questionnaire_version: str
    rule_version: str
    answers: dict
    route: str
    route_label: str
    obligations: list
    missing: list
    citations: list
    boundary_notes: list
    conclusion: str
    status: str
    previous_id: str | None = None
    version: int = 1
    created_by: str
    created_at: datetime
    updated_at: datetime


class CrossBorderPage(BaseModel):
    items: list[CrossBorderRead]
    total: int
    limit: int
    offset: int


class ProductReviewRead(BaseModel):
    id: str
    title: str
    input_url: str
    final_url: str
    source_kind: str
    fetch_status: str
    fetch_error: str
    http_status: int
    fetched_at: datetime | None = None
    html_sha256: str
    snapshot_bytes: int
    page_title: str
    page_text_chars: int
    content_warning: str
    policy_found: bool
    policy_url: str
    policy_status: str
    document_id: str | None = None
    review_id: str | None = None
    status: str
    verdict: str
    verdict_label: str = ""
    verdict_basis: dict = {}
    reviewer_status: str
    reviewer_model: str
    reviewer_prompt_version: str
    reviewer_error: str
    reviewer_reviewed_at: datetime | None = None
    observations: list[ProductObservationRead] = []
    review_summary: ProductContentReviewSummary | None = None
    reviewer_notes: list[ProductReviewerNoteRead] = []
    created_by: str
    created_at: datetime
    updated_at: datetime


class OptimizeConversationTurn(BaseModel):
    """当前对话摘录的一条消息：只接受 user / assistant 两种角色。"""

    role: Literal["user", "assistant"]
    text: str = Field(default="", max_length=8000)


class OptimizeContext(BaseModel):
    """优化提示词的受限上下文：只含当前项目名与本次对话摘录（不含其它项目 / 历史）。"""

    project: str = Field(default="", max_length=200)
    conversation: list[OptimizeConversationTurn] = Field(default_factory=list, max_length=20)


class PromptOptimizeRequest(BaseModel):
    """优化输入框草稿：content 为待改写文本；context 可省略（当前对话与项目名）。"""

    content: str
    context: OptimizeContext | None = None


class PromptOptimizeRead(BaseModel):
    """优化结果：engine=llm 为元提示改写，engine=template 为模板兜底（未启用或模型失败）。"""

    optimized: str
    engine: Literal["llm", "template"]
    changes: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    intent: str = "other"
    model: str = ""
    prompt_version: str = ""
    duration_ms: int = 0
    degraded_reason: str = ""
    context_turns: int = 0
    context_chars: int = 0
    preferences_used: bool = False


class WorkbenchContinueItemRead(BaseModel):
    """工作台「继续处理」的一项：三类待办共用的固定契约。"""

    kind: Literal["review", "remediation", "assistant"]
    target_id: str
    title: str
    detail: str
    href: str
    badge: str
    timestamp: datetime | None = None

    @field_validator("timestamp")
    @classmethod
    def _utc_timestamp(cls, value: datetime | None) -> datetime | None:
        """对外始终输出带时区的 UTC 时间；naive 值（如 SQLite 读回）按 UTC 处理。"""
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class WorkbenchContinueRead(BaseModel):
    """固定顺序 review → remediation → assistant，每类最多一项，最多 3 项。"""

    items: list[WorkbenchContinueItemRead] = Field(default_factory=list)
