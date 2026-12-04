"""按严重度配置整改告警接收人：设置读写、租户隔离、通知路径接入（CR-167）。"""

from datetime import UTC, datetime, timedelta

from conftest import auth_header

from idca.domains.compliance import remediation_alerts
from idca.domains.compliance.remediation_watch import run_remediation_watch
from idca.platform.config import get_settings

RECIPIENTS_PATH = "/api/v1/settings/remediation-alert-recipients"
TASK_PATH = "/api/v1/remediation/tasks"


async def _read(client, token: str) -> dict:
    response = await client.get(RECIPIENTS_PATH, headers=auth_header(token))
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _write(client, token: str, payload: dict):
    return await client.put(
        RECIPIENTS_PATH, json=payload, headers=auth_header(token)
    )


async def _clear(client, token: str) -> None:
    response = await _write(client, token, {"by_severity": None})
    assert response.status_code == 200, response.text


async def _create_task(client, tokens, **overrides) -> str:
    payload = {
        "title": "按严重度配置接收人",
        "source": "review",
        "source_id": "review-001",
        "severity": "high",
        "owner_email": "owner@idca.local",
    }
    payload.update(overrides)
    response = await client.post(
        TASK_PATH, json=payload, headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def test_unconfigured_tenant_follows_global(client, tokens, monkeypatch):
    monkeypatch.setattr(
        get_settings(), "remediation_alert_recipients", "global@idca.local"
    )
    data = await _read(client, tokens["outsider"])
    assert data["by_severity"] is None
    assert set(data["effective_by_severity"]) == {"high", "medium", "low"}
    # 全局配置不分档：三档生效值相同
    for severity in ("high", "medium", "low"):
        assert data["effective_by_severity"][severity] == ["global@idca.local"]
        assert data["global_by_severity"][severity] == ["global@idca.local"]
    assert data["max_recipients"] == 10


async def test_update_persists_and_normalizes(client, tokens):
    try:
        response = await _write(
            client,
            tokens["admin"],
            {
                "by_severity": {
                    "high": [" Alert@IDCA.local ", "alert@idca.local", "", "  "],
                    "medium": [],
                    "low": ["backup@idca.local"],
                }
            },
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        # 去空、去重、小写；空列表不落库
        assert data["by_severity"] == {
            "high": ["alert@idca.local"],
            "low": ["backup@idca.local"],
        }
        # 整表替换：未配置的 medium 没有接收人、不回落全局
        assert data["effective_by_severity"]["medium"] == []
        assert data["updated_by"] == "admin@idca.local"
        assert data["updated_at"] is not None

        again = await _read(client, tokens["reviewer"])
        assert again["by_severity"] == {
            "high": ["alert@idca.local"],
            "low": ["backup@idca.local"],
        }
    finally:
        await _clear(client, tokens["admin"])


async def test_override_is_tenant_scoped(client, tokens):
    try:
        await _write(
            client, tokens["admin"], {"by_severity": {"high": ["a@idca.local"]}}
        )
        other = await _read(client, tokens["outsider"])
        assert other["by_severity"] is None
    finally:
        await _clear(client, tokens["admin"])


async def test_watch_uses_tenant_recipients_by_severity(client, tokens, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "remediation_alert_webhook_url", "https://hook.example.com/remediation"
    )
    monkeypatch.setattr(settings, "remediation_alert_recipients", "global@idca.local")
    sent: list[dict] = []

    async def fake_send(payload: dict) -> bool:
        sent.append(payload)
        return True

    monkeypatch.setattr(remediation_alerts, "send_alert", fake_send)
    try:
        await _write(
            client,
            tokens["admin"],
            {"by_severity": {"high": ["tenant-high@idca.local"]}},
        )
        high_id = await _create_task(
            client,
            tokens,
            title="高危急告",
            severity="high",
            due_at=(datetime.now(UTC) - timedelta(hours=2)).isoformat(),
        )
        medium_id = await _create_task(
            client,
            tokens,
            title="中危急告",
            severity="medium",
            due_at=(datetime.now(UTC) - timedelta(hours=2)).isoformat(),
        )
        summary = await run_remediation_watch(reminder_hours=24)
        assert summary["escalated"] >= 2

        by_task = {item["task_id"]: item for item in sent}
        # 高危走租户配置的接收人
        assert by_task[high_id]["recipients"] == ["tenant-high@idca.local"]
        # 整表替换：medium 未配置即无接收人，不回落全局
        assert by_task[medium_id]["recipients"] == []
    finally:
        await _clear(client, tokens["admin"])


async def test_transfer_webhook_uses_tenant_recipients(client, tokens, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(
        settings, "remediation_alert_webhook_url", "https://hook.example.com/remediation"
    )
    monkeypatch.setattr(settings, "remediation_alert_recipients", "global@idca.local")
    sent: list[dict] = []

    async def fake_send(payload: dict) -> bool:
        sent.append(payload)
        return True

    monkeypatch.setattr(remediation_alerts, "send_alert", fake_send)
    try:
        await _write(
            client,
            tokens["admin"],
            {"by_severity": {"high": ["tenant-high@idca.local"]}},
        )
        task_id = await _create_task(client, tokens, title="转派走租户接收人")
        response = await client.patch(
            f"{TASK_PATH}/{task_id}",
            json={"owner_email": "new@idca.local"},
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 200, response.text
        transfer = [item for item in sent if item["task_id"] == task_id]
        assert transfer
        assert transfer[-1]["event"] == "remediation_task_transferred"
        assert transfer[-1]["recipients"] == ["tenant-high@idca.local"]
    finally:
        await _clear(client, tokens["admin"])


def test_email_recipients_prefers_configured_then_owner():
    assert remediation_alerts.email_recipients(
        "owner@idca.local", ["tenant@idca.local"]
    ) == ["tenant@idca.local"]
    # 该档无接收人时回落任务责任人（与全局未配置时的既有语义一致）
    assert remediation_alerts.email_recipients("owner@idca.local", []) == [
        "owner@idca.local"
    ]


async def test_invalid_payload_rejected(client, tokens):
    unknown = await _write(
        client, tokens["admin"], {"by_severity": {"critical": ["a@idca.local"]}}
    )
    assert unknown.status_code == 422, unknown.text
    too_many = await _write(
        client,
        tokens["admin"],
        {
            "by_severity": {
                "high": [f"user{index}@idca.local" for index in range(11)]
            }
        },
    )
    assert too_many.status_code == 422, too_many.text


async def test_update_requires_settings_write(client, tokens):
    for key in ("reviewer", "auditor", "outsider"):
        response = await _write(
            client, tokens[key], {"by_severity": {"high": ["a@idca.local"]}}
        )
        assert response.status_code == 403, f"{key}: {response.text}"


async def test_update_writes_audit(client, tokens):
    try:
        await _write(
            client,
            tokens["admin"],
            {"by_severity": {"high": ["a@idca.local"], "low": ["b@idca.local"]}},
        )
        response = await client.get(
            "/api/v1/audit-logs",
            headers=auth_header(tokens["admin"]),
            params={"event": "settings_updated", "limit": 20},
        )
        items = response.json()["data"]["items"]
        matched = [
            item
            for item in items
            if item["detail"].get("section") == "remediation_alert_recipients"
        ]
        assert matched
        assert matched[0]["detail"]["overridden"] is True
        assert matched[0]["detail"]["counts"] == {"high": 1, "low": 1}
        assert matched[0]["actor_email"] == "admin@idca.local"
    finally:
        await _clear(client, tokens["admin"])