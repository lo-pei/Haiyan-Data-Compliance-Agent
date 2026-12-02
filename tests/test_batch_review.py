from conftest import auth_header

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()


async def _upload(client, token: str, name: str) -> str:
    response = await client.post(
        "/api/v1/documents",
        files={"file": (name, POLICY, "text/plain")},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    document = response.json()["data"]
    assert document["status"] == "parsed"
    return document["id"]


async def test_batch_create_reviews(client, tokens):
    first = await _upload(client, tokens["reviewer"], "batch-a.txt")
    second = await _upload(client, tokens["reviewer"], "batch-b.txt")

    response = await client.post(
        "/api/v1/reviews/batch",
        json={"document_ids": [first, second, "00000000-0000-0000-0000-0000000000ff"]},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert len(data["created"]) == 2
    assert {item["document_id"] for item in data["created"]} == {first, second}
    assert all(item["status"] == "running" for item in data["created"])
    assert len(data["skipped"]) == 1
    assert data["skipped"][0]["document_id"].endswith("00ff")


async def test_batch_create_skips_duplicate_ids(client, tokens):
    document_id = await _upload(client, tokens["reviewer"], "batch-dup.txt")
    response = await client.post(
        "/api/v1/reviews/batch",
        json={"document_ids": [document_id, document_id]},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["data"]["created"]) == 1


async def test_batch_requires_review_write(client, tokens):
    document_id = await _upload(client, tokens["reviewer"], "batch-perm.txt")
    response = await client.post(
        "/api/v1/reviews/batch",
        json={"document_ids": [document_id]},
        headers=auth_header(tokens["auditor"]),
    )
    assert response.status_code == 403


async def test_review_stats(client, tokens):
    document_id = await _upload(client, tokens["reviewer"], "stats.txt")
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(tokens["reviewer"]),
    )
    assert created.status_code == 201

    response = await client.get(
        "/api/v1/reviews/stats", headers=auth_header(tokens["auditor"])
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["documents"] >= 1
    assert data["total"] >= 1
    assert data["total"] == data["running"] + data["completed"] + data["failed"]


async def test_batch_create_writes_audit(client, tokens):
    document_id = await _upload(client, tokens["reviewer"], "batch-audit.txt")
    created = await client.post(
        "/api/v1/reviews/batch",
        json={"document_ids": [document_id]},
        headers=auth_header(tokens["reviewer"]),
    )
    assert created.status_code == 200, created.text

    response = await client.get(
        "/api/v1/audit-logs",
        headers=auth_header(tokens["admin"]),
        params={"event": "reviews_batch_created", "limit": 50},
    )
    items = response.json()["data"]["items"]
    assert any(item["detail"].get("count", 0) >= 1 for item in items)
