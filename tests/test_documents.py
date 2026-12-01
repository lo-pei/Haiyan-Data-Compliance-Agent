POLICY = """第一条 处理目的
为向您提供服务，我们将收集并使用您的个人信息。

第二条 收集范围
我们可能收集您的姓名、手机号、设备信息。

第三条 共享与转让
除法律法规规定外，我们不会向第三方共享您的个人信息。
""".encode()


async def test_upload_and_query(client):
    response = await client.post(
        "/api/v1/documents",
        files={"file": ("policy.txt", POLICY, "text/plain")},
    )
    assert response.status_code == 201, response.text

    body = response.json()
    assert body["code"] == 0
    document = body["data"]
    assert document["status"] == "parsed"
    assert document["char_count"] > 0
    assert document["size_bytes"] == len(POLICY)

    detail = await client.get(f"/api/v1/documents/{document['id']}")
    assert detail.status_code == 200
    assert detail.json()["data"]["id"] == document["id"]

    segments = await client.get(f"/api/v1/documents/{document['id']}/segments")
    assert segments.status_code == 200
    assert len(segments.json()["data"]) == 3


async def test_upload_unsupported_format_marks_failed(client):
    response = await client.post(
        "/api/v1/documents",
        files={"file": ("payload.bin", b"\x00\x01", "application/octet-stream")},
    )
    assert response.status_code == 201
    assert response.json()["data"]["status"] == "failed"


async def test_document_not_found(client):
    response = await client.get("/api/v1/documents/does-not-exist")
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == 2001
    assert body["trace_id"]


async def test_tenant_header_applied(client):
    response = await client.post(
        "/api/v1/documents",
        files={"file": ("policy.txt", POLICY, "text/plain")},
        headers={"X-Tenant-Id": "tenant-a"},
    )
    assert response.status_code == 201
    assert response.json()["data"]["tenant_id"] == "tenant-a"
