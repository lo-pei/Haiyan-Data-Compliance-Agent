"""同步告警：跨阈值通知、确认与静默。"""

import sqlite3

from conftest import TENANT_A, TENANT_B, auth_header
from sqlalchemy import select

from idca.domains.assets import service as asset_service
from idca.domains.assets.alerts import build_payload, send_alert, should_notify
from idca.domains.assets.service import AssetService
from idca.platform.config import get_settings
from idca.platform.errors import NotFoundError
from idca.platform.models import AlertDelivery, DataSource


def test_should_notify_only_on_threshold_crossing():
    # 未达阈值不通知，跨过阈值才通知，阈值以上继续失败不重复通知
    assert should_notify(0, 1, 2) == ""
    assert should_notify(1, 2, 2) == "sync_failed"
    assert should_notify(2, 3, 2) == ""
    assert should_notify(1, 3, 2) == "sync_failed"
    # 从阈值以上清零发恢复通知，阈值以下清零不发
    assert should_notify(2, 0, 2) == "sync_recovered"
    assert should_notify(1, 0, 2) == ""
    assert should_notify(0, 1, 1) == "sync_failed"


def test_build_payload_contains_source_and_failure_state():
    payload = build_payload(
        event="sync_failed",
        tenant_id=TENANT_A,
        source_id="src-1",
        name="订单库",
        kind="sqlite",
        status="error",
        consecutive_failures=2,
        previous_failures=1,
        threshold=2,
        last_error="DSN 未配置",
        last_attempt_at=None,
    )
    assert payload["event"] == "sync_failed"
    assert payload["source_id"] == "src-1"
    assert payload["consecutive_failures"] == 2
    assert payload["previous_failures"] == 1
    assert payload["threshold"] == 2
    assert payload["last_attempt_at"] is None
    assert payload["occurred_at"]


async def test_send_alert_without_webhook_returns_false(monkeypatch):
    monkeypatch.setattr(get_settings(), "asset_alert_webhook_url", "")
    assert await send_alert({"event": "sync_failed"}) is False


def _sqlite_source(path) -> None:
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE customers (id INTEGER, phone TEXT)")
    connection.execute("INSERT INTO customers VALUES (1, '13800138000')")
    connection.commit()
    connection.close()


async def _create_source(client, token: str, name: str) -> str:
    response = await client.post(
        "/api/v1/assets/sources",
        json={
            "name": name,
            "kind": "sqlite",
            "config": {"dsn_env": "IDCA_TEST_ALERT_DSN", "max_tables": 5},
        },
        headers=auth_header(token),
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def _sync(client, token: str, source_id: str, *, full: bool = False):
    query = "?full=true" if full else ""
    return await client.post(
        f"/api/v1/assets/sources/{source_id}/sync{query}",
        headers=auth_header(token),
    )


async def test_notification_fires_on_crossing_and_recovery(
    client, tokens, session, tmp_path, monkeypatch
):
    database = tmp_path / "alert-notify.db"
    _sqlite_source(database)
    source_id = await _create_source(client, tokens["admin"], "告警通知库")
    monkeypatch.delenv("IDCA_TEST_ALERT_DSN", raising=False)

    sent: list[dict] = []

    async def fake_send(payload: dict) -> bool:
        sent.append(payload)
        return True

    monkeypatch.setattr(asset_service, "send_alert", fake_send)

    for _ in range(2):
        failed = await _sync(client, tokens["admin"], source_id)
        assert failed.status_code >= 400, failed.text
    # 首次失败未达阈值，第二次跨过阈值只发一条
    assert [item["event"] for item in sent] == ["sync_failed"]
    assert sent[0]["consecutive_failures"] == 2
    assert sent[0]["previous_failures"] == 1

    deliveries = list(
        await session.scalars(
            select(AlertDelivery)
            .where(AlertDelivery.related_id == source_id)
            .order_by(AlertDelivery.created_at.asc())
        )
    )
    assert [row.event for row in deliveries] == ["sync_failed"]
    assert deliveries[0].status == "sent"
    assert deliveries[0].tenant_id == TENANT_A

    monkeypatch.setenv("IDCA_TEST_ALERT_DSN", f"sqlite:///{database.as_posix()}")
    ok = await _sync(client, tokens["admin"], source_id, full=True)
    assert ok.status_code == 200, ok.text
    assert [item["event"] for item in sent] == ["sync_failed", "sync_recovered"]

    await session.refresh(deliveries[0])
    recovered = list(
        await session.scalars(
            select(AlertDelivery).where(AlertDelivery.related_id == source_id)
        )
    )
    assert [row.event for row in recovered] == ["sync_failed", "sync_recovered"]


async def test_ack_silence_and_unmask(
    client, tokens, session, tmp_path, monkeypatch
):
    database = tmp_path / "alert-ack.db"
    _sqlite_source(database)
    source_id = await _create_source(client, tokens["admin"], "告警处理库")
    monkeypatch.delenv("IDCA_TEST_ALERT_DSN", raising=False)
    for _ in range(2):
        assert (await _sync(client, tokens["admin"], source_id)).status_code >= 400

    def alert_items(**params):
        return client.get(
            "/api/v1/assets/sync-alerts",
            params=params,
            headers=auth_header(tokens["admin"]),
        )

    listed = await alert_items(include_silenced="true")
    item = {row["source_id"]: row for row in listed.json()["data"]}[source_id]
    assert item["acknowledged_by"] == ""
    assert item["silenced"] is False

    acked = await client.post(
        f"/api/v1/assets/sources/{source_id}/alert/ack",
        headers=auth_header(tokens["admin"]),
    )
    assert acked.status_code == 200, acked.text
    assert acked.json()["data"]["acknowledged_by"] == "admin@idca.local"
    assert acked.json()["data"]["acknowledged_at"] is not None

    # 只读角色不能处理告警
    forbidden = await client.post(
        f"/api/v1/assets/sources/{source_id}/alert/ack",
        headers=auth_header(tokens["auditor"]),
    )
    assert forbidden.status_code == 403

    silenced = await client.post(
        f"/api/v1/assets/sources/{source_id}/alert/silence",
        json={"hours": 24},
        headers=auth_header(tokens["admin"]),
    )
    assert silenced.status_code == 200, silenced.text
    assert silenced.json()["data"]["silenced"] is True
    assert silenced.json()["data"]["silenced_until"] is not None

    # 默认清单排除静默源，显式请求可看到
    default_items = (await alert_items()).json()["data"]
    assert all(row["source_id"] != source_id for row in default_items)
    all_items = {
        row["source_id"]: row
        for row in (await alert_items(include_silenced="true")).json()["data"]
    }
    assert all_items[source_id]["silenced"] is True

    cleared = await client.post(
        f"/api/v1/assets/sources/{source_id}/alert/silence",
        json={"hours": 0},
        headers=auth_header(tokens["admin"]),
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data"]["silenced"] is False
    assert any(
        row["source_id"] == source_id for row in (await alert_items()).json()["data"]
    )

    audit = await client.get(
        "/api/v1/audit-logs",
        params={"event": "data_source_alert_acked", "limit": 10},
        headers=auth_header(tokens["admin"]),
    )
    assert audit.status_code == 200, audit.text
    assert any(
        row["detail"].get("source_id") == source_id
        for row in audit.json()["data"]["items"]
    )

    # 恢复后确认与静默一并清空
    monkeypatch.setenv("IDCA_TEST_ALERT_DSN", f"sqlite:///{database.as_posix()}")
    assert (await _sync(client, tokens["admin"], source_id, full=True)).status_code == 200
    source = await session.get(DataSource, source_id)
    await session.refresh(source)
    assert source.alert_acknowledged_at is None
    assert source.alert_acknowledged_by == ""
    assert source.alert_silenced_until is None


async def test_alert_actions_are_tenant_scoped(client, tokens, session, tmp_path, monkeypatch):
    database = tmp_path / "alert-tenant.db"
    _sqlite_source(database)
    source_id = await _create_source(client, tokens["admin"], "跨租户告警库")
    monkeypatch.delenv("IDCA_TEST_ALERT_DSN", raising=False)
    assert (await _sync(client, tokens["admin"], source_id)).status_code >= 400

    try:
        await AssetService(session).acknowledge_alert(
            TENANT_B, source_id, actor="outsider@idca.local"
        )
    except NotFoundError:
        pass
    else:
        raise AssertionError("跨租户确认告警应报不存在")
