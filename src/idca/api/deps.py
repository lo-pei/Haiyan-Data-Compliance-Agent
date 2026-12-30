import ipaddress
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.open_api import ratelimit
from idca.domains.open_api.service import API_KEY_PREFIX, ApiKeyService
from idca.platform.audit import AuditContext
from idca.platform.config import NETWORK, get_settings, parse_trusted_networks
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
# 修订稿复查跨越审查与整改两个领域：写需 review:write + workflow:write，
# 读需 review:read + workflow:read（require 要求同时具备全部权限码）
RevisionCheckReadUser = Annotated[
    User, Depends(require("review:read", "workflow:read"))
]
RevisionCheckWriteUser = Annotated[
    User, Depends(require("review:write", "workflow:write"))
]
# 法规更新影响清单跨越法规、审查与整改三个领域：读取需同时具备
# law:read + review:read + workflow:read（require 要求同时具备全部权限码）
LawImpactReadUser = Annotated[
    User, Depends(require("law:read", "review:read", "workflow:read"))
]
# 法规更新复查提示：生成需法规写 + 审查/整改读 + 整改写；负责人动作需
# 法规/审查读 + 整改写（require 要求同时具备全部权限码）
LawImpactNoticeGenerateUser = Annotated[
    User,
    Depends(require("law:write", "review:read", "workflow:read", "workflow:write")),
]
LawImpactNoticeActionUser = Annotated[
    User, Depends(require("law:read", "review:read", "workflow:write"))
]
ApiKeyManageUser = Annotated[User, Depends(require("apikey:manage"))]
UserManageUser = Annotated[User, Depends(require("admin:user"))]


@dataclass(frozen=True)
class ApiKeyContext:
    """开放接口调用方：租户与权限范围来自 API Key，不关联具体用户。"""

    tenant_id: str
    key_id: str
    permissions: frozenset[str]


async def get_api_key_context(
    request: Request, session: SessionDep, response: Response
) -> ApiKeyContext:
    """X-API-Key 优先；兼容 Authorization: Bearer idca_sk_... 的服务端集成。

    鉴权通过后立即执行按 Key 限流（QPS + 每日配额）：超限 429 + Retry-After，
    放行时把限额余量写入响应头，便于集成方自适应退避。
    """
    raw = request.headers.get("x-api-key", "").strip()
    if not raw:
        scheme, _, credentials = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() == "bearer" and credentials.strip().startswith(API_KEY_PREFIX):
            raw = credentials.strip()
    if not raw:
        raise UnauthorizedError("缺少 API Key（X-API-Key 请求头）")
    key = await ApiKeyService(session).authenticate(raw)
    # authenticate 可能提交 last_used_at：租户上下文要在其后的新事务里设置
    await set_tenant_context(session, key.tenant_id)
    # 先记下调用方身份再限流：429 也要能在请求级审计中归属到具体 Key
    request.state.tenant_id = key.tenant_id
    request.state.api_key_id = key.id
    state = await ratelimit.enforce(session, key)
    if state.qps_limit > 0:
        response.headers["X-RateLimit-Limit"] = str(state.qps_limit)
        response.headers["X-RateLimit-Remaining"] = str(state.qps_remaining)
    if state.daily_limit > 0:
        response.headers["X-Quota-Limit"] = str(state.daily_limit)
        response.headers["X-Quota-Remaining"] = str(state.daily_remaining)
    return ApiKeyContext(
        tenant_id=key.tenant_id,
        key_id=key.id,
        permissions=frozenset(key.permissions or []),
    )


ApiKeyAuth = Annotated[ApiKeyContext, Depends(get_api_key_context)]


def require_api_scope(*scopes: str) -> Callable[..., ApiKeyContext]:
    """要求 API Key 同时具备全部权限范围。"""

    async def checker(context: ApiKeyAuth) -> ApiKeyContext:
        missing = sorted(set(scopes) - set(context.permissions))
        if missing:
            raise ForbiddenError(f"API Key 缺少权限范围：{', '.join(missing)}")
        return context

    return checker


OpenReviewRead = Annotated[ApiKeyContext, Depends(require_api_scope("review:read"))]
OpenReportRead = Annotated[ApiKeyContext, Depends(require_api_scope("report:read"))]


@lru_cache(maxsize=8)
def _trusted_networks(raw: str) -> tuple[NETWORK, ...]:
    """白名单按配置串缓存解析结果：Settings 启动时已校验，这里只需解析一次。"""
    return parse_trusted_networks(raw)


def _parse_ip(value: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not value:
        return None
    try:
        return ipaddress.ip_address(value.strip())
    except ValueError:
        return None


def client_ip(request: Request) -> str:
    """直连地址；直连命中受信代理（IP 或 CIDR）时，取 X-Forwarded-For 最左的合法地址。

    转发的首个地址不是合法 IP（如 `unknown`、带端口的形态）时回落到直连地址，
    避免把无法解析的值写进审计；多级代理仍只取最左一跳，不做链路逐跳校验。
    """
    host = request.client.host if request.client else ""
    host_ip = _parse_ip(host)
    networks = _trusted_networks(get_settings().trusted_proxies)
    trusted = host_ip is not None and any(
        network.version == host_ip.version and host_ip in network
        for network in networks
    )
    if trusted:
        forwarded = request.headers.get("x-forwarded-for", "")
        first = forwarded.split(",")[0].strip()
        candidate = _parse_ip(first)
        if candidate is not None:
            return str(candidate)
    return host


def audit_context(request: Request) -> AuditContext:
    """从请求提取审计上下文，IP 解析遵循受信代理配置。"""
    return AuditContext(
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent", ""),
        trace_id=getattr(request.state, "trace_id", ""),
    )
