import time
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from idca import __version__
from idca.api.deps import client_ip
from idca.api.routers import (
    alert_deliveries,
    api_keys,
    assets,
    assistant,
    audit,
    auth,
    cross_border,
    documents,
    dpia,
    findings,
    health,
    incidents,
    knowledge,
    knowledge_workspace,
    law,
    open_api,
    open_api_logs,
    product_reviews,
    prompts,
    remediation,
    reviews,
    rules,
    ui_preferences,
    users,
    workbench,
)
from idca.api.routers import settings as settings_router
from idca.domains.assets.scheduler import AssetSyncWorker
from idca.domains.assistant.sessions import recover_stale_assistant_runs
from idca.domains.auth.service import AuthService
from idca.domains.compliance.remediation_watch import RemediationWatchWorker
from idca.domains.law.service import ensure_builtin_corpus
from idca.domains.law.watch import LawWatchWorker
from idca.domains.open_api import request_log
from idca.domains.open_api.version import version_headers
from idca.domains.reviews.retention_worker import ReviewRetentionWorker
from idca.domains.reviews.worker import ReviewWorker
from idca.platform.config import DEV_JWT_SECRET, get_settings
from idca.platform.db import get_session_factory, require_schema, warn_if_rls_bypassed
from idca.platform.errors import AppError, app_error_handler
from idca.platform.responses import UTF8JSONResponse


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.storage_root.mkdir(parents=True, exist_ok=True)
    # 库未迁移时在启动阶段就报出可读原因，避免后续查询抛方言相关的「表不存在」
    await require_schema()
    # PostgreSQL 下超级用户 / BYPASSRLS 连接会绕过行级安全，启动即告警（CR-20261227-002）
    await warn_if_rls_bypassed()
    async with get_session_factory()() as session:
        # 预置角色权限随版本升级同步到已存在的租户
        await AuthService(session).sync_role_presets()
        # 法规语料随包分发：表为空时导入内置条文，已有数据不覆盖
        await ensure_builtin_corpus(session)
        # 回收上次进程遗留 / 租约过期的助手运行，避免会话一直卡在「运行中」
        await recover_stale_assistant_runs(session)
        if settings.bootstrap_email and settings.bootstrap_password:
            await AuthService(session).bootstrap(
                tenant_id=settings.default_tenant_id,
                email=settings.bootstrap_email,
                password=settings.bootstrap_password,
            )
    worker = ReviewWorker()
    await worker.start()
    asset_worker = AssetSyncWorker()
    await asset_worker.start()
    retention_worker = ReviewRetentionWorker()
    await retention_worker.start()
    law_watch_worker = LawWatchWorker()
    await law_watch_worker.start()
    remediation_worker = RemediationWatchWorker()
    await remediation_worker.start()
    try:
        yield
    finally:
        await remediation_worker.stop()
        await law_watch_worker.stop()
        await retention_worker.stop()
        await asset_worker.stop()
        await worker.stop()


def create_app() -> FastAPI:
    settings = get_settings()
    if settings.env != "dev" and settings.jwt_secret == DEV_JWT_SECRET:
        raise RuntimeError("非开发环境必须设置 IDCA_JWT_SECRET，禁止使用默认密钥")

    app = FastAPI(
        title=settings.app_name,
        version=__version__,
        lifespan=lifespan,
        default_response_class=UTF8JSONResponse,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        # 浏览器端集成方通过 CORS 读取追踪与版本/弃用头
        expose_headers=[
            "X-Trace-Id",
            "X-API-Version",
            "Deprecation",
            "Sunset",
            # CR-449：法规原件/动态 DOCX 下载时前端读取文件名与来源（原件/生成）
            "Content-Disposition",
            "X-Export-Source",
        ],
    )
    app.add_exception_handler(AppError, app_error_handler)

    @app.middleware("http")
    async def attach_trace_id(request: Request, call_next):
        trace_id = request.headers.get("X-Trace-Id") or uuid4().hex
        request.state.trace_id = trace_id
        is_open_api = request_log.is_open_api_path(request.url.path)
        started = time.perf_counter()

        async def log_open_api(status_code: int) -> None:
            # 请求级审计是旁路行为：失败只记日志，绝不影响响应
            await request_log.record_request(
                tenant_id=getattr(request.state, "tenant_id", ""),
                key_id=getattr(request.state, "api_key_id", ""),
                method=request.method,
                path=request.url.path,
                status_code=status_code,
                duration_ms=int((time.perf_counter() - started) * 1000),
                ip=client_ip(request),
                user_agent=request.headers.get("user-agent", ""),
                trace_id=trace_id,
            )

        try:
            response = await call_next(request)
        except Exception:
            # 未处理异常会由外层改用 500 响应；流水先按 500 记录再向上抛
            if is_open_api:
                await log_open_api(500)
            raise
        if is_open_api:
            await log_open_api(response.status_code)
            # 版本头叠加在成功与失败的开放接口响应上（含 401/429），便于集成方定位
            for name, value in version_headers().items():
                response.headers[name] = value
        response.headers["X-Trace-Id"] = trace_id
        return response

    app.include_router(health.router)
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(ui_preferences.router, prefix="/api/v1")
    app.include_router(assistant.router, prefix="/api/v1")
    app.include_router(knowledge.router, prefix="/api/v1")
    app.include_router(knowledge_workspace.router, prefix="/api/v1")
    app.include_router(documents.router, prefix="/api/v1")
    app.include_router(reviews.router, prefix="/api/v1")
    app.include_router(product_reviews.router, prefix="/api/v1")
    app.include_router(prompts.router, prefix="/api/v1")
    app.include_router(cross_border.router, prefix="/api/v1")
    app.include_router(findings.router, prefix="/api/v1")
    app.include_router(rules.router, prefix="/api/v1")
    app.include_router(law.router, prefix="/api/v1")
    app.include_router(dpia.router, prefix="/api/v1")
    app.include_router(incidents.router, prefix="/api/v1")
    app.include_router(remediation.router, prefix="/api/v1")
    app.include_router(alert_deliveries.router, prefix="/api/v1")
    app.include_router(audit.router, prefix="/api/v1")
    app.include_router(open_api_logs.router, prefix="/api/v1")
    app.include_router(assets.router, prefix="/api/v1")
    app.include_router(settings_router.router, prefix="/api/v1")
    app.include_router(api_keys.router, prefix="/api/v1")
    app.include_router(users.router, prefix="/api/v1")
    app.include_router(workbench.router, prefix="/api/v1")
    # 对外开放接口：独立版本化前缀 + 受限 API Key 鉴权（M2 试点）
    app.include_router(open_api.router, prefix="/open/v1")
    return app


app = create_app()
