"""开放接口版本标识、弃用头（RFC 8594）与集成方 OpenAPI 子集（v0.142）。"""

from datetime import UTC, datetime
from email.utils import format_datetime

import idca
from idca.platform.config import get_settings

EXPECTED_SUNSET = format_datetime(datetime(2027, 6, 30, tzinfo=UTC), usegmt=True)


def _collect_refs(node, refs: set[str]) -> None:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str):
            refs.add(ref)
        for value in node.values():
            _collect_refs(value, refs)
    elif isinstance(node, list):
        for item in node:
            _collect_refs(item, refs)


async def test_meta_is_public_and_reports_version(client):
    response = await client.get("/open/v1/meta")
    assert response.status_code == 200, response.text
    assert response.headers["X-API-Version"] == "v1"
    data = response.json()["data"]
    assert data["version"] == "v1"
    assert data["deprecated"] is False
    assert data["sunset_at"] == ""
    assert data["sunset_header"] == ""
    assert data["app_version"] == idca.__version__
    assert data["docs"].endswith("/docs")


async def test_version_header_present_even_when_unauthorized(client):
    response = await client.get(
        "/open/v1/reviews", headers={"X-API-Key": "idca_sk_bogus"}
    )
    assert response.status_code == 401
    assert response.headers["X-API-Version"] == "v1"


async def test_version_header_present_on_unknown_open_path(client):
    response = await client.get("/open/v1/nonexistent")
    assert response.status_code == 404
    assert response.headers["X-API-Version"] == "v1"


async def test_version_header_absent_outside_open_api(client):
    response = await client.get("/api/v1/api-keys")
    assert response.status_code == 401
    assert "X-API-Version" not in response.headers


async def test_deprecation_headers_when_enabled(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "open_api_deprecated", True)
    monkeypatch.setattr(settings, "open_api_sunset_at", "2027-06-30")
    response = await client.get("/open/v1/meta")
    assert response.status_code == 200
    assert response.headers["Deprecation"] == "true"
    assert response.headers["Sunset"] == EXPECTED_SUNSET
    data = response.json()["data"]
    assert data["deprecated"] is True
    assert data["sunset_at"] == "2027-06-30"
    assert data["sunset_header"] == EXPECTED_SUNSET


async def test_deprecation_without_sunset_when_value_invalid(client, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "open_api_deprecated", True)
    monkeypatch.setattr(settings, "open_api_sunset_at", "not-a-date")
    response = await client.get("/open/v1/meta")
    assert response.status_code == 200
    assert response.headers["Deprecation"] == "true"
    assert "Sunset" not in response.headers
    assert response.json()["data"]["sunset_header"] == ""


async def test_openapi_subset_exposes_only_open_paths(client):
    response = await client.get("/open/v1/openapi.json")
    assert response.status_code == 200, response.text
    spec = response.json()
    assert spec["security"] == [{"ApiKeyAuth": []}]
    scheme = spec["components"]["securitySchemes"]["ApiKeyAuth"]
    assert scheme == {
        "type": "apiKey",
        "in": "header",
        "name": "X-API-Key",
        "description": scheme["description"],
    }
    paths = spec["paths"]
    assert set(paths) == {
        "/open/v1/meta",
        "/open/v1/reviews",
        "/open/v1/reviews/{review_id}",
        "/open/v1/stats",
        "/open/v1/archive-deliveries",
    }
    # 子集文档自身不出现在路径里（include_in_schema=False）
    assert "/open/v1/openapi.json" not in paths
    # 公开端点豁免鉴权，业务端点沿用顶层默认要求（Swagger 与代码生成会带 Key）
    assert paths["/open/v1/meta"]["get"]["security"] == []
    assert "security" not in paths["/open/v1/reviews"]["get"]
    # 内部管理面不出现在子集里
    assert not any(path.startswith("/api/v1") for path in paths)
    assert "ApiKeyRead" not in spec["components"]["schemas"]
    assert "ReviewRead" in spec["components"]["schemas"]


async def test_openapi_subset_refs_all_resolve(client):
    spec = (await client.get("/open/v1/openapi.json")).json()
    names = set(spec["components"]["schemas"])
    refs: set[str] = set()
    _collect_refs(spec["paths"], refs)
    for name in names:
        _collect_refs(spec["components"]["schemas"][name], refs)
    assert refs
    for ref in refs:
        assert ref.startswith("#/components/schemas/"), ref
        assert ref.removeprefix("#/components/schemas/") in names, ref


async def test_full_openapi_unchanged_after_subset(client):
    await client.get("/open/v1/openapi.json")
    full = (await client.get("/openapi.json")).json()
    # 完整 schema 仍含内部管理面，且子集的 security 注入没有污染它
    assert "/api/v1/api-keys" in full["paths"]
    assert "security" not in full["paths"]["/open/v1/reviews"]["get"]
    # 子集自身不出现在完整文档的路径里（include_in_schema=False）
    assert "/open/v1/openapi.json" not in full["paths"]