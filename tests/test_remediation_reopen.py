from conftest import TENANT_A, auth_header

from idca.platform.audit import list_audit_logs

TASK_PATH = "/api/v1/remediation/tasks"


async def _create(client, tokens) -> str:
    response = await client.post(
        TASK_PATH,
        json={
            "title": "重开任务",
            "source": "review",
            "severity": "high",
            "owner_email": "owner@idca.local",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def _transition(client, tokens, task_id: str, action: str, note: str = "ok"):
    return await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": action, "note": note},
        headers=auth_header(tokens["reviewer"]),
    )


async def _close(client, tokens, task_id: str) -> None:
    for action in ("start", "submit", "approve", "close"):
        response = await _transition(client, tokens, task_id, action)
        assert response.status_code == 200, response.text


async def test_reopen_closed_task(client, tokens, session):
    task_id = await _create(client, tokens)
    await _close(client, tokens, task_id)

    reopened = await _transition(
        client, tokens, task_id, "reopen", "监管补充问询，需要再次整改"
    )
    assert reopened.status_code == 200, reopened.text
    data = reopened.json()["data"]
    assert data["status"] == "open"
    assert data["reminder_sent_at"] is None
    assert data["escalated_at"] is None
    assert data["events"][-1]["action"] == "reopen"
    assert data["events"][-1]["from_status"] == "closed"
    assert data["events"][-1]["to_status"] == "open"
    assert "监管补充问询" in data["events"][-1]["note"]

    rows, total = await list_audit_logs(
        session, TENANT_A, event="remediation_task_transitioned", limit=5
    )
    assert total >= 1
    assert rows[0].detail["task_id"] == task_id
    assert rows[0].detail["action"] == "reopen"


async def test_reopen_requires_reason(client, tokens):
    task_id = await _create(client, tokens)
    await _close(client, tokens, task_id)

    response = await _transition(client, tokens, task_id, "reopen", "   ")
    assert response.status_code == 422
    assert "重开必须填写理由" in response.json()["message"]


async def test_reopen_only_from_closed(client, tokens):
    task_id = await _create(client, tokens)

    response = await _transition(client, tokens, task_id, "reopen", "还没关闭就重开")
    assert response.status_code == 422
    assert "当前状态为 open" in response.json()["message"]
