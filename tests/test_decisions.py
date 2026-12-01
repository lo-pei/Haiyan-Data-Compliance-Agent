from conftest import auth_header, wait_review

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()


async def _create_review(client, token: str) -> dict:
    uploaded = await client.post(
        "/api/v1/documents",
        files={"file": ("decision.txt", POLICY, "text/plain")},
        headers=auth_header(token),
    )
    review = await client.post(
        "/api/v1/reviews",
        json={"document_id": uploaded.json()["data"]["id"]},
        headers=auth_header(token),
    )
    assert review.status_code == 201, review.text
    return await wait_review(client, token, review.json()["data"]["id"])


async def test_accept_finding_updates_summary(client, tokens):
    review = await _create_review(client, tokens["reviewer"])
    finding = review["findings"][0]

    response = await client.post(
        f"/api/v1/findings/{finding['id']}/decisions",
        json={"decision": "accepted", "note": "确认条款缺失"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    decided = response.json()["data"]
    assert decided["status"] == "accepted"
    assert decided["decision_note"] == "确认条款缺失"
    assert decided["decided_by"]

    detail = await client.get(
        f"/api/v1/reviews/{review['id']}", headers=auth_header(tokens["reviewer"])
    )
    assert detail.json()["data"]["accepted_count"] == 1


async def test_reject_finding(client, tokens):
    review = await _create_review(client, tokens["reviewer"])
    finding = review["findings"][0]

    response = await client.post(
        f"/api/v1/findings/{finding['id']}/decisions",
        json={"decision": "rejected", "note": "本场景不适用"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "rejected"


async def test_auditor_cannot_decide(client, tokens):
    review = await _create_review(client, tokens["reviewer"])
    finding = review["findings"][0]

    response = await client.post(
        f"/api/v1/findings/{finding['id']}/decisions",
        json={"decision": "accepted"},
        headers=auth_header(tokens["auditor"]),
    )
    assert response.status_code == 403


async def test_cross_tenant_cannot_decide(client, tokens):
    review = await _create_review(client, tokens["outsider"])
    finding = review["findings"][0]

    response = await client.post(
        f"/api/v1/findings/{finding['id']}/decisions",
        json={"decision": "accepted"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 404
