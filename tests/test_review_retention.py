"""审查留存清理。"""

from datetime import UTC, datetime, timedelta

import pytest_asyncio
from conftest import TENANT_A
from sqlalchemy import select

from idca.domains.reviews.retention import purge_reviews
from idca.platform.models import Evidence, Finding, Review, ReviewJob


@pytest_asyncio.fixture
async def db():
    from idca.platform.db import get_session_factory, init_db

    await init_db()
    async with get_session_factory()() as session:
        yield session


async def _review_with_finding(session, *, status: str, days_ago: int) -> tuple:
    review = Review(
        tenant_id=TENANT_A,
        document_id="not-exist",
        document_filename="retention.txt",
        status=status,
        created_at=datetime.now(UTC) - timedelta(days=days_ago),
    )
    session.add(review)
    await session.flush()
    finding = Finding(
        tenant_id=TENANT_A,
        review_id=review.id,
        rule_id="CN-PIPL-01-001",
        rule_name="测试风险",
        category="告知同意",
        severity="high",
        law="《个人信息保护法》",
        article="第十三条",
        suggestion="补充告知",
    )
    session.add(finding)
    await session.flush()
    evidence = Evidence(
        tenant_id=TENANT_A,
        finding_id=finding.id,
        quote="原文引用",
        char_start=0,
        char_end=4,
    )
    job = ReviewJob(
        tenant_id=TENANT_A,
        review_id=review.id,
        status="done" if status == "completed" else status,
        finished_at=datetime.now(UTC),
    )
    session.add_all([evidence, job])
    await session.commit()
    return review, finding, evidence, job


async def _exists(session, model, row_id: str) -> bool:
    session.expire_all()
    return await session.scalar(select(model.id).where(model.id == row_id)) is not None


async def test_purge_removes_expired_terminal_reviews(db):
    old_review, old_finding, old_evidence, old_job = await _review_with_finding(
        db, status="completed", days_ago=90
    )
    old_failed, _, _, _ = await _review_with_finding(db, status="failed", days_ago=60)
    recent, _, _, _ = await _review_with_finding(db, status="completed", days_ago=1)
    running, _, _, _ = await _review_with_finding(db, status="running", days_ago=90)

    ids = {
        "old_review": old_review.id,
        "old_finding": old_finding.id,
        "old_evidence": old_evidence.id,
        "old_job": old_job.id,
        "old_failed": old_failed.id,
        "recent": recent.id,
        "running": running.id,
    }

    assert await purge_reviews(db, retention_days=30, dry_run=True) >= 2
    assert await _exists(db, Review, ids["old_review"])

    deleted = await purge_reviews(db, retention_days=30)
    assert deleted >= 2

    assert not await _exists(db, Review, ids["old_review"])
    assert not await _exists(db, Finding, ids["old_finding"])
    assert not await _exists(db, Evidence, ids["old_evidence"])
    assert not await _exists(db, ReviewJob, ids["old_job"])
    assert not await _exists(db, Review, ids["old_failed"])
    assert await _exists(db, Review, ids["recent"])
    assert await _exists(db, Review, ids["running"])


async def test_dry_run_keeps_rows(db):
    review, _, _, _ = await _review_with_finding(db, status="completed", days_ago=90)
    matched = await purge_reviews(db, retention_days=30, dry_run=True)
    assert matched >= 1
    assert await _exists(db, Review, review.id)


async def test_zero_retention_disables_purge(db):
    review, _, _, _ = await _review_with_finding(db, status="completed", days_ago=3650)
    assert await purge_reviews(db, retention_days=0) == 0
    assert await _exists(db, Review, review.id)
