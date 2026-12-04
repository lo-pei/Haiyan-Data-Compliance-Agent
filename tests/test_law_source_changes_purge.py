"""来源变化历史留存清理：只删过期且已确认记录，预演与非法天数校验。"""

from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from idca.domains.law.retention import purge_source_changes
from idca.platform.db import init_db
from idca.platform.models import LawSourceChange


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready(session):
    await init_db()
    await session.execute(delete(LawSourceChange))
    await session.commit()
    yield


async def _change(
    session,
    *,
    days_ago: int,
    acknowledged: bool,
    source_id: str = "source-a",
) -> LawSourceChange:
    detected = datetime.now(UTC) - timedelta(days=days_ago)
    item = LawSourceChange(
        source_id=source_id,
        law_code="PIPL",
        changed_sections=["第四十五条"],
        content_hash="a" * 64,
        trigger="auto",
        detected_at=detected,
        acknowledged_at=detected if acknowledged else None,
        acknowledged_by="ops@example.com" if acknowledged else "",
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return item


async def test_purges_only_old_acknowledged_changes(session):
    old_ack = await _change(session, days_ago=200, acknowledged=True)
    old_pending = await _change(session, days_ago=200, acknowledged=False)
    recent_ack = await _change(session, days_ago=10, acknowledged=True)
    # 全租户共享：不同来源的过期已确认记录一并清理
    other_source_ack = await _change(
        session, days_ago=190, acknowledged=True, source_id="source-b"
    )

    deleted = await purge_source_changes(session, days=180)
    assert deleted == 2

    remaining = {row.id for row in await session.scalars(select(LawSourceChange))}
    assert remaining == {old_pending.id, recent_ack.id}
    assert old_ack.id not in remaining
    assert other_source_ack.id not in remaining


async def test_dry_run_counts_without_deleting(session):
    await _change(session, days_ago=200, acknowledged=True)

    assert await purge_source_changes(session, days=180, dry_run=True) == 1
    assert await session.scalar(select(LawSourceChange.id)) is not None

    assert await purge_source_changes(session, days=180) == 1
    assert await session.scalar(select(LawSourceChange.id)) is None


async def test_keeps_record_exactly_on_cutoff(session):
    now = datetime.now(UTC)
    at_cutoff = await _change(session, days_ago=180, acknowledged=True)
    # 把发现时间精确落在截止时刻，边界按「早于」判断，不应被删除
    at_cutoff.detected_at = now - timedelta(days=180)
    await session.commit()
    just_expired = await _change(session, days_ago=181, acknowledged=True)

    deleted = await purge_source_changes(session, days=180, now=now)
    assert deleted == 1
    remaining = {row.id for row in await session.scalars(select(LawSourceChange))}
    assert remaining == {at_cutoff.id}
    assert just_expired.id not in remaining


async def test_rejects_non_positive_days(session):
    with pytest.raises(ValueError, match="保留天数必须大于 0"):
        await purge_source_changes(session, days=0)
