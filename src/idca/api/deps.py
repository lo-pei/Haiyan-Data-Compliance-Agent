from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.audit import AuditContext
from idca.platform.config import get_settings
from idca.platform.db import get_session, set_tenant_context
from idca.platform.errors import ForbiddenError, UnauthorizedError
from idca.platform.models import User
from idca.platform.security import ACCESS_COOKIE, decode_access_token

SessionDep = Annotated[AsyncSession, Depends(get_session)]

_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    request: Request,
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    """优先取 Authorization 头（脚本/评测），否则读 httpOnly Cookie（浏览器）。"""
    token = credentials.credentials if credentials else request.cookies.get(ACCESS_COOKIE)
    if not token:
        raise UnauthorizedError()
    payload = decode_access_token(token)
    user = await session.get(User, payload.get("sub", ""))
    if user is None or not user.is_active:
        raise UnauthorizedError()
    await set_tenant_context(session, user.tenant_id)
    request.state.user_id = user.id
    request.state.tenant_id = user.tenant_id
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require(*permissions: str) -> Callable[..., User]:
    """要求同时具备全部权限码；超级管理员直接放行。"""

    async def checker(user: CurrentUser) -> User:
        if user.is_superuser:
            return user
        granted = {perm for role in user.roles for perm in role.permissions or []}
        missing = sorted(set(permissions) - granted)
        if missing:
            raise ForbiddenError(f"缺少权限：{', '.join(missing)}")
        return user

    return checker


DocumentReadUser = Annotated[User, Depends(require("document:read"))]
DocumentWriteUser = Annotated[User, Depends(require("document:write"))]
ReviewReadUser = Annotated[User, Depends(require("review:read"))]
ReviewWriteUser = Annotated[User, Depends(require("review:write"))]
ReviewDecideUser = Annotated[User, Depends(require("review:decide"))]
RulesReadUser = Annotated[User, Depends(require("rules:read"))]
LawReadUser = Annotated[User, Depends(require("law:read"))]
LawWriteUser = Annotated[User, Depends(require("law:write"))]
AssetReadUser = Annotated[User, Depends(require("asset:read"))]
AssetWriteUser = Annotated[User, Depends(require("asset:write"))]
AuditReadUser = Annotated[User, Depends(require("audit:read"))]
SettingsReadUser = Annotated[User, Depends(require("settings:read"))]
SettingsWriteUser = Annotated[User, Depends(require("settings:write"))]
WorkflowReadUser = Annotated[User, Depends(require("workflow:read"))]
WorkflowWriteUser = Annotated[User, Depends(require("workflow:write"))]


def client_ip(request: Request) -> str:
    """直连地址；直连来自受信代理时，取 X-Forwarded-For 最左地址。"""
    host = request.client.host if request.client else ""
    trusted = {
        item.strip() for item in get_settings().trusted_proxies.split(",") if item.strip()
    }
    if host and host in trusted:
        forwarded = request.headers.get("x-forwarded-for", "")
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    return host


def audit_context(request: Request) -> AuditContext:
    """从请求提取审计上下文，IP 解析遵循受信代理配置。"""
    return AuditContext(
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent", ""),
        trace_id=getattr(request.state, "trace_id", ""),
    )
