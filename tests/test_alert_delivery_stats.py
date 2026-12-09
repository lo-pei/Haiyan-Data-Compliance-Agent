"""通知投递统计：近 N 天成功率与失败事件（租户内）。"""

from datetime import UTC, datetime, timedelta

import pytest_asyncio
from conftest import TENANT_A, TENANT_B, auth_header
from sqlalchemy import delete

from idca.platform.alert_delivery import record_delivery
from idca.platform.db import init_db
from idca.platform.models import AlertDelivery

PATH = "/api/v1/alert-deliveries/stats"


@pytest_asyncio.fixture(autouse=True)
async def _clean(session):
    await init_db()
    await session.execute(delete(AlertDelivery))
    await session.commit()
    yield


async def _record(
    session,
    *,
    event: str,
    delivered: bool,
    days_ago: int = 1,
    tenant: str = TENANT_A,
    channel: str = "webhook",
    error: str = "",
):
    return await record_delivery(
        session,
        tenant_id=tenant,
        event=event,
        target="https://hook.example.com/stats",
        payload={"event": event},
        delivered=delivered,
        channel=channel,
        error=error,
        now=datetime.now(UTC) - timedelta(days=days_ago),
    )


async def test_stats_counts_and_success_rate(client, tokens, session):
    await _record(session, event="stats-task", delivered=True)
    await _record(session, event="stats-task", delivered=True, days_ago=2)
    await _record(session, event="stats-task", delivered=False)
    await _record(session, event="stats-law", delivered=False, days_ago=3)
    # 窗口外（30 天前）不计入
    await _record(session, event="stats-old", delivered=False, days_ago=30)
    # 其他租户不计入
    await _record(session, event="stats-task", delivered=True, tenant=TENANT_B)

    response = await client.get(PATH, headers=auth_header(tokens["reviewer"]))
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["window_days"] == 7
    assert data["total"] == 4
    assert data["sent"] == 2
    assert data["failed"] == 2
    assert data["success_rate"] == 0.5
    assert data["by_event"][0] == {
        "event": "stats-task",
        "sent": 2,
        "failed": 1,
        "total": 3,
    }
    assert data["by_event"][1]["event"] == "stats-law"


async def test_stats_channel_and_daily(client, tokens, session):
    await _record(session, event="stats-mail", delivered=True, channel="email", days_ago=2)
    await _record(session, event="stats-mail", delivered=False, channel="email", days_ago=3)
    await _record(session, event="stats-hook", delivered=True, days_ago=1)

    response = await client.get(
        f"{PATH}?days=7", headers=auth_header(tokens["reviewer"])
    )
    data = response.json()["data"]

    channels = {item["channel"]: item for item in data["by_channel"]}
    assert channels["email"] == {"channel": "email", "sent": 1, "failed": 1, "total": 2}
    assert channels["webhook"]["sent"] == 1

    assert len(data["daily"]) == 7
    assert sum(point["sent"] for point in data["daily"]) == data["sent"] == 2
    assert sum(point["failed"] for point in data["daily"]) == data["failed"] == 1
    dates = [point["date"] for point in data["daily"]]
    assert dates == sorted(dates)


async def test_stats_failure_reasons(client, tokens, session):
    await _record(session, event="r1", delivered=False, error="request timeout after 5s")
    await _record(session, event="r2", delivered=False, error="getaddrinfo failed")
    await _record(session, event="r3", delivered=False, error="HTTP 502 bad gateway")
    await _record(session, event="r4", delivered=False, error="boom")
    # record_delivery 会把空 error 归一为「推送失败」，这里直接落一行空错误覆盖「无错误信息」桶
    session.add(
        AlertDelivery(
            tenant_id=TENANT_A,
            channel="webhook",
            event="r5",
            target="https://hook.example.com/stats",
            payload="{}",
            payload_digest="",
            status="failed",
            attempts=1,
            last_error="",
        )
    )
    await session.commit()
    await _record(session, event="ok", delivered=True)

    response = await client.get(
        f"{PATH}?days=7", headers=auth_header(tokens["reviewer"])
    )
    data = response.json()["data"]
    reasons = {item["reason"]: item["count"] for item in data["by_reason"]}
    assert reasons == {
        "超时": 1,
        "域名解析": 1,
        "HTTP 5xx": 1,
        "其他": 1,
        "无错误信息": 1,
    }
    assert sum(reasons.values()) == data["failed"] == 5


async def test_stats_window_parameter_and_isolation(client, tokens, session):
    await _record(session, event="stats-recent", delivered=True, days_ago=2)
    await _record(session, event="stats-window", delivered=False, days_ago=10)

    week = await client.get(PATH, headers=auth_header(tokens["reviewer"]))
    assert week.json()["data"]["total"] == 1

    month = await client.get(
        f"{PATH}?days=30", headers=auth_header(tokens["reviewer"])
    )
    assert month.json()["data"]["total"] == 2

    outsider = await client.get(PATH, headers=auth_header(tokens["outsider"]))
    assert outsider.json()["data"]["total"] == 0

    invalid = await client.get(
        f"{PATH}?days=0", headers=auth_header(tokens["reviewer"])
    )
    assert invalid.status_code == 422