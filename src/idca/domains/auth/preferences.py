"""账号级「助手偏好」读写：通用人设提示词 / 个性 / 常用行为风格（CR-352）。

每用户一行；定位只用登录用户本人（user.id），不接受请求体传入用户，
因此不存在跨用户的读写路径。字段允许空串（表示未设置 / 清空）。
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import User, UserAssistantPrefs


async def get_preferences(
    session: AsyncSession, user_id: str
) -> UserAssistantPrefs | None:
    """读取指定用户本人的偏好行；未设置返回 None。"""
    return await session.scalar(
        select(UserAssistantPrefs).where(UserAssistantPrefs.user_id == user_id)
    )


async def save_preferences(
    session: AsyncSession,
    user: User,
    *,
    persona_prompt: str,
    personality: str,
    behavior_style: str,
) -> UserAssistantPrefs:
    """保存（首次写入即插入）当前用户的偏好；三字段均去首尾空白后入库。"""
    row = await get_preferences(session, user.id)
    if row is None:
        row = UserAssistantPrefs(tenant_id=user.tenant_id, user_id=user.id)
        session.add(row)
    row.persona_prompt = (persona_prompt or "").strip()
    row.personality = (personality or "").strip()
    row.behavior_style = (behavior_style or "").strip()
    await session.commit()
    await session.refresh(row)
    return row