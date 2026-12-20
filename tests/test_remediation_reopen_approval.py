"""整改任务重开审批：租户开关、待审批申请、通过与驳回。"""

import pytest
from conftest import TENANT_A, auth_header
from test_remediation_reopen import _close, _create, _transition

from idca.platform.config import get_settings

TASK_PATH = "/api/v1/remediation/tasks"
SETTINGS_PATH = "/api/v1/settings/remediation-reopen-approval"
LIMIT_PATH = "/api/v1/settings/remediation-reopen"


async def _read_setting(client, token: str) -> dict:
    response = await client.get(SETTINGS_PATH, headers=auth_header(token))
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _write_setting(client, token: str, required):
    return await client.put(
        SETTINGS_PATH, json={"required": required}, headers=auth_header(token)
    )


async def _clear_setting(client, token: str) -> None:
    response = await _write_setting(client, token, None)
    assert response.status_code == 200, response.text


async def _detail(client, tokens, task_id: str) -> dict:
    response = await client.get(
        f"{TASK_PATH}/{task_id}", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _stats(client, tokens) -> dict:
    response = await client.get(
        f"{TASK_PATH}/stats", headers=auth_header(tokens["reviewer"])
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _approve(client, tokens, request_id: str, note: str = ""):
    return await client.post(
        f"/api/v1/remediation/reopen-requests/{request_id}/approve",
        json={"note": note},
        headers=auth_header(tokens["admin"]),
    )


async def _reject(client, tokens, request_id: str, note: str = ""):
    return await client.post(
        f"/api/v1/remediation/reopen-requests/{request_id}/reject",
        json={"note": note},
        headers=auth_header(tokens["admin"]),
    )


async def _pending_request(client, tokens, task_id: str) -> dict:
    data = await _detail(client, tokens, task_id)
    assert data["pending_reopen"] is True
    request = data["pending_reopen_request"]
    assert request["status"] == "pending"
    return request


async def test_settings_default_uses_global(client, tokens):
    data = await _read_setting(client, tokens["reviewer"])
    assert data["required"] is None
    assert data["effective"] == get_settings().remediation_reopen_approval
    assert data["global_required"] == get_settings().remediation_reopen_approval


async def test_settings_update_persist_and_clear(client, tokens):
    try:
        response = await _write_setting(client, tokens["admin"], True)
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["required"] is True
        assert data["effective"] is True
        assert data["updated_by"] == "admin@idca.local"
        assert data["updated_at"] is not None

        again = await _read_setting(client, tokens["reviewer"])
        assert again["required"] is True
        assert again["effective"] is True
    finally:
        await _clear_setting(client, tokens["admin"])
    cleared = await _read_setting(client, tokens["admin"])
    assert cleared["required"] is None
    assert cleared["effective"] == get_settings().remediation_reopen_approval


async def test_settings_update_requires_permission(client, tokens):
    for key in ("reviewer", "auditor", "outsider"):
        response = await _write_setting(client, tokens[key], True)
        assert response.status_code == 403, f"{key}: {response.text}"


async def test_settings_update_writes_audit(client, tokens):
    try:
        await _write_setting(client, tokens["admin"], True)
        response = await client.get(
            "/api/v1/audit-logs",
            headers=auth_header(tokens["admin"]),
            params={"event": "settings_updated", "limit": 20},
        )
        items = response.json()["data"]["items"]
        matched = [
            item
            for item in items
            if item["detail"].get("section") == "remediation_reopen_approval"
        ]
        assert matched
        assert matched[0]["detail"]["required"] is True
        assert matched[0]["detail"]["overridden"] is True
        assert matched[0]["actor_email"] == "admin@idca.local"
    finally:
        await _clear_setting(client, tokens["admin"])


async def test_tenant_override_is_scoped(client, tokens):
    try:
        await _write_setting(client, tokens["admin"], True)
        other = await _read_setting(client, tokens["outsider"])
        assert other["required"] is None
        assert other["effective"] == get_settings().remediation_reopen_approval
    finally:
        await _clear_setting(client, tokens["admin"])


async def test_reopen_with_approval_creates_pending_request(client, tokens):
    try:
        await _write_setting(client, tokens["admin"], True)
        before = await _stats(client, tokens)
        task_id = await _create(client, tokens)
        await _close(client, tokens, task_id)

        response = await _transition(
            client, tokens, task_id, "reopen", "监管补充问询，需要再次整改"
        )
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        # 申请阶段任务保持 closed，不累计重开次数
        assert data["status"] == "closed"
        assert data["reopen_count"] == 0
        assert data["pending_reopen"] is True
        request = data["pending_reopen_request"]
        assert request["status"] == "pending"
        assert request["requested_by"] == "reviewer@idca.local"
        assert "监管补充问询" in request["reason"]
        assert data["events"][-1]["action"] == "reopen_request"
        assert data["events"][-1]["to_status"] == "closed"

        stats = await _stats(client, tokens)
        assert stats["reopen_pending"] - before["reopen_pending"] == 1
        assert stats["reopened"] == before["reopened"]

        listed = await client.get(
            TASK_PATH,
            headers=auth_header(tokens["reviewer"]),
            params={"reopen_pending": True, "limit": 100},
        )
        items = listed.json()["data"]["items"]
        assert any(item["id"] == task_id and item["pending_reopen"] for item in items)

        audit = await client.get(
            "/api/v1/audit-logs",
            headers=auth_header(tokens["admin"]),
            params={"event": "remediation_reopen_requested", "limit": 20},
        )
        entries = audit.json()["data"]["items"]
        matched = [item for item in entries if item["detail"].get("task_id") == task_id]
        assert matched
        assert matched[0]["detail"]["reopen_requested"] is True
        assert matched[0]["detail"]["request_id"] == request["id"]
    finally:
        await _clear_setting(client, tokens["admin"])


async def test_duplicate_reopen_request_rejected(client, tokens):
    try:
        await _write_setting(client, tokens["admin"], True)
        task_id = await _create(client, tokens)
        await _close(client, tokens, task_id)
        first = await _transition(client, tokens, task_id, "reopen", "第一次申请重开")
        assert first.status_code == 200, first.text

        again = await _transition(client, tokens, task_id, "reopen", "重复申请重开")
        assert again.status_code == 422
        assert "该任务已有待审批的重开申请" in again.json()["message"]
    finally:
        await _clear_setting(client, tokens["admin"])


async def test_applicant_cannot_approve_own_request(client, tokens):
    try:
        await _write_setting(client, tokens["admin"], True)
        task_id = await _create(client, tokens)
        await _close(client, tokens, task_id)
        await _transition(client, tokens, task_id, "reopen", "申请重开")
        request = await _pending_request(client, tokens, task_id)

        response = await client.post(
            f"/api/v1/remediation/reopen-requests/{request['id']}/approve",
            json={"note": "自己批自己"},
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 403
        assert "申请人不能审批自己的重开申请" in response.json()["message"]

        detail = await _detail(client, tokens, task_id)
        assert detail["status"] == "closed"
        assert detail["pending_reopen"] is True
    finally:
        await _clear_setting(client, tokens["admin"])


async def test_approve_reopens_task(client, tokens):
    try:
        await _write_setting(client, tokens["admin"], True)
        task_id = await _create(client, tokens)
        await _close(client, tokens, task_id)
        await _transition(client, tokens, task_id, "reopen", "监管补充问询，需要再次整改")
        request = await _pending_request(client, tokens, task_id)

        approved = await _approve(client, tokens, request["id"], "同意重开")
        assert approved.status_code == 200, approved.text
        data = approved.json()["data"]
        assert data["status"] == "open"
        assert data["reopen_count"] == 1
        assert data["pending_reopen"] is False
        assert data["reminder_sent_at"] is None
        assert data["escalated_at"] is None
        assert data["events"][-1]["action"] == "reopen"
        assert data["events"][-1]["actor_email"] == "admin@idca.local"
        assert "监管补充问询" in data["events"][-1]["note"]
        assert "审批意见：同意重开" in data["events"][-1]["note"]

        detail = await _detail(client, tokens, task_id)
        assert detail["pending_reopen"] is False
        assert detail["status"] == "open"

        audit = await client.get(
            "/api/v1/audit-logs",
            headers=auth_header(tokens["admin"]),
            params={"event": "remediation_reopen_request_approved", "limit": 20},
        )
        entries = audit.json()["data"]["items"]
        matched = [item for item in entries if item["detail"].get("task_id") == task_id]
        assert matched
        assert matched[0]["detail"]["request_id"] == request["id"]
        assert matched[0]["detail"]["reopen_count"] == 1

        again = await _approve(client, tokens, request["id"], "重复审批")
        assert again.status_code == 422
        assert "该重开申请已处理" in again.json()["message"]
    finally:
        await _clear_setting(client, tokens["admin"])


async def test_reject_requires_reason_and_keeps_closed(client, tokens):
    try:
        await _write_setting(client, tokens["admin"], True)
        task_id = await _create(client, tokens)
        await _close(client, tokens, task_id)
        await _transition(client, tokens, task_id, "reopen", "申请重开")
        request = await _pending_request(client, tokens, task_id)

        blank = await _reject(client, tokens, request["id"], "   ")
        assert blank.status_code == 422
        assert "驳回重开申请必须填写理由" in blank.json()["message"]
        assert (await _detail(client, tokens, task_id))["pending_reopen"] is True

        rejected = await _reject(client, tokens, request["id"], "证据不足，暂不重开")
        assert rejected.status_code == 200, rejected.text
        data = rejected.json()["data"]
        assert data["status"] == "closed"
        assert data["reopen_count"] == 0
        assert data["pending_reopen"] is False
        assert data["events"][-1]["action"] == "reopen_rejected"
        assert "证据不足" in data["events"][-1]["note"]

        # 驳回后可重新申请
        again = await _transition(client, tokens, task_id, "reopen", "补充证据后再次申请")
        assert again.status_code == 200, again.text
        assert again.json()["data"]["pending_reopen"] is True
    finally:
        await _clear_setting(client, tokens["admin"])


async def test_default_direct_reopen_unchanged(client, tokens):
    """开关默认关闭：reopen 直接生效，不产生待审批申请。"""
    task_id = await _create(client, tokens)
    await _close(client, tokens, task_id)

    response = await _transition(client, tokens, task_id, "reopen", "直接重开")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "open"
    assert data["reopen_count"] == 1
    assert data["pending_reopen"] is False
    assert data["pending_reopen_request"] is None
    assert data["events"][-1]["action"] == "reopen"


async def test_approve_rechecks_limit(client, tokens):
    """申请时未超上限、审批前上限被调低：通过时再次校验并拦截，申请保持待审。"""
    try:
        task_id = await _create(client, tokens)
        await _close(client, tokens, task_id)
        # 先在审批关闭时直接重开一次，累计 reopen_count=1
        first = await _transition(client, tokens, task_id, "reopen", "首次直接重开")
        assert first.status_code == 200, first.text
        await _close(client, tokens, task_id)

        await _write_setting(client, tokens["admin"], True)
        applied = await _transition(client, tokens, task_id, "reopen", "申请再次重开")
        assert applied.status_code == 200, applied.text
        request = await _pending_request(client, tokens, task_id)

        limit = await client.put(
            LIMIT_PATH, json={"limit": 1}, headers=auth_header(tokens["admin"])
        )
        assert limit.status_code == 200, limit.text
        blocked = await _approve(client, tokens, request["id"], "同意")
        assert blocked.status_code == 422
        assert "重开次数已达上限 1 次" in blocked.json()["message"]

        detail = await _detail(client, tokens, task_id)
        assert detail["status"] == "closed"
        assert detail["reopen_count"] == 1
        assert detail["pending_reopen"] is True
    finally:
        await client.put(
            LIMIT_PATH, json={"limit": None}, headers=auth_header(tokens["admin"])
        )
        await _clear_setting(client, tokens["admin"])


async def test_global_switch_applies_without_override(client, tokens, monkeypatch):
    """未配置租户覆盖时回落全局审批开关。"""
    monkeypatch.setattr(get_settings(), "remediation_reopen_approval", True)
    task_id = await _create(client, tokens)
    await _close(client, tokens, task_id)

    response = await _transition(client, tokens, task_id, "reopen", "全局审批生效")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "closed"
    assert data["pending_reopen"] is True


async def test_pending_reopen_request_unique_constraint(client, tokens, session):
    """同一任务同一时刻最多一条 pending 重开申请（并发申请的最后防线，CR-329）。"""
    from sqlalchemy.exc import IntegrityError

    from idca.platform.models import RemediationReopenRequest

    try:
        await _write_setting(client, tokens["admin"], True)
        task_id = await _create(client, tokens)
        await _close(client, tokens, task_id)
        first = await _transition(client, tokens, task_id, "reopen", "申请重开")
        assert first.status_code == 200, first.text
        await _pending_request(client, tokens, task_id)

        duplicate = RemediationReopenRequest(
            tenant_id=TENANT_A,
            task_id=task_id,
            requested_by="other@idca.local",
            reason="并发重复申请",
            status="pending",
        )
        session.add(duplicate)
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()
    finally:
        await _clear_setting(client, tokens["admin"])