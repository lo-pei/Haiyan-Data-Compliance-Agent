"""人工确认的修订稿复查进入审查报告：三格式三模板、未确认不出现、
确认前后实时报告与冻结快照行为，以及仅纳入当前原审查已确认复查。
"""

import re
import uuid
import zipfile
from datetime import UTC, datetime
from io import BytesIO
from types import SimpleNamespace

import pytest
from conftest import TENANT_A, auth_header
from docx import Document as DocxDocument
from pypdf import PdfReader
from sqlalchemy import update

from idca.domains.reviews import report as report_module
from idca.domains.reviews.report import ReportBranding, build_docx, build_markdown, build_pdf
from idca.domains.reviews.revision_checks import DISCLAIMER
from idca.domains.reviews.revision_report import SECTION_INTRO, SECTION_TITLE
from idca.platform import pdf as pdf_service
from idca.platform.errors import PdfRenderUnavailableError
from idca.platform.models import Evidence, Finding, RemediationTask, Review

RULE_PRESENT = "CN-PIPL-17-001"  # 新稿再次命中
RULE_RESOLVED = "CN-PIPL-23-001"  # 新稿未再次命中
RULE_NEW = "CN-PIPL-44-001"  # 新稿新增命中
RULE_UNKNOWN = "CN-LEGACY-99-001"  # 不在当前内置规则集

SEVERITY_LABEL = {"high": "高", "medium": "中", "low": "低"}
NOTE = "CONFIRM-NOTE-确认意见：已核对修订稿与补充材料，同意确认原问题已整改。"


class _FrozenDateTime(datetime):
    """冻结报告内的生成时间，让「未确认时输出不变」可做字节级比较。"""

    @classmethod
    def now(cls, tz=None):
        fixed = cls(2026, 12, 30, 12, 0, 0)
        return fixed.replace(tzinfo=tz) if tz is not None else fixed


def _freeze_report_clock(monkeypatch) -> None:
    monkeypatch.setattr(report_module, "datetime", _FrozenDateTime)


def _require_font() -> None:
    try:
        pdf_service.resolve_pdf_font()
    except PdfRenderUnavailableError:
        pytest.skip("测试环境没有可用的中文字体")


def _uuid(prefix: str = "doc") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _compact(text: str) -> str:
    """去掉全部空白：PDF 抽取可能因换行/字距插入空白，用紧凑文本做核对。"""
    return "".join(text.split())


def _report_path(review_id: str) -> str:
    return f"/api/v1/reviews/{review_id}/report"


def _snapshots_path(review_id: str) -> str:
    return f"/api/v1/reviews/{review_id}/report-snapshots"


async def _seed_review(
    session,
    findings: list[dict],
    *,
    tenant_id: str = TENANT_A,
    status: str = "completed",
    version: str = "2026.12.24",
    filename: str = "隐私政策.txt",
) -> tuple[Review, list[Finding]]:
    """直接落一条审查与若干风险项（含首条证据），避免依赖规则命中结果。"""
    review = Review(
        tenant_id=tenant_id,
        document_id=_uuid("doc"),
        document_filename=filename,
        status=status,
        rule_set_version=version,
        findings_count=len(findings),
    )
    session.add(review)
    await session.flush()
    created: list[Finding] = []
    for item in findings:
        finding = Finding(
            tenant_id=tenant_id,
            review_id=review.id,
            rule_id=item["rule_id"],
            rule_name=item.get("rule_name", "未命名规则"),
            category=item.get("category", "告知与同意"),
            severity=item.get("severity", "high"),
            law=item.get("law", "中华人民共和国个人信息保护法"),
            article=item.get("article", "第十七条"),
            law_code=item.get("law_code", "PIPL"),
            source="rule",
            confidence=0.99,
            suggestion=item.get("suggestion", "补充告知"),
            conflict=False,
            semantic_reason="",
            status=item.get("status", "pending"),
            decision_note=item.get("decision_note", ""),
            decided_by=item.get("decided_by", ""),
            decided_at=item.get("decided_at"),
            segment_index=item.get("segment_index"),
            char_start=0,
            char_end=0,
        )
        session.add(finding)
        await session.flush()
        quote = item.get("quote")
        if quote:
            session.add(
                Evidence(
                    tenant_id=tenant_id,
                    finding_id=finding.id,
                    quote=quote,
                    char_start=0,
                    char_end=len(quote),
                )
            )
        await session.flush()
        created.append(finding)
    await session.commit()
    return review, created


async def _seed_task(session, review: Review, *, finding_id: str = "") -> RemediationTask:
    task = RemediationTask(
        tenant_id=TENANT_A,
        title="修订稿复查整改任务",
        source="review",
        source_id=review.id,
        finding_id=finding_id,
        severity="high",
        owner_email="owner@idca.local",
        status="open",
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return task


async def _create_check(client, token: str, task_id: str, new_review_id: str):
    return await client.post(
        f"/api/v1/remediation/tasks/{task_id}/revision-checks",
        json={"new_review_id": new_review_id},
        headers=auth_header(token),
    )


async def _confirm(client, token: str, check_id: str, decision: str, note: str):
    return await client.post(
        f"/api/v1/remediation/revision-checks/{check_id}/confirm",
        json={"decision": decision, "note": note},
        headers=auth_header(token),
    )


async def _get_report(
    client, token: str, review_id: str, fmt: str, template: str
):
    return await client.get(
        _report_path(review_id),
        params={"format": fmt, "template": template},
        headers=auth_header(token),
    )


def _docx_text(content: bytes) -> str:
    document = DocxDocument(BytesIO(content))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    return "\n".join(parts)


def _docx_member_digests(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(BytesIO(content)) as archive:
        return {name: archive.read(name) for name in sorted(archive.namelist())}


def _pdf_text(content: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(content)).pages)


def _report_text(fmt: str, content: bytes) -> str:
    if fmt == "md":
        return content.decode("utf-8")
    if fmt == "docx":
        return _docx_text(content)
    return _pdf_text(content)


async def _seed_confirmed_scenario(client, session, token: str, *, note: str = NOTE):
    """原审查 3 个问题（再次命中/未再次命中/旧规则不可用）+ 新稿 1 个新增问题。"""
    original, old_findings = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_PRESENT,
                "rule_name": "未告知处理目的",
                "category": "告知与同意",
                "severity": "high",
                "article": "第十七条",
                "status": "accepted",
                "decision_note": "确认需整改",
                "quote": "旧证据：我们会收集您的姓名与手机号。",
            },
            {
                "rule_id": RULE_RESOLVED,
                "rule_name": "向第三方提供未告知",
                "category": "共享与委托",
                "severity": "high",
                "article": "第二十三条",
                "status": "rejected",
                "decision_note": "误报",
                "quote": "旧证据：我们会与第三方共享您的信息。",
            },
            {
                "rule_id": RULE_UNKNOWN,
                "rule_name": "未指定个人信息保护负责人",
                "category": "组织管理",
                "severity": "medium",
                "article": "第五十二条",
                "status": "pending",
                "quote": "旧证据：未指定负责人。",
            },
        ],
    )
    new_review, _ = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_PRESENT,
                "rule_name": "未告知处理目的",
                "category": "告知与同意",
                "severity": "high",
                "article": "第十七条",
                "quote": "新证据：我们会收集您的姓名与手机号，用于服务改进。",
                "segment_index": 4,
            },
            {
                "rule_id": RULE_NEW,
                "rule_name": "未提供撤回方式",
                "category": "权利响应",
                "severity": "medium",
                "article": "第十五条",
                "quote": "新增证据：您可以通过客服邮箱撤回同意。",
            },
        ],
        version="2026.12.25",
        filename="隐私政策-修订稿.txt",
    )
    task = await _seed_task(session, original, finding_id=old_findings[0].id)
    created = await _create_check(client, token, task.id, new_review.id)
    assert created.status_code == 201, created.text
    check_id = created.json()["data"]["id"]
    confirmed = await _confirm(client, token, check_id, "resolved", note)
    assert confirmed.status_code == 200, confirmed.text
    data = confirmed.json()["data"]
    return {
        "original": original,
        "new_review": new_review,
        "task": task,
        "check_id": check_id,
        "check": data,
        "confirmation": data["confirmation"],
        "note": note,
    }


def _assert_revision_content(text: str, check: dict) -> None:
    """核对报告中的确认结论、意见全文、原问题前后证据、新增问题与免责声明。"""
    compact = _compact(text)

    def has(needle: str) -> int:
        target = _compact(needle)
        assert target and target in compact, needle
        return compact.find(target)

    confirmation = check["confirmation"]
    comparison = check["comparison"]
    original_info = check["original_review"]
    new_info = check["new_review"]

    has(SECTION_TITLE)
    has(SECTION_INTRO)
    has(f"修订稿审查文件：{new_info['document_filename']}")
    has(f"原规则集版本：{original_info['rule_set_version']}")
    has(f"修订稿规则集版本：{new_info['rule_set_version']}")
    assert comparison["rule_set_changed"] is True
    has(f"规则集版本变化警告：{comparison['rule_set_warning']}")
    has(f"人工确认结论：{confirmation['decision_label']}")
    has(f"确认意见：{confirmation['note']}")
    assert _compact(confirmation["note"]) in compact  # note 全文保留
    has(f"确认人：{confirmation['confirmed_by']}")
    confirmed_at = datetime.fromisoformat(
        confirmation["confirmed_at"].replace("Z", "+00:00")
    )
    has(
        "确认时间："
        + confirmed_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")
    )
    summary = comparison["summary"]
    has(
        f"比对摘要：原问题 {summary['original_total']} 项（仍需处理 "
        f"{summary['still_present']} 项、未再次命中 {summary['possibly_resolved']} 项、"
        f"旧规则不可用 {summary['rule_unavailable']} 项）；新增问题 "
        f"{summary['new_total']} 项。"
    )

    # 原问题逐项、按原顺序：规则名/编号/严重度、任务对应标记、outcome、前后证据
    old_positions: list[int] = []
    for number, item in enumerate(comparison["old_findings"], start=1):
        original = item["original"]
        heading = (
            f"{number}. {original['rule_name']}（规则编号：{original['rule_id']}；"
            f"严重度：{SEVERITY_LABEL[original['severity']]}；"
            f"本任务对应问题：{'是' if original['is_task_finding'] else '否'}）"
        )
        old_positions.append(has(heading))
        has(f"复查线索：{item['outcome_label']}")
        has(f"原证据：{original['evidence_quote']}")
        matched = item.get("matched")
        has(
            "新稿证据："
            + (matched["evidence_quote"] if matched else "（无）")
        )
    assert old_positions == sorted(old_positions)

    # 新增问题及其新稿证据
    new_positions: list[int] = []
    for number, item in enumerate(comparison["new_findings"], start=1):
        heading = (
            f"{number}. {item['rule_name']}（规则编号：{item['rule_id']}；"
            f"严重度：{SEVERITY_LABEL[item['severity']]}）"
        )
        new_positions.append(has(heading))
        has(f"新稿证据：{item['evidence_quote']}")
    assert new_positions == sorted(new_positions)
    assert old_positions[-1] < new_positions[0]
    has(f"免责声明：{DISCLAIMER}")
    assert "不能自动结案" in compact


async def test_confirmed_revision_check_in_all_formats_and_templates(
    client, tokens, session
):
    _require_font()
    scenario = await _seed_confirmed_scenario(client, session, tokens["reviewer"])
    check = scenario["check"]
    comparison = check["comparison"]
    assert check["confirmation"]["decision_label"] == "确认已整改"
    assert comparison["rule_set_changed"] is True
    assert "两次审查的规则集版本不同" in comparison["rule_set_warning"]
    assert comparison["summary"] == {
        "original_total": 3,
        "still_present": 1,
        "possibly_resolved": 1,
        "rule_unavailable": 1,
        "new_total": 1,
    }
    outcomes = {
        item["original"]["rule_id"]: item["outcome"]
        for item in comparison["old_findings"]
    }
    assert outcomes == {
        RULE_PRESENT: "still_present",
        RULE_RESOLVED: "possibly_resolved",
        RULE_UNKNOWN: "rule_unavailable",
    }
    assert [item["rule_id"] for item in comparison["new_findings"]] == [RULE_NEW]
    # 原顺序与任务对应标记：只有任务 finding 被标记为「是」
    assert [
        item["original"]["is_task_finding"]
        for item in comparison["old_findings"]
    ].count(True) == 1

    for fmt in ("md", "docx", "pdf"):
        for template in ("standard", "executive", "audit"):
            response = await _get_report(
                client, tokens["reviewer"], scenario["original"].id, fmt, template
            )
            assert response.status_code == 200, (fmt, template, response.text)
            text = _report_text(fmt, response.content)
            _assert_revision_content(text, check)


async def test_report_keeps_full_2000_char_confirmation_note(
    client, tokens, session
):
    """确认意见 2000 字上限：三格式报告均完整保留，不截断。"""
    _require_font()
    long_note = "确认意见长文本测试。" * 200
    assert len(long_note) == 2000
    original, old_findings = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_PRESENT,
                "rule_name": "未告知处理目的",
                "severity": "high",
                "quote": "旧证据：我们会收集您的姓名与手机号。",
            }
        ],
    )
    task = await _seed_task(session, original, finding_id=old_findings[0].id)
    new_review, _ = await _seed_review(
        session,
        [{"rule_id": RULE_PRESENT, "quote": "新证据：用于服务改进。"}],
        filename="长意见修订稿.txt",
    )
    created = await _create_check(client, tokens["reviewer"], task.id, new_review.id)
    assert created.status_code == 201, created.text
    check_id = created.json()["data"]["id"]
    confirmed = await _confirm(
        client, tokens["reviewer"], check_id, "resolved", long_note
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["data"]["confirmation"]["note"] == long_note

    for fmt in ("md", "docx", "pdf"):
        response = await _get_report(
            client, tokens["reviewer"], original.id, fmt, "standard"
        )
        assert response.status_code == 200, (fmt, response.text)
        raw = _report_text(fmt, response.content)
        if fmt == "pdf":
            # 长意见跨页时页眉/页脚会插入在正文之间；先去掉固定页眉页脚再核对全文
            raw = re.sub(
                r"IDCA\s*智能数据合规\s*·\s*内部资料\s*·\s*请勿外传"
                r"(?:\s*·\s*第\s*\d+\s*页)?",
                "",
                raw,
            )
        compact = _compact(raw)
        assert compact.count("确认意见长文本测试。") == 200, fmt
        assert _compact(long_note) in compact, fmt
        assert _compact("确认意见：" + long_note) in compact, fmt
        assert _compact("免责声明：" + DISCLAIMER) in compact, fmt


async def test_unconfirmed_check_absent_and_report_output_unchanged(
    client, tokens, session, monkeypatch
):
    _require_font()
    _freeze_report_clock(monkeypatch)
    token = tokens["reviewer"]
    original, old_findings = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_PRESENT,
                "rule_name": "未告知处理目的",
                "severity": "high",
                "quote": "旧证据：我们会收集您的姓名与手机号。",
            },
            {
                "rule_id": RULE_RESOLVED,
                "rule_name": "向第三方提供未告知",
                "severity": "high",
                "quote": "旧证据：我们会与第三方共享您的信息。",
            },
        ],
    )
    task = await _seed_task(session, original, finding_id=old_findings[0].id)
    new_review, _ = await _seed_review(
        session,
        [{"rule_id": RULE_PRESENT, "quote": "新证据：用于服务改进。"}],
        filename="修订稿-未确认.txt",
        version="2026.12.25",
    )

    baseline_md: dict[str, bytes] = {}
    for template in ("standard", "executive", "audit"):
        response = await _get_report(client, token, original.id, "md", template)
        assert response.status_code == 200, response.text
        baseline_md[template] = response.content
    baseline_docx = (
        await _get_report(client, token, original.id, "docx", "standard")
    ).content
    baseline_pdf_text = _pdf_text(
        (await _get_report(client, token, original.id, "pdf", "standard")).content
    )

    # 复查已 ready 但尚未人工确认：报告不追加任何内容
    created = await _create_check(client, token, task.id, new_review.id)
    assert created.status_code == 201, created.text
    assert created.json()["data"]["status"] == "ready"
    assert created.json()["data"]["confirmation"] is None

    for template in ("standard", "executive", "audit"):
        response = await _get_report(client, token, original.id, "md", template)
        assert response.status_code == 200, response.text
        # 未确认场景报告输出与创建复查前逐字节一致
        assert response.content == baseline_md[template], template
        text = response.content.decode("utf-8")
        assert "修订稿复查（人工确认）" not in text
        assert "修订稿-未确认.txt" not in text
        assert "人工确认结论" not in text
        assert "确认意见" not in text

    after_docx = (
        await _get_report(client, token, original.id, "docx", "standard")
    ).content
    assert _docx_member_digests(after_docx) == _docx_member_digests(baseline_docx)
    docx_text = _docx_text(after_docx)
    assert "修订稿复查（人工确认）" not in docx_text
    assert "修订稿-未确认.txt" not in docx_text
    assert "人工确认结论" not in docx_text

    after_pdf_text = _pdf_text(
        (await _get_report(client, token, original.id, "pdf", "standard")).content
    )
    assert _compact(after_pdf_text) == _compact(baseline_pdf_text)
    assert "修订稿复查（人工确认）" not in after_pdf_text
    assert "修订稿-未确认.txt" not in after_pdf_text


async def test_frozen_snapshot_before_and_after_confirmation(
    client, tokens, session, monkeypatch
):
    _require_font()
    _freeze_report_clock(monkeypatch)
    token = tokens["reviewer"]
    original, old_findings = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_PRESENT,
                "rule_name": "未告知处理目的",
                "severity": "high",
                "quote": "旧证据：我们会收集您的姓名与手机号。",
            }
        ],
    )
    task = await _seed_task(session, original, finding_id=old_findings[0].id)
    new_review, _ = await _seed_review(
        session,
        [{"rule_id": RULE_PRESENT, "quote": "新证据：用于服务改进。"}],
        filename="冻结修订稿.txt",
        version="2026.12.25",
    )
    created = await _create_check(client, token, task.id, new_review.id)
    assert created.status_code == 201, created.text
    check_id = created.json()["data"]["id"]
    note = "CONFIRM-NOTE-冻结前确认：已核对修订稿，同意确认。"

    # 确认前冻结 md/docx/pdf：旧快照不含确认内容
    old_meta: dict[str, dict] = {}
    old_bytes: dict[str, bytes] = {}
    for version, fmt in enumerate(("md", "docx", "pdf"), start=1):
        frozen = await client.post(
            _snapshots_path(original.id),
            json={"format": fmt, "template": "standard"},
            headers=auth_header(token),
        )
        assert frozen.status_code == 201, frozen.text
        meta = frozen.json()["data"]
        assert meta["version"] == version
        old_meta[fmt] = meta
        downloaded = await client.get(
            f"{_snapshots_path(original.id)}/{meta['id']}/download",
            headers=auth_header(token),
        )
        assert downloaded.status_code == 200
        old_bytes[fmt] = downloaded.content
        text = _compact(_report_text(fmt, downloaded.content))
        assert _compact(SECTION_TITLE) not in text
        assert _compact(note) not in text

    # 人工确认后：旧快照字节保持不变，仍不含确认内容
    confirmed = await _confirm(client, token, check_id, "resolved", note)
    assert confirmed.status_code == 200, confirmed.text
    for fmt in ("md", "docx", "pdf"):
        meta = old_meta[fmt]
        downloaded = await client.get(
            f"{_snapshots_path(original.id)}/{meta['id']}/download",
            headers=auth_header(token),
        )
        assert downloaded.status_code == 200
        assert downloaded.content == old_bytes[fmt], fmt
        text = _compact(_report_text(fmt, downloaded.content))
        assert _compact(SECTION_TITLE) not in text
        assert _compact(note) not in text

    # 确认后的实时报告包含确认结论与意见全文
    for fmt in ("md", "docx", "pdf"):
        live = await _get_report(client, token, original.id, fmt, "standard")
        assert live.status_code == 200, live.text
        text = _compact(_report_text(fmt, live.content))
        assert _compact(SECTION_TITLE) in text
        assert _compact(note) in text
        assert "人工确认结论：确认已整改" in text
        assert _compact("冻结修订稿.txt") in text
        _assert_confirmed_bits(text)

    # 确认后新冻结的快照版本递增且包含确认内容；旧快照仍保持不变
    for version, fmt in enumerate(("md", "docx", "pdf"), start=4):
        frozen = await client.post(
            _snapshots_path(original.id),
            json={"format": fmt, "template": "standard"},
            headers=auth_header(token),
        )
        assert frozen.status_code == 201, frozen.text
        meta = frozen.json()["data"]
        assert meta["version"] == version
        downloaded = await client.get(
            f"{_snapshots_path(original.id)}/{meta['id']}/download",
            headers=auth_header(token),
        )
        assert downloaded.status_code == 200
        text = _compact(_report_text(fmt, downloaded.content))
        assert _compact(SECTION_TITLE) in text
        assert _compact(note) in text
        assert "人工确认结论：确认已整改" in text
        assert _compact("冻结修订稿.txt") in text
        _assert_confirmed_bits(text)

    for fmt in ("md", "docx", "pdf"):
        downloaded = await client.get(
            f"{_snapshots_path(original.id)}/{old_meta[fmt]['id']}/download",
            headers=auth_header(token),
        )
        assert downloaded.content == old_bytes[fmt]

    page = await client.get(
        _snapshots_path(original.id), headers=auth_header(token)
    )
    assert page.status_code == 200
    versions = [item["version"] for item in page.json()["data"]["items"]]
    assert versions == [6, 5, 4, 3, 2, 1]
    assert page.json()["data"]["total"] == 6


async def test_amended_confirmation_in_report_and_frozen_snapshot_unchanged(
    client, tokens, session, monkeypatch
):
    """整单确认更正后：旧冻结快照字节不变；实时报告用最新有效确认并追加更正记录。"""
    _require_font()
    _freeze_report_clock(monkeypatch)
    token = tokens["reviewer"]
    original, old_findings = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_PRESENT,
                "rule_name": "未告知处理目的",
                "severity": "high",
                "quote": "旧证据：我们会收集您的姓名与手机号。",
            }
        ],
    )
    task = await _seed_task(session, original, finding_id=old_findings[0].id)
    new_review, _ = await _seed_review(
        session,
        [{"rule_id": RULE_PRESENT, "quote": "新证据：用于服务改进。"}],
        filename="更正修订稿.txt",
        version="2026.12.25",
    )
    created = await _create_check(client, token, task.id, new_review.id)
    assert created.status_code == 201, created.text
    check_id = created.json()["data"]["id"]
    note = "CONFIRM-NOTE-原确认：已核对修订稿，同意确认。"
    confirmed = await _confirm(client, token, check_id, "resolved", note)
    assert confirmed.status_code == 200, confirmed.text

    # 更正前冻结 md 快照（v1）：含原确认，不含更正记录
    frozen = await client.post(
        _snapshots_path(original.id),
        json={"format": "md", "template": "standard"},
        headers=auth_header(token),
    )
    assert frozen.status_code == 201, frozen.text
    before_meta = frozen.json()["data"]
    before_bytes = (
        await client.get(
            f"{_snapshots_path(original.id)}/{before_meta['id']}/download",
            headers=auth_header(token),
        )
    ).content
    before_text = _compact(before_bytes.decode("utf-8"))
    assert _compact(note) in before_text
    assert "确认更正记录" not in before_text

    # 更正经整单确认：结论改为仍需处理
    new_note = "CONFIRM-NOTE-更正意见：补充材料显示原结论不成立，需继续整改。"
    reason = "REASON-补充材料后重新核对改判"
    amended = await client.post(
        f"/api/v1/remediation/revision-checks/{check_id}/amend",
        json={"decision": "still_open", "note": new_note, "reason": reason},
        headers=auth_header(token),
    )
    assert amended.status_code == 200, amended.text

    # 旧冻结快照字节不变，仍保留原确认、不含新意见/理由
    downloaded = await client.get(
        f"{_snapshots_path(original.id)}/{before_meta['id']}/download",
        headers=auth_header(token),
    )
    assert downloaded.status_code == 200
    assert downloaded.content == before_bytes
    old_text = _compact(downloaded.content.decode("utf-8"))
    assert _compact(new_note) not in old_text
    assert _compact(reason) not in old_text
    assert "确认更正记录" not in old_text

    # 实时报告三模板三格式：当前有效确认=更正后结论与意见，并追加更正记录
    for template in ("standard", "executive", "audit"):
        for fmt in ("md", "docx", "pdf"):
            live = await _get_report(client, token, original.id, fmt, template)
            assert live.status_code == 200, live.text
            text = _compact(_report_text(fmt, live.content))
            assert "人工确认结论：仍需处理" in text, (fmt, template)
            assert _compact(new_note) in text, (fmt, template)
            assert _compact("确认更正记录：共 1 次") in text, (fmt, template)
            assert _compact("将「确认已整改」更正为「仍需处理」") in text, (fmt, template)
            assert _compact(reason) in text, (fmt, template)
            # 原确认意见不再作为当前确认意见出现（仍保留在更正前快照中）
            assert _compact(note) not in text, (fmt, template)

    # 更正后新冻结快照（v2）包含最新确认与更正记录，v1 仍不变
    frozen2 = await client.post(
        _snapshots_path(original.id),
        json={"format": "md", "template": "standard"},
        headers=auth_header(token),
    )
    assert frozen2.status_code == 201, frozen2.text
    meta2 = frozen2.json()["data"]
    assert meta2["version"] == 2
    new_bytes = (
        await client.get(
            f"{_snapshots_path(original.id)}/{meta2['id']}/download",
            headers=auth_header(token),
        )
    ).content
    new_text = _compact(new_bytes.decode("utf-8"))
    assert "人工确认结论：仍需处理" in new_text
    assert _compact(new_note) in new_text
    assert _compact("确认更正记录：共 1 次") in new_text
    assert (
        await client.get(
            f"{_snapshots_path(original.id)}/{before_meta['id']}/download",
            headers=auth_header(token),
        )
    ).content == before_bytes


def _assert_confirmed_bits(compact: str) -> None:
    assert "确认已整改" in compact
    assert "确认人：reviewer@idca.local" in compact
    assert "确认时间：" in compact and "UTC" in compact
    assert "本任务对应问题：是" in compact
    assert "免责声明：未再次命中只是复查线索" in compact


async def test_report_includes_only_confirmed_ready_checks_of_this_review(
    client, tokens, session
):
    token = tokens["reviewer"]
    original_a, old_a = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_PRESENT,
                "rule_name": "未告知处理目的",
                "quote": "A旧证据",
            }
        ],
        filename="政策A.txt",
    )
    original_b, old_b = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_PRESENT,
                "rule_name": "未告知处理目的",
                "quote": "B旧证据",
            }
        ],
        filename="政策B.txt",
    )
    task_a = await _seed_task(session, original_a, finding_id=old_a[0].id)
    task_b = await _seed_task(session, original_b, finding_id=old_b[0].id)
    new_a1, _ = await _seed_review(
        session,
        [{"rule_id": RULE_PRESENT, "quote": "A新证据1"}],
        filename="修订稿-已确认.txt",
    )
    new_a2, _ = await _seed_review(
        session,
        [{"rule_id": RULE_PRESENT, "quote": "A新证据2"}],
        filename="修订稿-未确认.txt",
    )
    new_b1, _ = await _seed_review(
        session,
        [{"rule_id": RULE_PRESENT, "quote": "B新证据1"}],
        filename="其他审查-修订稿.txt",
    )
    note_a1 = "NOTE-A1-本审查已确认"
    note_a2 = "NOTE-A2-未确认不应出现"
    note_b1 = "NOTE-B1-属于其他原审查"

    created_a1 = await _create_check(client, token, task_a.id, new_a1.id)
    created_a2 = await _create_check(client, token, task_a.id, new_a2.id)
    created_b1 = await _create_check(client, token, task_b.id, new_b1.id)
    assert created_a1.status_code == 201, created_a1.text
    assert created_a2.status_code == 201, created_a2.text
    assert created_b1.status_code == 201, created_b1.text
    a1_id = created_a1.json()["data"]["id"]
    b1_id = created_b1.json()["data"]["id"]
    assert (await _confirm(client, token, a1_id, "resolved", note_a1)).status_code == 200
    assert (await _confirm(client, token, b1_id, "still_open", note_b1)).status_code == 200

    # 审查 A：只出现 A 的已确认复查；A 的未确认复查与 B 的复查均不出现
    report_a = await _get_report(client, token, original_a.id, "md", "standard")
    assert report_a.status_code == 200, report_a.text
    text_a = _compact(report_a.text)
    assert _compact(SECTION_TITLE) in text_a
    assert _compact(note_a1) in text_a
    assert _compact("人工确认结论：确认已整改") in text_a
    assert _compact("修订稿-已确认.txt") in text_a
    assert _compact(note_a2) not in text_a
    assert _compact("修订稿-未确认.txt") not in text_a
    assert _compact(note_b1) not in text_a
    assert _compact("其他审查-修订稿.txt") not in text_a

    # 审查 B：只出现 B 的已确认复查
    report_b = await _get_report(client, token, original_b.id, "md", "standard")
    assert report_b.status_code == 200, report_b.text
    text_b = _compact(report_b.text)
    assert _compact(note_b1) in text_b
    assert _compact("人工确认结论：仍需处理") in text_b
    assert _compact(note_a1) not in text_b

    # 已确认但新审查之后失败/回到运行中：不再进入报告（不虚构比较结果）
    for status in ("failed", "running"):
        await session.execute(
            update(Review).where(Review.id == new_a1.id).values(status=status)
        )
        await session.commit()
        hidden = await _get_report(client, token, original_a.id, "md", "standard")
        assert hidden.status_code == 200, hidden.text
        hidden_text = _compact(hidden.text)
        assert _compact(SECTION_TITLE) not in hidden_text, status
        assert _compact(note_a1) not in hidden_text, status

    # 新审查恢复完成：已确认复查重新进入报告
    await session.execute(
        update(Review).where(Review.id == new_a1.id).values(status="completed")
    )
    await session.commit()
    restored = await _get_report(client, token, original_a.id, "md", "standard")
    restored_text = _compact(restored.text)
    assert _compact(SECTION_TITLE) in restored_text
    assert _compact(note_a1) in restored_text


def _fake_review() -> SimpleNamespace:
    return SimpleNamespace(
        id="review-001",
        tenant_id=TENANT_A,
        document_filename="政策.txt",
        rule_set_version="v1",
        semantic_status="ok",
        document_profile={
            "scope": "full",
            "sections": ["notice", "rights", "security", "retention", "sharing"],
            "labels": [],
        },
        findings=[],
    )


def _empty_comparison_payload() -> dict:
    return {
        "id": "check-001",
        "task_id": "task-001",
        "task_finding_id": "",
        "original_review": {
            "id": "review-001",
            "document_filename": "政策.txt",
            "status": "completed",
            "rule_set_version": "v1",
        },
        "new_review": {
            "id": "review-002",
            "document_filename": "政策-修订稿.txt",
            "status": "completed",
            "rule_set_version": "v1",
        },
        "status": "ready",
        "comparison": {
            "rule_set_changed": False,
            "rule_set_warning": "",
            "summary": {
                "original_total": 0,
                "still_present": 0,
                "possibly_resolved": 0,
                "rule_unavailable": 0,
                "new_total": 0,
            },
            "old_findings": [],
            "new_findings": [],
            "disclaimer": DISCLAIMER,
        },
        "confirmation": {
            "decision": "insufficient",
            "decision_label": "材料不足，无法确认",
            "note": "材料不足说明",
            "confirmed_by": "u@example.test",
            "confirmed_at": datetime(2026, 12, 30, 8, 0, tzinfo=UTC),
        },
    }


def test_builders_optional_revision_checks_and_empty_comparison_branches():
    """直接调用构建器：旧调用不传 revision_checks 不出现章节；传空比较也有完整文案。"""
    _require_font()
    review = _fake_review()
    brand = ReportBranding()
    payload = _empty_comparison_payload()
    expected_bits = (
        "修订稿复查（人工确认）",
        "修订稿审查文件：政策-修订稿.txt",
        "规则集版本变化：无",
        "人工确认结论：材料不足，无法确认",
        "确认意见：材料不足说明",
        "确认人：u@example.test",
        "确认时间：2026-12-30 08:00:00 UTC",
        "原审查没有可比对的问题。",
        "未发现新增问题。",
        f"免责声明：{DISCLAIMER}",
    )

    legacy_md = build_markdown(review, template="standard", branding=brand)
    assert "修订稿复查（人工确认）" not in legacy_md
    # 兼容传入对象载荷与 ISO 字符串确认时间（如直接使用 API 序列化结果）
    iso_payload = SimpleNamespace(
        **{
            **payload,
            "confirmation": {
                **payload["confirmation"],
                "confirmed_at": "2026-12-30T08:00:00Z",
            },
        }
    )
    iso_md = build_markdown(
        review, template="standard", branding=brand, revision_checks=[iso_payload]
    )
    assert "确认时间：2026-12-30 08:00:00 UTC" in iso_md
    assert "确认人：u@example.test" in iso_md
    for template in ("standard", "executive", "audit"):
        # 旧调用兼容：不传 revision_checks 时不出现章节
        assert "修订稿复查（人工确认）" not in build_markdown(
            review, template=template, branding=brand
        )
        md = build_markdown(
            review,
            template=template,
            branding=brand,
            revision_checks=[payload],
        )
        for bit in expected_bits:
            assert bit in md, (template, bit)
        docx = build_docx(
            review,
            template=template,
            branding=brand,
            revision_checks=[payload],
        )
        docx_text = _docx_text(docx)
        for bit in expected_bits:
            assert bit in docx_text, (template, bit)
        pdf = build_pdf(
            review,
            template=template,
            branding=brand,
            revision_checks=[payload],
        )
        pdf_text = _compact(_pdf_text(pdf))
        for bit in expected_bits:
            assert _compact(bit) in pdf_text, (template, bit)
