from io import BytesIO

import pytest
from conftest import TENANT_A, auth_header, wait_review
from pypdf import PdfReader

from idca.platform import pdf as pdf_service
from idca.platform.audit import list_audit_logs
from idca.platform.errors import PdfRenderUnavailableError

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


def _require_font() -> None:
    try:
        pdf_service.resolve_pdf_font()
    except PdfRenderUnavailableError:
        pytest.skip("测试环境没有可用的中文字体")


def _extract_text(content: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)


async def test_pdf_report_export(client, tokens, session, monkeypatch):
    _require_font()
    review_id = await _review_id(client, tokens["reviewer"])

    response = await client.get(
        f"/api/v1/reviews/{review_id}/report?format=pdf&template=standard",
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    assert response.content[:5] == b"%PDF-"
    assert "application/pdf" in response.headers["content-type"]
    assert "attachment" in response.headers["content-disposition"]

    text = _extract_text(response.content)
    assert "个人信息保护合规审查报告" in text
    assert "CN-PIPL-17-001" in text
    assert "整改建议" in text
    # 首页为封面（不写页脚），正文页页脚带抬头与页码
    assert "IDCA 智能数据合规" in text
    assert "第 2 页" in text
    assert "第 1 页" not in text

    exports, _ = await list_audit_logs(
        session, TENANT_A, event="report_exported", limit=5
    )
    assert exports[0].detail["format"] == "pdf"
    assert exports[0].detail["template"] == "standard"

    # 字体不可用时明确 503（code 1009），不生成乱码文件
    monkeypatch.setattr(pdf_service, "PDF_FONT_CANDIDATES", ())
    monkeypatch.delenv(pdf_service.PDF_FONT_ENV, raising=False)
    missing = await client.get(
        f"/api/v1/reviews/{review_id}/report?format=pdf",
        headers=auth_header(tokens["reviewer"]),
    )
    assert missing.status_code == 503
    assert missing.json()["code"] == 1009


async def test_pdf_report_templates(client, tokens):
    _require_font()
    review_id = await _review_id(client, tokens["reviewer"])

    executive = await client.get(
        f"/api/v1/reviews/{review_id}/report?format=pdf&template=executive",
        headers=auth_header(tokens["reviewer"]),
    )
    assert executive.status_code == 200, executive.text
    executive_text = _extract_text(executive.content)
    assert "（管理层摘要）" in executive_text
    assert "高风险清单" in executive_text
    assert "优先整改建议" in executive_text

    audit = await client.get(
        f"/api/v1/reviews/{review_id}/report?format=pdf&template=audit",
        headers=auth_header(tokens["reviewer"]),
    )
    assert audit.status_code == 200, audit.text
    audit_text = _extract_text(audit.content)
    assert "（监管举证）" in audit_text
    assert "逐条证据" in audit_text
    assert "追溯与声明" in audit_text