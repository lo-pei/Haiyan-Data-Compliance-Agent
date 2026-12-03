from conftest import auth_header, wait_review
from sqlalchemy import select

from idca.platform.models import Review, ReviewJob

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()


async def _review_id(client, token: str) -> str:
    uploaded = await client.post(
        "/api/v1/documents",
        files={"file": ("retry.txt", POLICY, "text/plain")},
        headers=auth_header(token),
    )
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": uploaded.json()["data"]["id"]},
        headers=auth_header(token),
    )
    return created.json()["data"]["id"]


async def _force_failed(session, review_id: str) -> None:
    review = await session.get(Review, review_id)
    review.status = "failed"
    review.error = "模拟失败"
    job = await session.scalar(select(ReviewJob).where(ReviewJob.review_id == review_id))
    if job is not None:
        job.status = "failed"
        job.error = "模拟失败"
    await session.commit()


async def test_retry_failed_review_runs_again(client, session, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    await wait_review(client, tokens["reviewer"], review_id)
    await _force_failed(session, review_id)

    response = await client.post(
        f"/api/v1/reviews/{review_id}/retry", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "running"
    assert data["error"] is None
    # worker 轮询间隔只有 100ms，重排后可能已被领取；queued 与 running 都表示重试已生效
    assert data["job"]["status"] in {"queued", "running"}

    completed = await wait_review(client, tokens["reviewer"], review_id)
    assert completed["status"] == "completed"
    assert completed["job"]["status"] == "done"
    assert completed["job"]["attempts"] >= 2


async def test_retry_rejects_completed_review(client, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    await wait_review(client, tokens["reviewer"], review_id)

    response = await client.post(
        f"/api/v1/reviews/{review_id}/retry", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 400


async def test_retry_requires_review_write(client, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    await wait_review(client, tokens["reviewer"], review_id)

    response = await client.post(
        f"/api/v1/reviews/{review_id}/retry", headers=auth_header(tokens["auditor"])
    )
    assert response.status_code == 403


async def test_retry_cross_tenant_not_found(client, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    await wait_review(client, tokens["reviewer"], review_id)

    response = await client.post(
        f"/api/v1/reviews/{review_id}/retry", headers=auth_header(tokens["outsider"])
    )
    assert response.status_code == 404


async def test_retry_writes_audit(client, session, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    await wait_review(client, tokens["reviewer"], review_id)
    await _force_failed(session, review_id)

    retried = await client.post(
        f"/api/v1/reviews/{review_id}/retry", headers=auth_header(tokens["reviewer"])
    )
    assert retried.status_code == 200, retried.text

    response = await client.get(
        "/api/v1/audit-logs",
        headers=auth_header(tokens["admin"]),
        params={"event": "review_retried", "limit": 50},
    )
    items = response.json()["data"]["items"]
    matched = [item for item in items if item["detail"].get("review_id") == review_id]
    assert matched
    assert matched[0]["actor_email"] == "reviewer@idca.local"


async def test_list_exposes_job_and_stats_queue(client, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    await wait_review(client, tokens["reviewer"], review_id)

    listing = await client.get("/api/v1/reviews?limit=5", headers=auth_header(tokens["reviewer"]))
    assert listing.status_code == 200, listing.text
    items = listing.json()["data"]["items"]
    assert items[0]["job"]["status"] in {"queued", "done", "failed"}

    stats = await client.get("/api/v1/reviews/stats", headers=auth_header(tokens["reviewer"]))
    assert stats.status_code == 200
    assert "queued" in stats.json()["data"]
