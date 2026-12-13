"""复核决策历史：追加、批量、跨租户隔离、重跑后保留与读取接口。"""

from conftest import TENANT_A, auth_header, wait_review

from idca.domains.reviews.service import ReviewService
from idca.platform.models import FindingDecision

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


async def test_decision_history_filter(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    finding = review["findings"][0]
    path = f"/api/v1/findings/{finding['id']}/decisions"
    for decision in ("accepted", "rejected", "accepted"):
        response = await client.post(
            path,
            json={"decision": decision, "note": decision},
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 200, response.text

    history_path = f"/api/v1/reviews/{review['id']}/decisions"
    accepted = await client.get(
        f"{history_path}?decision=accepted", headers=auth_header(tokens["reviewer"])
    )
    assert accepted.status_code == 200, accepted.text
    accepted_data = accepted.json()["data"]
    assert accepted_data["total"] == 2
    assert all(item["decision"] == "accepted" for item in accepted_data["items"])

    rejected = await client.get(
        f"{history_path}?decision=rejected", headers=auth_header(tokens["reviewer"])
    )
    rejected_data = rejected.json()["data"]
    assert rejected_data["total"] == 1
    assert [item["decision"] for item in rejected_data["items"]] == ["rejected"]

    # 筛选与分页同条件：total 仍是筛选后的总数
    paged = await client.get(
        f"{history_path}?decision=accepted&limit=1&offset=1",
        headers=auth_header(tokens["reviewer"]),
    )
    paged_data = paged.json()["data"]
    assert paged_data["total"] == 2
    assert len(paged_data["items"]) == 1
    assert paged_data["items"][0]["decision"] == "accepted"

    bad = await client.get(
        f"{history_path}?decision=maybe", headers=auth_header(tokens["reviewer"])
    )
    assert bad.status_code == 422


async def test_decision_history_actor_and_time_filter(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    finding = review["findings"][0]
    path = f"/api/v1/findings/{finding['id']}/decisions"
    for token, decision in (("reviewer", "accepted"), ("admin", "rejected")):
        response = await client.post(
            path,
            json={"decision": decision, "note": decision},
            headers=auth_header(tokens[token]),
        )
        assert response.status_code == 200, response.text

    history_path = f"/api/v1/reviews/{review['id']}/decisions"
    by_reviewer = await client.get(
        f"{history_path}?actor=reviewer@idca.local",
        headers=auth_header(tokens["reviewer"]),
    )
    assert by_reviewer.status_code == 200, by_reviewer.text
    reviewer_data = by_reviewer.json()["data"]
    assert reviewer_data["total"] == 1
    assert reviewer_data["items"][0]["actor_email"] == "reviewer@idca.local"
    assert reviewer_data["items"][0]["decision"] == "accepted"

    by_admin = await client.get(
        f"{history_path}?actor=admin@idca.local",
        headers=auth_header(tokens["reviewer"]),
    )
    admin_data = by_admin.json()["data"]
    assert admin_data["total"] == 1
    assert admin_data["items"][0]["actor_email"] == "admin@idca.local"

    # 时间范围：未来起点无命中；过去起点 + 未来终点命中全部
    none = await client.get(
        f"{history_path}?since=2999-01-01T00:00:00",
        headers=auth_header(tokens["reviewer"]),
    )
    assert none.json()["data"]["total"] == 0
    all_rows = await client.get(
        f"{history_path}?since=2000-01-01T00:00:00&until=2999-01-01T00:00:00",
        headers=auth_header(tokens["reviewer"]),
    )
    assert all_rows.json()["data"]["total"] == 2

    inverted = await client.get(
        f"{history_path}?since=2999-01-01T00:00:00&until=2000-01-01T00:00:00",
        headers=auth_header(tokens["reviewer"]),
    )
    assert inverted.status_code == 422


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

    # 直接重跑：旧风险项与证据被清空重建，历史行保留并重映射到同规则的新风险项
    rebuilt = await ReviewService(session).execute(TENANT_A, review["id"])
    new_finding = next(item for item in rebuilt.findings if item.rule_id == that_rule)
    assert new_finding.id != finding["id"]

    history = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    assert history.status_code == 200, history.text
    items = history.json()["data"]["items"]
    assert [item["rule_id"] for item in items] == [that_rule]
    assert items[0]["finding_id"] == new_finding.id


async def test_restore_decision_applies_and_appends_history(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    finding = review["findings"][0]
    path = f"/api/v1/findings/{finding['id']}/decisions"

    first = await client.post(
        path,
        json={"decision": "accepted", "note": "第一次确认"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert first.status_code == 200, first.text
    second = await client.post(
        path,
        json={"decision": "rejected", "note": "后来驳回"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert second.status_code == 200, second.text

    history = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    items = history.json()["data"]["items"]
    target = next(item for item in items if item["note"] == "第一次确认")

    restored = await client.post(
        f"/api/v1/reviews/{review['id']}/decisions/{target['id']}/restore",
        headers=auth_header(tokens["reviewer"]),
    )
    assert restored.status_code == 200, restored.text
    updated = next(
        item for item in restored.json()["data"]["findings"] if item["id"] == finding["id"]
    )
    assert updated["status"] == "accepted"
    assert updated["decision_note"] == "第一次确认"

    after = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    data = after.json()["data"]
    assert data["total"] == 3
    latest = data["items"][0]
    assert latest["decision"] == "accepted"
    assert latest["restored_from"] == target["id"]
    assert latest["actor_email"] == "reviewer@idca.local"

    audit = await client.get(
        "/api/v1/audit-logs",
        params={"event": "finding_decision_restored", "limit": 20},
        headers=auth_header(tokens["admin"]),
    )
    items = audit.json()["data"]["items"]
    assert any(item["detail"].get("decision_id") == target["id"] for item in items)


async def test_restore_rejects_unknown_or_foreign_decision(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    finding = review["findings"][0]
    decided = await client.post(
        f"/api/v1/findings/{finding['id']}/decisions",
        json={"decision": "accepted", "note": "确认"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert decided.status_code == 200, decided.text

    unknown = await client.post(
        f"/api/v1/reviews/{review['id']}/decisions/not-exist/restore",
        headers=auth_header(tokens["reviewer"]),
    )
    assert unknown.status_code == 404, unknown.text

    foreign = await client.post(
        f"/api/v1/reviews/{review['id']}/decisions/not-exist/restore",
        headers=auth_header(tokens["outsider"]),
    )
    assert foreign.status_code == 404, foreign.text


async def test_restore_after_rerun_uses_remapped_finding(client, tokens, session):
    review = await _completed_review(client, tokens["reviewer"])
    finding = review["findings"][0]
    decided = await client.post(
        f"/api/v1/findings/{finding['id']}/decisions",
        json={"decision": "accepted", "note": "重跑前"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert decided.status_code == 200, decided.text
    history = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    decision_id = history.json()["data"]["items"][0]["id"]

    rebuilt = await ReviewService(session).execute(TENANT_A, review["id"])
    new_finding = next(
        item for item in rebuilt.findings if item.rule_id == finding["rule_id"]
    )

    restored = await client.post(
        f"/api/v1/reviews/{review['id']}/decisions/{decision_id}/restore",
        headers=auth_header(tokens["reviewer"]),
    )
    assert restored.status_code == 200, restored.text
    updated = next(
        item for item in restored.json()["data"]["findings"] if item["id"] == new_finding.id
    )
    assert updated["status"] == "accepted"
    assert updated["decision_note"] == "重跑前"
    # 历史行本身也已重映射到新风险项
    after = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    assert all(
        item["finding_id"] == new_finding.id
        for item in after.json()["data"]["items"]
        if item["rule_id"] == finding["rule_id"]
    )


async def test_restore_rejects_missing_finding(client, tokens, session):
    """历史指向的风险项已不存在且当前审查没有同规则风险项时仍拒绝恢复。"""
    review = await _completed_review(client, tokens["reviewer"])
    session.add(
        FindingDecision(
            tenant_id=TENANT_A,
            review_id=review["id"],
            finding_id="no-such-finding",
            rule_id="99-999",
            rule_name="已消失的规则",
            decision="accepted",
            note="孤立历史",
            actor_id="",
            actor_email="reviewer@idca.local",
        )
    )
    await session.commit()
    history = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    decision_id = next(
        item["id"]
        for item in history.json()["data"]["items"]
        if item["rule_id"] == "99-999"
    )

    restored = await client.post(
        f"/api/v1/reviews/{review['id']}/decisions/{decision_id}/restore",
        headers=auth_header(tokens["reviewer"]),
    )
    assert restored.status_code == 400, restored.text
    assert "重建" in restored.json()["message"]


async def test_restore_decisions_batch_applies_and_appends(client, tokens):
    """批量恢复两条历史：逐条重写、各追加一行恢复记录、重复 id 去重、写汇总审计。"""
    review = await _completed_review(client, tokens["reviewer"])
    findings = review["findings"][:2]
    assert len(findings) == 2
    for index, finding in enumerate(findings, start=1):
        decided = await client.post(
            f"/api/v1/findings/{finding['id']}/decisions",
            json={"decision": "accepted", "note": f"确认{index}"},
            headers=auth_header(tokens["reviewer"]),
        )
        assert decided.status_code == 200, decided.text

    history = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    ids = [item["id"] for item in history.json()["data"]["items"]]
    assert len(ids) == 2

    restored = await client.post(
        f"/api/v1/reviews/{review['id']}/decisions/restore-batch",
        json={"decision_ids": ids + [ids[0]]},  # 重复 id 应去重
        headers=auth_header(tokens["reviewer"]),
    )
    assert restored.status_code == 200, restored.text
    wanted = {finding["id"] for finding in findings}
    for item in restored.json()["data"]["findings"]:
        if item["id"] in wanted:
            assert item["status"] == "accepted"

    after = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    data = after.json()["data"]
    assert data["total"] == 4  # 2 条原始 + 2 条恢复（重复 id 不重复应用）
    restored_rows = [item for item in data["items"] if item["restored_from"]]
    assert len(restored_rows) == 2
    assert {row["restored_from"] for row in restored_rows} == set(ids)
    assert all(row["actor_email"] == "reviewer@idca.local" for row in restored_rows)

    audit = await client.get(
        "/api/v1/audit-logs",
        params={"event": "finding_decisions_restored_batch", "limit": 5},
        headers=auth_header(tokens["admin"]),
    )
    items = audit.json()["data"]["items"]
    assert any(
        item["detail"].get("review_id") == review["id"]
        and item["detail"].get("count") == 2
        for item in items
    )


async def test_restore_batch_rejects_mixed_unknown(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    finding = review["findings"][0]
    decided = await client.post(
        f"/api/v1/findings/{finding['id']}/decisions",
        json={"decision": "accepted", "note": "确认"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert decided.status_code == 200, decided.text
    history = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    valid_id = history.json()["data"]["items"][0]["id"]

    rejected = await client.post(
        f"/api/v1/reviews/{review['id']}/decisions/restore-batch",
        json={"decision_ids": [valid_id, "not-exist"]},
        headers=auth_header(tokens["reviewer"]),
    )
    assert rejected.status_code == 404, rejected.text
    after = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    assert after.json()["data"]["total"] == 1  # 整批拒绝，一条不多

    # 跨租户同样 404，且不落任何更改
    foreign = await client.post(
        f"/api/v1/reviews/{review['id']}/decisions/restore-batch",
        json={"decision_ids": [valid_id]},
        headers=auth_header(tokens["outsider"]),
    )
    assert foreign.status_code == 404, foreign.text


async def test_restore_batch_after_rerun_uses_remapped_finding(client, tokens, session):
    review = await _completed_review(client, tokens["reviewer"])
    finding = review["findings"][0]
    decided = await client.post(
        f"/api/v1/findings/{finding['id']}/decisions",
        json={"decision": "accepted", "note": "重跑前"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert decided.status_code == 200, decided.text
    history = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        headers=auth_header(tokens["reviewer"]),
    )
    decision_id = history.json()["data"]["items"][0]["id"]

    rebuilt = await ReviewService(session).execute(TENANT_A, review["id"])
    new_finding = next(
        item for item in rebuilt.findings if item.rule_id == finding["rule_id"]
    )

    restored = await client.post(
        f"/api/v1/reviews/{review['id']}/decisions/restore-batch",
        json={"decision_ids": [decision_id]},
        headers=auth_header(tokens["reviewer"]),
    )
    assert restored.status_code == 200, restored.text
    data = restored.json()["data"]["findings"]
    updated = next(item for item in data if item["id"] == new_finding.id)
    assert updated["status"] == "accepted"
    assert all(item["status"] == "pending" for item in data if item["id"] != new_finding.id)


async def test_restore_batch_validation(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    path = f"/api/v1/reviews/{review['id']}/decisions/restore-batch"

    empty = await client.post(
        path, json={"decision_ids": []}, headers=auth_header(tokens["reviewer"])
    )
    assert empty.status_code == 422

    too_many = await client.post(
        path,
        json={"decision_ids": [f"id-{index}" for index in range(101)]},
        headers=auth_header(tokens["reviewer"]),
    )
    assert too_many.status_code == 422


async def test_decision_history_pagination(client, tokens):
    review = await _completed_review(client, tokens["reviewer"])
    finding = review["findings"][0]
    path = f"/api/v1/findings/{finding['id']}/decisions"
    for index, decision in enumerate(("accepted", "rejected", "pending"), start=1):
        response = await client.post(
            path,
            json={"decision": decision, "note": f"第 {index} 次"},
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 200, response.text

    first = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        params={"limit": 2, "offset": 0},
        headers=auth_header(tokens["reviewer"]),
    )
    data = first.json()["data"]
    assert data["total"] == 3
    assert len(data["items"]) == 2
    assert [item["note"] for item in data["items"]] == ["第 3 次", "第 2 次"]

    second = await client.get(
        f"/api/v1/reviews/{review['id']}/decisions",
        params={"limit": 2, "offset": 2},
        headers=auth_header(tokens["reviewer"]),
    )
    remaining = second.json()["data"]
    assert remaining["total"] == 3
    assert [item["note"] for item in remaining["items"]] == ["第 1 次"]
