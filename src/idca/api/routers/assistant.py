"""对话页合规助手。

CR-368：POST /assistant/runs（SSE 流式）。
CR-369：运行配置（权限档位 / 模型 / MCP 开关）与 session / run / event 持久化。

路由不接受 tenant_id / 权限等客户端字段：身份、运行配置与工具权限全部从
登录态与服务端存储推导。
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from idca.api.deps import (
    CurrentUser,
    SessionDep,
    SettingsReadUser,
    SettingsWriteUser,
    audit_context,
)
from idca.api.schemas import ApiResponse
from idca.domains.assistant.compaction import compress_session
from idca.domains.assistant.custom_models import (
    assert_public_model_base_url,
    create_custom_model,
    custom_model_ids_for_user,
    custom_model_option,
    custom_model_public,
    delete_custom_model,
    list_custom_models,
    validate_custom_model_fields,
)
from idca.domains.assistant.contracts import (
    AssistantMcpServerCreate,
    AssistantMcpServerUpdate,
    AssistantPreferencesUpdate,
    AssistantRunRequest,
    AssistantSessionCompressRequest,
    AssistantSessionForkRequest,
)
from idca.domains.assistant.mcp import discover_server
from idca.domains.assistant.mcp_registry import (
    config_from_row,
    get_tenant_mcp_server,
    get_tenant_mcp_server_by_connector,
    list_tenant_mcp_servers,
    load_tenant_mcp_servers,
    validate_mcp_fields,
)
from idca.domains.assistant.mcp_secrets import encrypt_secret
from idca.domains.assistant.preferences import (
    DEFAULT_MODEL_ID,
    DEFAULT_PERMISSION_MODE,
    get_preferences,
    options_payload,
    save_preferences,
    validate_preferences_payload,
)
from idca.domains.assistant.project_folders import (
    ensure_local_project_folder,
    ensure_project_folder,
    is_allowed_artifact_path,
    project_folder_public,
    rename_project_folder,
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
from idca.domains.assistant.skills import (
    create_custom_skill,
    delete_skill,
    list_skills,
    update_skill,
)
from idca.domains.assistant.usage import (
    enforce_daily_token_quota,
    record_usage,
    usage_history,
    usage_snapshot,
)
from idca.llm import build_llm_client
from idca.platform.audit import record_audit
from idca.platform.config import get_settings
from idca.platform.errors import InvalidPayloadError, NotFoundError
from idca.platform.models import AssistantMcpServer, AssistantRun

router = APIRouter(prefix="/assistant", tags=["assistant"])


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


class AssistantPreferencesRead(BaseModel):
    permission_mode: str
    model_id: str
    mcp_connectors: list[str] = Field(default_factory=list)
    updated_at: datetime | None = None


logger = logging.getLogger(__name__)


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


class AssistantUsagePointRead(BaseModel):
    day: str
    runs: int = 0
    tool_calls: int = 0
    compressions: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class AssistantCustomModelCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    base_url: str = Field(min_length=1, max_length=500)
    model: str = Field(min_length=1, max_length=160)
    api_key: str = Field(default="", max_length=500)


class AssistantCustomModelRead(BaseModel):
    id: str
    model_id: str
    name: str
    base_url: str
    model: str
    has_key: bool = False
    enabled: bool = True
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AssistantMcpServerRead(BaseModel):
    id: str
    connector: str
    name: str
    url: str
    permission: str
    read_only: bool = True
    enabled: bool = True
    allowed_tools: list[str] = Field(default_factory=list)
    allow_private_networks: bool = False
    timeout_seconds: float = 15.0
    has_token: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AssistantMcpServerTestRead(BaseModel):
    connected: bool
    tools: list[str] = Field(default_factory=list)
    error: str = ""


class AssistantSkillRead(BaseModel):
    id: str
    key: str = ""
    name: str
    description: str = ""
    prompt: str
    triggers: list[str] = Field(default_factory=list)
    builtin: bool = False
    enabled: bool = False
    cloud: bool = True
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AssistantSkillCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    prompt: str = Field(min_length=1, max_length=50000)
    triggers: list[str] = Field(default_factory=list, max_length=24)
    enabled: bool = True


class AssistantSkillUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    prompt: str | None = Field(default=None, min_length=1, max_length=50000)
    triggers: list[str] | None = Field(default=None, max_length=24)
    enabled: bool | None = None


def _mcp_server_read(row: Any) -> AssistantMcpServerRead:
    return AssistantMcpServerRead(
        id=row.id,
        connector=row.connector,
        name=row.name,
        url=row.url,
        permission=row.permission,
        read_only=bool(row.read_only),
        enabled=bool(row.enabled),
        allowed_tools=list(row.allowed_tools or []),
        allow_private_networks=bool(row.allow_private_networks),
        timeout_seconds=float(row.timeout_seconds or 15.0),
        has_token=bool(row.token_encrypted),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class AssistantProjectFolderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    path: str | None = Field(default=None, max_length=1000)


class AssistantProjectFolderRename(BaseModel):
    old_name: str = Field(min_length=1, max_length=80)
    new_name: str = Field(min_length=1, max_length=80)


class AssistantProjectFolderRead(BaseModel):
    name: str
    folder_name: str
    created_at: str = ""
    kind: str = "managed"
    path: str = ""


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
    request: Request, user: CurrentUser, session: SessionDep
) -> ApiResponse[dict]:
    """服务端真实目录：权限档位、可选模型、已配置的 MCP 连接器与能力说明。"""
    settings = get_settings()
    tenant_servers = await load_tenant_mcp_servers(session, user.tenant_id, settings)
    data = options_payload(settings, tenant_servers=tenant_servers)
    custom_rows = await list_custom_models(
        session, tenant_id=user.tenant_id, user_id=user.id
    )
    data["models"] = [
        *data.get("models", []),
        *(
            custom_model_option(
                row, runtime_ready=bool(getattr(settings, "assistant_llm_enabled", False))
            )
            for row in custom_rows
            if row.enabled
        ),
    ]
    return ApiResponse(
        data=data,
        trace_id=_trace(request),
    )


_ARTIFACT_EDITABLE_SUFFIXES = {
    ".md",
    ".markdown",
    ".mdx",
    ".txt",
    ".html",
    ".htm",
    ".json",
    ".csv",
    ".yml",
    ".yaml",
    ".xml",
    ".log",
}


class AssistantArtifactWriteRequest(BaseModel):
    path: str = Field(min_length=1, max_length=1500)
    content: str = Field(default="", max_length=600_000)


@router.get("/artifacts/file")
async def get_assistant_artifact_file(
    request: Request,
    user: CurrentUser,
    path: str = Query(..., min_length=1, max_length=1500),
) -> FileResponse:
    """右侧产出预览读取本地产出文件（仅允许当前用户项目/最近目录内的文件）。"""
    resolved = is_allowed_artifact_path(
        get_settings(), user.tenant_id, user.id, path
    )
    if resolved is None:
        raise NotFoundError("产出文件不存在")
    return FileResponse(resolved)


@router.put("/artifacts/file", response_model=ApiResponse[dict])
async def update_assistant_artifact_file(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    payload: AssistantArtifactWriteRequest,
) -> ApiResponse[dict]:
    """编辑产出文档：仅允许当前用户的文本类产出，并同步更新会话里的产物快照。"""
    resolved = is_allowed_artifact_path(
        get_settings(), user.tenant_id, user.id, payload.path
    )
    if resolved is None:
        raise NotFoundError("产出文件不存在")
    if resolved.suffix.lower() not in _ARTIFACT_EDITABLE_SUFFIXES:
        raise InvalidPayloadError("该文件类型不支持内嵌编辑，请使用本机应用打开")
    data = payload.content
    encoded = data.encode("utf-8")
    if len(encoded) > 1_000_000:
        raise InvalidPayloadError("文档内容不能超过 1 MB")
    try:
        resolved.write_text(data, encoding="utf-8")
    except OSError as exc:
        raise InvalidPayloadError(f"保存失败：{exc}") from exc

    updated_session_artifact = False
    try:
        target = resolved.resolve()
        rows = (
            await session.scalars(
                select(AssistantRun)
                .where(
                    AssistantRun.tenant_id == user.tenant_id,
                    AssistantRun.user_id == user.id,
                )
                .order_by(AssistantRun.created_at.desc())
                .limit(200)
            )
        ).all()
        for row in rows:
            reply = row.reply if isinstance(row.reply, dict) else None
            artifacts = reply.get("artifacts") if reply else None
            if not isinstance(artifacts, list):
                continue
            changed = False
            next_artifacts: list[Any] = []
            for item in artifacts:
                if isinstance(item, dict) and item.get("path"):
                    try:
                        same = Path(str(item["path"])).resolve() == target
                    except OSError:
                        same = False
                    if same:
                        item = {**item, "content": data}
                        changed = True
                next_artifacts.append(item)
            if changed:
                row.reply = {**reply, "artifacts": next_artifacts}
                await session.commit()
                updated_session_artifact = True
                break
    except Exception:
        logger.warning("artifact session snapshot update failed: %s", resolved, exc_info=True)

    return ApiResponse(
        data={
            "path": str(resolved),
            "bytes": len(encoded),
            "updated_session_artifact": updated_session_artifact,
        },
        trace_id=_trace(request),
    )


@router.post("/projects", response_model=ApiResponse[AssistantProjectFolderRead])
async def ensure_assistant_project_folder(
    request: Request,
    user: CurrentUser,
    payload: AssistantProjectFolderCreate,
) -> ApiResponse[AssistantProjectFolderRead]:
    """为当前用户确保项目文件夹存在（幂等）。带 path 时登记用户选择的本地文件夹。"""
    try:
        if payload.path:
            meta = await asyncio.to_thread(
                ensure_local_project_folder,
                get_settings(),
                user.tenant_id,
                user.id,
                payload.name,
                payload.path,
            )
        else:
            meta = await asyncio.to_thread(
                ensure_project_folder,
                get_settings(),
                user.tenant_id,
                user.id,
                payload.name,
            )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    return ApiResponse(
        data=AssistantProjectFolderRead(**project_folder_public(meta)),
        trace_id=_trace(request),
    )


@router.patch("/projects", response_model=ApiResponse[AssistantProjectFolderRead])
async def rename_assistant_project_folder(
    request: Request,
    user: CurrentUser,
    payload: AssistantProjectFolderRename,
) -> ApiResponse[AssistantProjectFolderRead]:
    """项目改名时同步重命名本地文件夹；不改文件内容与创建时间前缀。"""
    try:
        meta = await asyncio.to_thread(
            rename_project_folder,
            get_settings(),
            user.tenant_id,
            user.id,
            payload.old_name,
            payload.new_name,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    return ApiResponse(
        data=AssistantProjectFolderRead(**project_folder_public(meta)),
        trace_id=_trace(request),
    )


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


@router.get(
    "/usage-history",
    response_model=ApiResponse[list[AssistantUsagePointRead]],
)
async def get_assistant_usage_history(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    days: int = Query(default=14, ge=1, le=90),
) -> ApiResponse[list[AssistantUsagePointRead]]:
    """最近 days 天（UTC，含今天）助手每日用量，用于用量面板柱状图。"""
    history = await usage_history(
        session, tenant_id=user.tenant_id, user_id=user.id, days=days
    )
    return ApiResponse(
        data=[AssistantUsagePointRead(**item) for item in history],
        trace_id=_trace(request),
    )


@router.get(
    "/custom-models", response_model=ApiResponse[list[AssistantCustomModelRead]]
)
async def list_assistant_custom_models(
    request: Request, user: CurrentUser, session: SessionDep
) -> ApiResponse[list[AssistantCustomModelRead]]:
    """当前用户自己的自定义模型连接（列表不回显 API Key）。"""
    rows = await list_custom_models(
        session, tenant_id=user.tenant_id, user_id=user.id
    )
    return ApiResponse(
        data=[AssistantCustomModelRead(**custom_model_public(row)) for row in rows],
        trace_id=_trace(request),
    )


@router.post(
    "/custom-models", response_model=ApiResponse[AssistantCustomModelRead]
)
async def create_assistant_custom_model(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    payload: AssistantCustomModelCreate,
) -> ApiResponse[AssistantCustomModelRead]:
    """接入一个 OpenAI 兼容模型端点（HTTPS 公网），仅当前用户可用。"""
    try:
        name, base_url, model, api_key = validate_custom_model_fields(
            name=payload.name,
            base_url=payload.base_url,
            model=payload.model,
            api_key=payload.api_key,
        )
        await assert_public_model_base_url(base_url)
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    try:
        row = await create_custom_model(
            session,
            tenant_id=user.tenant_id,
            user_id=user.id,
            name=name,
            base_url=base_url,
            model=model,
            api_key=api_key,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    except IntegrityError as exc:
        await session.rollback()
        raise InvalidPayloadError("已有同名的自定义模型连接") from exc
    await record_audit(
        session,
        event="assistant_custom_model_created",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "connection_id": row.id,
            "name": row.name,
            "base_url": row.base_url,
            "model": row.model,
        },
    )
    return ApiResponse(
        data=AssistantCustomModelRead(**custom_model_public(row)),
        trace_id=_trace(request),
    )


@router.delete(
    "/custom-models/{model_id}", response_model=ApiResponse[dict]
)
async def remove_assistant_custom_model(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    model_id: str,
) -> ApiResponse[dict]:
    """删除当前用户的模型连接；若它正被选中则回落到自动模型。"""
    public_id = model_id if model_id.startswith("custom:") else f"custom:{model_id}"
    deleted = await delete_custom_model(
        session, tenant_id=user.tenant_id, user_id=user.id, model_id=model_id
    )
    if not deleted:
        raise NotFoundError("自定义模型连接不存在")
    prefs = await get_preferences(session, user.id)
    reset_selection = prefs is not None and prefs.model_id == public_id
    if reset_selection and prefs is not None:
        await save_preferences(
            session,
            tenant_id=user.tenant_id,
            user_id=user.id,
            permission_mode=prefs.permission_mode,
            model_id=DEFAULT_MODEL_ID,
            mcp_connectors=list(prefs.mcp_connectors or []),
        )
    await record_audit(
        session,
        event="assistant_custom_model_deleted",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"model_id": public_id, "reset_selection": reset_selection},
    )
    return ApiResponse(
        data={"deleted": True, "model_id": public_id, "reset_selection": reset_selection},
        trace_id=_trace(request),
    )


@router.get("/mcp-servers", response_model=ApiResponse[list[AssistantMcpServerRead]])
async def list_assistant_mcp_servers(
    request: Request, user: SettingsReadUser, session: SessionDep
) -> ApiResponse[list[AssistantMcpServerRead]]:
    """租户管理员查看本租户 MCP 服务器（仅元信息与 has_token，不回显 token）。"""
    rows = await list_tenant_mcp_servers(session, user.tenant_id)
    return ApiResponse(
        data=[_mcp_server_read(row) for row in rows], trace_id=_trace(request)
    )


@router.post("/mcp-servers", response_model=ApiResponse[AssistantMcpServerRead])
async def create_assistant_mcp_server(
    request: Request,
    user: SettingsWriteUser,
    session: SessionDep,
    payload: AssistantMcpServerCreate,
) -> ApiResponse[AssistantMcpServerRead]:
    """租户管理员登记 MCP 服务器；token 加密存储且不回显（CR-377）。"""
    connector = payload.connector.strip().lower()
    name = payload.name.strip()
    url = payload.url.strip()
    permission = payload.permission.strip()
    allowed_tools = [item.strip() for item in payload.allowed_tools if item.strip()]
    errors = validate_mcp_fields(
        connector=connector,
        name=name,
        url=url,
        permission=permission,
        allow_private_networks=payload.allow_private_networks,
        allowed_tools=allowed_tools,
        timeout_seconds=payload.timeout_seconds,
    )
    if errors:
        raise InvalidPayloadError("；".join(errors))
    existing = await get_tenant_mcp_server_by_connector(
        session, user.tenant_id, connector
    )
    if existing is not None:
        raise InvalidPayloadError("该连接器已存在")
    row = AssistantMcpServer(
        tenant_id=user.tenant_id,
        connector=connector,
        name=name,
        url=url,
        token_encrypted=encrypt_secret(payload.token.strip()),
        permission=permission,
        read_only=payload.read_only,
        enabled=payload.enabled,
        allowed_tools=allowed_tools,
        allow_private_networks=payload.allow_private_networks,
        timeout_seconds=payload.timeout_seconds,
        created_by=user.id,
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise InvalidPayloadError("该连接器已存在") from None
    await session.refresh(row)
    await record_audit(
        session,
        event="assistant_mcp_server_created",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "server_id": row.id,
            "connector": row.connector,
            "url": row.url,
            "permission": row.permission,
            "read_only": bool(row.read_only),
            "enabled": bool(row.enabled),
            "allowed_tools": len(row.allowed_tools or []),
            "has_token": bool(row.token_encrypted),
            "allow_private_networks": bool(row.allow_private_networks),
        },
    )
    return ApiResponse(data=_mcp_server_read(row), trace_id=_trace(request))


@router.patch(
    "/mcp-servers/{server_id}", response_model=ApiResponse[AssistantMcpServerRead]
)
async def update_assistant_mcp_server(
    request: Request,
    user: SettingsWriteUser,
    session: SessionDep,
    server_id: str,
    payload: AssistantMcpServerUpdate,
) -> ApiResponse[AssistantMcpServerRead]:
    row = await get_tenant_mcp_server(session, user.tenant_id, server_id)
    if row is None:
        raise NotFoundError("MCP 服务器不存在")
    fields = payload.model_dump(exclude_unset=True)
    updates = {key: value for key, value in fields.items() if value is not None}
    prospective_name = str(updates.get("name", row.name)).strip()
    prospective_url = str(updates.get("url", row.url)).strip()
    prospective_permission = str(
        updates.get("permission", row.permission)
    ).strip()
    prospective_tools = [
        str(item).strip()
        for item in updates.get("allowed_tools", row.allowed_tools or [])
        if str(item).strip()
    ]
    prospective_private = bool(
        updates.get("allow_private_networks", row.allow_private_networks)
    )
    prospective_timeout = float(
        updates.get("timeout_seconds", row.timeout_seconds or 15.0)
    )
    errors = validate_mcp_fields(
        connector=row.connector,
        name=prospective_name,
        url=prospective_url,
        permission=prospective_permission,
        allow_private_networks=prospective_private,
        allowed_tools=prospective_tools,
        timeout_seconds=prospective_timeout,
    )
    if errors:
        raise InvalidPayloadError("；".join(errors))
    if "name" in updates:
        row.name = prospective_name
    if "url" in updates:
        row.url = prospective_url
    if "permission" in updates:
        row.permission = prospective_permission
    if "read_only" in updates:
        row.read_only = bool(updates["read_only"])
    if "enabled" in updates:
        row.enabled = bool(updates["enabled"])
    if "allowed_tools" in updates:
        row.allowed_tools = prospective_tools
    if "allow_private_networks" in updates:
        row.allow_private_networks = prospective_private
    if "timeout_seconds" in updates:
        row.timeout_seconds = prospective_timeout
    if "token" in fields and fields["token"] is not None:
        row.token_encrypted = encrypt_secret(str(fields["token"]).strip())
    await session.commit()
    await session.refresh(row)
    changed = sorted(updates.keys())
    if "token" in fields and fields["token"] is not None:
        changed.append("token")
    await record_audit(
        session,
        event="assistant_mcp_server_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "server_id": row.id,
            "connector": row.connector,
            "fields": changed,
            "has_token": bool(row.token_encrypted),
        },
    )
    return ApiResponse(data=_mcp_server_read(row), trace_id=_trace(request))


@router.delete("/mcp-servers/{server_id}", response_model=ApiResponse[dict])
async def delete_assistant_mcp_server(
    request: Request,
    user: SettingsWriteUser,
    session: SessionDep,
    server_id: str,
) -> ApiResponse[dict]:
    row = await get_tenant_mcp_server(session, user.tenant_id, server_id)
    if row is None:
        raise NotFoundError("MCP 服务器不存在")
    connector = row.connector
    await session.delete(row)
    await session.commit()
    await record_audit(
        session,
        event="assistant_mcp_server_deleted",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"server_id": server_id, "connector": connector},
    )
    return ApiResponse(
        data={"deleted": True, "server_id": server_id}, trace_id=_trace(request)
    )


@router.post(
    "/mcp-servers/{server_id}/test",
    response_model=ApiResponse[AssistantMcpServerTestRead],
)
async def test_assistant_mcp_server(
    request: Request,
    user: SettingsWriteUser,
    session: SessionDep,
    server_id: str,
) -> ApiResponse[AssistantMcpServerTestRead]:
    """对已保存服务器做一次 tools/list（不落库、不返回 schema / token）。"""
    row = await get_tenant_mcp_server(session, user.tenant_id, server_id)
    if row is None:
        raise NotFoundError("MCP 服务器不存在")
    settings = get_settings()
    discovery = await discover_server(
        config_from_row(row, settings),
        max_tools=int(getattr(settings, "assistant_mcp_max_tools", 30)),
    )
    return ApiResponse(
        data=AssistantMcpServerTestRead(
            connected=not discovery.error,
            tools=[tool.name for tool in discovery.tools],
            error=discovery.error,
        ),
        trace_id=_trace(request),
    )


@router.get("/skills", response_model=ApiResponse[list[AssistantSkillRead]])
async def list_assistant_skills(
    request: Request, user: CurrentUser, session: SessionDep
) -> ApiResponse[list[AssistantSkillRead]]:
    """当前用户的技能：内置 5 项（含启停状态）+ 已上传云端的自定义技能。"""
    rows = await list_skills(session, user.tenant_id, user.id)
    return ApiResponse(
        data=[AssistantSkillRead(**row) for row in rows], trace_id=_trace(request)
    )


@router.post("/skills", response_model=ApiResponse[AssistantSkillRead])
async def create_assistant_skill(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    payload: AssistantSkillCreate,
) -> ApiResponse[AssistantSkillRead]:
    """创建自定义技能并上传到云端（服务端保存，跨设备可用）。"""
    name = payload.name.strip()
    prompt = payload.prompt.strip()
    if not name:
        raise InvalidPayloadError("技能名称不能为空")
    if not prompt:
        raise InvalidPayloadError("技能提示词不能为空")
    try:
        row = await create_custom_skill(
            session,
            tenant_id=user.tenant_id,
            user_id=user.id,
            name=name,
            description=payload.description,
            prompt=prompt,
            triggers=payload.triggers,
            enabled=payload.enabled,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from None
    return ApiResponse(data=AssistantSkillRead(**row), trace_id=_trace(request))


@router.patch("/skills/{skill_id}", response_model=ApiResponse[AssistantSkillRead])
async def update_assistant_skill(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    skill_id: str,
    payload: AssistantSkillUpdate,
) -> ApiResponse[AssistantSkillRead]:
    """启停内置技能，或更新云端自定义技能。"""
    fields = payload.model_dump(exclude_unset=True)
    try:
        row = await update_skill(
            session,
            tenant_id=user.tenant_id,
            user_id=user.id,
            skill_id=skill_id,
            fields=fields,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from None
    if row is None:
        raise NotFoundError("技能不存在")
    return ApiResponse(data=AssistantSkillRead(**row), trace_id=_trace(request))


@router.delete("/skills/{skill_id}", response_model=ApiResponse[dict])
async def delete_assistant_skill(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    skill_id: str,
) -> ApiResponse[dict]:
    """删除自定义技能；内置技能只能停用。"""
    try:
        deleted = await delete_skill(
            session,
            tenant_id=user.tenant_id,
            user_id=user.id,
            skill_id=skill_id,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from None
    if not deleted:
        raise NotFoundError("技能不存在")
    return ApiResponse(
        data={"deleted": True, "skill_id": skill_id}, trace_id=_trace(request)
    )


@router.put("/preferences", response_model=ApiResponse[AssistantPreferencesRead])
async def update_assistant_preferences(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    payload: AssistantPreferencesUpdate,
) -> ApiResponse[AssistantPreferencesRead]:
    """保存服务端运行配置；模型与 MCP 连接器必须存在于服务端可用目录。"""
    settings = get_settings()
    tenant_servers = await load_tenant_mcp_servers(session, user.tenant_id, settings)
    custom_ids = await custom_model_ids_for_user(
        session, tenant_id=user.tenant_id, user_id=user.id
    )
    errors = validate_preferences_payload(
        permission_mode=payload.permission_mode,
        model_id=payload.model_id,
        mcp_connectors=list(payload.mcp_connectors),
        tenant_servers=tenant_servers,
        settings=settings,
        extra_model_ids=custom_ids,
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
