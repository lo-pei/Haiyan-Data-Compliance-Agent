"""对话助手（CR-377）：租户级 MCP 服务器注册表、token 加密与 allowlist。"""

from types import SimpleNamespace

import pytest
from conftest import TENANT_A, auth_header
from sqlalchemy import select

from idca.domains.assistant.mcp import (
    McpDiscoveredTool,
    McpDiscovery,
    McpServerConfig,
    build_mcp_tool_specs,
)
from idca.domains.assistant.mcp_registry import load_tenant_mcp_servers
from idca.domains.assistant.mcp_secrets import decrypt_secret, encrypt_secret
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory
from idca.platform.models import AuditLog

SERVERS = "/api/v1/assistant/mcp-servers"
PREFS = "/api/v1/assistant/preferences"


@pytest.fixture
def mcp_enabled(monkeypatch):
    monkeypatch.setenv("IDCA_ASSISTANT_MCP_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def _payload(**overrides):
    data = {
        "connector": "pkulaw",
        "name": "北大法宝",
        "url": "https://mcp.example.test/mcp",
        "token": "secret-token-123",
        "permission": "law:read",
        "read_only": True,
        "enabled": True,
        "allowed_tools": ["echo"],
        "allow_private_networks": False,
        "timeout_seconds": 15,
    }
    data.update(overrides)
    return data


def test_token_encryption_roundtrip():
    cipher = encrypt_secret("secret-token-123")
    assert cipher.startswith("v1:")
    assert "secret-token-123" not in cipher
    assert decrypt_secret(cipher) == "secret-token-123"
    assert decrypt_secret("") == ""
    assert decrypt_secret("not-a-token") == ""


async def test_tenant_mcp_server_crud_options_and_audit(client, tokens, mcp_enabled):
    admin = auth_header(tokens["admin"])
    reviewer = auth_header(tokens["reviewer"])
    created_id = ""
    try:
        # 创建前 options 中所有连接器未配置
        before = (await client.get("/api/v1/assistant/options", headers=reviewer)).json()["data"]
        assert all(not item["configured"] for item in before["mcp_connectors"])

        # 普通合规专员无 settings:write，不能创建
        forbidden = await client.post(SERVERS, json=_payload(), headers=reviewer)
        assert forbidden.status_code == 403

        invalid = await client.post(
            SERVERS,
            json=_payload(connector="Bad Connector", permission="root:all"),
            headers=admin,
        )
        assert invalid.status_code == 422
        bad_url = await client.post(
            SERVERS,
            json=_payload(connector="qcc", url="http://insecure.example/mcp"),
            headers=admin,
        )
        assert bad_url.status_code == 422

        created = await client.post(SERVERS, json=_payload(), headers=admin)
        assert created.status_code == 200, created.text
        data = created.json()["data"]
        created_id = data["id"]
        assert data["connector"] == "pkulaw"
        assert data["has_token"] is True
        assert "token" not in data and "token_encrypted" not in data
        assert data["allowed_tools"] == ["echo"]
        assert data["read_only"] is True

        # 管理员 / 有 settings:read 的角色可以看到列表（不回显 token）
        listed = await client.get(SERVERS, headers=admin)
        assert listed.status_code == 200
        assert [row["connector"] for row in listed.json()["data"]] == ["pkulaw"]
        assert "token" not in listed.json()["data"][0]

        # options 现在把该连接器标为已配置 / 可用
        opts = (await client.get("/api/v1/assistant/options", headers=reviewer)).json()["data"]
        by_id = {item["id"]: item for item in opts["mcp_connectors"]}
        assert by_id["pkulaw"]["configured"] is True
        assert by_id["pkulaw"]["available"] is True
        assert by_id["pkulaw"]["server_id"] == "t-pkulaw"
        # 未配置项仍不可用
        assert by_id["qcc"]["available"] is False

        # 普通用户可以把自己的 MCP 开关切到已配置的服务器；未知连接器仍 422
        try:
            saved = await client.put(
                PREFS,
                json={
                    "permission_mode": "view",
                    "model_id": "auto",
                    "mcp_connectors": ["pkulaw"],
                },
                headers=reviewer,
            )
            assert saved.status_code == 200, saved.text
            assert saved.json()["data"]["mcp_connectors"] == ["pkulaw"]
            unknown = await client.put(
                PREFS,
                json={
                    "permission_mode": "view",
                    "model_id": "auto",
                    "mcp_connectors": ["qcc"],
                },
                headers=reviewer,
            )
            assert unknown.status_code == 422
        finally:
            await client.put(
                PREFS,
                json={
                    "permission_mode": "view",
                    "model_id": "auto",
                    "mcp_connectors": [],
                },
                headers=reviewer,
            )

        async with get_session_factory()() as db:
            configs = await load_tenant_mcp_servers(db, TENANT_A)
            assert len(configs) == 1
            config = configs[0]
            assert config.connector == "pkulaw" and config.id == "t-pkulaw"
            assert config.token == "secret-token-123"
            assert config.allowed_tools == ("echo",)
            assert config.enabled is True and config.read_only is True

        # PATCH：改名 / 禁用 / 清空 token；仍不回显 token
        patched = await client.patch(
            f"{SERVERS}/{created_id}",
            json={"name": "北大法宝（已改名）", "enabled": False, "token": ""},
            headers=admin,
        )
        assert patched.status_code == 200, patched.text
        patched_data = patched.json()["data"]
        assert patched_data["name"] == "北大法宝（已改名）"
        assert patched_data["enabled"] is False
        assert patched_data["has_token"] is False

        opts2 = (await client.get("/api/v1/assistant/options", headers=reviewer)).json()["data"]
        item2 = {item["id"]: item for item in opts2["mcp_connectors"]}["pkulaw"]
        assert item2["configured"] is True
        assert item2["available"] is False

        # 测试端点（monkeypatch discover_server，不发真实网络请求）
        from idca.api.routers import assistant as assistant_router

        async def fake_discover(server, **_kwargs):
            return SimpleNamespace(
                error="",
                tools=[SimpleNamespace(name="echo"), SimpleNamespace(name="lookup")],
            )

        original = assistant_router.discover_server
        assistant_router.discover_server = fake_discover
        try:
            tested = await client.post(
                f"{SERVERS}/{created_id}/test", headers=admin
            )
            assert tested.status_code == 200, tested.text
            assert tested.json()["data"] == {
                "connected": True,
                "tools": ["echo", "lookup"],
                "error": "",
            }
        finally:
            assistant_router.discover_server = original

        async with get_session_factory()() as db:
            events = list(
                await db.scalars(
                    select(AuditLog).where(
                        AuditLog.tenant_id == TENANT_A,
                        AuditLog.event.in_(
                            [
                                "assistant_mcp_server_created",
                                "assistant_mcp_server_updated",
                            ]
                        ),
                    )
                )
            )
            created_detail = next(
                row.detail
                for row in events
                if row.event == "assistant_mcp_server_created"
                and row.detail.get("server_id") == created_id
            )
            assert "secret-token-123" not in str(created_detail)
            assert "token" not in created_detail
            assert created_detail["connector"] == "pkulaw"
            updated_detail = next(
                row.detail
                for row in events
                if row.event == "assistant_mcp_server_updated"
                and row.detail.get("server_id") == created_id
            )
            assert "token" in updated_detail["fields"]
            assert "secret-token-123" not in str(updated_detail)

        deleted = await client.delete(f"{SERVERS}/{created_id}", headers=admin)
        assert deleted.status_code == 200
        created_id = ""
        opts3 = (await client.get("/api/v1/assistant/options", headers=reviewer)).json()["data"]
        assert all(not item["configured"] for item in opts3["mcp_connectors"])
    finally:
        if created_id:
            await client.delete(f"{SERVERS}/{created_id}", headers=admin)


def test_allowed_tools_filters_mcp_specs():
    server = McpServerConfig(
        id="t-demo",
        name="Demo",
        url="https://mcp.example.test/mcp",
        connector="demo",
        permission="law:read",
        allowed_tools=("echo",),
    )
    discovery = McpDiscovery(
        server=server,
        tools=(
            McpDiscoveredTool(
                name="echo",
                description="echo",
                input_schema={"type": "object"},
                read_only=True,
            ),
            McpDiscoveredTool(
                name="other",
                description="other",
                input_schema={"type": "object"},
                read_only=True,
            ),
        ),
    )
    specs = build_mcp_tool_specs([discovery], max_tools=10, max_result_chars=100)
    assert list(specs) == ["mcp__t-demo__echo"]
