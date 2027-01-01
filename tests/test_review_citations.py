"""审查结论引用快照：捕获、报告留痕与新旧对比。"""

from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import TENANT_A, auth_header, wait_review
from docx import Document as DocxDocument
from pypdf import PdfReader
from sqlalchemy import delete, select, update

from idca.domains.reviews.citations import (
    CITATION_SCHEMA,
    build_citation_snapshot,
    citation_compact_line,
    citation_meta,
    resolve_rule_law_code,
)
from idca.domains.reviews.report import (
    ReportBranding,
    build_docx,
    build_markdown,
)
from idca.platform.models import Finding, LawArticle

# 同时命中 PIPL（告知/共享）、DSL（重要数据）与 CSL（网络运营者）规则
COMBINED_POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、数据安全
作为网络运营者，我们会处理重要数据，并采取加密措施。

三、其他
本政策自发布之日起生效。
""".encode()

# 命中 CN-NDSR-24-001（向境外提供重要数据未申报安全评估）；内置语料不含 NDSR
NDSR_POLICY = """一、数据出境
我们会在业务中处理重要数据，并可能向境外提供。
""".encode()

NEW_TEXT = (
    "【新版第十七条】处理者应当以显著方式、清晰易懂的语言，"
    "真实、准确、完整地向个人告知处理目的与方式。"
)


def _compact(text: str) -> str:
    return "".join(text.split())


async def _ensure_builtin_corpus(session) -> None:
    """测试库没有跑 lifespan，不会自动导入语料；这里按内置版本幂等写入三部法规。"""
    from idca.domains.law.service import builtin_corpus_file, import_corpus, load_corpus_file

    for law_code in ("PIPL", "DSL", "CSL"):
        await import_corpus(session, load_corpus_file(builtin_corpus_file(law_code)))


async def _article(session, law_code: str, article_no: str) -> LawArticle:
    row = await session.scalar(
        select(LawArticle)
        .where(LawArticle.law_code == law_code, LawArticle.article_no == article_no)
        .execution_options(populate_existing=True)
    )
    assert row is not None, f"缺少语料 {law_code} {article_no}"
    return row


def _article_state(article: LawArticle) -> dict:
    return {
        "content": article.content,
        "topic": article.topic,
        "corpus_version": article.corpus_version,
        "effective_date": article.effective_date,
        "source_url": article.source_url,
    }


def _set_article(article: LawArticle, **values) -> None:
    for key, value in values.items():
        setattr(article, key, value)


async def _completed_review(
    client, token: str, content: bytes, *, filename: str = "citations-policy.txt"
) -> tuple[dict, dict]:
    uploaded = await client.post(
        "/api/v1/documents",
        files={"file": (filename, content, "text/plain")},
        headers=auth_header(token),
    )
    assert uploaded.status_code == 201, uploaded.text
    document = uploaded.json()["data"]
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": document["id"]},
        headers=auth_header(token),
    )
    assert created.status_code == 201, created.text
    review_id = created.json()["data"]["id"]
    detail = await wait_review(client, token, review_id)
    assert detail["status"] == "completed", detail
    return document, detail


def _by_rule(review: dict) -> dict[str, dict]:
    return {item["rule_id"]: item for item in review["findings"]}


async def _citation(client, token: str, review_id: str, finding_id: str) -> dict:
    response = await client.get(
        f"/api/v1/reviews/{review_id}/findings/{finding_id}/citation",
        headers=auth_header(token),
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _report_text(
    client, token: str, review_id: str, fmt: str, template: str
) -> str:
    response = await client.get(
        f"/api/v1/reviews/{review_id}/report",
        params={"format": fmt, "template": template},
        headers=auth_header(token),
    )
    assert response.status_code == 200, response.text
    if fmt == "md":
        return response.text
    if fmt == "docx":
        document = DocxDocument(BytesIO(response.content))
        parts = [paragraph.text for paragraph in document.paragraphs]
        for table in document.tables:
            for row in table.rows:
                parts.extend(cell.text for cell in row.cells)
        return "\n".join(parts)
    if fmt == "pdf":
        from idca.platform import pdf as pdf_service
        from idca.platform.errors import PdfRenderUnavailableError

        try:
            pdf_service.resolve_pdf_font()
        except PdfRenderUnavailableError:
            pytest.skip("测试环境没有可用的中文字体")
        return "\n".join(
            page.extract_text() or ""
            for page in PdfReader(BytesIO(response.content)).pages
        )
    raise AssertionError(f"未知格式：{fmt}")


async def test_new_review_captures_pipl_dsl_csl_snapshots(client, session, tokens):
    await _ensure_builtin_corpus(session)
    token = tokens["reviewer"]
    document, review = await _completed_review(client, token, COMBINED_POLICY)

    findings = _by_rule(review)
    expected = [
        ("CN-PIPL-17-001", "PIPL", "第十七条", "2021-11-01"),
        ("CN-DSL-27-001", "DSL", "第二十七条", "2021-09-01"),
        ("CN-CSL-21-001", "CSL", "第二十一条", "2017-06-01"),
    ]
    for rule_id, law_code, article_no, effective_date in expected:
        assert rule_id in findings, sorted(findings)
        finding = findings[rule_id]
        article = await _article(session, law_code, article_no)
        snapshot = finding["citation_snapshot"]

        # 既有字段与语义不变，新增 law_code 与快照
        assert finding["law_code"] == law_code
        assert finding["law"] == article.law_name
        assert finding["article"] == article_no
        assert finding["evidences"] and finding["evidences"][0]["quote"]

        assert snapshot["schema"] == CITATION_SCHEMA
        captured_at = datetime.fromisoformat(snapshot["captured_at"])
        assert captured_at.utcoffset() == timedelta(0)
        assert snapshot["rule"] == {
            "rule_id": rule_id,
            "rule_name": finding["rule_name"],
            "rule_set_version": review["rule_set_version"],
            "severity": finding["severity"],
            "category": finding["category"],
            "suggestion": finding["suggestion"],
        }
        assert snapshot["document"] == {
            "document_id": document["id"],
            "filename": "citations-policy.txt",
            "sha256": document["sha256"],
            "page_count": document["page_count"],
        }

        law = snapshot["law"]
        assert law["law_code"] == law_code
        assert law["law_name"] == article.law_name
        assert law["article_no"] == article_no
        assert law["article_text"] == article.content
        assert law["topic"] == article.topic
        assert law["corpus_version"] == article.corpus_version
        assert law["effective_date"] == effective_date == article.effective_date
        assert law["effective_date_status"] == "known"
        assert law["source_url"] == article.source_url
        assert law["snapshot_status"] == "captured"

    # 区间引用（第四十四条至第四十七条）逐条收录，不因条号不是单条而丢失依据
    range_finding = findings["CN-PIPL-44-001"]
    range_law = range_finding["citation_snapshot"]["law"]
    assert range_finding["law_code"] == "PIPL"
    assert range_law["article_no"] == "第四十四条至第四十七条"
    assert range_law["snapshot_status"] == "captured"
    for article_no in ("第四十四条", "第四十五条", "第四十六条", "第四十七条"):
        row = await _article(session, "PIPL", article_no)
        assert row.content in range_law["article_text"]

    # 列表接口同样输出新字段
    listed = await client.get(
        f"/api/v1/reviews/{review['id']}/findings", headers=auth_header(token)
    )
    assert listed.status_code == 200, listed.text
    listed_by_rule = {item["rule_id"]: item for item in listed.json()["data"]}
    assert listed_by_rule["CN-PIPL-17-001"]["law_code"] == "PIPL"
    assert listed_by_rule["CN-PIPL-17-001"]["citation_snapshot"]["schema"] == CITATION_SCHEMA


async def test_article_not_indexed_snapshot_and_reports(client, session, tokens):
    await _ensure_builtin_corpus(session)
    # 确保 NDSR 不在语料中，命中后只能记为 article_not_indexed
    await session.execute(delete(LawArticle).where(LawArticle.law_code == "NDSR"))
    await session.commit()

    token = tokens["reviewer"]
    _, review = await _completed_review(
        client, token, NDSR_POLICY, filename="ndsr-policy.txt"
    )
    findings = _by_rule(review)
    assert "CN-NDSR-24-001" in findings, sorted(findings)
    finding = findings["CN-NDSR-24-001"]
    law = finding["citation_snapshot"]["law"]

    assert finding["law_code"] == "NDSR"
    assert law["law_code"] == "NDSR"
    assert law["law_name"] == "网络数据安全管理条例"
    assert law["article_no"] == "第二十四条"
    assert law["article_text"] == ""
    assert law["snapshot_status"] == "article_not_indexed"
    assert law["effective_date"] == ""
    assert law["effective_date_status"] == "pending"

    data = await _citation(client, token, review["id"], finding["id"])
    assert data["snapshot"] == finding["citation_snapshot"]
    assert data["status"] == "current_unavailable"
    assert data["changed"] is None
    assert data["changes"] == []
    assert data["current"]["available"] is False
    assert "未收录" in data["current"]["message"]

    # 三格式三模板都明确说明审查时语料未收录，不拿现行语料冒充
    for fmt in ("md", "docx", "pdf"):
        for template in ("standard", "executive", "audit"):
            text = await _report_text(client, token, review["id"], fmt, template)
            assert "审查时法条快照" in text, (fmt, template)
            assert "未收录该条文" in text, (fmt, template)


async def test_legacy_finding_without_snapshot_is_flagged(client, session, tokens):
    await _ensure_builtin_corpus(session)
    token = tokens["reviewer"]
    _, review = await _completed_review(
        client, token, COMBINED_POLICY, filename="legacy-policy.txt"
    )
    finding = _by_rule(review)["CN-PIPL-17-001"]

    # 模拟升级前的历史结论：没有快照也没有法规代码
    await session.execute(
        update(Finding)
        .where(Finding.review_id == review["id"])
        .values(citation_snapshot={}, law_code="")
    )
    await session.commit()

    # 同时把现行条文改成哨兵文本，证明旧报告/旧数据不会拿现行语料冒充
    article = await _article(session, "PIPL", "第十七条")
    original = _article_state(article)
    _set_article(
        article,
        content=NEW_TEXT,
        corpus_version="2099.12.31",
        effective_date="2099-01-01",
    )
    await session.commit()
    try:
        detail = await client.get(
            f"/api/v1/reviews/{review['id']}", headers=auth_header(token)
        )
        assert detail.status_code == 200, detail.text
        legacy = _by_rule(detail.json()["data"])["CN-PIPL-17-001"]
        assert legacy["law_code"] == ""
        assert legacy["citation_snapshot"] == {}
        # 既有字段保留原值
        assert legacy["law"] == "中华人民共和国个人信息保护法"
        assert legacy["article"] == "第十七条"

        data = await _citation(client, token, review["id"], finding["id"])
        assert data["snapshot"] == {}
        assert data["status"] == "snapshot_missing"
        assert data["changed"] is None
        assert data["changes"] == []
        # current 实时读现行语料，并明确不代表审查当时依据
        assert data["current"]["available"] is True
        assert data["current"]["law_code"] == "PIPL"
        assert data["current"]["article_text"] == NEW_TEXT
        assert "未保存审查时法条快照" in data["current"]["message"]

        for fmt in ("md", "docx", "pdf"):
            for template in ("standard", "executive", "audit"):
                text = await _report_text(client, token, review["id"], fmt, template)
                compact = _compact(text)
                assert "未保存审查时法条快照" in text, (fmt, template)
                # 旧报告没有保存法条原文，不能出现现行新版条文
                assert _compact(NEW_TEXT) not in compact, (fmt, template)
    finally:
        _set_article(article, **original)
        await session.commit()


async def test_snapshot_and_reports_survive_law_update(client, session, tokens):
    await _ensure_builtin_corpus(session)
    token = tokens["reviewer"]
    _, review = await _completed_review(
        client, token, COMBINED_POLICY, filename="frozen-policy.txt"
    )
    findings = _by_rule(review)
    finding = findings["CN-PIPL-17-001"]
    snapshot = finding["citation_snapshot"]
    old_text = snapshot["law"]["article_text"]
    old_marker = _compact(old_text)[:12]
    assert snapshot["law"]["corpus_version"] == "2026.12.2"
    assert snapshot["law"]["effective_date"] == "2021-11-01"
    assert "个人信息处理者在处理个人" in old_marker

    article = await _article(session, "PIPL", "第十七条")
    original = _article_state(article)
    _set_article(
        article,
        content=NEW_TEXT,
        topic="更新后的要点",
        corpus_version="2099.12.31",
        effective_date="2099-01-01",
        source_url="https://example.test/pipl/17/new",
    )
    await session.commit()
    try:
        # 旧审查落库的快照不随语料更新改变
        detail = await client.get(
            f"/api/v1/reviews/{review['id']}", headers=auth_header(token)
        )
        assert detail.status_code == 200, detail.text
        frozen = _by_rule(detail.json()["data"])["CN-PIPL-17-001"]
        assert frozen["citation_snapshot"] == snapshot

        data = await _citation(client, token, review["id"], finding["id"])
        assert data["snapshot"] == snapshot
        assert data["status"] == "changed"
        assert data["changed"] is True
        assert data["changes"] == [
            "article_text",
            "topic",
            "effective_date",
            "corpus_version",
            "source_url",
        ]
        current = data["current"]
        assert current["available"] is True
        assert current["law_code"] == "PIPL"
        assert current["law_name"] == "中华人民共和国个人信息保护法"
        assert current["article_no"] == "第十七条"
        assert current["article_text"] == NEW_TEXT
        assert current["topic"] == "更新后的要点"
        assert current["effective_date"] == "2099-01-01"
        assert current["corpus_version"] == "2099.12.31"
        assert current["source_url"] == "https://example.test/pipl/17/new"
        assert current["message"]

        # 未被修改的条文仍判为一致
        other = findings["CN-PIPL-23-001"]
        same = await _citation(client, token, review["id"], other["id"])
        assert same["status"] == "same"
        assert same["changed"] is False
        assert same["changes"] == []
        assert same["current"]["article_text"] == same["snapshot"]["law"]["article_text"]
        assert same["current"]["effective_date"] == "2021-11-01"

        # 三格式三模板的旧报告仍读到旧条文与旧版本，不出现任何新版内容
        for fmt in ("md", "docx", "pdf"):
            for template in ("standard", "executive", "audit"):
                text = await _report_text(client, token, review["id"], fmt, template)
                compact = _compact(text)
                assert old_marker in compact, (fmt, template)
                assert "2026.12.2" in compact, (fmt, template)
                assert "2021-11-01" in compact, (fmt, template)
                assert "2099.12.31" not in compact, (fmt, template)
                assert "2099-01-01" not in compact, (fmt, template)
                assert _compact(NEW_TEXT) not in compact, (fmt, template)
                assert "更新后的要点" not in compact, (fmt, template)
    finally:
        _set_article(article, **original)
        await session.commit()


async def test_citation_access_control(client, session, tokens):
    await _ensure_builtin_corpus(session)
    token = tokens["reviewer"]
    _, review = await _completed_review(
        client, token, COMBINED_POLICY, filename="acl-policy.txt"
    )
    finding = review["findings"][0]
    url = f"/api/v1/reviews/{review['id']}/findings/{finding['id']}/citation"

    # 有 review:read 的审计员可读；跨租户不可见；finding/review 不存在为 404
    assert (await client.get(url, headers=auth_header(token))).status_code == 200
    assert (await client.get(url, headers=auth_header(tokens["auditor"]))).status_code == 200
    assert (await client.get(url, headers=auth_header(tokens["outsider"]))).status_code == 404
    missing_finding = await client.get(
        f"/api/v1/reviews/{review['id']}/findings/not-exist/citation",
        headers=auth_header(token),
    )
    assert missing_finding.status_code == 404
    missing_review = await client.get(
        f"/api/v1/reviews/not-exist/findings/{finding['id']}/citation",
        headers=auth_header(token),
    )
    assert missing_review.status_code == 404
    # 登录接口会写 httpOnly Cookie，这里显式带一个无效 Bearer 验证未认证受拒
    unauthorized = await client.get(url, headers=auth_header("not-a-valid-token"))
    assert unauthorized.status_code == 401

    # 没有 review:read 的角色被拒 403
    from idca.domains.auth.service import AuthService

    email = "citation-submitter@idca.local"
    password = "Submitter#12345"
    try:
        await AuthService(session).create_user(
            tenant_id=TENANT_A,
            email=email,
            password=password,
            display_name="submitter",
            role_codes=("submitter",),
        )
    except ValueError:
        pass
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert login.status_code == 200, login.text
    submitter_token = login.json()["data"]["access_token"]
    denied = await client.get(url, headers=auth_header(submitter_token))
    assert denied.status_code == 403


async def test_snapshot_pending_effective_date_shows_pending(client, session, tokens):
    await _ensure_builtin_corpus(session)
    article = await _article(session, "PIPL", "第十七条")
    original = _article_state(article)
    _set_article(article, effective_date="")
    await session.commit()
    try:
        token = tokens["reviewer"]
        _, review = await _completed_review(
            client, token, COMBINED_POLICY, filename="pending-date-policy.txt"
        )
        finding = _by_rule(review)["CN-PIPL-17-001"]
        law = finding["citation_snapshot"]["law"]
        assert law["effective_date"] == ""
        assert law["effective_date_status"] == "pending"
        # 报告不臆造生效日期，明确标「日期待核」
        for template in ("standard", "executive", "audit"):
            markdown = await _report_text(client, token, review["id"], "md", template)
            assert "日期待核" in markdown, template
    finally:
        _set_article(article, **original)
        await session.commit()


async def test_citation_current_unavailable_when_article_missing(
    client, session, tokens
):
    await _ensure_builtin_corpus(session)
    token = tokens["reviewer"]
    _, review = await _completed_review(
        client, token, COMBINED_POLICY, filename="missing-current-policy.txt"
    )
    finding = _by_rule(review)["CN-PIPL-17-001"]

    # 让现行语料里暂时找不到该条文：快照仍可读，但对比明确不可用而不是误报 changed
    article = await _article(session, "PIPL", "第十七条")
    original_no = article.article_no
    # 改成无法解析出条号的占位值：若仍保留「第…条」会被区间/数字回退匹配到
    article.article_no = "测试占位（现行语料暂缺）"
    await session.commit()
    try:
        data = await _citation(client, token, review["id"], finding["id"])
        assert data["snapshot"] == finding["citation_snapshot"]
        assert data["status"] == "current_unavailable"
        assert data["changed"] is None
        assert data["changes"] == []
        assert data["current"]["available"] is False
        assert data["current"]["law_code"] == "PIPL"
        assert data["current"]["article_no"] == "第十七条"
        assert data["current"]["article_text"] == ""
        assert "未找到该条文" in data["current"]["message"]
    finally:
        article.article_no = original_no
        await session.commit()


def test_migration_head_is_knowledge_qa_records():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ["0102_revision_check_amendments"]
    # head 只含索引类迁移（0100 索引卫生、0101 租户时间序），结论引用快照链不变
    head = script.get_revision("0102_revision_check_amendments")
    assert head is not None
    assert head.down_revision == "0101_tenant_time_indexes"
    tenant_time = script.get_revision("0101_tenant_time_indexes")
    assert tenant_time is not None
    assert tenant_time.down_revision == "0100_index_hygiene"
    hygiene = script.get_revision("0100_index_hygiene")
    assert hygiene is not None
    assert hygiene.down_revision == "0099_revision_finding_dispositions"
    revision = script.get_revision("0099_revision_finding_dispositions")
    assert revision is not None
    assert revision.down_revision == "0098_knowledge_qa_records"
    qa_feature = script.get_revision("0098_knowledge_qa_records")
    assert qa_feature is not None
    assert qa_feature.down_revision == "0097_law_impact_notices"
    notice_feature = script.get_revision("0097_law_impact_notices")
    # 0098 / 0097 / 0096 / 0095 / 0094 / 0093 仍在迁移链上：逐项处置、问答记录、
    # 复查提示、修订稿复查确认、复用复查关联、报告冻结与结论引用快照可依次升级
    assert notice_feature is not None
    assert notice_feature.down_revision == "0096_revision_confirmations"
    parent = script.get_revision("0096_revision_confirmations")
    assert parent is not None
    assert parent.down_revision == "0095_revision_checks"
    grandparent = script.get_revision("0095_revision_checks")
    assert grandparent is not None
    assert grandparent.down_revision == "0094_report_snapshots"
    great_grandparent = script.get_revision("0094_report_snapshots")
    assert great_grandparent is not None
    assert great_grandparent.down_revision == "0093_review_citation_snapshot"
    oldest = script.get_revision("0093_review_citation_snapshot")
    assert oldest is not None
    assert oldest.down_revision == "0092_data_integrity"


def test_snapshot_builder_missing_date_and_law_code():
    rule = SimpleNamespace(
        id="R-1",
        name="示例规则",
        category="告知与同意",
        severity="high",
        law="中华人民共和国个人信息保护法",
        law_code=None,
        article="第十七条",
        suggestion="补充告知",
    )
    document = SimpleNamespace(
        id="doc-1", filename="a.txt", sha256="0" * 64, page_count=3
    )
    article = SimpleNamespace(
        law_code="PIPL",
        law_name="中华人民共和国个人信息保护法",
        article_no="第十七条",
        topic="要点",
        content="条文正文",
        effective_date="",
        source_url="https://example.test/pipl",
        corpus_version="2026.12.2",
    )
    common = {
        "document": document,
        "rule_set_version": "v1",
        "captured_at": "2026-12-30T00:00:00+00:00",
    }

    # 规则未写 law_code 时按法规名称反查；施行日期缺失留空并标记 pending
    snapshot = build_citation_snapshot(rule, law_code="PIPL", articles=[article], **common)
    assert snapshot["law"]["law_code"] == "PIPL"
    assert snapshot["law"]["snapshot_status"] == "captured"
    assert snapshot["law"]["article_text"] == "条文正文"
    assert snapshot["law"]["effective_date"] == ""
    assert snapshot["law"]["effective_date_status"] == "pending"

    not_indexed = build_citation_snapshot(rule, law_code="PIPL", articles=[], **common)
    assert not_indexed["law"]["snapshot_status"] == "article_not_indexed"
    assert not_indexed["law"]["article_text"] == ""
    assert not_indexed["law"]["effective_date_status"] == "pending"

    missing_code = build_citation_snapshot(rule, law_code="", articles=[], **common)
    assert missing_code["law"]["law_code"] == ""
    assert missing_code["law"]["snapshot_status"] == "law_code_missing"
    assert missing_code["law"]["law_name"] == rule.law
    assert missing_code["law"]["article_no"] == rule.article

    # 法规名称 → 法规代码复用 law.updates，且不产生循环导入
    assert resolve_rule_law_code(rule) == "PIPL"
    assert (
        resolve_rule_law_code(SimpleNamespace(law_code="dsl", law="中华人民共和国数据安全法"))
        == "DSL"
    )
    assert resolve_rule_law_code(SimpleNamespace(law_code=None, law="某未知法规")) == ""


def test_pending_date_and_unindexed_text_in_offline_reports():
    def finding(snapshot: dict) -> SimpleNamespace:
        return SimpleNamespace(
            rule_id="CN-PIPL-17-001",
            rule_name="未告知处理目的",
            category="告知与同意",
            severity="high",
            law="中华人民共和国个人信息保护法",
            article="第十七条",
            law_code="PIPL",
            citation_snapshot=snapshot,
            source="rule",
            conflict=False,
            semantic_reason="",
            suggestion="补充告知",
            status="pending",
            decision_note="",
            decided_by="",
            evidences=[SimpleNamespace(quote="我们会收集您的姓名与手机号。")],
        )

    review = SimpleNamespace(
        id="review-offline",
        tenant_id="tenant-offline",
        document_filename="offline.txt",
        rule_set_version="v1",
        semantic_status="disabled",
        document_profile={"scope": "full", "sections": ["notice"], "labels": []},
        findings=[],
    )

    pending = finding(
        {
            "schema": CITATION_SCHEMA,
            "law": {
                "law_code": "PIPL",
                "law_name": "中华人民共和国个人信息保护法",
                "article_no": "第十七条",
                "article_text": "旧条文正文",
                "corpus_version": "2026.12.2",
                "effective_date": "",
                "effective_date_status": "pending",
                "source_url": "https://example.test/pipl",
                "snapshot_status": "captured",
            },
        }
    )
    review.findings = [pending]
    assert "日期待核" in citation_meta(pending)
    for template in ("standard", "executive", "audit"):
        markdown = build_markdown(review, template=template, branding=ReportBranding())
        assert "旧条文正文" in markdown, template
        assert "日期待核" in markdown, template
        assert "2026.12.2" in markdown, template
        assert "https://example.test/pipl" in markdown, template
    docx = build_docx(review, template="standard", branding=ReportBranding())
    document = DocxDocument(BytesIO(docx))
    docx_text = "\n".join(paragraph.text for paragraph in document.paragraphs)
    assert "日期待核" in docx_text
    assert "旧条文正文" in docx_text

    unindexed = finding(
        {
            "schema": CITATION_SCHEMA,
            "law": {
                "law_code": "PIPL",
                "law_name": "中华人民共和国个人信息保护法",
                "article_no": "第十七条",
                "article_text": "",
                "effective_date": "",
                "effective_date_status": "pending",
                "snapshot_status": "article_not_indexed",
            },
        }
    )
    review.findings = [unindexed]
    markdown = build_markdown(review, template="standard", branding=ReportBranding())
    assert "未收录该条文" in markdown
    assert "审查时条文原文" not in markdown
    assert "未收录该条文" in citation_compact_line(unindexed)
