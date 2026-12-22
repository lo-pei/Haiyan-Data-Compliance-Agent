"""对话页合规助手。

CR-368：POST /assistant/runs（SSE 流式）。
CR-369：运行配置（权限档位 / 模型 / MCP 开关）与 session / run / event 持久化。

路由不接受 tenant_id / 权限等客户端字段：身份、运行配置与工具权限全部从
登录态与服务端存储推导。
"""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from idca.api.deps import CurrentUser, SessionDep, audit_context
from idca.api.schemas import ApiResponse
from idca.domains.assistant.compaction import compress_session
from idca.domains.assistant.contracts import (
    AssistantPreferencesUpdate,
    AssistantRunRequest,
    AssistantSessionCompressRequest,
    AssistantSessionForkRequest,
)
from idca.domains.assistant.preferences import (
    DEFAULT_MODEL_ID,
    DEFAULT_PERMISSION_MODE,
    get_preferences,
    options_payload,
    save_preferences,
    validate_preferences_payload,
)
from idca.domains.assistant.ratelimit import check_user_rate_limit
from idca.domains.assistant.run_service import (
    is_run_active,
    prepare_run,
    recorded_stream,
    request_cancel,
)
from idca.domains.assistant.runtime import _sse, principal_from_user
from idca.domains.assistant.sessions import (
    delete_session,
    finalize_run,
    fork_session,
    get_run,
    list_sessions,
    require_session,
    run_events,
    session_detail,
)
from idca.domains.assistant.usage import (
    enforce_daily_token_quota,
    record_usage,
    usage_snapshot,
)
from idca.llm import build_llm_client
from idca.platform.audit import record_audit
from idca.platform.config import get_settings
from idca.platform.errors import InvalidPayloadError, NotFoundError

router = APIRouter(prefix="/assistant", tags=["assistant"])


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


class AssistantPreferencesRead(BaseModel):
    permission_mode: str
    model_id: str
    mcp_connectors: list[str] = Field(default_factory=list)
    updated_at: datetime | None = None


class AssistantSessionSummary(BaseModel):
    id: str
    title: str
    project: str = ""
    forked_from_id: str | None = None
    message_count: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AssistantSessionListRead(BaseModel):
    items: list[AssistantSessionSummary] = Field(default_factory=list)
    total: int
    limit: int
    offset: int


class AssistantSessionDetailRead(BaseModel):
    id: str
    title: str
    project: str = ""
    forked_from_id: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    history_summary: str = ""
    messages: list[dict[str, Any]] = Field(default_factory=list)


class AssistantSessionCompressRead(BaseModel):
    compressed: bool
    summarized_runs: int = 0
    kept_runs: int = 0
    method: str = "none"
    summary: str = ""
    usage: dict[str, Any] | None = None
    summary_chars: int = 0
    session: AssistantSessionDetailRead


class AssistantRunRead(BaseModel):
    id: str
    session_id: str
    status: str
    engine: str = ""
    model: str = ""
    permission_profile: str = "view"
    intent: str = ""
    num_turns: int = 0
    duration_ms: int = 0
    reply: dict[str, Any] | None = None
    trace: list[dict[str, Any]] = Field(default_factory=list)
    error: str = ""
    usage: dict[str, Any] | None = None
    created_at: datetime | None = None
    completed_at: datetime | None = None


class AssistantRunEventRead(BaseModel):
    seq: int
    type: str
    payload: dict[str, Any]
    created_at: datetime | None = None


class AssistantCancelRead(BaseModel):
    cancelled: bool
    status: str


class AssistantUsageRead(BaseModel):
    day: str
    runs: int = 0
    tool_calls: int = 0
    compressions: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    quota_tokens: int = 0
    remaining_tokens: int = -1
    rate_limit_per_minute: int = 0


def _prefs_read(row: Any) -> AssistantPreferencesRead:
    if row is None:
        return AssistantPreferencesRead(
            permission_mode=DEFAULT_PERMISSION_MODE,
            model_id=DEFAULT_MODEL_ID,
            mcp_connectors=[],
            updated_at=None,
        )
    return AssistantPreferencesRead(
        permission_mode=row.permission_mode,
        model_id=row.model_id,
        mcp_connectors=list(row.mcp_connectors or []),
        updated_at=row.updated_at,
    )


@router.get("/options", response_model=ApiResponse[dict])
async def get_assistant_options(
    request: Request, user: CurrentUser
) -> ApiResponse[dict]:
    """服务端真实目录：权限档位、可选模型、已配置的 MCP 连接器与能力说明。"""
    return ApiResponse(data=options_payload(), trace_id=_trace(request))


@router.get("/preferences", response_model=ApiResponse[AssistantPreferencesRead])
async def get_assistant_preferences(
    request: Request, user: CurrentUser, session: SessionDep
) -> ApiResponse[AssistantPreferencesRead]:
    row = await get_preferences(session, user.id)
    return ApiResponse(data=_prefs_read(row), trace_id=_trace(request))


@router.get("/usage", response_model=ApiResponse[AssistantUsageRead])
async def get_assistant_usage(
    request: Request, user: CurrentUser, session: SessionDep
) -> ApiResponse[AssistantUsageRead]:
    """当前用户今日助手用量（UTC 日）：运行 / 工具调用 / token / 压缩 / 配额。"""
    settings = get_settings()
    snapshot = await usage_snapshot(
        session,
        tenant_id=user.tenant_id,
        user_id=user.id,
        quota=int(getattr(settings, "assistant_daily_token_quota", 0) or 0),
    )
    return ApiResponse(
        data=AssistantUsageRead(
            **snapshot,
            rate_limit_per_minute=int(
                getattr(settings, "assistant_rate_limit_per_minute", 0) or 0
            ),
        ),
        trace_id=_trace(request),
    )


@router.put("/preferences", response_model=ApiResponse[AssistantPreferencesRead])
async def update_assistant_preferences(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    payload: AssistantPreferencesUpdate,
) -> ApiResponse[AssistantPreferencesRead]:
    """保存服务端运行配置；模型与 MCP 连接器必须存在于服务端可用目录。"""
    errors = validate_preferences_payload(
        permission_mode=payload.permission_mode,
        model_id=payload.model_id,
        mcp_connectors=list(payload.mcp_connectors),
    )
    if errors:
        raise InvalidPayloadError("；".join(errors))
    row = await save_preferences(
        session,
        tenant_id=user.tenant_id,
        user_id=user.id,
        permission_mode=payload.permission_mode,
        model_id=payload.model_id,
        mcp_connectors=list(payload.mcp_connectors),
    )
    await record_audit(
        session,
        event="assistant_preferences_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "permission_mode": row.permission_mode,
            "model_id": row.model_id,
            "mcp_connectors": list(row.mcp_connectors or []),
        },
    )
    return ApiResponse(data=_prefs_read(row), trace_id=_trace(request))


@router.get("/sessions", response_model=ApiResponse[AssistantSessionListRead])
async def list_assistant_sessions(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ApiResponse[AssistantSessionListRead]:
    items, total = await list_sessions(
        session,
        tenant_id=user.tenant_id,
        user_id=user.id,
        limit=limit,
        offset=offset,
    )
    return ApiResponse(
        data=AssistantSessionListRead(
            items=[AssistantSessionSummary(**item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=_trace(request),
    )


@router.get(
    "/sessions/{session_id}", response_model=ApiResponse[AssistantSessionDetailRead]
)
async def get_assistant_session(
    request: Request, user: CurrentUser, session: SessionDep, session_id: str
) -> ApiResponse[AssistantSessionDetailRead]:
    detail = await session_detail(
        session, tenant_id=user.tenant_id, user_id=user.id, session_id=session_id
    )
    return ApiResponse(
        data=AssistantSessionDetailRead(**detail), trace_id=_trace(request)
    )


@router.post(
    "/sessions/{session_id}/fork",
    response_model=ApiResponse[AssistantSessionDetailRead],
)
async def fork_assistant_session(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    session_id: str,
    payload: AssistantSessionForkRequest | None = None,
) -> ApiResponse[AssistantSessionDetailRead]:
    source = await require_session(session, user.tenant_id, user.id, session_id)
    new_row = await fork_session(
        session,
        tenant_id=user.tenant_id,
        user_id=user.id,
        source=source,
        title=payload.title if payload is not None else None,
    )
    detail = await session_detail(
        session, tenant_id=user.tenant_id, user_id=user.id, session_id=new_row.id
    )
    await record_audit(
        session,
        event="assistant_session_forked",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"source_session_id": source.id, "session_id": new_row.id},
    )
    return ApiResponse(
        data=AssistantSessionDetailRead(**detail), trace_id=_trace(request)
    )


@router.delete("/sessions/{session_id}", response_model=ApiResponse[dict])
async def delete_assistant_session(
    request: Request, user: CurrentUser, session: SessionDep, session_id: str
) -> ApiResponse[dict]:
    deleted = await delete_session(
        session, tenant_id=user.tenant_id, user_id=user.id, session_id=session_id
    )
    if not deleted:
        raise NotFoundError("会话不存在")
    await record_audit(
        session,
        event="assistant_session_deleted",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"session_id": session_id},
    )
    return ApiResponse(
        data={"deleted": True, "session_id": session_id}, trace_id=_trace(request)
    )


@router.post(
    "/sessions/{session_id}/compress",
    response_model=ApiResponse[AssistantSessionCompressRead],
)
async def compress_assistant_session(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    session_id: str,
    payload: AssistantSessionCompressRequest | None = None,
) -> ApiResponse[AssistantSessionCompressRead]:
    """把较早轮次折叠为服务端摘要，保留最近 keep_last 轮（CR-373）。"""
    settings = get_settings()
    check_user_rate_limit(
        user.id, int(getattr(settings, "assistant_rate_limit_per_minute", 0) or 0)
    )
    await enforce_daily_token_quota(
        session,
        tenant_id=user.tenant_id,
        user_id=user.id,
        quota=int(getattr(settings, "assistant_daily_token_quota", 0) or 0),
    )
    client = (
        build_llm_client() if getattr(settings, "assistant_llm_enabled", False) else None
    )
    result = await compress_session(
        session,
        tenant_id=user.tenant_id,
        user_id=user.id,
        session_id=session_id,
        keep_last=payload.keep_last if payload is not None else 6,
        client=client,
    )
    detail = await session_detail(
        session, tenant_id=user.tenant_id, user_id=user.id, session_id=session_id
    )
    if result.compressed:
        usage = result.usage or {}
        await record_usage(
            session,
            tenant_id=user.tenant_id,
            user_id=user.id,
            usage=result.usage,
            compressions=1,
        )
        await record_audit(
            session,
            event="assistant_session_compressed",
            context=audit_context(request),
            tenant_id=user.tenant_id,
            actor_id=user.id,
            actor_email=user.email,
            detail={
                "session_id": session_id,
                "summarized_runs": result.summarized_runs,
                "kept_runs": result.kept_runs,
                "method": result.method,
                "summary_chars": result.summary_chars,
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
            },
        )
    return ApiResponse(
        data=AssistantSessionCompressRead(
            compressed=result.compressed,
            summarized_runs=result.summarized_runs,
            kept_runs=result.kept_runs,
            method=result.method,
            summary=result.summary,
            usage=result.usage,
            summary_chars=result.summary_chars,
            session=AssistantSessionDetailRead(**detail),
        ),
        trace_id=_trace(request),
    )


@router.post("/runs")
async def create_assistant_run(
    request: Request,
    payload: AssistantRunRequest,
    user: CurrentUser,
    session: SessionDep,
) -> StreamingResponse:
    """返回 SSE：每行 `data: {json}`，形状对齐 Agent SDK 的核心消息类型。"""
    principal = principal_from_user(user)
    audit_ctx = audit_context(request)
    settings = get_settings()
    check_user_rate_limit(
        user.id, int(getattr(settings, "assistant_rate_limit_per_minute", 0) or 0)
    )
    await enforce_daily_token_quota(
        session,
        tenant_id=user.tenant_id,
        user_id=user.id,
        quota=int(getattr(settings, "assistant_daily_token_quota", 0) or 0),
    )
    prepared = await prepare_run(session, payload=payload, principal=principal)

    async def events() -> AsyncIterator[str]:
        async for event in recorded_stream(prepared, principal, audit_ctx):
            yield _sse(event)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "X-Assistant-Session-Id": prepared.session_id,
        },
    )


@router.get("/runs/{run_id}", response_model=ApiResponse[AssistantRunRead])
async def get_assistant_run(
    request: Request, user: CurrentUser, session: SessionDep, run_id: str
) -> ApiResponse[AssistantRunRead]:
    run = await get_run(
        session, tenant_id=user.tenant_id, user_id=user.id, run_id=run_id
    )
    if run is None:
        raise NotFoundError("运行不存在")
    return ApiResponse(
        data=AssistantRunRead(
            id=run.id,
            session_id=run.session_id,
            status=run.status,
            engine=run.engine,
            model=run.model,
            permission_profile=run.permission_profile,
            intent=run.intent,
            num_turns=run.num_turns,
            duration_ms=run.duration_ms,
            reply=run.reply,
            trace=list(run.trace or []),
            error=run.error_message,
            usage=run.usage,
            created_at=run.created_at,
            completed_at=run.completed_at,
        ),
        trace_id=_trace(request),
    )


@router.get(
    "/runs/{run_id}/events", response_model=ApiResponse[list[AssistantRunEventRead]]
)
async def get_assistant_run_events(
    request: Request, user: CurrentUser, session: SessionDep, run_id: str
) -> ApiResponse[list[AssistantRunEventRead]]:
    run = await get_run(
        session, tenant_id=user.tenant_id, user_id=user.id, run_id=run_id
    )
    if run is None:
        raise NotFoundError("运行不存在")
    rows = await run_events(session, run_id=run_id, tenant_id=user.tenant_id)
    return ApiResponse(
        data=[
            AssistantRunEventRead(
                seq=row.seq,
                type=row.type,
                payload=row.payload,
                created_at=row.created_at,
            )
            for row in rows
        ],
        trace_id=_trace(request),
    )


@router.post("/runs/{run_id}/cancel", response_model=ApiResponse[AssistantCancelRead])
async def cancel_assistant_run(
    request: Request, user: CurrentUser, session: SessionDep, run_id: str
) -> ApiResponse[AssistantCancelRead]:
    """取消运行：进程内登记的运行由运行流收尾；孤立的 running 行直接标 cancelled。"""
    run = await get_run(
        session, tenant_id=user.tenant_id, user_id=user.id, run_id=run_id
    )
    if run is None:
        raise NotFoundError("运行不存在")
    if run.status != "running":
        return ApiResponse(
            data=AssistantCancelRead(cancelled=False, status=run.status),
            trace_id=_trace(request),
        )
    if is_run_active(run_id) and request_cancel(run_id):
        return ApiResponse(
            data=AssistantCancelRead(cancelled=True, status="running"),
            trace_id=_trace(request),
        )
    await finalize_run(
        session,
        run_id=run_id,
        tenant_id=user.tenant_id,
        status="cancelled",
        engine=run.engine,
        model=run.model,
        intent=run.intent,
        num_turns=run.num_turns,
        duration_ms=run.duration_ms,
        reply=run.reply,
        trace=list(run.trace or []),
        error_message="本次运行已取消。",
        usage=run.usage,
    )
    await record_audit(
        session,
        event="assistant_run_cancelled",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"run_id": run_id, "engine": run.engine},
    )
    return ApiResponse(
        data=AssistantCancelRead(cancelled=True, status="cancelled"),
        trace_id=_trace(request),
    )
