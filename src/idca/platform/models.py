import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def new_id() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(100), default="")
    # 账号资料扩展（CR-356）：头像 data URL（≤200KB）、绑定手机号 / 微信（自述信息，未做外部验证）
    avatar: Mapped[str] = mapped_column(Text, default="")
    phone: Mapped[str] = mapped_column(String(30), default="")
    wechat: Mapped[str] = mapped_column(String(60), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False)
    # 连续登录失败次数；达到阈值写入 locked_until，成功登录清零
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    roles: Mapped[list["Role"]] = relationship(secondary="user_roles", lazy="selectin")


class Role(Base):
    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_roles_tenant_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    code: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(100), default="")
    permissions: Mapped[list[str]] = mapped_column(JSON, default=list)


class RevokedToken(Base):
    """已吊销的刷新令牌，按 jti 记录。登出与刷新轮换时写入，重放直接拒绝。"""

    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True, default="")
    user_id: Mapped[str] = mapped_column(String(36), index=True, default="")
    # 与被吊销令牌的 exp 一致，过期后可清理（清理按 expires_at 过滤，需索引）
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ApiKey(Base):
    """开放接口 API Key：只保存 SHA-256 哈希，明文仅在创建响应中返回一次。"""

    __tablename__ = "api_keys"
    __table_args__ = (
        UniqueConstraint("key_hash", name="uq_api_keys_key_hash"),
        Index("ix_api_keys_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(100), default="")
    # 展示用前缀（含 idca_sk_），列表页据此辨识，完整密钥不再可见
    key_prefix: Mapped[str] = mapped_column(String(20), default="")
    key_hash: Mapped[str] = mapped_column(String(64))
    # 只读权限范围：review:read / report:read
    permissions: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_by: Mapped[str] = mapped_column(String(36), default="")
    created_by_email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # 限流覆盖：NULL 表示用全局配置，0 表示该 Key 关闭该类限制
    rate_limit_qps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    daily_quota: Mapped[int | None] = mapped_column(Integer, nullable=True)


class ApiKeyUsage(Base):
    """开放接口 Key 的每日调用计数：按 (key_id, UTC 日期) 一行，跨副本共享。

    每日配额检查与自增不在同一事务：多副本同时打满边界时可能轻微超出。
    """

    __tablename__ = "api_key_usage"
    __table_args__ = (Index("ix_api_key_usage_day", "day"),)

    key_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # UTC 日期（YYYY-MM-DD）：配额按 UTC 日界重置
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)


class OpenApiRequestLog(Base):
    """开放接口请求级审计流水：每个 /open/v1 请求一行，只追加不修改。

    旁路写入（独立会话提交），失败只记日志，不影响主流程。未通过鉴权的请求
    （401）同样记录，key_id / tenant_id 为空，用于排查集成方配置问题。
    只记录方法与路径，不落请求体、查询参数与响应内容。
    """

    __tablename__ = "open_api_request_logs"
    __table_args__ = (
        Index("ix_open_api_request_logs_tenant_created", "tenant_id", "created_at"),
        Index("ix_open_api_request_logs_key_created", "key_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), default="")
    key_id: Mapped[str] = mapped_column(String(36), default="")
    method: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(255))
    status_code: Mapped[int] = mapped_column(Integer)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(255), default="")
    trace_id: Mapped[str] = mapped_column(String(36), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class AuditLog(Base):
    """安全审计流水，只追加不修改。

    覆盖登录成功/失败、账号锁定、登出与刷新令牌吊销。写入是旁路行为，
    失败只记日志，不影响主流程。
    """

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True, default="")
    # login_success / login_failed / account_locked / logout / token_revoked
    # / document_uploaded / review_created / finding_decided / findings_decided_batch
    # / reviews_batch_created / review_retried / settings_updated / report_exported
    # / data_source_created / data_fields_imported / data_field_reclassified
    # / data_source_synced / data_fields_exported / data_fields_reclassified_batch
    # / classification_matrix_updated / api_key_created / api_key_revoked
    event: Mapped[str] = mapped_column(String(40), index=True)
    actor_id: Mapped[str] = mapped_column(String(36), default="")
    actor_email: Mapped[str] = mapped_column(String(255), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(255), default="")
    # 与响应头 X-Trace-Id 对齐的追踪标识。CR-181 前只存在 detail JSON 里无法检索，
    # 提升为带索引的一等列；detail 里的同名字段保留，兼容既有导出与消费方。
    trace_id: Mapped[str] = mapped_column(String(36), default="", index=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class UserRole(Base):
    __tablename__ = "user_roles"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # 主键 (user_id, role_id) 只覆盖 user_id 前缀；删除角色时的 CASCADE 需要 role_id 单列索引
    role_id: Mapped[str] = mapped_column(
        ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class Document(Base):
    __tablename__ = "documents"
    # 列表查询为「租户内按 created_at 倒序分页」；复合索引的最左前缀同时覆盖 tenant_id 单列过滤
    __table_args__ = (Index("ix_documents_tenant_created", "tenant_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36))
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="")
    storage_path: Mapped[str] = mapped_column(String(512), default="")
    # uploaded / parsed / failed
    status: Mapped[str] = mapped_column(String(20), default="uploaded", index=True)
    # auto / full / fragment，上传时的显式声明，决定缺口结论是「仅供参考」还是「确实缺失」
    declared_scope: Mapped[str] = mapped_column(String(16), default="auto")
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    segments: Mapped[list["Segment"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        order_by="Segment.index",
        lazy="selectin",
    )


class Segment(Base):
    """条款片段。char_start/char_end 指向原文，用于证据回跳。

    tenant_id 冗余存储，便于 PostgreSQL RLS 直接按租户隔离。
    """

    __tablename__ = "segments"
    # 序号在文档内唯一：证据回跳与条款排序都依赖该约束（迁移 0092）
    __table_args__ = (
        UniqueConstraint("document_id", "index", name="uq_segments_document_index"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    index: Mapped[int] = mapped_column(Integer)
    heading: Mapped[str] = mapped_column(String(255), default="")
    text: Mapped[str] = mapped_column(Text)
    char_start: Mapped[int] = mapped_column(Integer, default=0)
    char_end: Mapped[int] = mapped_column(Integer, default=0)

    document: Mapped[Document] = relationship(back_populates="segments")


class Review(Base):
    """一次审查任务。规则集版本随结果固化，保证结论可复现。"""

    __tablename__ = "reviews"
    # 列表查询为「租户内按 created_at 倒序分页」；复合索引的最左前缀同时覆盖 tenant_id 单列过滤
    __table_args__ = (Index("ix_reviews_tenant_created", "tenant_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36))
    document_id: Mapped[str] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    document_filename: Mapped[str] = mapped_column(String(255), default="")
    # pending / running / completed / failed
    status: Mapped[str] = mapped_column(String(20), default="pending")
    rule_set_version: Mapped[str] = mapped_column(String(50), default="")
    # disabled / ok / failed
    semantic_status: Mapped[str] = mapped_column(String(20), default="disabled")
    # 语义通道快照：执行时写入实际使用的模型与 Prompt 版本，保证结论可追溯
    semantic_model: Mapped[str] = mapped_column(String(120), default="")
    semantic_prompt_version: Mapped[str] = mapped_column(String(40), default="")
    # 文档画像：涉及的业务场景，用于收敛规则适用范围
    document_profile: Mapped[dict] = mapped_column(JSON, default=dict)
    findings_count: Mapped[int] = mapped_column(Integer, default=0)
    # 异步执行失败时的原因，成功时为空
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(36), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    findings: Mapped[list["Finding"]] = relationship(
        back_populates="review",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    job: Mapped["ReviewJob | None"] = relationship(
        back_populates="review", uselist=False, lazy="selectin", passive_deletes=True
    )

    # 复核历史：每次采纳/驳回追加一行，不随风险项状态覆盖
    decisions: Mapped[list["FindingDecision"]] = relationship(
        back_populates="review",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    @property
    def pending_count(self) -> int:
        return sum(1 for finding in self.findings if finding.status == "pending")

    @property
    def accepted_count(self) -> int:
        return sum(1 for finding in self.findings if finding.status == "accepted")

    @property
    def rejected_count(self) -> int:
        return sum(1 for finding in self.findings if finding.status == "rejected")


class ReviewJob(Base):
    """审查任务队列条目。

    审查创建时与 `Review` 同一事务落库，由 worker 从 `queued` 领取执行：
    `queued → running → done/failed`。失败且未达最大次数时按退避时间重新入队
    （`next_run_at` 为最早可领取时刻）。领取用租约互斥：`lease_owner` 记录执行实例，
    `lease_expires_at` 到期前其它副本不得接管；崩溃实例留下的任务待租约过期后回收。
    """

    __tablename__ = "review_jobs"
    # worker 领取条件为 status + next_run_at、排序为 enqueued_at；单列 status 区分度太低，改为复合索引
    __table_args__ = (
        Index(
            "ix_review_jobs_status_next_run_enqueued",
            "status",
            "next_run_at",
            "enqueued_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    review_id: Mapped[str] = mapped_column(
        ForeignKey("reviews.id", ondelete="CASCADE"), index=True
    )
    # queued / running / done / failed
    status: Mapped[str] = mapped_column(String(20), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    # 分阶段进度（0–100）：10 领取清场、25 画像、55 规则、85 合并前、100 完成；失败/重排归零
    progress: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    enqueued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 退避重排后的最早可领取时刻；为空表示立即可领取
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 租约归属实例（hostname:pid 或配置覆盖）；空表示当前无人执行
    lease_owner: Mapped[str] = mapped_column(String(120), default="", server_default="")
    # 租约到期时刻；为空按已过期处理（兼容加租约前的历史行）
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    review: Mapped[Review] = relationship(back_populates="job")


class Finding(Base):
    """风险项。必须能回溯到具体法条与原文位置。"""

    __tablename__ = "findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    review_id: Mapped[str] = mapped_column(
        ForeignKey("reviews.id", ondelete="CASCADE"), index=True
    )
    rule_id: Mapped[str] = mapped_column(String(64), index=True)
    rule_name: Mapped[str] = mapped_column(String(255), default="")
    category: Mapped[str] = mapped_column(String(50), default="通用")
    # high / medium / low
    severity: Mapped[str] = mapped_column(String(10), default="medium")
    law: Mapped[str] = mapped_column(String(200), default="")
    article: Mapped[str] = mapped_column(String(100), default="")
    # 显式法规代码（如 PIPL/DSL/CSL）：引用快照与法规变更影响按代码匹配
    law_code: Mapped[str] = mapped_column(String(32), default="")
    # 审查执行时捕获的法条引用快照（JSON）：后续法规语料更新不改历史依据
    citation_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    # rule / llm / both
    source: Mapped[str] = mapped_column(String(10), default="rule")
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    suggestion: Mapped[str] = mapped_column(Text, default="")
    # 双通道结论不一致：规则命中但语义判合规，或语义判违反但规则未命中
    conflict: Mapped[bool] = mapped_column(Boolean, default=False)
    semantic_reason: Mapped[str] = mapped_column(Text, default="")
    # pending / accepted / rejected
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    decision_note: Mapped[str] = mapped_column(Text, default="")
    decided_by: Mapped[str] = mapped_column(String(36), default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    segment_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    char_start: Mapped[int] = mapped_column(Integer, default=0)
    char_end: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    review: Mapped[Review] = relationship(back_populates="findings")
    evidences: Mapped[list["Evidence"]] = relationship(
        back_populates="finding", cascade="all, delete-orphan", lazy="selectin"
    )


class Evidence(Base):
    """证据：从原文截取的引用片段。"""

    __tablename__ = "evidences"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    finding_id: Mapped[str] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), index=True
    )
    quote: Mapped[str] = mapped_column(Text)
    char_start: Mapped[int] = mapped_column(Integer, default=0)
    char_end: Mapped[int] = mapped_column(Integer, default=0)

    finding: Mapped[Finding] = relationship(back_populates="evidences")


class FindingDecision(Base):
    """复核决策历史：每次采纳/驳回都追加一行，保留操作者、意见与时间。

    `finding_id` 不设外键：重跑审查会重建风险项，历史仍需可读，
    因此同时存 `rule_id` / `rule_name` 快照；审查删除时随 `review_id` 级联清理。
    """

    __tablename__ = "finding_decisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    review_id: Mapped[str] = mapped_column(
        ForeignKey("reviews.id", ondelete="CASCADE"), index=True
    )
    finding_id: Mapped[str] = mapped_column(String(36), index=True)
    rule_id: Mapped[str] = mapped_column(String(64), default="")
    rule_name: Mapped[str] = mapped_column(String(255), default="")
    # accepted / rejected / pending
    decision: Mapped[str] = mapped_column(String(20), default="pending")
    note: Mapped[str] = mapped_column(Text, default="")
    actor_id: Mapped[str] = mapped_column(String(36), default="")
    actor_email: Mapped[str] = mapped_column(String(120), default="")
    # 从哪条历史恢复而来；空表示本次是正常复核动作
    restored_from: Mapped[str] = mapped_column(String(36), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    review: Mapped[Review] = relationship(back_populates="decisions")


class TenantSettings(Base):
    """租户级配置。

    承载报告抬头与默认模板、分级矩阵与自定义规则、整改附件上限、自动会签人、
    整改告警接收人与整改通知邮件模板：字段为空表示回落全局 `IDCA_REPORT_*` /
    `IDCA_REMEDIATION_ATTACHMENT_*` / `IDCA_REMEDIATION_APPROVERS_BY_SEVERITY` /
    `IDCA_REMEDIATION_ALERT_RECIPIENTS` 配置与内置默认邮件模板，
    因此新租户不配置也能正常使用。
    """

    __tablename__ = "tenant_settings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    report_org_name: Mapped[str] = mapped_column(String(120), default="")
    report_title: Mapped[str] = mapped_column(String(120), default="")
    report_confidential: Mapped[str] = mapped_column(String(120), default="")
    # 分模板覆盖：{"executive": {"title": "...", "confidential": "..."}}，空值回落上面的通用配置
    report_template_branding: Mapped[dict] = mapped_column(JSON, default=dict)
    # 封面附加文案：{"recipient": "报送对象一行", "note": "附加说明（可多行）"}，
    # NULL 表示未配置，封面不显示附加文案
    report_cover: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # standard / executive / audit，与 report.TEMPLATES 保持一致
    default_template: Mapped[str] = mapped_column(String(20), default="standard")
    # Word 导出报告版式（classic / formal / business，见 report.WORD_LAYOUTS），空值使用经典版式
    report_word_layout: Mapped[str] = mapped_column(String(20), default="")
    # 分级矩阵模板 ID（knowledge/matrices），空值使用默认模板
    classification_matrix: Mapped[str] = mapped_column(String(40), default="")
    # 租户自定义识别规则（JSON 数组），优先级高于内置矩阵规则
    classification_custom_rules: Mapped[list] = mapped_column(JSON, default=list)
    # 整改附件的租户级上限：NULL 表示回落全局配置，0 表示不限制
    attachment_quota_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attachment_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 按严重程度（high/medium/low）自动带出的整改会签人：
    # NULL 表示回落全局 IDCA_REMEDIATION_APPROVERS_BY_SEVERITY，非 NULL 时整表替换
    remediation_approvers_by_severity: Mapped[dict | None] = mapped_column(
        JSON, nullable=True
    )
    # 按严重程度（high/medium/low）覆盖整改告警接收人：
    # NULL 表示回落全局 IDCA_REMEDIATION_ALERT_RECIPIENTS，非 NULL 时整表替换
    remediation_alert_recipients_by_severity: Mapped[dict | None] = mapped_column(
        JSON, nullable=True
    )
    # 单个整改任务的重开次数上限：NULL 表示回落全局 IDCA_REMEDIATION_REOPEN_LIMIT，
    # 0 表示不限制，>0 表示达到次数后拒绝重开
    remediation_reopen_limit: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    # 重开审批：NULL 表示回落全局 IDCA_REMEDIATION_REOPEN_APPROVAL，
    # True 表示关闭任务重开需他人审批，False 表示直接重开
    remediation_reopen_approval: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True
    )
    # 整改通知邮件模板：NULL 表示回落内置默认模板，非 NULL 为按事件的
    # {"subject": "...", "body": "..."} 覆盖，未列出的事件仍按内置默认渲染
    remediation_email_templates: Mapped[dict | None] = mapped_column(
        JSON, nullable=True
    )
    # 安全事件通知邮件模板：NULL 表示回落内置默认模板，非 NULL 为
    # {"subject": "...", "body": "..."} 的租户覆盖
    incident_email_template: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 法规更新单会签人（按法规代码，单法规最多 10 位）：
    # NULL 表示未覆盖、提交更新单时不自动带出；非 NULL 时整表替换，
    # 特殊键 "*" 为未命中法规时使用的默认组
    law_approvers_by_code: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 审批组：创建法规更新单/整改任务时可整体带出会签人的命名模板。
    # NULL 表示未配置；非 NULL 时为 [{"name": "...", "members": [...]}]
    approval_groups: Mapped[list | None] = mapped_column(JSON, nullable=True)
    updated_by: Mapped[str] = mapped_column(String(120), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ClassificationRuleVersion(Base):
    """自定义分级规则的保存快照：规则内容每变一次追加一版，供追溯与对账。"""

    __tablename__ = "classification_rule_versions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "version", name="uq_classification_rule_versions_tenant_version"
        ),
        Index("ix_classification_rule_versions_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    # 租户内自增版本号，从 1 开始
    version: Mapped[int] = mapped_column(Integer, default=1)
    # 保存时生效的分级矩阵，便于判断规则是在哪套模板下写的
    matrix_id: Mapped[str] = mapped_column(String(40), default="")
    # 保存后的规则快照与相对上一版的变更摘要
    rules: Mapped[list] = mapped_column(JSON, default=list)
    changes: Mapped[list] = mapped_column(JSON, default=list)
    actor_id: Mapped[str] = mapped_column(String(36), default="")
    actor_email: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DataSource(Base):
    """数据源：支持 CSV 元数据导入与数据库连接器同步。"""

    __tablename__ = "datasources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(120))
    # csv / manual / postgresql / sqlite
    kind: Mapped[str] = mapped_column(String(20), default="csv")
    description: Mapped[str] = mapped_column(String(255), default="")
    # 数据库连接器配置：{"dsn_env": "...", "schema": "...", "max_tables": 50, "sample_rows": 3}
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    # ready / error
    status: Mapped[str] = mapped_column(String(20), default="ready")
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str] = mapped_column(String(500), default="")
    # 上次同步尝试时刻：成功/失败都更新，自动同步按它 + 间隔计算是否到期
    last_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # 连续失败次数：成功同步清零，用于失败告警与前端提示
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )
    # 告警处理：确认记录操作者；静默到期前默认告警清单不展示，成功同步后一并清空
    alert_acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    alert_acknowledged_by: Mapped[str] = mapped_column(String(255), default="")
    alert_silenced_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(36), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DataSourceSync(Base):
    """同步历史：手动 / 定时 / 脚本触发的每次同步一行，成功与失败都记录。"""

    __tablename__ = "data_source_syncs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    source_id: Mapped[str] = mapped_column(String(36), index=True)
    # manual / auto / script
    trigger: Mapped[str] = mapped_column(String(20), default="manual")
    full: Mapped[bool] = mapped_column(Boolean, default=False)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(String(500), default="")
    # 计数快照：新增资产/字段、更新字段、跳过表、清理数、敏感字段
    counts: Mapped[dict] = mapped_column(JSON, default=dict)


class DataAsset(Base):
    """数据资产（库表）：同一数据源下按名称唯一。"""

    __tablename__ = "data_assets"
    __table_args__ = (UniqueConstraint("source_id", "name", name="uq_data_assets_source_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    # source_id 是唯一约束 (source_id, name) 的最左前缀，单列索引冗余，不再单独建
    source_id: Mapped[str] = mapped_column(ForeignKey("datasources.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(String(255), default="")
    # 上次内省的表结构指纹（表名/注释/列名/类型/注释），一致则同步时跳过
    meta_hash: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DataField(Base):
    """字段元数据。sample 是脱敏后的样例拼接，仅用于识别展示。"""

    __tablename__ = "data_fields"
    __table_args__ = (UniqueConstraint("asset_id", "name", name="uq_data_fields_asset_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    # asset_id 是唯一约束 (asset_id, name) 的最左前缀，单列索引冗余，不再单独建
    asset_id: Mapped[str] = mapped_column(ForeignKey("data_assets.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120))
    data_type: Mapped[str] = mapped_column(String(50), default="")
    comment: Mapped[str] = mapped_column(String(255), default="")
    sample: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Classification(Base):
    """字段当前分级结果：每字段一条，人工确认后 source=manual、status=confirmed。"""

    __tablename__ = "classifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    field_id: Mapped[str] = mapped_column(
        ForeignKey("data_fields.id", ondelete="CASCADE"), unique=True, index=True
    )
    # public / internal / personal / sensitive / unknown
    level: Mapped[str] = mapped_column(String(20), default="unknown", index=True)
    category: Mapped[str] = mapped_column(String(50), default="未识别")
    rule_id: Mapped[str] = mapped_column(String(64), default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    # 识别时使用的矩阵与版本快照：切换模板后仍能解释历史结论
    matrix_id: Mapped[str] = mapped_column(String(40), default="")
    matrix_version: Mapped[str] = mapped_column(String(40), default="")
    # rule / manual
    source: Mapped[str] = mapped_column(String(10), default="rule")
    # auto / confirmed
    status: Mapped[str] = mapped_column(String(20), default="auto")
    reviewed_by: Mapped[str] = mapped_column(String(120), default="")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ArchiveDelivery(Base):
    """归档投递记录：每个文件一行，成功与失败都落库，供对账与排障。"""

    __tablename__ = "archive_deliveries"
    __table_args__ = (
        Index("ix_archive_deliveries_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    # 归档文件所属租户；清单/签名等根目录文件为空串
    tenant_id: Mapped[str] = mapped_column(String(36), index=True, default="")
    # 相对归档根目录的路径，与清单里的 file 字段一致
    archive_file: Mapped[str] = mapped_column(String(255), default="")
    target_url: Mapped[str] = mapped_column(String(512), default="")
    # http / s3
    backend: Mapped[str] = mapped_column(String(10), default="http")
    # success / failed
    status: Mapped[str] = mapped_column(String(10), default="")
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    bytes: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AlertDelivery(Base):
    """通知投递记录：Webhook 每次发送一行，成功与失败都落库，失败按退避重试。"""

    __tablename__ = "alert_deliveries"
    __table_args__ = (
        Index("ix_alert_deliveries_status_next", "status", "next_attempt_at"),
        Index("ix_alert_deliveries_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    # 来源所属租户；法规来源为全局，写默认租户
    tenant_id: Mapped[str] = mapped_column(String(36), index=True, default="")
    # webhook
    channel: Mapped[str] = mapped_column(String(20), default="webhook")
    event: Mapped[str] = mapped_column(String(64), default="")
    target: Mapped[str] = mapped_column(String(512), default="")
    # 待重投的原始 JSON 载荷，重试时原样发送
    payload: Mapped[str] = mapped_column(Text, default="")
    payload_digest: Mapped[str] = mapped_column(String(64), default="")
    # sent / failed
    status: Mapped[str] = mapped_column(String(10), default="failed")
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    last_error: Mapped[str] = mapped_column(Text, default="")
    # 关联业务对象：整改任务 ID 或法规来源 ID
    related_id: Mapped[str] = mapped_column(String(36), default="")
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class LawQaRecord(Base):
    """法规问答记录：按租户保存提问与完整结论快照，供回溯与导出。"""

    __tablename__ = "law_qa_records"
    __table_args__ = (
        Index("ix_law_qa_records_tenant_created", "tenant_id", "created_at"),
        Index(
            "ix_law_qa_records_tenant_session",
            "tenant_id",
            "session_id",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    question: Mapped[str] = mapped_column(Text)
    law_code: Mapped[str] = mapped_column(String(40), default="")
    # 多轮会话编号：首轮由后端生成，后续追问携带；空表示历史单轮记录
    session_id: Mapped[str] = mapped_column(String(36), default="")
    # 生成该答案时的 Prompt 版本；旧记录由迁移 0044 从 result JSON 回填，空表示未记录
    prompt_version: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(10), default="answered")
    refusal_reason: Mapped[str] = mapped_column(Text, default="")
    conclusion: Mapped[str] = mapped_column(Text, default="")
    # 完整 LawAskRead 快照（依据、条件、例外、建议、召回条号与置信度）
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    # 用户反馈：helpful / unhelpful，空表示未反馈；同一记录只保留最后一次
    feedback: Mapped[str] = mapped_column(String(10), default="")
    feedback_note: Mapped[str] = mapped_column(Text, default="")
    # 差评原因分类代码（见 qa_history.FEEDBACK_REASONS），空表示未注明或好评
    feedback_reason: Mapped[str] = mapped_column(String(32), default="")
    feedback_by: Mapped[str] = mapped_column(String(255), default="")
    feedback_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LawQaSessionTitle(Base):
    """法规问答会话标题覆盖：会话由记录聚合推导，重命名以覆盖表持久化。

    按租户隔离；同一会话至多一行。会话记录全部删除后覆盖行不再被读取，
    随会话删除接口一并清理。
    """

    __tablename__ = "law_qa_session_titles"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "session_id", name="uq_law_qa_session_titles_tenant_session"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    session_id: Mapped[str] = mapped_column(String(36))
    title: Mapped[str] = mapped_column(String(60))
    updated_by: Mapped[str] = mapped_column(String(120), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class LawArticle(Base):
    """法规条文：全租户共享的公共参考数据，按「法规代码 + 条文号」唯一。

    法条本身没有标题，`topic` 是编者归纳的检索要点，只用于列表展示与排序。
    """

    __tablename__ = "law_articles"
    __table_args__ = (
        UniqueConstraint("law_code", "article_no", name="uq_law_articles_code_no"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    # 法规代码：PIPL=个人信息保护法，后续可扩 DSL、数安法等
    law_code: Mapped[str] = mapped_column(String(32), index=True)
    law_name: Mapped[str] = mapped_column(String(128))
    article_no: Mapped[str] = mapped_column(String(32), index=True)
    topic: Mapped[str] = mapped_column(String(160), default="")
    content: Mapped[str] = mapped_column(Text)
    # 施行日期与官方链接：引用溯源用，日期统一存 ISO 字符串，避免跨库时区差异
    effective_date: Mapped[str] = mapped_column(String(10), default="")
    source_url: Mapped[str] = mapped_column(String(512), default="")
    # 语料版本：语料更新时整体递增，检索结果可回溯到某一版
    corpus_version: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class LawCorpusUpdate(Base):
    """法规语料更新单：待审的语料快照、与现行条文的差异、受影响的规则。

    与 `law_articles` 一样全租户共享（公共参考数据）；`payload` 存规范化后的完整语料，
    审批通过后据此重写条文表，`diff` / `affected_rules` 是提交时的快照，便于事后复核。
    """

    __tablename__ = "law_corpus_updates"
    __table_args__ = (
        Index("ix_law_corpus_updates_law_status", "law_code", "status"),
        Index("ix_law_corpus_updates_created", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    law_code: Mapped[str] = mapped_column(String(32), index=True)
    law_name: Mapped[str] = mapped_column(String(128), default="")
    # 提交语料声明的版本，与库里现行版本对比
    corpus_version: Mapped[str] = mapped_column(String(32), default="")
    previous_version: Mapped[str] = mapped_column(String(32), default="")
    # pending / applied / discarded
    status: Mapped[str] = mapped_column(String(20), default="pending")
    note: Mapped[str] = mapped_column(Text, default="")
    # 规范化后的完整语料，含法规元信息与 articles 列表
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    # {added: [...], updated: [...], removed: [...], unchanged: n}
    diff: Mapped[dict] = mapped_column(JSON, default=dict)
    # [{rule_id, name, article, severity, changed_articles}]
    affected_rules: Mapped[list] = mapped_column(JSON, default=list)
    # 会签人邮箱列表；为空时不要求会签，任一 law:write 可直接应用
    approvers: Mapped[list] = mapped_column(JSON, default=list)
    approval_threshold: Mapped[int] = mapped_column(Integer, default=1)
    # 应用前的条文快照（仅本次变化/删除的条文），用于一键回滚
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(255), default="")
    applied_by: Mapped[str] = mapped_column(String(255), default="")
    applied_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    rolled_back_by: Mapped[str] = mapped_column(String(255), default="")
    rolled_back_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # 回滚会签：配置了会签人的更新单，回滚先登记为申请，达到阈值后自动执行
    rollback_requested_by: Mapped[str] = mapped_column(String(255), default="")
    rollback_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LawCorpusUpdateApproval(Base):
    """法规更新单会签：每人一行，记录当前结论与意见；历史异议见审计流水。"""

    __tablename__ = "law_corpus_update_approvals"
    __table_args__ = (
        UniqueConstraint(
            "update_id",
            "approver_email",
            name="uq_law_corpus_update_approvals_update_approver",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    update_id: Mapped[str] = mapped_column(
        ForeignKey("law_corpus_updates.id", ondelete="CASCADE"), index=True
    )
    approver_email: Mapped[str] = mapped_column(String(255))
    # pending / approved / rejected
    decision: Mapped[str] = mapped_column(String(20), default="pending")
    note: Mapped[str] = mapped_column(Text, default="")
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LawCorpusRollbackApproval(Base):
    """法规更新单回滚会签：每人一行，记录当前一轮的结论与意见；历史见审计流水。"""

    __tablename__ = "law_corpus_rollback_approvals"
    __table_args__ = (
        UniqueConstraint(
            "update_id",
            "approver_email",
            name="uq_law_corpus_rollback_approvals_update_approver",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    update_id: Mapped[str] = mapped_column(
        ForeignKey("law_corpus_updates.id", ondelete="CASCADE"), index=True
    )
    approver_email: Mapped[str] = mapped_column(String(255))
    # pending / approved / rejected
    decision: Mapped[str] = mapped_column(String(20), default="pending")
    note: Mapped[str] = mapped_column(Text, default="")
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LawSourceWatch(Base):
    """法规来源监听：定时抓取来源页，按归一化正文的 SHA-256 指纹判断是否变化。

    与 `law_articles` 一致全租户共享。`status=changed` 表示自上次人工确认以来内容
    变过，巡检不会把标记自动清掉，避免一次变化在下一轮被「未变化」覆盖。
    """

    __tablename__ = "law_source_watches"
    __table_args__ = (
        UniqueConstraint("law_code", "url", name="uq_law_source_watches_law_url"),
        Index("ix_law_source_watches_status", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    law_code: Mapped[str] = mapped_column(String(32), index=True)
    law_name: Mapped[str] = mapped_column(String(128), default="")
    url: Mapped[str] = mapped_column(String(1024))
    # 归一化正文的指纹；空表示尚未建立基线
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    # 按「第X条」切段后的逐段指纹，用于定位受影响条号
    segment_fingerprints: Mapped[dict] = mapped_column(JSON, default=dict)
    # 上一次成功抓取的逐条正文快照（整页超过上限时存空字典，逐字 diff 退回不可用）
    section_texts: Mapped[dict] = mapped_column(JSON, default=dict)
    # 最近一次发生变化时受影响的条号，人工确认后清空
    changed_sections: Mapped[list] = mapped_column(JSON, default=list)
    # ok / changed / error
    status: Mapped[str] = mapped_column(String(20), default="ok")
    error: Mapped[str] = mapped_column(Text, default="")
    check_interval_minutes: Mapped[int] = mapped_column(Integer, default=1440)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # 变化后自动生成的待审更新单，以及「法规 + 变化条号 + 内容指纹」去重签名
    draft_update_id: Mapped[str] = mapped_column(String(36), default="")
    draft_signature: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LawSourceChange(Base):
    """法规来源变化历史：每次指纹变化留一条，人工确认只置确认时间不删记录。

    与 `law_source_watches` 一致全租户共享；只记受影响条号、内容指纹与有上限的
    逐字差异（没有旧正文快照或超限时差异为空），不存整页正文。
    """

    __tablename__ = "law_source_changes"
    __table_args__ = (
        Index("ix_law_source_changes_source_time", "source_id", "detected_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source_id: Mapped[str] = mapped_column(String(36), index=True)
    law_code: Mapped[str] = mapped_column(String(32), default="")
    changed_sections: Mapped[list] = mapped_column(JSON, default=list)
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    # 受影响条号的逐字差异：{sections: [{article_no, status, segments}], truncated}
    diff: Mapped[dict] = mapped_column(JSON, default=dict)
    # manual（页面/接口触发）/ auto（巡检触发）
    trigger: Mapped[str] = mapped_column(String(20), default="auto")
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    acknowledged_by: Mapped[str] = mapped_column(String(128), default="")


class DpiaAssessment(Base):
    """个人信息保护影响评估：问卷答案、评分与结论快照。"""

    __tablename__ = "dpia_assessments"
    __table_args__ = (
        Index("ix_dpia_assessments_tenant_created", "tenant_id", "created_at"),
        # 一个评估最多一个后继版本（防并发分叉，CR-328）；首评 previous_id 为空不受约束
        Index(
            "uq_dpia_assessments_successor",
            "tenant_id",
            "previous_id",
            unique=True,
            sqlite_where=text("previous_id IS NOT NULL"),
            postgresql_where=text("previous_id IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(200))
    # 场景代码与名称快照：模板调整后旧评估仍可解释
    scenario: Mapped[str] = mapped_column(String(40), default="general")
    scenario_name: Mapped[str] = mapped_column(String(120), default="")
    # {question_id: option_key}
    answers: Mapped[dict] = mapped_column(JSON, default=dict)
    score: Mapped[int] = mapped_column(Integer, default=0)
    # high / medium / low
    risk_level: Mapped[str] = mapped_column(String(10), default="low")
    mandatory_missing: Mapped[list] = mapped_column(JSON, default=list)
    conclusion: Mapped[str] = mapped_column(Text, default="")
    # draft（必答项未填完）/ completed
    status: Mapped[str] = mapped_column(String(20), default="completed")
    # 再评估链：指向上一次评估（同租户），version 从 1 起递增
    previous_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class DataIncident(Base):
    """个人信息安全事件：登记、通知义务判定与 72 小时上报时限。"""

    __tablename__ = "data_incidents"
    __table_args__ = (
        Index("ix_data_incidents_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(200))
    # 发现时间：72 小时时限的起算点
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    occurred_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # 事件类别与影响规模，用于通知义务判定
    categories: Mapped[list] = mapped_column(JSON, default=list)
    affected_count: Mapped[int] = mapped_column(Integer, default=0)
    severity: Mapped[str] = mapped_column(String(10), default="medium")
    description: Mapped[str] = mapped_column(Text, default="")
    measures: Mapped[str] = mapped_column(Text, default="")
    # reported / assessing / notifying / closed
    status: Mapped[str] = mapped_column(String(20), default="reported")
    # 判定结果：是否应当通知监管与个人
    notify_regulator: Mapped[bool] = mapped_column(Boolean, default=False)
    notify_individuals: Mapped[bool] = mapped_column(Boolean, default=False)
    notified_regulator_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    notified_individuals_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class RemediationTask(Base):
    """整改任务：风险 → 责任人 → 期限 → 复验 → 关闭 的轻量闭环。"""

    __tablename__ = "remediation_tasks"
    __table_args__ = (
        Index("ix_remediation_tasks_tenant_status", "tenant_id", "status"),
        Index("ix_remediation_tasks_tenant_due", "tenant_id", "due_at"),
        Index("ix_remediation_tasks_tenant_finding", "tenant_id", "finding_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(200))
    # 来源：manual / review / dpia / incident，可挂来源单号便于回溯
    source: Mapped[str] = mapped_column(String(20), default="manual")
    source_id: Mapped[str] = mapped_column(String(36), default="")
    # 由审查结论生成时记录风险项 id；为空表示手工创建或其它来源
    finding_id: Mapped[str] = mapped_column(String(36), default="")
    severity: Mapped[str] = mapped_column(String(10), default="medium")
    owner_email: Mapped[str] = mapped_column(String(255), default="")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    # 会签人邮箱列表；为空时保持原「单人复验」语义
    approvers: Mapped[list] = mapped_column(JSON, default=list)
    # 通过会签所需人数，默认 1；有会签人时不得超过人数
    approval_threshold: Mapped[int] = mapped_column(Integer, default=1)
    # open / in_progress / pending_review / verified / closed
    status: Mapped[str] = mapped_column(String(20), default="open")
    verification_note: Mapped[str] = mapped_column(Text, default="")
    verified_by: Mapped[str] = mapped_column(String(255), default="")
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # 临近到期提醒与超期升级各写一次，由巡检任务置位
    reminder_sent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    escalated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # 累计重开次数：每次 closed → open 加 1，用于重开上限与统计
    reopen_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )
    created_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class RemediationEvent(Base):
    """整改流转记录：每次创建、提交、复验、驳回、关闭追加一行，不覆盖历史。"""

    __tablename__ = "remediation_events"
    __table_args__ = (
        Index("ix_remediation_events_task_created", "task_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    task_id: Mapped[str] = mapped_column(
        ForeignKey("remediation_tasks.id", ondelete="CASCADE"), index=True
    )
    action: Mapped[str] = mapped_column(String(20))
    from_status: Mapped[str] = mapped_column(String(20), default="")
    to_status: Mapped[str] = mapped_column(String(20), default="")
    actor_email: Mapped[str] = mapped_column(String(255), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class RemediationReopenRequest(Base):
    """整改任务重开申请：开启重开审批后，关闭任务的重开先落一条待审批申请。

    同一任务同一时刻最多一条 pending；通过后任务回到 open 并累计重开次数，
    驳回则任务保持 closed。申请与审批结果只增不改（决策写回同一行）。
    """

    __tablename__ = "remediation_reopen_requests"
    __table_args__ = (
        Index(
            "ix_remediation_reopen_requests_tenant_status", "tenant_id", "status"
        ),
        Index("ix_remediation_reopen_requests_task_status", "task_id", "status"),
        # 同一任务同一时刻最多一条 pending 申请（防并发重复申请，CR-329）
        Index(
            "uq_remediation_reopen_requests_pending",
            "tenant_id",
            "task_id",
            unique=True,
            sqlite_where=text("status = 'pending'"),
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    task_id: Mapped[str] = mapped_column(
        ForeignKey("remediation_tasks.id", ondelete="CASCADE"), index=True
    )
    requested_by: Mapped[str] = mapped_column(String(255), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    # pending / approved / rejected
    status: Mapped[str] = mapped_column(String(20), default="pending")
    decided_by: Mapped[str] = mapped_column(String(255), default="")
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decision_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class RemediationAttachment(Base):
    """整改附件：整改过程留证（截图、补充材料），文件落本地存储，元信息入库。"""

    __tablename__ = "remediation_attachments"
    __table_args__ = (
        Index("ix_remediation_attachments_tenant_task", "tenant_id", "task_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    task_id: Mapped[str] = mapped_column(
        ForeignKey("remediation_tasks.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(120), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str] = mapped_column(String(64), default="")
    storage_path: Mapped[str] = mapped_column(Text, default="")
    uploaded_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class RemediationApproval(Base):
    """整改会签：每位审批人一行，记录当前结论与意见，不覆盖历史（历史见事件表）。"""

    __tablename__ = "remediation_approvals"
    __table_args__ = (
        UniqueConstraint(
            "task_id", "approver_email", name="uq_remediation_approvals_task_approver"
        ),
        Index("ix_remediation_approvals_tenant_decision", "tenant_id", "decision"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    task_id: Mapped[str] = mapped_column(
        ForeignKey("remediation_tasks.id", ondelete="CASCADE"), index=True
    )
    approver_email: Mapped[str] = mapped_column(String(255))
    # pending / approved / rejected
    decision: Mapped[str] = mapped_column(String(20), default="pending")
    note: Mapped[str] = mapped_column(Text, default="")
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ProductReview(Base):
    """产品/平台合规审查：一次网页取证 + 政策内容审查 + 页面观测的聚合。"""

    __tablename__ = "product_reviews"
    __table_args__ = (
        Index("ix_product_reviews_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(200))
    input_url: Mapped[str] = mapped_column(String(1024), default="")
    # 重定向后的最终地址：快照证据的一部分
    final_url: Mapped[str] = mapped_column(String(1024), default="")
    # url=在线抓取；pasted=粘贴正文（抓取失败或未提供网址）
    source_kind: Mapped[str] = mapped_column(String(16), default="url")
    # ok / failed / skipped
    fetch_status: Mapped[str] = mapped_column(String(16), default="skipped")
    fetch_error: Mapped[str] = mapped_column(Text, default="")
    http_status: Mapped[int] = mapped_column(Integer, default=0)
    fetched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    html_sha256: Mapped[str] = mapped_column(String(64), default="")
    # 原始 HTML 的 gzip 快照（解码后上限 2 MB，见 platform/webfetch.py）
    snapshot_gzip: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    snapshot_bytes: Mapped[int] = mapped_column(Integer, default=0)
    fetch_meta: Mapped[dict] = mapped_column(JSON, default=dict)
    page_title: Mapped[str] = mapped_column(String(255), default="")
    page_text_chars: Mapped[int] = mapped_column(Integer, default=0)
    policy_found: Mapped[bool] = mapped_column(Boolean, default=False)
    policy_url: Mapped[str] = mapped_column(String(1024), default="")
    # fetched / failed / absent / unknown
    policy_status: Mapped[str] = mapped_column(String(20), default="unknown")
    policy_sha256: Mapped[str] = mapped_column(String(64), default="")
    policy_fetched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    document_id: Mapped[str | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    review_id: Mapped[str | None] = mapped_column(
        ForeignKey("reviews.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # pending / running / completed / failed
    status: Mapped[str] = mapped_column(String(20), default="pending")
    # high_risk / attention / no_issue（展示层映射中文标签）
    verdict: Mapped[str] = mapped_column(String(20), default="")
    verdict_basis: Mapped[dict] = mapped_column(JSON, default=dict)
    content_warning: Mapped[str] = mapped_column(String(255), default="")
    # none / ok / failed
    reviewer_status: Mapped[str] = mapped_column(String(20), default="none")
    reviewer_model: Mapped[str] = mapped_column(String(120), default="")
    reviewer_prompt_version: Mapped[str] = mapped_column(String(40), default="")
    reviewer_error: Mapped[str] = mapped_column(Text, default="")
    reviewer_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    observations: Mapped[list["ProductObservation"]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="ProductObservation.key",
    )


class ProductObservation(Base):
    """页面观测项：启发式证据 + 误报提示，与政策审查结论并列。"""

    __tablename__ = "product_observations"
    __table_args__ = (
        UniqueConstraint(
            "product_review_id", "key", name="uq_product_observations_review_key"
        ),
        Index("ix_product_observations_tenant_review", "tenant_id", "product_review_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    product_review_id: Mapped[str] = mapped_column(
        ForeignKey("product_reviews.id", ondelete="CASCADE"), index=True
    )
    key: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(200), default="")
    # present / absent / unknown / warning
    status: Mapped[str] = mapped_column(String(16), default="unknown")
    # info / low / medium / high
    severity: Mapped[str] = mapped_column(String(10), default="info")
    evidence: Mapped[str] = mapped_column(Text, default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    heuristic: Mapped[str] = mapped_column(String(500), default="")
    false_positive_hint: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    product: Mapped["ProductReview"] = relationship(back_populates="observations")


class ProductReviewerNote(Base):
    """独立复核 agent 的逐条意见：只追加、不改变主结论。"""

    __tablename__ = "product_reviewer_notes"
    __table_args__ = (
        Index("ix_product_reviewer_notes_review_run", "product_review_id", "run_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    product_review_id: Mapped[str] = mapped_column(
        ForeignKey("product_reviews.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[str] = mapped_column(String(36), default=new_id)
    model: Mapped[str] = mapped_column(String(120), default="")
    prompt_version: Mapped[str] = mapped_column(String(40), default="")
    # conclusion / observation / finding / report
    target_type: Mapped[str] = mapped_column(String(20), default="conclusion")
    target_key: Mapped[str] = mapped_column(String(80), default="")
    # support / question / supplement
    stance: Mapped[str] = mapped_column(String(16), default="support")
    comment: Mapped[str] = mapped_column(Text, default="")
    quote: Mapped[str] = mapped_column(Text, default="")
    # 人工「已处理」标记：复核意见不改变结论，但可被责任人认领并留痕
    acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    acknowledged_by: Mapped[str] = mapped_column(String(120), default="")
    # 标记原因（可选、≤200 字）：随标记写入，撤销时一并清除
    acknowledged_reason: Mapped[str] = mapped_column(Text, default="")
    # 人工「忽略」标记：认定无需处理；与已处理互相独立，报告展示时忽略优先
    ignored_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ignored_by: Mapped[str] = mapped_column(String(120), default="")
    ignored_reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

class CrossBorderAssessment(Base):
    """企业数据出境评估：问卷答案、路径判定与义务清单快照。"""

    __tablename__ = "cross_border_assessments"
    __table_args__ = (
        Index("ix_cross_border_assessments_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(200))
    # 问卷与规则版本快照：模板或口径调整不影响历史评估
    questionnaire_version: Mapped[str] = mapped_column(String(40), default="")
    rule_version: Mapped[str] = mapped_column(String(40), default="")
    # {question_id: option_key} 或 {question_id: [option_key...]}
    answers: Mapped[dict] = mapped_column(JSON, default=dict)
    # security_assessment / standard_contract_or_certification / exempt / boundary / ""
    route: Mapped[str] = mapped_column(String(30), default="")
    route_label: Mapped[str] = mapped_column(String(60), default="")
    obligations: Mapped[list] = mapped_column(JSON, default=list)
    missing: Mapped[list] = mapped_column(JSON, default=list)
    citations: Mapped[list] = mapped_column(JSON, default=list)
    boundary_notes: Mapped[list] = mapped_column(JSON, default=list)
    conclusion: Mapped[str] = mapped_column(Text, default="")
    # completed / draft（必答项未填完）
    status: Mapped[str] = mapped_column(String(20), default="completed")
    # 再评估链：指向上一次评估（同租户），version 从 1 起递增
    previous_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UserAssistantPrefs(Base):
    """账号级「助手偏好」：通用人设提示词、个性、常用行为风格（CR-352）。

    每用户一行；三字段均为空串表示未设置。只按登录用户本人读写，
    「优化提示词」时注入元提示，供模型判断改写后的语气与详略；
    不读取他人或其它项目的记录。
    """

    __tablename__ = "user_assistant_prefs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    # 通用人设提示词（≤500 字）；个性（≤200 字）；常用行为风格（≤200 字）
    persona_prompt: Mapped[str] = mapped_column(Text, default="")
    personality: Mapped[str] = mapped_column(String(200), default="")
    behavior_style: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PromptOptimizeUsage(Base):
    """提示词每日优化额度计数：按用户 + UTC 日期累计，跨副本共享（CR-356）。

    每用户每日一行；`count` 为该 UTC 日已放行（已计费）的优化请求次数。
    额度取自 `IDCA_PROMPT_OPTIMIZE_DAILY_QUOTA`（0 表示不限制）。
    """

    __tablename__ = "prompt_optimize_usage"
    __table_args__ = (
        UniqueConstraint("user_id", "day", name="uq_prompt_optimize_usage_user_day"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    day: Mapped[str] = mapped_column(String(10))
    count: Mapped[int] = mapped_column(Integer, default=0)


class AssistantPreferences(Base):
    """对话助手运行配置（每用户一行，CR-369）。

    权限档位 / 模型 / MCP 连接器开关都保存在服务端，运行时会重新校验并
    按此快照执行；前端不再用 localStorage 决定助手能力。默认最保守：
    `view`（只读）、`auto`（服务端默认）、不启用任何 MCP 连接器。
    """

    __tablename__ = "assistant_preferences"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    # view / workspace / full / auto_review（服务端枚举，见 assistant.preferences）
    permission_mode: Mapped[str] = mapped_column(String(20), default="view")
    # auto / local / 服务端配置的模型 id（运行时按目录再次校验）
    model_id: Mapped[str] = mapped_column(String(120), default="auto")
    # 已启用的 MCP 连接器 id 列表（仅允许已由服务端配置的服务器）
    mcp_connectors: Mapped[list[str]] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AssistantSession(Base):
    """对话助手的服务端会话（CR-369）：租户 + 用户隔离，可恢复 / 分叉。"""

    __tablename__ = "assistant_sessions"
    __table_args__ = (
        Index(
            "ix_assistant_sessions_owner_updated",
            "tenant_id",
            "user_id",
            "updated_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(120), default="")
    project: Mapped[str] = mapped_column(String(120), default="")
    # 从哪个会话分叉而来（只记录源 id，不建立硬外键，源会话可独立删除）
    forked_from_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 会话级运行互斥（CR-371）：当前持有运行的 id 与租约到期时间。
    # 用条件 UPDATE 抢占；流结束/取消时释放，进程崩溃则租约到期后可被接管。
    active_run_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    active_run_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # 服务端上下文压缩（CR-373）：较早轮次的摘要；load_history_messages 会把它
    # 放在历史最前，原 runs 保留但被标记 compacted、不再进入模型上下文。
    history_summary: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AssistantRun(Base):
    """一次助手运行（CR-369）：保存输入、最终回复、过程与用量元数据。

    用户正文与会话回复属于会话数据本身（用于恢复），按会话留存策略清理；
    审计流水仍只记元数据。`status` 为 running / completed / failed / cancelled。
    """

    __tablename__ = "assistant_runs"
    __table_args__ = (
        Index("ix_assistant_runs_session_created", "session_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(String(20), default="running")
    engine: Mapped[str] = mapped_column(String(20), default="")
    model: Mapped[str] = mapped_column(String(120), default="")
    # 运行时快照：view / workspace / full / auto_review
    permission_profile: Mapped[str] = mapped_column(String(20), default="view")
    intent: Mapped[str] = mapped_column(String(50), default="")
    num_turns: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    user_text: Mapped[str] = mapped_column(Text, default="")
    reply: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 与前端 Message.trace 同形：[{id, kind, text/name/title/input, status, summary}]
    trace: Mapped[list] = mapped_column(JSON, default=list)
    error_message: Mapped[str] = mapped_column(String(255), default="")
    usage: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 是否已被服务端上下文压缩（仍保留在 assistant_runs 供审计/回溯）
    compacted: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AssistantRunEvent(Base):
    """运行期间对外发送的 SSE 事件（CR-369），用于断线/审计回放与证据留存。

    与 `assistant_runs.trace/reply` 有冗余：trace/reply 是恢复会话的紧凑视图，
    事件表保留原始事件流。事件按 run 清理，单次运行事件数有上限（运行时截断）。
    """

    __tablename__ = "assistant_run_events"
    __table_args__ = (
        UniqueConstraint("run_id", "seq", name="uq_assistant_run_events_run_seq"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    type: Mapped[str] = mapped_column(String(30), default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AssistantUsageDaily(Base):
    """助手按用户 + UTC 日的 token / 运行用量账本（CR-375）。

    用于每日 token 配额与成本观测；本地确定性规划的运行也计 runs/tool_calls，
    但没有 token 时 token 字段为 0。跨副本共享（数据库唯一键 + 原子自增）。
    """

    __tablename__ = "assistant_usage_daily"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "day", name="uq_assistant_usage_daily_user_day"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    day: Mapped[str] = mapped_column(String(10))
    runs: Mapped[int] = mapped_column(Integer, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    compressions: Mapped[int] = mapped_column(Integer, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AssistantMcpServer(Base):
    """租户级 MCP 服务器配置（CR-377）。

    由有 settings:write 的租户管理员配置；token 加密存储（`token_encrypted`），
    接口不返回明文；`allowed_tools` 为空列表表示允许该服务器全部只读工具。
    环境变量 `IDCA_ASSISTANT_MCP_SERVERS` 仍作为全局兜底配置保留。
    """

    __tablename__ = "assistant_mcp_servers"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "connector", name="uq_assistant_mcp_servers_tenant_connector"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    connector: Mapped[str] = mapped_column(String(24))
    name: Mapped[str] = mapped_column(String(120), default="")
    url: Mapped[str] = mapped_column(String(500))
    token_encrypted: Mapped[str] = mapped_column(Text, default="")
    permission: Mapped[str] = mapped_column(String(50), default="law:read")
    read_only: Mapped[bool] = mapped_column(Boolean, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    allowed_tools: Mapped[list] = mapped_column(JSON, default=list)
    allow_private_networks: Mapped[bool] = mapped_column(Boolean, default=False)
    timeout_seconds: Mapped[float] = mapped_column(Float, default=15.0)
    created_by: Mapped[str] = mapped_column(String(36), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UserUiPreferences(Base):
    """用户个人设置中心偏好（CR-384）：外观 / 通用 / 工具内容注入防护。

    每用户一行；`tenant_id` 仅用于隔离与审计。与 `assistant_preferences`
    （权限档位 / 模型 / MCP 开关）和人设偏好分开，避免互改整表。
    """

    __tablename__ = "user_ui_preferences"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    # light / dark / system
    theme_mode: Mapped[str] = mapped_column(String(10), default="system")
    # default / warm / forest / violet
    theme_accent: Mapped[str] = mapped_column(String(20), default="default")
    # sm / md / lg / xl / xxl（仅作用于对话正文）
    font_size: Mapped[str] = mapped_column(String(10), default="md")
    # same / new_tab（对话内助手操作链接）
    link_open_mode: Mapped[str] = mapped_column(String(10), default="same")
    # 工具返回内容注入防护（运行时 execute_tool 实际生效）
    tool_content_guard: Mapped[bool] = mapped_column(Boolean, default=True)
    # 应用背景板（CR-20261225-465）：default 跟随主题 / color 纯色 / image 图片
    background_mode: Mapped[str] = mapped_column(String(12), default="default")
    background_color: Mapped[str] = mapped_column(String(20), default="#f5f7f9")
    # 自定义背景图片（压缩后的 data:image/...;base64 URL；为空表示未设置）
    background_image: Mapped[str] = mapped_column(Text, default="")
    # 图片遮罩透明度（0–90，百分比）；越高文字越清晰
    background_dim: Mapped[int] = mapped_column(Integer, default=55)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class KnowledgeBase(Base):
    """账号级个人知识库（云端模式）：按 tenant_id + user_id 归属，仅本人可见。

    每个用户可建多个知识库；`name` 在「租户 + 用户」内唯一（应用层按 casefold
    判重，数据库唯一约束兜底）。删除时由服务层显式清理 notes / revisions / chunks。
    """

    __tablename__ = "knowledge_bases"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "user_id", "name", name="uq_knowledge_bases_owner_name"
        ),
        Index("ix_knowledge_bases_owner_updated", "tenant_id", "user_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class KnowledgeNote(Base):
    """知识库内的 Markdown 笔记：标题在同库内唯一（应用层 casefold + 唯一约束兜底）。"""

    __tablename__ = "knowledge_notes"
    __table_args__ = (
        UniqueConstraint("kb_id", "title", name="uq_knowledge_notes_kb_title"),
        Index("ix_knowledge_notes_kb_folder", "kb_id", "folder"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    kb_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(120))
    folder: Mapped[str] = mapped_column(String(200), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    extra_frontmatter: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class KnowledgeNoteRevision(Base):
    """笔记历史版本快照：每次更新 / 恢复前写入旧状态，每篇最多保留 50 条。"""

    __tablename__ = "knowledge_note_revisions"
    __table_args__ = (
        Index("ix_knowledge_revisions_note_saved", "note_id", "saved_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    kb_id: Mapped[str] = mapped_column(String(36), index=True)
    note_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_notes.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(120), default="")
    folder: Mapped[str] = mapped_column(String(200), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    aliases: Mapped[list] = mapped_column(JSON, default=list)
    extra_frontmatter: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    saved_by: Mapped[str] = mapped_column(String(255), default="")
    saved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class KnowledgeChunk(Base):
    """笔记的检索分块：`content[start:end]` 恒等于 `content` 字段，供引用核验与摘录。"""

    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        Index("ix_knowledge_chunks_kb_note", "kb_id", "note_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    kb_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"), index=True
    )
    note_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_notes.id", ondelete="CASCADE"), index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, default=0)
    heading: Mapped[str] = mapped_column(String(300), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    char_start: Mapped[int] = mapped_column(Integer, default=0)
    char_end: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class KnowledgeLocalBase(Base):
    """本地优先知识库的分知识库登记（每账号一个总知识库 = 账号目录）。

    - `dir_name` 是账号目录下的子目录名，同账号唯一；真实笔记是磁盘上的 `.md` 文件。
    - `sync_enabled=True` 时 `knowledge_bases` 存在同 `id` 的云端副本（本地为唯一写源）。
    - `name` / `dir_name` 的 casefold 唯一性由应用层保证，数据库唯一约束兜底。
    """

    __tablename__ = "knowledge_local_bases"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "user_id", "name", name="uq_knowledge_local_bases_owner_name"
        ),
        UniqueConstraint(
            "tenant_id",
            "user_id",
            "dir_name",
            name="uq_knowledge_local_bases_owner_dir",
        ),
        Index(
            "ix_knowledge_local_bases_owner_updated",
            "tenant_id",
            "user_id",
            "updated_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(String(200), default="")
    dir_name: Mapped[str] = mapped_column(String(120))
    sync_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    sync_error: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class KnowledgeQaRecord(Base):
    """本地知识库问答记录：问答时的回答与引用快照落库，历史可回看与对比。

    - 只按 ``tenant_id + user_id`` 隔离；``base_id`` 是本地分知识库 id，不建外键：
      总知识库不是数据库记录，分知识库删除后历史仍可查看（对比返回 base_missing）。
    - ``citations`` 存问答时的引用快照（index / note_id / note_title / folder /
      heading / quote / score / chunk_index / note_sha256 / note_char_count），
      读取详情时只与当前笔记实时对比，绝不用当前笔记覆盖快照。
    """

    __tablename__ = "knowledge_qa_records"
    __table_args__ = (
        Index(
            "ix_knowledge_qa_records_owner_created",
            "tenant_id",
            "user_id",
            "created_at",
        ),
        Index(
            "ix_knowledge_qa_records_owner_base_created",
            "tenant_id",
            "user_id",
            "base_id",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    base_id: Mapped[str] = mapped_column(String(36), index=True)
    base_name: Mapped[str] = mapped_column(String(120), default="")
    question: Mapped[str] = mapped_column(Text, default="")
    answer: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="answered")
    engine: Mapped[str] = mapped_column(String(40), default="")
    model: Mapped[str] = mapped_column(String(120), default="")
    prompt_version: Mapped[str] = mapped_column(String(40), default="")
    degraded_reason: Mapped[str] = mapped_column(Text, default="")
    top_k: Mapped[int] = mapped_column(Integer, default=5)
    retrieved_count: Mapped[int] = mapped_column(Integer, default=0)
    citations: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AssistantSkill(Base):
    """用户级对话技能（CR-382）：自定义云端技能与内置技能启停覆盖。

    - 内置技能 `builtin=True`：定义在 `assistant.skills.BUILTIN_SKILLS`，只保存
      用户级的 enabled 覆盖；未落库时默认停用。
    - 自定义技能 `builtin=False`：用户创建并上传到服务端（cloud=True）后落库；
      未上传云端的自定义技能只保存在浏览器 localStorage，不进入此表。
    - `key` 为稳定 slug（内置技能为预置 key，自定义由名称生成）。
    """

    __tablename__ = "assistant_skills"
    __table_args__ = (
        UniqueConstraint("user_id", "key", name="uq_assistant_skills_user_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(120), default="")
    description: Mapped[str] = mapped_column(String(500), default="")
    prompt: Mapped[str] = mapped_column(Text, default="")
    triggers: Mapped[list] = mapped_column(JSON, default=list)
    builtin: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    cloud: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

class AssistantCustomModel(Base):
    """用户级自定义 OpenAI 兼容模型接入（CR-410）。

    每行对应一个用户自备的模型端点；API Key 仅以密文保存，接口不回显。
    模型 id 使用 ``custom:<row.id>``，只对创建它的用户可见 / 可用。
    """

    __tablename__ = "assistant_custom_models"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "user_id",
            "name",
            name="uq_assistant_custom_models_owner_name",
        ),
        Index(
            "ix_assistant_custom_models_owner",
            "tenant_id",
            "user_id",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(80), default="")
    base_url: Mapped[str] = mapped_column(String(500), default="")
    model: Mapped[str] = mapped_column(String(160), default="")
    api_key_encrypted: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

class LawOriginal(Base):
    """法律法规原件库（CR-449）：桌面「法律(2)」文件夹中的 DOCX/DOC 原件。

    原件二进制直接保存在数据库（LargeBinary），下载时优先返回原件；
    未匹配到原件的法规仍由 law_docx 动态生成 DOCX。
    """

    __tablename__ = "law_originals"
    __table_args__ = (
        Index("ix_law_originals_owner_note", "tenant_id", "user_id", "note_id"),
        Index("ix_law_originals_owner_base_title", "tenant_id", "user_id", "base_title"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    base_title: Mapped[str] = mapped_column(String(300), default="")
    file_name: Mapped[str] = mapped_column(String(300), default="")
    ext: Mapped[str] = mapped_column(String(12), default=".docx")
    mime: Mapped[str] = mapped_column(String(120), default="")
    sha256: Mapped[str] = mapped_column(String(64), default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    doc_date: Mapped[str] = mapped_column(String(16), default="")
    note_id: Mapped[str | None] = mapped_column(String(300), nullable=True)
    history_json: Mapped[str] = mapped_column(Text, default="[]")
    promulgation_text: Mapped[str] = mapped_column(Text, default="")
    content: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ReportSnapshot(Base):
    """审查报告冻结快照：保存生成当时的完整文件字节，后续审查状态变化不改写历史版本。

    版本号在同一 (tenant_id, review_id) 内从 1 递增，唯一约束兜底并发写入；
    列表只读元数据，下载才读取 `content` 原始字节。
    """

    __tablename__ = "report_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "review_id",
            "version",
            name="uq_report_snapshots_tenant_review_version",
        ),
        Index(
            "ix_report_snapshots_tenant_review_created",
            "tenant_id",
            "review_id",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    review_id: Mapped[str] = mapped_column(
        ForeignKey("reviews.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    # md / docx / pdf
    format: Mapped[str] = mapped_column(String(8))
    # standard / executive / audit（创建时解析后的实际模板，不是空串）
    template: Mapped[str] = mapped_column(String(16))
    filename: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(128))
    sha256: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    # 完整原始字节：Markdown UTF-8 / DOCX / PDF，不做二次渲染或转码
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class RevisionCheck(Base):
    """修订稿复查关联：整改任务 × 原审查 × 修订稿的新审查。

    只保存关联关系，比较结果按新审查实时状态读时派生、不落库；创建或查询
    都不会改写整改任务、原风险项 / 决策或审查状态。同一
    (tenant_id, task_id, new_review_id) 唯一，重复提交幂等返回已有记录。
    任务或任一审查被删除时关联行随之清理，避免留下孤儿记录。
    人工确认（第二阶段）只在本行追加确认结论，仍不改写整改任务或原审查。
    """

    __tablename__ = "revision_checks"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "task_id",
            "new_review_id",
            name="uq_revision_checks_tenant_task_new_review",
        ),
        # 任务复查记录按新→旧列出，与列表查询的过滤/排序口径一致
        Index(
            "ix_revision_checks_tenant_task_created",
            "tenant_id",
            "task_id",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    task_id: Mapped[str] = mapped_column(
        ForeignKey("remediation_tasks.id", ondelete="CASCADE"), index=True
    )
    original_review_id: Mapped[str] = mapped_column(
        ForeignKey("reviews.id", ondelete="CASCADE"), index=True
    )
    new_review_id: Mapped[str] = mapped_column(
        ForeignKey("reviews.id", ondelete="CASCADE"), index=True
    )
    created_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # 人工确认结果：确认时一次性写入，仅允许 ready 的复查确认一次
    # 取值 resolved / still_open / insufficient；空串表示尚未确认
    confirmed_decision: Mapped[str] = mapped_column(
        String(16), default="", server_default=""
    )
    confirmed_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    confirmed_by: Mapped[str] = mapped_column(
        String(255), default="", server_default=""
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class RevisionFindingDisposition(Base):
    """修订稿复查的逐项人工处置：只针对原审查的风险项。

    与整单人工确认相互独立但受其锁定：同一 (revision_check_id, finding_id)
    只保留一条，重复保存为更新；整单确认后只能读取。处置只写本表的结论、
    说明与处置人，不改写原 finding 决策、整改任务、审查状态或复查关联。
    """

    __tablename__ = "revision_finding_dispositions"
    __table_args__ = (
        UniqueConstraint(
            "revision_check_id",
            "finding_id",
            name="uq_revision_finding_dispositions_check_finding",
        ),
        # 读取某条复查的全部逐项处置，与按租户过滤口径一致
        Index(
            "ix_revision_finding_dispositions_tenant_check",
            "tenant_id",
            "revision_check_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    revision_check_id: Mapped[str] = mapped_column(
        ForeignKey("revision_checks.id", ondelete="CASCADE"), index=True
    )
    # 原审查 finding id；不设外键，由服务校验必须属于该复查的原审查
    finding_id: Mapped[str] = mapped_column(String(36))
    # resolved / still_open / insufficient
    decision: Mapped[str] = mapped_column(
        String(16), default="", server_default=""
    )
    note: Mapped[str] = mapped_column(Text, default="", server_default="")
    decided_by: Mapped[str] = mapped_column(
        String(255), default="", server_default=""
    )
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class RevisionCheckAmendment(Base):
    """修订稿复查整单确认的追加式更正记录。

    整单确认后仍可「更正」为新的结论/意见：不改写历史行，而是追加一条更正
    记录并把 revision_checks 上的 confirmed_* 更新为当前有效确认；更正前的
    结论与意见以本表 previous_* 字段留存，可完整还原。删除复查时随外键级联清理。
    """

    __tablename__ = "revision_check_amendments"
    __table_args__ = (
        # 读取某条复查的更正记录：按租户 + 复查过滤后按时间正序
        Index(
            "ix_revision_check_amendments_tenant_check",
            "tenant_id",
            "revision_check_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    revision_check_id: Mapped[str] = mapped_column(
        ForeignKey("revision_checks.id", ondelete="CASCADE"), index=True
    )
    # 更正前的确认结论/意见（首次更正时即最初确认值，之后为上一次更正值）
    previous_decision: Mapped[str] = mapped_column(
        String(16), default="", server_default=""
    )
    previous_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    # 更正后的确认结论/意见（同一次更正写入 revision_checks.confirmed_*）
    decision: Mapped[str] = mapped_column(String(16), default="", server_default="")
    note: Mapped[str] = mapped_column(Text, default="", server_default="")
    reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    amended_by: Mapped[str] = mapped_column(
        String(255), default="", server_default=""
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LawImpactNotice(Base):
    """法规更新复查提示：按「更新单 + 项目（审查）」合并、去重的一条精确影响提示。

    同一租户、同一更新单、同一审查只保留一条（``uq_law_impact_notices_update_review``）；
    更新单与审查删除时随外键级联清理。提示只记录审查时的精确引用匹配结果，
    不修改审查、结论或整改任务。
    """

    __tablename__ = "law_impact_notices"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "update_id",
            "review_id",
            name="uq_law_impact_notices_update_review",
        ),
        Index("ix_law_impact_notices_tenant_status", "tenant_id", "status"),
        Index("ix_law_impact_notices_tenant_update", "tenant_id", "update_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(36), index=True)
    update_id: Mapped[str] = mapped_column(
        ForeignKey("law_corpus_updates.id", ondelete="CASCADE"), index=True
    )
    review_id: Mapped[str] = mapped_column(
        ForeignKey("reviews.id", ondelete="CASCADE"), index=True
    )
    law_code: Mapped[str] = mapped_column(String(32), default="")
    document_filename: Mapped[str] = mapped_column(String(255), default="")
    # 匹配的 finding / 关联任务 id 列表；保持影响清单的匹配/排序顺序
    finding_ids: Mapped[list] = mapped_column(JSON, default=list)
    task_ids: Mapped[list] = mapped_column(JSON, default=list)
    # 规则摘要：[{rule_id, rule_name, article}]；按 finding 顺序去重
    rule_summaries: Mapped[list] = mapped_column(JSON, default=list)
    # 关联任务 owner_email 非空唯一值；保持任务顺序
    assignee_emails: Mapped[list] = mapped_column(JSON, default=list)
    # open / review_scheduled / no_action / snoozed / withdrawn
    status: Mapped[str] = mapped_column(String(20), default="open")
    note: Mapped[str] = mapped_column(Text, default="")
    acted_by: Mapped[str] = mapped_column(String(255), default="")
    acted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    remind_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
