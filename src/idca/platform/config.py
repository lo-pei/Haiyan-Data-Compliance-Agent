import ipaddress
from functools import lru_cache
from pathlib import Path
from typing import Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-change-me-0123456789abcdef"
# 退避抖动比例上限：再大时相邻失败次数的等待可能反而变短
# （最坏比值 2×(1-r)/(1+r) < 1），破坏「越失败越慢」的倍增退避
MAX_BACKOFF_JITTER_RATIO = 1.0 / 3.0

NETWORK = ipaddress.IPv4Network | ipaddress.IPv6Network


def parse_trusted_networks(raw: str) -> tuple[NETWORK, ...]:
    """把逗号分隔的受信代理白名单解析为网段：条目为 IP 或 CIDR，非法值报错。

    `ip_network(..., strict=False)` 同时接受裸地址（按 /32 或 /128）与带主机位的
    CIDR（按网络地址归一）；解析失败抛 `ValueError`，消息带出原始条目。
    """
    networks: list[NETWORK] = []
    for item in raw.split(","):
        text = item.strip()
        if not text:
            continue
        try:
            networks.append(ipaddress.ip_network(text, strict=False))
        except ValueError as exc:
            raise ValueError(f"非法代理地址 {text!r}（只接受 IP 或 CIDR）") from exc
    return tuple(networks)


class Settings(BaseSettings):
    """全局配置，环境变量统一使用 IDCA_ 前缀。"""

    model_config = SettingsConfigDict(env_prefix="IDCA_", env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def _validate_watch_instance(self) -> Self:
        if self.watch_instance_index >= self.watch_instance_count:
            raise ValueError(
                "IDCA_WATCH_INSTANCE_INDEX 必须小于 IDCA_WATCH_INSTANCE_COUNT"
            )
        return self

    @model_validator(mode="after")
    def _validate_trusted_proxies(self) -> Self:
        # 非法白名单在启动时直接失败，避免运行期把不可信来源静默当代理
        try:
            parse_trusted_networks(self.trusted_proxies)
        except ValueError as exc:
            raise ValueError(f"IDCA_TRUSTED_PROXIES：{exc}") from exc
        return self

    app_name: str = "IDCA 智能数据合规 Agent"
    env: str = "dev"
    # single=私有化单租户，multi=SaaS 多租户
    edition: str = "single"
    # 开发默认 SQLite；生产由环境变量指向 postgresql+asyncpg://
    database_url: str = "sqlite+aiosqlite:///./var/idca.db"
    storage_root: Path = Path("./var/storage")
    # 本地优先知识库总根目录：<knowledge_root>/<tenant_id>/<user_id>/<分知识库目录>/
    # 默认随软件安装根（仓库根 / Docker 的 /app）；相对路径按进程 cwd 解析为绝对路径
    knowledge_root: Path = Path("./knowledge")
    # 项目本地目录：单机版直接位于 <projects_root>/<创建时间-项目名>；
    # 多租户版再加 tenant/user 隔离目录。目录内含 README、运行日志与会话记录。
    projects_root: Path = Path("./projects")
    # 未选择项目的新对话（最近目录）本地文件夹根目录：<recent_root>/<时间-对话标题>/。
    recent_root: Path = Path("./recent")
    max_upload_mb: int = 200
    # 单租户整改附件总空间上限（MB），0 表示不限制
    remediation_attachment_quota_mb: int = 500
    # 单个整改任务的附件数量上限，0 表示不限制
    remediation_attachment_limit: int = 20
    default_tenant_id: str = "00000000-0000-0000-0000-000000000001"

    # 认证
    jwt_secret: str = DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 480
    # 刷新令牌有效期；浏览器侧 access 走 httpOnly Cookie，过期前用 refresh 续期
    refresh_token_days: int = 14
    # 生产走 HTTPS 时必须置 True
    cookie_secure: bool = False
    cookie_samesite: str = "lax"
    # 连续登录失败达到阈值后锁定账号，锁定期内即使密码正确也拒绝
    login_max_attempts: int = 5
    login_lock_minutes: int = 15

    # 审查队列：worker 轮询间隔与单任务执行上限
    review_job_poll_seconds: float = 1.0
    review_job_timeout_seconds: int = 300
    # 失败自动重试：达到最大尝试次数后判失败；退避从 base 秒按 2 的幂递增，不超过 max
    review_job_max_attempts: int = 3
    review_job_backoff_seconds: float = 30.0
    review_job_backoff_max_seconds: float = 300.0
    # 领取租约：执行期按 1/3 时长心跳续租，需大于单任务超时，否则会被其它副本误回收
    review_job_lease_seconds: int = 600
    # 实例标识，多副本部署时用于区分租约归属；留空取 hostname:pid
    review_job_worker_id: str = ""
    # 已结束任务行的保留天数，由 scripts/purge_review_jobs.py 清理，0 表示不清理
    review_job_retention_days: int = 30

    # 进程内巡检（法规来源 / 数据源同步 / 整改提醒）的多副本错峰：部署 N 个副本时
    # 依次把 index 设为 0..N-1、count 设为 N，各副本的首轮巡检在周期内均匀错开；
    # 单副本保持默认 (0, 1)，行为与未引入错峰时完全一致
    watch_instance_index: int = Field(default=0, ge=0)
    watch_instance_count: int = Field(default=1, ge=1)

    # 数据源自动同步巡检间隔：只处理配置了 sync_interval_minutes 的数据库源
    asset_sync_poll_seconds: float = 30.0
    # 失败退避上限：连续失败按 2 的幂倍增等待，不超过该分钟数（且不低于源间隔）
    asset_sync_backoff_max_minutes: int = 360
    # 失败退避抖动比例（0~1/3，越界启动报错）：同一源按确定性偏移打散重试时间，0 关闭
    asset_sync_backoff_jitter_ratio: float = Field(
        default=0.1, ge=0, le=MAX_BACKOFF_JITTER_RATIO
    )
    # 连续失败达到该次数才进入告警清单；卡片徽标仍显示实际次数
    asset_sync_alert_threshold: int = 2
    # 告警 Webhook：留空关闭；跨阈值与恢复时 POST JSON，失败只记日志不阻塞同步
    asset_alert_webhook_url: str = ""
    asset_alert_webhook_timeout_seconds: float = 5.0
    # 同步历史保留天数：超过该天数的记录由 scripts/purge_sync_history.py 清理，0 表示长期保留
    asset_sync_history_retention_days: int = 90

    # 法规来源变更监听：进程内巡检间隔（分钟），0 关闭；也可用 scripts/check_law_sources.py 定时触发
    law_watch_interval_minutes: int = 0
    # 单次抓取超时（秒）
    law_watch_timeout_seconds: float = 10.0
    # 抓取失败退避上限（分钟）：连续失败按 2 的幂倍增，不低于来源自身间隔
    law_watch_backoff_max_minutes: int = 10080
    # 失败退避抖动比例（0~1/3，越界启动报错）：同一来源按确定性偏移打散重试时间，0 关闭
    law_watch_backoff_jitter_ratio: float = Field(
        default=0.1, ge=0, le=MAX_BACKOFF_JITTER_RATIO
    )
    # 连续失败达到该次数才推 Webhook 告警；恢复时再推一条
    law_watch_alert_threshold: int = 2
    # 告警 Webhook：留空关闭；POST JSON，失败只记日志不阻塞巡检
    law_watch_alert_webhook_url: str = ""
    law_watch_alert_webhook_timeout_seconds: float = 5.0
    # 告警邮件收件人（逗号或分号分隔）：留空不启用；需同时配置 IDCA_SMTP_HOST
    law_watch_alert_recipients: str = ""
    # 变化后自动生成待审更新单：默认关闭；只建 pending 单，绝不自动应用
    law_watch_auto_draft: bool = False
    # 来源变化历史保留天数：只清理已确认记录，由 scripts/purge_law_source_changes.py 执行，0 关闭
    law_source_change_retention_days: int = 180
    # 语料更新单保留天数：只清理已终结（applied/discarded/rolled_back）单据，
    # 由 scripts/purge_law_corpus_updates.py 执行，0 表示长期保留（默认）
    law_update_retention_days: int = 0
    # 法规问答记录归档目录：清理前把过期问答写成 NDJSON，归档失败则不删除；
    # 加密 / 签名 / 投递复用 IDCA_REVIEW_ARCHIVE_* 的密钥环与对象存储配置
    law_qa_archive_dir: str = "var/law-qa-archives"

    # 整改提醒与超期升级：进程内巡检间隔（分钟），0 关闭
    remediation_watch_interval_minutes: int = 60
    # 到期前多少小时写一次提醒；逾期后写一次升级，均只写一次
    remediation_reminder_hours: int = 24
    # 提醒/升级通知 Webhook：留空只写审计；配置后 POST JSON，失败只记日志与失败审计
    remediation_alert_webhook_url: str = ""
    remediation_alert_webhook_timeout_seconds: float = 5.0
    # 通知接收人（逗号分隔），仅随载荷下发，由接收方决定路由
    remediation_alert_recipients: str = ""
    # 安全事件通知：Webhook 留空则该通道不发送；接收人逗号/分号分隔，留空则不发邮件
    incident_alert_webhook_url: str = ""
    incident_alert_webhook_timeout_seconds: float = 5.0
    incident_alert_recipients: str = ""
    # 按严重程度自动带出的会签人（JSON：{"high": ["a@x"], "medium": [...]}），
    # 创建任务未填会签人时生效；留空或非法 JSON 均视为不启用
    remediation_approvers_by_severity: str = ""
    # 单个整改任务的重开次数上限：0 表示不限制；租户级可覆盖
    remediation_reopen_limit: int = 0
    # 重开审批：开启后关闭任务的重开需他人审批；租户级可覆盖，默认关闭以兼容旧行为
    remediation_reopen_approval: bool = False

    # 邮件通道（整改告警与失败重投）：SMTP 服务器留空即关闭；发件人留空回落账号
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True
    smtp_timeout_seconds: float = 10.0

    # 通知投递失败重试抖动比例（0~1/3，越界启动报错）：按记录确定性偏移，0 关闭
    alert_delivery_retry_jitter_ratio: float = Field(
        default=0.1, ge=0, le=MAX_BACKOFF_JITTER_RATIO
    )

    # 审计留存：超过该天数的流水由 scripts/purge_audit_logs.py 清理，0 表示不清理
    audit_retention_days: int = 180
    # 审计归档目录：清理前把过期流水写成 NDJSON，归档失败则不删除；
    # 加密 / 签名 / 投递复用 IDCA_REVIEW_ARCHIVE_* 的密钥环与对象存储配置
    audit_archive_dir: str = "var/audit-archives"
    # 审查留存：超过该天数的终态审查由 scripts/purge_reviews.py 清理，0 表示长期保留（默认）
    review_retention_days: int = 0
    # 审查归档目录：清理前把审查与证据写成 NDJSON，归档失败则不删除
    review_archive_dir: str = "var/review-archives"
    # 归档加密：base64 编码的 32 字节 AES-256-GCM 密钥，留空不加密
    review_archive_key: str = ""
    # 密钥环（JSON：{"active":"k2","keys":{"k1":"base64","k2":"base64"}}）：支持轮换，优先于单密钥
    review_archive_keys: str = ""
    # 密钥环文件（可由 KMS/Secret 挂载），与 review_archive_keys 二选一
    review_archive_key_file: str = ""
    # 密钥环中的活动密钥 ID；留空取 JSON 里的 active 或排序后的第一个
    review_archive_active_key: str = ""
    # KMS/密钥服务地址：GET 返回 {active, keys}，配置后优先于本地密钥环
    review_archive_kms_url: str = ""
    review_archive_kms_token: str = ""
    # 清单签名：HMAC-SHA256 密钥，留空不签名
    review_archive_signing_key: str = ""
    # 归档投递：HTTP PUT 基础地址（对象存储网关）与可选 Bearer 令牌，留空只留本地
    review_archive_upload_url: str = ""
    review_archive_upload_token: str = ""
    review_archive_upload_timeout_seconds: float = 10.0
    # S3 原生投递（SigV4）：bucket 非空时优先于 HTTP 网关；endpoint 留空走 AWS
    review_archive_s3_bucket: str = ""
    review_archive_s3_region: str = "us-east-1"
    review_archive_s3_endpoint: str = ""
    review_archive_s3_access_key: str = ""
    review_archive_s3_secret_key: str = ""
    review_archive_s3_session_token: str = ""
    review_archive_s3_prefix: str = ""
    # 对象锁保留天数：桶需在建桶时开启对象锁，0 表示不附加保留期
    review_archive_s3_object_lock_days: int = 0
    # 审查清理自动调度间隔（小时），0 关闭；需同时配置 review_retention_days
    review_purge_interval_hours: float = 0.0
    # 归档文件留存天数：超过该天数的本地归档由 scripts/purge_archives.py 清理，0 长期保留
    review_archive_retention_days: int = 0
    # 投递记录留存天数：超过该天数的 archive_deliveries 行由脚本清理，0 长期保留
    archive_delivery_retention_days: int = 90
    # 受信反向代理白名单（逗号分隔，IP 或 CIDR）：直连地址命中时取 X-Forwarded-For
    # 首个合法地址作为客户端 IP；非法条目在启动时直接报错
    trusted_proxies: str = ""

    # 开放接口按 Key 限流：每秒请求上限（进程内滑动窗口）与每日配额（库内计数），
    # 0 表示关闭该类限制；单个 Key 可在签发时或通过管理接口单独覆盖
    open_api_rate_limit_qps: int = 5
    open_api_daily_quota: int = 10000

    # 请求级审计：/open/v1 每个请求写一行 open_api_request_logs；留存天数供
    # scripts/purge_open_api_request_logs.py 作默认值，0 表示长期保留
    open_api_request_log_enabled: bool = True
    open_api_request_log_days: int = 30

    # 每日配额计数表 api_key_usage 的留存天数：供 scripts/purge_api_key_usage.py
    # 作默认值，0 表示长期保留（按日聚合行，体积很小）
    open_api_usage_retention_days: int = 90

    # 开放接口版本与弃用策略（GA 前收口）：/open/v1 响应始终带 X-API-Version；
    # 开启 deprecated 后响应额外带 Deprecation 与 Sunset 头（RFC 8594），
    # sunset_at 为 ISO 8601 日期或日期时间（如 2027-06-30），非法值不输出 Sunset
    open_api_deprecated: bool = False
    open_api_sunset_at: str = ""

    # 报告抬头与页脚：客户化占位符，留空则用内置默认值
    report_org_name: str = "IDCA 智能数据合规"
    report_title: str = "个人信息保护合规审查报告"
    report_confidential: str = "内部资料 · 请勿外传"
    # 导出量告警：近 24 小时导出次数达到该值即在工作台提示，0 表示关闭
    report_export_alert_threshold: int = 0

    # 首次启动时创建管理员，留空则不创建
    bootstrap_email: str = ""
    bootstrap_password: str = ""

    # 前端联调来源
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # 语义通道（OpenAI 兼容接口）。未开启或无密钥时自动降级为纯规则模式。
    llm_enabled: bool = False
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"
    # 同一服务商下的额外可选模型（逗号分隔；复用 llm_base_url / llm_api_key）
    llm_extra_models: str = ""
    # 测试阶段：在模型菜单里展示厂商模型名，实际请求统一路由到主 LLM 模型。
    # 仅用于验收演示，生产环境保持 false，避免误导模型来源。
    llm_test_aliases: bool = False
    llm_timeout_seconds: float = 60.0
    semantic_max_rules: int = 8
    semantic_batch_size: int = 4
    semantic_doc_chars: int = 8000

    # 产品审查：服务端静态抓取（不执行 JS）与粘贴正文的边界
    product_fetch_timeout_seconds: float = 10.0
    product_fetch_max_bytes: int = 2 * 1024 * 1024
    product_fetch_max_redirects: int = 5
    product_pasted_max_chars: int = 200_000
    # 产品审查留存：按创建时间清理快照/观测/复核意见（0 表示长期保留）
    product_review_retention_days: int = 0

    # 独立复核 agent（只出意见、不改主结论）。默认关闭；模型与端点可独立配置，留空回落 LLM 配置
    reviewer_enabled: bool = False
    reviewer_model: str = ""
    reviewer_base_url: str = ""
    reviewer_api_key: str = ""
    reviewer_timeout_seconds: float = 60.0
    reviewer_max_notes: int = 30

    # 提示词优化按钮（对话页「优化提示词」）：元提示改写为主，失败/未启用时模板兜底
    prompt_optimize_enabled: bool = True
    prompt_optimize_max_input_chars: int = 2000
    prompt_optimize_max_output_chars: int = 2000
    prompt_optimize_rate_limit_per_minute: int = 10
    # 每用户每日优化额度（次数，0 表示不限制）；超限 429，左下角额度环按此显示
    prompt_optimize_daily_quota: int = 50
    # 当前对话摘录注入元提示的预算（条数与总字数，服务端再次截断）
    prompt_optimize_context_max_chars: int = 2000
    prompt_optimize_context_max_turns: int = 6

    # 对话页合规助手的模型规划器：默认关闭（本地确定性规划器）；开启且主 LLM
    # 已启用时走模型 tool-calling loop，失败自动回落本地规划
    assistant_llm_enabled: bool = False
    # 首次对话运行结束后用模型概括对话标题（未配置模型时回退首条消息）
    assistant_auto_title_enabled: bool = True
    # 模型路径优先使用 provider 流式（stream=True）；不支持流式的客户端/端点自动回落 complete_chat
    assistant_llm_stream_enabled: bool = True
    # 上下文窗口（tokens）：DeepSeek-V4.1-Flash-1214 / V4-Pro 官方最大上下文 1M；
    # 前端上下文环与历史上下文预算按此上限展示/放行。用量来自 provider usage。
    assistant_context_window_tokens: int = Field(default=1_000_000, ge=1000)
    assistant_max_turns: int = Field(default=4, ge=1, le=12)
    # 单次运行的工具调用预算（PreToolUse hook 执行）；超限的工具请求被拒绝
    assistant_max_tool_calls: int = Field(default=8, ge=1, le=50)
    # 进入模型上下文 / 前端展示前的单次工具结果摘要上限（PostToolUse hook 截断）
    assistant_tool_result_max_chars: int = Field(default=4000, ge=200, le=20000)
    # async hook 的默认超时（秒）：超时只记日志并跳过，不拖垮主流程
    assistant_hook_timeout_seconds: float = Field(default=2.0, ge=0.1, le=30.0)
    # 服务端会话留存（天）；脚本按此默认清理，0 表示长期保留
    assistant_session_retention_days: int = Field(default=90, ge=0)
    # 会话 / 事件列表与响应上限
    assistant_session_list_limit: int = Field(default=50, ge=1, le=100)
    assistant_run_event_limit: int = Field(default=200, ge=10, le=1000)
    # 会话级运行租约（秒）：同一会话同时只允许一个运行；崩溃/断线超时后可被新运行接管
    assistant_run_lease_seconds: int = Field(default=1800, ge=5, le=86400)
    # 每用户助手请求限流（每分钟，进程内滑动窗口；0 关闭）
    assistant_rate_limit_per_minute: int = Field(default=60, ge=0)
    # 每用户每日 token 配额（0 不限制；按 assistant_usage_daily.total_tokens 计，UTC 日界）
    assistant_daily_token_quota: int = Field(default=0, ge=0)
    # 真实 MCP 连接：默认关闭；服务器清单只由部署方通过环境变量配置
    # （JSON 数组，元素见 domains/assistant/mcp.py 的 McpServerConfig）
    assistant_mcp_enabled: bool = False
    assistant_mcp_servers: list[dict] = []
    assistant_mcp_max_tools: int = Field(default=30, ge=1, le=100)
    # 租户级 MCP 服务器 token 的加密密钥（留空回落 JWT secret + 固定前缀派生；
    # 生产建议单独设置，轮换会使旧 token 不可解）
    assistant_mcp_secret_key: str = ""
    # 子 agent（独立上下文、受限工具集、只回摘要）：模型规划器下可用
    assistant_subagent_enabled: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
