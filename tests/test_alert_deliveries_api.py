from datetime import UTC, datetime, timedelta

import pytest_asyncio
from conftest import TENANT_A, TENANT_B, auth_header

from idca.platform.alert_delivery import record_delivery
from idca.platform.audit import list_audit_logs
from idca.platform.db import init_db

PATH = "/api/v1/alert-deliveries"


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    await init_db()


def _iso(value: datetime) -> str:
    """查询串用 Z 表示 UTC，避免 `+00:00` 里的加号被解码成空格。"""
    return value.isoformat().replace("+00:00", "Z")


async def _record(session, **overrides):
    params = {
        "tenant_id": TENANT_A,
        "event": "remediation_task_escalated",
        "target": "https://hook.example.com/delivery",
        "payload": {"event": "remediation_task_escalated"},
        "delivered": False,
        "related_id": "task-delivery",
    }
    params.update(overrides)
    return await record_delivery(session, **params)


async def test_lists_and_filters(client, tokens, session):
    failed = await _record(session)
    sent = await _record(session, event="law_source_failed", delivered=True)

    listing = await client.get(PATH, headers=auth_header(tokens["reviewer"]))
    assert listing.status_code == 200
    ids = {item["id"] for item in listing.json()["data"]["items"]}
    assert {failed.id, sent.id} <= ids

    only_failed = await client.get(
        f"{PATH}?status=failed", headers=auth_header(tokens["reviewer"])
    )
    statuses = {item["status"] for item in only_failed.json()["data"]["items"]}
    assert statuses == {"failed"}

    by_event = await client.get(
        f"{PATH}?event=law_source_failed", headers=auth_header(tokens["reviewer"])
    )
    events = {item["event"] for item in by_event.json()["data"]["items"]}
    assert events == {"law_source_failed"}

    email_sent = await _record(
        session,
        event="test_channel_filter",
        delivered=True,
        channel="email",
    )
    by_channel = await client.get(
        f"{PATH}?channel=email&event=test_channel_filter",
        headers=auth_header(tokens["reviewer"]),
    )
    channel_items = by_channel.json()["data"]["items"]
    assert [item["id"] for item in channel_items] == [email_sent.id]
    assert channel_items[0]["channel"] == "email"

    bad_channel = await client.get(
        f"{PATH}?channel=sms", headers=auth_header(tokens["reviewer"])
    )
    assert bad_channel.status_code == 422

    incident = await _record(
        session,
        event="incident_notification",
        related_id="incident-1",
        delivered=True,
    )
    by_related = await client.get(
        f"{PATH}?event=incident_notification&related_id=incident-1",
        headers=auth_header(tokens["reviewer"]),
    )
    related_data = by_related.json()["data"]
    assert [item["id"] for item in related_data["items"]] == [incident.id]
    assert related_data["total"] == 1
    no_related = await client.get(
        f"{PATH}?related_id=no-such-object",
        headers=auth_header(tokens["reviewer"]),
    )
    assert no_related.json()["data"]["items"] == []
    assert no_related.json()["data"]["total"] == 0


async def test_tenant_isolation(client, tokens, session):
    item = await _record(session)

    listing = await client.get(PATH, headers=auth_header(tokens["outsider"]))
    assert listing.status_code == 200
    assert all(row["id"] != item.id for row in listing.json()["data"]["items"])

    retry = await client.post(
        f"{PATH}/{item.id}/retry", headers=auth_header(tokens["outsider"])
    )
    assert retry.status_code == 404


async def test_retry_failed_delivery(client, tokens, session, monkeypatch):
    item = await _record(session)

    async def ok_sender(target: str, payload: dict) -> tuple[bool, str]:
        return True, ""

    monkeypatch.setattr("idca.platform.alert_delivery.post_payload", ok_sender)
    response = await client.post(
        f"{PATH}/{item.id}/retry", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "sent"
    assert data["attempts"] == 2
    assert data["next_attempt_at"] is None

    rows, total = await list_audit_logs(
        session, TENANT_A, event="alert_delivery_retried", limit=5
    )
    assert total >= 1
    assert rows[0].detail["delivery_id"] == item.id
    assert rows[0].detail["delivered"] is True


async def test_retry_sent_delivery_rejected(client, tokens, session):
    item = await _record(session, delivered=True)

    response = await client.post(
        f"{PATH}/{item.id}/retry", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 422
    assert "只有失败的投递可以重投" in response.json()["message"]


async def test_auditor_can_read_but_not_retry(client, tokens, session):
    item = await _record(session)

    listing = await client.get(PATH, headers=auth_header(tokens["auditor"]))
    assert listing.status_code == 200
    assert any(row["id"] == item.id for row in listing.json()["data"]["items"])

    retry = await client.post(
        f"{PATH}/{item.id}/retry", headers=auth_header(tokens["auditor"])
    )
    assert retry.status_code == 403

    batch = await client.post(
        f"{PATH}/retry-batch",
        json={"ids": [item.id]},
        headers=auth_header(tokens["auditor"]),
    )
    assert batch.status_code == 403


async def test_filters_by_time_range(client, tokens, session):
    old = await _record(session, now=datetime.now(UTC) - timedelta(days=10))
    recent = await _record(session, now=datetime.now(UTC))

    since = _iso(datetime.now(UTC) - timedelta(days=3))
    within = await client.get(
        f"{PATH}?since={since}", headers=auth_header(tokens["reviewer"])
    )
    ids = {row["id"] for row in within.json()["data"]["items"]}
    assert recent.id in ids
    assert old.id not in ids

    until = _iso(datetime.now(UTC) - timedelta(days=5))
    older = await client.get(
        f"{PATH}?until={until}", headers=auth_header(tokens["reviewer"])
    )
    ids = {row["id"] for row in older.json()["data"]["items"]}
    assert old.id in ids
    assert recent.id not in ids


async def test_filters_by_failure_reason(client, tokens, session):
    """失败原因筛选：按固定桶匹配失败记录，已送达与未知原因不混入。"""
    timeout = await _record(
        session,
        event="reason_timeout",
        target="https://hook.example.com/timeout",
        error="request timeout after 5s",
    )
    dns = await _record(
        session,
        event="reason_dns",
        target="https://hook.example.com/dns",
        error="getaddrinfo failed",
    )
    sent = await _record(
        session, event="reason_sent", target="https://hook.example.com/sent", delivered=True
    )

    async def _ids(query: str) -> set[str]:
        response = await client.get(
            f"{PATH}?limit=100&{query}", headers=auth_header(tokens["reviewer"])
        )
        assert response.status_code == 200, response.text
        return {row["id"] for row in response.json()["data"]["items"]}

    timeout_ids = await _ids("reason=超时")
    assert timeout.id in timeout_ids
    assert dns.id not in timeout_ids
    assert sent.id not in timeout_ids

    dns_ids = await _ids("reason=域名解析")
    assert dns.id in dns_ids
    assert timeout.id not in dns_ids

    # 原因筛选只针对失败记录，与 status=sent 组合时为空
    combined = await _ids("reason=超时&status=sent")
    assert timeout.id not in combined

    rejected = await client.get(
        f"{PATH}?reason=不存在的原因", headers=auth_header(tokens["reviewer"])
    )
    assert rejected.status_code == 422
    assert "失败原因不在可选范围" in rejected.json()["message"]


async def test_rejects_reversed_time_range(client, tokens):
    since = _iso(datetime.now(UTC))
    until = _iso(datetime.now(UTC) - timedelta(days=1))

    response = await client.get(
        f"{PATH}?since={since}&until={until}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 422
    assert "开始时间不能晚于结束时间" in response.json()["message"]


async def test_delivery_detail_includes_payload(client, tokens, session):
    item = await _record(session, payload={"event": "x", "title": "示例告警"})

    response = await client.get(
        f"{PATH}/{item.id}", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["id"] == item.id
    assert data["payload"] == {"event": "x", "title": "示例告警"}
    assert data["payload_digest"] == item.payload_digest

    missing = await client.get(
        f"{PATH}/missing-id", headers=auth_header(tokens["reviewer"])
    )
    assert missing.status_code == 404

    outsider = await client.get(
        f"{PATH}/{item.id}", headers=auth_header(tokens["outsider"])
    )
    assert outsider.status_code == 404


async def test_batch_retry_deliveries(client, tokens, session, monkeypatch):
    first = await _record(session)
    second = await _record(session, event="law_source_failed")

    calls: list[str] = []

    async def ok_sender(target: str, payload: dict) -> tuple[bool, str]:
        calls.append(target)
        return True, ""

    monkeypatch.setattr("idca.platform.alert_delivery.post_payload", ok_sender)
    response = await client.post(
        f"{PATH}/retry-batch",
        json={"ids": [first.id, second.id, first.id]},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    # 重复 id 去重后只投递两次
    assert data["attempted"] == 2
    assert data["succeeded"] == 2
    assert data["failed"] == 0
    assert {row["id"] for row in data["items"]} == {first.id, second.id}
    assert all(row["delivered"] for row in data["items"])
    assert len(calls) == 2

    rows, total = await list_audit_logs(
        session, TENANT_A, event="alert_deliveries_retried", limit=5
    )
    assert total >= 1
    assert rows[0].detail["succeeded"] == 2
    assert rows[0].detail["attempted"] == 2


async def test_batch_retry_validates_all_before_sending(
    client, tokens, session, monkeypatch
):
    failed = await _record(session)
    sent = await _record(session, delivered=True)

    calls: list[str] = []

    async def ok_sender(target: str, payload: dict) -> tuple[bool, str]:
        calls.append(target)
        return True, ""

    monkeypatch.setattr("idca.platform.alert_delivery.post_payload", ok_sender)
    response = await client.post(
        f"{PATH}/retry-batch",
        json={"ids": [failed.id, sent.id]},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 422
    assert "只有失败的投递可以重投" in response.json()["message"]
    assert calls == []

    missing = await client.post(
        f"{PATH}/retry-batch",
        json={"ids": [failed.id, "missing-id"]},
        headers=auth_header(tokens["reviewer"]),
    )
    assert missing.status_code == 404
    assert calls == []

    foreign = await _record(session, tenant_id=TENANT_B)
    cross = await client.post(
        f"{PATH}/retry-batch",
        json={"ids": [failed.id, foreign.id]},
        headers=auth_header(tokens["reviewer"]),
    )
    assert cross.status_code == 404
    assert calls == []


async def test_batch_retry_limits(client, tokens):
    too_many = await client.post(
        f"{PATH}/retry-batch",
        json={"ids": [f"id-{index}" for index in range(21)]},
        headers=auth_header(tokens["reviewer"]),
    )
    assert too_many.status_code == 422

    empty = await client.post(
        f"{PATH}/retry-batch",
        json={"ids": []},
        headers=auth_header(tokens["reviewer"]),
    )
    assert empty.status_code == 422
