"""个人设置中心偏好（CR-384）：主题 / 字号 / 链接打开方式 / 工具内容注入防护。"""

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict

from idca.api.deps import CurrentUser, SessionDep, audit_context
from idca.api.schemas import ApiResponse
from idca.domains.user_ui_preferences import (
    get_ui_preferences,
    options,
    save_ui_preferences,
    to_dict,
)
from idca.platform.audit import record_audit

router = APIRouter(prefix="/me", tags=["preferences"])


class UiPreferencesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme_mode: Literal["light", "dark", "system"]
    theme_accent: Literal["default", "warm", "forest", "violet"]
    font_size: Literal["sm", "md", "lg", "xl", "xxl"]
    link_open_mode: Literal["same", "new_tab"]
    tool_content_guard: bool = True


class UiPreferencesRead(UiPreferencesUpdate):
    language: str = "zh-CN"
    options: dict[str, Any] = {}
    updated_at: datetime | None = None


def _read(row: Any) -> UiPreferencesRead:
    return UiPreferencesRead(**to_dict(row), language="zh-CN", options=options())


@router.get("/ui-preferences", response_model=ApiResponse[UiPreferencesRead])
async def get_ui_preferences_endpoint(
    request: Request, user: CurrentUser, session: SessionDep
) -> ApiResponse[UiPreferencesRead]:
    row = await get_ui_preferences(session, user.id)
    return ApiResponse(
        data=_read(row), trace_id=getattr(request.state, "trace_id", "")
    )


@router.put("/ui-preferences", response_model=ApiResponse[UiPreferencesRead])
async def update_ui_preferences_endpoint(
    request: Request,
    user: CurrentUser,
    session: SessionDep,
    payload: UiPreferencesUpdate,
) -> ApiResponse[UiPreferencesRead]:
    row = await save_ui_preferences(
        session,
        tenant_id=user.tenant_id,
        user_id=user.id,
        theme_mode=payload.theme_mode,
        theme_accent=payload.theme_accent,
        font_size=payload.font_size,
        link_open_mode=payload.link_open_mode,
        tool_content_guard=payload.tool_content_guard,
    )
    await record_audit(
        session,
        event="ui_preferences_updated",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "theme_mode": row.theme_mode,
            "theme_accent": row.theme_accent,
            "font_size": row.font_size,
            "link_open_mode": row.link_open_mode,
            "tool_content_guard": bool(row.tool_content_guard),
        },
    )
    return ApiResponse(
        data=_read(row), trace_id=getattr(request.state, "trace_id", "")
    )
