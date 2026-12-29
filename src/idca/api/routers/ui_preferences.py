"""个人设置中心偏好（CR-384）：主题 / 字号 / 链接打开方式 / 工具内容注入防护。"""

import re
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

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
    # 背景板（CR-20261225-465）：默认跟随主题；纯色用 #RRGGBB；图片为压缩后的 data URL。
    background_mode: Literal["default", "color", "image"] = "default"
    background_color: str = "#f5f7f9"
    background_image: str = ""
    background_dim: int = Field(default=55, ge=0, le=90)

    @field_validator("background_color")
    @classmethod
    def _normalize_background_color(cls, value: str) -> str:
        color = (value or "").strip().lower()
        if not re.fullmatch(r"#[0-9a-f]{6}", color):
            raise ValueError("背景颜色须为 #RRGGBB 格式")
        return color

    @field_validator("background_image")
    @classmethod
    def _validate_background_image(cls, value: str) -> str:
        image = (value or "").strip()
        if not image:
            return ""
        if len(image) > 2_000_000:
            raise ValueError("背景图片过大（请压缩至 2MB 以内）")
        if not re.match(
            r"^data:image/(?:png|jpe?g|webp|gif);base64,[A-Za-z0-9+/=\s]+$", image
        ):
            raise ValueError("背景图片仅支持 PNG / JPG / WebP / GIF 的 data URL")
        return image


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
        background_mode=payload.background_mode,
        background_color=payload.background_color,
        background_image=payload.background_image,
        background_dim=payload.background_dim,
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
            "background_mode": row.background_mode,
            "background_color": row.background_color,
            "background_has_image": bool(row.background_image),
            "background_dim": int(row.background_dim),
        },
    )
    return ApiResponse(
        data=_read(row), trace_id=getattr(request.state, "trace_id", "")
    )
