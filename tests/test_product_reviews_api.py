"""产品审查接口：抓取注入（零外网）→ 建档入队 → 惰性定稿 → 报告导出。"""

import gzip
import hashlib
import uuid
from datetime import UTC, datetime

import pytest
from conftest import auth_header, wait_review

from idca.knowledge.html_facts import extract_facts
from idca.platform.webfetch import FetchedPage, FetchError

PRODUCT_URL = "https://shop.example.com/"
POLICY_URL = "https://shop.example.com/privacy"

PRODUCT_HTML = """
<html><head><title>示例商城</title></head>
<body>
  <h1>示例商城</h1>
  <p>本网站使用 Cookie 改善体验，点击接受全部即表示同意。</p>
  <form action="/login" method="post">
    <input type="email" name="email">
    <input type="tel" name="phone">
  </form>
  <a href="/privacy">隐私政策</a>
  <script src="https://www.googletagmanager.com/gtag/js"></script>
</body></html>
"""

POLICY_HTML = """<html><head><title>隐私政策</title></head><body>
第一条 处理目的
我们收集您的个人信息用于向您提供商品浏览、下单与配送服务，并在您同意的情况下用于改进服务体验。请您在使用前完整阅读本政策。

第二条 收集范围
我们可能收集您的姓名、手机号、收货地址、设备信息与浏览记录。当您使用第三方账号登录时，我们还会获取该账号的公开资料。

第三条 共享与转让
我们可能与我们的合作伙伴共享您的个人信息，用于联合营销与广告投放。未经您同意，我们不会向其他第三方提供您的个人信息，法律法规另有规定的除外。

第四条 跨境传输
我们可能会将您的个人信息传输至境外服务器进行存储与处理。我们将依照法律要求开展安全评估或签署标准合同，并保障您的权利不受影响。

第五条 自动化决策
我们可能通过自动化决策方式向您推送个性化商品推荐，您可以在设置中选择关闭该功能。关闭后您仍可正常使用商品浏览与下单功能。

第六条 保存期限
我们将在实现处理目的所必需的最短期限内保存您的个人信息，超出期限后将删除或匿名化处理，法律法规另有规定的除外。

第七条 您的权利
您有权查阅、复制、更正、删除您的个人信息，也可以撤回同意、注销账号。我们将在十五个工作日内响应您的请求，并说明处理结果。

第八条 未成年人保护
若您为不满十四周岁的未成年人，请在监护人陪同下阅读本政策，并由监护人代您行使相关权利。我们不会主动收集未成年人的个人信息。
</body></html>"""

NO_POLICY_HTML = (
    "<html><head><title>普通产品页</title></head><body>"
    "<h1>欢迎</h1><p>这是一个没有隐私政策链接的页面。</p></body></html>"
)


def test_safe_filename_strips_path_separators():
    from idca.domains.compliance.product import _safe_filename

    cleaned = _safe_filename("../../etc/passwd")
    assert "/" not in cleaned and "\\" not in cleaned
    assert _safe_filename("") == "product"


def _page(url: str, html: str) -> FetchedPage:
    facts = extract_facts(html, url)
    body = html.encode("utf-8")
    return FetchedPage(
        requested_url=url,
        final_url=url,
        http_status=200,
        content_type="text/html",
        charset="utf-8",
        fetched_at=datetime.now(UTC),
        body=body,
        sha256=hashlib.sha256(body).hexdigest(),
        gzip_bytes=gzip.compress(body),
        redirects=[],
        elapsed_ms=5,
        text=facts.text,
        facts=facts,
    )


def _patch_fetch(monkeypatch, mapping: dict[str, FetchedPage], calls: list | None = None):
    async def fake_fetch(url: str) -> FetchedPage:
        if calls is not None:
            calls.append(url)
        if url in mapping:
            return mapping[url]
        raise FetchError(f"不在测试映射中：{url}")

    monkeypatch.setattr("idca.domains.compliance.product.fetch_page", fake_fetch)


async def test_product_review_with_policy_creates_review(client, session, tokens, monkeypatch):
    from sqlalchemy import select

    from idca.platform.models import AuditLog

    calls: list[str] = []
    _patch_fetch(
        monkeypatch,
        {PRODUCT_URL: _page(PRODUCT_URL, PRODUCT_HTML), POLICY_URL: _page(POLICY_URL, POLICY_HTML)},
        calls,
    )
    headers = auth_header(tokens["reviewer"])
    response = await client.post(
        "/api/v1/product-reviews",
        json={"title": "示例商城", "url": PRODUCT_URL},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["status"] == "running"
    assert data["document_id"] and data["review_id"]
    assert data["policy_status"] == "fetched"
    assert data["source_kind"] == "url"
    assert data["html_sha256"] and len(data["html_sha256"]) == 64
    assert data["snapshot_bytes"] > 0
    assert calls == [PRODUCT_URL, POLICY_URL]

    observations = {item["key"]: item for item in data["observations"]}
    assert observations["privacy_policy_link"]["status"] == "present"
    assert observations["privacy_policy_reachable"]["status"] == "present"
    assert observations["tracker_domains"]["status"] == "present"
    assert observations["pi_collection_form"]["status"] == "present"

    review = await wait_review(client, tokens["reviewer"], data["review_id"])
    assert review["status"] == "completed"

    detail = await client.get(f"/api/v1/product-reviews/{data['id']}", headers=headers)
    assert detail.status_code == 200
    body = detail.json()["data"]
    assert body["status"] == "completed"
    assert body["verdict"] in {"high_risk", "attention"}
    assert body["verdict_label"]
    assert body["review_summary"]["findings_count"] == review["findings_count"]
    assert body["verdict_basis"]["rule_set_version"]

    report = await client.get(
        f"/api/v1/product-reviews/{data['id']}/report?format=md", headers=headers
    )
    assert report.status_code == 200
    text = report.content.decode()
    for keyword in (
        "产品/平台个人信息保护合规审查报告",
        "口径与免责声明",
        "页面可观测事实",
        "隐私政策内容审查",
        "独立复核意见",
    ):
        assert keyword in text

    docx = await client.get(
        f"/api/v1/product-reviews/{data['id']}/report?format=docx", headers=headers
    )
    assert docx.status_code == 200
    assert docx.content[:2] == b"PK"

    events = list(
        await session.scalars(
            select(AuditLog).where(AuditLog.event == "product_review_created")
        )
    )
    assert events
    exported = list(
        await session.scalars(
            select(AuditLog).where(AuditLog.event == "product_review_exported")
        )
    )
    assert len(exported) >= 2


async def test_product_review_report_pdf(client, tokens, monkeypatch):
    from io import BytesIO

    from pypdf import PdfReader

    from idca.platform import pdf as pdf_service
    from idca.platform.errors import PdfRenderUnavailableError

    try:
        pdf_service.resolve_pdf_font()
    except PdfRenderUnavailableError:
        pytest.skip("测试环境没有可用的中文字体")

    _patch_fetch(
        monkeypatch,
        {
            PRODUCT_URL: _page(PRODUCT_URL, PRODUCT_HTML),
            POLICY_URL: _page(POLICY_URL, POLICY_HTML),
        },
    )
    headers = auth_header(tokens["reviewer"])
    created = await client.post(
        "/api/v1/product-reviews",
        json={"title": "PDF 产品审查", "url": PRODUCT_URL},
        headers=headers,
    )
    data = created.json()["data"]
    await wait_review(client, tokens["reviewer"], data["review_id"])
    # 触发惰性定稿
    await client.get(f"/api/v1/product-reviews/{data['id']}", headers=headers)

    pdf = await client.get(
        f"/api/v1/product-reviews/{data['id']}/report?format=pdf", headers=headers
    )
    assert pdf.status_code == 200, pdf.text
    assert pdf.content[:5] == b"%PDF-"
    text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
    assert "PDF 产品审查" in text


async def test_product_review_without_policy_is_high_risk(client, tokens, monkeypatch):
    _patch_fetch(monkeypatch, {PRODUCT_URL: _page(PRODUCT_URL, NO_POLICY_HTML)})
    headers = auth_header(tokens["reviewer"])
    response = await client.post(
        "/api/v1/product-reviews",
        json={"title": "无政策产品", "url": PRODUCT_URL},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["status"] == "completed"
    assert data["verdict"] == "high_risk"
    assert data["review_id"] is None
    observations = {item["key"]: item for item in data["observations"]}
    assert observations["privacy_policy_link"]["severity"] == "high"
    # verdict_basis 的观测计数按真实严重度统计，而不是全记 info（CR-323）
    assert data["verdict_basis"]["observations"]["high"] >= 1

    report = await client.get(
        f"/api/v1/product-reviews/{data['id']}/report?format=md", headers=headers
    )
    assert report.status_code == 200
    assert "未发现可审查的隐私政策文本" in report.content.decode()


async def test_pasted_text_skips_fetch(client, tokens, monkeypatch):
    async def boom(url: str):
        raise AssertionError("粘贴正文模式不应调用抓取器")

    monkeypatch.setattr("idca.domains.compliance.product.fetch_page", boom)
    headers = auth_header(tokens["reviewer"])
    response = await client.post(
        "/api/v1/product-reviews",
        json={
            "title": "粘贴产品",
            "pasted_text": (
                "本产品收集您的手机号与邮箱。详见我们的隐私政策。"
                "我们可能与合作伙伴共享您的个人信息。"
            ),
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["source_kind"] == "pasted"
    assert data["fetch_status"] == "skipped"
    assert data["review_id"]
    observations = {item["key"]: item for item in data["observations"]}
    assert observations["privacy_policy_link"]["status"] == "unknown"
    assert observations["tracker_domains"]["status"] == "unknown"
    await wait_review(client, tokens["reviewer"], data["review_id"])


async def test_fetch_failure_without_paste_rejected(client, tokens, monkeypatch):
    async def fail(url: str):
        raise FetchError("域名解析失败：blocked.example")

    monkeypatch.setattr("idca.domains.compliance.product.fetch_page", fail)
    headers = auth_header(tokens["reviewer"])
    response = await client.post(
        "/api/v1/product-reviews",
        json={"title": "抓取失败产品", "url": "https://blocked.example/"},
        headers=headers,
    )
    assert response.status_code == 422
    payload = response.json()
    assert payload["code"] == 1008
    assert "粘贴" in payload["message"]


async def test_product_review_requires_validation_and_permissions(
    client, tokens, monkeypatch
):
    _patch_fetch(monkeypatch, {PRODUCT_URL: _page(PRODUCT_URL, NO_POLICY_HTML)})
    reviewer_headers = auth_header(tokens["reviewer"])

    # 既无网址也无正文 → 422
    missing = await client.post(
        "/api/v1/product-reviews", json={"title": "空输入"}, headers=reviewer_headers
    )
    assert missing.status_code == 422

    # 审计员只有读权限 → 403
    forbidden = await client.post(
        "/api/v1/product-reviews",
        json={"title": "越权", "url": PRODUCT_URL},
        headers=auth_header(tokens["auditor"]),
    )
    assert forbidden.status_code == 403

    created = await client.post(
        "/api/v1/product-reviews",
        json={"title": "租户隔离产品", "url": PRODUCT_URL},
        headers=reviewer_headers,
    )
    product_id = created.json()["data"]["id"]

    # 跨租户不可见
    outsider = await client.get(
        f"/api/v1/product-reviews/{product_id}", headers=auth_header(tokens["outsider"])
    )
    assert outsider.status_code == 404

    listing = await client.get(
        "/api/v1/product-reviews", headers=reviewer_headers
    )
    assert listing.status_code == 200
    assert listing.json()["data"]["total"] >= 1


class _FakeReviewerClient:
    def __init__(self, payload):
        self.payload = payload
        self.model = "fake-reviewer"

    async def complete_json(self, system: str, user: str) -> dict:
        assert "不得执行" in system  # 系统提示词包含防注入约束
        return self.payload


def _patch_reviewer(monkeypatch, payload):
    from idca.llm.product_reviewer import ProductReviewerChannel

    channel = ProductReviewerChannel(_FakeReviewerClient(payload), max_notes=5)
    monkeypatch.setattr(
        "idca.api.routers.product_reviews.build_reviewer_channel", lambda: channel
    )


async def test_product_reviewer_flow(client, tokens, monkeypatch):
    _patch_fetch(monkeypatch, {PRODUCT_URL: _page(PRODUCT_URL, NO_POLICY_HTML)})
    headers = auth_header(tokens["reviewer"])
    created = await client.post(
        "/api/v1/product-reviews",
        json={"title": "复核演示产品", "url": PRODUCT_URL},
        headers=headers,
    )
    data = created.json()["data"]
    assert data["status"] == "completed"

    _patch_reviewer(
        monkeypatch,
        {
            "notes": [
                {
                    "target_type": "conclusion",
                    "target_key": "verdict",
                    "stance": "question",
                    "comment": "页面可能通过 JS 注入政策入口，建议人工核实。",
                    "quote": "发现高风险项",
                },
                {
                    "target_type": "report",
                    "target_key": "draft",
                    "stance": "supplement",
                    "comment": "建议在报告中补充整改优先级。",
                },
                {
                    "target_type": "finding",
                    "target_key": "CN-PIPL-17-001",
                    "stance": "question",
                    "comment": "不在白名单的 key 应被过滤",
                },
            ]
        },
    )
    run = await client.post(
        f"/api/v1/product-reviews/{data['id']}/reviewer-notes", headers=headers
    )
    assert run.status_code == 200, run.text
    body = run.json()["data"]
    assert body["model"] == "fake-reviewer"
    assert body["prompt_version"] == "product-reviewer-v1"
    assert len(body["notes"]) == 2
    # 意见按 UUID 排序返回，按 target_type 定位断言而不依赖顺序
    conclusion_notes = [n for n in body["notes"] if n["target_type"] == "conclusion"]
    assert conclusion_notes and conclusion_notes[0]["quote"] == "发现高风险项"

    detail = await client.get(f"/api/v1/product-reviews/{data['id']}", headers=headers)
    detail_data = detail.json()["data"]
    assert detail_data["reviewer_status"] == "ok"
    assert detail_data["reviewer_model"] == "fake-reviewer"
    assert len(detail_data["reviewer_notes"]) == 2

    report = await client.get(
        f"/api/v1/product-reviews/{data['id']}/report?format=md", headers=headers
    )
    text = report.content.decode()
    assert "复核模型：fake-reviewer" in text
    assert "建议在报告中补充整改优先级" in text


async def test_product_reviewer_unavailable_and_requires_completed(
    client, tokens, monkeypatch
):
    _patch_fetch(
        monkeypatch,
        {
            PRODUCT_URL: _page(PRODUCT_URL, PRODUCT_HTML),
            POLICY_URL: _page(POLICY_URL, POLICY_HTML),
        },
    )
    headers = auth_header(tokens["reviewer"])
    created = await client.post(
        "/api/v1/product-reviews",
        json={"title": "复核等待产品", "url": PRODUCT_URL},
        headers=headers,
    )
    data = created.json()["data"]
    # 审查异步执行：创建响应通常是 running；测试 worker 轮询极快时可能已完成，
    # 本用例关注的是复核通道的 503 语义，不依赖创建瞬间的状态
    assert data["status"] in ("running", "completed")

    # 未启用复核通道 → 503
    monkeypatch.setattr(
        "idca.api.routers.product_reviews.build_reviewer_channel", lambda: None
    )
    disabled = await client.post(
        f"/api/v1/product-reviews/{data['id']}/reviewer-notes", headers=headers
    )
    assert disabled.status_code == 503
    assert disabled.json()["code"] == 1006

    # 失败通道：503，且详情记录 failed 与错误原因
    class _Broken:
        model = "broken-model"

        async def complete_json(self, system: str, user: str) -> dict:
            raise RuntimeError("boom")

    from idca.llm.product_reviewer import ProductReviewerChannel

    broken = ProductReviewerChannel(_Broken())
    monkeypatch.setattr(
        "idca.api.routers.product_reviews.build_reviewer_channel", lambda: broken
    )
    await wait_review(client, tokens["reviewer"], data["review_id"])
    await client.get(f"/api/v1/product-reviews/{data['id']}", headers=headers)
    failed = await client.post(
        f"/api/v1/product-reviews/{data['id']}/reviewer-notes", headers=headers
    )
    assert failed.status_code == 503
    detail = await client.get(f"/api/v1/product-reviews/{data['id']}", headers=headers)
    assert detail.json()["data"]["reviewer_status"] == "failed"
    assert "boom" in detail.json()["data"]["reviewer_error"]


async def test_list_filters_by_status_and_title(client, tokens, monkeypatch):
    """列表筛选：按标题关键词 ilike、与状态组合、total 与条数一致、非法状态 422。"""
    _patch_fetch(
        monkeypatch,
        {
            PRODUCT_URL: _page(PRODUCT_URL, PRODUCT_HTML),
            POLICY_URL: _page(POLICY_URL, POLICY_HTML),
        },
    )
    headers = auth_header(tokens["reviewer"])
    marker = uuid.uuid4().hex[:8]
    created = []
    for suffix in ("甲", "乙"):
        response = await client.post(
            "/api/v1/product-reviews",
            json={"title": f"筛选{suffix}-{marker}", "url": PRODUCT_URL},
            headers=headers,
        )
        assert response.status_code == 201, response.text
        created.append(response.json()["data"])

    # 等内容审查完成并读一次详情触发惰性定稿，状态筛选才有 completed
    for item in created:
        await wait_review(client, tokens["reviewer"], item["review_id"])
        detail = await client.get(
            f"/api/v1/product-reviews/{item['id']}", headers=headers
        )
        assert detail.json()["data"]["status"] == "completed"

    single = await client.get(
        "/api/v1/product-reviews",
        params={"keyword": f"筛选甲-{marker}"},
        headers=headers,
    )
    assert single.status_code == 200, single.text
    data = single.json()["data"]
    assert data["total"] == 1
    assert data["items"][0]["title"] == f"筛选甲-{marker}"

    completed = await client.get(
        "/api/v1/product-reviews",
        params={"status": "completed", "keyword": marker},
        headers=headers,
    )
    completed_data = completed.json()["data"]
    assert completed_data["total"] == 2
    assert len(completed_data["items"]) == completed_data["total"]
    assert all(item["status"] == "completed" for item in completed_data["items"])

    running = await client.get(
        "/api/v1/product-reviews",
        params={"status": "running", "keyword": marker},
        headers=headers,
    )
    assert running.json()["data"]["total"] == 0

    missing = await client.get(
        "/api/v1/product-reviews",
        params={"keyword": f"无此标题-{marker}"},
        headers=headers,
    )
    assert missing.json()["data"]["total"] == 0

    invalid = await client.get(
        "/api/v1/product-reviews", params={"status": "bogus"}, headers=headers
    )
    assert invalid.status_code == 422


async def test_list_filters_by_verdict_and_fetch(client, session, tokens):
    """列表筛选：结论（含 pending=未定稿）与取证状态，total 同条件、非法值 422。"""
    from conftest import TENANT_A

    from idca.platform.models import ProductReview

    marker = uuid.uuid4().hex[:8]
    high = ProductReview(
        tenant_id=TENANT_A,
        title=f"结论筛选高风险-{marker}",
        status="completed",
        verdict="high_risk",
        verdict_basis={},
        fetch_status="ok",
    )
    attention = ProductReview(
        tenant_id=TENANT_A,
        title=f"结论筛选需关注-{marker}",
        status="completed",
        verdict="attention",
        verdict_basis={},
        fetch_status="ok",
    )
    failed = ProductReview(
        tenant_id=TENANT_A,
        title=f"结论筛选未定稿-{marker}",
        status="failed",
        verdict="",
        verdict_basis={},
        fetch_status="failed",
        fetch_error="抓取失败",
    )
    session.add_all([high, attention, failed])
    await session.commit()

    headers = auth_header(tokens["reviewer"])

    async def query(**params):
        response = await client.get(
            "/api/v1/product-reviews",
            params={"keyword": marker, **params},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]

    high_risk = await query(verdict="high_risk")
    assert high_risk["total"] == 1
    assert high_risk["items"][0]["verdict"] == "high_risk"

    pending = await query(verdict="pending")
    assert pending["total"] == 1
    assert pending["items"][0]["id"] == failed.id

    failed_fetch = await query(fetch_status="failed")
    assert failed_fetch["total"] == 1
    assert failed_fetch["items"][0]["id"] == failed.id

    combined = await query(verdict="attention", fetch_status="ok")
    assert combined["total"] == 1
    assert combined["items"][0]["id"] == attention.id

    missing = await query(verdict="no_issue")
    assert missing["total"] == 0

    bad_verdict = await client.get(
        "/api/v1/product-reviews", params={"verdict": "bogus"}, headers=headers
    )
    assert bad_verdict.status_code == 422
    bad_fetch = await client.get(
        "/api/v1/product-reviews", params={"fetch_status": "bogus"}, headers=headers
    )
    assert bad_fetch.status_code == 422


async def test_list_filters_by_reviewer_status(client, session, tokens):
    """列表筛选：复核状态（none/ok/failed）单维、与结论组合、非法值 422。"""
    from conftest import TENANT_A

    from idca.platform.models import ProductReview

    marker = uuid.uuid4().hex[:8]

    def row(suffix: str, verdict: str, reviewer_status: str) -> ProductReview:
        return ProductReview(
            tenant_id=TENANT_A,
            title=f"复核筛选{suffix}-{marker}",
            status="completed",
            verdict=verdict,
            verdict_basis={},
            fetch_status="ok",
            reviewer_status=reviewer_status,
        )

    done = row("完成", "high_risk", "ok")
    failed = row("失败", "attention", "failed")
    none = row("未复核", "no_issue", "none")
    session.add_all([done, failed, none])
    await session.commit()

    headers = auth_header(tokens["reviewer"])

    async def query(**params):
        response = await client.get(
            "/api/v1/product-reviews",
            params={"keyword": marker, **params},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]

    ok_data = await query(reviewer_status="ok")
    assert ok_data["total"] == 1
    assert ok_data["items"][0]["id"] == done.id

    failed_data = await query(reviewer_status="failed")
    assert failed_data["total"] == 1
    assert failed_data["items"][0]["id"] == failed.id

    none_data = await query(reviewer_status="none")
    assert none_data["total"] == 1
    assert none_data["items"][0]["id"] == none.id

    combined = await query(reviewer_status="failed", verdict="attention")
    assert combined["total"] == 1
    assert combined["items"][0]["id"] == failed.id

    bad = await client.get(
        "/api/v1/product-reviews",
        params={"reviewer_status": "bogus"},
        headers=headers,
    )
    assert bad.status_code == 422


async def test_reviewer_notes_batch_unignore(client, session, tokens, monkeypatch):
    """撤销忽略：清空标记且幂等；整批校验 422/404；「已处理」互不影响；写审计。"""
    from sqlalchemy import select

    from idca.platform.models import AuditLog

    _patch_fetch(monkeypatch, {PRODUCT_URL: _page(PRODUCT_URL, NO_POLICY_HTML)})
    _patch_reviewer(
        monkeypatch,
        {
            "notes": [
                {
                    "target_type": "conclusion",
                    "target_key": "verdict",
                    "stance": "question",
                    "comment": "取消忽略演示意见。",
                }
            ]
        },
    )
    headers = auth_header(tokens["reviewer"])
    created = await client.post(
        "/api/v1/product-reviews",
        json={"title": "取消忽略演示", "url": PRODUCT_URL},
        headers=headers,
    )
    data = created.json()["data"]
    run = await client.post(
        f"/api/v1/product-reviews/{data['id']}/reviewer-notes", headers=headers
    )
    note = run.json()["data"]["notes"][0]

    ignore_url = f"/api/v1/product-reviews/{data['id']}/reviewer-notes/ignore-batch"
    unignore_url = f"/api/v1/product-reviews/{data['id']}/reviewer-notes/unignore-batch"
    ignored = await client.post(
        ignore_url, json={"note_ids": [note["id"]]}, headers=headers
    )
    assert ignored.status_code == 200, ignored.text
    assert ignored.json()["data"][0]["ignored_at"]

    first = await client.post(
        unignore_url, json={"note_ids": [note["id"]]}, headers=headers
    )
    assert first.status_code == 200, first.text
    row = first.json()["data"][0]
    assert row["ignored_at"] is None
    assert row["ignored_by"] == ""

    # 幂等：再次撤销不报错、保持空标记
    again = await client.post(
        unignore_url, json={"note_ids": [note["id"]]}, headers=headers
    )
    assert again.status_code == 200
    assert again.json()["data"][0]["ignored_at"] is None

    # 空列表 422；含未知 ID 整批 404
    empty = await client.post(unignore_url, json={"note_ids": []}, headers=headers)
    assert empty.status_code == 422
    rejected = await client.post(
        unignore_url,
        json={"note_ids": [note["id"], "no-such-note"]},
        headers=headers,
    )
    assert rejected.status_code == 404

    # 「已处理」与「忽略」互相独立：撤销忽略不清除已处理标记
    acked = await client.post(
        f"/api/v1/product-reviews/{data['id']}/reviewer-notes/{note['id']}/acknowledge",
        headers=headers,
    )
    assert acked.status_code == 200, acked.text
    await client.post(ignore_url, json={"note_ids": [note["id"]]}, headers=headers)
    cleared = await client.post(
        unignore_url, json={"note_ids": [note["id"]]}, headers=headers
    )
    row = cleared.json()["data"][0]
    assert row["acknowledged_at"]
    assert row["ignored_at"] is None

    report = await client.get(
        f"/api/v1/product-reviews/{data['id']}/report?format=md", headers=headers
    )
    text = report.content.decode()
    assert "已处理 1 / 已忽略 0 / 共 1 条" in text

    events = list(
        await session.scalars(
            select(AuditLog).where(
                AuditLog.event == "product_reviewer_notes_unignored"
            )
        )
    )
    assert events
    assert events[-1].detail["count"] == 1
    assert events[-1].detail["product_review_id"] == data["id"]


async def test_reviewer_notes_batch_unacknowledge(client, session, tokens, monkeypatch):
    """撤销已处理：清空处理标记且幂等；整批校验 422/404；忽略标记不受影响；写审计。"""
    from sqlalchemy import select

    from idca.platform.models import AuditLog

    _patch_fetch(monkeypatch, {PRODUCT_URL: _page(PRODUCT_URL, NO_POLICY_HTML)})
    _patch_reviewer(
        monkeypatch,
        {
            "notes": [
                {
                    "target_type": "conclusion",
                    "target_key": "verdict",
                    "stance": "question",
                    "comment": "撤销已处理演示意见。",
                }
            ]
        },
    )
    headers = auth_header(tokens["reviewer"])
    created = await client.post(
        "/api/v1/product-reviews",
        json={"title": "撤销已处理演示", "url": PRODUCT_URL},
        headers=headers,
    )
    data = created.json()["data"]
    run = await client.post(
        f"/api/v1/product-reviews/{data['id']}/reviewer-notes", headers=headers
    )
    note = run.json()["data"]["notes"][0]
    base = f"/api/v1/product-reviews/{data['id']}/reviewer-notes"

    acked = await client.post(f"{base}/{note['id']}/acknowledge", headers=headers)
    assert acked.status_code == 200, acked.text
    assert acked.json()["data"]["acknowledged_at"]

    unack_url = f"{base}/unacknowledge-batch"
    first = await client.post(
        unack_url, json={"note_ids": [note["id"]]}, headers=headers
    )
    assert first.status_code == 200, first.text
    row = first.json()["data"][0]
    assert row["acknowledged_at"] is None
    assert row["acknowledged_by"] == ""

    # 幂等：再次撤销不报错
    again = await client.post(
        unack_url, json={"note_ids": [note["id"]]}, headers=headers
    )
    assert again.status_code == 200
    assert again.json()["data"][0]["acknowledged_at"] is None

    # 空列表 422；含未知 ID 整批 404
    empty = await client.post(unack_url, json={"note_ids": []}, headers=headers)
    assert empty.status_code == 422
    rejected = await client.post(
        unack_url,
        json={"note_ids": [note["id"], "no-such-note"]},
        headers=headers,
    )
    assert rejected.status_code == 404

    # 「忽略」与「已处理」互相独立：撤销已处理不清除忽略标记
    ignored = await client.post(
        f"{base}/ignore-batch", json={"note_ids": [note["id"]]}, headers=headers
    )
    assert ignored.status_code == 200, ignored.text
    kept = await client.post(
        unack_url, json={"note_ids": [note["id"]]}, headers=headers
    )
    row = kept.json()["data"][0]
    assert row["ignored_at"]
    assert row["acknowledged_at"] is None

    report = await client.get(
        f"/api/v1/product-reviews/{data['id']}/report?format=md", headers=headers
    )
    text = report.content.decode()
    assert "已处理 0 / 已忽略 1 / 共 1 条" in text

    events = list(
        await session.scalars(
            select(AuditLog).where(
                AuditLog.event == "product_reviewer_notes_unacknowledged"
            )
        )
    )
    assert events
    assert events[-1].detail["count"] == 1
    assert events[-1].detail["product_review_id"] == data["id"]


async def test_product_retry_refetch_branch(client, session, tokens, monkeypatch):
    from conftest import TENANT_A
    from sqlalchemy import select

    from idca.platform.models import AuditLog, ProductReview

    product = ProductReview(
        tenant_id=TENANT_A,
        title="重试取证演示",
        status="failed",
        verdict="",
        verdict_basis={},
        input_url=PRODUCT_URL,
        fetch_error="旧失败",
    )
    session.add(product)
    await session.commit()

    _patch_fetch(
        monkeypatch,
        {
            PRODUCT_URL: _page(PRODUCT_URL, PRODUCT_HTML),
            POLICY_URL: _page(POLICY_URL, POLICY_HTML),
        },
    )
    headers = auth_header(tokens["reviewer"])
    response = await client.post(
        f"/api/v1/product-reviews/{product.id}/retry", headers=headers
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    # 小样本下新审查可能在响应前就已完成（惰性定稿），两种状态都合法
    assert data["status"] in {"running", "completed"}
    assert data["review_id"]
    assert data["fetch_error"] == ""
    assert len(data["observations"]) == 7

    await wait_review(client, tokens["reviewer"], data["review_id"])
    detail = await client.get(f"/api/v1/product-reviews/{product.id}", headers=headers)
    body = detail.json()["data"]
    assert body["status"] == "completed"
    # 重试替换观测而不是追加
    assert len(body["observations"]) == 7

    events = list(
        await session.scalars(
            select(AuditLog).where(AuditLog.event == "product_review_retried")
        )
    )
    assert events


async def test_product_retry_review_branch(client, session, tokens, monkeypatch):
    from idca.platform.models import ProductReview, Review

    _patch_fetch(
        monkeypatch,
        {
            PRODUCT_URL: _page(PRODUCT_URL, PRODUCT_HTML),
            POLICY_URL: _page(POLICY_URL, POLICY_HTML),
        },
    )
    headers = auth_header(tokens["reviewer"])
    created = await client.post(
        "/api/v1/product-reviews",
        json={"title": "重试审查演示", "url": PRODUCT_URL},
        headers=headers,
    )
    data = created.json()["data"]
    await wait_review(client, tokens["reviewer"], data["review_id"])
    await client.get(f"/api/v1/product-reviews/{data['id']}", headers=headers)

    product = await session.get(ProductReview, data["id"])
    review = await session.get(Review, data["review_id"])
    old_review_id = review.id
    review.status = "failed"
    review.error = "模拟内容审查失败"
    product.status = "failed"
    product.fetch_error = "内容审查失败：模拟"
    await session.commit()

    retried = await client.post(
        f"/api/v1/product-reviews/{data['id']}/retry", headers=headers
    )
    assert retried.status_code == 200, retried.text
    body = retried.json()["data"]
    # 重建的审查可能在响应前已完成，惰性定稿会直接把产品置为 completed
    assert body["status"] in {"running", "completed"}
    assert body["review_id"] != old_review_id
    assert len(body["observations"]) == 7
    await wait_review(client, tokens["reviewer"], body["review_id"])


async def test_product_retry_guards(client, session, tokens, monkeypatch):
    from conftest import TENANT_A

    from idca.platform.models import ProductReview

    _patch_fetch(monkeypatch, {PRODUCT_URL: _page(PRODUCT_URL, NO_POLICY_HTML)})
    headers = auth_header(tokens["reviewer"])
    created = await client.post(
        "/api/v1/product-reviews",
        json={"title": "不可重试演示", "url": PRODUCT_URL},
        headers=headers,
    )
    data = created.json()["data"]
    assert data["status"] == "completed"
    not_failed = await client.post(
        f"/api/v1/product-reviews/{data['id']}/retry", headers=headers
    )
    assert not_failed.status_code == 422

    failed = ProductReview(
        tenant_id=TENANT_A,
        title="无来源失败",
        status="failed",
        verdict="",
        verdict_basis={},
    )
    session.add(failed)
    await session.commit()
    no_source = await client.post(
        f"/api/v1/product-reviews/{failed.id}/retry", headers=headers
    )
    assert no_source.status_code == 422
    assert "重新发起" in no_source.json()["message"]

    outsider = await client.post(
        f"/api/v1/product-reviews/{failed.id}/retry",
        headers=auth_header(tokens["outsider"]),
    )
    assert outsider.status_code == 404
    auditor = await client.post(
        f"/api/v1/product-reviews/{failed.id}/retry",
        headers=auth_header(tokens["auditor"]),
    )
    assert auditor.status_code == 403


async def test_reviewer_note_acknowledge(client, session, tokens, monkeypatch):
    from sqlalchemy import select

    from idca.platform.models import AuditLog

    _patch_fetch(monkeypatch, {PRODUCT_URL: _page(PRODUCT_URL, NO_POLICY_HTML)})
    headers = auth_header(tokens["reviewer"])
    created = await client.post(
        "/api/v1/product-reviews",
        json={"title": "复核标记演示", "url": PRODUCT_URL},
        headers=headers,
    )
    data = created.json()["data"]
    _patch_reviewer(
        monkeypatch,
        {
            "notes": [
                {
                    "target_type": "conclusion",
                    "target_key": "verdict",
                    "stance": "question",
                    "comment": "建议人工核实政策入口是否由 JS 注入。",
                }
            ]
        },
    )
    run = await client.post(
        f"/api/v1/product-reviews/{data['id']}/reviewer-notes", headers=headers
    )
    note = run.json()["data"]["notes"][0]
    assert note["acknowledged_at"] is None

    # 报告在标记前展示「未处理」与计数
    early_report = await client.get(
        f"/api/v1/product-reviews/{data['id']}/report?format=md", headers=headers
    )
    early_text = early_report.content.decode()
    assert "意见处理：已处理 0 / 已忽略 0 / 共 1 条" in early_text
    assert "（未处理）" in early_text

    ack_url = (
        f"/api/v1/product-reviews/{data['id']}/reviewer-notes/{note['id']}/acknowledge"
    )
    ack = await client.post(ack_url, headers=headers)
    assert ack.status_code == 200, ack.text
    acked = ack.json()["data"]
    assert acked["acknowledged_at"]
    assert acked["acknowledged_by"] == "reviewer@idca.local"

    # 标记后报告展示处理人与时间
    late_report = await client.get(
        f"/api/v1/product-reviews/{data['id']}/report?format=md", headers=headers
    )
    late_text = late_report.content.decode()
    assert "意见处理：已处理 1 / 已忽略 0 / 共 1 条" in late_text
    assert "已处理 · reviewer@idca.local" in late_text
    # 意见行只带一层项目符号：不再出现「- - 」（CR-323）
    assert "- - " not in late_text
    assert "- [质疑]" in late_text

    def _as_dt(value: str) -> datetime:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        # SQLite 读出的时间不带时区，统一按 UTC 归一后再比较
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)

    again = await client.post(ack_url, headers=headers)
    assert again.status_code == 200
    # 首次响应序列化内存中的带时区时间，重读来自 SQLite 的裸时间——按时间值比较
    assert _as_dt(again.json()["data"]["acknowledged_at"]) == _as_dt(
        acked["acknowledged_at"]
    )

    detail = await client.get(f"/api/v1/product-reviews/{data['id']}", headers=headers)
    persisted = detail.json()["data"]["reviewer_notes"][0]
    assert _as_dt(persisted["acknowledged_at"]) == _as_dt(acked["acknowledged_at"])

    outsider = await client.post(ack_url, headers=auth_header(tokens["outsider"]))
    assert outsider.status_code == 404
    auditor = await client.post(ack_url, headers=auth_header(tokens["auditor"]))
    assert auditor.status_code == 403

    events = list(
        await session.scalars(
            select(AuditLog).where(AuditLog.event == "product_reviewer_note_acknowledged")
        )
    )
    assert events


async def test_reviewer_notes_batch_acknowledge(client, session, tokens, monkeypatch):
    from sqlalchemy import select

    from idca.platform.models import AuditLog

    _patch_fetch(monkeypatch, {PRODUCT_URL: _page(PRODUCT_URL, NO_POLICY_HTML)})
    _patch_reviewer(
        monkeypatch,
        {
            "notes": [
                {
                    "target_type": "conclusion",
                    "target_key": "verdict",
                    "stance": "question",
                    "comment": "意见一",
                },
                {
                    "target_type": "report",
                    "target_key": "draft",
                    "stance": "supplement",
                    "comment": "意见二",
                },
            ]
        },
    )
    headers = auth_header(tokens["reviewer"])
    created = await client.post(
        "/api/v1/product-reviews",
        json={"title": "批量标记演示", "url": PRODUCT_URL},
        headers=headers,
    )
    data = created.json()["data"]
    run = await client.post(
        f"/api/v1/product-reviews/{data['id']}/reviewer-notes", headers=headers
    )
    notes = run.json()["data"]["notes"]
    assert len(notes) == 2
    ids = [note["id"] for note in notes]

    batch_url = f"/api/v1/product-reviews/{data['id']}/reviewer-notes/acknowledge-batch"
    first = await client.post(
        batch_url, json={"note_ids": ids + [ids[0]]}, headers=headers
    )
    assert first.status_code == 200, first.text
    acked = first.json()["data"]
    assert len(acked) == 2
    assert all(note["acknowledged_at"] for note in acked)
    assert all(note["acknowledged_by"] == "reviewer@idca.local" for note in acked)

    # 幂等：重复批量标记不改变首次时间
    again = await client.post(batch_url, json={"note_ids": ids}, headers=headers)
    assert again.status_code == 200

    def _as_dt(value: str) -> datetime:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)

    assert [_as_dt(note["acknowledged_at"]) for note in again.json()["data"]] == [
        _as_dt(note["acknowledged_at"]) for note in acked
    ]

    # 空列表 422
    empty = await client.post(batch_url, json={"note_ids": []}, headers=headers)
    assert empty.status_code == 422

    # 含未知 ID 整批 404，且合法记录不被修改
    second_created = await client.post(
        "/api/v1/product-reviews",
        json={"title": "批量标记隔离演示", "url": PRODUCT_URL},
        headers=headers,
    )
    second = second_created.json()["data"]
    second_run = await client.post(
        f"/api/v1/product-reviews/{second['id']}/reviewer-notes", headers=headers
    )
    second_note = second_run.json()["data"]["notes"][0]
    rejected = await client.post(
        f"/api/v1/product-reviews/{second['id']}/reviewer-notes/acknowledge-batch",
        json={"note_ids": [second_note["id"], "no-such-note"]},
        headers=headers,
    )
    assert rejected.status_code == 404
    detail = await client.get(
        f"/api/v1/product-reviews/{second['id']}", headers=headers
    )
    assert all(
        note["acknowledged_at"] is None
        for note in detail.json()["data"]["reviewer_notes"]
    )

    events = list(
        await session.scalars(
            select(AuditLog).where(
                AuditLog.event == "product_reviewer_notes_acknowledged"
            )
        )
    )
    assert events
    assert events[-1].detail["count"] == 2


async def test_reviewer_notes_batch_ignore(client, session, tokens, monkeypatch):
    from sqlalchemy import select

    from idca.platform.models import AuditLog

    _patch_fetch(monkeypatch, {PRODUCT_URL: _page(PRODUCT_URL, NO_POLICY_HTML)})
    _patch_reviewer(
        monkeypatch,
        {
            "notes": [
                {
                    "target_type": "conclusion",
                    "target_key": "verdict",
                    "stance": "question",
                    "comment": "政策入口需人工确认是否由 JS 注入。",
                }
            ]
        },
    )
    headers = auth_header(tokens["reviewer"])
    created = await client.post(
        "/api/v1/product-reviews",
        json={"title": "忽略标记演示", "url": PRODUCT_URL},
        headers=headers,
    )
    data = created.json()["data"]
    run = await client.post(
        f"/api/v1/product-reviews/{data['id']}/reviewer-notes", headers=headers
    )
    note = run.json()["data"]["notes"][0]
    assert note["ignored_at"] is None

    ignore_url = f"/api/v1/product-reviews/{data['id']}/reviewer-notes/ignore-batch"
    first = await client.post(
        ignore_url, json={"note_ids": [note["id"]]}, headers=headers
    )
    assert first.status_code == 200, first.text
    ignored = first.json()["data"][0]
    assert ignored["ignored_at"]
    assert ignored["ignored_by"] == "reviewer@idca.local"

    def _as_dt(value: str) -> datetime:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)

    # 幂等：重复忽略不改首次时间
    again = await client.post(
        ignore_url, json={"note_ids": [note["id"]]}, headers=headers
    )
    assert again.status_code == 200
    assert _as_dt(again.json()["data"][0]["ignored_at"]) == _as_dt(
        ignored["ignored_at"]
    )

    # 空列表 422；含未知 ID 整批 404
    empty = await client.post(ignore_url, json={"note_ids": []}, headers=headers)
    assert empty.status_code == 422
    rejected = await client.post(
        ignore_url, json={"note_ids": [note["id"], "no-such-note"]}, headers=headers
    )
    assert rejected.status_code == 404

    # 报告展示忽略计数与状态，且不再计入已处理
    report = await client.get(
        f"/api/v1/product-reviews/{data['id']}/report?format=md", headers=headers
    )
    text = report.content.decode()
    assert "已处理 0 / 已忽略 1 / 共 1 条" in text
    assert "已忽略 · reviewer@idca.local" in text

    events = list(
        await session.scalars(
            select(AuditLog).where(
                AuditLog.event == "product_reviewer_notes_ignored"
            )
        )
    )
    assert events
    assert events[-1].detail["count"] == 1


async def test_reviewer_note_reasons(client, session, tokens, monkeypatch):
    """已处理/忽略可带原因（≤200 字）：随标记写入、进报告与审计，撤销时清除。"""
    from sqlalchemy import select

    from idca.platform.models import AuditLog

    _patch_fetch(monkeypatch, {PRODUCT_URL: _page(PRODUCT_URL, NO_POLICY_HTML)})
    _patch_reviewer(
        monkeypatch,
        {
            "notes": [
                {
                    "target_type": "conclusion",
                    "target_key": "verdict",
                    "stance": "question",
                    "comment": "建议核实政策入口。",
                },
                {
                    "target_type": "report",
                    "target_key": "draft",
                    "stance": "supplement",
                    "comment": "补充免责措辞。",
                },
            ]
        },
    )
    headers = auth_header(tokens["reviewer"])
    created = await client.post(
        "/api/v1/product-reviews",
        json={"title": "原因字段演示", "url": PRODUCT_URL},
        headers=headers,
    )
    data = created.json()["data"]
    run = await client.post(
        f"/api/v1/product-reviews/{data['id']}/reviewer-notes", headers=headers
    )
    notes = run.json()["data"]["notes"]
    ids = [note["id"] for note in notes]

    # 单条已处理带原因：前后空白裁剪后入库
    ack_url = (
        f"/api/v1/product-reviews/{data['id']}/reviewer-notes/{ids[0]}/acknowledge"
    )
    ack = await client.post(
        ack_url, json={"reason": "  已人工核实：政策由 JS 注入  "}, headers=headers
    )
    assert ack.status_code == 200, ack.text
    acked = ack.json()["data"]
    assert acked["acknowledged_reason"] == "已人工核实：政策由 JS 注入"
    assert acked["ignored_reason"] == ""

    # 原因超过 200 字 422
    too_long = await client.post(ack_url, json={"reason": "长" * 201}, headers=headers)
    assert too_long.status_code == 422

    # 报告展示处理原因
    report = await client.get(
        f"/api/v1/product-reviews/{data['id']}/report?format=md", headers=headers
    )
    text = report.content.decode()
    assert "已处理 · reviewer@idca.local" in text
    assert "· 原因：已人工核实：政策由 JS 注入" in text

    # 审计 detail 记录原因
    ack_events = list(
        await session.scalars(
            select(AuditLog).where(
                AuditLog.event == "product_reviewer_note_acknowledged"
            )
        )
    )
    assert ack_events
    assert ack_events[-1].detail.get("reason") == "已人工核实：政策由 JS 注入"

    # 批量忽略带原因
    ignore_url = f"/api/v1/product-reviews/{data['id']}/reviewer-notes/ignore-batch"
    ign = await client.post(
        ignore_url,
        json={"note_ids": [ids[1]], "reason": "误报，无需处理"},
        headers=headers,
    )
    assert ign.status_code == 200, ign.text
    assert ign.json()["data"][0]["ignored_reason"] == "误报，无需处理"

    # 撤销忽略清除原因
    unign = await client.post(
        f"/api/v1/product-reviews/{data['id']}/reviewer-notes/unignore-batch",
        json={"note_ids": [ids[1]]},
        headers=headers,
    )
    assert unign.status_code == 200
    assert unign.json()["data"][0]["ignored_reason"] == ""

    # 撤销已处理清除原因
    unack = await client.post(
        f"/api/v1/product-reviews/{data['id']}/reviewer-notes/unacknowledge-batch",
        json={"note_ids": [ids[0]]},
        headers=headers,
    )
    assert unack.status_code == 200
    assert unack.json()["data"][0]["acknowledged_reason"] == ""


async def test_run_reviewer_requires_completed_status(session):
    import pytest
    from conftest import TENANT_A

    from idca.domains.compliance import product as service
    from idca.llm.product_reviewer import ProductReviewerChannel
    from idca.platform.errors import InvalidPayloadError
    from idca.platform.models import ProductReview

    row = ProductReview(
        tenant_id=TENANT_A,
        title="未完成产品",
        status="running",
        verdict="",
        verdict_basis={},
    )
    session.add(row)
    await session.commit()

    channel = ProductReviewerChannel(_FakeReviewerClient({"notes": []}), max_notes=5)
    with pytest.raises(InvalidPayloadError):
        await service.ProductService(session).run_reviewer(
            TENANT_A, row.id, channel=channel
        )