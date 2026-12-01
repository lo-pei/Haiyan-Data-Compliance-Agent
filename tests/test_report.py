from conftest import auth_header, wait_review

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()


async def _review_id(client, token: str) -> str:
    uploaded = await client.post(
        "/api/v1/documents",
        files={"file": ("report.txt", POLICY, "text/plain")},
        headers=auth_header(token),
    )
    review = await client.post(
        "/api/v1/reviews",
        json={"document_id": uploaded.json()["data"]["id"]},
        headers=auth_header(token),
    )
    review_id = review.json()["data"]["id"]
    # 报告内容依赖审查结论，必须等 worker 跑完
    await wait_review(client, token, review_id)
    return review_id


async def test_rule_catalog(client, tokens):
    response = await client.get("/api/v1/rules", headers=auth_header(tokens["reviewer"]))
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["count"] >= 30
    assert data["version"]
    assert all(rule["category"] for rule in data["rules"])


async def test_markdown_report(client, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    response = await client.get(
        f"/api/v1/reviews/{review_id}/report?format=md",
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200
    assert "合规审查报告" in response.text
    assert "CN-PIPL-17-001" in response.text
    assert "整改建议" in response.text
    assert "attachment" in response.headers["content-disposition"]


async def test_markdown_report_marks_fragment(client, tokens):
    """片段文档须标注完整性，并把缺失类结论归入覆盖缺口。"""
    review_id = await _review_id(client, tokens["reviewer"])
    response = await client.get(
        f"/api/v1/reviews/{review_id}/report?format=md",
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200
    assert "文档完整性" in response.text
    assert "片段" in response.text
    assert "覆盖缺口" in response.text


async def test_docx_report(client, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    response = await client.get(
        f"/api/v1/reviews/{review_id}/report?format=docx",
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200
    assert response.content[:2] == b"PK"
    assert "wordprocessingml" in response.headers["content-type"]


async def test_report_rejects_unknown_format(client, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    response = await client.get(
        f"/api/v1/reviews/{review_id}/report?format=pdf",
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 400
