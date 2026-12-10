"""整改附件用量：件数/字节合计、生效上限与配额占比、租户隔离与权限。"""

from conftest import TENANT_A, auth_header
from test_remediation_attachments import _create_task, _upload

from idca.domains.auth.service import AuthService
from idca.platform.config import get_settings

PATH = "/api/v1/remediation/attachments/usage"
LIMITS_PATH = "/api/v1/settings/attachments"


async def _usage(client, token: str) -> dict:
    response = await client.get(PATH, headers=auth_header(token))
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _write_limits(client, token: str, payload: dict) -> None:
    response = await client.put(LIMITS_PATH, json=payload, headers=auth_header(token))
    assert response.status_code == 200, response.text


async def _clear_limits(client, token: str) -> None:
    await _write_limits(client, token, {"quota_mb": None, "limit": None})


async def test_usage_reflects_uploads_and_effective_limits(client, tokens):
    task_id = await _create_task(client, tokens)
    baseline = await _usage(client, tokens["reviewer"])

    first = await _upload(client, tokens, task_id, filename="usage-a.txt")
    assert first.status_code == 201, first.text
    second = await _upload(
        client, tokens, task_id, filename="usage-b.txt", content=b"second file\n"
    )
    assert second.status_code == 201, second.text
    added = first.json()["data"]["size_bytes"] + second.json()["data"]["size_bytes"]

    data = await _usage(client, tokens["reviewer"])
    assert data["attachment_count"] == baseline["attachment_count"] + 2
    assert data["used_bytes"] == baseline["used_bytes"] + added
    # 未配置覆盖时生效值等于全局配置
    settings = get_settings()
    assert data["quota_mb"] == settings.remediation_attachment_quota_mb
    assert data["limit"] == settings.remediation_attachment_limit
    if data["quota_bytes"]:
        assert data["usage_ratio"] == round(
            data["used_bytes"] / data["quota_bytes"], 4
        )
    else:
        assert data["usage_ratio"] is None


async def test_usage_respects_tenant_quota_override(client, tokens):
    try:
        await _write_limits(client, tokens["admin"], {"quota_mb": 1, "limit": 3})
        data = await _usage(client, tokens["reviewer"])
        assert data["quota_mb"] == 1
        assert data["quota_bytes"] == 1024 * 1024
        assert data["limit"] == 3
        assert data["usage_ratio"] == round(data["used_bytes"] / (1024 * 1024), 4)
    finally:
        await _clear_limits(client, tokens["admin"])


async def test_usage_unlimited_quota_has_no_ratio(client, tokens):
    try:
        await _write_limits(client, tokens["admin"], {"quota_mb": 0, "limit": None})
        data = await _usage(client, tokens["reviewer"])
        assert data["quota_mb"] == 0
        assert data["quota_bytes"] is None
        assert data["usage_ratio"] is None
    finally:
        await _clear_limits(client, tokens["admin"])


async def test_usage_is_tenant_scoped(client, tokens):
    """A 租户上传附件不影响 B 租户的用量合计。"""
    task_id = await _create_task(client, tokens)
    outsider_before = await _usage(client, tokens["outsider"])
    uploaded = await _upload(client, tokens, task_id, filename="scoped.txt")
    assert uploaded.status_code == 201, uploaded.text

    outsider_after = await _usage(client, tokens["outsider"])
    assert outsider_after["attachment_count"] == outsider_before["attachment_count"]
    assert outsider_after["used_bytes"] == outsider_before["used_bytes"]
    # 租户覆盖同样互不影响
    try:
        await _write_limits(client, tokens["admin"], {"quota_mb": 2, "limit": None})
        other = await _usage(client, tokens["outsider"])
        assert other["quota_mb"] != 2
    finally:
        await _clear_limits(client, tokens["admin"])


async def test_usage_requires_workflow_read(client, session):
    email = "submitter-usage@idca.local"
    password = "Submitter#12345"
    await AuthService(session).create_user(
        tenant_id=TENANT_A,
        email=email,
        password=password,
        role_codes=("submitter",),
    )
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    token = login.json()["data"]["access_token"]
    response = await client.get(PATH, headers=auth_header(token))
    assert response.status_code == 403