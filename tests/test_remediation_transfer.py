from conftest import TENANT_A, auth_header

from idca.platform.audit import list_audit_logs

TASK_PATH = "/api/v1/remediation/tasks"


def _payload(**overrides) -> dict:
    base = {
        "title": "转派与期限调整",
        "source": "manual",
        "severity": "medium",
        "owner_email": "old@idca.local",
        "due_at": "2026-12-20T10:00:00+08:00",
    }
    base.update(overrides)
    return base


async def _create(client, tokens) -> str:
    response = await client.post(
        TASK_PATH, json=_payload(), headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def _transition(client, tokens, task_id: str, action: str, note: str = "ok"):
    response = await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": action, "note": note},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_transfer_owner_and_change_due(client, tokens, session):
    task_id = await _create(client, tokens)

    response = await client.patch(
        f"{TASK_PATH}/{task_id}",
        json={
            "owner_email": "new@idca.local",
            "due_at": "2026-12-28T18:00:00+08:00",
            "note": "原责任人休假，转交合规二线",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["owner_email"] == "new@idca.local"
    assert data["due_at"].startswith("2026-12-28")
    assert data["events"][-1]["action"] == "update"
    assert "原责任人休假" in data["events"][-1]["note"]
    assert data["events"][-1]["from_status"] == data["events"][-1]["to_status"]

    rows, total = await list_audit_logs(
        session, TENANT_A, event="remediation_task_updated", limit=5
    )
    assert total >= 1
    assert rows[0].detail["task_id"] == task_id
    assert rows[0].detail["owner_email"] == "new@idca.local"


async def test_clear_due_and_reject_empty_update(client, tokens):
    task_id = await _create(client, tokens)

    cleared = await client.patch(
        f"{TASK_PATH}/{task_id}",
        json={"due_at": None},
        headers=auth_header(tokens["reviewer"]),
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["due_at"] is None
    assert "期限" in cleared.json()["data"]["events"][-1]["note"]

    empty = await client.patch(
        f"{TASK_PATH}/{task_id}",
        json={},
        headers=auth_header(tokens["reviewer"]),
    )
    assert empty.status_code == 422
    assert "没有需要更新" in empty.json()["message"]


async def test_closed_task_cannot_be_updated(client, tokens):
    task_id = await _create(client, tokens)
    for action in ("start", "submit", "approve", "close"):
        await _transition(client, tokens, task_id, action)

    response = await client.patch(
        f"{TASK_PATH}/{task_id}",
        json={"owner_email": "late@idca.local"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 422
    assert "不能转派或调整期限" in response.json()["message"]


async def test_transfer_permissions_and_tenant_scope(client, tokens):
    task_id = await _create(client, tokens)

    outsider = await client.patch(
        f"{TASK_PATH}/{task_id}",
        json={"owner_email": "x@idca.local"},
        headers=auth_header(tokens["outsider"]),
    )
    assert outsider.status_code == 404

    auditor = await client.patch(
        f"{TASK_PATH}/{task_id}",
        json={"owner_email": "x@idca.local"},
        headers=auth_header(tokens["auditor"]),
    )
    assert auditor.status_code == 403
