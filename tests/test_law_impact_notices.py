"""P1-B 精确复查提示后端闭环：生成/刷新、列表、负责人动作、撤回联动与迁移 0097。

覆盖 task-21：
- 生成复用影响清单精确匹配，按「更新单 + 审查」合并 finding/规则/任务/负责人，
  幂等（created/refreshed/unchanged/skipped），只刷新 open/snoozed，终态不重开；
- 列表权限（缺任一读权限 200 空）、租户隔离、scope=active 的 snoozed 到期判定、
  scope=all、update_id 过滤/404、分页与 total；
- 动作权限/跨租户 404、schedule/no_action/snooze 成功与校验、终态/撤回后 409、
  审计不含 note 原文、不改其他业务表；
- 更新弃用、会签驳回、直接回滚、回滚会签执行四条路径的跨租户撤回与逐租户审计，
  以及会签通过/回滚驳回/取消回滚不误撤；
- 迁移 head=0097、SQLite upgrade/downgrade/upgrade 往返与 PostgreSQL 离线 DDL。
"""

import json
import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
import pytest_asyncio
from conftest import TENANT_A, TENANT_B, auth_header
from sqlalchemy import delete, func, select

from idca.domains.law.impact_notices import (
    EVENT_ACTION,
    EVENT_GENERATED,
    EVENT_WITHDRAWN,
    REASON_APPROVAL_REJECTED,
    REASON_COUNTERSIGN_ROLLED_BACK,
    REASON_DISCARDED,
    REASON_ROLLED_BACK,
)
from idca.platform.models import (
    AuditLog,
    Finding,
    LawCorpusUpdate,
    LawCorpusUpdateApproval,
    LawImpactNotice,
    RemediationTask,
    Review,
    Role,
    User,
    UserRole,
)
from idca.platform.security import hash_password

UPDATES_PATH = "/api/v1/law/updates"
NOTICES_PATH = "/api/v1/law/impact-notices"
BASE = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)


@pytest_asyncio.fixture(autouse=True)
async def _clean_notices():
    """每个用例前后清理提示与三类审计，避免共享测试库的跨用例计数干扰。"""
    from idca.platform.db import get_session_factory, init_db

    await init_db()

    async def _wipe() -> None:
        async with get_session_factory()() as db:
            await db.execute(delete(LawImpactNotice))
            await db.execute(
                delete(AuditLog).where(
                    AuditLog.event.in_((EVENT_GENERATED, EVENT_ACTION, EVENT_WITHDRAWN))
                )
            )
            await db.commit()

    await _wipe()
    yield
    await _wipe()


def _uuid(prefix: str = "obj") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _diff(*, updated=(), removed=(), added=()) -> dict:
    return {
        "added": [{"article_no": no, "topic": "新增", "fields": ["新增"]} for no in added],
        "updated": [
            {"article_no": no, "topic": "修订", "fields": ["content"]} for no in updated
        ],
        "removed": [
            {"article_no": no, "topic": "删除", "fields": ["删除"]} for no in removed
        ],
        "unchanged": 0,
    }


def _snapshot(law_code: str, article_no: str) -> dict:
    return {
        "schema": "idca-review-citation-v1",
        "captured_at": "2026-12-20T08:00:00+00:00",
        "law": {
            "law_code": law_code,
            "law_name": "测试法",
            "article_no": article_no,
            "article_text": "条文原文",
            "snapshot_status": "captured",
        },
    }


async def _seed_update(
    session,
    law_code: str,
    diff: dict | None = None,
    *,
    status: str = "pending",
    approvers: list[str] | None = None,
    approval_threshold: int = 1,
    snapshot: dict | None = None,
    applied_at: datetime | None = None,
) -> LawCorpusUpdate:
    item = LawCorpusUpdate(
        law_code=law_code,
        law_name=f"复查提示测试法（{law_code}）",
        corpus_version="2026.12.2",
        previous_version="2026.12.1",
        status=status,
        diff=diff if diff is not None else _diff(updated=["第四十五条"]),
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
    return item


async def _seed_review(
    session,
    *,
    tenant_id: str = TENANT_A,
    filename: str = "审查.txt",
    created_at: datetime | None = None,
) -> Review:
    review = Review(
        tenant_id=tenant_id,
        document_id=_uuid("doc"),
        document_filename=filename,
        status="completed",
        rule_set_version="2026.12.30",
        findings_count=0,
        created_at=created_at or BASE,
    )
    session.add(review)
    await session.flush()
    return review


async def _add_finding(
    session,
    review: Review,
    *,
    snapshot: dict,
    law_code: str,
    rule_id: str = "R-1",
    rule_name: str = "测试规则",
    severity: str = "high",
    law: str = "中华人民共和国个人信息保护法",
    article: str = "第四十五条",
    status: str = "pending",
    finding_id: str | None = None,
) -> Finding:
    finding = Finding(
        id=finding_id or _uuid("finding"),
        tenant_id=review.tenant_id,
        review_id=review.id,
        rule_id=rule_id,
        rule_name=rule_name,
        category="测试",
        severity=severity,
        law=law,
        article=article,
        law_code=law_code,
        citation_snapshot=snapshot,
        source="rule",
        confidence=0.99,
        suggestion="整改",
        status=status,
        decision_note="",
    )
    session.add(finding)
    await session.flush()
    return finding


async def _add_task(
    session,
    *,
    finding_id: str,
    tenant_id: str = TENANT_A,
    title: str = "整改任务",
    status: str = "open",
    due_at: datetime | None = None,
    owner_email: str = "owner@idca.local",
    source: str = "review",
    source_id: str = "",
) -> RemediationTask:
    task = RemediationTask(
        tenant_id=tenant_id,
        title=title,
        source=source,
        source_id=source_id,
        finding_id=finding_id,
        severity="high",
        owner_email=owner_email,
        due_at=due_at,
        status=status,
    )
    session.add(task)
    await session.flush()
    return task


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
    created_by: str = "seed@idca.local",
    created_at: datetime | None = None,
    finding_ids: list[str] | None = None,
    task_ids: list[str] | None = None,
    rule_summaries: list[dict] | None = None,
    assignee_emails: list[str] | None = None,
    document_filename: str | None = None,
    law_code: str | None = None,
    notice_id: str | None = None,
) -> LawImpactNotice:
    notice = LawImpactNotice(
        id=notice_id or _uuid("notice"),
        tenant_id=tenant_id or review.tenant_id,
        update_id=update.id,
        review_id=review.id,
        law_code=law_code if law_code is not None else update.law_code,
        document_filename=(
            document_filename if document_filename is not None else review.document_filename
        ),
        finding_ids=list(finding_ids or []),
        task_ids=list(task_ids or []),
        rule_summaries=list(rule_summaries or []),
        assignee_emails=list(assignee_emails or []),
        status=status,
        note=note,
        acted_by=acted_by,
        acted_at=acted_at,
        remind_at=remind_at,
        created_by=created_by,
        created_at=created_at or BASE,
    )
    session.add(notice)
    await session.commit()
    await session.refresh(notice)
    return notice


async def _custom_role_token(
    client,
    session,
    *,
    permissions: list[str],
    tenant_id: str = TENANT_A,
    email: str | None = None,
    password: str = "Notice#12345",
) -> str:
    """落一个只带指定权限的自建角色用户，返回登录后的访问令牌。"""
    code = "notice_" + uuid.uuid4().hex[:10]
    role = Role(tenant_id=tenant_id, code=code, name=code, permissions=permissions)
    session.add(role)
    await session.flush()
    email = email or f"notice-{uuid.uuid4().hex[:8]}@idca.local"
    user = User(
        tenant_id=tenant_id,
        email=email,
        password_hash=hash_password(password),
        display_name=code,
    )
    session.add(user)
    await session.flush()
    session.add(UserRole(user_id=user.id, role_id=role.id))
    await session.commit()
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert login.status_code == 200, login.text
    return login.json()["data"]["access_token"]


async def _fetch_notice(session, notice_id: str) -> LawImpactNotice | None:
    # 结束可能存在的旧读事务，再用 populate_existing 读取接口写入后的最新值
    await session.commit()
    return await session.scalar(
        select(LawImpactNotice)
        .where(LawImpactNotice.id == notice_id)
        .execution_options(populate_existing=True)
    )


async def _audits(
    session,
    event: str,
    *,
    tenant_id: str | None = None,
    update_id: str | None = None,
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


def _row_dict(obj) -> dict:
    return {column.name: getattr(obj, column.name) for column in obj.__table__.columns}


async def _business_snapshot(session) -> dict[str, list[dict]]:
    snapshot: dict[str, list[dict]] = {}
    for model in (LawCorpusUpdate, Review, Finding, RemediationTask):
        rows = list(
            (
                await session.scalars(
                    select(model)
                    .execution_options(populate_existing=True)
                    .order_by(model.id)
                )
            ).all()
        )
        snapshot[model.__tablename__] = [_row_dict(row) for row in rows]
    return snapshot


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
    """建一张更新单 + 三租户的提示：A 有 open/snoozed/两个终态，B 有 open/终态，C 仅终态。"""
    update = await _seed_update(
        session,
        prefix.upper(),
        _diff(updated=["第四十五条"]),
        status=update_status,
        approvers=approvers,
        approval_threshold=approval_threshold,
        snapshot=snapshot,
        applied_at=applied_at,
    )
    # 会签人名单对应的会签行：与 create_update 的落库形态一致，供 /approve 校验
    for approver in approvers or []:
        session.add(
            LawCorpusUpdateApproval(
                update_id=update.id,
                approver_email=approver,
                decision="pending",
            )
        )
    if approvers:
        await session.commit()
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
            "tenant-notice-c",
            "review_scheduled",
            None,
            "仅终态",
            "seed@idca.local",
        ),
    )
    notices: dict[str, LawImpactNotice] = {}
    for key, tenant, status, remind_at, note, acted_by in specs:
        review = await _seed_review(session, tenant_id=tenant, filename=f"{key}.txt")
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
            created_at=BASE,
            notice_id=f"{prefix}-{key}",
        )
    return update, notices


async def _assert_withdrawn(
    session,
    update: LawCorpusUpdate,
    notices: dict[str, LawImpactNotice],
    *,
    reason: str,
    counts: dict[str, int],
    actor_email: str = "admin@idca.local",
) -> None:
    """断言 A/B 的 open/snoozed 被撤回、终态与 C 不动、逐租户审计计数正确。"""
    a_open = await _fetch_notice(session, notices["a_open"].id)
    a_snoozed = await _fetch_notice(session, notices["a_snoozed"].id)
    b_open = await _fetch_notice(session, notices["b_open"].id)
    for row in (a_open, a_snoozed, b_open):
        assert row is not None
        assert row.status == "withdrawn"
        assert row.acted_by == actor_email
        assert _utc(row.acted_at) is not None
        assert row.remind_at is None
    # 终态保持不变
    a_scheduled = await _fetch_notice(session, notices["a_scheduled"].id)
    a_no_action = await _fetch_notice(session, notices["a_no_action"].id)
    b_scheduled = await _fetch_notice(session, notices["b_scheduled"].id)
    c_scheduled = await _fetch_notice(session, notices["c_scheduled"].id)
    assert a_scheduled.status == "review_scheduled"
    assert a_scheduled.acted_by == "seed@idca.local"
    assert _utc(a_scheduled.acted_at) == BASE
    assert a_scheduled.remind_at is None
    assert a_no_action.status == "no_action"
    assert a_no_action.note == "无需处理"
    assert b_scheduled.status == "review_scheduled"
    assert c_scheduled.status == "review_scheduled"
    # 原备注保留
    assert a_snoozed.note == "稍后处理"

    audits = await _audits(session, EVENT_WITHDRAWN, update_id=update.id)
    by_tenant = {row.tenant_id: row for row in audits}
    assert set(by_tenant) == set(counts)
    for tenant_id, count in counts.items():
        detail = by_tenant[tenant_id].detail or {}
        assert detail["update_id"] == update.id
        assert detail["law_code"] == update.law_code
        assert detail["reason"] == reason
        assert detail["count"] == count
        assert by_tenant[tenant_id].actor_email == actor_email


# ---------------------------------------------------------------------------
# 1) 生成：复用精确影响清单，按审查合并 finding/规则/任务/负责人并写审计
# ---------------------------------------------------------------------------


async def test_generate_merges_per_review_and_matches_impact(client, tokens, session):
    law_code = "NOTICEMERGE1"
    update = await _seed_update(
        session, law_code, _diff(updated=["第四十五条"], removed=["第三十条"])
    )
    review1 = await _seed_review(
        session,
        filename="新审查.txt",
        created_at=datetime(2026, 12, 22, 10, 0, tzinfo=UTC),
    )
    f1 = await _add_finding(
        session,
        review1,
        finding_id="gen-f-01",
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="R-001",
        rule_name="单条引用规则",
        severity="high",
        article="第四十五条",
    )
    await _add_finding(
        session,
        review1,
        finding_id="gen-f-02",
        snapshot=_snapshot(law_code, "第十七条、第四十五条"),
        law_code=law_code,
        rule_id="R-002",
        rule_name="顿号列举规则",
        severity="high",
        article="第十七条、第四十五条",
    )
    f3 = await _add_finding(
        session,
        review1,
        finding_id="gen-f-03",
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="R-001",
        rule_name="单条引用规则",
        severity="medium",
        article="第四十五条",
    )
    f4 = await _add_finding(
        session,
        review1,
        finding_id="gen-f-04",
        snapshot=_snapshot(law_code, "第四十四条至第四十七条"),
        law_code=law_code,
        rule_id="R-003",
        rule_name="范围引用规则",
        severity="low",
        article="规则展示条号",
    )
    # 未命中变更条号：不进入 finding_ids / rule_summaries
    await _add_finding(
        session,
        review1,
        finding_id="gen-f-05",
        snapshot=_snapshot(law_code, "第十七条"),
        law_code=law_code,
        rule_id="R-999",
        rule_name="不匹配规则",
        severity="high",
    )
    t1 = await _add_task(
        session,
        finding_id=f1.id,
        title="A任务",
        status="open",
        due_at=BASE + timedelta(days=1),
        owner_email="owner1@idca.local",
    )
    t2 = await _add_task(
        session,
        finding_id=f1.id,
        title="已复验任务",
        status="verified",
        due_at=BASE - timedelta(days=1),
        owner_email="owner1@idca.local",
    )
    t3 = await _add_task(
        session,
        finding_id=f3.id,
        title="C任务",
        status="open",
        due_at=BASE + timedelta(days=2),
        owner_email="   ",
    )
    t4 = await _add_task(
        session,
        finding_id=f4.id,
        title="B任务",
        status="open",
        due_at=BASE + timedelta(days=1),
        owner_email="owner2@idca.local",
    )
    # 另一租户任务（即使 finding_id 相同）不并入当前租户提示
    t_cross = await _add_task(
        session,
        finding_id=f1.id,
        tenant_id=TENANT_B,
        title="B租户任务",
        status="open",
        due_at=BASE,
        owner_email="b@idca.local",
    )

    review2 = await _seed_review(
        session,
        filename="旧审查.txt",
        created_at=datetime(2026, 12, 21, 10, 0, tzinfo=UTC),
    )
    f6 = await _add_finding(
        session,
        review2,
        finding_id="gen-f-06",
        snapshot=_snapshot(law_code, "第三十条"),
        law_code=law_code,
        rule_id="R-010",
        rule_name="删除条文规则",
        severity="high",
        article="第三十条",
    )
    t5 = await _add_task(
        session,
        finding_id=f6.id,
        title="旧任务",
        status="open",
        due_at=BASE + timedelta(days=3),
        owner_email="owner3@idca.local",
    )

    # B 租户同法规审查：A 生成时不得出现
    review_b = await _seed_review(session, tenant_id=TENANT_B, filename="B租户审查.txt")
    await _add_finding(
        session,
        review_b,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="R-B",
        rule_name="B租户规则",
    )
    await session.commit()

    impact_resp = await client.get(
        f"{UPDATES_PATH}/{update.id}/impact", headers=auth_header(tokens["reviewer"])
    )
    assert impact_resp.status_code == 200, impact_resp.text
    impact = impact_resp.json()["data"]
    assert [r["review_id"] for r in impact["reviews"]] == [review1.id, review2.id]
    impact_findings = {
        r["review_id"]: [f["finding_id"] for f in r["matched_findings"]]
        for r in impact["reviews"]
    }
    impact_tasks: dict[str, list[str]] = {}
    for task in impact["tasks"]:
        impact_tasks.setdefault(task["review_id"], []).append(task["task_id"])

    response = await client.post(
        f"{UPDATES_PATH}/{update.id}/impact-notices",
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert set(data) == {
        "update_id",
        "created",
        "refreshed",
        "unchanged",
        "skipped",
        "notices",
    }
    assert data["update_id"] == update.id
    assert (data["created"], data["refreshed"], data["unchanged"], data["skipped"]) == (
        2,
        0,
        0,
        0,
    )
    assert len(data["notices"]) == 2
    by_review = {notice["review_id"]: notice for notice in data["notices"]}
    assert set(by_review) == {review1.id, review2.id}

    n1 = by_review[review1.id]
    assert set(n1) == {
        "id",
        "update_id",
        "law_code",
        "law_name",
        "corpus_version",
        "previous_version",
        "update_status",
        "review_id",
        "document_filename",
        "finding_ids",
        "task_ids",
        "rule_summaries",
        "assignee_emails",
        "status",
        "note",
        "acted_by",
        "acted_at",
        "remind_at",
        "created_by",
        "created_at",
        "updated_at",
    }
    assert n1["update_id"] == update.id
    assert n1["law_code"] == law_code
    assert n1["law_name"] == update.law_name
    assert n1["corpus_version"] == "2026.12.2"
    assert n1["previous_version"] == "2026.12.1"
    assert n1["update_status"] == "pending"
    assert n1["document_filename"] == "新审查.txt"
    # 匹配顺序与影响清单一致：high > medium > low，再按 rule_id / id
    assert n1["finding_ids"] == ["gen-f-01", "gen-f-02", "gen-f-03", "gen-f-04"]
    assert n1["finding_ids"] == impact_findings[review1.id]
    # 任务顺序与影响清单一致：未关闭优先、due 升序，再 title / id
    assert n1["task_ids"] == [t1.id, t4.id, t3.id, t2.id]
    assert n1["task_ids"] == impact_tasks[review1.id]
    # 规则摘要按 finding 顺序去重（R-001 重复项只保留首次）；article 用 finding 展示条号
    assert n1["rule_summaries"] == [
        {"rule_id": "R-001", "rule_name": "单条引用规则", "article": "第四十五条"},
        {
            "rule_id": "R-002",
            "rule_name": "顿号列举规则",
            "article": "第十七条、第四十五条",
        },
        {"rule_id": "R-003", "rule_name": "范围引用规则", "article": "规则展示条号"},
    ]
    # 负责人去重保序、跳过空白 owner；已复验任务仍计入但不影响顺序
    assert n1["assignee_emails"] == ["owner1@idca.local", "owner2@idca.local"]
    assert n1["status"] == "open"
    assert n1["note"] == ""
    assert n1["acted_by"] == ""
    assert n1["acted_at"] is None
    assert n1["remind_at"] is None
    assert n1["created_by"] == "admin@idca.local"
    for field in ("created_at", "updated_at"):
        parsed = _dt(n1[field])
        assert parsed.tzinfo is not None
        assert parsed.utcoffset() == timedelta(0)

    n2 = by_review[review2.id]
    assert n2["finding_ids"] == ["gen-f-06"]
    assert n2["task_ids"] == [t5.id]
    assert n2["rule_summaries"] == [
        {"rule_id": "R-010", "rule_name": "删除条文规则", "article": "第三十条"}
    ]
    assert n2["assignee_emails"] == ["owner3@idca.local"]
    assert n2["document_filename"] == "旧审查.txt"
    # 排序 created_at desc, id desc
    pairs = [(_dt(notice["created_at"]), notice["id"]) for notice in data["notices"]]
    assert pairs == sorted(pairs, reverse=True)

    # 租户隔离：B 租户未生成任何提示；跨租户任务 id 不出现在响应中
    await session.commit()
    b_rows = list(
        await session.scalars(
            select(LawImpactNotice)
            .where(LawImpactNotice.tenant_id == TENANT_B)
            .execution_options(populate_existing=True)
        )
    )
    assert b_rows == []
    assert t_cross.id not in response.text

    audits = await _audits(
        session, EVENT_GENERATED, tenant_id=TENANT_A, update_id=update.id
    )
    assert len(audits) == 1
    audit = audits[0]
    assert audit.actor_email == "admin@idca.local"
    detail = audit.detail or {}
    assert detail["update_id"] == update.id
    assert detail["law_code"] == law_code
    assert (
        detail["created"],
        detail["refreshed"],
        detail["unchanged"],
        detail["skipped"],
    ) == (2, 0, 0, 0)
    assert "note" not in detail
    assert detail.get("note_chars") is None
    assert "新审查.txt" not in json.dumps(detail, ensure_ascii=False)


# ---------------------------------------------------------------------------
# 2) 生成幂等：仅刷新 open/snoozed 且保留动作字段；终态不重开；仅新建/刷新写审计
# ---------------------------------------------------------------------------


async def test_generate_idempotent_refresh_and_terminal_skip(client, tokens, session):
    law_code = "NOTICEGEN2"
    update = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))
    reviews: list[Review] = []
    tasks: dict[str, RemediationTask] = {}
    for index in range(1, 5):
        review = await _seed_review(
            session,
            filename=f"审查{index}.txt",
            created_at=BASE + timedelta(minutes=index),
        )
        finding = await _add_finding(
            session,
            review,
            finding_id=f"gen2-r{index}-f1",
            snapshot=_snapshot(law_code, "第四十五条"),
            law_code=law_code,
            rule_id=f"R-{index}",
            rule_name=f"规则{index}",
            severity="high",
            article="第四十五条",
        )
        tasks[str(index)] = await _add_task(
            session,
            finding_id=finding.id,
            title=f"任务{index}",
            status="open",
            due_at=BASE + timedelta(days=index),
            # 动作按负责人限制：本用例由 reviewer 执行动作，任务负责人即 reviewer；
            # 刷新时新增的 owner-new 仍用于验证负责人字段刷新
            owner_email="reviewer@idca.local",
        )
        reviews.append(review)
    await session.commit()
    review1, review2, review3, review4 = reviews

    path = f"{UPDATES_PATH}/{update.id}/impact-notices"
    first = await client.post(path, headers=auth_header(tokens["admin"]))
    assert first.status_code == 200, first.text
    first_data = first.json()["data"]
    assert (
        first_data["created"],
        first_data["refreshed"],
        first_data["unchanged"],
        first_data["skipped"],
    ) == (4, 0, 0, 0)
    notices = {row["review_id"]: row for row in first_data["notices"]}
    assert set(notices) == {r.id for r in reviews}
    assert len(await _audits(session, EVENT_GENERATED, update_id=update.id)) == 1

    # 重复生成：全部 unchanged（含已生成但派生字段未变的记录），不新增审计、不重复建行
    second = await client.post(path, headers=auth_header(tokens["admin"]))
    assert second.status_code == 200, second.text
    second_data = second.json()["data"]
    assert (
        second_data["created"],
        second_data["refreshed"],
        second_data["unchanged"],
        second_data["skipped"],
    ) == (0, 0, 4, 0)
    assert {row["review_id"]: row["id"] for row in second_data["notices"]} == {
        key: value["id"] for key, value in notices.items()
    }
    assert len(await _audits(session, EVENT_GENERATED, update_id=update.id)) == 1
    await session.commit()
    assert (
        await session.scalar(
            select(func.count())
            .select_from(LawImpactNotice)
            .where(LawImpactNotice.update_id == update.id)
        )
        == 4
    )

    # open/snoozed 刷新：先把 review1 提示 snooze，再给该审查新增 finding + 任务
    snooze_until = (datetime.now(UTC) + timedelta(days=3)).replace(microsecond=0)
    acted = await client.post(
        f"{NOTICES_PATH}/{notices[review1.id]['id']}/action",
        json={
            "action": "snooze",
            "note": "稍后处理",
            "remind_at": snooze_until.isoformat(),
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert acted.status_code == 200, acted.text
    acted_data = acted.json()["data"]
    assert acted_data["status"] == "snoozed"
    before_refresh = await _fetch_notice(session, notices[review1.id]["id"])
    new_finding = await _add_finding(
        session,
        review1,
        finding_id="gen2-r1-f2",
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="R-1B",
        rule_name="新增规则",
        severity="medium",
        article="第四十五条",
    )
    new_task = await _add_task(
        session,
        finding_id=new_finding.id,
        title="新任务",
        status="open",
        due_at=BASE + timedelta(days=10),
        owner_email="owner-new@idca.local",
    )
    await session.commit()

    refreshed = await client.post(path, headers=auth_header(tokens["admin"]))
    assert refreshed.status_code == 200, refreshed.text
    refreshed_data = refreshed.json()["data"]
    assert (
        refreshed_data["created"],
        refreshed_data["refreshed"],
        refreshed_data["unchanged"],
        refreshed_data["skipped"],
    ) == (0, 1, 3, 0)
    refreshed_notice = next(
        row for row in refreshed_data["notices"] if row["review_id"] == review1.id
    )
    assert refreshed_notice["finding_ids"] == ["gen2-r1-f1", "gen2-r1-f2"]
    assert new_task.id in refreshed_notice["task_ids"]
    assert "owner-new@idca.local" in refreshed_notice["assignee_emails"]
    # 保留 status/note/acted_by/acted_at/remind_at
    assert refreshed_notice["status"] == "snoozed"
    assert refreshed_notice["note"] == "稍后处理"
    assert refreshed_notice["acted_by"] == "reviewer@idca.local"
    assert _dt(refreshed_notice["remind_at"]) == snooze_until
    after_refresh = await _fetch_notice(session, notices[review1.id]["id"])
    assert _utc(after_refresh.acted_at) == _utc(before_refresh.acted_at)
    assert after_refresh.status == "snoozed"
    assert after_refresh.note == "稍后处理"
    audits = await _audits(session, EVENT_GENERATED, update_id=update.id)
    assert len(audits) == 2
    assert (audits[-1].detail or {})["refreshed"] == 1

    # 终态 review_scheduled / no_action 不重开、不改派生字段
    for review, action, note in (
        (review2, "schedule_review", "安排复查"),
        (review3, "no_action", "无需处理：业务已下线"),
    ):
        response = await client.post(
            f"{NOTICES_PATH}/{notices[review.id]['id']}/action",
            json={"action": action, "note": note},
            headers=auth_header(tokens["reviewer"]),
        )
        assert response.status_code == 200, response.text
        await _add_finding(
            session,
            review,
            finding_id=f"gen2-r{reviews.index(review) + 1}-f2",
            snapshot=_snapshot(law_code, "第四十五条"),
            law_code=law_code,
            rule_id=f"R-{reviews.index(review) + 1}B",
            rule_name="终态后新增",
            severity="low",
            article="第四十五条",
        )
        # 释放测试会话的写事务，避免下一次接口写入触发 SQLite database is locked
        await session.commit()
    await session.commit()

    skipped = await client.post(path, headers=auth_header(tokens["admin"]))
    assert skipped.status_code == 200, skipped.text
    skipped_data = skipped.json()["data"]
    assert (
        skipped_data["created"],
        skipped_data["refreshed"],
        skipped_data["unchanged"],
        skipped_data["skipped"],
    ) == (0, 0, 2, 2)
    skipped_by_review = {row["review_id"]: row for row in skipped_data["notices"]}
    assert skipped_by_review[review2.id]["status"] == "review_scheduled"
    assert skipped_by_review[review2.id]["finding_ids"] == ["gen2-r2-f1"]
    assert skipped_by_review[review2.id]["note"] == "安排复查"
    assert skipped_by_review[review3.id]["status"] == "no_action"
    assert skipped_by_review[review3.id]["finding_ids"] == ["gen2-r3-f1"]
    assert len(await _audits(session, EVENT_GENERATED, update_id=update.id)) == 2

    # 已撤回（withdrawn）同样不重开、不改动
    row4 = await _fetch_notice(session, notices[review4.id]["id"])
    row4.status = "withdrawn"
    row4.remind_at = None
    await session.commit()
    await _add_finding(
        session,
        review4,
        finding_id="gen2-r4-f2",
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="R-4B",
        rule_name="撤回后新增",
        severity="low",
        article="第四十五条",
    )
    await session.commit()
    withdrawn = await client.post(path, headers=auth_header(tokens["admin"]))
    assert withdrawn.status_code == 200, withdrawn.text
    withdrawn_data = withdrawn.json()["data"]
    assert (
        withdrawn_data["created"],
        withdrawn_data["refreshed"],
        withdrawn_data["unchanged"],
        withdrawn_data["skipped"],
    ) == (0, 0, 1, 3)
    withdrawn_by_review = {row["review_id"]: row for row in withdrawn_data["notices"]}
    assert withdrawn_by_review[review4.id]["status"] == "withdrawn"
    assert withdrawn_by_review[review4.id]["finding_ids"] == ["gen2-r4-f1"]
    # 全为 unchanged/skipped 时不写生成审计
    assert len(await _audits(session, EVENT_GENERATED, update_id=update.id)) == 2


# ---------------------------------------------------------------------------
# 3) 生成权限 403/404/409；pending/applied 可生成、discarded/rolled_back 不可
# ---------------------------------------------------------------------------


async def test_generate_permissions_and_update_status_conflicts(client, tokens, session):
    law_code = "NOTICEPERM1"
    pending = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))
    review = await _seed_review(session, filename="权限审查.txt")
    await _add_finding(
        session,
        review,
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="R-P",
    )
    discarded = await _seed_update(
        session, law_code, _diff(updated=["第四十五条"]), status="discarded"
    )
    rolled = await _seed_update(
        session, law_code, _diff(updated=["第四十五条"]), status="rolled_back"
    )
    applied = await _seed_update(
        session,
        law_code,
        _diff(updated=["第四十五条"]),
        status="applied",
        applied_at=BASE,
        snapshot={"version": "2026.12.1", "articles": []},
    )
    await session.commit()

    path = f"{UPDATES_PATH}/{pending.id}/impact-notices"
    client.cookies.clear()
    anonymous = await client.post(path)
    assert anonymous.status_code == 401, anonymous.text

    # 内置角色缺少 law:write / workflow:write
    reviewer = await client.post(path, headers=auth_header(tokens["reviewer"]))
    assert reviewer.status_code == 403, reviewer.text
    assert "law:write" in reviewer.json()["message"]
    auditor = await client.post(path, headers=auth_header(tokens["auditor"]))
    assert auditor.status_code == 403, auditor.text
    assert "law:write" in auditor.json()["message"]

    # 四个权限码缺一不可
    cases = [
        (["law:write", "review:read", "workflow:read"], "workflow:write"),
        (["law:write", "review:read", "workflow:write"], "workflow:read"),
        (["law:write", "workflow:read", "workflow:write"], "review:read"),
    ]
    for permissions, missing in cases:
        token = await _custom_role_token(client, session, permissions=permissions)
        denied = await client.post(path, headers=auth_header(token))
        assert denied.status_code == 403, denied.text
        assert missing in denied.json()["message"]

    # 缺权限优先于存在性检查，不泄露单号是否存在
    reviewer_missing = await client.post(
        f"{UPDATES_PATH}/update-not-exists/impact-notices",
        headers=auth_header(tokens["reviewer"]),
    )
    assert reviewer_missing.status_code == 403, reviewer_missing.text

    # admin 可对 pending 生成（tenant A 匹配 1 个审查）
    created = await client.post(path, headers=auth_header(tokens["admin"]))
    assert created.status_code == 200, created.text
    created_data = created.json()["data"]
    assert created_data["created"] == 1
    assert created_data["notices"][0]["update_status"] == "pending"

    # 不存在 404
    missing = await client.post(
        f"{UPDATES_PATH}/update-not-exists/impact-notices",
        headers=auth_header(tokens["admin"]),
    )
    assert missing.status_code == 404, missing.text
    assert "更新单不存在" in missing.json()["message"]

    # discarded / rolled_back 409，且不产生提示
    for item in (discarded, rolled):
        conflict = await client.post(
            f"{UPDATES_PATH}/{item.id}/impact-notices",
            headers=auth_header(tokens["admin"]),
        )
        assert conflict.status_code == 409, conflict.text
    await session.commit()
    assert (
        await session.scalar(
            select(func.count())
            .select_from(LawImpactNotice)
            .where(LawImpactNotice.update_id.in_([discarded.id, rolled.id]))
        )
        == 0
    )

    # applied 仍可生成
    applied_resp = await client.post(
        f"{UPDATES_PATH}/{applied.id}/impact-notices",
        headers=auth_header(tokens["admin"]),
    )
    assert applied_resp.status_code == 200, applied_resp.text
    applied_data = applied_resp.json()["data"]
    assert applied_data["created"] == 1
    assert applied_data["notices"][0]["update_status"] == "applied"


# ---------------------------------------------------------------------------
# 4) 列表：权限（缺任一读权限 200 空）、租户隔离、scope 语义、过滤与分页
# ---------------------------------------------------------------------------


async def test_list_permissions_empty_200_and_filter_404(client, tokens, session):
    law_code = "NOTICELISTPERM"
    update = await _seed_update(session, law_code)
    review = await _seed_review(session, filename="列表权限.txt")
    notice = await _seed_notice(
        session,
        update,
        review,
        finding_ids=["f-1"],
        assignee_emails=["owner@idca.local"],
    )
    await session.commit()

    url = f"{NOTICES_PATH}?update_id={update.id}"
    # 缺任一读权限：200 空，不 403、不泄露
    for permissions in (
        ["law:read", "review:read"],
        ["law:read", "workflow:read"],
        ["review:read", "workflow:read"],
        ["law:read"],
        [],
    ):
        token = await _custom_role_token(client, session, permissions=permissions)
        response = await client.get(url, headers=auth_header(token))
        assert response.status_code == 200, response.text
        assert response.json()["data"] == {"items": [], "total": 0}

    # 三读齐全（含自建角色与内置 reviewer/auditor/admin）可读
    full = await _custom_role_token(
        client,
        session,
        permissions=["law:read", "review:read", "workflow:read"],
    )
    for token in (full, tokens["reviewer"], tokens["auditor"], tokens["admin"]):
        response = await client.get(url, headers=auth_header(token))
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["total"] == 1
        assert [item["id"] for item in data["items"]] == [notice.id]

    # 更新单不存在 404
    missing = await client.get(
        f"{NOTICES_PATH}?update_id=update-not-exists",
        headers=auth_header(tokens["reviewer"]),
    )
    assert missing.status_code == 404, missing.text
    assert "更新单不存在" in missing.json()["message"]

    # 未认证 401
    client.cookies.clear()
    anonymous = await client.get(url)
    assert anonymous.status_code == 401, anonymous.text

    # 参数边界 422
    for query in ("limit=0", "limit=51", "offset=-1", "scope=unknown"):
        bad = await client.get(
            f"{NOTICES_PATH}?{query}", headers=auth_header(tokens["reviewer"])
        )
        assert bad.status_code == 422, (query, bad.text)
    ok = await client.get(
        f"{NOTICES_PATH}?limit=50&offset=0&scope=all",
        headers=auth_header(tokens["reviewer"]),
    )
    assert ok.status_code == 200, ok.text


async def test_list_scope_snoozed_timestamps_tenant_isolation_and_pagination(
    client, tokens, session
):
    now = datetime.now(UTC)
    base = now - timedelta(days=1)
    law_code = "NOTICELIST1"
    update1 = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))
    update2 = await _seed_update(session, law_code, _diff(updated=["第四十六条"]))

    def at(minutes: int) -> datetime:
        return base + timedelta(minutes=minutes)

    async def seed(update, *, filename, minutes, **kwargs):
        review = await _seed_review(session, filename=filename, created_at=base)
        return await _seed_notice(
            session, update, review, created_at=at(minutes), **kwargs
        )

    n_open = await seed(update1, filename="open.txt", minutes=1, notice_id="list-open-1")
    n_open2 = await seed(update1, filename="open2.txt", minutes=2, notice_id="list-open-2")
    n_open3 = await seed(update1, filename="open3.txt", minutes=3, notice_id="list-open-3")
    n_past = await seed(
        update1,
        filename="past.txt",
        minutes=4,
        notice_id="list-past-1",
        status="snoozed",
        remind_at=now - timedelta(minutes=5),
    )
    n_null = await seed(
        update1,
        filename="null.txt",
        minutes=5,
        notice_id="list-null-1",
        status="snoozed",
        remind_at=None,
    )
    n_future = await seed(
        update1,
        filename="future.txt",
        minutes=6,
        notice_id="list-future-1",
        status="snoozed",
        remind_at=now + timedelta(hours=2),
    )
    n_scheduled = await seed(
        update1,
        filename="scheduled.txt",
        minutes=7,
        notice_id="list-sched-1",
        status="review_scheduled",
    )
    n_no_action = await seed(
        update1,
        filename="noaction.txt",
        minutes=8,
        notice_id="list-no-1",
        status="no_action",
    )
    n_withdrawn = await seed(
        update1,
        filename="withdrawn.txt",
        minutes=9,
        notice_id="list-withdrawn-1",
        status="withdrawn",
    )
    n_other_update = await seed(
        update2, filename="other-update.txt", minutes=10, notice_id="list-other-1"
    )
    review_b = await _seed_review(
        session, tenant_id=TENANT_B, filename="B租户列表.txt", created_at=base
    )
    n_b = await _seed_notice(
        session,
        update1,
        review_b,
        tenant_id=TENANT_B,
        notice_id="list-b-1",
        created_at=at(11),
    )

    def ids_sorted(rows: list[tuple[datetime, str]]) -> list[str]:
        return [row[1] for row in sorted(rows, key=lambda item: item[0], reverse=True)]

    update1_all = [
        (_utc(n.created_at), n.id)
        for n in (
            n_open,
            n_open2,
            n_open3,
            n_past,
            n_null,
            n_future,
            n_scheduled,
            n_no_action,
            n_withdrawn,
        )
    ]
    active_expected = {
        n_open.id,
        n_open2.id,
        n_open3.id,
        n_past.id,
        n_null.id,
        n_other_update.id,
    }  # noqa: E501

    # scope=active（默认）：open + 已到期 snoozed + remind_at 为 NULL 的 snoozed
    active = await client.get(
        f"{NOTICES_PATH}?scope=active&limit=50",
        headers=auth_header(tokens["reviewer"]),
    )
    assert active.status_code == 200, active.text
    active_data = active.json()["data"]
    assert active_data["total"] == 6
    assert {item["id"] for item in active_data["items"]} == active_expected
    assert n_future.id not in active.text
    assert n_scheduled.id not in active.text
    assert n_no_action.id not in active.text
    assert n_withdrawn.id not in active.text
    assert n_b.id not in active.text
    expected_active_order = ids_sorted(
        [
            (_utc(n.created_at), n.id)
            for n in (n_open, n_open2, n_open3, n_past, n_null, n_other_update)
        ]
    )
    assert [item["id"] for item in active_data["items"]] == expected_active_order

    # 默认 scope 即 active
    default_scope = await client.get(
        f"{NOTICES_PATH}?limit=50", headers=auth_header(tokens["reviewer"])
    )
    assert default_scope.status_code == 200, default_scope.text
    assert default_scope.json()["data"]["total"] == 6

    # update_id 过滤 + scope=active
    filtered_active = await client.get(
        f"{NOTICES_PATH}?update_id={update1.id}&scope=active&limit=50",
        headers=auth_header(tokens["reviewer"]),
    )
    assert filtered_active.status_code == 200, filtered_active.text
    filtered_active_data = filtered_active.json()["data"]
    assert filtered_active_data["total"] == 5
    assert n_other_update.id not in filtered_active.text

    # scope=all：含 future snoozed / review_scheduled / no_action / withdrawn
    all_update1 = await client.get(
        f"{NOTICES_PATH}?update_id={update1.id}&scope=all&limit=50",
        headers=auth_header(tokens["reviewer"]),
    )
    assert all_update1.status_code == 200, all_update1.text
    all_update1_data = all_update1.json()["data"]
    assert all_update1_data["total"] == 9
    assert [item["id"] for item in all_update1_data["items"]] == ids_sorted(update1_all)
    statuses = [item["status"] for item in all_update1_data["items"]]
    assert statuses.count("open") == 3
    assert statuses.count("snoozed") == 3
    assert statuses.count("review_scheduled") == 1
    assert statuses.count("no_action") == 1
    assert statuses.count("withdrawn") == 1
    assert n_b.id not in all_update1.text

    # 分页：total 为过滤后总数（分页前），排序稳定
    page = await client.get(
        f"{NOTICES_PATH}?update_id={update1.id}&scope=all&limit=2&offset=1",
        headers=auth_header(tokens["reviewer"]),
    )
    assert page.status_code == 200, page.text
    page_data = page.json()["data"]
    assert page_data["total"] == 9
    assert [item["id"] for item in page_data["items"]] == ids_sorted(update1_all)[1:3]

    # 不带 update_id 的 all 包含另一更新单，但不含 B 租户
    all_all = await client.get(
        f"{NOTICES_PATH}?scope=all&limit=50", headers=auth_header(tokens["reviewer"])
    )
    assert all_all.status_code == 200, all_all.text
    assert all_all.json()["data"]["total"] == 10
    assert n_other_update.id in all_all.text
    assert n_b.id not in all_all.text

    # 租户隔离：B 租户只看到自己的提示
    b_all = await client.get(
        f"{NOTICES_PATH}?update_id={update1.id}&scope=all&limit=50",
        headers=auth_header(tokens["outsider"]),
    )
    assert b_all.status_code == 200, b_all.text
    b_data = b_all.json()["data"]
    assert b_data["total"] == 1
    assert [item["id"] for item in b_data["items"]] == [n_b.id]
    for leaked in (n_open.id, n_scheduled.id, n_withdrawn.id):
        assert leaked not in b_all.text

    # 稍后提醒到期（remind_at <= now）后进入 active
    row = await _fetch_notice(session, n_future.id)
    row.remind_at = now - timedelta(seconds=1)
    await session.commit()
    due = await client.get(
        f"{NOTICES_PATH}?update_id={update1.id}&scope=active&limit=50",
        headers=auth_header(tokens["reviewer"]),
    )
    assert due.status_code == 200, due.text
    due_data = due.json()["data"]
    assert due_data["total"] == 6
    assert n_future.id in {item["id"] for item in due_data["items"]}


# ---------------------------------------------------------------------------
# 5) 动作：权限 403/跨租户 404；schedule/no_action/snooze 校验；审计不含原文
# ---------------------------------------------------------------------------


async def test_action_permissions_and_cross_tenant_404(client, tokens, session):
    law_code = "NOTICEACT1"
    update = await _seed_update(session, law_code)
    review_a = await _seed_review(session, filename="A动作审查.txt")
    notice_a = await _seed_notice(
        session, update, review_a, notice_id="act-perm-a"
    )
    review_b = await _seed_review(
        session, tenant_id=TENANT_B, filename="B动作审查.txt"
    )
    notice_b = await _seed_notice(
        session,
        update,
        review_b,
        tenant_id=TENANT_B,
        notice_id="act-perm-b",
    )
    await session.commit()

    path_a = f"{NOTICES_PATH}/{notice_a.id}/action"
    client.cookies.clear()
    anonymous = await client.post(path_a, json={"action": "schedule_review"})
    assert anonymous.status_code == 401, anonymous.text

    # auditor 缺 workflow:write；自定义角色缺任一权限均 403
    auditor = await client.post(
        path_a, json={"action": "schedule_review"}, headers=auth_header(tokens["auditor"])
    )
    assert auditor.status_code == 403, auditor.text
    assert "workflow:write" in auditor.json()["message"]
    cases = [
        (["law:read", "review:read"], "workflow:write"),
        (["review:read", "workflow:write"], "law:read"),
        (["law:read", "workflow:write"], "review:read"),
    ]
    for permissions, missing in cases:
        token = await _custom_role_token(client, session, permissions=permissions)
        denied = await client.post(
            path_a,
            json={"action": "schedule_review"},
            headers=auth_header(token),
        )
        assert denied.status_code == 403, denied.text
        assert missing in denied.json()["message"]

    # 跨租户 / 不存在统一 404，且不改任何提示
    cross_b = await client.post(
        path_a,
        json={"action": "schedule_review"},
        headers=auth_header(tokens["outsider"]),
    )
    assert cross_b.status_code == 404, cross_b.text
    cross_a = await client.post(
        f"{NOTICES_PATH}/{notice_b.id}/action",
        json={"action": "schedule_review"},
        headers=auth_header(tokens["admin"]),
    )
    assert cross_a.status_code == 404, cross_a.text
    missing = await client.post(
        f"{NOTICES_PATH}/notice-not-exists/action",
        json={"action": "schedule_review"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert missing.status_code == 404, missing.text
    assert (await _fetch_notice(session, notice_a.id)).status == "open"
    assert (await _fetch_notice(session, notice_b.id)).status == "open"
    assert await _audits(session, EVENT_ACTION) == []

    # reviewer 具备 law:read + review:read + workflow:write，可执行动作
    ok = await client.post(
        path_a,
        json={"action": "schedule_review"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["data"]["status"] == "review_scheduled"


async def test_action_restricted_to_assignees_with_superuser_and_empty_fallback(
    client, tokens, session
):
    """动作按负责人限制：指定负责人时仅负责人或超级管理员可处理；未指定负责人时回退为有权成员。"""
    from idca.domains.auth.service import AuthService

    law_code = "NOTICEACT4"
    update = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))
    review = await _seed_review(session, filename="负责人审查.txt")
    notice = await _seed_notice(
        session,
        update,
        review,
        notice_id="act-assignee",
        assignee_emails=["Owner@idca.local", " owner2@idca.local "],
    )
    review_free = await _seed_review(session, filename="无负责人审查.txt")
    notice_free = await _seed_notice(
        session, update, review_free, notice_id="act-no-assignee"
    )
    await session.commit()

    path = f"{NOTICES_PATH}/{notice.id}/action"

    # 有权限但不是负责人：403，提示不变、不写审计
    denied = await client.post(
        path,
        json={"action": "schedule_review", "note": "不应成功"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert denied.status_code == 403, denied.text
    assert "负责人" in denied.json()["message"]
    row = await _fetch_notice(session, notice.id)
    assert row.status == "open"
    assert row.acted_by == ""
    assert row.note == ""
    assert await _audits(session, EVENT_ACTION, update_id=update.id) == []

    # 负责人邮箱匹配大小写与首尾空白不敏感
    owner_token = await _custom_role_token(
        client,
        session,
        permissions=["law:read", "review:read", "workflow:write"],
        email="owner2@idca.local",
    )
    allowed = await client.post(
        path,
        json={"action": "no_action", "note": "负责人确认无需处理"},
        headers=auth_header(owner_token),
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["data"]["status"] == "no_action"
    assert allowed.json()["data"]["acted_by"] == "owner2@idca.local"

    # 超级管理员不受负责人限制，直接放行
    super_email = f"super-{uuid.uuid4().hex[:8]}@idca.local"
    super_password = "Super#12345"
    await AuthService(session).create_user(
        tenant_id=TENANT_A,
        email=super_email,
        password=super_password,
        display_name="super",
        role_codes=(),
        is_superuser=True,
    )
    await session.commit()
    login = await client.post(
        "/api/v1/auth/login", json={"email": super_email, "password": super_password}
    )
    assert login.status_code == 200, login.text
    super_token = login.json()["data"]["access_token"]
    review2 = await _seed_review(session, filename="负责人二号审查.txt")
    notice2 = await _seed_notice(
        session,
        update,
        review2,
        notice_id="act-assignee-super",
        assignee_emails=["someone@idca.local"],
    )
    await session.commit()
    super_ok = await client.post(
        f"{NOTICES_PATH}/{notice2.id}/action",
        json={"action": "schedule_review"},
        headers=auth_header(super_token),
    )
    assert super_ok.status_code == 200, super_ok.text
    assert super_ok.json()["data"]["status"] == "review_scheduled"

    # 未指定负责人：回退为具备权限的成员可处理
    fallback = await client.post(
        f"{NOTICES_PATH}/{notice_free.id}/action",
        json={"action": "schedule_review"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert fallback.status_code == 200, fallback.text
    assert fallback.json()["data"]["status"] == "review_scheduled"


async def test_action_schedule_no_action_audit_and_no_side_effects(
    client, tokens, session
):
    law_code = "NOTICEACT2"
    update = await _seed_update(session, law_code)
    review = await _seed_review(session, filename="动作审查.txt")
    finding = await _add_finding(
        session,
        review,
        finding_id="act-f-1",
        snapshot=_snapshot(law_code, "第四十五条"),
        law_code=law_code,
        rule_id="R-A",
        rule_name="规则A",
    )
    task = await _add_task(
        session,
        finding_id=finding.id,
        title="动作任务",
        status="open",
        due_at=BASE + timedelta(days=1),
        owner_email="reviewer@idca.local",
    )
    n_sched = await _seed_notice(
        session,
        update,
        review,
        notice_id="act-sched",
        finding_ids=[finding.id],
        task_ids=[task.id],
        rule_summaries=[
            {"rule_id": "R-A", "rule_name": "规则A", "article": "第四十五条"}
        ],
        assignee_emails=["reviewer@idca.local"],
        document_filename="动作审查.txt",
    )
    review_no = await _seed_review(session, filename="无需处理审查.txt")
    n_no = await _seed_notice(session, update, review_no, notice_id="act-no")
    review_empty = await _seed_review(session, filename="无备注审查.txt")
    n_empty = await _seed_notice(
        session, update, review_empty, notice_id="act-sched-empty"
    )
    await session.commit()

    snapshot_before = await _business_snapshot(session)
    await session.commit()
    secret = "已安排人工复查-敏感内容XYZ"

    response = await client.post(
        f"{NOTICES_PATH}/{n_sched.id}/action",
        json={"action": "schedule_review", "note": f"  {secret}  "},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "review_scheduled"
    assert data["note"] == secret
    assert data["acted_by"] == "reviewer@idca.local"
    assert data["acted_at"] is not None
    assert _dt(data["acted_at"]).utcoffset() == timedelta(0)
    assert data["remind_at"] is None
    # 其他字段不变、更新单信息从当前更新单反查
    assert data["finding_ids"] == [finding.id]
    assert data["task_ids"] == [task.id]
    assert data["rule_summaries"] == [
        {"rule_id": "R-A", "rule_name": "规则A", "article": "第四十五条"}
    ]
    assert data["assignee_emails"] == ["reviewer@idca.local"]
    assert data["document_filename"] == "动作审查.txt"
    assert data["update_status"] == "pending"
    assert data["law_name"] == update.law_name
    assert data["corpus_version"] == "2026.12.2"
    assert data["previous_version"] == "2026.12.1"

    audits = await _audits(session, EVENT_ACTION, tenant_id=TENANT_A, update_id=update.id)
    assert len(audits) == 1
    audit = audits[0]
    assert audit.actor_email == "reviewer@idca.local"
    detail = audit.detail or {}
    assert detail["notice_id"] == n_sched.id
    assert detail["update_id"] == update.id
    assert detail["review_id"] == review.id
    assert detail["action"] == "schedule_review"
    assert detail["status"] == "review_scheduled"
    assert detail["has_note"] is True
    assert detail["note_chars"] == len(secret)
    assert "remind_at" not in detail
    assert "note" not in detail
    assert secret not in json.dumps(detail, ensure_ascii=False)

    # 终态一次性：再次动作 409，不改数据、不追加审计
    repeat = await client.post(
        f"{NOTICES_PATH}/{n_sched.id}/action",
        json={"action": "schedule_review", "note": "再次安排"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert repeat.status_code == 409, repeat.text
    row = await _fetch_notice(session, n_sched.id)
    assert row.status == "review_scheduled"
    assert row.note == secret
    assert row.acted_by == "reviewer@idca.local"
    assert len(await _audits(session, EVENT_ACTION, update_id=update.id)) == 1

    # no_action：去除空白后必填；空/纯空白/超长均 422 且不改数据
    for note in ("", "   "):
        invalid = await client.post(
            f"{NOTICES_PATH}/{n_no.id}/action",
            json={"action": "no_action", "note": note},
            headers=auth_header(tokens["reviewer"]),
        )
        assert invalid.status_code == 422, invalid.text
    row_no = await _fetch_notice(session, n_no.id)
    assert row_no.status == "open"
    assert row_no.acted_by == ""
    too_long = await client.post(
        f"{NOTICES_PATH}/{n_no.id}/action",
        json={"action": "no_action", "note": "x" * 1001},
        headers=auth_header(tokens["reviewer"]),
    )
    assert too_long.status_code == 422, too_long.text
    assert len(await _audits(session, EVENT_ACTION, update_id=update.id)) == 1

    no_secret = "无需处理：业务已下线-敏感ABC"
    no_action = await client.post(
        f"{NOTICES_PATH}/{n_no.id}/action",
        json={"action": "no_action", "note": f"  {no_secret}  "},
        headers=auth_header(tokens["reviewer"]),
    )
    assert no_action.status_code == 200, no_action.text
    no_data = no_action.json()["data"]
    assert no_data["status"] == "no_action"
    assert no_data["note"] == no_secret
    assert no_data["remind_at"] is None
    assert no_data["acted_by"] == "reviewer@idca.local"
    audits = await _audits(session, EVENT_ACTION, tenant_id=TENANT_A, update_id=update.id)
    assert len(audits) == 2
    no_audit = next(
        row for row in audits if (row.detail or {}).get("action") == "no_action"
    )
    no_detail = no_audit.detail or {}
    assert no_detail["notice_id"] == n_no.id
    assert no_detail["status"] == "no_action"
    assert no_detail["has_note"] is True
    assert no_detail["note_chars"] == len(no_secret)
    assert "remind_at" not in no_detail
    assert no_secret not in json.dumps(no_detail, ensure_ascii=False)
    repeat_no = await client.post(
        f"{NOTICES_PATH}/{n_no.id}/action",
        json={"action": "no_action", "note": "再次无需处理"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert repeat_no.status_code == 409, repeat_no.text

    # schedule_review 无备注：允许，has_note=False / note_chars=0
    empty_resp = await client.post(
        f"{NOTICES_PATH}/{n_empty.id}/action",
        json={"action": "schedule_review"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert empty_resp.status_code == 200, empty_resp.text
    assert empty_resp.json()["data"]["status"] == "review_scheduled"
    assert empty_resp.json()["data"]["note"] == ""
    audits = await _audits(session, EVENT_ACTION, tenant_id=TENANT_A, update_id=update.id)
    assert len(audits) == 3
    empty_audit = next(
        row for row in audits if (row.detail or {}).get("notice_id") == n_empty.id
    )
    assert (empty_audit.detail or {})["has_note"] is False
    assert (empty_audit.detail or {})["note_chars"] == 0

    # 不改其他业务表（更新单/审查/finding/整改任务逐字段不变）
    await session.commit()
    snapshot_after = await _business_snapshot(session)
    assert snapshot_after == snapshot_before
    update_after = await session.scalar(
        select(LawCorpusUpdate)
        .where(LawCorpusUpdate.id == update.id)
        .execution_options(populate_existing=True)
    )
    assert update_after.status == "pending"
    task_after = await session.scalar(
        select(RemediationTask)
        .where(RemediationTask.id == task.id)
        .execution_options(populate_existing=True)
    )
    assert task_after.status == "open"

    # 更新单已弃用/已回滚、提示已撤回：动作 409 且不改数据
    discarded = await _seed_update(
        session, "NOTICEACT3", _diff(updated=["第四十五条"]), status="discarded"
    )
    r_discarded = await _seed_review(session, filename="已弃用.txt")
    n_discarded = await _seed_notice(
        session, discarded, r_discarded, notice_id="act-discarded"
    )
    rolled = await _seed_update(
        session, "NOTICEACT3", _diff(updated=["第四十五条"]), status="rolled_back"
    )
    r_rolled = await _seed_review(session, filename="已回滚.txt")
    n_rolled = await _seed_notice(
        session, rolled, r_rolled, notice_id="act-rolled"
    )
    r_withdrawn = await _seed_review(session, filename="已撤回.txt")
    n_withdrawn = await _seed_notice(
        session,
        update,
        r_withdrawn,
        notice_id="act-withdrawn",
        status="withdrawn",
    )
    await session.commit()
    for notice_id in (n_discarded.id, n_rolled.id, n_withdrawn.id):
        conflict = await client.post(
            f"{NOTICES_PATH}/{notice_id}/action",
            json={"action": "schedule_review", "note": "不应成功"},
            headers=auth_header(tokens["reviewer"]),
        )
        assert conflict.status_code == 409, conflict.text
    for notice_id in (n_discarded.id, n_rolled.id):
        assert (await _fetch_notice(session, notice_id)).status == "open"
    assert (await _fetch_notice(session, n_withdrawn.id)).status == "withdrawn"
    assert len(await _audits(session, EVENT_ACTION, update_id=update.id)) == 3
    assert await _audits(session, EVENT_ACTION, update_id=discarded.id) == []
    assert await _audits(session, EVENT_ACTION, update_id=rolled.id) == []


async def test_action_snooze_requires_future_utc_and_supports_resnooze(
    client, tokens, session
):
    law_code = "NOTICESNOOZE"
    update = await _seed_update(session, law_code, _diff(updated=["第四十五条"]))
    review = await _seed_review(session, filename="稍后提醒审查.txt")
    notice = await _seed_notice(
        session, update, review, notice_id="snooze-1", status="open"
    )
    await session.commit()
    path = f"{NOTICES_PATH}/{notice.id}/action"

    # 缺少 remind_at / 过去时间均 422，不改数据
    missing = await client.post(
        path, json={"action": "snooze"}, headers=auth_header(tokens["reviewer"])
    )
    assert missing.status_code == 422, missing.text
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    past_resp = await client.post(
        path,
        json={"action": "snooze", "remind_at": past, "note": "过去"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert past_resp.status_code == 422, past_resp.text
    row = await _fetch_notice(session, notice.id)
    assert row.status == "open"
    assert row.remind_at is None
    assert row.acted_by == ""
    assert await _audits(session, EVENT_ACTION, update_id=update.id) == []

    # 合法未来时间：+08:00 输入归一为 UTC 存储与返回
    future = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0)
    future_offset = future.astimezone(timezone(timedelta(hours=8)))
    ok = await client.post(
        path,
        json={
            "action": "snooze",
            "remind_at": future_offset.isoformat(),
            "note": "稍后提醒",
        },
        headers=auth_header(tokens["reviewer"]),
    )
    assert ok.status_code == 200, ok.text
    data = ok.json()["data"]
    assert data["status"] == "snoozed"
    assert _dt(data["remind_at"]) == future
    assert _dt(data["remind_at"]).utcoffset() == timedelta(0)
    assert data["note"] == "稍后提醒"
    assert data["acted_by"] == "reviewer@idca.local"
    assert data["acted_at"] is not None

    audits = await _audits(session, EVENT_ACTION, tenant_id=TENANT_A, update_id=update.id)
    assert len(audits) == 1
    detail = audits[0].detail or {}
    assert detail["action"] == "snooze"
    assert _dt(detail["remind_at"]) == future
    assert detail["has_note"] is True
    assert detail["note_chars"] == len("稍后提醒")
    assert "稍后提醒" not in json.dumps(detail, ensure_ascii=False)

    # 未来稍后提醒不出现在 active，scope=all 可见
    active = await client.get(
        f"{NOTICES_PATH}?update_id={update.id}&scope=active",
        headers=auth_header(tokens["reviewer"]),
    )
    assert active.status_code == 200, active.text
    assert active.json()["data"] == {"items": [], "total": 0}
    all_resp = await client.get(
        f"{NOTICES_PATH}?update_id={update.id}&scope=all",
        headers=auth_header(tokens["reviewer"]),
    )
    assert all_resp.status_code == 200, all_resp.text
    all_data = all_resp.json()["data"]
    assert all_data["total"] == 1
    assert all_data["items"][0]["status"] == "snoozed"

    # snoozed 非终态：可再次 snooze（无备注）或改安排复查
    second = (datetime.now(UTC) + timedelta(days=5)).replace(microsecond=0)
    again = await client.post(
        path,
        json={"action": "snooze", "remind_at": second.isoformat()},
        headers=auth_header(tokens["reviewer"]),
    )
    assert again.status_code == 200, again.text
    again_data = again.json()["data"]
    assert again_data["status"] == "snoozed"
    assert _dt(again_data["remind_at"]) == second
    assert again_data["note"] == ""
    audits = await _audits(session, EVENT_ACTION, tenant_id=TENANT_A, update_id=update.id)
    assert len(audits) == 2
    no_note_audit = next(
        row
        for row in audits
        if (row.detail or {}).get("has_note") is False
    )
    assert (no_note_audit.detail or {})["note_chars"] == 0
    assert _dt((no_note_audit.detail or {})["remind_at"]) == second

    scheduled = await client.post(
        path,
        json={"action": "schedule_review", "note": "改期复查"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert scheduled.status_code == 200, scheduled.text
    scheduled_data = scheduled.json()["data"]
    assert scheduled_data["status"] == "review_scheduled"
    assert scheduled_data["remind_at"] is None
    assert scheduled_data["note"] == "改期复查"


# ---------------------------------------------------------------------------
# 6) 更新弃用 / 会签驳回 / 直接回滚 / 回滚会签执行：跨租户撤回与逐租户审计
# ---------------------------------------------------------------------------


async def test_discard_withdraws_notices_across_tenants_and_audits(
    client, tokens, session
):
    update, notices = await _seed_world(session, "nwdiscard")
    response = await client.post(
        f"{UPDATES_PATH}/{update.id}/discard",
        json={"note": "重复提交"},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == "discarded"
    await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_DISCARDED,
        counts={TENANT_A: 2, TENANT_B: 1},
    )

    # 撤回后：A 租户 active 不再出现；scope=all 可见 withdrawn
    active = await client.get(
        f"{NOTICES_PATH}?update_id={update.id}&scope=active&limit=50",
        headers=auth_header(tokens["reviewer"]),
    )
    assert active.status_code == 200, active.text
    assert active.json()["data"] == {"items": [], "total": 0}
    all_resp = await client.get(
        f"{NOTICES_PATH}?update_id={update.id}&scope=all&limit=50",
        headers=auth_header(tokens["reviewer"]),
    )
    assert all_resp.status_code == 200, all_resp.text
    all_data = all_resp.json()["data"]
    assert all_data["total"] == 4
    assert {item["status"] for item in all_data["items"]} == {
        "withdrawn",
        "review_scheduled",
        "no_action",
    }
    assert sum(1 for item in all_data["items"] if item["status"] == "withdrawn") == 2
    assert {item["id"] for item in all_data["items"] if item["status"] == "withdrawn"} == {
        notices["a_open"].id,
        notices["a_snoozed"].id,
    }
    # B 租户同样可见自己的 withdrawn
    b_all = await client.get(
        f"{NOTICES_PATH}?update_id={update.id}&scope=all&limit=50",
        headers=auth_header(tokens["outsider"]),
    )
    assert b_all.status_code == 200, b_all.text
    b_data = b_all.json()["data"]
    assert b_data["total"] == 2
    assert {item["status"] for item in b_data["items"]} == {
        "withdrawn",
        "review_scheduled",
    }

    # 对已撤回提示动作 409，且不改数据
    acted = await client.post(
        f"{NOTICES_PATH}/{notices['a_open'].id}/action",
        json={"action": "schedule_review"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert acted.status_code == 409, acted.text
    row = await _fetch_notice(session, notices["a_open"].id)
    assert row.status == "withdrawn"
    assert row.acted_by == "admin@idca.local"


async def test_approval_reject_withdraws_notices(client, tokens, session):
    update, notices = await _seed_world(
        session,
        "nwreject",
        approvers=["admin@idca.local"],
        approval_threshold=1,
    )
    response = await client.post(
        f"{UPDATES_PATH}/{update.id}/approve",
        json={"action": "reject", "note": "来源不明"},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == "discarded"
    await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_APPROVAL_REJECTED,
        counts={TENANT_A: 2, TENANT_B: 1},
    )


async def test_direct_rollback_withdraws_notices(client, tokens, session):
    update, notices = await _seed_world(
        session,
        "nwrollback",
        update_status="applied",
        approvers=[],
        approval_threshold=1,
        snapshot={"version": "2026.12.1", "articles": []},
        applied_at=BASE,
    )
    response = await client.post(
        f"{UPDATES_PATH}/{update.id}/rollback",
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["pending"] is False
    assert data["result"]
    assert data["update"]["status"] == "rolled_back"
    await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_ROLLED_BACK,
        counts={TENANT_A: 2, TENANT_B: 1},
    )


async def test_countersign_rollback_execution_withdraws_notices(
    client, tokens, session
):
    update, notices = await _seed_world(
        session,
        "nwcountersign",
        update_status="applied",
        approvers=["admin@idca.local"],
        approval_threshold=1,
        snapshot={"version": "2026.12.1", "articles": []},
        applied_at=BASE,
    )
    # 仅发起回滚申请：尚未执行，不撤回
    requested = await client.post(
        f"{UPDATES_PATH}/{update.id}/rollback",
        headers=auth_header(tokens["admin"]),
    )
    assert requested.status_code == 200, requested.text
    requested_data = requested.json()["data"]
    assert requested_data["pending"] is True
    assert requested_data["update"]["status"] == "applied"
    assert (await _fetch_notice(session, notices["a_open"].id)).status == "open"
    assert (await _fetch_notice(session, notices["a_snoozed"].id)).status == "snoozed"
    assert (await _fetch_notice(session, notices["b_open"].id)).status == "open"
    assert await _audits(session, EVENT_WITHDRAWN, update_id=update.id) == []

    # 达到阈值并执行回滚：result 非空，撤回
    response = await client.post(
        f"{UPDATES_PATH}/{update.id}/rollback/approve",
        json={"action": "approve", "note": "同意回滚"},
        headers=auth_header(tokens["admin"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["pending"] is False
    assert data["result"]
    assert data["update"]["status"] == "rolled_back"
    await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_COUNTERSIGN_ROLLED_BACK,
        counts={TENANT_A: 2, TENANT_B: 1},
    )


async def test_partial_rollback_approval_does_not_withdraw_until_threshold(
    client, tokens, session
):
    second_email = "notice-second-approver@idca.local"
    second_token = await _custom_role_token(
        client,
        session,
        permissions=[
            "law:read",
            "law:write",
            "review:read",
            "workflow:read",
            "workflow:write",
        ],
        email=second_email,
    )
    update, notices = await _seed_world(
        session,
        "nwpartial",
        update_status="applied",
        approvers=["admin@idca.local", second_email],
        approval_threshold=2,
        snapshot={"version": "2026.12.1", "articles": []},
        applied_at=BASE,
    )
    requested = await client.post(
        f"{UPDATES_PATH}/{update.id}/rollback",
        headers=auth_header(tokens["admin"]),
    )
    assert requested.status_code == 200, requested.text

    # 第一票未达阈值：result 为空、更新单仍 applied，不撤回
    first = await client.post(
        f"{UPDATES_PATH}/{update.id}/rollback/approve",
        json={"action": "approve", "note": "第一票"},
        headers=auth_header(tokens["admin"]),
    )
    assert first.status_code == 200, first.text
    first_data = first.json()["data"]
    assert first_data["pending"] is True
    assert first_data["result"] == {}
    assert first_data["update"]["status"] == "applied"
    assert (await _fetch_notice(session, notices["a_open"].id)).status == "open"
    assert (await _fetch_notice(session, notices["a_snoozed"].id)).status == "snoozed"
    assert (await _fetch_notice(session, notices["b_open"].id)).status == "open"
    assert await _audits(session, EVENT_WITHDRAWN, update_id=update.id) == []

    # 第二票达到阈值并执行回滚：此时才撤回
    second = await client.post(
        f"{UPDATES_PATH}/{update.id}/rollback/approve",
        json={"action": "approve", "note": "第二票"},
        headers=auth_header(second_token),
    )
    assert second.status_code == 200, second.text
    second_data = second.json()["data"]
    assert second_data["pending"] is False
    assert second_data["result"]
    assert second_data["update"]["status"] == "rolled_back"
    await _assert_withdrawn(
        session,
        update,
        notices,
        reason=REASON_COUNTERSIGN_ROLLED_BACK,
        counts={TENANT_A: 2, TENANT_B: 1},
        actor_email=second_email,
    )


async def test_non_withdraw_paths_keep_notices_open(client, tokens, session):
    # 会签通过（未弃用）不撤回
    pending, pending_notices = await _seed_world(
        session,
        "nwapprove",
        approvers=["admin@idca.local"],
        approval_threshold=1,
    )
    approved = await client.post(
        f"{UPDATES_PATH}/{pending.id}/approve",
        json={"action": "approve", "note": "同意"},
        headers=auth_header(tokens["admin"]),
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["status"] == "pending"
    assert (await _fetch_notice(session, pending_notices["a_open"].id)).status == "open"
    assert (
        await _fetch_notice(session, pending_notices["a_snoozed"].id)
    ).status == "snoozed"
    assert await _audits(session, EVENT_WITHDRAWN, update_id=pending.id) == []

    # 回滚会签驳回、取消回滚申请均不撤回
    applied, applied_notices = await _seed_world(
        session,
        "nwrollbackrej",
        update_status="applied",
        approvers=["admin@idca.local"],
        approval_threshold=1,
        snapshot={"version": "2026.12.1", "articles": []},
        applied_at=BASE,
    )
    requested = await client.post(
        f"{UPDATES_PATH}/{applied.id}/rollback",
        headers=auth_header(tokens["admin"]),
    )
    assert requested.status_code == 200, requested.text
    assert requested.json()["data"]["pending"] is True
    rejected = await client.post(
        f"{UPDATES_PATH}/{applied.id}/rollback/approve",
        json={"action": "reject", "note": "暂不回滚"},
        headers=auth_header(tokens["admin"]),
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["data"]["update"]["status"] == "applied"
    assert (
        await _fetch_notice(session, applied_notices["a_open"].id)
    ).status == "open"
    assert (
        await _fetch_notice(session, applied_notices["b_open"].id)
    ).status == "open"
    assert await _audits(session, EVENT_WITHDRAWN, update_id=applied.id) == []

    requested_again = await client.post(
        f"{UPDATES_PATH}/{applied.id}/rollback",
        headers=auth_header(tokens["admin"]),
    )
    assert requested_again.status_code == 200, requested_again.text
    assert requested_again.json()["data"]["pending"] is True
    cancelled = await client.post(
        f"{UPDATES_PATH}/{applied.id}/rollback/cancel",
        headers=auth_header(tokens["admin"]),
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["data"]["status"] == "applied"
    assert (
        await _fetch_notice(session, applied_notices["a_snoozed"].id)
    ).status == "snoozed"
    assert (
        await _fetch_notice(session, applied_notices["b_open"].id)
    ).status == "open"
    assert await _audits(session, EVENT_WITHDRAWN, update_id=applied.id) == []


# ---------------------------------------------------------------------------
# 7) 迁移 0097：head/chain、SQLite 往返与 PostgreSQL 离线 DDL
# ---------------------------------------------------------------------------


def _alembic(root: Path, database_url: str, *args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["IDCA_DATABASE_URL"] = database_url
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def test_migration_head_is_0102_and_chain():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "alembic"))
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ["0102_revision_check_amendments"]
    head = script.get_revision("0102_revision_check_amendments")
    assert head is not None
    assert head.down_revision == "0101_tenant_time_indexes"
    tenant_time = script.get_revision("0101_tenant_time_indexes")
    assert tenant_time is not None
    assert tenant_time.down_revision == "0100_index_hygiene"
    hygiene = script.get_revision("0100_index_hygiene")
    assert hygiene is not None
    assert hygiene.down_revision == "0099_revision_finding_dispositions"
    dispositions = script.get_revision("0099_revision_finding_dispositions")
    assert dispositions is not None
    assert dispositions.down_revision == "0098_knowledge_qa_records"
    qa_feature = script.get_revision("0098_knowledge_qa_records")
    assert qa_feature is not None
    assert qa_feature.down_revision == "0097_law_impact_notices"
    parent = script.get_revision("0097_law_impact_notices")
    assert parent is not None
    assert parent.down_revision == "0096_revision_confirmations"
    chain = []
    revision = head
    while revision is not None:
        chain.append(revision.revision)
        revision = (
            script.get_revision(revision.down_revision)
            if revision.down_revision
            else None
        )
    assert chain[:11] == [
        "0102_revision_check_amendments",
        "0101_tenant_time_indexes",
        "0100_index_hygiene",
        "0099_revision_finding_dispositions",
        "0098_knowledge_qa_records",
        "0097_law_impact_notices",
        "0096_revision_confirmations",
        "0095_revision_checks",
        "0094_report_snapshots",
        "0093_review_citation_snapshot",
        "0092_data_integrity",
    ]


def test_migration_0097_upgrade_downgrade_roundtrip(tmp_path):
    root = Path(__file__).resolve().parents[1]
    db_file = tmp_path / "law-impact-notices-migrate.db"
    url = f"sqlite+aiosqlite:///{db_file.as_posix()}"

    upgraded = _alembic(root, url, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr + upgraded.stdout

    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0102_revision_check_amendments",)
        ]
        # head 0101：0100 / 0101 只动索引；0099 逐项处置表、0098 问答记录与
        # 0097 复查提示表仍保留
        assert (
            conn.execute(
                "select name from sqlite_master "
                "where name='revision_finding_dispositions'"
            ).fetchone()
            is not None
        )
        assert (
            conn.execute(
                "select name from sqlite_master where name='knowledge_qa_records'"
            ).fetchone()
            is not None
        )
        info = conn.execute("pragma table_info(law_impact_notices)").fetchall()
        assert {row[1]: row[2] for row in info} == {
            "id": "VARCHAR(36)",
            "tenant_id": "VARCHAR(36)",
            "update_id": "VARCHAR(36)",
            "review_id": "VARCHAR(36)",
            "law_code": "VARCHAR(32)",
            "document_filename": "VARCHAR(255)",
            "finding_ids": "JSON",
            "task_ids": "JSON",
            "rule_summaries": "JSON",
            "assignee_emails": "JSON",
            "status": "VARCHAR(20)",
            "note": "TEXT",
            "acted_by": "VARCHAR(255)",
            "acted_at": "DATETIME",
            "remind_at": "DATETIME",
            "created_by": "VARCHAR(255)",
            "created_at": "DATETIME",
            "updated_at": "DATETIME",
        }
        not_null = {row[1]: row[3] for row in info}
        for column in (
            "id",
            "tenant_id",
            "update_id",
            "review_id",
            "law_code",
            "document_filename",
            "finding_ids",
            "task_ids",
            "rule_summaries",
            "assignee_emails",
            "status",
            "note",
            "acted_by",
            "created_by",
            "created_at",
            "updated_at",
        ):
            assert not_null[column] == 1, column
        assert not_null["acted_at"] == 0
        assert not_null["remind_at"] == 0
        defaults = {row[1]: row[4] for row in info}
        assert defaults["law_code"] == "''"
        assert defaults["document_filename"] == "''"
        assert defaults["finding_ids"] == "'[]'"
        assert defaults["task_ids"] == "'[]'"
        assert defaults["rule_summaries"] == "'[]'"
        assert defaults["assignee_emails"] == "'[]'"
        assert defaults["status"] == "'open'"
        assert defaults["note"] == "''"
        assert defaults["acted_by"] == "''"
        assert defaults["created_by"] == "''"
        assert defaults["acted_at"] is None
        assert defaults["remind_at"] is None
        assert "CURRENT_TIMESTAMP" in (defaults["created_at"] or "").upper()
        assert "CURRENT_TIMESTAMP" in (defaults["updated_at"] or "").upper()

        unique_columns = []
        for index in conn.execute("pragma index_list(law_impact_notices)").fetchall():
            if index[2]:
                unique_columns.append(
                    tuple(
                        item[2]
                        for item in conn.execute(
                            f"pragma index_info('{index[1]}')"
                        )
                    )
                )
        assert ("tenant_id", "update_id", "review_id") in unique_columns
        indexes = {
            row[0]
            for row in conn.execute(
                "select name from sqlite_master where type='index' "
                "and tbl_name='law_impact_notices'"
            )
        }
        assert {
            "ix_law_impact_notices_tenant_id",
            "ix_law_impact_notices_update_id",
            "ix_law_impact_notices_review_id",
            "ix_law_impact_notices_tenant_status",
            "ix_law_impact_notices_tenant_update",
        } <= indexes
        fks = {
            (row[3], row[2], row[6])
            for row in conn.execute("pragma foreign_key_list(law_impact_notices)")
        }
        assert fks == {
            ("update_id", "law_corpus_updates", "CASCADE"),
            ("review_id", "reviews", "CASCADE"),
        }

        # 默认值与唯一约束真实生效
        insert_sql = (
            "insert into law_impact_notices "
            "(id, tenant_id, update_id, review_id) values (?, ?, ?, ?)"
        )
        row = ("ln-1", "tenant-1", "update-1", "review-1")
        conn.execute(insert_sql, row)
        conn.commit()
        legacy = conn.execute(
            "select finding_ids, task_ids, rule_summaries, assignee_emails, status, "
            "note, acted_by, acted_at, remind_at from law_impact_notices "
            "where id='ln-1'"
        ).fetchone()
        assert legacy == ("[]", "[]", "[]", "[]", "open", "", "", None, None)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(insert_sql, ("ln-2", *row[1:]))
        conn.rollback()

    downgraded = _alembic(root, url, "downgrade", "0096_revision_confirmations")
    assert downgraded.returncode == 0, downgraded.stderr + downgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0096_revision_confirmations",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master where name='law_impact_notices'"
            ).fetchone()
            is None
        )
        assert (
            conn.execute(
                "select name from sqlite_master where type='index' "
                "and name like 'ix_law_impact_notices%'"
            ).fetchall()
            == []
        )
        assert (
            conn.execute(
                "select name from sqlite_master where name='knowledge_qa_records'"
            ).fetchone()
            is None
        )
        # 0096 的结构保持不变（未误删确认列）
        revision_columns = {
            row[1] for row in conn.execute("pragma table_info(revision_checks)")
        }
        assert {
            "confirmed_decision",
            "confirmed_note",
            "confirmed_by",
            "confirmed_at",
        } <= revision_columns

    reupgraded = _alembic(root, url, "upgrade", "head")
    assert reupgraded.returncode == 0, reupgraded.stderr + reupgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0102_revision_check_amendments",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master where name='law_impact_notices'"
            ).fetchone()
            is not None
        )
        assert conn.execute("select count(*) from law_impact_notices").fetchone() == (0,)
        assert (
            conn.execute(
                "select name from sqlite_master where name='knowledge_qa_records'"
            ).fetchone()
            is not None
        )
        assert conn.execute(
            "select count(*) from knowledge_qa_records"
        ).fetchone() == (0,)


def test_migration_0097_renders_postgres_ddl_offline():
    """离线生成 PostgreSQL DDL：验证 JSON、唯一约束、索引与 CASCADE 兼容。"""
    root = Path(__file__).resolve().parents[1]
    postgres_url = "postgresql+asyncpg://idca:idca@127.0.0.1:5432/idca"
    upgraded = _alembic(
        root,
        postgres_url,
        "upgrade",
        "0096_revision_confirmations:0097_law_impact_notices",
        "--sql",
    )
    if upgraded.returncode != 0 and "asyncpg" in (upgraded.stderr or ""):
        pytest.skip("未安装 asyncpg，跳过离线 PostgreSQL DDL 渲染")
    assert upgraded.returncode == 0, upgraded.stderr + upgraded.stdout
    ddl = upgraded.stdout
    assert "CREATE TABLE law_impact_notices" in ddl
    assert (
        "CONSTRAINT uq_law_impact_notices_update_review UNIQUE "
        "(tenant_id, update_id, review_id)" in ddl
    )
    assert ddl.count("ON DELETE CASCADE") == 2
    assert "created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in ddl
    assert "updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in ddl
    assert "status VARCHAR(20) DEFAULT 'open' NOT NULL" in ddl
    for name in (
        "ix_law_impact_notices_tenant_id",
        "ix_law_impact_notices_update_id",
        "ix_law_impact_notices_review_id",
        "ix_law_impact_notices_tenant_status",
        "ix_law_impact_notices_tenant_update",
    ):
        assert f"CREATE INDEX {name}" in ddl, name

    downgraded = _alembic(
        root,
        postgres_url,
        "downgrade",
        "0097_law_impact_notices:0096_revision_confirmations",
        "--sql",
    )
    assert downgraded.returncode == 0, downgraded.stderr + downgraded.stdout
    assert "DROP TABLE law_impact_notices" in downgraded.stdout
    for name in (
        "ix_law_impact_notices_tenant_update",
        "ix_law_impact_notices_tenant_status",
        "ix_law_impact_notices_review_id",
        "ix_law_impact_notices_update_id",
        "ix_law_impact_notices_tenant_id",
    ):
        assert f"DROP INDEX {name}" in downgraded.stdout, name
