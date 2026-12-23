"""对话助手运行配置：权限四档、模型目录、MCP 连接器开关（CR-369）。

CR-368 的这些控件只存在于浏览器 localStorage，看起来生效但服务端完全
不知道。本模块把它们升级为账号级服务端配置：写入前用服务端枚举 / 目录
校验，运行时再按服务端配置快照执行（而不是信任请求体）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.config import get_settings
from idca.platform.models import AssistantPreferences

DEFAULT_PERMISSION_MODE = "view"
DEFAULT_MODEL_ID = "auto"

# 服务端模型目录中的展示名（同一服务商、不同模型 ID 复用 llm_base_url/api_key）
SERVER_MODEL_LABELS: dict[str, str] = {
    "deepseek-flash": "DeepSeek-V4.1-Flash",
    "deepseek-chat": "DeepSeek-V4.1-Flash",
    "deepseek-v4-pro": "DeepSeek-V4-Pro",
    "glm-5.4": "GLM-5.4",
    "glm-5.3": "GLM-5.3",
    "glm-5.3-flash": "GLM-5.3-Flash",
    "k3.1-pro": "K3.1 Pro",
    "k3.2-flash": "K3.2 Flash",
    "minimax-m4": "MiniMax-M4",
    "qwen4-max": "Qwen4-Max",
    "minimax-m4-highspeed": "MiniMax-M4-Highspeed",
    "kimi-k3": "Kimi-K3",
}
SERVER_MODEL_DESCRIPTIONS: dict[str, str] = {
    "deepseek-flash": "快速响应，适合日常任务与多步工具调用",
    "deepseek-chat": "快速响应，适合日常任务与多步工具调用",
    "deepseek-v4-pro": "复杂任务与专业工作兼备",
    "glm-5.4": "测试别名 · 实际由 DeepSeek 路由",
    "glm-5.3": "测试别名 · 实际由 DeepSeek 路由",
    "glm-5.3-flash": "测试别名 · 实际由 DeepSeek 路由",
    "k3.1-pro": "测试别名 · 实际由 DeepSeek 路由",
    "k3.2-flash": "测试别名 · 实际由 DeepSeek 路由",
    "minimax-m4": "测试别名 · 实际由 DeepSeek 路由",
    "qwen4-max": "测试别名 · 实际由 DeepSeek 路由",
    "minimax-m4-highspeed": "测试别名 · 实际由 DeepSeek 路由",
    "kimi-k3": "测试别名 · 实际由 DeepSeek 路由",
}
# 仅测试阶段使用：让菜单中的厂商模型名可被选择，但实际请求统一走主 LLM。
TEST_ALIAS_MODEL_IDS: tuple[str, ...] = (
    "glm-5.4",
    "glm-5.3",
    "glm-5.3-flash",
    "k3.1-pro",
    "k3.2-flash",
    "minimax-m4",
    "qwen4-max",
    "minimax-m4-highspeed",
    "kimi-k3",
)


def server_model_ids(settings: Any | None = None) -> list[str]:
    """服务端同一 LLM 端点下可选的模型 ID（主模型 + 逗号分隔的额外模型）。"""
    settings = settings or get_settings()
    raw = [str(getattr(settings, "llm_model", "") or "").strip()]
    extra = str(getattr(settings, "llm_extra_models", "") or "")
    raw.extend(part.strip() for part in extra.replace(";", ",").split(","))
    result: list[str] = []
    seen: set[str] = set()
    for model_id in raw:
        if model_id and model_id not in seen:
            seen.add(model_id)
            result.append(model_id)
    return result


def resolve_configured_llm_model_id(
    selected: str, settings: Any | None = None
) -> str:
    """把可选模型 id 解析为真正要发给 LLM 端点的模型 id。

    - 服务端配置的真实模型：原样返回；
    - 测试别名：返回主模型（实际仍走配置的 DeepSeek 端点）；
    - 未知 / 已关闭的别名：返回空字符串。
    """
    settings = settings or get_settings()
    chosen = (selected or "").strip()
    if not chosen or chosen in {"auto", "local"}:
        return ""
    models = server_model_ids(settings)
    if chosen in models:
        return chosen
    if bool(getattr(settings, "llm_test_aliases", False)) and chosen in TEST_ALIAS_MODEL_IDS:
        return models[0] if models else ""
    return ""


def selectable_model_ids(settings: Any | None = None) -> list[str]:
    """偏好设置可接受的模型 id 列表（真实模型 + 测试别名）。"""
    settings = settings or get_settings()
    result = server_model_ids(settings)
    if bool(getattr(settings, "llm_test_aliases", False)):
        for model_id in TEST_ALIAS_MODEL_IDS:
            if model_id not in result:
                result.append(model_id)
    return result


def _llm_unavailable_reason(settings: Any) -> str:
    if not settings.assistant_llm_enabled:
        return "服务端未启用对话模型规划器（IDCA_ASSISTANT_LLM_ENABLED=false）"
    if not settings.llm_enabled:
        return "服务端未启用 LLM（IDCA_LLM_ENABLED=false）"
    return "服务端未配置 LLM API Key"

# 四档权限与 SDK permission mode 的语义对应（当前只注册了只读工具）：
# - view         只读工具可用；任何写工具一律拒绝
# - workspace    只读工具 +（未来）工作区内写工具；当前没有写工具，等效只读
# - full         所有已注册工具；当前没有写 / shell / 网络工具，不会解锁额外能力
# - auto_review  读工具自动放行；写工具必须逐次人工批准（尚未提供审批流，写工具先拒绝）
PERMISSION_MODES: tuple[dict[str, Any], ...] = (
    {
        "id": "view",
        "label": "仅可查看",
        "description": "只能读取与分析内容，不做任何修改",
        "effect": "仅允许调用只读工具；写类工具一律拒绝。",
        "allows_write": False,
    },
    {
        "id": "workspace",
        "label": "工作区内修改",
        "description": "预留写入项目工作区的工具（暂未提供）",
        "effect": (
            "只读工具可用；当前版本没有工作区写工具，因此与「仅可查看」等效，"
            "待写工具接入后生效。"
        ),
        "allows_write": False,
    },
    {
        "id": "full",
        "label": "完全权限",
        "description": "当前无写工具，不会解锁额外能力",
        "effect": (
            "当前版本没有任何文件、shell 或联网写工具，因此不会解锁额外能力；"
            "已注册工具仍受服务端权限码校验。"
        ),
        "allows_write": False,
        "warning": True,
    },
    {
        "id": "auto_review",
        "label": "自动审查",
        "description": "读工具自动放行；写工具需人工批准",
        "effect": "读工具自动放行；写工具需逐次审批，但审批流尚未提供，写工具会被拒绝。",
        "allows_write": False,
        "experimental": True,
    },
)
PERMISSION_MODE_IDS = frozenset(item["id"] for item in PERMISSION_MODES)

# 前端展示用的 MCP 连接器预设（仅名称与 logo）；是否真的可连接只由服务端
# IDCA_ASSISTANT_MCP_SERVERS 决定。前端不能凭此列表宣称「已连接」。
MCP_CONNECTOR_PRESETS: tuple[dict[str, str], ...] = (
    {"id": "pkulaw", "name": "北大法宝 · 法律智能检索", "logo": "/mcp-logos/pkulaw.png"},
    {"id": "qcc", "name": "企查查", "logo": "/mcp-logos/qcc.png"},
    {"id": "huayu", "name": "华宇元典法律数据", "logo": "/mcp-logos/huayu.png"},
    {"id": "ima", "name": "ima 知识库", "logo": "/mcp-logos/ima.svg"},
    {"id": "tencent-docs", "name": "腾讯文档", "logo": "/mcp-logos/tencent-docs.png"},
    {"id": "tencent-meeting", "name": "腾讯会议", "logo": "/mcp-logos/tencent-meeting.png"},
    {"id": "github", "name": "GitHub", "logo": "/mcp-logos/github.png"},
    {"id": "tdx", "name": "通达信", "logo": "/mcp-logos/tdx.png"},
    {"id": "feishu", "name": "飞书", "logo": "/mcp-logos/feishu.svg"},
    {"id": "obsidian", "name": "Obsidian", "logo": "/mcp-logos/obsidian.svg"},
    {"id": "notion", "name": "Notion", "logo": "/mcp-logos/notion.svg"},
    {"id": "wecom", "name": "企业微信", "logo": "/mcp-logos/wecom.svg"},
    {"id": "dingtalk", "name": "钉钉", "logo": "/mcp-logos/dingtalk.svg"},
    {"id": "yuque", "name": "语雀", "logo": "/mcp-logos/yuque.svg"},
    {"id": "wps", "name": "WPS 云文档", "logo": "/mcp-logos/wps.svg"},
)


def permission_mode_item(mode_id: str) -> dict[str, Any]:
    for item in PERMISSION_MODES:
        if item["id"] == mode_id:
            return item
    return PERMISSION_MODES[0]


def llm_ready(settings: Any | None = None) -> bool:
    """模型规划器是否具备运行条件（助手开关 + 主 LLM 开关 + API Key）。"""
    settings = settings or get_settings()
    return bool(
        settings.assistant_llm_enabled and settings.llm_enabled and settings.llm_api_key
    )


def model_catalog(settings: Any | None = None) -> list[dict[str, Any]]:
    """服务端真实可选的模型目录。

    只展示服务端实际支持的选项，不再把 31 个前端装饰性模型伪装成可选。
    """
    settings = settings or get_settings()
    ready = llm_ready(settings)
    models: list[dict[str, Any]] = [
        {
            "id": DEFAULT_MODEL_ID,
            "name": "自动（服务端默认）",
            "provider": "server",
            "available": True,
            "description": (
                "按服务端配置选择：模型规划器开启且已配置时使用配置的模型，"
                "否则使用本地确定性规划器。"
            ),
            "reason": "",
        },
        {
            "id": "local",
            "name": "本地确定性规划器",
            "provider": "local",
            "available": True,
            "description": "不调用外部模型，仅使用服务端只读工具与确定性意图路由。",
            "reason": "",
        },
    ]
    for model_id in selectable_model_ids(settings):
        if model_id in {item["id"] for item in models}:
            continue
        models.append(
            {
                "id": model_id,
                "name": SERVER_MODEL_LABELS.get(model_id, model_id),
                "provider": "llm",
                "available": ready,
                "description": SERVER_MODEL_DESCRIPTIONS.get(
                    model_id, "服务端配置的 OpenAI 兼容模型（tool-calling loop）。"
                ),
                "reason": "" if ready else _llm_unavailable_reason(settings),
            }
        )
    return models


def available_model_ids(settings: Any | None = None) -> set[str]:
    return {item["id"] for item in model_catalog(settings) if item["available"]}


def _merged_mcp_servers(
    settings: Any, tenant_servers: list[Any] | None = None
) -> list[Any]:
    """环境变量全局服务器 + 租户 DB 服务器；同 connector 时租户覆盖全局。"""
    from idca.domains.assistant.mcp import load_mcp_servers

    merged = {server.connector: server for server in load_mcp_servers(settings)}
    for server in tenant_servers or []:
        merged[server.connector] = server
    return list(merged.values())


def mcp_connector_options(
    settings: Any | None = None, tenant_servers: list[Any] | None = None
) -> list[dict[str, Any]]:
    """合并前端预设与服务端已配置的 MCP 服务器。

    未在服务端配置的连接器会显示为 `configured=false` / `available=false`，
    前端据此禁用开关，避免再出现「看起来已开启」的误导。
    """
    settings = settings or get_settings()
    servers = _merged_mcp_servers(settings, tenant_servers)
    by_connector = {server.connector: server for server in servers}
    options: list[dict[str, Any]] = []
    seen: set[str] = set()
    for preset in MCP_CONNECTOR_PRESETS:
        server = by_connector.get(preset["id"])
        seen.add(preset["id"])
        options.append(
            {
                "id": preset["id"],
                "name": preset["name"],
                "logo": preset["logo"],
                "configured": server is not None,
                "available": bool(server is not None and server.enabled),
                "read_only": bool(server.read_only) if server else False,
                "server_id": server.id if server else "",
                "reason": _mcp_reason(server),
            }
        )
    for server in servers:
        if server.connector in seen:
            continue
        options.append(
            {
                "id": server.connector,
                "name": server.name,
                "logo": "",
                "configured": True,
                "available": server.enabled,
                "read_only": server.read_only,
                "server_id": server.id,
                "reason": _mcp_reason(server),
            }
        )
    return options


def _mcp_reason(server: Any | None) -> str:
    if server is None:
        return "服务端未配置此 MCP 连接器"
    if not server.enabled:
        return "服务端已禁用此 MCP 服务器"
    if not server.read_only:
        return "仅支持只读 MCP 服务器（read_only=true）"
    return ""


def available_connector_ids(
    settings: Any | None = None, tenant_servers: list[Any] | None = None
) -> set[str]:
    return {
        item["id"]
        for item in mcp_connector_options(settings, tenant_servers)
        if item["configured"] and item["available"] and item["read_only"]
    }


@dataclass(frozen=True)
class AssistantRunConfig:
    """一次运行实际采用的配置快照（服务端校验后）。"""

    permission_mode: str
    model_id: str
    mcp_connectors: tuple[str, ...]
    engine: str  # local / llm
    model_name: str


def resolve_model_selection(
    model_id: str, settings: Any | None = None
) -> tuple[str, str]:
    """把偏好中的 model_id 解析为 (engine, model_name)。

    不可用的历史选择静默回落到「自动」，不因为管理员关闭模型而让会话失败。
    """
    settings = settings or get_settings()
    ready = llm_ready(settings)
    models = server_model_ids(settings)
    configured = models[0] if models else ""
    selected = (model_id or DEFAULT_MODEL_ID).strip() or DEFAULT_MODEL_ID
    if selected == "local":
        return "local", "idca-local-planner"
    if selected == DEFAULT_MODEL_ID:
        if ready and configured:
            return "llm", configured
        return "local", "idca-local-planner"
    runtime_model = resolve_configured_llm_model_id(selected, settings)
    if runtime_model and ready:
        return "llm", runtime_model
    if ready and configured:
        return "llm", configured
    return "local", "idca-local-planner"


def build_run_config(
    *,
    permission_mode: str,
    model_id: str,
    mcp_connectors: list[str] | tuple[str, ...],
    settings: Any | None = None,
    tenant_servers: list[Any] | None = None,
) -> AssistantRunConfig:
    settings = settings or get_settings()
    mode = permission_mode if permission_mode in PERMISSION_MODE_IDS else DEFAULT_PERMISSION_MODE
    allowed_connectors = available_connector_ids(settings, tenant_servers)
    enabled = tuple(
        connector for connector in mcp_connectors if connector in allowed_connectors
    )
    engine, model_name = resolve_model_selection(model_id, settings)
    return AssistantRunConfig(
        permission_mode=mode,
        model_id=model_id or DEFAULT_MODEL_ID,
        mcp_connectors=enabled,
        engine=engine,
        model_name=model_name,
    )


def validate_preferences_payload(
    *,
    permission_mode: str,
    model_id: str,
    mcp_connectors: list[str],
    tenant_servers: list[Any] | None = None,
    settings: Any | None = None,
    extra_model_ids: set[str] | None = None,
) -> list[str]:
    """返回错误列表；空列表表示通过。仅校验服务端可见的枚举/目录。"""
    errors: list[str] = []
    settings = settings or get_settings()
    if permission_mode not in PERMISSION_MODE_IDS:
        errors.append("未知的权限档位")
    if model_id not in (available_model_ids(settings) | (extra_model_ids or set())):
        errors.append("所选模型当前不可用")
    allowed = available_connector_ids(settings, tenant_servers)
    if len(set(mcp_connectors)) != len(mcp_connectors):
        errors.append("MCP 连接器不能重复")
    if any(connector not in allowed for connector in mcp_connectors):
        errors.append("包含未配置或不可用的 MCP 连接器")
    return errors


async def get_preferences(
    session: AsyncSession, user_id: str
) -> AssistantPreferences | None:
    return await session.scalar(
        select(AssistantPreferences).where(AssistantPreferences.user_id == user_id)
    )


async def save_preferences(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    permission_mode: str,
    model_id: str,
    mcp_connectors: list[str],
) -> AssistantPreferences:
    row = await get_preferences(session, user_id)
    if row is None:
        row = AssistantPreferences(
            tenant_id=tenant_id,
            user_id=user_id,
            permission_mode=permission_mode,
            model_id=model_id,
            mcp_connectors=list(mcp_connectors),
        )
        session.add(row)
    else:
        row.permission_mode = permission_mode
        row.model_id = model_id
        row.mcp_connectors = list(mcp_connectors)
    await session.commit()
    await session.refresh(row)
    return row


def options_payload(
    settings: Any | None = None, tenant_servers: list[Any] | None = None
) -> dict[str, Any]:
    """GET /assistant/options 的响应：服务端目录 + 默认值 + 已实现能力。"""
    from idca.domains.assistant.hooks import describe_hooks
    from idca.domains.assistant.subagents import describe_subagents

    settings = settings or get_settings()
    return {
        "permission_modes": [dict(item) for item in PERMISSION_MODES],
        "models": model_catalog(settings),
        "mcp_connectors": mcp_connector_options(settings, tenant_servers),
        "defaults": {
            "permission_mode": DEFAULT_PERMISSION_MODE,
            "model_id": DEFAULT_MODEL_ID,
            "mcp_connectors": [],
        },
        "context_window_tokens": int(
            getattr(settings, "assistant_context_window_tokens", 1_000_000)
        ),
        "features": {
            "mcp_enabled": bool(settings.assistant_mcp_enabled),
            "hooks": describe_hooks(),
            "subagents": describe_subagents(),
        },
    }
