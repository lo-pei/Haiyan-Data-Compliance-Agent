"""复核决策历史：追加、批量、跨租户隔离、重跑后保留与读取接口。"""

from conftest import TENANT_A, auth_header, wait_review

from idca.domains.reviews.service import ReviewService

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()


async def _completed_review(client, token: str) -> dict:
    uploaded = await client.post(
        "/api/v1/documents",
        files={"file": ("decisions.txt", POLICY, "text/plain")},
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


async def test_single_decision_appends_history(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    finding = review["findings"][0]
    path = f"/api/v1/findings/{finding['id']}/decisions"

    first = await client.post(
        path,
        json={"decision": "accepted", "note": "首次确认"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert first.status_code == 200, first.text
    second = await client.post(
        path,
        json={"decision": "rejected", "note": "复核后驳回"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert second.status_code == 200, second.text

    history = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    assert history.status_code == 200, history.text
    data = history.json()["data"]
    assert data["total"] == 2
    assert [item["decision"] for item in data["items"]] == ["rejected", "accepted"]
    assert [item["note"] for item in data["items"]] == ["复核后驳回", "首次确认"]
    latest = data["items"][0]
    assert latest["finding_id"] == finding["id"]
    assert latest["rule_id"] == finding["rule_id"]
    assert latest["rule_name"] == finding["rule_name"]
    assert latest["actor_email"] == "reviewer@idca.local"
    assert latest["actor_id"]
    assert latest["created_at"]


async def test_batch_decision_appends_one_row_per_finding(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    finding_ids = [item["id"] for item in review["findings"][:2]]
    assert len(finding_ids) == 2

    response = await client.post(
        f"/api/v1/reviews/{review['id']}/decisions",
        json={"finding_ids": finding_ids, "decision": "accepted", "note": "批量确认"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text

    history = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    items = history.json()["data"]["items"]
    assert len(items) == 2
    assert {item["finding_id"] for item in items} == set(finding_ids)
    assert all(item["note"] == "批量确认" for item in items)
    assert all(item["decision"] == "accepted" for item in items)


async def test_decisions_are_tenant_scoped(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])

    response = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["outsider"]),
    )
    assert response.status_code == 404, response.text

    finding_id = review["findings"][0]["id"]
    denied = await client.post(
        f"/api/v1/findings/{finding_id}/decisions",
        json={"decision": "accepted", "note": "越权"},
        headers=auth_header(tokens["outsider"]),
    )
    assert denied.status_code == 404, denied.text


async def test_unknown_review_returns_404(client, tokens):
    response = await client.get(
        "/api/v1/reviews/not-exist/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 404, response.text


async def test_history_survives_finding_rebuild(client, tokens, session):
    """重跑审查会重建风险项：历史按 review 维度保留，rule_id 快照仍可读。"""
    review = await _completed_review(client, tokens["reviewer"])
    finding = review["findings"][0]
    that_rule = finding["rule_id"]
    decided = await client.post(
        f"/api/v1/findings/{finding['id']}/decisions",
        json={"decision": "accepted", "note": "重跑前确认"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert decided.status_code == 200, decided.text

    # 直接重跑：旧风险项与证据被清空重建，历史行不随 finding 删除
    await ReviewService(session).execute(TENANT_A, review["id"])

    history = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    assert history.status_code == 200, history.text
    items = history.json()["data"]["items"]
    assert [item["rule_id"] for item in items] == [that_rule]
    assert items[0]["finding_id"] == finding["id"]
