"""租户级 MCP 服务器注册表（CR-377）。

数据库表 `assistant_mcp_servers` 保存租户管理员配置的服务器；token 只存密文，
接口不回显。环境变量 `IDCA_ASSISTANT_MCP_SERVERS` 仍作为全局兜底配置。
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.assistant.mcp import McpServerConfig
from idca.domains.assistant.mcp_secrets import decrypt_secret
from idca.platform.config import get_settings
from idca.platform.models import AssistantMcpServer
from idca.platform.permissions import PERMISSIONS

CONNECTOR_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,23}$")


def validate_mcp_fields(
    *,
    connector: str,
    name: str,
    url: str,
    permission: str,
    allow_private_networks: bool,
    allowed_tools: list[str] | tuple[str, ...],
    timeout_seconds: float,
) -> list[str]:
    """校验租户 MCP 服务器字段；返回错误列表（空列表表示通过）。"""
    errors: list[str] = []
    if not CONNECTOR_RE.match(connector or ""):
        errors.append("连接器标识只能是小写字母/数字/下划线/连字符，最多 24 字符")
    if not (name or "").strip() or len(name) > 120:
        errors.append("名称为空或过长")
    if permission not in PERMISSIONS:
        errors.append("权限码不合法")
    if len(allowed_tools) > 100 or any(
        not isinstance(item, str) or not item.strip() or len(item) > 128
        for item in allowed_tools
    ):
        errors.append("allowed_tools 必须是 ≤100 个非空字符串（单个 ≤128 字符）")
    if not (1.0 <= float(timeout_seconds) <= 60.0):
        errors.append("timeout_seconds 必须在 1–60 秒")
    parts = urlsplit((url or "").strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        errors.append("URL 必须是合法的 http/https 地址")
    elif parts.scheme == "http" and not allow_private_networks:
        errors.append("公网 MCP 仅允许 HTTPS（http 需显式允许私网）")
    if parts.username or parts.password:
        errors.append("URL 不能包含登录信息")
    return errors


def config_from_row(row: AssistantMcpServer, settings: Any | None = None) -> McpServerConfig:
    """DB 行 → 运行时 McpServerConfig（token 解密；enabled 受全局总开关约束）。"""
    settings = settings or get_settings()
    globally_enabled = bool(getattr(settings, "assistant_mcp_enabled", False))
    return McpServerConfig(
        id=f"t-{row.connector}",
        name=row.name or row.connector,
        url=row.url,
        connector=row.connector,
        token=decrypt_secret(row.token_encrypted or ""),
        permission=row.permission,
        read_only=bool(row.read_only),
        enabled=globally_enabled and bool(row.enabled),
        timeout_seconds=float(row.timeout_seconds or 15.0),
        allow_private_networks=bool(row.allow_private_networks),
        allowed_tools=tuple(row.allowed_tools or ()),
    )


async def load_tenant_mcp_servers(
    session: AsyncSession, tenant_id: str, settings: Any | None = None
) -> list[McpServerConfig]:
    """读取某租户全部 DB MCP 服务器（含 disabled，用于 options 展示）。"""
    rows = list(
        await session.scalars(
            select(AssistantMcpServer)
            .where(AssistantMcpServer.tenant_id == tenant_id)
            .order_by(AssistantMcpServer.created_at.asc(), AssistantMcpServer.id.asc())
        )
    )
    return [config_from_row(row, settings) for row in rows]


async def list_tenant_mcp_servers(
    session: AsyncSession, tenant_id: str
) -> list[AssistantMcpServer]:
    return list(
        await session.scalars(
            select(AssistantMcpServer)
            .where(AssistantMcpServer.tenant_id == tenant_id)
            .order_by(AssistantMcpServer.created_at.asc(), AssistantMcpServer.id.asc())
        )
    )


async def get_tenant_mcp_server(
    session: AsyncSession, tenant_id: str, server_id: str
) -> AssistantMcpServer | None:
    return await session.scalar(
        select(AssistantMcpServer).where(
            AssistantMcpServer.tenant_id == tenant_id,
            AssistantMcpServer.id == server_id,
        )
    )


async def get_tenant_mcp_server_by_connector(
    session: AsyncSession, tenant_id: str, connector: str
) -> AssistantMcpServer | None:
    return await session.scalar(
        select(AssistantMcpServer).where(
            AssistantMcpServer.tenant_id == tenant_id,
            AssistantMcpServer.connector == connector,
        )
    )
