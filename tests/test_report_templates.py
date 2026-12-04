from io import BytesIO

from conftest import auth_header, wait_review
from docx import Document as DocxDocument

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()


async def _review_id(client, token: str) -> str:
    uploaded = await client.post(
        "/api/v1/documents",
        files={"file": ("template.txt", POLICY, "text/plain")},
        headers=auth_header(token),
    )
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": uploaded.json()["data"]["id"]},
        headers=auth_header(token),
    )
    review_id = created.json()["data"]["id"]
    await wait_review(client, token, review_id)
    return review_id


async def test_executive_template(client, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    response = await client.get(
        f"/api/v1/reviews/{review_id}/report",
        params={"format": "md", "template": "executive"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    assert "管理层摘要" in response.text
    assert "高风险清单" in response.text
    assert "优先整改建议" in response.text
    assert "审查编号" in response.text


async def test_audit_template_keeps_evidence(client, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    response = await client.get(
        f"/api/v1/reviews/{review_id}/report",
        params={"format": "md", "template": "audit"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    assert "监管举证" in response.text
    assert "逐条证据" in response.text
    assert "法条依据" in response.text
    assert "追溯与声明" in response.text


async def test_invalid_template_rejected(client, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    response = await client.get(
        f"/api/v1/reviews/{review_id}/report",
        params={"format": "md", "template": "fancy"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 400


async def test_executive_docx(client, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    response = await client.get(
        f"/api/v1/reviews/{review_id}/report",
        params={"format": "docx", "template": "executive"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200
    assert response.content[:2] == b"PK"

    document = DocxDocument(BytesIO(response.content))
    cover_text = "\n".join(paragraph.text for paragraph in document.paragraphs[:12])
    assert "个人信息保护合规审查报告（管理层摘要）" in cover_text
    assert "template.txt" in cover_text
    assert 'w:type="page"' in document.element.xml
