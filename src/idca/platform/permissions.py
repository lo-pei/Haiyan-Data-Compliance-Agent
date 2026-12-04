"""权限与角色预设。权限码格式：资源:动作。"""

PERMISSIONS: frozenset[str] = frozenset(
    {
        "document:read",
        "document:write",
        "review:read",
        "review:write",
        "review:decide",
        "report:read",
        "rules:read",
        "rules:write",
        "law:read",
        "law:write",
        "asset:read",
        "asset:write",
        "workflow:read",
        "workflow:write",
        "audit:read",
        "apikey:manage",
        "settings:read",
        "settings:write",
        "admin:user",
        "admin:tenant",
    }
)

ROLE_PRESETS: dict[str, list[str]] = {
    "platform_admin": sorted(PERMISSIONS),
    "tenant_admin": sorted(PERMISSIONS - {"admin:tenant"}),
    "reviewer": [
        "document:read",
        "document:write",
        "review:read",
        "review:write",
        "review:decide",
        "report:read",
        "rules:read",
        "law:read",
        "settings:read",
        "workflow:read",
        "workflow:write",
    ],
    "steward": ["document:read", "asset:read", "asset:write"],
    "submitter": ["document:read", "document:write", "workflow:write"],
    "auditor": [
        "document:read",
        "review:read",
        "report:read",
        "audit:read",
        "asset:read",
        "workflow:read",
        "rules:read",
        "law:read",
        "settings:read",
    ],
}

ROLE_NAMES: dict[str, str] = {
    "platform_admin": "平台管理员",
    "tenant_admin": "租户管理员",
    "reviewer": "合规专员",
    "steward": "数据治理工程师",
    "submitter": "业务提交人",
    "auditor": "只读审计员",
}
