"""开放接口 API Key 管理：签发、列表与吊销（JWT + apikey:manage 权限）。"""

from fastapi import APIRouter, Request, status

from idca.api.deps import ApiKeyManageUser, SessionDep, audit_context
from idca.api.schemas import ApiKeyCreate, ApiKeyCreatedRead, ApiKeyRead, ApiResponse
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


@router.get("", response_model=ApiResponse[list[ApiKeyRead]])
async def list_api_keys(
    request: Request, session: SessionDep, user: ApiKeyManageUser
) -> ApiResponse[list[ApiKeyRead]]:
    keys = await ApiKeyService(session).list_keys(user.tenant_id)
    return ApiResponse(
        data=[ApiKeyRead.model_validate(key) for key in keys], trace_id=_trace(request)
    )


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