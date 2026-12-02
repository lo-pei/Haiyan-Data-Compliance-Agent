import uuid

from conftest import auth_header, wait_review

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()

DECISIONS_PATH = "/api/v1/reviews/{review_id}/decisions"


async def _completed_review(client, token: str) -> dict:
    uploaded = await client.post(
        "/api/v1/documents",
        files={"file": ("batch.txt", POLICY, "text/plain")},
        headers=auth_header(token),
    )
    assert uploaded.status_code == 201, uploaded.text
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": uploaded.json()["data"]["id"]},
        headers=auth_header(token),
    )
    assert created.status_code == 201, created.text
    return await wait_review(client, token, created.json()["data"]["id"])


async def test_batch_accept_updates_all_selected(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    ids = [item["id"] for item in review["findings"][:2]]
    assert ids

    response = await client.post(
        DECISIONS_PATH.format(review_id=review["id"]),
        json={"finding_ids": ids, "decision": "accepted", "note": "批量确认"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    updated = {item["id"]: item for item in data["findings"]}
    for finding_id in ids:
        assert updated[finding_id]["status"] == "accepted"
        assert updated[finding_id]["decision_note"] == "批量确认"
        assert updated[finding_id]["decided_by"]
    assert data["accepted_count"] == len(ids)


async def test_batch_reject(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    finding = review["findings"][0]

    response = await client.post(
        DECISIONS_PATH.format(review_id=review["id"]),
        json={"finding_ids": [finding["id"]], "decision": "rejected", "note": "不适用"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    updated = response.json()["data"]["findings"][0]
    assert updated["status"] == "rejected"
    assert updated["decision_note"] == "不适用"


async def test_foreign_finding_rejects_whole_batch(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    valid_id = review["findings"][0]["id"]

    response = await client.post(
        DECISIONS_PATH.format(review_id=review["id"]),
        json={
            "finding_ids": [valid_id, str(uuid.uuid4())],
            "decision": "accepted",
            "note": "",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 404

    detail = await client.get(
        f"/api/v1/reviews/{review['id']}", headers=auth_header(tokens["reviewer"])
    )
    statuses = {item["id"]: item["status"] for item in detail.json()["data"]["findings"]}
    assert statuses[valid_id] == "pending"


async def test_empty_batch_rejected(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    response = await client.post(
        DECISIONS_PATH.format(review_id=review["id"]),
        json={"finding_ids": [], "decision": "accepted"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 422


async def test_auditor_cannot_batch_decide(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    response = await client.post(
        DECISIONS_PATH.format(review_id=review["id"]),
        json={"finding_ids": [review["findings"][0]["id"]], "decision": "accepted"},
        headers=auth_header(tokens["auditor"]),
    )
    assert response.status_code == 403


async def test_cross_tenant_review_not_found(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    response = await client.post(
        DECISIONS_PATH.format(review_id=review["id"]),
        json={"finding_ids": [review["findings"][0]["id"]], "decision": "accepted"},
        headers=auth_header(tokens["outsider"]),
    )
    assert response.status_code == 404


async def test_batch_decision_writes_audit(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    finding_id = review["findings"][0]["id"]
    decided = await client.post(
        DECISIONS_PATH.format(review_id=review["id"]),
        json={"finding_ids": [finding_id], "decision": "accepted", "note": ""},
        headers=auth_header(tokens["reviewer"]),
    )
    assert decided.status_code == 200, decided.text

    response = await client.get(
        "/api/v1/audit-logs",
        headers=auth_header(tokens["admin"]),
        params={"event": "findings_decided_batch", "limit": 50},
    )
    assert response.status_code == 200, response.text
    items = response.json()["data"]["items"]
    matched = [item for item in items if item["detail"].get("review_id") == review["id"]]
    assert matched
    assert matched[0]["detail"]["count"] == 1
    assert matched[0]["detail"]["decision"] == "accepted"
    assert matched[0]["detail"]["finding_ids"] == [finding_id]
    assert matched[0]["actor_email"] == "reviewer@idca.local"
