"""审查队列租约与清理。

多副本部署时同一任务只能被一个实例领取；执行期靠心跳续租，租约过期才允许回收。
这些用例直接操作数据库，不启动后台 worker，避免轮询干扰状态断言。
"""

from datetime import UTC, datetime, timedelta

import pytest_asyncio
from conftest import TENANT_A
from sqlalchemy import select

from idca.domains.reviews.worker import (
    ORPHAN_ERROR,
    claim_next,
    finish_job,
    purge_finished_jobs,
    recover_orphans,
    renew_lease,
)
from idca.platform.config import get_settings
from idca.platform.models import Review, ReviewJob


@pytest_asyncio.fixture
async def db():
    from idca.platform.db import get_session_factory, init_db

    await init_db()
    async with get_session_factory()() as session:
        yield session


async def _review(session, status: str = "running") -> Review:
    review = Review(
        tenant_id=TENANT_A,
        document_id="not-exist",
        document_filename="lease.txt",
        status=status,
    )
    session.add(review)
    await session.flush()
    return review


async def _job(session, review: Review, **kwargs) -> ReviewJob:
    job = ReviewJob(tenant_id=TENANT_A, review_id=review.id, **kwargs)
    session.add(job)
    await session.commit()
    return job


async def _reload(session, row):
    """worker 在独立会话里改库，必须绕开身份缓存重新读。"""
    await session.refresh(row)
    return row


def _utc(value: datetime) -> datetime:
    """SQLite 读回的时间不带时区，统一补成 UTC 再比较。"""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def test_claim_is_exclusive_and_writes_lease(db):
    review = await _review(db)
    # 入队时间设为很早，确保是本次候选中的第一条
    job = await _job(
        db, review, status="queued", enqueued_at=datetime(2000, 1, 1, tzinfo=UTC)
    )

    first = await claim_next("worker-a")
    assert first is not None and first.id == job.id

    second = await claim_next("worker-b")
    assert second is None or second.id != job.id

    await _reload(db, job)
    assert job.status == "running"
    assert job.lease_owner == "worker-a"
    assert job.lease_expires_at is not None
    assert job.attempts == 1


async def test_renew_lease_requires_matching_owner(db):
    review = await _review(db)
    job = await _job(
        db,
        review,
        status="running",
        lease_owner="worker-a",
        lease_expires_at=datetime.now(UTC) + timedelta(seconds=5),
    )
    before = job.lease_expires_at

    assert await renew_lease(job.id, "worker-b") is False
    assert await renew_lease(job.id, "worker-a") is True

    await _reload(db, job)
    assert _utc(job.lease_expires_at) > _utc(before)


async def test_finish_job_clears_lease(db):
    review = await _review(db)
    job = await _job(
        db,
        review,
        status="running",
        attempts=1,
        lease_owner="worker-a",
        lease_expires_at=datetime.now(UTC) + timedelta(seconds=60),
    )

    await finish_job(job.id, review.id, owner="worker-a")

    await _reload(db, job)
    assert job.status == "done"
    assert job.lease_owner == ""
    assert job.lease_expires_at is None


async def test_finish_job_ignores_transferred_lease(db):
    review = await _review(db)
    job = await _job(
        db,
        review,
        status="running",
        attempts=1,
        lease_owner="worker-b",
        lease_expires_at=datetime.now(UTC) + timedelta(seconds=60),
    )

    # worker-a 的租约已被 worker-b 接管，旧实例的收尾不能覆盖新实例
    await finish_job(job.id, review.id, "旧实例失败", owner="worker-a")

    await _reload(db, job)
    assert job.status == "running"
    assert job.error is None
    assert job.lease_owner == "worker-b"
    await _reload(db, review)
    assert review.status == "running"


async def test_recover_keeps_live_lease(db):
    review = await _review(db)
    job = await _job(
        db,
        review,
        status="running",
        attempts=1,
        lease_owner="alive",
        lease_expires_at=datetime.now(UTC) + timedelta(seconds=120),
    )

    await recover_orphans()

    await _reload(db, job)
    assert job.status == "running"
    assert job.lease_owner == "alive"


async def test_recover_expired_lease_requeues_with_backoff(db):
    review = await _review(db)
    job = await _job(
        db,
        review,
        status="running",
        attempts=1,
        started_at=datetime.now(UTC) - timedelta(minutes=5),
        lease_owner="crashed",
        lease_expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )

    await recover_orphans()

    await _reload(db, job)
    assert job.status == "queued"
    assert job.error == ORPHAN_ERROR
    assert job.next_run_at is not None
    assert job.finished_at is None
    assert job.lease_owner == ""
    assert job.lease_expires_at is None
    await _reload(db, review)
    assert review.status == "running"
    assert review.error == ORPHAN_ERROR


async def test_recover_expired_lease_fails_at_max_attempts(db):
    review = await _review(db)
    job = await _job(
        db,
        review,
        status="running",
        attempts=get_settings().review_job_max_attempts,
        started_at=datetime.now(UTC) - timedelta(minutes=5),
        lease_owner="crashed",
        lease_expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )

    await recover_orphans()

    await _reload(db, job)
    assert job.status == "failed"
    assert job.error == ORPHAN_ERROR
    assert job.finished_at is not None
    assert job.next_run_at is None
    await _reload(db, review)
    assert review.status == "failed"
    assert review.error == ORPHAN_ERROR


async def test_purge_only_removes_old_finished_jobs(db):
    now = datetime.now(UTC)
    old_done = await _job(
        db,
        await _review(db, status="completed"),
        status="done",
        finished_at=now - timedelta(days=90),
        enqueued_at=now - timedelta(days=90),
    )
    recent_failed = await _job(
        db,
        await _review(db, status="failed"),
        status="failed",
        finished_at=now - timedelta(days=10),
        enqueued_at=now - timedelta(days=10),
    )
    queued = await _job(
        db,
        await _review(db),
        status="queued",
        enqueued_at=now - timedelta(days=90),
    )
    running = await _job(
        db,
        await _review(db),
        status="running",
        started_at=now - timedelta(days=90),
        enqueued_at=now - timedelta(days=90),
    )

    assert await purge_finished_jobs(db, retention_days=30, dry_run=True) >= 1
    await _reload(db, old_done)
    assert old_done.status == "done"

    # expire_all 会让后续属性访问触发惰性加载，先把 id 快照下来
    old_id, recent_id, queued_id, running_id = (
        old_done.id,
        recent_failed.id,
        queued.id,
        running.id,
    )
    deleted = await purge_finished_jobs(db, retention_days=30)
    assert deleted >= 1

    async def exists(job_id: str) -> bool:
        db.expire_all()
        return await db.scalar(select(ReviewJob.id).where(ReviewJob.id == job_id)) is not None

    assert not await exists(old_id)
    assert await exists(recent_id)
    assert await exists(queued_id)
    assert await exists(running_id)


async def test_purge_disabled_when_retention_zero(db):
    job = await _job(
        db,
        await _review(db, status="completed"),
        status="done",
        finished_at=datetime.now(UTC) - timedelta(days=3650),
    )
    job_id = job.id

    assert await purge_finished_jobs(db, retention_days=0) == 0
    db.expire_all()
    assert await db.scalar(select(ReviewJob.id).where(ReviewJob.id == job_id)) is not None
