"""开放接口（/open/v1）与 API Key 管理。"""

from datetime import UTC, datetime, timedelta

import pytest
from conftest import TENANT_A, TENANT_B, auth_header, wait_review
from sqlalchemy import select

from idca.platform.errors import AppError
from idca.platform.models import ApiKey

BAD_POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()


def _parse_dt(value: str) -> datetime:
    """SQLite 读回的时间不带时区，按 UTC 解释后比较（与库内约定一致）。"""
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


async def _create_key(client, token: str, **payload) -> dict:
    response = await client.post(
        "/api/v1/api-keys", json=payload, headers=auth_header(token)
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _upload_and_review(client, token: str) -> str:
    upload = await client.post(
        "/api/v1/documents",
        files={"file": ("bad_policy.txt", BAD_POLICY, "text/plain")},
        headers=auth_header(token),
    )
    assert upload.status_code == 201, upload.text
    review = await client.post(
        "/api/v1/reviews",
        json={"document_id": upload.json()["data"]["id"]},
        headers=auth_header(token),
    )
    assert review.status_code == 201, review.text
    review_id = review.json()["data"]["id"]
    await wait_review(client, token, review_id)
    return review_id


async def test_api_key_management_requires_permission(client, tokens):
    response = await client.post(
        "/api/v1/api-keys", json={"name": "OA"}, headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 403

    listed = await client.get("/api/v1/api-keys", headers=auth_header(tokens["auditor"]))
    assert listed.status_code == 403


async def test_api_key_create_list_and_revoke(client, tokens):
    created = await _create_key(client, tokens["admin"], name="OA 集成")
    assert created["key"].startswith("idca_sk_")
    assert created["key_prefix"] == created["key"][:16]
    assert created["permissions"] == ["report:read", "review:read"]
    assert created["revoked_at"] is None

    listed = await client.get("/api/v1/api-keys", headers=auth_header(tokens["admin"]))
    assert listed.status_code == 200
    row = next(item for item in listed.json()["data"] if item["id"] == created["id"])
    # 管理列表不得泄露明文与哈希
    assert "key" not in row and "key_hash" not in row

    revoked = await client.post(
        f"/api/v1/api-keys/{created['id']}/revoke", headers=auth_header(tokens["admin"])
    )
    assert revoked.status_code == 200
    assert revoked.json()["data"]["revoked_at"]

    # 重复吊销幂等，不改变首次吊销时间
    again = await client.post(
        f"/api/v1/api-keys/{created['id']}/revoke", headers=auth_header(tokens["admin"])
    )
    assert again.status_code == 200
    assert _parse_dt(again.json()["data"]["revoked_at"]) == _parse_dt(
        revoked.json()["data"]["revoked_at"]
    )

    missing = await client.post(
        "/api/v1/api-keys/not-exist/revoke", headers=auth_header(tokens["admin"])
    )
    assert missing.status_code == 404


async def test_api_key_create_rejects_non_readonly_scope(client, tokens):
    response = await client.post(
        "/api/v1/api-keys",
        json={"name": "越权", "permissions": ["review:write"]},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 400
    assert "不支持" in response.json()["message"]

    empty = await client.post(
        "/api/v1/api-keys",
        json={"name": "空范围", "permissions": []},
        headers=auth_header(tokens["admin"]),
    )
    assert empty.status_code == 400


async def test_open_api_read_only_flow(client, tokens):
    key = (await _create_key(client, tokens["admin"], name="GRC 集成"))["key"]
    review_id = await _upload_and_review(client, tokens["reviewer"])
    headers = {"X-API-Key": key}

    listed = await client.get("/open/v1/reviews", headers=headers)
    assert listed.status_code == 200, listed.text
    page = listed.json()["data"]
    assert any(item["id"] == review_id for item in page["items"])

    detail = await client.get(f"/open/v1/reviews/{review_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["findings"], "开放接口详情必须带风险项"

    stats = await client.get("/open/v1/stats", headers=headers)
    assert stats.status_code == 200
    assert stats.json()["data"]["completed"] >= 1

    deliveries = await client.get("/open/v1/archive-deliveries", headers=headers)
    assert deliveries.status_code == 200
    assert "items" in deliveries.json()["data"]

    # 只读承诺：开放前缀下没有写接口
    created = await client.post("/open/v1/reviews", headers=headers, json={})
    assert created.status_code in {404, 405}

    # 使用后 last_used_at 回填
    listed_keys = await client.get(
        "/api/v1/api-keys", headers=auth_header(tokens["admin"])
    )
    row = next(
        item
        for item in listed_keys.json()["data"]
        if item["key_prefix"] == key[:16]
    )
    assert row["last_used_at"] is not None


async def test_open_api_rejects_missing_and_invalid_keys(client):
    missing = await client.get("/open/v1/reviews")
    assert missing.status_code == 401

    bogus = await client.get("/open/v1/reviews", headers={"X-API-Key": "idca_sk_bogus"})
    assert bogus.status_code == 401

    malformed = await client.get("/open/v1/reviews", headers={"X-API-Key": "not-a-key"})
    assert malformed.status_code == 401


async def test_open_api_rejects_revoked_and_expired_keys(client, tokens, session):
    from idca.domains.open_api.service import ApiKeyService

    created = await _create_key(client, tokens["admin"], name="临时集成")
    await client.post(
        f"/api/v1/api-keys/{created['id']}/revoke", headers=auth_header(tokens["admin"])
    )
    revoked = await client.get(
        "/open/v1/reviews", headers={"X-API-Key": created["key"]}
    )
    assert revoked.status_code == 401

    _, raw = await ApiKeyService(session).create(
        tenant_id=TENANT_A,
        name="已过期",
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    expired = await client.get("/open/v1/reviews", headers={"X-API-Key": raw})
    assert expired.status_code == 401


async def test_open_api_scoped_to_key_tenant(client, tokens, session):
    from idca.domains.open_api.service import ApiKeyService

    review_id = await _upload_and_review(client, tokens["reviewer"])  # 租户 A
    _, raw_b = await ApiKeyService(session).create(tenant_id=TENANT_B, name="B 租户")
    headers = {"X-API-Key": raw_b}

    detail = await client.get(f"/open/v1/reviews/{review_id}", headers=headers)
    assert detail.status_code == 404

    # 测试库跨用例共享，租户 B 可能已有历史审查；断言 A 租户这条不可见
    listed = await client.get("/open/v1/reviews?limit=100", headers=headers)
    assert listed.status_code == 200
    assert review_id not in {item["id"] for item in listed.json()["data"]["items"]}

    # 从未写入过数据的租户：列表必须为空
    _, raw_empty = await ApiKeyService(session).create(
        tenant_id="00000000-0000-0000-0000-0000000000ee", name="无数据租户"
    )
    empty = await client.get("/open/v1/reviews", headers={"X-API-Key": raw_empty})
    assert empty.status_code == 200
    assert empty.json()["data"]["total"] == 0


async def test_open_api_scope_enforced(client, session):
    from idca.domains.open_api.service import ApiKeyService

    _, raw = await ApiKeyService(session).create(
        tenant_id=TENANT_A, name="仅查询", permissions=["review:read"]
    )
    headers = {"X-API-Key": raw}
    assert (await client.get("/open/v1/reviews", headers=headers)).status_code == 200

    denied = await client.get("/open/v1/archive-deliveries", headers=headers)
    assert denied.status_code == 403


async def test_open_api_accepts_bearer_key(client, tokens):
    created = await _create_key(client, tokens["admin"], name="Bearer 集成")
    response = await client.get(
        "/open/v1/stats", headers={"Authorization": f"Bearer {created['key']}"}
    )
    assert response.status_code == 200


async def test_api_key_hash_stored_not_plaintext(client, tokens, session):
    created = await _create_key(client, tokens["admin"], name="哈希校验")
    row = await session.scalar(
        select(ApiKey).where(ApiKey.id == created["id"])
    )
    assert row is not None
    assert row.key_hash != created["key"]
    assert len(row.key_hash) == 64
    assert created["key"] not in (row.key_hash, row.key_prefix)


async def test_api_key_active_limit_enforced(session):
    from idca.domains.open_api.service import MAX_ACTIVE_KEYS, ApiKeyService

    tenant_id = "00000000-0000-0000-0000-0000000000ff"
    service = ApiKeyService(session)
    for index in range(MAX_ACTIVE_KEYS):
        await service.create(tenant_id=tenant_id, name=f"k{index}")
    with pytest.raises(AppError):
        await service.create(tenant_id=tenant_id, name="超限")