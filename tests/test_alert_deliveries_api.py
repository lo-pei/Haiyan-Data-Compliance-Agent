import pytest_asyncio
from conftest import TENANT_A, auth_header

from idca.platform.alert_delivery import record_delivery
from idca.platform.audit import list_audit_logs
from idca.platform.db import init_db

PATH = "/api/v1/alert-deliveries"


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    await init_db()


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
