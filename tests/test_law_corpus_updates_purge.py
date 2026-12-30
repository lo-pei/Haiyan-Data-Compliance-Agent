"""语料更新单留存清理：只删过期且已终结单据、跳过监听引用、表单级联删除与预演。"""

from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from idca.domains.law.retention import purge_corpus_updates
from idca.platform.db import init_db
from idca.platform.models import (
    LawCorpusRollbackApproval,
    LawCorpusUpdate,
    LawCorpusUpdateApproval,
    LawImpactNotice,
    LawSourceWatch,
    Review,
)


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready(session):
    await init_db()
    await session.execute(delete(LawImpactNotice))
    await session.execute(delete(LawCorpusRollbackApproval))
    await session.execute(delete(LawCorpusUpdateApproval))
    await session.execute(delete(LawSourceWatch))
    await session.execute(delete(LawCorpusUpdate))
    await session.commit()
    yield


async def _update(
    session,
    *,
    days_ago: int,
    status: str,
    law_code: str = "PIPL",
) -> str:
    created = datetime.now(UTC) - timedelta(days=days_ago)
    item = LawCorpusUpdate(
        law_code=law_code,
        law_name="个人信息保护法",
        corpus_version="2026.12.3",
        previous_version="2026.12.2",
        status=status,
        created_by="admin@idca.local",
        created_at=created,
        applied_at=created if status == "applied" else None,
    )
    session.add(item)
    await session.commit()
    return item.id


async def _watch(session, draft_update_id: str) -> None:
    item = LawSourceWatch(
        law_code="PIPL",
        law_name="个人信息保护法",
        url=f"https://example.gov.cn/{draft_update_id[:8]}",
        draft_update_id=draft_update_id,
        draft_signature="sig",
    )
    session.add(item)
    await session.commit()


async def test_purges_only_old_terminal_updates(session):
    old_applied = await _update(session, days_ago=400, status="applied")
    old_discarded = await _update(session, days_ago=400, status="discarded")
    old_rolled_back = await _update(session, days_ago=400, status="rolled_back")
    old_pending = await _update(session, days_ago=400, status="pending")
    recent_applied = await _update(session, days_ago=10, status="applied")

    deleted = await purge_corpus_updates(session, days=180)
    assert deleted == 3

    remaining = {row.id for row in await session.scalars(select(LawCorpusUpdate))}
    assert remaining == {old_pending, recent_applied}
    for gone in (old_applied, old_discarded, old_rolled_back):
        assert gone not in remaining


async def test_skips_updates_referenced_by_watch(session):
    referenced = await _update(session, days_ago=400, status="applied")
    await _watch(session, referenced)
    unreferenced = await _update(session, days_ago=400, status="discarded")

    deleted = await purge_corpus_updates(session, days=180)
    assert deleted == 1

    remaining = {row.id for row in await session.scalars(select(LawCorpusUpdate))}
    assert remaining == {referenced}
    assert unreferenced not in remaining


async def test_removes_approval_rows_with_update(session):
    update_id = await _update(session, days_ago=400, status="discarded")
    session.add_all(
        [
            LawCorpusUpdateApproval(
                update_id=update_id,
                approver_email="a@idca.local",
                decision="approved",
            ),
            LawCorpusRollbackApproval(
                update_id=update_id,
                approver_email="b@idca.local",
                decision="pending",
            ),
        ]
    )
    await session.commit()

    deleted = await purge_corpus_updates(session, days=180)
    assert deleted == 1
    assert await session.scalar(select(LawCorpusUpdateApproval.id)) is None
    assert await session.scalar(select(LawCorpusRollbackApproval.id)) is None


async def test_dry_run_counts_without_deleting(session):
    await _update(session, days_ago=400, status="applied")

    assert await purge_corpus_updates(session, days=180, dry_run=True) == 1
    assert await session.scalar(select(LawCorpusUpdate.id)) is not None

    assert await purge_corpus_updates(session, days=180) == 1
    assert await session.scalar(select(LawCorpusUpdate.id)) is None


async def test_keeps_update_exactly_on_cutoff(session):
    now = datetime.now(UTC)
    at_cutoff = await _update(session, days_ago=180, status="applied")
    just_expired = await _update(session, days_ago=181, status="applied")

    item = await session.get(LawCorpusUpdate, at_cutoff)
    # 边界按「早于」判断：精确落在截止时刻的单据不删
    item.created_at = now - timedelta(days=180)
    await session.commit()

    deleted = await purge_corpus_updates(session, days=180, now=now)
    assert deleted == 1
    remaining = {row.id for row in await session.scalars(select(LawCorpusUpdate))}
    assert remaining == {at_cutoff}
    assert just_expired not in remaining


async def test_rejects_non_positive_days(session):
    with pytest.raises(ValueError, match="保留天数必须大于 0"):
        await purge_corpus_updates(session, days=0)


async def test_removes_impact_notices_with_purged_update_and_keeps_unrelated(session):
    """清理更新单时显式删除其复查提示（SQLite 未开外键也不会留孤儿行）。"""
    purged_update = await _update(session, days_ago=400, status="discarded")
    keep_update = await _update(session, days_ago=10, status="applied")
    old_pending = await _update(session, days_ago=400, status="pending")

    review_a = Review(
        tenant_id="tenant-purge",
        document_id="doc-purge-a",
        document_filename="purge-a.txt",
        status="completed",
    )
    review_b = Review(
        tenant_id="tenant-other",
        document_id="doc-purge-b",
        document_filename="purge-b.txt",
        status="completed",
    )
    review_keep = Review(
        tenant_id="tenant-purge",
        document_id="doc-purge-keep",
        document_filename="keep.txt",
        status="completed",
    )
    session.add_all([review_a, review_b, review_keep])
    await session.flush()
    purged_notice_a = LawImpactNotice(
        tenant_id="tenant-purge",
        update_id=purged_update,
        review_id=review_a.id,
        status="open",
        finding_ids=["f-purge-a"],
    )
    # 同一更新单在另一租户的提示也在清理范围内
    purged_notice_b = LawImpactNotice(
        tenant_id="tenant-other",
        update_id=purged_update,
        review_id=review_b.id,
        status="snoozed",
        finding_ids=["f-purge-b"],
    )
    keep_notice = LawImpactNotice(
        tenant_id="tenant-purge",
        update_id=keep_update,
        review_id=review_keep.id,
        status="open",
        finding_ids=["f-keep"],
    )
    pending_notice = LawImpactNotice(
        tenant_id="tenant-purge",
        update_id=old_pending,
        review_id=review_a.id,
        status="open",
        finding_ids=["f-pending"],
    )
    session.add_all(
        [purged_notice_a, purged_notice_b, keep_notice, pending_notice]
    )
    await session.commit()
    purged_ids = {purged_notice_a.id, purged_notice_b.id}
    kept_ids = {keep_notice.id, pending_notice.id}
    all_ids = purged_ids | kept_ids
    assert len(all_ids) == 4

    # dry_run：只统计待删更新单，不删更新单也不删提示
    assert await purge_corpus_updates(session, days=180, dry_run=True) == 1
    remaining = {
        row.id
        for row in await session.scalars(
            select(LawImpactNotice).execution_options(populate_existing=True)
        )
    }
    assert remaining == all_ids

    # 真实清理：被删更新单的跨租户提示全部删除；无关提示（含未到期待审单）保留
    assert await purge_corpus_updates(session, days=180) == 1
    remaining = {
        row.id
        for row in await session.scalars(
            select(LawImpactNotice).execution_options(populate_existing=True)
        )
    }
    assert remaining == kept_ids
    assert purged_ids.isdisjoint(remaining)
    assert await session.scalar(
        select(LawCorpusUpdate.id)
        .where(LawCorpusUpdate.id == purged_update)
        .execution_options(populate_existing=True)
    ) is None
    assert await session.scalar(
        select(LawCorpusUpdate.id)
        .where(LawCorpusUpdate.id == keep_update)
        .execution_options(populate_existing=True)
    ) == keep_update
    assert pending_notice.id in remaining