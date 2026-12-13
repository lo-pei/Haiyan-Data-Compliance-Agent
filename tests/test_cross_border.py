"""企业数据出境评估：R0–R7 判定表、义务清单、三格式报告与权限（零外网）。"""

import pytest
from conftest import auth_header

from idca.domains.compliance.cross_border import evaluate

CROSS = "/api/v1/cross-border"


def answers(**overrides):
    base = {
        "is_ciio": "no",
        "has_important_data": "no",
        "non_sensitive_volume": "lt_10w",
        "sensitive_volume": "none",
        "exemptions": [],
        "destination": "新加坡",
        "recipient_name": "Example Pte. Ltd.",
        "recipient_type": "supplier",
        "purpose": "跨境客服支持",
        "necessity": "客服服务由境外团队提供",
        "notice_done": "done",
        "separate_consent_done": "done",
        "pipia_done": "done",
        "filing_status": "not_applicable",
    }
    base.update(overrides)
    return base


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"is_ciio": "yes"}, "security_assessment"),
        ({"has_important_data": "yes"}, "security_assessment"),
        ({"has_important_data": "unsure"}, "boundary"),
        ({"exemptions": ["hr_management"]}, "exempt"),
        ({"exemptions": ["hr_management"], "non_sensitive_volume": "ge_100w"}, "exempt"),
        ({"sensitive_volume": "ge_1w"}, "security_assessment"),
        ({"non_sensitive_volume": "ge_100w"}, "security_assessment"),
        ({"non_sensitive_volume": "10w_100w"}, "standard_contract_or_certification"),
        (
            {"non_sensitive_volume": "10w_100w", "sensitive_volume": "lt_1w"},
            "standard_contract_or_certification",
        ),
        ({"sensitive_volume": "lt_1w"}, "boundary"),
        ({}, "exempt"),
    ],
)
def test_route_table(overrides, expected):
    result = evaluate(answers(**overrides))
    assert result["status"] == "completed"
    assert result["route"] == expected
    assert result["route_label"]
    assert result["citations"]
    assert result["obligations"]


def test_exemption_notes_for_ciio_and_volume():
    ciio = evaluate(answers(is_ciio="yes", exemptions=["hr_management"]))
    assert ciio["route"] == "security_assessment"
    assert any("豁免主张不适用" in note for note in ciio["boundary_notes"])

    large = evaluate(answers(exemptions=["hr_management"], non_sensitive_volume="ge_100w"))
    assert large["route"] == "exempt"
    assert any("高人数阈值" in note for note in large["boundary_notes"])


def test_draft_and_obligation_statuses():
    draft = evaluate(answers(destination=""))
    assert draft["status"] == "draft"
    assert draft["route"] == ""
    assert any(item["id"] == "destination" for item in draft["missing"])
    assert "待补充" in draft["conclusion"]

    missing_notice = evaluate(answers(notice_done="none"))
    obligation = next(o for o in missing_notice["obligations"] if o["title"] == "告知与单独同意")
    assert obligation["status"] == "missing"

    no_consent_needed = evaluate(
        answers(notice_done="done", separate_consent_done="not_applicable")
    )
    obligation = next(o for o in no_consent_needed["obligations"] if o["title"] == "告知与单独同意")
    assert obligation["status"] == "done"


def test_invalid_answers_raise():
    with pytest.raises(ValueError):
        evaluate(answers(unknown_question="x"))
    with pytest.raises(ValueError):
        evaluate(answers(is_ciio="maybe"))
    with pytest.raises(ValueError):
        evaluate(answers(exemptions="hr_management"))
    with pytest.raises(ValueError):
        evaluate(answers(exemptions=["not_exists"]))
    with pytest.raises(ValueError):
        evaluate(answers(purpose="长" * 501))


async def test_template_create_and_report(client, session, tokens):
    from sqlalchemy import select

    from idca.platform.models import AuditLog

    headers = auth_header(tokens["reviewer"])
    template = await client.get(f"{CROSS}/template", headers=headers)
    assert template.status_code == 200
    template_data = template.json()["data"]
    assert template_data["questionnaire_version"]
    assert template_data["rule_version"]
    assert len(template_data["questions"]) == 14
    assert len(template_data["exemptions"]) == 6

    created = await client.post(
        CROSS,
        json={
            "title": "出境评估演示",
            "answers": answers(non_sensitive_volume="10w_100w"),
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert data["status"] == "completed"
    assert data["route"] == "standard_contract_or_certification"
    assert data["route_label"]
    assert len(data["obligations"]) >= 4
    assert data["citations"]
    assessment_id = data["id"]

    detail = await client.get(f"{CROSS}/{assessment_id}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["data"]["route"] == data["route"]

    report = await client.get(f"{CROSS}/{assessment_id}/report?format=md", headers=headers)
    assert report.status_code == 200
    text = report.content.decode()
    for keyword in ("企业数据出境合规评估报告", "路径判定结论", "义务清单", "结论"):
        assert keyword in text

    docx = await client.get(f"{CROSS}/{assessment_id}/report?format=docx", headers=headers)
    assert docx.status_code == 200
    assert docx.content[:2] == b"PK"

    events = list(
        await session.scalars(
            select(AuditLog).where(AuditLog.event == "cross_border_created")
        )
    )
    assert events
    exported = list(
        await session.scalars(
            select(AuditLog).where(AuditLog.event == "cross_border_report_exported")
        )
    )
    assert len(exported) >= 2


async def test_cross_border_report_pdf(client, tokens):
    from io import BytesIO

    from pypdf import PdfReader

    from idca.platform import pdf as pdf_service
    from idca.platform.errors import PdfRenderUnavailableError

    try:
        pdf_service.resolve_pdf_font()
    except PdfRenderUnavailableError:
        pytest.skip("测试环境没有可用的中文字体")

    headers = auth_header(tokens["reviewer"])
    created = await client.post(
        CROSS,
        json={"title": "PDF 出境评估", "answers": answers(is_ciio="yes")},
        headers=headers,
    )
    assessment_id = created.json()["data"]["id"]
    pdf = await client.get(f"{CROSS}/{assessment_id}/report?format=pdf", headers=headers)
    assert pdf.status_code == 200, pdf.text
    assert pdf.content[:5] == b"%PDF-"
    text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
    assert "PDF 出境评估" in text


async def test_draft_and_validation_api(client, tokens):
    headers = auth_header(tokens["reviewer"])

    draft = await client.post(
        CROSS,
        json={"title": "草稿评估", "answers": answers(destination="")},
        headers=headers,
    )
    assert draft.status_code == 201
    draft_data = draft.json()["data"]
    assert draft_data["status"] == "draft"
    assert draft_data["route"] == ""
    assert draft_data["missing"]

    invalid = await client.post(
        CROSS,
        json={"title": "非法选项", "answers": answers(is_ciio="maybe")},
        headers=headers,
    )
    assert invalid.status_code == 422
    assert invalid.json()["code"] == 1008

    unknown = await client.post(
        CROSS,
        json={"title": "未知问题", "answers": answers(no_such_question="x")},
        headers=headers,
    )
    assert unknown.status_code == 422


async def test_permissions_and_tenant_isolation(client, tokens):
    headers = auth_header(tokens["reviewer"])
    created = await client.post(
        CROSS, json={"title": "租户隔离评估", "answers": answers()}, headers=headers
    )
    assessment_id = created.json()["data"]["id"]

    outsider = await client.get(
        f"{CROSS}/{assessment_id}", headers=auth_header(tokens["outsider"])
    )
    assert outsider.status_code == 404

    forbidden = await client.post(
        CROSS,
        json={"title": "越权提交", "answers": answers()},
        headers=auth_header(tokens["auditor"]),
    )
    assert forbidden.status_code == 403

    template_ok = await client.get(f"{CROSS}/template", headers=auth_header(tokens["auditor"]))
    assert template_ok.status_code == 200


async def test_list_filters(client, tokens):
    headers = auth_header(tokens["reviewer"])
    completed = await client.post(
        CROSS, json={"title": "筛选-完成", "answers": answers()}, headers=headers
    )
    assert completed.status_code == 201, completed.text
    completed_id = completed.json()["data"]["id"]
    draft = await client.post(
        CROSS,
        json={"title": "筛选-草稿", "answers": answers(destination="")},
        headers=headers,
    )
    assert draft.status_code == 201, draft.text
    draft_id = draft.json()["data"]["id"]

    # 状态筛选：只返回草稿，统计与列表同条件
    only_draft = await client.get(f"{CROSS}?status=draft", headers=headers)
    assert only_draft.status_code == 200, only_draft.text
    draft_page = only_draft.json()["data"]
    draft_ids = [item["id"] for item in draft_page["items"]]
    assert draft_id in draft_ids
    assert completed_id not in draft_ids
    assert draft_page["total"] == len(draft_ids)
    assert all(item["status"] == "draft" for item in draft_page["items"])

    # 路径筛选：默认答案判为 exempt，草稿不进结果
    only_exempt = await client.get(f"{CROSS}?route=exempt", headers=headers)
    assert only_exempt.status_code == 200, only_exempt.text
    exempt_page = only_exempt.json()["data"]
    exempt_ids = [item["id"] for item in exempt_page["items"]]
    assert completed_id in exempt_ids
    assert draft_id not in exempt_ids
    assert all(item["route"] == "exempt" for item in exempt_page["items"])

    # 状态 + 路径组合，且分页与筛选同条件
    combined = await client.get(
        f"{CROSS}?status=completed&route=exempt&limit=1&offset=0", headers=headers
    )
    assert combined.status_code == 200, combined.text
    combined_page = combined.json()["data"]
    assert len(combined_page["items"]) <= 1
    assert combined_page["total"] >= len(combined_page["items"])
    assert all(item["status"] == "completed" for item in combined_page["items"])
    assert all(item["route"] == "exempt" for item in combined_page["items"])

    # 非法枚举值由查询参数校验拦下
    bad_status = await client.get(f"{CROSS}?status=done", headers=headers)
    assert bad_status.status_code == 422
    bad_route = await client.get(f"{CROSS}?route=unknown", headers=headers)
    assert bad_route.status_code == 422


async def test_reevaluate_and_compare(client, tokens, session):
    """再评估：版本链、禁止从旧版本分叉、版本对比与审计字段。"""
    from conftest import TENANT_A

    from idca.platform.audit import list_audit_logs

    headers = auth_header(tokens["reviewer"])
    first_response = await client.post(
        CROSS,
        json={"title": "出境版本链-初评", "answers": answers()},
        headers=headers,
    )
    assert first_response.status_code == 201, first_response.text
    first = first_response.json()["data"]
    assert first["version"] == 1
    assert first["previous_id"] is None
    assert first["route"] == "exempt"

    second_response = await client.post(
        CROSS,
        json={
            "title": "出境版本链-再评",
            "answers": answers(
                non_sensitive_volume="10w_100w", purpose="跨境售后支持"
            ),
            "previous_id": first["id"],
        },
        headers=headers,
    )
    assert second_response.status_code == 201, second_response.text
    second = second_response.json()["data"]
    assert second["version"] == 2
    assert second["previous_id"] == first["id"]
    assert second["route"] == "standard_contract_or_certification"

    comparison = await client.get(
        f"{CROSS}/{first['id']}/compare",
        params={"with": second["id"]},
        headers=headers,
    )
    assert comparison.status_code == 200, comparison.text
    data = comparison.json()["data"]
    assert data["base"]["id"] == first["id"]
    assert data["target"]["id"] == second["id"]
    assert data["route_changed"] is True
    changed = {item["id"]: item for item in data["changes"]}
    assert "non_sensitive_volume" in changed
    assert changed["purpose"]["target_value"] == "跨境售后支持"

    # 已有后续版本后不允许从旧版本分叉
    branch = await client.post(
        CROSS,
        json={
            "title": "出境版本链-分叉",
            "answers": answers(),
            "previous_id": first["id"],
        },
        headers=headers,
    )
    assert branch.status_code == 422
    assert "后续版本" in branch.json()["message"]

    missing = await client.post(
        CROSS,
        json={
            "title": "出境版本链-缺失",
            "answers": answers(),
            "previous_id": "no-such-assessment",
        },
        headers=headers,
    )
    assert missing.status_code == 404

    same = await client.get(
        f"{CROSS}/{first['id']}/compare",
        params={"with": first["id"]},
        headers=headers,
    )
    assert same.status_code == 422

    outsider = await client.get(
        f"{CROSS}/{second['id']}/compare",
        params={"with": first["id"]},
        headers=auth_header(tokens["outsider"]),
    )
    assert outsider.status_code == 404

    rows, _ = await list_audit_logs(
        session, TENANT_A, event="cross_border_created", limit=5
    )
    assert rows[0].detail["version"] == 2
    assert rows[0].detail["previous_id"] == first["id"]