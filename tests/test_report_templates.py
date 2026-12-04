from io import BytesIO
from types import SimpleNamespace

from conftest import auth_header, wait_review
from docx import Document as DocxDocument

from idca.domains.reviews.report import ReportBranding, build_docx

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


# --- DOCX 与 Markdown 字段同构（CR-20261204-163） ---


def _docx_text(payload: bytes) -> str:
    document = DocxDocument(BytesIO(payload))
    return "\n".join(paragraph.text for paragraph in document.paragraphs)


def _sample_review() -> SimpleNamespace:
    """构造一条带全部复核字段的风险项，用于直接检验 DOCX 构建器。"""
    finding = SimpleNamespace(
        rule_id="CN-PIPL-17-001",
        rule_name="未告知第三方共享",
        category="共享与委托",
        severity="high",
        law="《中华人民共和国个人信息保护法》",
        article="第十七条",
        source="both",
        conflict=True,
        semantic_reason="语义模型判定存在对外共享行为",
        suggestion="补充第三方共享对象清单",
        status="accepted",
        decision_note="确认条款缺失",
        decided_by="reviewer-001",
        evidences=[SimpleNamespace(quote="我们会收集您的姓名与手机号，并与第三方共享。")],
    )
    return SimpleNamespace(
        id="review-001",
        tenant_id="tenant-001",
        document_filename="template.txt",
        rule_set_version="2026.12",
        semantic_status="ok",
        document_profile={
            "scope": "full",
            "sections": ["notice", "rights", "security", "retention", "sharing"],
            "labels": [],
        },
        findings=[finding],
    )


def test_docx_standard_keeps_source_and_conflict():
    text = _docx_text(
        build_docx(_sample_review(), template="standard", branding=ReportBranding())
    )
    assert "判定来源：规则+语义" in text
    assert "通道冲突：规则与语义结论不一致，需人工判断。" in text


def test_docx_audit_matches_markdown_fields():
    text = _docx_text(
        build_docx(_sample_review(), template="audit", branding=ReportBranding())
    )
    assert "判定来源：规则+语义" in text
    assert "复核人：reviewer-001" in text
    assert "复核意见：确认条款缺失" in text
    assert "通道冲突：规则与语义结论不一致，已交人工判断。" in text
