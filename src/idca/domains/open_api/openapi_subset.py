"""面向集成方的 OpenAPI 子集：只暴露 /open/v1 路径与 API Key 安全方案。

完整 schema 含全部内部管理接口与 Cookie 登录方案，直接公开会把管理面暴露
给第三方。子集从 app.openapi() 裁剪：只保留 /open/v1 前缀的路径，按 $ref
递归收集必要的 components.schemas，并注入 ApiKeyAuth 安全方案作为默认要求；
公开端点（版本元信息与子集自身）显式清空 security。
"""

import copy
from typing import Any

OPEN_API_PREFIX = "/open/v1"

# 无需 API Key 的公开端点：顶层默认要求 Key，这两处必须显式豁免
PUBLIC_PATHS = {f"{OPEN_API_PREFIX}/meta", f"{OPEN_API_PREFIX}/openapi.json"}

API_KEY_SCHEME: dict[str, Any] = {
    "type": "apiKey",
    "in": "header",
    "name": "X-API-Key",
    "description": "开放接口 API Key，管理端 /api/v1/api-keys 签发，明文仅返回一次",
}

_SCHEMA_REF_PREFIX = "#/components/schemas/"


def _collect_refs(node: Any, refs: set[str]) -> None:
    """递归收集节点内引用的 schema 名。"""
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith(_SCHEMA_REF_PREFIX):
            refs.add(ref.removeprefix(_SCHEMA_REF_PREFIX))
        for value in node.values():
            _collect_refs(value, refs)
    elif isinstance(node, list):
        for item in node:
            _collect_refs(item, refs)


def build_open_api_subset(full: dict[str, Any]) -> dict[str, Any]:
    """从完整 OpenAPI 文档裁剪出集成方子集（深拷贝，不修改原文档）。"""
    paths = copy.deepcopy(
        {
            path: meta
            for path, meta in full.get("paths", {}).items()
            if path == OPEN_API_PREFIX or path.startswith(OPEN_API_PREFIX + "/")
        }
    )
    for public in PUBLIC_PATHS & set(paths):
        for operation in paths[public].values():
            if isinstance(operation, dict):
                operation["security"] = []

    # 按引用闭包收集 schema：路径里直接引用的，以及它们再嵌套引用的
    refs: set[str] = set()
    _collect_refs(paths, refs)
    all_schemas = full.get("components", {}).get("schemas", {})
    schemas: dict[str, Any] = {}
    pending = list(refs)
    while pending:
        name = pending.pop()
        if name in schemas or name not in all_schemas:
            continue
        schemas[name] = copy.deepcopy(all_schemas[name])
        nested: set[str] = set()
        _collect_refs(all_schemas[name], nested)
        pending.extend(nested - set(schemas))

    info = full.get("info", {})
    return {
        "openapi": full.get("openapi", "3.1.0"),
        "info": {
            "title": f"{info.get('title', 'IDCA')} · 开放接口",
            "version": info.get("version", ""),
            "description": (
                "对外开放只读接口（/open/v1）。业务端点需在请求头携带 X-API-Key；"
                "/open/v1/meta 与 /open/v1/openapi.json 无需鉴权。"
            ),
        },
        "paths": paths,
        "components": {
            "schemas": schemas,
            "securitySchemes": {"ApiKeyAuth": API_KEY_SCHEME},
        },
        "security": [{"ApiKeyAuth": []}],
    }