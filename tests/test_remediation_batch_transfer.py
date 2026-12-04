"""批量转派：逐条转派并给出跳过原因，通知复用单条转派语义。"""

from conftest import TENANT_A, auth_header
from sqlalchemy import select

from idca.domains.compliance import remediation_alerts
from idca.platform.audit import list_audit_logs
from idca.platform.config import get_settings
from idca.platform.models import AlertDelivery

TASK_PATH = "/api/v1/remediation/tasks"
BATCH_PATH = "/api/v1/remediation/tasks/batch-transfer"


def _payload(**overrides) -> dict:
    base = {
        "title": "批量转派",
        "source": "manual",
        "severity": "medium",
        "owner_email": "old@idca.local",
        "due_at": "2026-12-20T10:00:00+08:00",
    }
    base.update(overrides)
    return base


async def _create(client, tokens, **overrides) -> str:
    response = await client.post(
        TASK_PATH, json=_payload(**overrides), headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def _get(client, tokens, task_id: str) -> dict:
    response = await client.get(
        f"{TASK_PATH}/{task_id}", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _batch(client, tokens, **body):
    return await client.post(BATCH_PATH, json=body, headers=auth_header(tokens["reviewer"]))


async def test_batch_transfer_updates_all(client, tokens, session):
    ids = [await _create(client, tokens, title=f"批量任务 {index}") for index in range(3)]

    response = await _batch(
        client, tokens, task_ids=ids, owner_email="new@idca.local", note="统一转交"
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["requested"] == 3
    assert data["updated"] == 3
    assert data["skipped"] == 0
    assert [item["result"] for item in data["items"]] == ["updated"] * 3
    assert all(item["previous_owner"] == "old@idca.local" for item in data["items"])
    assert all(item["owner_email"] == "new@idca.local" for item in data["items"])

    for task_id in ids:
        detail = await _get(client, tokens, task_id)
        assert detail["owner_email"] == "new@idca.local"
        assert detail["events"][-1]["action"] == "update"
        assert "统一转交" in detail["events"][-1]["note"]

    rows, _ = await list_audit_logs(
        session, TENANT_A, event="remediation_task_batch_transferred", limit=5
    )
    assert rows
    assert rows[0].detail["task_ids"] == ids
    assert rows[0].detail["owner_email"] == "new@idca.local"
    assert rows[0].detail["updated"] == 3
    assert rows[0].detail["skipped"] == 0
    assert rows[0].detail["updated_task_ids"] == ids


async def test_batch_transfer_skips_closed_unchanged_and_missing(client, tokens):
    open_id = await _create(client, tokens)
    same_owner_id = await _create(client, tokens, owner_email="new@idca.local")
    closed_id = await _create(client, tokens, title="已关闭任务")
    for action in ("start", "submit", "approve", "close"):
        response = await client.post(
            f"{TASK_PATH}/{closed_id}/transition",
            json={"action": action, "note": "ok"},
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 200, response.text

    response = await _batch(
        client,
        tokens,
        task_ids=[open_id, same_owner_id, closed_id, "missing-id", open_id],
        owner_email="new@idca.local",
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    # 重复 ID 自动去重
    assert data["requested"] == 4
    assert data["updated"] == 1
    assert data["skipped"] == 3
    by_id = {item["task_id"]: item for item in data["items"]}
    assert by_id[open_id]["result"] == "updated"
    assert by_id[same_owner_id]["result"] == "skipped"
    assert by_id[same_owner_id]["reason"] == "责任人未变化"
    assert by_id[closed_id]["result"] == "skipped"
    assert by_id[closed_id]["reason"] == "已完成或已关闭的任务不能转派"
    assert by_id["missing-id"]["reason"] == "任务不存在"
    # 跳过的任务保持原责任人
    assert (await _get(client, tokens, closed_id))["owner_email"] == "old@idca.local"


async def test_batch_transfer_notifies_new_owner(client, tokens, session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "remediation_alert_webhook_url", "https://hook.example.com/remediation"
    )
    monkeypatch.setattr(settings, "remediation_alert_recipients", "lead@idca.local")
    first = await _create(client, tokens, title="通知一")
    second = await _create(client, tokens, title="通知二")

    sent: list[dict] = []

    async def fake_send(payload: dict) -> bool:
        sent.append(payload)
        return True

    monkeypatch.setattr(remediation_alerts, "send_alert", fake_send)

    response = await _batch(
        client, tokens, task_ids=[first, second], owner_email="new@idca.local"
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["updated"] == 2

    assert {payload["task_id"] for payload in sent} == {first, second}
    assert all(payload["event"] == "remediation_task_transferred" for payload in sent)
    assert all(payload["previous_owner"] == "old@idca.local" for payload in sent)
    assert all(payload["owner_email"] == "new@idca.local" for payload in sent)
    assert all(payload["recipients"] == ["lead@idca.local"] for payload in sent)

    rows = list(
        await session.scalars(
            select(AlertDelivery).where(AlertDelivery.related_id.in_([first, second]))
        )
    )
    assert len(rows) == 2
    assert {row.related_id for row in rows} == {first, second}
    assert all(row.channel == "webhook" and row.status == "sent" for row in rows)


async def test_batch_transfer_notify_failure_does_not_block(client, tokens, session, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "remediation_alert_webhook_url", "https://hook.example.com/remediation"
    )
    task_id = await _create(client, tokens)

    async def failing_send(payload: dict) -> bool:
        return False

    monkeypatch.setattr(remediation_alerts, "send_alert", failing_send)

    response = await _batch(client, tokens, task_ids=[task_id], owner_email="new@idca.local")
    assert response.status_code == 200, response.text
    # 通知失败不影响转派本身，失败投递留痕可重投
    assert response.json()["data"]["updated"] == 1
    assert (await _get(client, tokens, task_id))["owner_email"] == "new@idca.local"
    rows = list(
        await session.scalars(
            select(AlertDelivery).where(AlertDelivery.related_id == task_id)
        )
    )
    assert rows and rows[0].status == "failed"


async def test_batch_transfer_validation(client, tokens):
    empty = await _batch(client, tokens, task_ids=[], owner_email="new@idca.local")
    assert empty.status_code == 422

    too_many = await _batch(
        client, tokens, task_ids=[f"id-{index}" for index in range(51)],
        owner_email="new@idca.local",
    )
    assert too_many.status_code == 422

    blank_owner = await _batch(client, tokens, task_ids=["whatever"], owner_email="   ")
    assert blank_owner.status_code == 422
    assert "接收人不能为空" in blank_owner.json()["message"]


async def test_batch_transfer_permissions_and_tenant_scope(client, tokens):
    task_id = await _create(client, tokens)

    auditor = await client.post(
        BATCH_PATH,
        json={"task_ids": [task_id], "owner_email": "x@idca.local"},
        headers=auth_header(tokens["auditor"]),
    )
    assert auditor.status_code == 403

    # 他租户看不到该任务：按不存在跳过，不会跨租户转派
    outsider = await client.post(
        BATCH_PATH,
        json={"task_ids": [task_id], "owner_email": "x@idca.local"},
        headers=auth_header(tokens["outsider"]),
    )
    assert outsider.status_code == 200, outsider.text
    assert outsider.json()["data"]["updated"] == 0
    assert outsider.json()["data"]["skipped"] == 1
    assert outsider.json()["data"]["items"][0]["reason"] == "任务不存在"
    assert (await _get(client, tokens, task_id))["owner_email"] == "old@idca.local"