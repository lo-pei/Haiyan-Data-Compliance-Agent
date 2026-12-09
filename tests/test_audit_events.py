from conftest import auth_header, wait_review

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()


async def _audit_items(client, token: str, event: str) -> list[dict]:
    response = await client.get(
        "/api/v1/audit-logs",
        headers=auth_header(token),
        params={"event": event, "limit": 100},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["items"]


async def _upload(client, token: str) -> dict:
    response = await client.post(
        "/api/v1/documents",
        files={"file": ("audit-events.txt", POLICY, "text/plain")},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def test_document_upload_writes_audit(client, tokens):
    document = await _upload(client, tokens["reviewer"])

    items = await _audit_items(client, tokens["admin"], "document_uploaded")
    matched = [item for item in items if item["detail"].get("document_id") == document["id"]]
    assert matched, "上传未写入审计流水"
    assert matched[0]["actor_email"] == "reviewer@idca.local"
    assert matched[0]["detail"]["filename"] == "audit-events.txt"
    assert matched[0]["detail"]["status"] == document["status"]


async def test_review_creation_writes_audit(client, tokens):
    document = await _upload(client, tokens["reviewer"])
    review = await client.post(
        "/api/v1/reviews",
        json={"document_id": document["id"]},
        headers=auth_header(tokens["reviewer"]),
    )
    assert review.status_code == 201, review.text
    review_id = review.json()["data"]["id"]

    items = await _audit_items(client, tokens["admin"], "review_created")
    matched = [item for item in items if item["detail"].get("review_id") == review_id]
    assert matched, "审查创建未写入审计流水"
    assert matched[0]["detail"]["document_id"] == document["id"]
    assert matched[0]["detail"]["document_filename"] == "audit-events.txt"
    await wait_review(client, tokens["reviewer"], review_id)


async def test_document_content_and_review_view_write_audit(client, tokens):
    document = await _upload(client, tokens["reviewer"])
    headers = auth_header(tokens["reviewer"])

    segments = await client.get(
        f"/api/v1/documents/{document['id']}/segments", headers=headers
    )
    assert segments.status_code == 200
    content_items = await _audit_items(
        client, tokens["admin"], "document_content_viewed"
    )
    matched = [
        item for item in content_items if item["detail"].get("document_id") == document["id"]
    ]
    assert matched, "正文读取未写入审计流水"
    assert matched[0]["detail"]["segments"] == len(segments.json()["data"])

    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": document["id"]},
        headers=headers,
    )
    review = await wait_review(client, tokens["reviewer"], created.json()["data"]["id"])
    detail = await client.get(f"/api/v1/reviews/{review['id']}", headers=headers)
    assert detail.status_code == 200

    view_items = await _audit_items(client, tokens["admin"], "review_viewed")
    matched = [
        item for item in view_items if item["detail"].get("review_id") == review["id"]
    ]
    assert matched, "审查详情读取未写入审计流水"
    assert matched[0]["detail"]["status"] == "completed"


async def test_finding_decision_writes_audit(client, tokens):
    document = await _upload(client, tokens["reviewer"])
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": document["id"]},
        headers=auth_header(tokens["reviewer"]),
    )
    review = await wait_review(client, tokens["reviewer"], created.json()["data"]["id"])
    finding = review["findings"][0]

    decided = await client.post(
        f"/api/v1/findings/{finding['id']}/decisions",
        json={"decision": "accepted", "note": "确认条款缺失"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert decided.status_code == 200, decided.text

    items = await _audit_items(client, tokens["admin"], "finding_decided")
    matched = [item for item in items if item["detail"].get("finding_id") == finding["id"]]
    assert matched, "复核决策未写入审计流水"
    assert matched[0]["detail"]["decision"] == "accepted"
    assert matched[0]["detail"]["review_id"] == review["id"]
    assert matched[0]["detail"]["rule_id"] == finding["rule_id"]
