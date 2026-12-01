from conftest import auth_header

from idca.rules.engine import SEVERITY_ORDER

BAD_POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()

COMPLETE_POLICY = """一、我们如何收集与使用信息
我们收集您的姓名与手机号，用于账号注册与订单配送。

二、您的权利
您可以查阅、复制、更正或删除您的个人信息。

三、信息安全
我们采用加密传输与访问控制措施保障安全，并在发生泄露时启动应急处理。

四、保存期限
我们仅在必要期限内保存您的信息，到期后删除。
""".encode()


async def _upload(client, token: str) -> str:
    response = await client.post(
        "/api/v1/documents",
        files={"file": ("bad_policy.txt", BAD_POLICY, "text/plain")},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def test_declared_scope_overrides_auto_detection(client, tokens):
    fragment = await client.post(
        "/api/v1/documents",
        files={"file": ("fragment.txt", BAD_POLICY, "text/plain")},
        data={"scope": "full"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert fragment.status_code == 201, fragment.text
    assert fragment.json()["data"]["declared_scope"] == "full"

    review = await client.post(
        "/api/v1/reviews",
        json={"document_id": fragment.json()["data"]["id"]},
        headers=auth_header(tokens["reviewer"]),
    )
    profile = review.json()["data"]["document_profile"]
    assert profile["declared_scope"] == "full"
    assert profile["scope"] == "full"
    assert "rights" not in profile["sections"]


async def test_declared_fragment_on_complete_policy(client, tokens):
    complete = await client.post(
        "/api/v1/documents",
        files={"file": ("complete.txt", COMPLETE_POLICY, "text/plain")},
        data={"scope": "fragment"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert complete.status_code == 201, complete.text

    review = await client.post(
        "/api/v1/reviews",
        json={"document_id": complete.json()["data"]["id"]},
        headers=auth_header(tokens["reviewer"]),
    )
    profile = review.json()["data"]["document_profile"]
    assert profile["declared_scope"] == "fragment"
    assert profile["scope"] == "fragment"
    assert {"notice", "rights", "security", "retention"} <= set(profile["sections"])


async def test_invalid_declared_scope_rejected(client, tokens):
    response = await client.post(
        "/api/v1/documents",
        files={"file": ("bad.txt", BAD_POLICY, "text/plain")},
        data={"scope": "unknown"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 400
    assert "文档类型无效" in response.json()["message"]


async def test_review_produces_findings_with_evidence(client, tokens):
    document_id = await _upload(client, tokens["reviewer"])
    response = await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 201, response.text

    review = response.json()["data"]
    assert review["status"] == "completed"
    assert review["semantic_status"] == "disabled"
    assert review["rule_set_version"]
    assert "sharing" in review["document_profile"]["traits"]
    assert review["findings_count"] >= 3

    rule_ids = {finding["rule_id"] for finding in review["findings"]}
    assert {"CN-PIPL-17-001", "CN-PIPL-23-001", "CN-PIPL-44-001"} <= rule_ids

    severities = [SEVERITY_ORDER[finding["severity"]] for finding in review["findings"]]
    assert severities == sorted(severities)

    first = review["findings"][0]
    assert first["law"] and first["article"] and first["suggestion"]
    assert first["evidences"], "风险项必须携带证据"
    evidence = first["evidences"][0]
    assert evidence["quote"]
    assert evidence["char_start"] < evidence["char_end"]

    # 片段文档缺「个人权利」等章节，缺失类结论必须标记为覆盖缺口
    assert review["gap_count"] >= 1
    assert review["gap_count"] == sum(1 for item in review["findings"] if item["is_gap"])


async def test_review_list_findings(client, tokens):
    document_id = await _upload(client, tokens["reviewer"])
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(tokens["reviewer"]),
    )
    review_id = created.json()["data"]["id"]

    response = await client.get(
        f"/api/v1/reviews/{review_id}/findings", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200
    assert len(response.json()["data"]) == created.json()["data"]["findings_count"]


async def test_auditor_cannot_create_review(client, tokens):
    document_id = await _upload(client, tokens["reviewer"])
    response = await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(tokens["auditor"]),
    )
    assert response.status_code == 403


async def test_review_on_missing_document(client, tokens):
    response = await client.post(
        "/api/v1/reviews",
        json={"document_id": "not-exist"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 404


async def test_cross_tenant_review_invisible(client, tokens):
    document_id = await _upload(client, tokens["outsider"])
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(tokens["outsider"]),
    )
    assert created.status_code == 201
    review_id = created.json()["data"]["id"]

    response = await client.get(
        f"/api/v1/reviews/{review_id}", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 404


async def test_list_reviews_filtered_by_document(client, tokens):
    document_id = await _upload(client, tokens["reviewer"])
    await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(tokens["reviewer"]),
    )

    response = await client.get(
        "/api/v1/reviews",
        params={"document_id": document_id},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200
    page = response.json()["data"]
    assert page["total"] == 1
    assert page["limit"] == 20
    assert page["offset"] == 0
    assert len(page["items"]) == 1
    assert page["items"][0]["document_id"] == document_id
    assert page["items"][0]["gap_count"] >= 1
    assert "findings" not in page["items"][0]

    # 列表统计必须与详情一致：按类别分组时同状态需累加
    detail = await client.get(
        f"/api/v1/reviews/{page['items'][0]['id']}",
        headers=auth_header(tokens["reviewer"]),
    )
    body = detail.json()["data"]
    assert page["items"][0]["findings_count"] == body["findings_count"]
    assert page["items"][0]["pending_count"] == body["pending_count"]
    assert page["items"][0]["gap_count"] == body["gap_count"]


async def test_list_reviews_paginates(client, tokens):
    document_id = await _upload(client, tokens["reviewer"])
    for _ in range(2):
        await client.post(
            "/api/v1/reviews",
            json={"document_id": document_id},
            headers=auth_header(tokens["reviewer"]),
        )

    first = await client.get(
        "/api/v1/reviews",
        params={"document_id": document_id, "limit": 1, "offset": 0},
        headers=auth_header(tokens["reviewer"]),
    )
    second = await client.get(
        "/api/v1/reviews",
        params={"document_id": document_id, "limit": 1, "offset": 1},
        headers=auth_header(tokens["reviewer"]),
    )

    assert first.json()["data"]["total"] == 2
    assert len(first.json()["data"]["items"]) == 1
    assert len(second.json()["data"]["items"]) == 1
    assert first.json()["data"]["items"][0]["id"] != second.json()["data"]["items"][0]["id"]
