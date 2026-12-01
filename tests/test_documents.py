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
