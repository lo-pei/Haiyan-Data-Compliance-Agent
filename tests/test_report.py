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

    document = DocxDocument(BytesIO(response.content))
    section = document.sections[0]
    # 首页为封面（不继承页眉），其余页页眉带机构名与保密声明
    assert section.different_first_page_header_footer is True
    assert section.first_page_header.paragraphs[0].text == ""
    assert "IDCA 智能数据合规" in section.header.paragraphs[0].text
    assert "内部资料" in section.header.paragraphs[0].text
    # 页脚带机构名与 PAGE 域页码
    footer_text = section.footer.paragraphs[0].text
    assert "IDCA 智能数据合规" in footer_text and "页" in footer_text
    assert "PAGE" in section.footer._element.xml
    # 封面含机构名、报告标题、受审文档名与审查编号，正文前有分页符
    cover_text = "\n".join(paragraph.text for paragraph in document.paragraphs[:12])
    assert "IDCA 智能数据合规" in cover_text
    assert "个人信息保护合规审查报告" in cover_text
    assert "report.txt" in cover_text
    assert f"审查编号：{review_id}" in cover_text
    assert 'w:type="page"' in document.element.xml
    # 正文与 Markdown 版字段同构：标准模板逐条带判定来源（CR-20261204-163）
    body_text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "判定来源：" in body_text


async def test_report_rejects_unknown_format(client, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    response = await client.get(
        f"/api/v1/reviews/{review_id}/report?format=txt",
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 400
