"""P1-B 服务层撤回回归：更新单进入 discarded / rolled_back 即撤回复查提示。

覆盖 task-37：
- 不经 HTTP 直接调用服务函数：弃用、会签驳回、直接回滚、回滚申请、回滚会签
  通过/拒绝/取消、回滚前置校验失败；终态提示保持不变、remind_at 清空、逐租户
  撤回审计只含 update_id/law_code/reason/count（有请求上下文时再加 trace_id），
  不写备注或更新单说明原文；
- 四个 HTTP 路由回归：每个受影响租户恰好一条撤回审计（路由不再重复调用），
  请求 trace_id / actor 上下文进入撤回审计，主审计事件计数不变；
- 脚本 scripts/diff_law_corpus.py 实际 `_discard` 调用路径（无 HTTP）也会撤回；
- 无提示、无权限、仅申请/驳回/取消等非终态路径不撤回、不写审计；
- 跨租户隔离、重复调用幂等、不重复写审计。
"""

import importlib.util
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from conftest import TENANT_A, TENANT_B, auth_header
from sqlalchemy import select

from idca.domains.law import impact_notices as notice_service
from idca.domains.law import updates as update_service
from idca.domains.law.impact_notices import (
    EVENT_WITHDRAWN,
    REASON_APPROVAL_REJECTED,
    REASON_COUNTERSIGN_ROLLED_BACK,
    REASON_DISCARDED,
    REASON_ROLLED_BACK,
)
from idca.domains.law.service import import_corpus
from idca.domains.law.updates import apply_update, create_update
from idca.platform.audit import AuditContext
from idca.platform.models import (
    AuditLog,
    LawCorpusUpdate,
    LawCorpusUpdateApproval,
    LawImpactNotice,
    Review,
    User,
)

UPDATES_PATH = "/api/v1/law/updates"
THIRD_TENANT = "tenant-withdraw-c"
BASE = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
ADMIN_EMAIL = "admin@idca.local"


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready():
    from idca.platform.db import init_db

    await init_db()


def _uuid(prefix: str = "obj") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _diff() -> dict:
    return {
        "added": [],
        "updated": [
            {"article_no": "第四十五条", "topic": "修订", "fields": ["content"]}
        ],
        "removed": [],
        "unchanged": 0,
    }


def _snapshot(version: str = "2026.12.1", *, with_article: bool = False) -> dict:
    articles: list[dict] = []
    if with_article:
        articles.append(
            {
                "article_no": "第一条",
                "topic": "甲",
                "content": "条文甲。",
                "law_name": "服务层撤回测试法",
                "effective_date": "2026-01-01",
                "source_url": "https://example.gov.cn/law",
                "corpus_version": version,
            }
        )
    return {"version": version, "articles": articles}


def _corpus(code: str, version: str, articles: list[tuple[str, str, str]]) -> dict:
    return {
        "law_code": code,
        "law_name": f"测试法（{code}）",
        "effective_date": "2026-01-01",
        "source_url": "https://example.gov.cn/law",
        "corpus_version": version,
        "articles": [
            {"article_no": no, "topic": topic, "text": text}
            for no, topic, text in articles
        ],
    }


async def _seed_update(
    session,
    law_code: str,
    *,
    status: str = "pending",
    approvers: list[str] | None = None,
    approval_threshold: int = 1,
    snapshot: dict | None = None,
    applied_at: datetime | None = None,
) -> LawCorpusUpdate:
    item = LawCorpusUpdate(
        law_code=law_code,
        law_name=f"服务层撤回测试法（{law_code}）",
        corpus_version="2026.12.2",
        previous_version="2026.12.1",
        status=status,
        diff=_diff(),
        affected_rules=[],
        approvers=list(approvers or []),
        approval_threshold=approval_threshold,
        payload={},
        snapshot=snapshot or {},
        applied_at=applied_at,
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    for approver in approvers or []:
        session.add(
            LawCorpusUpdateApproval(
                update_id=item.id,
                approver_email=approver,
                decision="pending",
            )
        )
    if approvers:
        await session.commit()
    return item


async def _seed_review(
    session, *, tenant_id: str = TENANT_A, filename: str = "审查.txt"
) -> Review:
    review = Review(
        tenant_id=tenant_id,
        document_id=_uuid("doc"),
        document_filename=filename,
        status="completed",
        rule_set_version="2026.12.30",
        findings_count=0,
        created_at=BASE,
    )
    session.add(review)
    await session.flush()
    return review


async def _seed_notice(
    session,
    update: LawCorpusUpdate,
    review: Review,
    *,
    tenant_id: str | None = None,
    status: str = "open",
    remind_at: datetime | None = None,
    note: str = "",
    acted_by: str = "",
    acted_at: datetime | None = None,
    notice_id: str | None = None,
) -> LawImpactNotice:
    notice = LawImpactNotice(
        id=notice_id or _uuid("notice"),
        tenant_id=tenant_id or review.tenant_id,
        update_id=update.id,
        review_id=review.id,
        law_code=update.law_code,
        document_filename=review.document_filename,
        finding_ids=[],
        task_ids=[],
        rule_summaries=[],
        assignee_emails=[],
        status=status,
        note=note,
        acted_by=acted_by,
        acted_at=acted_at,
        remind_at=remind_at,
        created_by="seed@idca.local",
        created_at=BASE,
    )
    session.add(notice)
    await session.commit()
    await session.refresh(notice)
    return notice


async def _seed_world(
    session,
    prefix: str,
    *,
    update_status: str = "pending",
    approvers: list[str] | None = None,
    approval_threshold: int = 1,
    snapshot: dict | None = None,
    applied_at: datetime | None = None,
):
    """建一张更新单 + 三租户提示：A 有 open/snoozed/两个终态，B 有 open/终态，C 仅终态。"""
    update = await _seed_update(
        session,
        prefix.upper(),
        status=update_status,
        approvers=approvers,
        approval_threshold=approval_threshold,
        snapshot=snapshot,
        applied_at=applied_at,
    )
    snooze_at = datetime.now(UTC) + timedelta(days=1)
    specs = (
        ("a_open", TENANT_A, "open", None, "", ""),
        ("a_snoozed", TENANT_A, "snoozed", snooze_at, "稍后处理", "seed@idca.local"),
        ("a_scheduled", TENANT_A, "review_scheduled", None, "已安排复查", "seed@idca.local"),
        ("a_no_action", TENANT_A, "no_action", None, "无需处理", "seed@idca.local"),
        ("b_open", TENANT_B, "open", None, "", ""),
        ("b_scheduled", TENANT_B, "review_scheduled", None, "已安排", "seed@idca.local"),
        (
            "c_scheduled",
            THIRD_TENANT,
            "review_scheduled",
            None,
            "仅终态",
            "seed@idca.local",
        ),
    )
    notices: dict[str, LawImpactNotice] = {}
    for key, tenant, status, remind_at, note, acted_by in specs:
        review = await _seed_review(session, tenant_id=tenant, filename=f"{prefix}-{key}.txt")
        notices[key] = await _seed_notice(
            session,
            update,
            review,
            tenant_id=tenant,
            status=status,
            remind_at=remind_at,
            note=note,
            acted_by=acted_by,
            acted_at=BASE if acted_by else None,
            notice_id=f"{prefix}-{key}",
        )
    return update, notices


async def _fetch_notice(session, notice_id: str) -> LawImpactNotice | None:
    await session.commit()
    return await session.scalar(
        select(LawImpactNotice)
        .where(LawImpactNotice.id == notice_id)
        .execution_options(populate_existing=True)
    )


async def _fetch_update(session, update_id: str) -> LawCorpusUpdate | None:
    await session.commit()
    return await session.scalar(
        select(LawCorpusUpdate)
        .where(LawCorpusUpdate.id == update_id)
        .execution_options(populate_existing=True)
    )


async def _audits(
    session,
    event: str,
    *,
    update_id: str | None = None,
    tenant_id: str | None = None,
) -> list[AuditLog]:
    await session.commit()
    rows = list(
        await session.scalars(
            select(AuditLog)
            .where(AuditLog.event == event)
            .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
            .execution_options(populate_existing=True)
        )
    )
    result: list[AuditLog] = []
    for row in rows:
        if tenant_id is not None and row.tenant_id != tenant_id:
            continue
        if update_id is not None and (row.detail or {}).get("update_id") != update_id:
            continue
        result.append(row)
    return result


async def _assert_not_withdrawn(session, update, notices) -> None:
    """非终态转换后：open/snoozed 保持原状态、remind_at 保留、没有撤回审计。"""
    expected = {
        "a_open": "open",
        "a_snoozed": "snoozed",
        "b_open": "open",
        "a_scheduled": "review_scheduled",
        "a_no_action": "no_action",
        "b_scheduled": "review_scheduled",
        "c_scheduled": "review_scheduled",
    }
    for key, status in expected.items():
        row = await _fetch_notice(session, notices[key].id)
        assert row is not None
        assert row.status == status
    snoozed = await _fetch_notice(session, notices["a_snoozed"].id)
    assert snoozed.acted_by == "seed@idca.local"
    assert snoozed.remind_at is not None
    assert await _audits(session, EVENT_WITHDRAWN, update_id=update.id) == []


async def _assert_withdrawn(
    session,
    update: LawCorpusUpdate,
    notices: dict[str, LawImpactNotice],
    *,
    reason: str,
    counts: dict[str, int],
    actor_email: str,
    actor_id: str = "",
    trace_id: str = "",
) -> dict[str, AuditLog]:
    """断言 A/B 的 open/snoozed 被撤回、终态与 C 不动、逐租户恰好一条审计。"""
    expected_acted_by = actor_email or "system"
    for key in ("a_open", "a_snoozed", "b_open"):
        row = await _fetch_notice(session, notices[key].id)
        assert row is not None
        assert row.status == "withdrawn"
        assert row.acted_by == expected_acted_by
        assert _utc(row.acted_at) is not None
        assert row.remind_at is None
    # 提示原备注保留
    assert (await _fetch_notice(session, notices["a_snoozed"].id)).note == "稍后处理"
    # 终态保持不变（含 acted_by/acted_at/note）
    terminals = {
        "a_scheduled": ("review_scheduled", "已安排复查"),
        "a_no_action": ("no_action", "无需处理"),
        "b_scheduled": ("review_scheduled", "已安排"),
        "c_scheduled": ("review_scheduled", "仅终态"),
    }
    for key, (status, note) in terminals.items():
        row = await _fetch_notice(session, notices[key].id)
        assert row is not None
        assert row.status == status
        assert row.note == note
        assert row.acted_by == "seed@idca.local"
        assert _utc(row.acted_at) == BASE
        assert row.remind_at is None

    audits = await _audits(session, EVENT_WITHDRAWN, update_id=update.id)
    by_tenant = {row.tenant_id: row for row in audits}
    assert len(audits) == len(counts)
    assert set(by_tenant) == set(counts)
    for tenant_id, count in counts.items():
        audit = by_tenant[tenant_id]
        detail = audit.detail or {}
        assert detail["update_id"] == update.id
        assert detail["law_code"] == update.law_code
        assert detail["reason"] == reason
        assert detail["count"] == count
        expected_keys = {"update_id", "law_code", "reason", "count"}
        if trace_id:
            expected_keys.add("trace_id")
            assert audit.trace_id == trace_id
            assert detail["trace_id"] == trace_id
        else:
            assert audit.trace_id == ""
            assert "trace_id" not in detail
        # 审计只写必要元数据，绝不包含备注/说明原文
        assert set(detail) == expected_keys
        assert audit.actor_email == actor_email
        assert audit.actor_id == actor_id
    return by_tenant


def _load_script():
    path = Path(__file__).resolve().parents[1] / "scripts" / "diff_law_corpus.py"
    spec = importlib.util.spec_from_file_location("diff_law_corpus_withdraw_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# 1) 直接调用服务函数（不经过 HTTP）：弃用 / 脚本路径
# ---------------------------------------------------------------------------


async def test_service_discard_withdraws_across_tenants_with_audit_context(session):
    update, notices = await _seed_world(session, "svc-discard-ctx")
    context = AuditContext(
        ip="10.0.0.8", user_agent="svc-test-ua", trace_id="trace-svc-discard"
    )
    result = await update_service.discard_update(
        session,
        update,
        note="重复提交",
        actor_email="ops@idca.local",
        actor_id="user-ops-1",
        context=context,
    )
    assert result.status == "discarded"
    assert "重复提交" in result.note

    by_tenant = await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_DISCARDED,
        counts={TENANT_A: 2, TENANT_B: 1},
        actor_email="ops@idca.local",
        actor_id="user-ops-1",
        trace_id="trace-svc-discard",
    )
    for audit in by_tenant.values():
        assert audit.ip == "10.0.0.8"
        assert audit.user_agent == "svc-test-ua"

    # 更新单说明与提示备注原文均不得进入撤回审计
    dumped = json.dumps([audit.detail for audit in by_tenant.values()], ensure_ascii=False)
    assert "稍后处理" not in dumped
    assert "重复提交" not in dumped


async def test_script_discard_path_withdraws_without_http(session, capsys):
    """scripts/diff_law_corpus.py 的 `_discard` 实际路径：直接调服务函数也会撤回。"""
    update, notices = await _seed_world(session, "svc-script")
    await session.commit()

    script = _load_script()
    await script._discard(update.id, "脚本弃用")

    assert f"已弃用更新单：{update.id}" in capsys.readouterr().out
    persisted = await _fetch_update(session, update.id)
    assert persisted.status == "discarded"
    assert "脚本弃用" in persisted.note
    by_tenant = await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_DISCARDED,
        counts={TENANT_A: 2, TENANT_B: 1},
        actor_email="",
    )
    # 无 HTTP 调用走服务默认值：acted_by/审计操作人为 system，无请求上下文
    for audit in by_tenant.values():
        assert audit.actor_id == ""
        assert audit.ip == ""
        assert audit.trace_id == ""


async def test_service_discard_and_withdraw_are_idempotent_no_duplicate_audit(session):
    update, notices = await _seed_world(session, "svc-idempotent")
    await update_service.discard_update(
        session, update, note="首次弃用", actor_email="ops@idca.local"
    )
    assert len(await _audits(session, EVENT_WITHDRAWN, update_id=update.id)) == 2

    again = await notice_service.withdraw_update_notices(
        session, update, reason=REASON_DISCARDED, actor_email="ops@idca.local"
    )
    assert again == 0
    assert len(await _audits(session, EVENT_WITHDRAWN, update_id=update.id)) == 2

    with pytest.raises(ValueError, match="不能弃用"):
        await update_service.discard_update(session, update, note="再次弃用")
    assert len(await _audits(session, EVENT_WITHDRAWN, update_id=update.id)) == 2
    for key in ("a_open", "a_snoozed", "b_open"):
        assert (await _fetch_notice(session, notices[key].id)).status == "withdrawn"


# ---------------------------------------------------------------------------
# 2) 直接调用服务函数：回滚（立即 / 会签 / 拒绝 / 取消 / 校验失败）
# ---------------------------------------------------------------------------


async def test_service_rollback_update_direct_withdraws_once_with_context(session):
    update, notices = await _seed_world(
        session,
        "svc-rollback-direct",
        update_status="applied",
        snapshot=_snapshot(with_article=True),
        applied_at=BASE,
    )
    result = await update_service.rollback_update(
        session,
        update,
        actor_email="ops@idca.local",
        actor_id="user-ops-2",
        context=AuditContext(trace_id="trace-svc-rollback-direct"),
    )
    assert result == {"restored": 1, "deleted": 0, "corpus_version": "2026.12.1"}
    persisted = await _fetch_update(session, update.id)
    assert persisted.status == "rolled_back"
    assert persisted.rolled_back_by == "ops@idca.local"

    by_tenant = await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_ROLLED_BACK,
        counts={TENANT_A: 2, TENANT_B: 1},
        actor_email="ops@idca.local",
        actor_id="user-ops-2",
        trace_id="trace-svc-rollback-direct",
    )
    assert len(by_tenant) == 2


async def test_service_request_rollback_immediate_withdraws_once(session):
    update, notices = await _seed_world(
        session,
        "svc-rollback-immediate",
        update_status="applied",
        snapshot=_snapshot(),
        applied_at=BASE,
    )
    result, executed = await update_service.request_rollback(
        session, update, actor_email="admin@idca.local", actor_id="uid-admin"
    )
    assert executed is True
    assert result["corpus_version"] == "2026.12.1"
    assert (await _fetch_update(session, update.id)).status == "rolled_back"
    # request_rollback → rollback_update 只撤一次、只写一组逐租户审计
    by_tenant = await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_ROLLED_BACK,
        counts={TENANT_A: 2, TENANT_B: 1},
        actor_email="admin@idca.local",
        actor_id="uid-admin",
    )
    assert len(by_tenant) == 2


async def test_service_countersign_pending_reject_cancel_do_not_withdraw(session):
    update, notices = await _seed_world(
        session,
        "svc-rollback-pending",
        update_status="applied",
        approvers=["a@example.com", "b@example.com"],
        approval_threshold=2,
        snapshot=_snapshot(),
        applied_at=BASE,
    )
    # 仅申请回滚：进入会签，不撤回
    result, executed = await update_service.request_rollback(
        session, update, actor_email="a@example.com"
    )
    assert (result, executed) == ({}, False)
    assert (await _fetch_update(session, update.id)).status == "applied"
    await _assert_not_withdrawn(session, update, notices)

    # 会签驳回：取消申请、更新单仍 applied，不撤回
    decided, rollback_result = await update_service.decide_rollback(
        session, update, action="reject", actor_email="a@example.com", note="暂不回滚"
    )
    assert rollback_result is None
    assert decided.status == "applied"
    assert decided.rollback_requested_at is None
    assert "回滚会签驳回：暂不回滚" in decided.note
    await _assert_not_withdrawn(session, update, notices)

    # 取消回滚申请：仍 applied，不撤回
    result, executed = await update_service.request_rollback(
        session, update, actor_email="b@example.com"
    )
    assert executed is False
    cancelled = await update_service.cancel_rollback(session, update)
    assert cancelled.status == "applied"
    assert cancelled.rollback_requested_at is None
    await _assert_not_withdrawn(session, update, notices)


async def test_service_countersign_execution_withdraws_once_at_threshold(session):
    update, notices = await _seed_world(
        session,
        "svc-rollback-threshold",
        update_status="applied",
        approvers=["a@example.com", "b@example.com"],
        approval_threshold=2,
        snapshot=_snapshot(),
        applied_at=BASE,
    )
    await update_service.request_rollback(session, update, actor_email="a@example.com")
    first, first_result = await update_service.decide_rollback(
        session, update, action="approve", actor_email="a@example.com", note="第一票"
    )
    assert first_result is None
    assert first.status == "applied"
    assert first.rollback_requested_at is not None
    await _assert_not_withdrawn(session, update, notices)

    # 第二票达到阈值并执行回滚：只在此刻撤回，且每个租户恰好一条审计
    final_item, final_result = await update_service.decide_rollback(
        session, update, action="approve", actor_email="b@example.com", note="第二票"
    )
    assert final_result is not None
    assert final_result["corpus_version"] == "2026.12.1"
    assert final_item.status == "rolled_back"
    assert final_item.rollback_requested_at is None
    by_tenant = await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_COUNTERSIGN_ROLLED_BACK,
        counts={TENANT_A: 2, TENANT_B: 1},
        actor_email="b@example.com",
    )
    assert len(by_tenant) == 2


async def test_service_decide_rollback_revalidation_failure_does_not_withdraw(session):
    code = "SVC-ROLLBACK-REVALIDATE"
    update, notices = await _seed_world(
        session,
        "svc-rollback-revalidate",
        update_status="applied",
        approvers=["a@example.com"],
        approval_threshold=1,
        snapshot=_snapshot(),
        applied_at=BASE,
    )
    await update_service.request_rollback(session, update, actor_email="a@example.com")

    # 申请待会签期间，同一法规有更晚的更新单应用：达到阈值也不执行、不撤回
    await import_corpus(
        session, _corpus(code, "2026.12.1", [("第一条", "甲", "条文甲。")])
    )
    second = await create_update(
        session,
        _corpus(code, "2026.12.3", [("第一条", "甲", "条文甲（三版）。")]),
    )
    await apply_update(session, second)
    with pytest.raises(ValueError, match="更晚"):
        await update_service.decide_rollback(
            session, update, action="approve", actor_email="a@example.com"
        )
    persisted = await _fetch_update(session, update.id)
    assert persisted.status == "applied"
    assert persisted.rollback_requested_at is not None
    await _assert_not_withdrawn(session, update, notices)


# ---------------------------------------------------------------------------
# 3) 直接调用服务函数：会签驳回导致 discarded / 会签通过不撤回
# ---------------------------------------------------------------------------


async def test_service_approval_reject_withdraws_with_context(session):
    update, notices = await _seed_world(
        session,
        "svc-approval-reject",
        approvers=[ADMIN_EMAIL],
        approval_threshold=1,
    )
    decided = await update_service.decide_approval(
        session,
        update,
        action="reject",
        actor_email=ADMIN_EMAIL,
        note="来源不明",
        actor_id="uid-admin",
        context=AuditContext(trace_id="trace-svc-reject"),
    )
    assert decided.status == "discarded"
    assert "会签驳回：来源不明" in decided.note
    by_tenant = await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_APPROVAL_REJECTED,
        counts={TENANT_A: 2, TENANT_B: 1},
        actor_email=ADMIN_EMAIL,
        actor_id="uid-admin",
        trace_id="trace-svc-reject",
    )
    assert len(by_tenant) == 2


async def test_service_approval_approve_does_not_withdraw(session):
    update, notices = await _seed_world(
        session,
        "svc-approval-approve",
        approvers=[ADMIN_EMAIL],
        approval_threshold=1,
    )
    decided = await update_service.decide_approval(
        session, update, action="approve", actor_email=ADMIN_EMAIL, note="同意"
    )
    assert decided.status == "pending"
    await _assert_not_withdrawn(session, update, notices)


# ---------------------------------------------------------------------------
# 4) HTTP 路由回归：不重复计数、trace_id / actor 上下文、权限与无提示
# ---------------------------------------------------------------------------


async def _admin(session) -> User:
    admin = await session.scalar(select(User).where(User.email == ADMIN_EMAIL))
    assert admin is not None
    return admin


async def test_api_discard_withdraws_once_with_trace_and_actor(client, tokens, session):
    update, notices = await _seed_world(session, "api-discard-ctx")
    trace_id = "trace-api-discard-0001"
    response = await client.post(
        f"{UPDATES_PATH}/{update.id}/discard",
        json={"note": "重复提交"},
        headers={
            **auth_header(tokens["admin"]),
            "X-Trace-Id": trace_id,
            "User-Agent": "withdraw-api-test/1.0",
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == "discarded"
    admin = await _admin(session)
    by_tenant = await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_DISCARDED,
        counts={TENANT_A: 2, TENANT_B: 1},
        actor_email=ADMIN_EMAIL,
        actor_id=admin.id,
        trace_id=trace_id,
    )
    for audit in by_tenant.values():
        assert audit.user_agent == "withdraw-api-test/1.0"
        assert audit.ip
    # 路由仍只写一条主审计，提示撤回审计每个受影响租户恰好一条
    assert len(await _audits(session, "law_corpus_update_discarded", update_id=update.id)) == 1
    assert len(await _audits(session, EVENT_WITHDRAWN, update_id=update.id)) == 2


async def test_api_direct_rollback_withdraws_once_with_trace(client, tokens, session):
    update, notices = await _seed_world(
        session,
        "api-rollback-direct",
        update_status="applied",
        snapshot=_snapshot(),
        applied_at=BASE,
    )
    trace_id = "trace-api-rollback-direct-0001"
    response = await client.post(
        f"{UPDATES_PATH}/{update.id}/rollback",
        headers={**auth_header(tokens["admin"]), "X-Trace-Id": trace_id},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["pending"] is False
    assert data["result"]["corpus_version"] == "2026.12.1"
    assert data["update"]["status"] == "rolled_back"
    admin = await _admin(session)
    by_tenant = await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_ROLLED_BACK,
        counts={TENANT_A: 2, TENANT_B: 1},
        actor_email=ADMIN_EMAIL,
        actor_id=admin.id,
        trace_id=trace_id,
    )
    assert len(by_tenant) == 2
    assert len(await _audits(session, "law_corpus_update_rolled_back", update_id=update.id)) == 1
    assert len(await _audits(session, EVENT_WITHDRAWN, update_id=update.id)) == 2


async def test_api_countersign_rollback_withdraws_once_with_trace(client, tokens, session):
    update, notices = await _seed_world(
        session,
        "api-rollback-countersign",
        update_status="applied",
        approvers=[ADMIN_EMAIL],
        approval_threshold=1,
        snapshot=_snapshot(),
        applied_at=BASE,
    )
    requested = await client.post(
        f"{UPDATES_PATH}/{update.id}/rollback",
        headers={
            **auth_header(tokens["admin"]),
            "X-Trace-Id": "trace-api-rollback-request",
        },
    )
    assert requested.status_code == 200, requested.text
    assert requested.json()["data"]["pending"] is True
    await _assert_not_withdrawn(session, update, notices)

    trace_id = "trace-api-countersign-0001"
    approved = await client.post(
        f"{UPDATES_PATH}/{update.id}/rollback/approve",
        json={"action": "approve", "note": "同意回滚"},
        headers={**auth_header(tokens["admin"]), "X-Trace-Id": trace_id},
    )
    assert approved.status_code == 200, approved.text
    data = approved.json()["data"]
    assert data["pending"] is False
    assert data["result"]["corpus_version"] == "2026.12.1"
    assert data["update"]["status"] == "rolled_back"
    admin = await _admin(session)
    by_tenant = await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_COUNTERSIGN_ROLLED_BACK,
        counts={TENANT_A: 2, TENANT_B: 1},
        actor_email=ADMIN_EMAIL,
        actor_id=admin.id,
        trace_id=trace_id,
    )
    assert len(by_tenant) == 2
    assert len(await _audits(session, "law_corpus_update_rolled_back", update_id=update.id)) == 1
    assert (
        len(await _audits(session, "law_corpus_update_rollback_approved", update_id=update.id))
        == 1
    )
    assert len(await _audits(session, EVENT_WITHDRAWN, update_id=update.id)) == 2


async def test_api_approval_reject_withdraws_once_with_trace(client, tokens, session):
    update, notices = await _seed_world(
        session,
        "api-approval-reject",
        approvers=[ADMIN_EMAIL],
        approval_threshold=1,
    )
    trace_id = "trace-api-reject-0001"
    response = await client.post(
        f"{UPDATES_PATH}/{update.id}/approve",
        json={"action": "reject", "note": "来源不明"},
        headers={**auth_header(tokens["admin"]), "X-Trace-Id": trace_id},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == "discarded"
    admin = await _admin(session)
    by_tenant = await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_APPROVAL_REJECTED,
        counts={TENANT_A: 2, TENANT_B: 1},
        actor_email=ADMIN_EMAIL,
        actor_id=admin.id,
        trace_id=trace_id,
    )
    assert len(by_tenant) == 2
    assert len(await _audits(session, "law_corpus_update_rejected", update_id=update.id)) == 1
    assert len(await _audits(session, EVENT_WITHDRAWN, update_id=update.id)) == 2


async def test_api_no_notices_writes_no_withdraw_audit(client, tokens, session):
    pending = await _seed_update(session, "APINONOTICEDISCARD")
    discarded = await client.post(
        f"{UPDATES_PATH}/{pending.id}/discard",
        json={"note": "无人处理"},
        headers={
            **auth_header(tokens["admin"]),
            "X-Trace-Id": "trace-api-no-notices",
        },
    )
    assert discarded.status_code == 200, discarded.text
    assert discarded.json()["data"]["status"] == "discarded"
    assert await _audits(session, EVENT_WITHDRAWN, update_id=pending.id) == []

    applied = await _seed_update(
        session,
        "APINONOTICEROLLBACK",
        status="applied",
        snapshot=_snapshot(),
        applied_at=BASE,
    )
    rolled = await client.post(
        f"{UPDATES_PATH}/{applied.id}/rollback",
        headers={
            **auth_header(tokens["admin"]),
            "X-Trace-Id": "trace-api-no-notices-2",
        },
    )
    assert rolled.status_code == 200, rolled.text
    assert rolled.json()["data"]["update"]["status"] == "rolled_back"
    assert await _audits(session, EVENT_WITHDRAWN, update_id=applied.id) == []


async def test_api_forbidden_does_not_withdraw_or_audit(client, tokens, session):
    update, notices = await _seed_world(session, "api-forbidden")
    response = await client.post(
        f"{UPDATES_PATH}/{update.id}/discard",
        json={"note": "无权"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 403, response.text
    assert (await _fetch_update(session, update.id)).status == "pending"
    await _assert_not_withdrawn(session, update, notices)
