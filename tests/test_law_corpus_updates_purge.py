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
    LawSourceWatch,
)


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready(session):
    await init_db()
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