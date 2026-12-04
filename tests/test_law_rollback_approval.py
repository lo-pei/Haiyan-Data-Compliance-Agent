"""回滚走会签：配置了会签人的更新单，回滚登记为申请，达到阈值后自动执行。"""

import pytest
import pytest_asyncio
from conftest import auth_header

from idca.domains.law.service import import_corpus
from idca.domains.law.updates import (
    NotUpdateApproverError,
    apply_update,
    cancel_rollback,
    create_update,
    decide_approval,
    decide_rollback,
    list_rollback_approvals,
    request_rollback,
)

UPDATES_PATH = "/api/v1/law/updates"


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    from idca.platform.db import init_db

    await init_db()


def _corpus(code: str, version: str, articles: list[tuple[str, str, str]]) -> dict:
    return {
        "law_code": code,
        "law_name": f"测试法（{code}）",
        "effective_date": "2026-01-01",
        "source_url": "https://example.gov.cn/law",
        "corpus_version": version,
        "articles": [
            {"article_no": no, "topic": topic, "text": text} for no, topic, text in articles
        ],
    }


async def _prepare_applied(session, code: str, *, approvers: list[str] | None = None):
    """导入基线并应用一张更新单；配置会签人时先完成应用会签。"""
    await import_corpus(
        session,
        _corpus(
            code,
            "2026.12.1",
            [("第一条", "甲", "条文甲。"), ("第二条", "乙", "条文乙。")],
        ),
    )
    item = await create_update(
        session,
        _corpus(
            code,
            "2026.12.2",
            [("第一条", "甲", "条文甲（修订）。"), ("第三条", "丙", "条文丙。")],
        ),
        approvers=approvers or [],
    )
    for approver in item.approvers:
        await decide_approval(session, item, action="approve", actor_email=approver)
    await apply_update(
        session, item, actor_email=(item.approvers or ["admin@idca.local"])[0]
    )
    return item


async def test_rollback_without_approvers_still_immediate(session):
    item = await _prepare_applied(session, "TESTRBA1")
    result, executed = await request_rollback(session, item, actor_email="admin@idca.local")
    assert executed is True
    assert result["restored"] == 2
    assert result["deleted"] == 1
    assert item.status == "rolled_back"
    assert item.rollback_requested_at is None


async def test_rollback_request_enters_countersign(session):
    item = await _prepare_applied(
        session, "TESTRBA2", approvers=["a@example.com", "b@example.com"]
    )
    result, executed = await request_rollback(session, item, actor_email="a@example.com")
    assert executed is False
    assert result == {}
    assert item.status == "applied"
    assert item.rollback_requested_by == "a@example.com"
    assert item.rollback_requested_at is not None

    rows = await list_rollback_approvals(session, item.id)
    assert [row.approver_email for row in rows] == ["a@example.com", "b@example.com"]
    assert all(row.decision == "pending" for row in rows)

    with pytest.raises(ValueError, match="重复申请"):
        await request_rollback(session, item, actor_email="b@example.com")


async def test_rollback_approval_counts_until_threshold_then_executes(session):
    item = await _prepare_applied(
        session, "TESTRBA3", approvers=["a@example.com", "b@example.com"]
    )
    await request_rollback(session, item)

    item, result = await decide_rollback(
        session, item, action="approve", actor_email="a@example.com", note="同意"
    )
    assert result is None
    assert item.status == "applied"
    assert item.rollback_requested_at is not None

    with pytest.raises(ValueError, match="已通过"):
        await decide_rollback(session, item, action="approve", actor_email="a@example.com")

    # 邮箱大小写不敏感：B@Example.com 命中名单里的 b@example.com
    item, result = await decide_rollback(
        session, item, action="approve", actor_email="B@Example.com"
    )
    assert result is not None
    assert result["restored"] == 2
    assert result["corpus_version"] == "2026.12.1"
    assert item.status == "rolled_back"
    assert item.rollback_requested_at is None


async def test_rollback_reject_cancels_request_and_allows_reapply(session):
    item = await _prepare_applied(
        session, "TESTRBA4", approvers=["a@example.com", "b@example.com"]
    )
    await request_rollback(session, item)

    item, result = await decide_rollback(
        session, item, action="reject", actor_email="a@example.com", note="暂不回滚"
    )
    assert result is None
    assert item.status == "applied"
    assert item.rollback_requested_at is None
    assert "回滚会签驳回：暂不回滚" in item.note

    with pytest.raises(ValueError, match="没有待会签"):
        await decide_rollback(session, item, action="approve", actor_email="b@example.com")

    result, executed = await request_rollback(session, item, actor_email="b@example.com")
    assert executed is False
    rows = await list_rollback_approvals(session, item.id)
    assert all(row.decision == "pending" for row in rows)


async def test_rollback_decide_requires_request_and_approver(session):
    item = await _prepare_applied(session, "TESTRBA5", approvers=["a@example.com"])
    with pytest.raises(ValueError, match="没有待会签"):
        await decide_rollback(session, item, action="approve", actor_email="a@example.com")

    await request_rollback(session, item)
    with pytest.raises(NotUpdateApproverError):
        await decide_rollback(session, item, action="approve", actor_email="z@example.com")


async def test_rollback_cancel_request(session):
    item = await _prepare_applied(session, "TESTRBA6", approvers=["a@example.com"])
    await request_rollback(session, item)
    item = await cancel_rollback(session, item)
    assert item.rollback_requested_at is None
    assert item.status == "applied"
    with pytest.raises(ValueError, match="没有待会签"):
        await cancel_rollback(session, item)


async def test_rollback_request_revalidates_before_execution(session):
    item = await _prepare_applied(session, "TESTRBA7", approvers=["a@example.com"])
    await request_rollback(session, item)

    # 申请待会签期间，同一法规有更晚的更新单应用：达到阈值也不执行
    second = await create_update(
        session,
        _corpus(
            "TESTRBA7",
            "2026.12.3",
            [("第一条", "甲", "条文甲（三版）。"), ("第三条", "丙", "条文丙。")],
        ),
    )
    await apply_update(session, second)

    with pytest.raises(ValueError, match="更晚"):
        await decide_rollback(session, item, action="approve", actor_email="a@example.com")
    assert item.status == "applied"
    assert item.rollback_requested_at is not None
    rows = await list_rollback_approvals(session, item.id)
    assert rows[0].decision == "pending"  # 校验失败的本次通过不落库


async def test_rollback_request_requires_snapshot(session):
    item = await _prepare_applied(session, "TESTRBA8", approvers=["a@example.com"])
    item.snapshot = {}
    await session.commit()
    with pytest.raises(ValueError, match="快照"):
        await request_rollback(session, item)
    assert item.rollback_requested_at is None


async def test_rollback_api_forbidden_for_non_approver_and_cancel(
    client, tokens, session
):
    """服务层准备会签人不是 admin 的已应用更新单，再走接口验证 403 与撤回。"""
    await import_corpus(
        session, _corpus("TESTRBA9", "2026.12.1", [("第一条", "甲", "条文甲。")])
    )
    item = await create_update(
        session,
        _corpus("TESTRBA9", "2026.12.2", [("第一条", "甲", "条文甲（修订）。")]),
        approvers=["other@example.com"],
    )
    await decide_approval(session, item, action="approve", actor_email="other@example.com")
    await apply_update(session, item, actor_email="other@example.com")

    requested = await client.post(
        f"{UPDATES_PATH}/{item.id}/rollback", headers=auth_header(tokens["admin"])
    )
    assert requested.status_code == 200, requested.text
    data = requested.json()["data"]
    assert data["pending"] is True
    assert data["result"] == {}
    assert data["update"]["status"] == "applied"
    assert data["update"]["rollback_requested_by"] == "admin@idca.local"
    assert [row["decision"] for row in data["update"]["rollback_approvals"]] == ["pending"]

    forbidden = await client.post(
        f"{UPDATES_PATH}/{item.id}/rollback/approve",
        json={"action": "approve"},
        headers=auth_header(tokens["admin"]),
    )
    assert forbidden.status_code == 403

    listed = await client.get(
        f"{UPDATES_PATH}?law=TESTRBA9", headers=auth_header(tokens["admin"])
    )
    assert listed.status_code == 200, listed.text
    row = next(
        entry for entry in listed.json()["data"]["items"] if entry["id"] == item.id
    )
    assert row["rollback_requested_at"] is not None
    assert [approval["approver_email"] for approval in row["rollback_approvals"]] == [
        "other@example.com"
    ]

    cancelled = await client.post(
        f"{UPDATES_PATH}/{item.id}/rollback/cancel", headers=auth_header(tokens["admin"])
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["data"]["rollback_requested_at"] is None
    assert cancelled.json()["data"]["status"] == "applied"