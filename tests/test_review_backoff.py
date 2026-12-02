import asyncio
from datetime import UTC, datetime, timedelta

from conftest import auth_header, wait_review
from sqlalchemy import select

from idca.domains.reviews.worker import backoff_delay, claim_next, finish_job
from idca.platform.config import get_settings
from idca.platform.models import Review, ReviewJob

POLICY = """一、我们收集的信息
我们会收集您的姓名与手机号，并与第三方共享。

二、其他
本政策自发布之日起生效。
""".encode()


async def _review_id(client, token: str) -> str:
    uploaded = await client.post(
        "/api/v1/documents",
        files={"file": ("backoff.txt", POLICY, "text/plain")},
        headers=auth_header(token),
    )
    created = await client.post(
        "/api/v1/reviews",
        json={"document_id": uploaded.json()["data"]["id"]},
        headers=auth_header(token),
    )
    return created.json()["data"]["id"]


async def _job(session, review_id: str) -> ReviewJob:
    job = await session.scalar(select(ReviewJob).where(ReviewJob.review_id == review_id))
    assert job is not None
    return job


async def test_failure_requeues_with_backoff(client, session, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    await wait_review(client, tokens["reviewer"], review_id)

    job = await _job(session, review_id)
    job.status = "running"
    job.attempts = 1
    review = await session.get(Review, review_id)
    review.status = "failed"
    review.error = "模拟失败"
    await session.commit()

    await finish_job(job.id, review_id, "模拟失败")

    await session.refresh(job)
    assert job.status == "queued"
    assert job.error == "模拟失败"
    assert job.finished_at is None
    assert job.next_run_at is not None
    delay = (job.next_run_at.replace(tzinfo=UTC) - datetime.now(UTC)).total_seconds()
    assert 0 < delay <= backoff_delay(1) + 5

    await session.refresh(review)
    assert review.status == "running"
    assert review.error == "模拟失败"


async def test_attempts_exhausted_marks_failed(client, session, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    await wait_review(client, tokens["reviewer"], review_id)

    job = await _job(session, review_id)
    job.status = "running"
    job.attempts = get_settings().review_job_max_attempts
    review = await session.get(Review, review_id)
    review.status = "failed"
    await session.commit()

    await finish_job(job.id, review_id, "模拟失败")

    await session.refresh(job)
    assert job.status == "failed"
    assert job.next_run_at is None
    assert job.finished_at is not None

    await session.refresh(review)
    assert review.status == "failed"
    assert review.error == "模拟失败"


async def test_claim_skips_job_before_next_run(client, session, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    await wait_review(client, tokens["reviewer"], review_id)

    job = await _job(session, review_id)
    job.status = "queued"
    job.attempts = 1
    job.next_run_at = datetime.now(UTC) + timedelta(seconds=300)
    review = await session.get(Review, review_id)
    review.status = "running"
    await session.commit()

    claimed = await claim_next()
    assert claimed is None or claimed.id != job.id

    # 多个轮询周期后仍应留在队列里，不被提前领取
    await asyncio.sleep(0.4)
    await session.refresh(job)
    assert job.status == "queued"


async def test_stats_reports_queue_metrics(client, session, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    await wait_review(client, tokens["reviewer"], review_id)

    # 刚完成的这条审查应计入近 1 小时吞吐
    first = await client.get("/api/v1/reviews/stats", headers=auth_header(tokens["reviewer"]))
    assert first.status_code == 200, first.text
    assert first.json()["data"]["throughput_1h"] >= 1

    job = await _job(session, review_id)
    job.status = "queued"
    job.enqueued_at = datetime.now(UTC) - timedelta(seconds=120)
    job.next_run_at = datetime.now(UTC) + timedelta(seconds=300)
    review = await session.get(Review, review_id)
    review.status = "running"
    await session.commit()

    response = await client.get(
        "/api/v1/reviews/stats", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["queued"] >= 1
    assert data["oldest_wait_seconds"] >= 100
    assert data["avg_wait_seconds"] >= 0


async def test_retry_clears_next_run_at(client, session, tokens):
    review_id = await _review_id(client, tokens["reviewer"])
    await wait_review(client, tokens["reviewer"], review_id)

    job = await _job(session, review_id)
    job.status = "failed"
    job.error = "模拟失败"
    job.next_run_at = datetime.now(UTC) + timedelta(seconds=120)
    job.finished_at = datetime.now(UTC)
    review = await session.get(Review, review_id)
    review.status = "failed"
    review.error = "模拟失败"
    await session.commit()

    response = await client.post(
        f"/api/v1/reviews/{review_id}/retry", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    # worker 轮询可能已经把它领走，两种状态都说明已重新入队
    assert data["job"]["status"] in {"queued", "running"}
    assert data["job"]["next_run_at"] is None

    completed = await wait_review(client, tokens["reviewer"], review_id)
    assert completed["status"] == "completed"
    assert completed["job"]["status"] == "done"
