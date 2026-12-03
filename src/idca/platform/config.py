from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_JWT_SECRET = "dev-only-change-me-0123456789abcdef"


class Settings(BaseSettings):
    """全局配置，环境变量统一使用 IDCA_ 前缀。"""

    model_config = SettingsConfigDict(env_prefix="IDCA_", env_file=".env", extra="ignore")

    app_name: str = "IDCA 智能数据合规 Agent"
    env: str = "dev"
    # single=私有化单租户，multi=SaaS 多租户
    edition: str = "single"
    # 开发默认 SQLite；生产由环境变量指向 postgresql+asyncpg://
    database_url: str = "sqlite+aiosqlite:///./var/idca.db"
    storage_root: Path = Path("./var/storage")
    max_upload_mb: int = 200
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

    # 数据源自动同步巡检间隔：只处理配置了 sync_interval_minutes 的数据库源
    asset_sync_poll_seconds: float = 30.0
    # 失败退避上限：连续失败按 2 的幂倍增等待，不超过该分钟数（且不低于源间隔）
    asset_sync_backoff_max_minutes: int = 360
    # 连续失败达到该次数才进入告警清单；卡片徽标仍显示实际次数
    asset_sync_alert_threshold: int = 2
    # 告警 Webhook：留空关闭；跨阈值与恢复时 POST JSON，失败只记日志不阻塞同步
    asset_alert_webhook_url: str = ""
    asset_alert_webhook_timeout_seconds: float = 5.0
    # 同步历史保留天数：超过该天数的记录由 scripts/purge_sync_history.py 清理，0 表示长期保留
    asset_sync_history_retention_days: int = 90

    # 审计留存：超过该天数的流水由 scripts/purge_audit_logs.py 清理，0 表示不清理
    audit_retention_days: int = 180
    # 审查留存：超过该天数的终态审查由 scripts/purge_reviews.py 清理，0 表示长期保留（默认）
    review_retention_days: int = 0
    # 审查归档目录：清理前把审查与证据写成 NDJSON，归档失败则不删除
    review_archive_dir: str = "var/review-archives"
    # 归档加密：base64 编码的 32 字节 AES-256-GCM 密钥，留空不加密
    review_archive_key: str = ""
    # 清单签名：HMAC-SHA256 密钥，留空不签名
    review_archive_signing_key: str = ""
    # 归档投递：HTTP PUT 基础地址（对象存储网关）与可选 Bearer 令牌，留空只留本地
    review_archive_upload_url: str = ""
    review_archive_upload_token: str = ""
    review_archive_upload_timeout_seconds: float = 10.0
    # 审查清理自动调度间隔（小时），0 关闭；需同时配置 review_retention_days
    review_purge_interval_hours: float = 0.0
    # 受信反向代理地址（逗号分隔）：直连地址命中时取 X-Forwarded-For 首个地址作为客户端 IP
    trusted_proxies: str = ""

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
    llm_timeout_seconds: float = 60.0
    semantic_max_rules: int = 8
    semantic_batch_size: int = 4
    semantic_doc_chars: int = 8000


@lru_cache
def get_settings() -> Settings:
    return Settings()
