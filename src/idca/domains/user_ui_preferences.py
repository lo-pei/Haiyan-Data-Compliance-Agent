"""用户个人设置中心偏好（CR-384）：主题 / 字号 / 链接打开方式 / 工具内容注入防护。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import UserUiPreferences

THEME_MODES: tuple[str, ...] = ("light", "dark", "system")
THEME_ACCENTS: tuple[str, ...] = ("default", "warm", "forest", "violet")
FONT_SIZES: tuple[str, ...] = ("sm", "md", "lg", "xl", "xxl")
LINK_OPEN_MODES: tuple[str, ...] = ("same", "new_tab")
DEFAULT_THEME_MODE = "system"
DEFAULT_THEME_ACCENT = "default"
DEFAULT_FONT_SIZE = "md"
DEFAULT_LINK_OPEN_MODE = "same"


def defaults() -> dict[str, Any]:
    return {
        "theme_mode": DEFAULT_THEME_MODE,
        "theme_accent": DEFAULT_THEME_ACCENT,
        "font_size": DEFAULT_FONT_SIZE,
        "link_open_mode": DEFAULT_LINK_OPEN_MODE,
        "tool_content_guard": True,
    }


def options() -> dict[str, Any]:
    """给设置中心 UI 的标签与可用值；语言本期仅简体中文（只读）。"""
    return {
        "theme_modes": [
            {"id": "light", "label": "浅色"},
            {"id": "dark", "label": "深色"},
            {"id": "system", "label": "跟随系统"},
        ],
        "theme_accents": [
            {"id": "default", "label": "默认蓝"},
            {"id": "warm", "label": "暖纸"},
            {"id": "forest", "label": "森林"},
            {"id": "violet", "label": "紫藤"},
        ],
        "font_sizes": [
            {"id": "sm", "label": "小"},
            {"id": "md", "label": "默认"},
            {"id": "lg", "label": "大"},
            {"id": "xl", "label": "特大"},
            {"id": "xxl", "label": "超大"},
        ],
        "link_open_modes": [
            {"id": "same", "label": "当前页打开"},
            {"id": "new_tab", "label": "新标签打开"},
        ],
        "languages": [{"id": "zh-CN", "label": "简体中文", "available": True}],
    }


async def get_ui_preferences(
    session: AsyncSession, user_id: str
) -> UserUiPreferences | None:
    return await session.scalar(
        select(UserUiPreferences).where(UserUiPreferences.user_id == user_id)
    )


def to_dict(row: UserUiPreferences | None) -> dict[str, Any]:
    if row is None:
        return {**defaults(), "updated_at": None}
    return {
        "theme_mode": row.theme_mode,
        "theme_accent": row.theme_accent,
        "font_size": row.font_size,
        "link_open_mode": row.link_open_mode,
        "tool_content_guard": bool(row.tool_content_guard),
        "updated_at": row.updated_at,
    }


async def save_ui_preferences(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    theme_mode: str,
    theme_accent: str,
    font_size: str,
    link_open_mode: str,
    tool_content_guard: bool,
) -> UserUiPreferences:
    row = await get_ui_preferences(session, user_id)
    if row is None:
        row = UserUiPreferences(
            tenant_id=tenant_id,
            user_id=user_id,
            theme_mode=theme_mode,
            theme_accent=theme_accent,
            font_size=font_size,
            link_open_mode=link_open_mode,
            tool_content_guard=tool_content_guard,
        )
        session.add(row)
    else:
        row.theme_mode = theme_mode
        row.theme_accent = theme_accent
        row.font_size = font_size
        row.link_open_mode = link_open_mode
        row.tool_content_guard = tool_content_guard
    await session.commit()
    await session.refresh(row)
    return row


async def tool_content_guard_enabled(session: AsyncSession, user_id: str) -> bool:
    """运行时快速读取：无记录默认开启（纵深防御默认安全）。"""
    row = await get_ui_preferences(session, user_id)
    return True if row is None else bool(row.tool_content_guard)
