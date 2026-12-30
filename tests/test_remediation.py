import io
from datetime import UTC, datetime, timedelta

from conftest import TENANT_A, auth_header

from idca.platform.audit import list_audit_logs
from idca.platform.config import get_settings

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


async def test_export_tasks_csv_with_filters(client, tokens, session):
    """导出 CSV：带 BOM 与表头、含当前任务；筛选生效；写审计。"""
    for title in ("导出-甲", "导出-乙"):
        created = await client.post(
            TASK_PATH, json=_payload(title=title), headers=auth_header(tokens["reviewer"])
        )
        assert created.status_code == 201, created.text

    response = await client.get(
        f"{TASK_PATH}/export", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    text = response.text
    assert text.startswith("\ufeff")
    assert "任务编号" in text
    assert "导出-甲" in text
    assert "导出-乙" in text

    closed_only = await client.get(
        f"{TASK_PATH}/export?status=closed", headers=auth_header(tokens["reviewer"])
    )
    assert closed_only.status_code == 200, closed_only.text
    assert "导出-甲" not in closed_only.text
    assert "导出-乙" not in closed_only.text

    rows, total = await list_audit_logs(
        session, TENANT_A, event="remediation_tasks_exported", limit=5
    )
    assert total >= 2
    assert any(row.detail["count"] >= 2 for row in rows)


async def test_export_tasks_as_excel(client, tokens, session):
    """Excel 导出：与 CSV 同表头、可解析，筛选生效，审计记录格式。"""
    from openpyxl import load_workbook

    export_scope = "excel-export-scope"
    created = await client.post(
        TASK_PATH,
        json=_payload(title="Excel-甲", source_id=export_scope),
        headers=auth_header(tokens["reviewer"]),
    )
    assert created.status_code == 201, created.text

    response = await client.get(
        f"{TASK_PATH}/export?format=xlsx", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert ".xlsx" in response.headers["content-disposition"]

    sheet = load_workbook(io.BytesIO(response.content)).active
    assert sheet.title == "整改任务"
    assert [cell.value for cell in sheet[1]][0] == "任务编号"
    titles = [row[1] for row in sheet.iter_rows(min_row=2, values_only=True)]
    assert "Excel-甲" in titles

    # 用本用例唯一的 source_id 限定筛选范围：共享测试库中其它用例可能留下已关闭任务。
    # closed 下本范围无任务，只剩表头；open 下只有本用例的一条。
    empty = await client.get(
        f"{TASK_PATH}/export?format=xlsx&status=closed&source_id={export_scope}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert empty.status_code == 200
    assert load_workbook(io.BytesIO(empty.content)).active.max_row == 1
    opened = await client.get(
        f"{TASK_PATH}/export?format=xlsx&status=open&source_id={export_scope}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert opened.status_code == 200
    opened_sheet = load_workbook(io.BytesIO(opened.content)).active
    assert opened_sheet.max_row == 2
    assert list(opened_sheet.iter_rows(min_row=2, values_only=True))[0][1] == "Excel-甲"

    rows, total = await list_audit_logs(
        session, TENANT_A, event="remediation_tasks_exported", limit=5
    )
    assert total >= 2
    assert any(row.detail.get("format") == "xlsx" for row in rows)

    bad_format = await client.get(
        f"{TASK_PATH}/export?format=pdf", headers=auth_header(tokens["reviewer"])
    )
    assert bad_format.status_code == 422


async def test_approvers_auto_filled_by_severity(client, tokens, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(
        settings,
        "remediation_approvers_by_severity",
        '{"high": ["Reviewer@IDCA.local", "admin@idca.local", "admin@idca.local"],'
        ' "low": "auditor@idca.local"}',
    )
    created = await client.post(
        TASK_PATH, json=_payload(severity="high"), headers=auth_header(tokens["reviewer"])
    )
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert data["approvers"] == ["reviewer@idca.local", "admin@idca.local"]
    assert data["approval_threshold"] == 2
    assert all(item["decision"] == "pending" for item in data["approvals"])
    assert "自动带出" in data["events"][0]["note"]

    explicit = await client.post(
        TASK_PATH,
        json=_payload(severity="high", approvers=["owner@idca.local"]),
        headers=auth_header(tokens["reviewer"]),
    )
    assert explicit.json()["data"]["approvers"] == ["owner@idca.local"]

    medium = await client.post(
        TASK_PATH, json=_payload(severity="medium"), headers=auth_header(tokens["reviewer"])
    )
    assert medium.json()["data"]["approvers"] == []
    assert medium.json()["data"]["approvals"] == []

    monkeypatch.setattr(settings, "remediation_approvers_by_severity", "not-json")
    invalid = await client.post(
        TASK_PATH, json=_payload(severity="high"), headers=auth_header(tokens["reviewer"])
    )
    assert invalid.status_code == 201
    assert invalid.json()["data"]["approvers"] == []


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
    incident_created = await client.post(
        TASK_PATH,
        json=_payload(title="事件来源任务", source="incident", source_id="incident-123"),
        headers=auth_header(tokens["reviewer"]),
    )
    assert incident_created.status_code == 201, incident_created.text
    incident_task_id = incident_created.json()["data"]["id"]

    listing = await client.get(
        f"{TASK_PATH}?status=open",
        headers=auth_header(tokens["reviewer"]),
    )
    assert listing.status_code == 200
    assert all(item["status"] == "open" for item in listing.json()["data"]["items"])

    by_source = await client.get(
        f"{TASK_PATH}?source=incident&source_id=incident-123",
        headers=auth_header(tokens["reviewer"]),
    )
    assert by_source.status_code == 200, by_source.text
    source_items = by_source.json()["data"]["items"]
    assert incident_task_id in {item["id"] for item in source_items}
    assert all(
        item["source"] == "incident" and item["source_id"] == "incident-123"
        for item in source_items
    )

    bad_source = await client.get(
        f"{TASK_PATH}?source=unknown", headers=auth_header(tokens["reviewer"])
    )
    assert bad_source.status_code == 422

    stats = await client.get(
        f"{TASK_PATH}/stats", headers=auth_header(tokens["reviewer"])
    )
    assert stats.status_code == 200
    assert stats.json()["data"]["by_source"]["incident"] >= 1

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


async def _create_countersign_task(client, tokens, **overrides):
    payload = _payload(
        approvers=["reviewer@idca.local", "admin@idca.local"],
        approval_threshold=2,
        **overrides,
    )
    created = await client.post(TASK_PATH, json=payload, headers=auth_header(tokens["reviewer"]))
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    assert data["approvers"] == ["reviewer@idca.local", "admin@idca.local"]
    assert data["approval_threshold"] == 2
    assert all(item["decision"] == "pending" for item in data["approvals"])
    task_id = data["id"]
    for action in ("start", "submit"):
        response = await client.post(
            f"{TASK_PATH}/{task_id}/transition",
            json={"action": action},
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 200, response.text
    return task_id


async def test_countersign_requires_threshold(client, tokens):
    task_id = await _create_countersign_task(client, tokens)

    first = await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": "approve", "note": "材料齐全"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert first.status_code == 200, first.text
    data = first.json()["data"]
    assert data["status"] == "pending_review"
    assert data["events"][-1]["action"] == "countersign"
    assert "会签 1/2 通过" in data["events"][-1]["note"]
    decisions = {item["approver_email"]: item["decision"] for item in data["approvals"]}
    assert decisions["reviewer@idca.local"] == "approved"
    assert decisions["admin@idca.local"] == "pending"

    duplicate = await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": "approve"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert duplicate.status_code == 422

    second = await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": "approve", "note": "同意关闭"},
        headers=auth_header(tokens["admin"]),
    )
    assert second.status_code == 200, second.text
    data = second.json()["data"]
    assert data["status"] == "verified"
    assert data["events"][-1]["action"] == "approve"
    assert "会签 2/2 通过" in data["verification_note"]
    assert data["verified_by"] == "admin@idca.local"


async def test_countersign_rejects_non_approver(client, tokens):
    created = await client.post(
        TASK_PATH,
        json=_payload(approvers=["admin@idca.local"]),
        headers=auth_header(tokens["reviewer"]),
    )
    task_id = created.json()["data"]["id"]
    assert created.json()["data"]["approval_threshold"] == 1
    for action in ("start", "submit"):
        await client.post(
            f"{TASK_PATH}/{task_id}/transition",
            json={"action": action},
            headers=auth_header(tokens["reviewer"]),
        )

    forbidden = await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": "approve"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert forbidden.status_code == 403

    approved = await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": "approve", "note": "通过"},
        headers=auth_header(tokens["admin"]),
    )
    assert approved.status_code == 200
    assert approved.json()["data"]["status"] == "verified"


async def test_countersign_reject_resets_on_resubmit(client, tokens):
    task_id = await _create_countersign_task(client, tokens)

    rejected = await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": "reject", "note": "证据不足"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert rejected.status_code == 200
    data = rejected.json()["data"]
    assert data["status"] == "in_progress"
    decisions = {item["approver_email"]: item["decision"] for item in data["approvals"]}
    assert decisions["reviewer@idca.local"] == "rejected"

    resubmitted = await client.post(
        f"{TASK_PATH}/{task_id}/transition",
        json={"action": "submit"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert resubmitted.status_code == 200
    assert all(
        item["decision"] == "pending" and item["decided_at"] is None
        for item in resubmitted.json()["data"]["approvals"]
    )


async def test_reminder_and_escalation_are_idempotent(client, tokens, session):
    from idca.domains.compliance.remediation_watch import run_remediation_watch
    from idca.platform.db import get_session_factory
    from idca.platform.models import RemediationTask

    soon = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    overdue = (datetime.now(UTC) - timedelta(hours=3)).isoformat()
    soon_task = await client.post(
        TASK_PATH,
        json=_payload(title="临近到期", due_at=soon),
        headers=auth_header(tokens["reviewer"]),
    )
    overdue_task = await client.post(
        TASK_PATH,
        json=_payload(title="已逾期", due_at=overdue),
        headers=auth_header(tokens["reviewer"]),
    )
    soon_id = soon_task.json()["data"]["id"]
    overdue_id = overdue_task.json()["data"]["id"]

    summary = await run_remediation_watch(reminder_hours=24)
    assert summary["reminded"] >= 1
    assert summary["escalated"] >= 1

    async with get_session_factory()() as db:
        soon_row = await db.get(RemediationTask, soon_id)
        overdue_row = await db.get(RemediationTask, overdue_id)
        assert soon_row.reminder_sent_at is not None
        assert soon_row.escalated_at is None
        assert overdue_row.escalated_at is not None

    again = await run_remediation_watch(reminder_hours=24)
    assert again["reminded"] == 0
    assert again["escalated"] == 0

    _, total = await list_audit_logs(
        session, TENANT_A, event="remediation_task_reminded", limit=5
    )
    assert total >= 1
    _, escalated_total = await list_audit_logs(
        session, TENANT_A, event="remediation_task_escalated", limit=5
    )
    assert escalated_total >= 1

    stats = await client.get(f"{TASK_PATH}/stats", headers=auth_header(tokens["reviewer"]))
    assert stats.json()["data"]["escalated"] >= 1
    assert stats.json()["data"]["due_soon"] >= 1
