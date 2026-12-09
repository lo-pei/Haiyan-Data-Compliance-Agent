import asyncio
import time

from conftest import TENANT_A, auth_header, wait_review
from sqlalchemy import select

from idca.rules.engine import SEVERITY_ORDER

BAD_POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()

COMPLETE_POLICY = """一、我们如何收集与使用信息
我们收集您的姓名与手机号，用于账号注册与订单配送。

二、您的权利
您可以查阅、复制、更正或删除您的个人信息。

三、信息安全
我们采用加密传输与访问控制措施保障安全，并在发生泄露时启动应急处理。

四、保存期限
我们仅在必要期限内保存您的信息，到期后删除。
""".encode()


async def _upload(client, token: str, filename: str = "bad_policy.txt") -> str:
    response = await client.post(
        "/api/v1/documents",
        files={"file": (filename, BAD_POLICY, "text/plain")},
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def test_list_reviews_filtered_by_keyword(client, tokens):
    headers = auth_header(tokens["reviewer"])
    doc_a = await _upload(client, tokens["reviewer"], filename="kwtest-alpha-政策.txt")
    doc_b = await _upload(client, tokens["reviewer"], filename="kwtest-beta-政策.txt")
    created_a = await client.post("/api/v1/reviews", json={"document_id": doc_a}, headers=headers)
    created_b = await client.post("/api/v1/reviews", json={"document_id": doc_b}, headers=headers)
    await wait_review(client, tokens["reviewer"], created_a.json()["data"]["id"])
    await wait_review(client, tokens["reviewer"], created_b.json()["data"]["id"])

    filtered = await client.get(
        "/api/v1/reviews", params={"keyword": "kwtest-alpha"}, headers=headers
    )
    assert filtered.status_code == 200
    page = filtered.json()["data"]
    assert page["total"] == 1
    assert page["items"][0]["document_filename"] == "kwtest-alpha-政策.txt"

    both = await client.get(
        "/api/v1/reviews", params={"keyword": "kwtest"}, headers=headers
    )
    assert both.json()["data"]["total"] == 2

    combined = await client.get(
        "/api/v1/reviews",
        params={"keyword": "kwtest", "status": "failed"},
        headers=headers,
    )
    assert combined.json()["data"]["total"] == 0

    none = await client.get(
        "/api/v1/reviews", params={"keyword": "不存在的关键词"}, headers=headers
    )
    assert none.json()["data"]["total"] == 0


async def test_declared_scope_overrides_auto_detection(client, tokens):
    fragment = await client.post(
        "/api/v1/documents",
        files={"file": ("fragment.txt", BAD_POLICY, "text/plain")},
        data={"scope": "full"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert fragment.status_code == 201, fragment.text
    assert fragment.json()["data"]["declared_scope"] == "full"

    review = await client.post(
        "/api/v1/reviews",
        json={"document_id": fragment.json()["data"]["id"]},
        headers=auth_header(tokens["reviewer"]),
    )
    detail = await wait_review(client, tokens["reviewer"], review.json()["data"]["id"])
    profile = detail["document_profile"]
    assert profile["declared_scope"] == "full"
    assert profile["scope"] == "full"
    assert "rights" not in profile["sections"]


async def test_declared_fragment_on_complete_policy(client, tokens):
    complete = await client.post(
        "/api/v1/documents",
        files={"file": ("complete.txt", COMPLETE_POLICY, "text/plain")},
        data={"scope": "fragment"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert complete.status_code == 201, complete.text

    review = await client.post(
        "/api/v1/reviews",
        json={"document_id": complete.json()["data"]["id"]},
        headers=auth_header(tokens["reviewer"]),
    )
    detail = await wait_review(client, tokens["reviewer"], review.json()["data"]["id"])
    profile = detail["document_profile"]
    assert profile["declared_scope"] == "fragment"
    assert profile["scope"] == "fragment"
    assert {"notice", "rights", "security", "retention"} <= set(profile["sections"])


async def test_invalid_declared_scope_rejected(client, tokens):
    response = await client.post(
        "/api/v1/documents",
        files={"file": ("bad.txt", BAD_POLICY, "text/plain")},
        data={"scope": "unknown"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 400
    assert "文档类型无效" in response.json()["message"]


async def test_review_produces_findings_with_evidence(client, tokens):
    document_id = await _upload(client, tokens["reviewer"])
    response = await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 201, response.text

    review = await wait_review(client, tokens["reviewer"], response.json()["data"]["id"])
    assert review["status"] == "completed"
    assert review["semantic_status"] == "disabled"
    assert review["rule_set_version"]
    assert "sharing" in review["document_profile"]["traits"]
    assert review["findings_count"] >= 3

    rule_ids = {finding["rule_id"] for finding in review["findings"]}
    assert {"CN-PIPL-17-001", "CN-PIPL-23-001", "CN-PIPL-44-001"} <= rule_ids

    severities = [SEVERITY_ORDER[finding["severity"]] for finding in review["findings"]]
    assert severities == sorted(severities)

    first = review["findings"][0]
    assert first["law"] and first["article"] and first["suggestion"]
    assert first["evidences"], "风险项必须携带证据"
    evidence = first["evidences"][0]
    assert evidence["quote"]
    assert evidence["char_start"] < evidence["char_end"]

    # 片段文档缺「个人权利」等章节，缺失类结论必须标记为覆盖缺口
    assert review["gap_count"] >= 1
    assert review["gap_count"] == sum(1 for item in review["findings"] if item["is_gap"])


async def test_review_list_findings(client, tokens):
    document_id = await _upload(client, tokens["reviewer"])
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(tokens["reviewer"]),
    )
    review_id = created.json()["data"]["id"]
    detail = await wait_review(client, tokens["reviewer"], review_id)

    response = await client.get(
        f"/api/v1/reviews/{review_id}/findings", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200
    assert len(response.json()["data"]) == detail["findings_count"]


async def test_create_review_returns_running_snapshot(client, tokens):
    """创建接口只负责落库，不等待规则跑完。"""
    document_id = await _upload(client, tokens["reviewer"])
    response = await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 201, response.text

    created = response.json()["data"]
    assert created["status"] == "running"
    assert created["findings"] == []
    assert created["findings_count"] == 0
    assert created["error"] is None
    assert created["rule_set_version"]

    finished = await wait_review(client, tokens["reviewer"], created["id"])
    assert finished["status"] == "completed"
    assert finished["findings_count"] >= 3
    assert finished["error"] is None


async def test_review_job_failure_records_error(client, session, tokens):
    """后台任务抛错时不能静默丢任务，必须把原因落回审查记录。"""
    from idca.domains.reviews.worker import run_review_job
    from idca.platform.models import Review

    review = Review(
        tenant_id=TENANT_A,
        document_id="not-exist",
        document_filename="missing.txt",
        status="running",
    )
    session.add(review)
    await session.commit()

    await run_review_job(TENANT_A, review.id)

    await session.refresh(review)
    assert review.status == "failed"
    assert review.error

    response = await client.get(
        f"/api/v1/reviews/{review.id}", headers=auth_header(tokens["admin"])
    )
    assert response.status_code == 200
    body = response.json()["data"]
    assert body["status"] == "failed"
    assert body["error"]


async def test_auditor_cannot_create_review(client, tokens):
    document_id = await _upload(client, tokens["reviewer"])
    response = await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(tokens["auditor"]),
    )
    assert response.status_code == 403


async def test_review_on_missing_document(client, tokens):
    response = await client.post(
        "/api/v1/reviews",
        json={"document_id": "not-exist"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 404


async def test_cross_tenant_review_invisible(client, tokens):
    document_id = await _upload(client, tokens["outsider"])
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(tokens["outsider"]),
    )
    assert created.status_code == 201
    review_id = created.json()["data"]["id"]

    response = await client.get(
        f"/api/v1/reviews/{review_id}", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 404


async def test_list_reviews_filtered_by_document(client, tokens):
    document_id = await _upload(client, tokens["reviewer"])
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(tokens["reviewer"]),
    )
    # 列表统计来自 findings，必须等任务跑完再断言，否则会读到空结论
    await wait_review(client, tokens["reviewer"], created.json()["data"]["id"])

    response = await client.get(
        "/api/v1/reviews",
        params={"document_id": document_id},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200
    page = response.json()["data"]
    assert page["total"] == 1
    assert page["limit"] == 20
    assert page["offset"] == 0
    assert len(page["items"]) == 1
    assert page["items"][0]["document_id"] == document_id
    assert page["items"][0]["gap_count"] >= 1
    assert "findings" not in page["items"][0]

    # 列表统计必须与详情一致：按类别分组时同状态需累加
    detail = await client.get(
        f"/api/v1/reviews/{page['items'][0]['id']}",
        headers=auth_header(tokens["reviewer"]),
    )
    body = detail.json()["data"]
    assert page["items"][0]["findings_count"] == body["findings_count"]
    assert page["items"][0]["pending_count"] == body["pending_count"]
    assert page["items"][0]["gap_count"] == body["gap_count"]


async def test_list_reviews_filtered_by_status(client, tokens):
    document_id = await _upload(client, tokens["reviewer"])
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(tokens["reviewer"]),
    )
    await wait_review(client, tokens["reviewer"], created.json()["data"]["id"])

    completed = await client.get(
        "/api/v1/reviews",
        params={"document_id": document_id, "status": "completed"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert completed.status_code == 200
    page = completed.json()["data"]
    assert page["total"] == 1
    assert len(page["items"]) == 1
    assert page["items"][0]["status"] == "completed"

    failed = await client.get(
        "/api/v1/reviews",
        params={"document_id": document_id, "status": "failed"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert failed.status_code == 200
    assert failed.json()["data"]["total"] == 0
    assert failed.json()["data"]["items"] == []

    invalid = await client.get(
        "/api/v1/reviews",
        params={"status": "bogus"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert invalid.status_code == 422


async def test_list_reviews_paginates(client, tokens):
    document_id = await _upload(client, tokens["reviewer"])
    for _ in range(2):
        await client.post(
            "/api/v1/reviews",
            json={"document_id": document_id},
            headers=auth_header(tokens["reviewer"]),
        )

    first = await client.get(
        "/api/v1/reviews",
        params={"document_id": document_id, "limit": 1, "offset": 0},
        headers=auth_header(tokens["reviewer"]),
    )
    second = await client.get(
        "/api/v1/reviews",
        params={"document_id": document_id, "limit": 1, "offset": 1},
        headers=auth_header(tokens["reviewer"]),
    )

    assert first.json()["data"]["total"] == 2
    assert len(first.json()["data"]["items"]) == 1
    assert len(second.json()["data"]["items"]) == 1
    assert first.json()["data"]["items"][0]["id"] != second.json()["data"]["items"][0]["id"]


async def test_review_job_persisted_and_completed(client, session, tokens):
    """审查必须落成一条队列任务，并由 worker 标记完成。"""
    document_id = await _upload(client, tokens["reviewer"])
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": document_id},
        headers=auth_header(tokens["reviewer"]),
    )
    review_id = created.json()["data"]["id"]
    await wait_review(client, tokens["reviewer"], review_id)

    job = await _wait_job(session, review_id)
    assert job.status == "done"
    assert job.attempts == 1
    # 分阶段进度在完成时收口到 100
    assert job.progress == 100
    assert job.started_at is not None
    assert job.finished_at is not None
    assert job.error is None


async def _wait_job(session, review_id: str, timeout: float = 10.0):
    """审查完成与任务收尾是两次提交，这里轮询到任务终态。"""
    from idca.platform.models import ReviewJob

    deadline = time.monotonic() + timeout
    while True:
        # populate_existing：会话已缓存的实例不会自动刷新，必须强制覆盖
        job = await session.scalar(
            select(ReviewJob)
            .where(ReviewJob.review_id == review_id)
            .execution_options(populate_existing=True)
        )
        # 结束只读事务，下一次查询才能看到 worker 的新提交
        await session.commit()
        if job is not None and job.status in {"done", "failed"}:
            return job
        assert time.monotonic() < deadline, f"任务未收尾：{job.status if job else 'missing'}"
        await asyncio.sleep(0.05)


async def test_worker_recovers_orphaned_job(client, session):
    """进程重启遗留的 running 任务：租约过期且次数耗尽后判失败，不能永远挂着。"""
    from datetime import UTC, datetime

    from idca.domains.reviews.worker import ORPHAN_ERROR, recover_orphans
    from idca.platform.config import get_settings
    from idca.platform.models import Review, ReviewJob

    review = Review(
        tenant_id=TENANT_A,
        document_id="not-exist",
        document_filename="lost.txt",
        status="running",
    )
    session.add(review)
    await session.flush()
    job = ReviewJob(
        tenant_id=TENANT_A,
        review_id=review.id,
        status="running",
        attempts=get_settings().review_job_max_attempts,
        started_at=datetime.now(UTC),
    )
    session.add(job)
    await session.commit()

    assert await recover_orphans() >= 1

    await session.refresh(review)
    await session.refresh(job)
    assert job.status == "failed"
    assert job.error == ORPHAN_ERROR
    assert review.status == "failed"
    assert review.error == ORPHAN_ERROR
