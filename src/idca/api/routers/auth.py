from fastapi import APIRouter, Request, Response

from idca.api.deps import CurrentUser, SessionDep
from idca.api.schemas import ApiResponse, LoginRequest, TokenRead, UserRead
from idca.domains.auth.service import AuthService
from idca.platform.config import get_settings
from idca.platform.errors import UnauthorizedError
from idca.platform.models import User
from idca.platform.security import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
)

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE_PATH = "/api/v1/auth"


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


def _set_session_cookies(
    response: Response, access: str, access_expires: int, refresh: str, refresh_expires: int
) -> None:
    settings = get_settings()
    common = {
        "httponly": True,
        "secure": settings.cookie_secure,
        "samesite": settings.cookie_samesite,
    }
    response.set_cookie(
        ACCESS_COOKIE, access, max_age=access_expires, path="/", **common
    )
    # 刷新令牌只发给 /auth 下的接口，减少暴露面
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        max_age=refresh_expires,
        path=REFRESH_COOKIE_PATH,
        **common,
    )


def _issue(response: Response, user: User) -> tuple[str, int]:
    access, access_expires = create_access_token(
        user_id=user.id,
        tenant_id=user.tenant_id,
        roles=[role.code for role in user.roles],
    )
    token, refresh_expires = create_refresh_token(user.id, user.tenant_id)
    _set_session_cookies(response, access, access_expires, token, refresh_expires)
    return access, access_expires


@router.post("/login", response_model=ApiResponse[TokenRead])
async def login(
    request: Request, response: Response, payload: LoginRequest, session: SessionDep
) -> ApiResponse[TokenRead]:
    user = await AuthService(session).authenticate(payload.email, payload.password)
    # 浏览器用 Cookie，响应体里的 token 保留给评测脚本与命令行调用
    access, expires_in = _issue(response, user)
    return ApiResponse(
        data=TokenRead(
            access_token=access,
            expires_in=expires_in,
            user=UserRead.from_user(user),
        ),
        trace_id=_trace(request),
    )


@router.post("/refresh", response_model=ApiResponse[TokenRead])
async def refresh(
    request: Request, response: Response, session: SessionDep
) -> ApiResponse[TokenRead]:
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise UnauthorizedError()
    payload = decode_refresh_token(token)
    service = AuthService(session)
    if await service.is_refresh_revoked(payload.get("jti")):
        raise UnauthorizedError("登录状态已失效，请重新登录")
    user = await session.get(User, payload.get("sub", ""))
    if user is None or not user.is_active:
        raise UnauthorizedError()

    # 轮换：旧刷新令牌立即作废，重放只能拿到 401
    await service.revoke_refresh(payload)
    access, expires_in = _issue(response, user)
    return ApiResponse(
        data=TokenRead(
            access_token=access,
            expires_in=expires_in,
            user=UserRead.from_user(user),
        ),
        trace_id=_trace(request),
    )


@router.post("/logout", response_model=ApiResponse[dict])
async def logout(
    request: Request, response: Response, session: SessionDep
) -> ApiResponse[dict]:
    token = request.cookies.get(REFRESH_COOKIE)
    if token:
        try:
            await AuthService(session).revoke_refresh(decode_refresh_token(token))
        except UnauthorizedError:
            # 刷新令牌已过期或损坏，清 Cookie 即可
            pass
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)
    return ApiResponse(data={"logged_out": True}, trace_id=_trace(request))


@router.get("/me", response_model=ApiResponse[UserRead])
async def me(request: Request, user: CurrentUser) -> ApiResponse[UserRead]:
    return ApiResponse(
        data=UserRead.from_user(user),
        trace_id=_trace(request),
    )
