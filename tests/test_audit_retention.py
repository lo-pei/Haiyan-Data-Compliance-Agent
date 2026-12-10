from datetime import UTC, datetime, timedelta

from conftest import TENANT_A, auth_header
from sqlalchemy import select

from idca.platform.audit_retention import purge_audit_logs
from idca.platform.models import AuditLog


def _audit_row(email: str, days_ago: int) -> AuditLog:
    return AuditLog(
        tenant_id=TENANT_A,
        event="login_success",
        actor_email=email,
        created_at=datetime.now(UTC) - timedelta(days=days_ago),
    )


async def _emails(session, *emails: str) -> set[str]:
    rows = await session.scalars(select(AuditLog).where(AuditLog.actor_email.in_(emails)))
    return {row.actor_email for row in rows}


async def test_purge_removes_expired_rows(client, session):
    session.add_all([_audit_row("expired@idca.local", 90), _audit_row("fresh@idca.local", 1)])
    await session.commit()

    # 不传 archive_dir 为显式直接删除（仅供人工确认的路径），本用例只验证清理范围
    report = await purge_audit_logs(session, retention_days=30)
    assert report.deleted >= 1
    assert report.archived == 0
    remaining = await _emails(session, "expired@idca.local", "fresh@idca.local")
    assert remaining == {"fresh@idca.local"}


async def test_dry_run_keeps_rows(client, session):
    session.add(_audit_row("dryrun@idca.local", 90))
    await session.commit()

    matched = await purge_audit_logs(session, retention_days=30, dry_run=True)
    assert matched.deleted >= 1
    assert matched.archived == 0
    assert await _emails(session, "dryrun@idca.local") == {"dryrun@idca.local"}


async def test_zero_retention_disables_purge(client, session):
    session.add(_audit_row("keep@idca.local", 3650))
    await session.commit()

    disabled = await purge_audit_logs(session, retention_days=0)
    assert disabled.deleted == 0
    assert disabled.archived == 0
    assert await _emails(session, "keep@idca.local") == {"keep@idca.local"}


async def test_export_csv(client, tokens):
    response = await client.get(
        "/api/v1/audit-logs/export",
        headers=auth_header(tokens["admin"]),
        params={"event": "login_success"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]

    text = response.text
    assert text.startswith("\ufeff")
    lines = text.lstrip("\ufeff").splitlines()
    assert lines[0] == "时间,事件,操作者邮箱,操作者ID,IP,追踪ID,User-Agent,详情"
    assert any(",login_success," in line for line in lines[1:])


async def test_export_forbidden_for_reviewer(client, tokens):
    response = await client.get(
        "/api/v1/audit-logs/export", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 403


async def test_forwarded_ip_recorded_for_trusted_proxy(client, tokens):
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "reviewer@idca.local", "password": "Reviewer#12345"},
        headers={"X-Forwarded-For": "203.0.113.9, 10.0.0.1"},
    )
    assert login.status_code == 200, login.text

    response = await client.get(
        "/api/v1/audit-logs",
        headers=auth_header(tokens["admin"]),
        params={"event": "login_success", "actor_email": "reviewer@idca.local", "limit": 100},
    )
    assert response.status_code == 200, response.text
    items = response.json()["data"]["items"]
    assert any(item["ip"] == "203.0.113.9" for item in items)
