"""开放接口 API Key 管理：签发、列表、吊销与限流配置（JWT + apikey:manage 权限）。"""

from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from idca.api.deps import ApiKeyManageUser, SessionDep, audit_context
from idca.api.schemas import (
    ApiKeyCreate,
    ApiKeyCreatedRead,
    ApiKeyLimitsUpdate,
    ApiKeyRead,
    ApiKeyUsagePoint,
    ApiKeyUsageRead,
    ApiResponse,
)
from idca.domains.open_api.ratelimit import (
    MAX_USAGE_HISTORY_DAYS,
    daily_usage_map,
    resolve_limits,
    usage_history,
    utc_day,
)
from idca.domains.open_api.service import ApiKeyService
from idca.platform.audit import record_audit

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


@router.post(
    "", status_code=status.HTTP_201_CREATED, response_model=ApiResponse[ApiKeyCreatedRead]
)
async def create_api_key(
    request: Request,
    session: SessionDep,
    user: ApiKeyManageUser,
    payload: ApiKeyCreate,
) -> ApiResponse[ApiKeyCreatedRead]:
    """签发 Key；明文只在本响应中出现一次，落库仅存哈希。"""
    key, raw = await ApiKeyService(session).create(
        tenant_id=user.tenant_id,
        name=payload.name,
        permissions=payload.permissions,
        expires_at=payload.expires_at,
        rate_limit_qps=payload.rate_limit_qps,
        daily_quota=payload.daily_quota,
        created_by=user.id,
        created_by_email=user.email,
    )
    data = ApiKeyCreatedRead(**ApiKeyRead.model_validate(key).model_dump(), key=raw)
    await record_audit(
        session,
        event="api_key_created",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "api_key_id": key.id,
            "name": key.name,
            "permissions": key.permissions,
            "expires_at": key.expires_at.isoformat() if key.expires_at else "",
        },
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.get("", response_model=ApiResponse[list[ApiKeyUsageRead]])
async def list_api_keys(
    request: Request, session: SessionDep, user: ApiKeyManageUser
) -> ApiResponse[list[ApiKeyUsageRead]]:
    """本租户 Key 列表：附带当日（UTC）已用次数与生效每日配额。"""
    keys = await ApiKeyService(session).list_keys(user.tenant_id)
    usage = await daily_usage_map(session, [key.id for key in keys], utc_day())
    data = [
        ApiKeyUsageRead(
            **ApiKeyRead.model_validate(key).model_dump(),
            usage_today=usage.get(key.id, 0),
            daily_limit=resolve_limits(key)[1],
        )
        for key in keys
    ]
    return ApiResponse(data=data, trace_id=_trace(request))


@router.get(
    "/{key_id}/usage-history", response_model=ApiResponse[list[ApiKeyUsagePoint]]
)
async def get_api_key_usage_history(
    request: Request,
    session: SessionDep,
    user: ApiKeyManageUser,
    key_id: str,
    days: Annotated[int, Query(ge=1, le=MAX_USAGE_HISTORY_DAYS)] = 30,
) -> ApiResponse[list[ApiKeyUsagePoint]]:
    """按日用量趋势：最近 days 天（含今日，UTC 日界），缺日补 0，日期升序。"""
    key = await ApiKeyService(session).get(user.tenant_id, key_id)
    points = await usage_history(session, key.id, days=days)
    data = [ApiKeyUsagePoint(day=day, count=count) for day, count in points]
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post("/{key_id}/limits", response_model=ApiResponse[ApiKeyRead])
async def update_api_key_limits(
    request: Request,
    session: SessionDep,
    user: ApiKeyManageUser,
    key_id: str,
    payload: ApiKeyLimitsUpdate,
) -> ApiResponse[ApiKeyRead]:
    """调整 Key 级限流覆盖；只改本次传入的字段，显式 null 回落全局配置。"""
    changes = payload.model_dump(exclude_unset=True)
    key, before = await ApiKeyService(session).update_limits(
        user.tenant_id, key_id, changes=changes
    )
    await record_audit(
        session,
        event="api_key_limits_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"api_key_id": key.id, "name": key.name, "before": before, "after": changes},
    )
    return ApiResponse(data=ApiKeyRead.model_validate(key), trace_id=_trace(request))


@router.post("/{key_id}/revoke", response_model=ApiResponse[ApiKeyRead])
async def revoke_api_key(
    request: Request, session: SessionDep, user: ApiKeyManageUser, key_id: str
) -> ApiResponse[ApiKeyRead]:
    """吊销后立即失效；重复吊销幂等，保留记录供审计追溯。"""
    key = await ApiKeyService(session).revoke(user.tenant_id, key_id)
    await record_audit(
        session,
        event="api_key_revoked",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"api_key_id": key.id, "name": key.name},
    )
    return ApiResponse(data=ApiKeyRead.model_validate(key), trace_id=_trace(request))