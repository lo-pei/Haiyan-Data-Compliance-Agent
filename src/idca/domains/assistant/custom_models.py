"""用户级自定义 OpenAI 兼容模型接入（CR-410）。

- 仅本人可见 / 可用；模型 id 统一为 ``custom:<row.id>``。
- 端点仅允许 HTTPS 公网地址（防止 SSRF 内网探测）；API Key 使用既有
  assistant secret 加密工具保存，不从接口回显。
- 运行时按 id 取回配置，并构造 OpenAICompatClient 供助手对话使用。
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.assistant.mcp_secrets import decrypt_secret, encrypt_secret
from idca.platform.models import AssistantCustomModel
from idca.platform.webfetch import FetchError, ensure_public_url

CUSTOM_MODEL_PREFIX = "custom:"


def custom_model_id(row_id: str) -> str:
    return f"{CUSTOM_MODEL_PREFIX}{row_id}"


def _row_by_public_id(model_id: str) -> str:
    raw = (model_id or "").strip()
    if raw.startswith(CUSTOM_MODEL_PREFIX):
        return raw[len(CUSTOM_MODEL_PREFIX):]
    return raw


def validate_custom_model_fields(
    *, name: str, base_url: str, model: str, api_key: str
) -> tuple[str, str, str, str]:
    """规范化并做基本格式校验；失败抛 ValueError（带用户可读信息）。"""
    cleaned_name = (name or "").strip()
    cleaned_url = (base_url or "").strip().rstrip("/")
    cleaned_model = (model or "").strip()
    cleaned_key = (api_key or "").strip()
    if not 1 <= len(cleaned_name) <= 80:
        raise ValueError("模型名称需为 1–80 个字符")
    if not 1 <= len(cleaned_model) <= 160:
        raise ValueError("模型标识需为 1–160 个字符")
    if len(cleaned_key) > 500:
        raise ValueError("API Key 过长")
    parts = urlsplit(cleaned_url)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("接口地址仅支持 HTTPS 公网地址")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("接口地址不能包含账号密码、查询串或片段")
    return cleaned_name, cleaned_url, cleaned_model, cleaned_key


async def assert_public_model_base_url(base_url: str) -> None:
    """按 SSRF 防护要求校验解析结果；失败转换为 ValueError。"""
    try:
        await ensure_public_url(base_url)
    except FetchError as exc:
        raise ValueError(f"接口地址未通过安全校验：{exc}") from exc


def custom_model_option(
    row: AssistantCustomModel, *, runtime_ready: bool = True
) -> dict[str, Any]:
    available = bool(row.enabled and runtime_ready)
    if not row.enabled:
        reason = "该自定义模型连接已停用"
    elif not runtime_ready:
        reason = "服务端未启用对话模型规划器（IDCA_ASSISTANT_LLM_ENABLED=false）"
    else:
        reason = ""
    return {
        "id": custom_model_id(row.id),
        "name": row.name,
        "provider": "custom",
        "available": available,
        "description": f"自定义模型 · {row.model}（OpenAI 兼容）",
        "reason": reason,
    }


def custom_model_public(row: AssistantCustomModel) -> dict[str, Any]:
    return {
        "id": row.id,
        "model_id": custom_model_id(row.id),
        "name": row.name,
        "base_url": row.base_url,
        "model": row.model,
        "has_key": bool(row.api_key_encrypted),
        "enabled": bool(row.enabled),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


async def list_custom_models(
    session: AsyncSession, *, tenant_id: str, user_id: str
) -> list[AssistantCustomModel]:
    rows = await session.scalars(
        select(AssistantCustomModel)
        .where(
            AssistantCustomModel.tenant_id == tenant_id,
            AssistantCustomModel.user_id == user_id,
        )
        .order_by(AssistantCustomModel.created_at.asc())
    )
    return list(rows)


async def create_custom_model(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    name: str,
    base_url: str,
    model: str,
    api_key: str,
) -> AssistantCustomModel:
    rows = await list_custom_models(session, tenant_id=tenant_id, user_id=user_id)
    lower_name = name.casefold()
    if any(row.name.casefold() == lower_name for row in rows):
        raise ValueError("已有同名的自定义模型连接")
    row = AssistantCustomModel(
        tenant_id=tenant_id,
        user_id=user_id,
        name=name,
        base_url=base_url,
        model=model,
        api_key_encrypted=encrypt_secret(api_key),
        enabled=True,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def get_custom_model(
    session: AsyncSession, *, tenant_id: str, user_id: str, model_id: str
) -> AssistantCustomModel | None:
    row_id = _row_by_public_id(model_id)
    return await session.scalar(
        select(AssistantCustomModel).where(
            AssistantCustomModel.id == row_id,
            AssistantCustomModel.user_id == user_id,
            AssistantCustomModel.tenant_id == tenant_id,
        )
    )


async def delete_custom_model(
    session: AsyncSession, *, tenant_id: str, user_id: str, model_id: str
) -> bool:
    row = await get_custom_model(
        session, tenant_id=tenant_id, user_id=user_id, model_id=model_id
    )
    if row is None:
        return False
    await session.delete(row)
    await session.commit()
    return True


async def custom_model_runtime(
    session: AsyncSession, *, tenant_id: str, user_id: str, model_id: str
) -> dict[str, str] | None:
    row = await get_custom_model(
        session, tenant_id=tenant_id, user_id=user_id, model_id=model_id
    )
    if row is None or not row.enabled:
        return None
    api_key = decrypt_secret(row.api_key_encrypted)
    if row.api_key_encrypted and not api_key:
        return None
    return {
        "id": custom_model_id(row.id),
        "name": row.name,
        "base_url": row.base_url,
        "model": row.model,
        "api_key": api_key,
    }


async def custom_model_ids_for_user(
    session: AsyncSession, *, tenant_id: str, user_id: str
) -> set[str]:
    rows = await list_custom_models(session, tenant_id=tenant_id, user_id=user_id)
    return {custom_model_id(row.id) for row in rows if row.enabled}
