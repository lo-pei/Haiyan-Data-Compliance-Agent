from fastapi import APIRouter, Request, Response

from idca.api.deps import CurrentUser, SessionDep, audit_context
from idca.api.schemas import (
    AccountDeleteRequest,
    AccountQuotaRead,
    ApiResponse,
    AssistantPrefsRead,
    AssistantPrefsUpdate,
    AvatarUpdateRequest,
    ChangePasswordRequest,
    LoginRequest,
    ProfileUpdateRequest,
    TokenRead,
    UserRead,
)
from idca.domains.auth.preferences import get_preferences, save_preferences
from idca.domains.auth.service import AuthService
from idca.domains.prompts.quota import daily_used, quota_snapshot
from idca.platform.audit import record_audit
from idca.platform.config import get_settings
from idca.platform.errors import InvalidPayloadError, UnauthorizedError
from idca.platform.models import User
from idca.platform.security import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    verify_password,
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
    service = AuthService(session, audit_context(request))
    user = await service.authenticate(payload.email, payload.password)
    # 浏览器用 Cookie，响应体里的 token 保留给评测脚本与命令行调用
    access, expires_in = _issue(response, user)
    data = TokenRead(
        access_token=access,
        expires_in=expires_in,
        user=UserRead.from_user(user),
    )
    # 响应体已组装完再写流水，审计失败不影响登录结果
    await service.audit_login_success(user)
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post("/refresh", response_model=ApiResponse[TokenRead])
async def refresh(
    request: Request, response: Response, session: SessionDep
) -> ApiResponse[TokenRead]:
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        raise UnauthorizedError()
    payload = decode_refresh_token(token)
    service = AuthService(session, audit_context(request))
    if await service.is_refresh_revoked(payload.get("jti")):
        raise UnauthorizedError("登录状态已失效，请重新登录")
    user = await session.get(User, payload.get("sub", ""))
    if user is None or not user.is_active:
        raise UnauthorizedError()

    # 轮换：旧刷新令牌立即作废，重放只能拿到 401
    access, expires_in = _issue(response, user)
    data = TokenRead(
        access_token=access,
        expires_in=expires_in,
        user=UserRead.from_user(user),
    )
    # 先签发再吊销并写流水：审计失败不会让已轮换的会话拿不到新令牌
    await service.revoke_refresh(payload, reason="rotation")
    return ApiResponse(data=data, trace_id=_trace(request))


@router.post("/logout", response_model=ApiResponse[dict])
async def logout(
    request: Request, response: Response, session: SessionDep
) -> ApiResponse[dict]:
    token = request.cookies.get(REFRESH_COOKIE)
    context = audit_context(request)
    payload: dict = {}
    if token:
        try:
            payload = decode_refresh_token(token)
            await AuthService(session, context).revoke_refresh(payload, reason="logout")
        except UnauthorizedError:
            # 刷新令牌已过期或损坏，清 Cookie 即可
            payload = {}
    await record_audit(
        session,
        event="logout",
        context=context,
        tenant_id=payload.get("tid", ""),
        actor_id=payload.get("sub", ""),
    )
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)
    return ApiResponse(data={"logged_out": True}, trace_id=_trace(request))


@router.get("/me", response_model=ApiResponse[UserRead])
async def me(request: Request, user: CurrentUser) -> ApiResponse[UserRead]:
    return ApiResponse(
        data=UserRead.from_user(user),
        trace_id=_trace(request),
    )


@router.patch("/me", response_model=ApiResponse[UserRead])
async def update_me(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    payload: ProfileUpdateRequest,
) -> ApiResponse[UserRead]:
    """更新自己的资料（账号名称 / 邮箱 / 手机号 / 微信），仅改显式传入的字段（CR-331/CR-356）。"""
    service = AuthService(session, audit_context(request))
    try:
        updated = await service.update_profile(
            user,
            payload.display_name,
            email=payload.email,
            phone=payload.phone,
            wechat=payload.wechat,
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    return ApiResponse(data=UserRead.from_user(updated), trace_id=_trace(request))


@router.put("/me/avatar", response_model=ApiResponse[UserRead])
async def update_my_avatar(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    payload: AvatarUpdateRequest,
) -> ApiResponse[UserRead]:
    """上传 / 替换自己的头像（data URL：PNG / JPEG / WebP，解码后 ≤200KB；CR-356）。"""
    service = AuthService(session, audit_context(request))
    try:
        updated = await service.update_avatar(user, payload.avatar)
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    return ApiResponse(data=UserRead.from_user(updated), trace_id=_trace(request))


@router.delete("/me/avatar", response_model=ApiResponse[UserRead])
async def delete_my_avatar(
    request: Request, session: SessionDep, user: CurrentUser
) -> ApiResponse[UserRead]:
    """移除自己的头像（CR-356）。"""
    service = AuthService(session, audit_context(request))
    updated = await service.clear_avatar(user)
    return ApiResponse(data=UserRead.from_user(updated), trace_id=_trace(request))


@router.delete("/me", response_model=ApiResponse[dict])
async def delete_my_account(
    request: Request,
    response: Response,
    session: SessionDep,
    user: CurrentUser,
    payload: AccountDeleteRequest,
) -> ApiResponse[dict]:
    """删除自己的账号并清理个人数据（个人信息删除权）。

    需要当前密码与确认短语「删除账号」；租户/组织业务数据保持完整，仅去除个人归属标识。
    """
    if payload.confirm_text.strip() != "删除账号":
        raise InvalidPayloadError("请输入「删除账号」以确认删除")
    if not verify_password(payload.password or "", user.password_hash):
        raise InvalidPayloadError("当前密码不正确，无法删除账号")

    from idca.domains.auth.account_deletion import delete_personal_account

    summary = await delete_personal_account(session, user, get_settings())
    await record_audit(
        session,
        event="account_deleted",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        detail={"deleted": True, **summary},
    )
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH)
    return ApiResponse(
        data={"deleted": True, **summary},
        trace_id=_trace(request),
    )


@router.get("/me/quota", response_model=ApiResponse[AccountQuotaRead])
async def get_my_quota(
    request: Request, session: SessionDep, user: CurrentUser
) -> ApiResponse[AccountQuotaRead]:
    """账号当日额度：优化提示词每日上限 / 已用 / 剩余（剩余 -1 表示不限额；CR-356）。"""
    used = await daily_used(session, user.id)
    limit, used, remaining = quota_snapshot(
        used, get_settings().prompt_optimize_daily_quota
    )
    return ApiResponse(
        data=AccountQuotaRead(
            optimize_daily_quota=limit,
            optimize_used_today=used,
            optimize_remaining=remaining,
        ),
        trace_id=_trace(request),
    )


@router.get("/me/preferences", response_model=ApiResponse[AssistantPrefsRead])
async def get_my_preferences(
    request: Request, session: SessionDep, user: CurrentUser
) -> ApiResponse[AssistantPrefsRead]:
    """读取自己的助手偏好（通用人设 / 个性 / 常用行为风格）；未设置返回空串（CR-352）。"""
    row = await get_preferences(session, user.id)
    data = AssistantPrefsRead(
        persona_prompt=row.persona_prompt if row else "",
        personality=row.personality if row else "",
        behavior_style=row.behavior_style if row else "",
    )
    return ApiResponse(data=data, trace_id=_trace(request))


@router.put("/me/preferences", response_model=ApiResponse[AssistantPrefsRead])
async def update_my_preferences(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    payload: AssistantPrefsUpdate,
) -> ApiResponse[AssistantPrefsRead]:
    """保存自己的助手偏好；只作用于当前账号（按登录用户定位），空串表示清空（CR-352）。"""
    row = await save_preferences(
        session,
        user,
        persona_prompt=payload.persona_prompt,
        personality=payload.personality,
        behavior_style=payload.behavior_style,
    )
    await record_audit(
        session,
        event="assistant_prefs.update",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            # 只记字数，不记偏好正文
            "persona_chars": len(row.persona_prompt),
            "personality_chars": len(row.personality),
            "behavior_style_chars": len(row.behavior_style),
        },
    )
    return ApiResponse(
        data=AssistantPrefsRead(
            persona_prompt=row.persona_prompt,
            personality=row.personality,
            behavior_style=row.behavior_style,
        ),
        trace_id=_trace(request),
    )


@router.post("/change-password", response_model=ApiResponse[dict])
async def change_password(
    request: Request,
    session: SessionDep,
    user: CurrentUser,
    payload: ChangePasswordRequest,
) -> ApiResponse[dict]:
    """修改自己的密码：校验当前密码 + 新密码至少 8 位（CR-331）。"""
    service = AuthService(session, audit_context(request))
    try:
        await service.change_password(
            user, payload.current_password, payload.new_password
        )
    except ValueError as exc:
        raise InvalidPayloadError(str(exc)) from exc
    return ApiResponse(data={"changed": True}, trace_id=_trace(request))
