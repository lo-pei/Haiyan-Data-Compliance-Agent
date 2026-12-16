import hashlib
import types

from conftest import TENANT_A, auth_header

from idca.platform.audit import list_audit_logs

TASK_PATH = "/api/v1/remediation/tasks"


def _payload(**overrides) -> dict:
    base = {
        "title": "补充第三方共享的单独同意",
        "source": "review",
        "severity": "high",
        "owner_email": "owner@idca.local",
    }
    base.update(overrides)
    return base


async def _create_task(client, tokens) -> str:
    response = await client.post(
        TASK_PATH, json=_payload(), headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def _upload(
    client,
    tokens,
    task_id: str,
    filename: str = "evidence.txt",
    content: bytes = b"remediation evidence\n",
    content_type: str = "text/plain",
    token: str = "reviewer",
):
    return await client.post(
        f"{TASK_PATH}/{task_id}/attachments",
        files={"file": (filename, content, content_type)},
        headers=auth_header(tokens[token]),
    )


async def test_upload_list_download_delete(client, tokens, session):
    task_id = await _create_task(client, tokens)
    content = "整改截图说明\n".encode()
    uploaded = await _upload(client, tokens, task_id, content=content)
    assert uploaded.status_code == 201, uploaded.text
    attachment = uploaded.json()["data"]
    assert attachment["filename"] == "evidence.txt"
    assert attachment["size_bytes"] == len(content)
    assert attachment["sha256"] == hashlib.sha256(content).hexdigest()
    assert attachment["uploaded_by"] == "reviewer@idca.local"

    listing = await client.get(
        f"{TASK_PATH}/{task_id}/attachments", headers=auth_header(tokens["reviewer"])
    )
    assert listing.status_code == 200
    assert [row["id"] for row in listing.json()["data"]] == [attachment["id"]]

    detail = await client.get(
        f"{TASK_PATH}/{task_id}", headers=auth_header(tokens["reviewer"])
    )
    assert detail.json()["data"]["attachments"][0]["id"] == attachment["id"]

    download = await client.get(
        f"{TASK_PATH}/{task_id}/attachments/{attachment['id']}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert download.status_code == 200
    assert download.content == content
    assert "evidence.txt" in download.headers.get("content-disposition", "")

    rows, total = await list_audit_logs(
        session, TENANT_A, event="remediation_attachment_uploaded", limit=5
    )
    assert total >= 1
    assert rows[0].detail["filename"] == "evidence.txt"

    deleted = await client.delete(
        f"{TASK_PATH}/{task_id}/attachments/{attachment['id']}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert deleted.status_code == 200
    assert deleted.json()["data"] == {
        "deleted": True,
        "attachment_id": attachment["id"],
    }

    empty = await client.get(
        f"{TASK_PATH}/{task_id}/attachments", headers=auth_header(tokens["reviewer"])
    )
    assert empty.json()["data"] == []

    _, delete_total = await list_audit_logs(
        session, TENANT_A, event="remediation_attachment_deleted", limit=5
    )
    assert delete_total >= 1

    missing = await client.get(
        f"{TASK_PATH}/{task_id}/attachments/{attachment['id']}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert missing.status_code == 404


async def test_rejects_unsupported_extension(client, tokens):
    task_id = await _create_task(client, tokens)
    response = await _upload(
        client,
        tokens,
        task_id,
        filename="payload.exe",
        content=b"MZ",
        content_type="application/octet-stream",
    )
    assert response.status_code == 422
    assert "不支持的附件格式" in response.json()["message"]


async def test_rejects_oversized_attachment(client, tokens, monkeypatch):
    task_id = await _create_task(client, tokens)
    monkeypatch.setattr(
        "idca.api.routers.remediation.get_settings",
        lambda: types.SimpleNamespace(max_upload_mb=0),
    )
    response = await _upload(client, tokens, task_id, content=b"x")
    assert response.status_code == 413
    assert response.json()["code"] == 2003


async def test_enforces_tenant_attachment_quota(client, tokens, monkeypatch):
    task_id = await _create_task(client, tokens)
    monkeypatch.setattr(
        "idca.domains.compliance.remediation.get_settings",
        lambda: types.SimpleNamespace(
            remediation_attachment_quota_mb=1, remediation_attachment_limit=0
        ),
    )
    chunk = b"x" * (700 * 1024)
    first = await _upload(client, tokens, task_id, content=chunk)
    assert first.status_code == 201, first.text

    second = await _upload(client, tokens, task_id, content=chunk)
    assert second.status_code == 422
    assert "租户附件配额不足" in second.json()["message"]

    listing = await client.get(
        f"{TASK_PATH}/{task_id}/attachments", headers=auth_header(tokens["reviewer"])
    )
    assert len(listing.json()["data"]) == 1


async def test_enforces_task_attachment_limit(client, tokens, monkeypatch):
    task_id = await _create_task(client, tokens)
    monkeypatch.setattr(
        "idca.domains.compliance.remediation.get_settings",
        lambda: types.SimpleNamespace(
            remediation_attachment_quota_mb=0, remediation_attachment_limit=2
        ),
    )
    for index in range(2):
        uploaded = await _upload(client, tokens, task_id, filename=f"evidence-{index}.txt")
        assert uploaded.status_code == 201, uploaded.text

    third = await _upload(client, tokens, task_id, filename="evidence-2.txt")
    assert third.status_code == 422
    assert "单个任务附件已达上限 2 个" in third.json()["message"]

    listing = await client.get(
        f"{TASK_PATH}/{task_id}/attachments", headers=auth_header(tokens["reviewer"])
    )
    assert len(listing.json()["data"]) == 2


async def test_attachment_is_tenant_scoped(client, tokens):
    task_id = await _create_task(client, tokens)
    uploaded = await _upload(client, tokens, task_id)
    attachment_id = uploaded.json()["data"]["id"]

    upload_forbidden = await _upload(client, tokens, task_id, token="outsider")
    assert upload_forbidden.status_code == 404

    listing = await client.get(
        f"{TASK_PATH}/{task_id}/attachments", headers=auth_header(tokens["outsider"])
    )
    assert listing.status_code == 404

    download = await client.get(
        f"{TASK_PATH}/{task_id}/attachments/{attachment_id}",
        headers=auth_header(tokens["outsider"]),
    )
    assert download.status_code == 404


async def test_auditor_can_read_but_not_write_attachments(client, tokens):
    task_id = await _create_task(client, tokens)
    uploaded = await _upload(client, tokens, task_id)
    attachment_id = uploaded.json()["data"]["id"]

    listing = await client.get(
        f"{TASK_PATH}/{task_id}/attachments", headers=auth_header(tokens["auditor"])
    )
    assert listing.status_code == 200
    assert len(listing.json()["data"]) == 1

    forbidden_upload = await _upload(client, tokens, task_id, token="auditor")
    assert forbidden_upload.status_code == 403

    forbidden_delete = await client.delete(
        f"{TASK_PATH}/{task_id}/attachments/{attachment_id}",
        headers=auth_header(tokens["auditor"]),
    )
    assert forbidden_delete.status_code == 403


async def test_attachment_inline_preview_whitelist(client, tokens):
    """内联预览：白名单类型服务端定媒体类型并带 nosniff，白名单外 422。"""
    task_id = await _create_task(client, tokens)

    text = await _upload(client, tokens, task_id, filename="preview.txt")
    assert text.status_code == 201, text.text
    text_id = text.json()["data"]["id"]
    inline = await client.get(
        f"{TASK_PATH}/{task_id}/attachments/{text_id}",
        params={"inline": "1"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert inline.status_code == 200, inline.text
    assert inline.headers["content-type"].startswith("text/plain")
    assert "inline" in inline.headers["content-disposition"]
    assert inline.headers["x-content-type-options"] == "nosniff"

    image = await _upload(
        client,
        tokens,
        task_id,
        filename="shot.png",
        content=b"\x89PNG\r\n\x1a\nfake",
        content_type="text/html",
    )
    assert image.status_code == 201, image.text
    image_id = image.json()["data"]["id"]
    shown = await client.get(
        f"{TASK_PATH}/{task_id}/attachments/{image_id}",
        params={"inline": "1"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert shown.status_code == 200
    # 服务端按扩展名定类型，不信上传时声明的 text/html
    assert shown.headers["content-type"].startswith("image/png")

    archive = await _upload(
        client,
        tokens,
        task_id,
        filename="pack.zip",
        content=b"PK\x03\x04fake",
        content_type="application/zip",
    )
    assert archive.status_code == 201, archive.text
    archive_id = archive.json()["data"]["id"]
    rejected = await client.get(
        f"{TASK_PATH}/{task_id}/attachments/{archive_id}",
        params={"inline": "1"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert rejected.status_code == 422
    assert "不支持在线预览" in rejected.json()["message"]

    # 不带 inline 的下载语义不变（attachment）
    plain = await client.get(
        f"{TASK_PATH}/{task_id}/attachments/{text_id}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert plain.status_code == 200
    assert "attachment" in plain.headers["content-disposition"]
