"""投递记录留存清理：只删过期已送达记录，失败记录保留。"""

from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from conftest import TENANT_A
from sqlalchemy import delete, select

from idca.platform.alert_delivery import (
    STATUS_FAILED,
    STATUS_SENT,
    purge_sent,
    record_delivery,
)
from idca.platform.db import init_db
from idca.platform.models import AlertDelivery


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready(session):
    await init_db()
    await session.execute(delete(AlertDelivery))
    await session.commit()
    yield


async def _record(session, *, days_ago: int, delivered: bool) -> AlertDelivery:
    now = datetime.now(UTC) - timedelta(days=days_ago)
    return await record_delivery(
        session,
        tenant_id=TENANT_A,
        event="remediation_task_escalated",
        target="https://hook.example.com/purge",
        payload={"event": "purge"},
        delivered=delivered,
        now=now,
    )


async def test_purges_only_old_sent_records(session):
    old_sent = await _record(session, days_ago=120, delivered=True)
    old_failed = await _record(session, days_ago=120, delivered=False)
    recent_sent = await _record(session, days_ago=10, delivered=True)

    deleted = await purge_sent(session, days=90)
    assert deleted == 1

    rows = list(await session.scalars(select(AlertDelivery)))
    remaining = {row.id: row.status for row in rows}
    assert remaining == {
        old_failed.id: STATUS_FAILED,
        recent_sent.id: STATUS_SENT,
    }
    assert old_sent.id not in remaining


async def test_dry_run_counts_without_deleting(session):
    await _record(session, days_ago=120, delivered=True)

    assert await purge_sent(session, days=90, dry_run=True) == 1
    total = await session.scalar(select(AlertDelivery.id))
    assert total is not None
    assert await purge_sent(session, days=90) == 1
    assert await session.scalar(select(AlertDelivery.id)) is None


async def test_rejects_non_positive_days(session):
    with pytest.raises(ValueError, match="保留天数必须大于 0"):
        await purge_sent(session, days=0)
