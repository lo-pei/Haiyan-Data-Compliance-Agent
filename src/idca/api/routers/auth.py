from fastapi import APIRouter, Request

from idca.api.deps import CurrentUser, SessionDep
from idca.api.schemas import ApiResponse, LoginRequest, TokenRead, UserRead
from idca.domains.auth.service import AuthService
from idca.platform.security import create_access_token

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=ApiResponse[TokenRead])
async def login(
    request: Request, payload: LoginRequest, session: SessionDep
) -> ApiResponse[TokenRead]:
    user = await AuthService(session).authenticate(payload.email, payload.password)
    token, expires_in = create_access_token(
        user_id=user.id,
        tenant_id=user.tenant_id,
        roles=[role.code for role in user.roles],
    )
    return ApiResponse(
        data=TokenRead(
            access_token=token,
            expires_in=expires_in,
            user=UserRead.from_user(user),
        ),
        trace_id=getattr(request.state, "trace_id", ""),
    )


@router.get("/me", response_model=ApiResponse[UserRead])
async def me(request: Request, user: CurrentUser) -> ApiResponse[UserRead]:
    return ApiResponse(
        data=UserRead.from_user(user),
        trace_id=getattr(request.state, "trace_id", ""),
    )
