from datetime import UTC, datetime, timedelta

from conftest import TENANT_A, auth_header

from idca.platform.audit import list_audit_logs

TASK_PATH = "/api/v1/remediation/tasks"


def _payload(**overrides) -> dict:
    base = {
        "title": "补充第三方共享的单独同意",
        "source": "review",
        "source_id": "review-001",
        "severity": "high",
        "owner_email": "owner@idca.local",
    }
    base.update(overrides)
    return base


async def test_create_task_starts_open(client, tokens, session):
    response = await client.post(
        TASK_PATH, json=_payload(), headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["status"] == "open"
    assert data["overdue"] is False
    assert [event["action"] for event in data["events"]] == ["create"]

    rows, total = await list_audit_logs(
        session, TENANT_A, event="remediation_task_created", limit=5
    )
    assert total >= 1
    assert rows[0].detail["source"] == "review"


async def test_full_transition_flow(client, tokens):
    created = await client.post(
        TASK_PATH, json=_payload(), headers=auth_header(tokens["reviewer"])
    )
    task_id = created.json()["data"]["id"]

    for action, expected in (
        ("start", "in_progress"),
        ("submit", "pending_review"),
    ):
        response = await client.post(
            f"{TASK_PATH}/{task_id}/transition",
            json={"action": action},
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 200, response.text
        assert response.json()["data"]["status"] == expected

    approved = await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": "approve", "note": "已补充单独同意并留存记录"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert approved.status_code == 200
    data = approved.json()["data"]
    assert data["status"] == "verified"
    assert data["verified_by"] == "reviewer@idca.local"
    assert data["verified_at"]
    assert data["verification_note"] == "已补充单独同意并留存记录"

    closed = await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": "close"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert closed.status_code == 200
    assert closed.json()["data"]["status"] == "closed"
    assert [event["action"] for event in closed.json()["data"]["events"]] == [
        "create",
        "start",
        "submit",
        "approve",
        "close",
    ]


async def test_invalid_transitions_and_reject_note(client, tokens):
    created = await client.post(
        TASK_PATH, json=_payload(), headers=auth_header(tokens["reviewer"])
    )
    task_id = created.json()["data"]["id"]

    illegal = await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": "approve"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert illegal.status_code == 422
    assert "不能执行" in illegal.json()["message"]

    for action in ("start", "submit"):
        await client.post(
            f"{TASK_PATH}/{task_id}/transition",
            json={"action": action},
            headers=auth_header(tokens["reviewer"]),
        )
    rejected = await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": "reject"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert rejected.status_code == 422
    assert "驳回必须填写理由" in rejected.json()["message"]

    with_note = await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": "reject", "note": "证据不足，补充告知截图"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert with_note.status_code == 200
    assert with_note.json()["data"]["status"] == "in_progress"


async def test_overdue_and_stats(client, tokens):
    yesterday = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    created = await client.post(
        TASK_PATH,
        json=_payload(title="逾期任务", due_at=yesterday),
        headers=auth_header(tokens["reviewer"]),
    )
    task_id = created.json()["data"]["id"]
    assert created.json()["data"]["overdue"] is True

    stats = await client.get(
        f"{TASK_PATH}/stats", headers=auth_header(tokens["reviewer"])
    )
    assert stats.status_code == 200
    assert stats.json()["data"]["overdue"] >= 1

    for action in ("start", "submit"):
        await client.post(
            f"{TASK_PATH}/{task_id}/transition",
            json={"action": action},
            headers=auth_header(tokens["reviewer"]),
        )
    await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": "approve", "note": "复验通过"},
        headers=auth_header(tokens["reviewer"]),
    )
    detail = await client.get(
        f"{TASK_PATH}/{task_id}", headers=auth_header(tokens["reviewer"])
    )
    assert detail.json()["data"]["overdue"] is False


async def test_list_filters_and_permissions(client, tokens):
    await client.post(
        TASK_PATH, json=_payload(title="筛选任务"), headers=auth_header(tokens["reviewer"])
    )
    listing = await client.get(
        f"{TASK_PATH}?status=open",
        headers=auth_header(tokens["reviewer"]),
    )
    assert listing.status_code == 200
    assert all(item["status"] == "open" for item in listing.json()["data"]["items"])

    forbidden = await client.post(
        TASK_PATH, json=_payload(), headers=auth_header(tokens["auditor"])
    )
    assert forbidden.status_code == 403


async def test_tenant_isolation(client, tokens):
    created = await client.post(
        TASK_PATH, json=_payload(), headers=auth_header(tokens["reviewer"])
    )
    task_id = created.json()["data"]["id"]
    other = await client.get(
        f"{TASK_PATH}/{task_id}", headers=auth_header(tokens["outsider"])
    )
    assert other.status_code == 404
