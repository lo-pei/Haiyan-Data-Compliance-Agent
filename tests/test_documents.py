import pytest
from conftest import auth_header

POLICY = """第一条 处理目的
为向您提供服务，我们将收集并使用您的个人信息。

第二条 收集范围
我们可能收集您的姓名、手机号、设备信息。

第三条 共享与转让
除法律法规规定外，我们不会向第三方共享您的个人信息。
""".encode()


async def test_upload_and_query(client, tokens):
    headers = auth_header(tokens["reviewer"])
    response = await client.post(
        "/api/v1/documents",
        files={"file": ("policy.txt", POLICY, "text/plain")},
        headers=headers,
    )
    assert response.status_code == 201, response.text

    body = response.json()
    assert body["code"] == 0
    document = body["data"]
    assert document["status"] == "parsed"
    assert document["char_count"] > 0
    assert document["size_bytes"] == len(POLICY)

    detail = await client.get(f"/api/v1/documents/{document['id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["data"]["id"] == document["id"]

    segments = await client.get(f"/api/v1/documents/{document['id']}/segments", headers=headers)
    assert segments.status_code == 200
    assert len(segments.json()["data"]) == 3


async def test_create_from_text_document(session):
    from idca.domains.documents.service import DocumentService
    from idca.platform.errors import AppError

    service = DocumentService(session)
    document = await service.create_from_text(
        "00000000-0000-0000-0000-000000000001",
        "示例产品-隐私政策.md",
        "一、总则\n\n本公司非常重视个人信息保护。\n\n二、共享\n\n我们可能与合作伙伴共享您的个人信息。",
        "full",
    )
    assert document.status == "parsed"
    assert document.char_count > 0
    assert document.segments and document.segments[0].char_start == 0

    with pytest.raises(AppError):
        await service.create_from_text(
            "00000000-0000-0000-0000-000000000001", "空.md", "   "
        )


async def test_list_documents_pagination_and_keyword(client, tokens):
    headers = auth_header(tokens["reviewer"])
    for name in ("pgtest-alpha.txt", "pgtest-beta.txt", "pgtest-gamma.txt"):
        uploaded = await client.post(
            "/api/v1/documents",
            files={"file": (name, POLICY, "text/plain")},
            headers=headers,
        )
        assert uploaded.status_code == 201

    first = await client.get(
        "/api/v1/documents",
        params={"keyword": "pgtest", "limit": 2, "offset": 0},
        headers=headers,
    )
    assert first.status_code == 200
    assert len(first.json()["data"]) == 2
    second = await client.get(
        "/api/v1/documents",
        params={"keyword": "pgtest", "limit": 2, "offset": 2},
        headers=headers,
    )
    assert len(second.json()["data"]) == 1
    names = {item["filename"] for item in first.json()["data"]} | {
        second.json()["data"][0]["filename"]
    }
    assert names == {"pgtest-alpha.txt", "pgtest-beta.txt", "pgtest-gamma.txt"}

    filtered = await client.get(
        "/api/v1/documents", params={"keyword": "pgtest-beta"}, headers=headers
    )
    assert [item["filename"] for item in filtered.json()["data"]] == ["pgtest-beta.txt"]

    empty = await client.get(
        "/api/v1/documents", params={"keyword": "不存在的关键字"}, headers=headers
    )
    assert empty.json()["data"] == []


async def test_upload_requires_auth(client):
    response = await client.post(
        "/api/v1/documents",
        files={"file": ("policy.txt", POLICY, "text/plain")},
    )
    assert response.status_code == 401


async def test_upload_unsupported_format_marks_failed(client, tokens):
    response = await client.post(
        "/api/v1/documents",
        files={"file": ("payload.bin", b"\x00\x01", "application/octet-stream")},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 201
    assert response.json()["data"]["status"] == "failed"


async def test_document_not_found(client, tokens):
    response = await client.get(
        "/api/v1/documents/does-not-exist", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == 2001
    assert body["trace_id"]


async def test_cross_tenant_document_is_invisible(client, tokens):
    created = await client.post(
        "/api/v1/documents",
        files={"file": ("b.txt", POLICY, "text/plain")},
        headers=auth_header(tokens["outsider"]),
    )
    assert created.status_code == 201
    document_id = created.json()["data"]["id"]

    leaked = await client.get(
        f"/api/v1/documents/{document_id}", headers=auth_header(tokens["reviewer"])
    )
    assert leaked.status_code == 404


async def test_list_documents_is_tenant_scoped(client, tokens):
    await client.post(
        "/api/v1/documents",
        files={"file": ("mine.txt", POLICY, "text/plain")},
        headers=auth_header(tokens["reviewer"]),
    )
    await client.post(
        "/api/v1/documents",
        files={"file": ("theirs.txt", POLICY, "text/plain")},
        headers=auth_header(tokens["outsider"]),
    )

    response = await client.get("/api/v1/documents", headers=auth_header(tokens["reviewer"]))
    assert response.status_code == 200
    documents = response.json()["data"]
    assert documents
    assert all(document["tenant_id"] == documents[0]["tenant_id"] for document in documents)
    assert all(document["filename"] != "theirs.txt" for document in documents)
