import pytest
from conftest import TENANT_A, auth_header

from idca.domains.compliance.dpia import evaluate, load_template
from idca.platform.audit import list_audit_logs

DPIA_PATH = "/api/v1/dpia"


def _best_answers(template: dict, scenario: str) -> dict[str, str]:
    questions = {item["id"]: item for item in template["questions"]}
    codes = next(item["questions"] for item in template["scenarios"] if item["code"] == scenario)
    return {
        qid: min(questions[qid]["options"], key=lambda opt: opt["score"])["key"]
        for qid in codes
    }


def test_template_has_scenarios_and_questions():
    template = load_template()
    assert template["version"]
    assert len(template["scenarios"]) == 5
    assert len(template["questions"]) >= 10
    codes = {item["code"] for item in template["scenarios"]}
    assert {"general", "sensitive", "automated", "cross_border", "minor"} <= codes


def test_evaluate_low_risk():
    template = load_template()
    result = evaluate(template, "general", _best_answers(template, "general"))
    assert result["score"] == 0
    assert result["risk_level"] == "low"
    assert result["status"] == "completed"
    assert result["risks"] == []


def test_evaluate_sensitive_high_risk():
    template = load_template()
    answers = _best_answers(template, "sensitive")
    answers["q-sensitive"] = "none"
    answers["q-security"] = "none"
    result = evaluate(template, "sensitive", answers)
    assert result["score"] == 20 + 35 + 25
    assert result["risk_level"] == "high"
    assert any(item["id"] == "q-sensitive" for item in result["risks"])


def test_evaluate_missing_mandatory_marks_draft():
    template = load_template()
    answers = _best_answers(template, "general")
    answers.pop("q-impact")
    result = evaluate(template, "general", answers)
    assert result["status"] == "draft"
    assert [item["id"] for item in result["mandatory_missing"]] == ["q-impact"]
    assert "待补充必答项" in result["conclusion"]


@pytest.mark.parametrize(
    "scenario, answers, message",
    [
        ("nope", {}, "未知评估场景"),
        ("general", {"q-purpose": "not-an-option"}, "选项不合法"),
        ("general", {"q-transfer": "approved"}, "场景外"),
    ],
)
def test_evaluate_rejects_invalid_input(scenario, answers, message):
    with pytest.raises(ValueError, match=message):
        evaluate(load_template(), scenario, answers)


async def _set_branding(client, tokens, org_name: str, confidential: str):
    response = await client.put(
        "/api/v1/settings/report",
        json={"report_org_name": org_name, "report_confidential": confidential},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text


async def test_dpia_create_list_and_report(client, tokens, session):
    response = await client.post(
        DPIA_PATH,
        json={
            "title": "体检数据评估",
            "scenario": "sensitive",
            "answers": {
                "q-purpose": "specific",
                "q-necessity": "documented",
                "q-retention": "explicit",
                "q-rights": "channel",
                "q-security": "partial",
                "q-thirdparty": "none",
                "q-impact": "draft",
                "q-sensitive": "partial",
            },
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["risk_level"] == "high"
    # 场景基础 20 + 安全 10 + 影响评估 10 + 敏感 20 + 第三方未同意未签协议 30
    assert data["score"] == 90
    assert data["status"] == "completed"
    assert data["conclusion"]
    assessment_id = data["id"]

    listing = await client.get(DPIA_PATH, headers=auth_header(tokens["reviewer"]))
    assert listing.status_code == 200
    assert listing.json()["data"]["total"] >= 1

    detail = await client.get(
        f"{DPIA_PATH}/{assessment_id}", headers=auth_header(tokens["auditor"])
    )
    assert detail.status_code == 200
    assert detail.json()["data"]["title"] == "体检数据评估"

    report = await client.get(
        f"{DPIA_PATH}/{assessment_id}/report", headers=auth_header(tokens["reviewer"])
    )
    assert report.status_code == 200
    assert "体检数据评估" in report.text
    assert "## 结论" in report.text

    await _set_branding(client, tokens, "示例医疗集团", "内部资料 · 仅供试点")

    word = await client.get(
        f"{DPIA_PATH}/{assessment_id}/report?format=docx",
        headers=auth_header(tokens["reviewer"]),
    )
    assert word.status_code == 200
    assert word.content[:2] == b"PK"
    assert "wordprocessingml" in word.headers["content-type"]

    from io import BytesIO

    from docx import Document as DocxDocument

    document = DocxDocument(BytesIO(word.content))
    section = document.sections[0]
    header_text = section.header.paragraphs[0].text
    assert "示例医疗集团" in header_text
    assert "仅供试点" in header_text
    # 首页为封面（不继承页眉），其余页页脚带机构名与 PAGE 域
    assert section.different_first_page_header_footer is True
    assert section.first_page_header.paragraphs[0].text == ""
    footer_text = section.footer.paragraphs[0].text
    assert "示例医疗集团" in footer_text and "页" in footer_text
    assert "PAGE" in section.footer._element.xml
    cover_text = "\n".join(paragraph.text for paragraph in document.paragraphs[:12])
    assert "个人信息保护影响评估报告" in cover_text
    assert "示例医疗集团" in cover_text
    assert 'w:type="page"' in document.element.xml
    # 还原抬头，避免影响同租户其它用例
    await _set_branding(client, tokens, "", "")

    exports, export_total = await list_audit_logs(
        session, TENANT_A, event="dpia_report_exported", limit=5
    )
    assert export_total >= 2
    assert exports[0].detail["format"] == "docx"

    bad_format = await client.get(
        f"{DPIA_PATH}/{assessment_id}/report?format=txt",
        headers=auth_header(tokens["reviewer"]),
    )
    assert bad_format.status_code == 422

    rows, total = await list_audit_logs(session, TENANT_A, event="dpia_created", limit=5)
    assert total >= 1
    assert rows[0].detail["scenario"] == "sensitive"


async def test_dpia_template_and_permissions(client, tokens):
    template = await client.get(
        f"{DPIA_PATH}/template", headers=auth_header(tokens["reviewer"])
    )
    assert template.status_code == 200
    assert template.json()["data"]["version"]

    forbidden = await client.post(
        DPIA_PATH,
        json={"title": "无权限", "scenario": "general", "answers": {}},
        headers=auth_header(tokens["auditor"]),
    )
    assert forbidden.status_code == 403


async def test_dpia_tenant_isolation(client, tokens):
    created = await client.post(
        DPIA_PATH,
        json={"title": "租户 A 评估", "scenario": "general", "answers": {}},
        headers=auth_header(tokens["reviewer"]),
    )
    assessment_id = created.json()["data"]["id"]

    detail = await client.get(
        f"{DPIA_PATH}/{assessment_id}", headers=auth_header(tokens["outsider"])
    )
    assert detail.status_code == 404


async def test_dpia_invalid_payload(client, tokens):
    response = await client.post(
        DPIA_PATH,
        json={"title": "未知场景", "scenario": "unknown", "answers": {}},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 422
    assert response.json()["code"] == 1008


async def test_dpia_report_pdf_export(client, tokens, session, monkeypatch):
    from io import BytesIO

    from pypdf import PdfReader

    from idca.platform import pdf as pdf_service
    from idca.platform.errors import PdfRenderUnavailableError

    try:
        pdf_service.resolve_pdf_font()
    except PdfRenderUnavailableError:
        pytest.skip("测试环境没有可用的中文字体")

    created = await client.post(
        DPIA_PATH,
        json={
            "title": "PDF 导出评估",
            "scenario": "sensitive",
            "answers": {
                "q-purpose": "specific",
                "q-necessity": "documented",
                "q-retention": "explicit",
                "q-rights": "channel",
                "q-security": "partial",
                "q-thirdparty": "none",
                "q-impact": "draft",
                "q-sensitive": "partial",
            },
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assessment_id = created.json()["data"]["id"]

    pdf = await client.get(
        f"{DPIA_PATH}/{assessment_id}/report?format=pdf",
        headers=auth_header(tokens["reviewer"]),
    )
    assert pdf.status_code == 200, pdf.text
    assert pdf.content[:5] == b"%PDF-"
    assert "application/pdf" in pdf.headers["content-type"]
    text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
    assert "PDF 导出评估" in text
    assert "个人信息保护影响评估报告" in text
    assert "风险等级" in text
    assert "结论" in text

    exports, _ = await list_audit_logs(
        session, TENANT_A, event="dpia_report_exported", limit=5
    )
    assert exports[0].detail["format"] == "pdf"

    # 字体不可用时明确 503（code 1009），不生成乱码文件
    monkeypatch.setattr(pdf_service, "PDF_FONT_CANDIDATES", ())
    monkeypatch.delenv(pdf_service.PDF_FONT_ENV, raising=False)
    missing = await client.get(
        f"{DPIA_PATH}/{assessment_id}/report?format=pdf",
        headers=auth_header(tokens["reviewer"]),
    )
    assert missing.status_code == 503
    assert missing.json()["code"] == 1009
