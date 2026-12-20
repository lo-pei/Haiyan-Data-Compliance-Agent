"""管理员用户管理：列表 / 创建 / 修改 / 重置密码（CR-331，权限 admin:user）。"""

from fastapi import APIRouter, Query, Request

from idca.api.deps import SessionDep, UserManageUser, audit_context
from idca.api.schemas import (
    AdminUserCreate,
    AdminUserPage,
    AdminUserRead,
    AdminUserUpdate,
    ApiResponse,
    PasswordResetRequest,
    RoleRead,
)
from idca.domains.auth.service import AuthService, is_user_locked
from idca.platform.errors import InvalidPayloadError, NotFoundError

router = APIRouter(prefix="/users", tags=["users"])


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


def _read(service: AuthService, user) -> AdminUserRead:
    return AdminUserRead.from_user(
        user, role_names=service.role_names(), is_locked=is_user_locked(user)
    )


@router.get("", response_model=ApiResponse[AdminUserPage])
async def list_users(
    request: Request,
    session: SessionDep,
    user: UserManageUser,
    keyword: str = Query(default="", max_length=100),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ApiResponse[AdminUserPage]:
    """租户内用户列表：按邮箱或显示名关键词过滤，可选 limit/offset。"""
    service = AuthService(session, audit_context(request))
    rows, total = await service.list_users(
        user.tenant_id, keyword=keyword, limit=limit, offset=offset
    )
    return ApiResponse(
        data=AdminUserPage(
            items=[_read(service, row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=_trace(request),
    )


@router.get("/roles", response_model=ApiResponse[list[RoleRead]])
async def list_roles(
    request: Request, session: SessionDep, user: UserManageUser
) -> ApiResponse[list[RoleRead]]:
    """可选角色列表（内置预设，供新建/编辑用户时选择）。"""
    service = AuthService(session, audit_context(request))
    roles = await service.list_roles(user.tenant_id)
    return ApiResponse(
        data=[RoleRead(code=role.code, name=role.name or role.code) for role in roles],
        trace_id=_trace(request),
    )


@router.post("", response_model=ApiResponse[AdminUserRead], status_code=201)
async def create_user(
    request: Request,
    session: SessionDep,
    user: UserManageUser,
    payload: AdminUserCreate,
) -> ApiResponse[AdminUserRead]:
    """新建用户：邮箱唯一、密码至少 8 位、至少一个角色。"""
    service = AuthService(session, audit_context(request))
    try:
        created = await service.admin_create_user(
            user.tenant_id,
            actor=user,
            email=payload.email,
            password=payload.password,
            display_name=payload.display_name,
            role_codes=payload.role_codes,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    return ApiResponse(data=_read(service, created), trace_id=_trace(request))


@router.patch("/{user_id}", response_model=ApiResponse[AdminUserRead])
async def update_user(
    request: Request,
    session: SessionDep,
    user: UserManageUser,
    user_id: str,
    payload: AdminUserUpdate,
) -> ApiResponse[AdminUserRead]:
    """修改用户显示名 / 角色 / 启停；不能停用或改自己的角色。"""
    service = AuthService(session, audit_context(request))
    try:
        updated = await service.admin_update_user(
            user.tenant_id,
            user_id,
            actor=user,
            display_name=payload.display_name,
            role_codes=payload.role_codes,
            is_active=payload.is_active,
        )
    except LookupError as exc:
        raise NotFoundError(str(exc)) from exc
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    return ApiResponse(data=_read(service, updated), trace_id=_trace(request))


@router.post("/{user_id}/reset-password", response_model=ApiResponse[AdminUserRead])
async def reset_password(
    request: Request,
    session: SessionDep,
    user: UserManageUser,
    user_id: str,
    payload: PasswordResetRequest,
) -> ApiResponse[AdminUserRead]:
    """管理员重置用户密码：同时清除登录失败计数与锁定。"""
    service = AuthService(session, audit_context(request))
    try:
        updated = await service.reset_user_password(
            user.tenant_id, user_id, actor=user, new_password=payload.new_password
        )
    except LookupError as exc:
        raise NotFoundError(str(exc)) from exc
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    return ApiResponse(data=_read(service, updated), trace_id=_trace(request))