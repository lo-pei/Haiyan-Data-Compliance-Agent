from datetime import UTC, datetime, timedelta

import pytest
from conftest import auth_header

from idca.domains.compliance.incidents import assess

INCIDENT_PATH = "/api/v1/incidents"


@pytest.mark.parametrize(
    "severity, categories, count, regulator, individuals",
    [
        ("low", ["账号信息"], 10, False, False),
        ("medium", ["账号信息"], 150, True, False),
        ("medium", ["账号信息"], 1200, True, True),
        ("high", ["账号信息"], 5, True, True),
        ("low", ["医疗健康"], 1, True, True),
    ],
)
def test_assess_notification_duty(severity, categories, count, regulator, individuals):
    verdict = assess(severity=severity, categories=categories, affected_count=count)
    assert verdict["notify_regulator"] is regulator
    assert verdict["notify_individuals"] is individuals
    assert verdict["reasons"]


async def test_create_incident_and_sla(client, tokens):
    discovered = datetime.now(UTC) - timedelta(hours=1)
    response = await client.post(
        INCIDENT_PATH,
        json={
            "title": "第三方接口泄露账号信息",
            "discovered_at": discovered.isoformat(),
            "categories": ["账号信息"],
            "affected_count": 150,
            "severity": "medium",
            "description": "合作方接口未鉴权导致账号信息可被批量读取。",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["notify_regulator"] is True
    assert data["notify_individuals"] is False
    assert data["status"] == "reported"
    assert data["sla"]["overdue"] is False
    assert 70 <= data["sla"]["hours_left"] <= 71


async def test_notify_incident_webhook_and_email(client, tokens, session, monkeypatch):
    from conftest import TENANT_A
    from sqlalchemy import select

    from idca.platform.audit import list_audit_logs
    from idca.platform.config import get_settings
    from idca.platform.models import AlertDelivery

    created = await client.post(
        INCIDENT_PATH,
        json={
            "title": "通知通道演示",
            "discovered_at": datetime.now(UTC).isoformat(),
            "categories": ["账号信息"],
            "affected_count": 150,
            "severity": "medium",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    incident_id = created.json()["data"]["id"]

    settings = get_settings()
    monkeypatch.setattr(
        settings, "incident_alert_webhook_url", "https://hook.example.com/incident"
    )
    monkeypatch.setattr(settings, "incident_alert_recipients", "ops@example.com; sec@example.com")

    async def ok_webhook(payload: dict) -> tuple[bool, str]:
        assert payload["incident_id"] == incident_id
        return True, ""

    async def ok_email(targets, subject, body):
        assert targets == ["ops@example.com", "sec@example.com"]
        assert "安全事件通知" in subject
        assert "通知通道演示" in body
        return True, ""

    monkeypatch.setattr(
        "idca.domains.compliance.incident_alerts._send_webhook", ok_webhook
    )
    monkeypatch.setattr("idca.platform.email.send_email", ok_email)

    response = await client.post(
        f"{INCIDENT_PATH}/{incident_id}/notify",
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    channels = {item["channel"]: item for item in response.json()["data"]["channels"]}
    assert channels["webhook"]["delivered"] is True
    assert channels["email"]["delivered"] is True

    rows = list(
        await session.scalars(
            select(AlertDelivery).where(AlertDelivery.related_id == incident_id)
        )
    )
    assert {row.channel for row in rows} == {"webhook", "email"}
    assert all(row.event == "incident_notification" for row in rows)
    email_row = next(row for row in rows if row.channel == "email")
    assert email_row.target == "ops@example.com,sec@example.com"

    events, total = await list_audit_logs(
        session, TENANT_A, event="incident_notified", limit=5
    )
    assert total >= 1
    assert {item["channel"] for item in events[0].detail["channels"]} == {
        "webhook",
        "email",
    }

    # 未配置任何通道：接口 422，且不再落投递记录
    monkeypatch.setattr(settings, "incident_alert_webhook_url", "")
    monkeypatch.setattr(settings, "incident_alert_recipients", "")
    unconfigured = await client.post(
        f"{INCIDENT_PATH}/{incident_id}/notify",
        headers=auth_header(tokens["reviewer"]),
    )
    assert unconfigured.status_code == 422
    assert "未配置事件通知通道" in unconfigured.json()["message"]


async def test_overdue_when_not_reported_in_72h(client, tokens):
    discovered = datetime.now(UTC) - timedelta(hours=100)
    created = await client.post(
        INCIDENT_PATH,
        json={
            "title": "超时未上报",
            "discovered_at": discovered.isoformat(),
            "categories": ["医疗健康"],
            "affected_count": 3,
            "severity": "high",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    incident_id = created.json()["data"]["id"]
    assert created.json()["data"]["sla"]["overdue"] is True

    patched = await client.patch(
        f"{INCIDENT_PATH}/{incident_id}",
        json={"notified_regulator": True, "status": "notifying"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert patched.status_code == 200, patched.text
    data = patched.json()["data"]
    assert data["notified_regulator_at"]
    assert data["sla"]["regulator_notified"] is True
    assert data["sla"]["overdue"] is False


async def test_overdue_ignores_incidents_without_regulator_duty(client, tokens):
    """无上报义务的事件超过 72 小时不算逾期，与看板口径一致（CR-323）。"""
    created = await client.post(
        INCIDENT_PATH,
        json={
            "title": "无需上报-超时",
            "discovered_at": (datetime.now(UTC) - timedelta(hours=100)).isoformat(),
            "categories": ["账号信息"],
            "affected_count": 1,
            "severity": "low",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert data["notify_regulator"] is False
    assert data["sla"]["overdue"] is False


async def _stats(client, token, days: int | None = None) -> dict:
    query = f"?days={days}" if days is not None else ""
    response = await client.get(
        f"{INCIDENT_PATH}/stats{query}", headers=auth_header(token)
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_stats_reflects_counts_and_overdue(client, tokens):
    """看板计数随登记与上报变化：高危逾期、状态与严重度分布、已上报数。"""
    before = await _stats(client, tokens["reviewer"])
    overdue = await client.post(
        INCIDENT_PATH,
        json={
            "title": "看板-逾期高危",
            "discovered_at": (datetime.now(UTC) - timedelta(hours=100)).isoformat(),
            "categories": [],
            "affected_count": 1,
            "severity": "high",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert overdue.status_code == 201, overdue.text
    overdue_id = overdue.json()["data"]["id"]
    low = await client.post(
        INCIDENT_PATH,
        json={
            "title": "看板-低危",
            "discovered_at": datetime.now(UTC).isoformat(),
            "categories": ["账号信息"],
            "affected_count": 1,
            "severity": "low",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert low.status_code == 201, low.text

    after = await _stats(client, tokens["reviewer"])
    assert after["total"] == before["total"] + 2
    assert after["by_severity"]["high"] == before["by_severity"]["high"] + 1
    assert after["by_severity"]["low"] == before["by_severity"]["low"] + 1
    assert after["by_status"]["reported"] == before["by_status"]["reported"] + 2
    assert after["overdue_regulator"] == before["overdue_regulator"] + 1
    assert after["notify_required"] == before["notify_required"] + 1

    patched = await client.patch(
        f"{INCIDENT_PATH}/{overdue_id}",
        json={"notified_regulator": True, "status": "notifying"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert patched.status_code == 200, patched.text
    final = await _stats(client, tokens["reviewer"])
    assert final["overdue_regulator"] == before["overdue_regulator"]
    assert final["notified_regulator"] == before["notified_regulator"] + 1
    assert final["by_status"]["notifying"] == before["by_status"]["notifying"] + 1


async def test_stats_trend_and_tenant_scope(client, tokens):
    """趋势为近 7 个 UTC 自然日、升序补零；其他租户统计不受本租户新增影响。"""
    before = await _stats(client, tokens["reviewer"])
    outsider_before = await _stats(client, tokens["outsider"])
    created = await client.post(
        INCIDENT_PATH,
        json={
            "title": "看板-趋势",
            "discovered_at": datetime.now(UTC).isoformat(),
            "categories": [],
            "affected_count": 0,
            "severity": "low",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert created.status_code == 201, created.text

    after = await _stats(client, tokens["reviewer"])
    assert len(after["trend"]) == 7
    dates = [point["date"] for point in after["trend"]]
    assert dates == sorted(dates)
    today = datetime.now(UTC).date().isoformat()
    assert after["trend"][-1]["date"] == today
    assert after["trend"][-1]["count"] == before["trend"][-1]["count"] + 1

    outsider_after = await _stats(client, tokens["outsider"])
    assert outsider_after["total"] == outsider_before["total"]
    assert outsider_after["trend"] == outsider_before["trend"]


async def test_stats_trend_window_is_configurable(client, tokens, session):
    """趋势窗口可调：10 天前的登记进 30 天趋势但不进 7 天；越界窗口 422。"""
    from sqlalchemy import update

    from idca.platform.models import DataIncident

    created = await client.post(
        INCIDENT_PATH,
        json={
            "title": "看板-窗口",
            "discovered_at": datetime.now(UTC).isoformat(),
            "categories": [],
            "affected_count": 0,
            "severity": "low",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert created.status_code == 201, created.text
    incident_id = created.json()["data"]["id"]
    old = datetime.now(UTC) - timedelta(days=10)
    await session.execute(
        update(DataIncident)
        .where(DataIncident.id == incident_id)
        .values(created_at=old)
    )
    await session.commit()

    month = await _stats(client, tokens["reviewer"], days=30)
    assert len(month["trend"]) == 30
    today = datetime.now(UTC).date().isoformat()
    assert month["trend"][-1]["date"] == today
    month_counts = {point["date"]: point["count"] for point in month["trend"]}
    assert month_counts.get(old.date().isoformat(), 0) >= 1

    week = await _stats(client, tokens["reviewer"], days=7)
    assert len(week["trend"]) == 7
    assert old.date().isoformat() not in {point["date"] for point in week["trend"]}

    single = await _stats(client, tokens["reviewer"], days=1)
    assert [point["date"] for point in single["trend"]] == [today]

    for bad in (0, 91):
        rejected = await client.get(
            f"{INCIDENT_PATH}/stats?days={bad}",
            headers=auth_header(tokens["reviewer"]),
        )
        assert rejected.status_code == 422, rejected.text


async def test_stats_by_category_counts_multi_category(client, tokens):
    """类别分布按事件所含类别计次：一条多类别各计一次，无类别不产生空键。"""
    before = (await _stats(client, tokens["reviewer"]))["by_category"]
    created = await client.post(
        INCIDENT_PATH,
        json={
            "title": "看板-类别",
            "discovered_at": datetime.now(UTC).isoformat(),
            "categories": ["账号信息", "医疗健康"],
            "affected_count": 0,
            "severity": "low",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert created.status_code == 201, created.text
    after = (await _stats(client, tokens["reviewer"]))["by_category"]
    assert after.get("账号信息", 0) == before.get("账号信息", 0) + 1
    assert after.get("医疗健康", 0) == before.get("医疗健康", 0) + 1
    assert "" not in after
    counts = list(after.values())
    assert counts == sorted(counts, reverse=True)


async def test_stats_remediation_coverage(client, tokens):
    """事件看板统计来源为事件的整改任务数，并按唯一事件 ID 计算覆盖数。"""
    created = await client.post(
        INCIDENT_PATH,
        json={
            "title": "看板-整改覆盖",
            "discovered_at": datetime.now(UTC).isoformat(),
            "categories": ["账号信息"],
            "affected_count": 10,
            "severity": "low",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert created.status_code == 201, created.text
    incident_id = created.json()["data"]["id"]
    before = await _stats(client, tokens["reviewer"])

    task_payload = {
        "title": "事件整改覆盖任务",
        "source": "incident",
        "source_id": incident_id,
        "severity": "high",
        "owner_email": "owner@idca.local",
    }
    first = await client.post(
        "/api/v1/remediation/tasks",
        json=task_payload,
        headers=auth_header(tokens["reviewer"]),
    )
    assert first.status_code == 201, first.text
    after_one = await _stats(client, tokens["reviewer"])
    assert after_one["remediation_tasks"] == before["remediation_tasks"] + 1
    assert (
        after_one["incidents_with_remediation"]
        == before["incidents_with_remediation"] + 1
    )

    second = await client.post(
        "/api/v1/remediation/tasks",
        json=task_payload,
        headers=auth_header(tokens["reviewer"]),
    )
    assert second.status_code == 201, second.text
    after_two = await _stats(client, tokens["reviewer"])
    assert after_two["remediation_tasks"] == after_one["remediation_tasks"] + 1
    assert (
        after_two["incidents_with_remediation"]
        == after_one["incidents_with_remediation"]
    )


async def test_list_filters_by_category(client, tokens):
    """类别筛选：命中事件含该类别、未命中不含；与状态组合生效；空参数不过滤。"""
    hit = await client.post(
        INCIDENT_PATH,
        json={
            "title": "类别命中",
            "discovered_at": datetime.now(UTC).isoformat(),
            "categories": ["账号信息", "医疗健康"],
            "affected_count": 0,
            "severity": "low",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    miss = await client.post(
        INCIDENT_PATH,
        json={
            "title": "类别未命中",
            "discovered_at": datetime.now(UTC).isoformat(),
            "categories": ["金融账户"],
            "affected_count": 0,
            "severity": "low",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert hit.status_code == 201, hit.text
    assert miss.status_code == 201, miss.text
    hit_id = hit.json()["data"]["id"]
    miss_id = miss.json()["data"]["id"]

    async def _ids(query: str) -> set[str]:
        response = await client.get(
            f"{INCIDENT_PATH}?{query}", headers=auth_header(tokens["reviewer"])
        )
        assert response.status_code == 200, response.text
        return {item["id"] for item in response.json()["data"]["items"]}

    by_category = await _ids("category=账号信息&limit=100")
    assert hit_id in by_category
    assert miss_id not in by_category

    combined = await _ids("category=账号信息&status=reported&limit=100")
    assert hit_id in combined
    assert miss_id not in combined

    other_status = await _ids("category=账号信息&status=closed&limit=100")
    assert hit_id not in other_status

    blank = await _ids("category=&limit=100")
    assert hit_id in blank
    assert miss_id in blank


async def test_incident_report_contains_duty_and_deadline(client, tokens):
    created = await client.post(
        INCIDENT_PATH,
        json={
            "title": "泄露事件报告样例",
            "discovered_at": datetime.now(UTC).isoformat(),
            "categories": ["金融账户"],
            "affected_count": 20,
            "severity": "medium",
            "measures": "已冻结接口并轮换密钥。",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    incident_id = created.json()["data"]["id"]
    report = await client.get(
        f"{INCIDENT_PATH}/{incident_id}/report", headers=auth_header(tokens["reviewer"])
    )
    assert report.status_code == 200
    assert "通知义务判定" in report.text
    assert "72 小时时限" in report.text
    assert "已冻结接口并轮换密钥" in report.text


async def test_incident_permissions_and_isolation(client, tokens):
    forbidden = await client.post(
        INCIDENT_PATH,
        json={
            "title": "只读角色登记",
            "discovered_at": datetime.now(UTC).isoformat(),
            "severity": "medium",
        },
        headers=auth_header(tokens["auditor"]),
    )
    assert forbidden.status_code == 403

    created = await client.post(
        INCIDENT_PATH,
        json={
            "title": "租户隔离样例",
            "discovered_at": datetime.now(UTC).isoformat(),
            "severity": "low",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    incident_id = created.json()["data"]["id"]
    other = await client.get(
        f"{INCIDENT_PATH}/{incident_id}", headers=auth_header(tokens["outsider"])
    )
    assert other.status_code == 404


async def test_incident_list_filters_status(client, tokens):
    listing = await client.get(
        INCIDENT_PATH,
        params={"status": "reported"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert listing.status_code == 200
    data = listing.json()["data"]
    assert data["total"] >= 1
    assert all(item["status"] == "reported" for item in data["items"])
