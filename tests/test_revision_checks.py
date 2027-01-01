"""修订稿复查（P1-A 第一/二阶段）：关联校验、状态派生、逐项比较、只读性、
人工确认（一次性、权限、审计、UTC）、权限组合 / 租户隔离与迁移 0096 链路。

覆盖 task-11 的 7 组场景与 task-13 的人工确认；比较是只读派生，人工确认只写
复查行自身的确认字段，不自动结案、不改写整改任务、原 findings / 决策或审查状态。
"""

import json
import os
import sqlite3
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import TENANT_A, TENANT_B, auth_header
from sqlalchemy import func, select

from idca.domains.reviews.revision_checks import (
    AMEND_FAILED_MESSAGE,
    AMEND_PENDING_MESSAGE,
    AMEND_REASON_MAX,
    AMEND_UNCONFIRMED_MESSAGE,
    CONFIRM_ALREADY_MESSAGE,
    CONFIRM_FAILED_MESSAGE,
    CONFIRM_PENDING_MESSAGE,
    DECISION_INSUFFICIENT,
    DECISION_LABELS,
    DECISION_RESOLVED,
    DECISION_STILL_OPEN,
    DISCLAIMER,
    FAILED_MESSAGE,
    LABEL_POSSIBLY_RESOLVED,
    LABEL_RULE_UNAVAILABLE,
    LABEL_STILL_PRESENT,
    PENDING_MESSAGE,
    RevisionCheckService,
    build_comparison,
    derive_status,
)
from idca.platform.audit import list_audit_logs
from idca.platform.models import (
    Evidence,
    Finding,
    FindingDecision,
    RemediationEvent,
    RemediationTask,
    Review,
    RevisionCheck,
)

# 当前内置规则集中确实存在的规则（load_rules 加载）
RULE_17 = "CN-PIPL-17-001"  # high
RULE_23 = "CN-PIPL-23-001"  # high
RULE_17_2 = "CN-PIPL-17-002"  # medium
RULE_44 = "CN-PIPL-44-001"  # high
RULE_45 = "CN-PIPL-45-001"  # low
UNKNOWN_RULE = "CN-LEGACY-99-001"  # 不在当前内置规则集

TASK_CHECKS = "/api/v1/remediation/tasks/{task_id}/revision-checks"
CHECK_DETAIL = "/api/v1/remediation/revision-checks/{check_id}"
CHECK_CONFIRM = "/api/v1/remediation/revision-checks/{check_id}/confirm"
CHECK_AMEND = "/api/v1/remediation/revision-checks/{check_id}/amend"


def _uuid(prefix: str = "doc") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


async def _add_finding(session, review: Review, item: dict) -> Finding:
    finding = Finding(
        tenant_id=review.tenant_id,
        review_id=review.id,
        rule_id=item.get("rule_id", RULE_17),
        rule_name=item.get("rule_name", "未告知处理目的"),
        category=item.get("category", "告知与同意"),
        severity=item.get("severity", "high"),
        law=item.get("law", "中华人民共和国个人信息保护法"),
        article=item.get("article", "第十七条"),
        law_code=item.get("law_code", "PIPL"),
        source=item.get("source", "rule"),
        confidence=item.get("confidence", 0.99),
        suggestion=item.get("suggestion", "补充告知"),
        conflict=False,
        semantic_reason="",
        status=item.get("status", "pending"),
        decision_note=item.get("decision_note", ""),
        decided_by=item.get("decided_by", ""),
        decided_at=item.get("decided_at"),
        segment_index=item.get("segment_index"),
        char_start=0,
        char_end=0,
    )
    session.add(finding)
    await session.flush()
    quotes = item.get("quotes")
    if quotes is None:
        quotes = [item["quote"]] if "quote" in item else []
    for quote in quotes:
        session.add(
            Evidence(
                tenant_id=review.tenant_id,
                finding_id=finding.id,
                quote=quote,
                char_start=0,
                char_end=len(quote),
            )
        )
    await session.flush()
    return finding


async def _seed_review(
    session,
    findings: list[dict] | None = None,
    *,
    tenant_id: str = TENANT_A,
    status: str = "completed",
    version: str = "2026.12.24",
    filename: str = "隐私政策.txt",
    review: Review | None = None,
) -> tuple[Review, list[Finding]]:
    """直接落一条审查与若干风险项（及证据），避免依赖规则命中结果。"""
    if review is None:
        review = Review(
            tenant_id=tenant_id,
            document_id=_uuid("doc"),
            document_filename=filename,
            status=status,
            rule_set_version=version,
            findings_count=len(findings or []),
        )
        session.add(review)
        await session.flush()
    created: list[Finding] = []
    for item in findings or []:
        created.append(await _add_finding(session, review, item))
    await session.commit()
    return review, created


async def _seed_task(
    session,
    *,
    tenant_id: str = TENANT_A,
    source: str = "review",
    source_id: str = "",
    finding_id: str = "",
    status: str = "open",
    verification_note: str = "",
    verified_by: str = "",
    verified_at: datetime | None = None,
) -> RemediationTask:
    task = RemediationTask(
        tenant_id=tenant_id,
        title="整改进度复查任务",
        source=source,
        source_id=source_id,
        finding_id=finding_id,
        severity="high",
        owner_email="owner@idca.local",
        status=status,
        verification_note=verification_note,
        verified_by=verified_by,
        verified_at=verified_at,
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    return task


async def _create_check(client, token: str, task_id: str, new_review_id: str):
    return await client.post(
        TASK_CHECKS.format(task_id=task_id),
        json={"new_review_id": new_review_id},
        headers=auth_header(token),
    )


async def _confirm(
    client,
    token: str,
    check_id: str,
    decision: str = DECISION_RESOLVED,
    note: str = "已核对修订稿，同意确认。",
):
    return await client.post(
        CHECK_CONFIRM.format(check_id=check_id),
        json={"decision": decision, "note": note},
        headers=auth_header(token),
    )


async def _amend(
    client,
    token: str,
    check_id: str,
    decision: str = DECISION_RESOLVED,
    note: str = "更正后的确认意见。",
    reason: str = "补充材料后更正结论。",
):
    return await client.post(
        CHECK_AMEND.format(check_id=check_id),
        json={"decision": decision, "note": note, "reason": reason},
        headers=auth_header(token),
    )


async def _preset_user_token(
    client, session, *, email: str, password: str, role_codes: tuple[str, ...]
) -> str:
    """按内置角色预设新建/复用测试用户并登录，返回 access token。"""
    from idca.domains.auth.service import AuthService

    try:
        await AuthService(session).create_user(
            tenant_id=TENANT_A,
            email=email,
            password=password,
            display_name=email.split("@")[0],
            role_codes=role_codes,
        )
    except ValueError:
        await session.rollback()
    login = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert login.status_code == 200, login.text
    return login.json()["data"]["access_token"]


async def _custom_role_token(
    client,
    session,
    *,
    code: str,
    permissions: list[str],
    email: str,
    password: str = "Custom#12345",
) -> str:
    """落一个只带指定权限的自建角色用户，用于验证权限是「同时具备」。"""
    from idca.platform.models import Role, User, UserRole
    from idca.platform.security import hash_password

    role = await session.scalar(
        select(Role).where(Role.tenant_id == TENANT_A, Role.code == code)
    )
    if role is None:
        role = Role(
            tenant_id=TENANT_A, code=code, name=code, permissions=permissions
        )
        session.add(role)
        await session.flush()
    user = await session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(
            tenant_id=TENANT_A,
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


# ---------------------------------------------------------------------------
# 1) 任务 / 审查校验与重复创建幂等
# ---------------------------------------------------------------------------


async def test_create_validates_task_and_reviews(client, tokens, session):
    token = tokens["reviewer"]
    original, _ = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "旧稿证据", "status": "accepted"}]
    )
    new_review, _ = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "新稿证据"}]
    )
    task = await _seed_task(session, source_id=original.id)

    # 非 review 来源任务
    manual = await _seed_task(session, source="manual", source_id="")
    response = await _create_check(client, token, manual.id, new_review.id)
    assert response.status_code == 400
    assert "来源为审查" in response.json()["message"]

    # source=review 但 source_id 为空
    no_source = await _seed_task(session, source="review", source_id="")
    response = await _create_check(client, token, no_source.id, new_review.id)
    assert response.status_code == 400

    # 原审查不存在（悬空 source_id）
    dangling = await _seed_task(session, source_id="review-missing")
    response = await _create_check(client, token, dangling.id, new_review.id)
    assert response.status_code == 404
    assert "原审查不存在" in response.json()["message"]

    # 原审查未完成
    running_original, _ = await _seed_review(session, [], status="running")
    unfinished = await _seed_task(session, source_id=running_original.id)
    response = await _create_check(client, token, unfinished.id, new_review.id)
    assert response.status_code == 400
    assert "原审查尚未完成" in response.json()["message"]

    # 新审查与原审查相同
    response = await _create_check(client, token, task.id, original.id)
    assert response.status_code == 400
    assert "不能与原审查相同" in response.json()["message"]

    # 新审查不存在
    response = await _create_check(client, token, task.id, "review-missing")
    assert response.status_code == 404
    assert "修订稿审查不存在" in response.json()["message"]

    # 跨租户新审查：按不存在处理，不暴露该审查 id / 信息
    other_new, _ = await _seed_review(session, [], tenant_id=TENANT_B)
    response = await _create_check(client, token, task.id, other_new.id)
    assert response.status_code == 404
    assert other_new.id not in response.text
    assert "修订稿审查不存在" in response.json()["message"]

    # 跨租户任务：404
    other_task = await _seed_task(
        session, tenant_id=TENANT_B, source_id=other_new.id
    )
    response = await _create_check(client, token, other_task.id, new_review.id)
    assert response.status_code == 404

    # 任务不存在
    response = await _create_check(client, token, "task-missing", new_review.id)
    assert response.status_code == 404

    # 未认证：401（登录会写 Cookie，这里显式带无效 Bearer 覆盖 Cookie）
    response = await client.post(
        TASK_CHECKS.format(task_id=task.id),
        json={"new_review_id": new_review.id},
        headers=auth_header("not-a-valid-token"),
    )
    assert response.status_code == 401

    # 缺少 new_review_id：422
    response = await client.post(
        TASK_CHECKS.format(task_id=task.id),
        json={},
        headers=auth_header(token),
    )
    assert response.status_code == 422

    # 有效创建：201 + 契约字段
    first = await _create_check(client, token, task.id, new_review.id)
    assert first.status_code == 201, first.text
    data = first.json()["data"]
    assert set(data) == {
        "id",
        "task_id",
        "task_finding_id",
        "original_review",
        "new_review",
        "created_by",
        "created_at",
        "status",
        "message",
        "comparison",
        "confirmation",
        "amendments",
        "dispositions",
        "disposition_summary",
    }
    assert data["task_id"] == task.id
    assert data["task_finding_id"] == ""
    assert data["original_review"] == {
        "id": original.id,
        "document_filename": "隐私政策.txt",
        "status": "completed",
        "rule_set_version": "2026.12.24",
    }
    assert data["new_review"] == {
        "id": new_review.id,
        "document_filename": "隐私政策.txt",
        "status": "completed",
        "rule_set_version": "2026.12.24",
    }
    assert data["created_by"] == "reviewer@idca.local"
    assert data["status"] == "ready"
    assert data["comparison"] is not None
    assert data["confirmation"] is None

    # 重复同一 task+new_review：幂等返回已有 check，不产生重复行
    second = await _create_check(client, token, task.id, new_review.id)
    assert second.status_code == 201, second.text
    assert second.json()["data"]["id"] == data["id"]
    count = await session.scalar(
        select(func.count())
        .select_from(RevisionCheck)
        .where(RevisionCheck.task_id == task.id)
    )
    assert count == 1

    # 审计：只记关联 id，且重复提交不重复记；无正文
    rows, _ = await list_audit_logs(
        session, TENANT_A, event="revision_check_created", limit=200
    )
    matched = [row for row in rows if (row.detail or {}).get("task_id") == task.id]
    assert len(matched) == 1
    detail = matched[0].detail
    assert detail["revision_check_id"] == data["id"]
    assert detail["task_id"] == task.id
    assert detail["original_review_id"] == original.id
    assert detail["new_review_id"] == new_review.id
    assert set(detail) <= {
        "task_id",
        "original_review_id",
        "new_review_id",
        "revision_check_id",
        "trace_id",
    }
    assert "document_filename" not in detail
    assert "evidence_quote" not in detail
    assert "comparison" not in detail


# ---------------------------------------------------------------------------
# 2) pending → ready 与 new_review_failed
# ---------------------------------------------------------------------------


async def test_status_pending_then_ready_then_failed(client, tokens, session):
    token = tokens["reviewer"]
    original, _ = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "旧稿证据", "status": "accepted"}]
    )
    # 修订稿审查还在运行：创建复查只登记关联，状态由新审查实时状态派生
    new_review, _ = await _seed_review(
        session, [], status="running", filename="隐私政策-修订稿.txt"
    )
    task = await _seed_task(
        session, source_id=original.id, status="pending_review"
    )

    created = await _create_check(client, token, task.id, new_review.id)
    assert created.status_code == 201, created.text
    data = created.json()["data"]
    check_id = data["id"]
    assert data["status"] == "pending"
    assert data["comparison"] is None
    assert data["message"] == PENDING_MESSAGE
    assert "等待" in data["message"]
    assert data["new_review"]["status"] == "running"

    detail_url = CHECK_DETAIL.format(check_id=check_id)
    list_url = TASK_CHECKS.format(task_id=task.id)
    pending_detail = await client.get(detail_url, headers=auth_header(token))
    assert pending_detail.status_code == 200
    # 创建响应与随后详情完全一致（含 created_at 的 UTC 标记）
    assert pending_detail.json()["data"] == data
    assert pending_detail.json()["data"]["status"] == "pending"
    assert pending_detail.json()["data"]["comparison"] is None
    pending_list = await client.get(list_url, headers=auth_header(token))
    assert pending_list.status_code == 200
    assert pending_list.json()["data"]["items"][0]["status"] == "pending"

    # 新审查完成并产出与旧问题同规则的风险项 → ready，出现比较结果
    new_finding = await _add_finding(
        session,
        new_review,
        {
            "rule_id": RULE_17,
            "quote": "新稿再次出现的证据",
            "segment_index": 3,
        },
    )
    new_review.status = "completed"
    new_review.findings_count = 1
    await session.commit()

    ready = await client.get(detail_url, headers=auth_header(token))
    assert ready.status_code == 200, ready.text
    ready_data = ready.json()["data"]
    assert ready_data["status"] == "ready"
    assert ready_data["new_review"]["status"] == "completed"
    assert ready_data["comparison"] is not None
    assert ready_data["comparison"]["summary"] == {
        "original_total": 1,
        "still_present": 1,
        "possibly_resolved": 0,
        "rule_unavailable": 0,
        "new_total": 0,
    }
    assert ready_data["comparison"]["old_findings"][0]["matched"]["finding_id"] == (
        new_finding.id
    )
    ready_list = await client.get(list_url, headers=auth_header(token))
    assert ready_list.json()["data"]["items"][0]["status"] == "ready"
    assert ready_list.json()["data"]["items"][0]["comparison"] is not None

    # 新审查失败 → new_review_failed，不输出比较；new_review.status 原样返回
    new_review.status = "failed"
    new_review.error = "模型调用超时"
    await session.commit()

    failed = await client.get(detail_url, headers=auth_header(token))
    assert failed.status_code == 200, failed.text
    failed_data = failed.json()["data"]
    assert failed_data["status"] == "new_review_failed"
    assert failed_data["message"] == FAILED_MESSAGE
    assert failed_data["message"] == "修订稿审查失败，材料不足，无法比较"
    assert failed_data["comparison"] is None
    assert failed_data["new_review"]["status"] == "failed"
    failed_list = await client.get(list_url, headers=auth_header(token))
    assert failed_list.json()["data"]["items"][0]["status"] == "new_review_failed"
    assert failed_list.json()["data"]["items"][0]["comparison"] is None

    # 回到排队 / 运行中 → 仍是 pending（等待完成）
    new_review.status = "pending"
    await session.commit()
    queued = await client.get(detail_url, headers=auth_header(token))
    assert queued.json()["data"]["status"] == "pending"
    assert queued.json()["data"]["new_review"]["status"] == "pending"
    assert queued.json()["data"]["comparison"] is None


# ---------------------------------------------------------------------------
# 3) 比较规则
# ---------------------------------------------------------------------------


async def test_comparison_still_present_possibly_resolved_and_disclaimer(
    client, tokens, session
):
    token = tokens["reviewer"]
    original, [old_present, old_resolved] = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_17,
                "rule_name": "未告知处理目的",
                "category": "告知与同意",
                "severity": "high",
                "law": "中华人民共和国个人信息保护法",
                "article": "第十七条",
                "law_code": "PIPL",
                "status": "accepted",
                "decision_note": "确认需整改",
                "segment_index": 2,
                "quotes": ["我们会收集您的姓名与手机号。", "第二段旧证据不应返回"],
            },
            {
                "rule_id": RULE_23,
                "rule_name": "向第三方提供未告知",
                "category": "共享与委托",
                "severity": "high",
                "law": "中华人民共和国个人信息保护法",
                "article": "第二十三条",
                "law_code": "PIPL",
                "status": "rejected",
                "decision_note": "误报",
                "segment_index": None,
                "quotes": ["我们会与第三方共享您的信息。"],
            },
        ],
    )
    new_review, [new_present] = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_17,
                "rule_name": "未告知处理目的",
                "category": "告知与同意",
                "severity": "high",
                "law": "中华人民共和国个人信息保护法",
                "article": "第十七条",
                "law_code": "PIPL",
                "status": "pending",
                "decision_note": "",
                "segment_index": 4,
                "quotes": [
                    "我们会收集您的姓名与手机号，用于服务改进。",
                    "第二段新证据不应返回",
                ],
            }
        ],
        filename="隐私政策-修订稿.txt",
    )
    task = await _seed_task(
        session, source_id=original.id, finding_id=old_present.id
    )

    response = await _create_check(client, token, task.id, new_review.id)
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["status"] == "ready"
    assert data["task_finding_id"] == old_present.id
    assert data["original_review"] == {
        "id": original.id,
        "document_filename": "隐私政策.txt",
        "status": "completed",
        "rule_set_version": "2026.12.24",
    }
    assert data["new_review"] == {
        "id": new_review.id,
        "document_filename": "隐私政策-修订稿.txt",
        "status": "completed",
        "rule_set_version": "2026.12.24",
    }
    comparison = data["comparison"]
    assert set(comparison) == {
        "rule_set_changed",
        "rule_set_warning",
        "summary",
        "old_findings",
        "new_findings",
        "disclaimer",
    }
    assert comparison["rule_set_changed"] is False
    assert comparison["rule_set_warning"] == ""
    assert comparison["disclaimer"] == DISCLAIMER
    assert "不能自动结案" in comparison["disclaimer"]
    assert "人工确认" in comparison["disclaimer"]
    assert "线索" in comparison["disclaimer"]
    assert comparison["summary"] == {
        "original_total": 2,
        "still_present": 1,
        "possibly_resolved": 1,
        "rule_unavailable": 0,
        "new_total": 0,
    }
    assert comparison["new_findings"] == []
    assert [item["original"]["finding_id"] for item in comparison["old_findings"]] == [
        old_present.id,
        old_resolved.id,
    ]

    kept = comparison["old_findings"][0]
    assert set(kept) == {"original", "outcome", "outcome_label", "note", "matched"}
    assert kept["outcome"] == "still_present"
    assert kept["outcome_label"] == LABEL_STILL_PRESENT == "仍需处理（新稿再次命中）"
    assert "仍需处理" in kept["note"]
    assert kept["original"] == {
        "finding_id": old_present.id,
        "rule_id": RULE_17,
        "rule_name": "未告知处理目的",
        "category": "告知与同意",
        "severity": "high",
        "law": "中华人民共和国个人信息保护法",
        "article": "第十七条",
        "law_code": "PIPL",
        "status": "accepted",
        "decision_note": "确认需整改",
        # 首条 Evidence.quote；第二段证据不进入响应
        "evidence_quote": "我们会收集您的姓名与手机号。",
        "segment_index": 2,
        "is_task_finding": True,
    }
    assert kept["matched"] == {
        "finding_id": new_present.id,
        "rule_id": RULE_17,
        "rule_name": "未告知处理目的",
        "category": "告知与同意",
        "severity": "high",
        "law": "中华人民共和国个人信息保护法",
        "article": "第十七条",
        "evidence_quote": "我们会收集您的姓名与手机号，用于服务改进。",
        "segment_index": 4,
    }
    assert "第二段新证据不应返回" not in response.text
    assert "第二段旧证据不应返回" not in response.text

    resolved = comparison["old_findings"][1]
    assert resolved["outcome"] == "possibly_resolved"
    assert resolved["outcome_label"] == LABEL_POSSIBLY_RESOLVED == (
        "未再次命中（可能已解决或材料不足，需人工确认）"
    )
    # note 必须说明未命中不能自动结案 / 材料可能不足
    assert "不能自动结案" in resolved["note"]
    assert "材料不足" in resolved["note"]
    assert "人工确认" in resolved["note"]
    assert resolved["matched"] is None
    assert resolved["original"]["finding_id"] == old_resolved.id
    assert resolved["original"]["status"] == "rejected"
    assert resolved["original"]["decision_note"] == "误报"
    assert resolved["original"]["is_task_finding"] is False
    assert resolved["original"]["evidence_quote"] == "我们会与第三方共享您的信息。"
    assert resolved["original"]["segment_index"] is None


async def test_comparison_pairs_duplicate_rules_one_to_one(client, tokens, session):
    token = tokens["reviewer"]

    # 旧 2 条同规则 / 新 1 条：一对一消耗，只算 1 条 still_present
    original, [old_high, old_medium] = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_17,
                "severity": "high",
                "quote": "旧证据一",
                "status": "accepted",
            },
            {
                "rule_id": RULE_17,
                "severity": "medium",
                "quote": "旧证据二",
                "status": "pending",
            },
        ],
    )
    new_review, [new_single] = await _seed_review(
        session, [{"rule_id": RULE_17, "severity": "high", "quote": "旧证据一"}]
    )
    task = await _seed_task(
        session, source_id=original.id, finding_id=old_high.id
    )
    response = await _create_check(client, token, task.id, new_review.id)
    assert response.status_code == 201, response.text
    comparison = response.json()["data"]["comparison"]
    assert [item["original"]["finding_id"] for item in comparison["old_findings"]] == [
        old_high.id,
        old_medium.id,
    ]
    assert [item["outcome"] for item in comparison["old_findings"]] == [
        "still_present",
        "possibly_resolved",
    ]
    assert comparison["old_findings"][0]["matched"]["finding_id"] == new_single.id
    assert comparison["old_findings"][1]["matched"] is None
    assert comparison["summary"] == {
        "original_total": 2,
        "still_present": 1,
        "possibly_resolved": 1,
        "rule_unavailable": 0,
        "new_total": 0,
    }
    assert comparison["new_findings"] == []

    # 旧 1 条同规则 / 新 2 条：只匹配 1 条，另一条单列在 new_findings
    original2, [old_single] = await _seed_review(
        session,
        [{"rule_id": RULE_23, "severity": "high", "quote": "共享条款证据"}],
    )
    new2, [new_other, new_exact] = await _seed_review(
        session,
        [
            # 新审查顺序按 severity、rule_id：high 在前；无关证据故意排前
            {"rule_id": RULE_23, "severity": "high", "quote": "另一处无关条款"},
            {"rule_id": RULE_23, "severity": "medium", "quote": "共享条款证据"},
        ],
    )
    task2 = await _seed_task(
        session, source_id=original2.id, finding_id=old_single.id
    )
    response2 = await _create_check(client, token, task2.id, new2.id)
    assert response2.status_code == 201, response2.text
    comparison2 = response2.json()["data"]["comparison"]
    assert comparison2["summary"] == {
        "original_total": 1,
        "still_present": 1,
        "possibly_resolved": 0,
        "rule_unavailable": 0,
        "new_total": 1,
    }
    assert comparison2["old_findings"][0]["outcome"] == "still_present"
    # 同规则多候选时证据完全一致者优先配对
    assert comparison2["old_findings"][0]["matched"]["finding_id"] == new_exact.id
    assert comparison2["old_findings"][0]["matched"]["evidence_quote"] == "共享条款证据"
    # 未被匹配的新 findings 保持新审查顺序
    assert [item["finding_id"] for item in comparison2["new_findings"]] == [
        new_other.id
    ]
    assert comparison2["new_findings"][0]["evidence_quote"] == "另一处无关条款"


async def test_comparison_new_rules_rule_unavailable_and_version_warning(
    client, tokens, session
):
    token = tokens["reviewer"]
    original, [old_known, old_legacy] = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_17,
                "severity": "high",
                "quote": "旧证据",
                "status": "accepted",
            },
            {
                "rule_id": UNKNOWN_RULE,
                "severity": "medium",
                "quote": "旧规则证据",
                "status": "pending",
            },
        ],
        version="2026.12.24",
    )
    new_review, [new_known, new_extra_rule, new_legacy] = await _seed_review(
        session,
        [
            {"rule_id": RULE_17, "severity": "high", "quote": "旧证据"},
            {"rule_id": RULE_44, "severity": "high", "quote": "新规则证据"},
            {
                "rule_id": UNKNOWN_RULE,
                "severity": "medium",
                "quote": "旧规则在新稿又命中",
            },
        ],
        version="2027.01.01",
        filename="隐私政策-修订稿.txt",
    )
    task = await _seed_task(
        session, source_id=original.id, finding_id=old_known.id
    )

    response = await _create_check(client, token, task.id, new_review.id)
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    comparison = data["comparison"]
    assert data["original_review"]["rule_set_version"] == "2026.12.24"
    assert data["new_review"]["rule_set_version"] == "2027.01.01"
    assert comparison["rule_set_changed"] is True
    assert comparison["rule_set_warning"] == (
        "两次审查的规则集版本不同：2026.12.24 → 2027.01.01，"
        "旧问题变化可能来自规则变化或文档修改，需人工判断。"
    )

    # 旧问题保持审查详情顺序：high(17-001) 在 medium(legacy) 前
    assert [item["original"]["rule_id"] for item in comparison["old_findings"]] == [
        RULE_17,
        UNKNOWN_RULE,
    ]
    kept, unavailable = comparison["old_findings"]
    assert kept["outcome"] == "still_present"
    assert kept["matched"]["finding_id"] == new_known.id
    assert unavailable["outcome"] == "rule_unavailable"
    assert unavailable["outcome_label"] == LABEL_RULE_UNAVAILABLE
    assert unavailable["outcome_label"] == "旧规则不可用（无法确认）"
    assert unavailable["matched"] is None
    assert "无法确认" in unavailable["note"]
    assert unavailable["original"]["finding_id"] == old_legacy.id

    # 未被匹配的新 finding：新规则 + 旧规则（不可用规则）的新增命中，按新审查顺序
    assert [item["finding_id"] for item in comparison["new_findings"]] == [
        new_extra_rule.id,
        new_legacy.id,
    ]
    assert comparison["new_findings"][0]["rule_id"] == RULE_44
    assert comparison["new_findings"][0]["evidence_quote"] == "新规则证据"
    assert comparison["new_findings"][1]["rule_id"] == UNKNOWN_RULE
    assert comparison["summary"] == {
        "original_total": 2,
        "still_present": 1,
        "possibly_resolved": 0,
        "rule_unavailable": 1,
        "new_total": 2,
    }


async def test_comparison_preserves_review_detail_order(client, tokens, session):
    token = tokens["reviewer"]
    original, findings = await _seed_review(
        session,
        [
            {"rule_id": RULE_17_2, "severity": "medium"},
            {"rule_id": RULE_45, "severity": "low"},
            {"rule_id": RULE_23, "severity": "high"},
            {"rule_id": RULE_17, "severity": "high"},
        ],
    )
    new_review, _ = await _seed_review(session, [], filename="修订稿.txt")
    task = await _seed_task(session, source_id=original.id)

    # 审查详情自身的 findings 顺序（severity、rule_id）
    review_detail = await client.get(
        f"/api/v1/reviews/{original.id}", headers=auth_header(token)
    )
    assert review_detail.status_code == 200, review_detail.text
    api_order = [
        item["id"] for item in review_detail.json()["data"]["findings"]
    ]
    assert len(api_order) == 4

    response = await _create_check(client, token, task.id, new_review.id)
    assert response.status_code == 201, response.text
    comparison = response.json()["data"]["comparison"]
    assert [item["original"]["finding_id"] for item in comparison["old_findings"]] == (
        api_order
    )
    assert [item["original"]["rule_id"] for item in comparison["old_findings"]] == [
        RULE_17,
        RULE_23,
        RULE_17_2,
        RULE_45,
    ]
    assert all(
        item["outcome"] == "possibly_resolved"
        for item in comparison["old_findings"]
    )
    assert comparison["summary"] == {
        "original_total": 4,
        "still_present": 0,
        "possibly_resolved": 4,
        "rule_unavailable": 0,
        "new_total": 0,
    }
    # 无证据的风险项：evidence_quote 为空串、segment_index 保持空
    assert all(
        item["original"]["evidence_quote"] == ""
        for item in comparison["old_findings"]
    )
    assert all(
        item["original"]["segment_index"] is None
        and item["original"]["law_code"] == "PIPL"
        and isinstance(item["original"]["is_task_finding"], bool)
        for item in comparison["old_findings"]
    )
    assert findings  # 确保旧问题均已落库


# ---------------------------------------------------------------------------
# 4) 创建 / 查询不改变整改任务状态、验证字段与原 finding 决策
# ---------------------------------------------------------------------------


async def test_create_and_read_do_not_mutate_task_findings_or_decisions(
    client, tokens, session
):
    token = tokens["reviewer"]
    original, [old_finding] = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_17,
                "status": "accepted",
                "decision_note": "已确认需整改",
                "decided_by": "reviewer-id",
                "decided_at": datetime(2026, 12, 10, 8, 0, tzinfo=UTC),
                "segment_index": 1,
                "quote": "旧证据",
            }
        ],
    )
    new_review, _ = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "旧证据"}]
    )
    session.add(
        FindingDecision(
            tenant_id=TENANT_A,
            review_id=original.id,
            finding_id=old_finding.id,
            rule_id=old_finding.rule_id,
            rule_name=old_finding.rule_name,
            decision="accepted",
            note="已确认需整改",
            actor_id="reviewer-id",
            actor_email="reviewer@idca.local",
        )
    )
    await session.commit()
    verified_at = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
    task = await _seed_task(
        session,
        source_id=original.id,
        finding_id=old_finding.id,
        status="verified",
        verification_note="复验通过：材料已补充",
        verified_by="reviewer@idca.local",
        verified_at=verified_at,
    )
    # rollback 会过期 ORM 实例，先取出后续要用的 id
    task_id = task.id
    new_review_id = new_review.id
    original_review_id = original.id

    async def state() -> tuple:
        await session.refresh(task)
        await session.refresh(old_finding)
        decision_count = await session.scalar(
            select(func.count())
            .select_from(FindingDecision)
            .where(FindingDecision.review_id == original_review_id)
        )
        event_count = await session.scalar(
            select(func.count())
            .select_from(RemediationEvent)
            .where(RemediationEvent.task_id == task_id)
        )
        finding_count = await session.scalar(
            select(func.count())
            .select_from(Finding)
            .where(Finding.review_id.in_([original_review_id, new_review_id]))
        )
        values = (
            task.status,
            task.verification_note,
            task.verified_by,
            task.verified_at,
            task.updated_at,
            old_finding.status,
            old_finding.decision_note,
            old_finding.decided_by,
            old_finding.decided_at,
            decision_count,
            event_count,
            finding_count,
        )
        # 结束读事务，避免 SQLite 读锁影响后续 API 写入
        await session.rollback()
        return values

    before = await state()
    assert before[0] == "verified"

    created = await _create_check(client, token, task_id, new_review_id)
    assert created.status_code == 201, created.text
    check_id = created.json()["data"]["id"]
    detail = await client.get(
        CHECK_DETAIL.format(check_id=check_id), headers=auth_header(token)
    )
    assert detail.status_code == 200
    assert detail.json()["data"]["status"] == "ready"
    listing = await client.get(
        TASK_CHECKS.format(task_id=task_id), headers=auth_header(token)
    )
    assert listing.status_code == 200
    assert listing.json()["data"]["total"] == 1

    after = await state()
    assert after == before
    # 任务仍为已复验，验证字段与原 finding 复核结论原样保留；无新决策/事件/风险项
    assert after[0] == "verified"
    assert after[1] == "复验通过：材料已补充"
    assert after[2] == "reviewer@idca.local"
    assert after[5] == "accepted"
    assert after[6] == "已确认需整改"
    assert after[9] == 1  # FindingDecision 数不变
    assert after[10] == 0  # 不新增整改流转事件
    assert after[11] == 2  # 两份审查的 findings 总数不变


# ---------------------------------------------------------------------------
# 列表排序、limit 边界与详情
# ---------------------------------------------------------------------------


async def test_list_newest_first_limit_and_tenant_isolation(
    client, tokens, session
):
    token = tokens["reviewer"]
    original, _ = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "旧证据"}]
    )
    new1, _ = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "旧证据"}], filename="修订稿一.txt"
    )
    new2, _ = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "旧证据"}], filename="修订稿二.txt"
    )
    task = await _seed_task(session, source_id=original.id)

    first = await _create_check(client, token, task.id, new1.id)
    second = await _create_check(client, token, task.id, new2.id)
    assert first.status_code == 201 and second.status_code == 201
    first_id = first.json()["data"]["id"]
    second_id = second.json()["data"]["id"]
    assert first_id != second_id

    list_url = TASK_CHECKS.format(task_id=task.id)
    page = await client.get(list_url, headers=auth_header(token))
    assert page.status_code == 200, page.text
    data = page.json()["data"]
    assert set(data) == {"items", "total"}
    assert data["total"] == 2
    assert [item["id"] for item in data["items"]] == [second_id, first_id]
    assert data["items"][0]["new_review"]["document_filename"] == "修订稿二.txt"

    limited = await client.get(
        f"{list_url}?limit=1", headers=auth_header(token)
    )
    assert limited.status_code == 200
    assert limited.json()["data"]["total"] == 2
    assert [item["id"] for item in limited.json()["data"]["items"]] == [second_id]

    for value in (0, 51):
        bad = await client.get(
            f"{list_url}?limit={value}", headers=auth_header(token)
        )
        assert bad.status_code == 422

    # 详情按 id 对应各自的新审查
    detail = await client.get(
        CHECK_DETAIL.format(check_id=first_id), headers=auth_header(token)
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["new_review"]["id"] == new1.id

    # 不存在的记录 / 任务 → 404
    missing_check = await client.get(
        CHECK_DETAIL.format(check_id="check-missing"), headers=auth_header(token)
    )
    assert missing_check.status_code == 404
    missing_task = await client.get(
        TASK_CHECKS.format(task_id="task-missing"), headers=auth_header(token)
    )
    assert missing_task.status_code == 404

    # 跨租户：列表 / 详情均 404，不暴露记录
    outsider = tokens["outsider"]
    other_list = await client.get(list_url, headers=auth_header(outsider))
    assert other_list.status_code == 404
    other_detail = await client.get(
        CHECK_DETAIL.format(check_id=first_id), headers=auth_header(outsider)
    )
    assert other_detail.status_code == 404
    assert first_id not in other_detail.text

    # 手工任务（非 review 来源）可查空列表（创建才要求 review 来源）
    manual = await _seed_task(session, source="manual")
    empty = await client.get(
        TASK_CHECKS.format(task_id=manual.id), headers=auth_header(token)
    )
    assert empty.status_code == 200
    assert empty.json()["data"] == {"items": [], "total": 0}


# ---------------------------------------------------------------------------
# 5) 权限组合：创建要 review:write + workflow:write，读取要 review:read + workflow:read
# ---------------------------------------------------------------------------


async def test_permissions_require_both_review_and_workflow(
    client, tokens, session
):
    reviewer = tokens["reviewer"]
    original, [old] = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "旧证据"}]
    )
    new_review, _ = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "旧证据"}]
    )
    task = await _seed_task(session, source_id=original.id, finding_id=old.id)
    created = await _create_check(client, reviewer, task.id, new_review.id)
    assert created.status_code == 201, created.text
    check_id = created.json()["data"]["id"]
    list_url = TASK_CHECKS.format(task_id=task.id)
    detail_url = CHECK_DETAIL.format(check_id=check_id)

    # 只读审计员：review:read + workflow:read 齐全但无写权限 → 可读、创建 403
    auditor = tokens["auditor"]
    assert (
        await client.get(list_url, headers=auth_header(auditor))
    ).status_code == 200
    assert (
        await client.get(detail_url, headers=auth_header(auditor))
    ).status_code == 200
    denied = await _create_check(client, auditor, task.id, new_review.id)
    assert denied.status_code == 403
    assert "review:write" in denied.json()["message"]

    # 业务提交人：有 workflow:write 但缺 review:write → 创建 403
    submitter = await _preset_user_token(
        client,
        session,
        email="revision-submitter@idca.local",
        password="Submitter#12345",
        role_codes=("submitter",),
    )
    denied = await _create_check(client, submitter, task.id, new_review.id)
    assert denied.status_code == 403
    assert "review:write" in denied.json()["message"]
    # 读权限也缺 review:read / workflow:read → 403
    assert (
        await client.get(list_url, headers=auth_header(submitter))
    ).status_code == 403
    assert (
        await client.get(detail_url, headers=auth_header(submitter))
    ).status_code == 403

    # 仅有 review:read（缺 workflow:read）的自建角色 → 读 403
    read_only = await _custom_role_token(
        client,
        session,
        code="revision_review_read",
        permissions=["review:read"],
        email="revision-read-only@idca.local",
    )
    assert (
        await client.get(list_url, headers=auth_header(read_only))
    ).status_code == 403
    assert (
        await client.get(detail_url, headers=auth_header(read_only))
    ).status_code == 403
    assert (
        await _create_check(client, read_only, task.id, new_review.id)
    ).status_code == 403

    # 仅有 review:write（缺 workflow:write）的自建角色 → 创建 403
    write_only = await _custom_role_token(
        client,
        session,
        code="revision_review_write",
        permissions=["review:write"],
        email="revision-write-only@idca.local",
    )
    assert (
        await _create_check(client, write_only, task.id, new_review.id)
    ).status_code == 403

    # 人工确认与创建同权限：必须同时具备 review:write + workflow:write
    denied_confirm = await _confirm(
        client, auditor, check_id, DECISION_RESOLVED, "同意确认"
    )
    assert denied_confirm.status_code == 403
    assert "review:write" in denied_confirm.json()["message"]
    denied_confirm = await _confirm(
        client, submitter, check_id, DECISION_RESOLVED, "同意确认"
    )
    assert denied_confirm.status_code == 403
    assert "review:write" in denied_confirm.json()["message"]
    denied_confirm = await _confirm(
        client, read_only, check_id, DECISION_RESOLVED, "同意确认"
    )
    assert denied_confirm.status_code == 403
    denied_confirm = await _confirm(
        client, write_only, check_id, DECISION_RESOLVED, "同意确认"
    )
    assert denied_confirm.status_code == 403
    assert "workflow:write" in denied_confirm.json()["message"]
    # 403 后仍未确认
    still = await client.get(detail_url, headers=auth_header(reviewer))
    assert still.json()["data"]["confirmation"] is None

    # 同时具备两个写权限的自建角色可确认（确认接口不要求读权限）
    both_write = await _custom_role_token(
        client,
        session,
        code="revision_review_workflow_write",
        permissions=["review:write", "workflow:write"],
        email="revision-both-write@idca.local",
    )
    new_second, _ = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "旧证据"}], filename="修订稿二.txt"
    )
    second = await _create_check(client, reviewer, task.id, new_second.id)
    assert second.status_code == 201, second.text
    second_id = second.json()["data"]["id"]
    allowed_second = await _confirm(
        client, both_write, second_id, DECISION_STILL_OPEN, "新稿仍需处理"
    )
    assert allowed_second.status_code == 200, allowed_second.text
    assert (
        allowed_second.json()["data"]["confirmation"]["decision_label"] == "仍需处理"
    )

    # 同时具备 review:write + workflow:write 的合规专员可创建（上面已验证 201）
    # 同时具备 review:read + workflow:read 的合规专员可读（上面已验证 200）
    assert (
        await client.get(detail_url, headers=auth_header(reviewer))
    ).status_code == 200


# ---------------------------------------------------------------------------
# 6) 人工确认：仅 ready、一次性、输入校验、审计、UTC、只读性
# ---------------------------------------------------------------------------


async def test_confirm_requires_ready_and_validates_payload(client, tokens, session):
    token = tokens["reviewer"]
    original, [old] = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "旧稿证据"}]
    )
    new_review, _ = await _seed_review(
        session, [], status="running", filename="隐私政策-修订稿.txt"
    )
    task = await _seed_task(session, source_id=original.id, finding_id=old.id)
    created = await _create_check(client, token, task.id, new_review.id)
    assert created.status_code == 201, created.text
    check_id = created.json()["data"]["id"]
    detail_url = CHECK_DETAIL.format(check_id=check_id)

    # 新审查排队/运行中（pending）：409，可读说明
    pending = await _confirm(client, token, check_id, DECISION_RESOLVED, "同意确认")
    assert pending.status_code == 409, pending.text
    assert pending.json()["code"] == 1015
    assert pending.json()["message"] == CONFIRM_PENDING_MESSAGE
    assert "不能人工确认" in pending.json()["message"]

    # 新审查失败：409，可读说明
    new_review.status = "failed"
    await session.commit()
    failed = await _confirm(client, token, check_id, DECISION_RESOLVED, "同意确认")
    assert failed.status_code == 409, failed.text
    assert failed.json()["code"] == 1015
    assert failed.json()["message"] == CONFIRM_FAILED_MESSAGE
    assert "失败" in failed.json()["message"]
    assert "不能人工确认" in failed.json()["message"]

    # 未完成/失败均未写入确认字段
    unconfirmed = await client.get(detail_url, headers=auth_header(token))
    assert unconfirmed.status_code == 200
    assert unconfirmed.json()["data"]["confirmation"] is None

    # 新审查完成 → ready，进入输入校验
    new_review.status = "completed"
    await session.commit()

    # note 去除首尾空白后为空 → 422
    for note in ("", "   \n\t  "):
        bad = await _confirm(client, token, check_id, DECISION_RESOLVED, note)
        assert bad.status_code == 422, bad.text
        assert "确认意见不能为空" in bad.text

    # note 去除首尾空白后超过 2000 字 → 422
    too_long = await _confirm(
        client, token, check_id, DECISION_RESOLVED, "字" * 2001
    )
    assert too_long.status_code == 422, too_long.text
    assert "2000" in too_long.text

    # 非法 decision / 缺字段 → 422
    bad_decision = await _confirm(client, token, check_id, "closed", "同意确认")
    assert bad_decision.status_code == 422, bad_decision.text
    missing_note = await client.post(
        CHECK_CONFIRM.format(check_id=check_id),
        json={"decision": DECISION_RESOLVED},
        headers=auth_header(token),
    )
    assert missing_note.status_code == 422
    missing_decision = await client.post(
        CHECK_CONFIRM.format(check_id=check_id),
        json={"note": "同意确认"},
        headers=auth_header(token),
    )
    assert missing_decision.status_code == 422

    # 记录不存在 → 404
    missing = await _confirm(
        client, token, "check-missing", DECISION_RESOLVED, "同意确认"
    )
    assert missing.status_code == 404

    # 跨租户 → 404，不暴露记录
    outsider = await _confirm(
        client, tokens["outsider"], check_id, DECISION_RESOLVED, "同意确认"
    )
    assert outsider.status_code == 404
    assert check_id not in outsider.text

    # 未认证 → 401
    unauthenticated = await client.post(
        CHECK_CONFIRM.format(check_id=check_id),
        json={"decision": DECISION_RESOLVED, "note": "同意确认"},
        headers=auth_header("not-a-valid-token"),
    )
    assert unauthenticated.status_code == 401

    # 上述非法请求都不得落确认
    still = await client.get(detail_url, headers=auth_header(token))
    assert still.json()["data"]["confirmation"] is None


async def test_confirm_resolved_confirmation_audit_and_no_overwrite(
    client, tokens, session
):
    token = tokens["reviewer"]
    original, [old] = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_17,
                "status": "accepted",
                "decision_note": "原复核意见：需要整改",
                "decided_by": "orig-reviewer@idca.local",
                "quote": "旧稿证据",
            }
        ],
    )
    new_review, _ = await _seed_review(
        session,
        [{"rule_id": RULE_17, "quote": "新稿证据"}],
        filename="修订稿-终版.txt",
        version="2026.12.31",
    )
    task = await _seed_task(session, source_id=original.id, finding_id=old.id)
    created = await _create_check(client, token, task.id, new_review.id)
    assert created.status_code == 201, created.text
    check_id = created.json()["data"]["id"]
    assert created.json()["data"]["confirmation"] is None

    note = "  已核对修订稿与补充材料，确认该问题已整改。  "
    response = await _confirm(client, token, check_id, DECISION_RESOLVED, note)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert set(data) == {
        "id",
        "task_id",
        "task_finding_id",
        "original_review",
        "new_review",
        "created_by",
        "created_at",
        "status",
        "message",
        "comparison",
        "confirmation",
        "amendments",
        "dispositions",
        "disposition_summary",
    }
    assert data["status"] == "ready"
    confirmation = data["confirmation"]
    assert confirmation["decision"] == DECISION_RESOLVED == "resolved"
    assert confirmation["decision_label"] == "确认已整改"
    assert confirmation["decision_label"] == DECISION_LABELS[DECISION_RESOLVED]
    assert confirmation["note"] == note.strip()
    assert confirmation["confirmed_by"] == "reviewer@idca.local"
    assert (
        confirmation["confirmed_at"].endswith("Z")
        or "+00:00" in confirmation["confirmed_at"]
    )
    confirmed_at = datetime.fromisoformat(
        confirmation["confirmed_at"].replace("Z", "+00:00")
    )
    assert confirmed_at.tzinfo is not None
    assert confirmed_at.utcoffset().total_seconds() == 0
    assert set(confirmation) == {
        "decision",
        "decision_label",
        "note",
        "confirmed_by",
        "confirmed_at",
    }

    # 详情与列表都带 confirmation，且与原审查/新审查关联原样
    detail = await client.get(
        CHECK_DETAIL.format(check_id=check_id), headers=auth_header(token)
    )
    assert detail.status_code == 200
    assert detail.json()["data"]["confirmation"] == confirmation
    assert detail.json()["data"]["original_review"]["id"] == original.id
    assert detail.json()["data"]["new_review"]["id"] == new_review.id
    listing = await client.get(
        TASK_CHECKS.format(task_id=task.id), headers=auth_header(token)
    )
    assert listing.status_code == 200
    assert listing.json()["data"]["items"][0]["confirmation"] == confirmation

    # 已确认：重复确认（即使更换结论与意见）409 且不覆盖原确认
    again = await _confirm(
        client, token, check_id, DECISION_STILL_OPEN, "试图覆盖原确认"
    )
    assert again.status_code == 409, again.text
    assert again.json()["code"] == 1015
    assert again.json()["message"] == CONFIRM_ALREADY_MESSAGE
    after = await client.get(
        CHECK_DETAIL.format(check_id=check_id), headers=auth_header(token)
    )
    assert after.status_code == 200
    assert after.json()["data"]["confirmation"] == confirmation

    # 审计：revision_check_confirmed 只记元数据，绝不记 note 正文；重复确认不新增
    rows, _ = await list_audit_logs(
        session, TENANT_A, event="revision_check_confirmed", limit=200
    )
    matched = [
        row for row in rows if (row.detail or {}).get("revision_check_id") == check_id
    ]
    assert len(matched) == 1
    audit_detail = matched[0].detail
    assert audit_detail["task_id"] == task.id
    assert audit_detail["original_review_id"] == original.id
    assert audit_detail["new_review_id"] == new_review.id
    assert audit_detail["decision"] == DECISION_RESOLVED
    assert set(audit_detail) <= {
        "revision_check_id",
        "task_id",
        "original_review_id",
        "new_review_id",
        "decision",
        "trace_id",
    }
    assert "note" not in audit_detail
    assert "confirmed_note" not in audit_detail
    serialized = json.dumps(audit_detail, ensure_ascii=False, default=str)
    assert note.strip() not in serialized
    assert "已核对修订稿与补充材料" not in serialized
    await session.rollback()


async def test_confirm_three_decisions_labels_and_note_boundary(
    client, tokens, session
):
    token = tokens["reviewer"]
    original, [old] = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "旧稿证据"}]
    )
    task = await _seed_task(session, source_id=original.id, finding_id=old.id)
    cases = [
        (
            DECISION_RESOLVED,
            "确认已整改",
            "确认意见：已核对修订稿，原问题已整改。",
        ),
        (
            DECISION_STILL_OPEN,
            "仍需处理",
            "确认意见：修订稿仍保留原表述，需继续整改。",
        ),
        (
            DECISION_INSUFFICIENT,
            "材料不足，无法确认",
            "确认意见：修订稿缺少附件，暂时无法确认。",
        ),
    ]
    expected: dict[str, dict] = {}
    for index, (decision, label, note) in enumerate(cases):
        new_review, _ = await _seed_review(
            session,
            [{"rule_id": RULE_17, "quote": f"新稿证据-{index}"}],
            filename=f"修订稿-{index}.txt",
        )
        created = await _create_check(client, token, task.id, new_review.id)
        assert created.status_code == 201, created.text
        check_id = created.json()["data"]["id"]
        response = await _confirm(client, token, check_id, decision, note)
        assert response.status_code == 200, response.text
        confirmation = response.json()["data"]["confirmation"]
        assert confirmation["decision"] == decision
        assert confirmation["decision_label"] == label
        assert confirmation["decision_label"] == DECISION_LABELS[decision]
        assert confirmation["note"] == note
        assert confirmation["confirmed_by"] == "reviewer@idca.local"
        expected[check_id] = confirmation

    listing = await client.get(
        TASK_CHECKS.format(task_id=task.id), headers=auth_header(token)
    )
    assert listing.status_code == 200
    items = {item["id"]: item for item in listing.json()["data"]["items"]}
    assert set(items) == set(expected)
    assert {item["confirmation"]["decision_label"] for item in items.values()} == {
        "确认已整改",
        "仍需处理",
        "材料不足，无法确认",
    }
    for check_id, confirmation in expected.items():
        assert items[check_id]["confirmation"] == confirmation

    # note 边界：去除首尾空白后 2000 字可确认并完整保留；2001 字被拒绝且不落确认
    long_review, _ = await _seed_review(
        session,
        [{"rule_id": RULE_17, "quote": "新稿证据-长意见"}],
        filename="修订稿-长意见.txt",
    )
    created = await _create_check(client, token, task.id, long_review.id)
    assert created.status_code == 201, created.text
    long_id = created.json()["data"]["id"]
    detail_url = CHECK_DETAIL.format(check_id=long_id)
    over = "长" * 2001
    rejected = await _confirm(client, token, long_id, DECISION_RESOLVED, over)
    assert rejected.status_code == 422, rejected.text
    untouched = await client.get(detail_url, headers=auth_header(token))
    assert untouched.json()["data"]["confirmation"] is None
    exact = "长" * 2000
    accepted = await _confirm(
        client, token, long_id, DECISION_INSUFFICIENT, f"  {exact}\n"
    )
    assert accepted.status_code == 200, accepted.text
    confirmation = accepted.json()["data"]["confirmation"]
    assert confirmation["decision"] == DECISION_INSUFFICIENT
    assert confirmation["note"] == exact
    assert len(confirmation["note"]) == 2000


async def test_confirm_does_not_mutate_task_findings_or_events(client, tokens, session):
    token = tokens["reviewer"]
    original, [old_finding] = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_17,
                "status": "accepted",
                "decision_note": "已确认需整改",
                "decided_by": "reviewer-id",
                "decided_at": datetime(2026, 12, 10, 8, 0, tzinfo=UTC),
                "quote": "旧稿证据",
            }
        ],
    )
    session.add(
        FindingDecision(
            tenant_id=TENANT_A,
            review_id=original.id,
            finding_id=old_finding.id,
            rule_id=old_finding.rule_id,
            rule_name=old_finding.rule_name,
            decision="accepted",
            note="已确认需整改",
            actor_id="reviewer-id",
            actor_email="reviewer@idca.local",
        )
    )
    await session.commit()
    verified_at = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
    task = await _seed_task(
        session,
        source_id=original.id,
        finding_id=old_finding.id,
        status="verified",
        verification_note="复验通过：材料已补充",
        verified_by="reviewer@idca.local",
        verified_at=verified_at,
    )
    new_review, _ = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "旧稿证据"}]
    )
    task_id = task.id
    original_review_id = original.id
    new_review_id = new_review.id

    async def state() -> tuple:
        await session.refresh(task)
        await session.refresh(old_finding)
        decision_count = await session.scalar(
            select(func.count())
            .select_from(FindingDecision)
            .where(FindingDecision.review_id == original_review_id)
        )
        event_count = await session.scalar(
            select(func.count())
            .select_from(RemediationEvent)
            .where(RemediationEvent.task_id == task_id)
        )
        finding_count = await session.scalar(
            select(func.count())
            .select_from(Finding)
            .where(Finding.review_id.in_([original_review_id, new_review_id]))
        )
        values = (
            task.status,
            task.verification_note,
            task.verified_by,
            task.verified_at,
            task.updated_at,
            old_finding.status,
            old_finding.decision_note,
            old_finding.decided_by,
            old_finding.decided_at,
            decision_count,
            event_count,
            finding_count,
        )
        await session.rollback()
        return values

    before = await state()
    created = await _create_check(client, token, task_id, new_review_id)
    assert created.status_code == 201, created.text
    check_id = created.json()["data"]["id"]

    confirmed = await _confirm(
        client, token, check_id, DECISION_RESOLVED, "确认已整改"
    )
    assert confirmed.status_code == 200, confirmed.text
    confirmation = confirmed.json()["data"]["confirmation"]
    assert confirmation["decision"] == DECISION_RESOLVED
    assert confirmation["decision_label"] == "确认已整改"
    assert confirmation["note"] == "确认已整改"

    # 确认只写复查行自身：整改任务、验收字段、原 finding 决策/意见、
    # 决策历史、流转事件与两份审查的 findings 全部不变
    after = await state()
    assert after == before
    assert after[0] == "verified"
    assert after[1] == "复验通过：材料已补充"
    assert after[2] == "reviewer@idca.local"
    assert after[5] == "accepted"
    assert after[6] == "已确认需整改"
    assert after[9] == 1  # FindingDecision 数不变
    assert after[10] == 0  # 不新增整改流转事件
    assert after[11] == 2  # 两份审查 findings 总数不变

    # 复查关联与两审查关联保持原样
    session.expire_all()
    row = await session.get(RevisionCheck, check_id)
    assert row is not None
    assert row.confirmed_decision == DECISION_RESOLVED
    assert row.confirmed_by == "reviewer@idca.local"
    assert row.task_id == task_id
    assert row.original_review_id == original_review_id
    assert row.new_review_id == new_review_id
    await session.rollback()


# ---------------------------------------------------------------------------
# 6.1) 整单确认的追加式更正（CR-20270101-002）：追加历史、更新有效确认、审计
# ---------------------------------------------------------------------------


async def test_amend_appends_history_updates_effective_and_audits(
    client, tokens, session
):
    token = tokens["reviewer"]
    original, [old] = await _seed_review(
        session,
        [
            {
                "rule_id": RULE_17,
                "status": "accepted",
                "decision_note": "原复核意见：需要整改",
                "quote": "旧稿证据",
            }
        ],
    )
    new_review, _ = await _seed_review(
        session,
        [{"rule_id": RULE_17, "quote": "新稿证据"}],
        filename="修订稿-终版.txt",
        version="2026.12.31",
    )
    task = await _seed_task(session, source_id=original.id, finding_id=old.id)
    created = await _create_check(client, token, task.id, new_review.id)
    assert created.status_code == 201, created.text
    check_id = created.json()["data"]["id"]

    note1 = "确认意见：已核对修订稿，原问题已整改。"
    confirmed = await _confirm(client, token, check_id, DECISION_RESOLVED, note1)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["data"]["amendments"] == []

    # 首次更正：结论改为仍需处理，同时替换确认意见并记录理由
    note2 = "更正意见：补充材料显示新稿仍保留原表述，需继续整改。"
    reason1 = "收到业务补充说明，重新核对新稿后改判。"
    amended = await _amend(
        client, token, check_id, DECISION_STILL_OPEN, note2, reason1
    )
    assert amended.status_code == 200, amended.text
    data = amended.json()["data"]
    assert set(data) == {
        "id",
        "task_id",
        "task_finding_id",
        "original_review",
        "new_review",
        "created_by",
        "created_at",
        "status",
        "message",
        "comparison",
        "confirmation",
        "amendments",
        "dispositions",
        "disposition_summary",
    }
    confirmation = data["confirmation"]
    assert confirmation["decision"] == DECISION_STILL_OPEN == "still_open"
    assert confirmation["decision_label"] == "仍需处理"
    assert confirmation["decision_label"] == DECISION_LABELS[DECISION_STILL_OPEN]
    assert confirmation["note"] == note2
    assert confirmation["confirmed_by"] == "reviewer@idca.local"
    confirmed_at = datetime.fromisoformat(
        confirmation["confirmed_at"].replace("Z", "+00:00")
    )
    assert confirmed_at.tzinfo is not None
    assert confirmed_at.utcoffset().total_seconds() == 0

    amendments = data["amendments"]
    assert len(amendments) == 1
    first = amendments[0]
    assert set(first) == {
        "id",
        "previous_decision",
        "previous_decision_label",
        "previous_note",
        "decision",
        "decision_label",
        "note",
        "reason",
        "amended_by",
        "created_at",
    }
    assert first["previous_decision"] == DECISION_RESOLVED
    assert first["previous_decision_label"] == DECISION_LABELS[DECISION_RESOLVED]
    assert first["previous_note"] == note1
    assert first["decision"] == DECISION_STILL_OPEN
    assert first["decision_label"] == DECISION_LABELS[DECISION_STILL_OPEN]
    assert first["note"] == note2
    assert first["reason"] == reason1
    assert first["amended_by"] == "reviewer@idca.local"
    created_at = datetime.fromisoformat(first["created_at"].replace("Z", "+00:00"))
    assert created_at.tzinfo is not None
    assert created_at.utcoffset().total_seconds() == 0

    # 详情回读带同一份当前确认与更正记录；更正前结论保存在 previous_*
    detail = await client.get(
        CHECK_DETAIL.format(check_id=check_id), headers=auth_header(token)
    )
    assert detail.status_code == 200
    detail_data = detail.json()["data"]
    assert detail_data["confirmation"] == confirmation
    assert detail_data["amendments"] == amendments
    assert detail_data["amendments"][0]["previous_decision"] == DECISION_RESOLVED

    # 第二次更正：改回确认已整改（结论改回允许，仍追加记录、按时间正序）
    note3 = "再次核对后确认已整改。"
    reason2 = "附件补齐，确认问题已整改。"
    again = await _amend(client, token, check_id, DECISION_RESOLVED, note3, reason2)
    assert again.status_code == 200, again.text
    again_data = again.json()["data"]
    assert len(again_data["amendments"]) == 2
    second = again_data["amendments"][1]
    assert second["previous_decision"] == DECISION_STILL_OPEN
    assert second["previous_decision_label"] == "仍需处理"
    assert second["decision"] == DECISION_RESOLVED
    assert second["decision_label"] == "确认已整改"
    assert second["note"] == note3
    assert second["reason"] == reason2
    assert again_data["confirmation"]["decision"] == DECISION_RESOLVED
    assert again_data["confirmation"]["note"] == note3
    assert again_data["amendments"][0] == first

    # 同一结论只改意见：也允许并追加记录
    note4 = "确认已整改（意见修订：补充整改证据编号）。"
    third = await _amend(
        client, token, check_id, DECISION_RESOLVED, note4, "补充证据编号"
    )
    assert third.status_code == 200, third.text
    third_data = third.json()["data"]
    assert len(third_data["amendments"]) == 3
    assert third_data["amendments"][2]["previous_decision"] == DECISION_RESOLVED
    assert third_data["amendments"][2]["decision"] == DECISION_RESOLVED
    assert third_data["confirmation"]["note"] == note4

    # 逐项处置仍锁定（已确认状态不变）
    disposition = await client.put(
        f"/api/v1/remediation/revision-checks/{check_id}/dispositions/{old.id}",
        json={"decision": DECISION_RESOLVED, "note": ""},
        headers=auth_header(token),
    )
    assert disposition.status_code == 409, disposition.text

    # 审计：每次更正一条 revision_check_amended，只记元数据与字数，不含意见/理由正文
    rows, _ = await list_audit_logs(
        session, TENANT_A, event="revision_check_amended", limit=200
    )
    matched = [
        row for row in rows if (row.detail or {}).get("revision_check_id") == check_id
    ]
    assert len(matched) == 3
    first_audit = next(
        row for row in matched if (row.detail or {}).get("amendment_id") == first["id"]
    )
    audit_detail = first_audit.detail
    assert audit_detail["task_id"] == task.id
    assert audit_detail["original_review_id"] == original.id
    assert audit_detail["new_review_id"] == new_review.id
    assert audit_detail["previous_decision"] == DECISION_RESOLVED
    assert audit_detail["decision"] == DECISION_STILL_OPEN
    assert audit_detail["has_note"] is True
    assert audit_detail["note_chars"] == len(note2)
    assert audit_detail["has_reason"] is True
    assert audit_detail["reason_chars"] == len(reason1)
    assert set(audit_detail) <= {
        "revision_check_id",
        "amendment_id",
        "task_id",
        "original_review_id",
        "new_review_id",
        "previous_decision",
        "decision",
        "has_note",
        "note_chars",
        "has_reason",
        "reason_chars",
        "trace_id",
    }
    serialized = json.dumps(audit_detail, ensure_ascii=False, default=str)
    assert note2 not in serialized
    assert reason1 not in serialized
    assert "补充说明" not in serialized
    await session.rollback()


async def test_amend_validates_state_payload_permissions_and_tenant(
    client, tokens, session
):
    token = tokens["reviewer"]
    original, [old] = await _seed_review(
        session, [{"rule_id": RULE_17, "quote": "旧稿证据"}]
    )
    new_review, _ = await _seed_review(
        session,
        [{"rule_id": RULE_17, "quote": "新稿证据"}],
        filename="修订稿-校验.txt",
    )
    task = await _seed_task(session, source_id=original.id, finding_id=old.id)
    created = await _create_check(client, token, task.id, new_review.id)
    assert created.status_code == 201, created.text
    check_id = created.json()["data"]["id"]
    url = CHECK_AMEND.format(check_id=check_id)

    # 未确认 → 409，不建立更正
    unconfirmed = await _amend(client, token, check_id)
    assert unconfirmed.status_code == 409, unconfirmed.text
    assert unconfirmed.json()["code"] == 1015
    assert unconfirmed.json()["message"] == AMEND_UNCONFIRMED_MESSAGE

    # 先完成确认
    confirmed = await _confirm(client, token, check_id, DECISION_RESOLVED, "原确认意见")
    assert confirmed.status_code == 200, confirmed.text
    before = confirmed.json()["data"]

    # 新审查失败 / 运行中（非 ready）→ 409，且不改当前确认
    new_review.status = "failed"
    await session.commit()
    failed = await _amend(client, token, check_id)
    assert failed.status_code == 409, failed.text
    assert failed.json()["code"] == 1015
    assert failed.json()["message"] == AMEND_FAILED_MESSAGE
    new_review.status = "running"
    await session.commit()
    pending = await _amend(client, token, check_id)
    assert pending.status_code == 409, pending.text
    assert pending.json()["message"] == AMEND_PENDING_MESSAGE
    new_review.status = "completed"
    await session.commit()

    # 入参校验：note 空/超长、reason 空/超长、非法 decision、缺字段 → 422
    for note in ("", "   "):
        bad = await _amend(client, token, check_id, DECISION_RESOLVED, note, "理由")
        assert bad.status_code == 422, bad.text
        assert "确认意见不能为空" in bad.text
    too_long_note = await _amend(
        client, token, check_id, DECISION_RESOLVED, "字" * 2001, "理由"
    )
    assert too_long_note.status_code == 422, too_long_note.text
    assert "2000" in too_long_note.text
    for reason in ("", "  \t "):
        bad = await _amend(client, token, check_id, DECISION_RESOLVED, "意见", reason)
        assert bad.status_code == 422, bad.text
        assert "更正理由不能为空" in bad.text
    too_long_reason = await _amend(
        client,
        token,
        check_id,
        DECISION_RESOLVED,
        "意见",
        "理" * (AMEND_REASON_MAX + 1),
    )
    assert too_long_reason.status_code == 422, too_long_reason.text
    assert str(AMEND_REASON_MAX) in too_long_reason.text
    bad_decision = await _amend(client, token, check_id, "closed", "意见", "理由")
    assert bad_decision.status_code == 422, bad_decision.text
    missing_reason = await client.post(
        url,
        json={"decision": DECISION_RESOLVED, "note": "意见"},
        headers=auth_header(token),
    )
    assert missing_reason.status_code == 422

    # 权限：缺 workflow:write 的审计员 403；未认证 401
    payload = {"decision": DECISION_RESOLVED, "note": "意见", "reason": "理由"}
    auditor = await client.post(
        url, json=payload, headers=auth_header(tokens["auditor"])
    )
    assert auditor.status_code == 403, auditor.text
    assert "workflow:write" in auditor.json()["message"]
    anonymous = await client.post(
        url, json=payload, headers=auth_header("not-a-valid-token")
    )
    assert anonymous.status_code == 401

    # 跨租户 / 不存在 → 404（不暴露记录）
    outsider = await _amend(client, tokens["outsider"], check_id)
    assert outsider.status_code == 404
    assert check_id not in outsider.text
    missing = await _amend(client, token, "check-missing")
    assert missing.status_code == 404

    # 上述请求均未写入更正记录、未改当前有效确认、未新增更正审计
    after = await client.get(
        CHECK_DETAIL.format(check_id=check_id), headers=auth_header(token)
    )
    assert after.status_code == 200
    after_data = after.json()["data"]
    assert after_data["confirmation"] == before["confirmation"]
    assert after_data["amendments"] == []
    rows, _ = await list_audit_logs(
        session, TENANT_A, event="revision_check_amended", limit=200
    )
    assert [
        row for row in rows if (row.detail or {}).get("revision_check_id") == check_id
    ] == []
    await session.rollback()


# ---------------------------------------------------------------------------
# 7) 迁移 0099 / 0098 / 0097 / 0096 / 0095 / 0094 / 0093 链路、head 断言与
#    downgrade / upgrade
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


def test_migration_head_0102_chain():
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
    notice_feature = script.get_revision("0097_law_impact_notices")
    assert notice_feature is not None
    assert notice_feature.down_revision == "0096_revision_confirmations"
    parent = script.get_revision("0096_revision_confirmations")
    assert parent is not None
    assert parent.down_revision == "0095_revision_checks"
    grandparent = script.get_revision("0095_revision_checks")
    assert grandparent is not None
    assert grandparent.down_revision == "0094_report_snapshots"
    great_grandparent = script.get_revision("0094_report_snapshots")
    assert great_grandparent is not None
    assert great_grandparent.down_revision == "0093_review_citation_snapshot"
    oldest = script.get_revision("0093_review_citation_snapshot")
    assert oldest is not None
    assert oldest.down_revision == "0092_data_integrity"


def test_migration_0096_upgrade_downgrade_roundtrip(tmp_path):
    root = Path(__file__).resolve().parents[1]
    db_file = tmp_path / "revision-checks-migrate.db"
    url = f"sqlite+aiosqlite:///{db_file.as_posix()}"

    upgraded = _alembic(root, url, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr + upgraded.stdout

    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0102_revision_check_amendments",)
        ]
        # head 0101：0100 只动索引、0101 只换租户时间序复合索引；0099 逐项处置表、
        # 0098 问答记录与 0097 复查提示表仍保留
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
        assert (
            conn.execute(
                "select name from sqlite_master where name='law_impact_notices'"
            ).fetchone()
            is not None
        )
        info = conn.execute("pragma table_info(revision_checks)").fetchall()
        assert {row[1]: row[2] for row in info} == {
            "id": "VARCHAR(36)",
            "tenant_id": "VARCHAR(36)",
            "task_id": "VARCHAR(36)",
            "original_review_id": "VARCHAR(36)",
            "new_review_id": "VARCHAR(36)",
            "created_by": "VARCHAR(255)",
            "created_at": "DATETIME",
            "confirmed_decision": "VARCHAR(16)",
            "confirmed_note": "TEXT",
            "confirmed_by": "VARCHAR(255)",
            "confirmed_at": "DATETIME",
        }
        not_null = {row[1]: row[3] for row in info}
        for column in (
            "id",
            "tenant_id",
            "task_id",
            "original_review_id",
            "new_review_id",
            "created_by",
            "created_at",
            "confirmed_decision",
            "confirmed_note",
            "confirmed_by",
        ):
            assert not_null[column] == 1, column
        # 仅 confirmed_at 可空：未确认的历史行该列为 NULL
        assert not_null["confirmed_at"] == 0
        defaults = {row[1]: row[4] for row in info}
        assert defaults["created_by"] == "''"
        assert defaults["confirmed_decision"] == "''"
        assert defaults["confirmed_note"] == "''"
        assert defaults["confirmed_by"] == "''"
        assert defaults["confirmed_at"] is None
        assert "CURRENT_TIMESTAMP" in (defaults["created_at"] or "").upper()

        # 唯一约束 (tenant_id, task_id, new_review_id) 由库级唯一索引兜底
        unique_columns = []
        for index in conn.execute("pragma index_list(revision_checks)").fetchall():
            if index[2]:
                unique_columns.append(
                    tuple(
                        item[2]
                        for item in conn.execute(
                            f"pragma index_info('{index[1]}')"
                        )
                    )
                )
        assert ("tenant_id", "task_id", "new_review_id") in unique_columns
        indexes = {
            row[0]
            for row in conn.execute(
                "select name from sqlite_master where type='index' "
                "and tbl_name='revision_checks'"
            )
        }
        assert {
            "ix_revision_checks_tenant_id",
            "ix_revision_checks_task_id",
            "ix_revision_checks_original_review_id",
            "ix_revision_checks_new_review_id",
            "ix_revision_checks_tenant_task_created",
        } <= indexes

        # 外键：任务 / 原审查 / 新审查均 CASCADE
        fks = {
            (row[3], row[2], row[6])
            for row in conn.execute("pragma foreign_key_list(revision_checks)")
        }
        assert fks == {
            ("task_id", "remediation_tasks", "CASCADE"),
            ("original_review_id", "reviews", "CASCADE"),
            ("new_review_id", "reviews", "CASCADE"),
        }

        # 唯一约束真实生效：同一 (tenant, task, new_review) 第二次插入失败
        insert_sql = (
            "insert into revision_checks "
            "(id, tenant_id, task_id, original_review_id, new_review_id, created_by) "
            "values (?, ?, ?, ?, ?, ?)"
        )
        row = (
            "rc-1",
            "tenant-1",
            "task-1",
            "review-old",
            "review-new",
            "tester@example.test",
        )
        conn.execute(insert_sql, row)
        conn.commit()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(insert_sql, ("rc-2", *row[1:]))
        conn.rollback()
        # 既有/旧式插入不写确认列：默认未确认
        legacy = conn.execute(
            "select confirmed_decision, confirmed_note, confirmed_by, confirmed_at "
            "from revision_checks where id='rc-1'"
        ).fetchone()
        assert legacy == ("", "", "", None)
        # 人工确认行：确认字段可写入并完整保留
        conn.execute(
            "insert into revision_checks "
            "(id, tenant_id, task_id, original_review_id, new_review_id, "
            "created_by, confirmed_decision, confirmed_note, confirmed_by, "
            "confirmed_at) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "rc-confirmed",
                "tenant-1",
                "task-2",
                "review-old-2",
                "review-new-2",
                "tester@example.test",
                "resolved",
                "确认意见正文",
                "tester@example.test",
                "2026-12-30 10:00:00.000000",
            ),
        )
        conn.commit()

    # 回退到 0095（经过 0099、0098、0097、0096）：逐项处置表、问答记录表与复查提示表被清理，
    # 0096 仅删除确认列，复查关联行、唯一约束、外键与索引保持不变
    downgraded = _alembic(root, url, "downgrade", "0095_revision_checks")
    assert downgraded.returncode == 0, downgraded.stderr + downgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0095_revision_checks",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master where name='law_impact_notices'"
            ).fetchone()
            is None
        )
        assert (
            conn.execute(
                "select name from sqlite_master where name='knowledge_qa_records'"
            ).fetchone()
            is None
        )
        assert (
            conn.execute(
                "select name from sqlite_master "
                "where name='revision_finding_dispositions'"
            ).fetchone()
            is None
        )
        info = conn.execute("pragma table_info(revision_checks)").fetchall()
        assert {row[1]: row[2] for row in info} == {
            "id": "VARCHAR(36)",
            "tenant_id": "VARCHAR(36)",
            "task_id": "VARCHAR(36)",
            "original_review_id": "VARCHAR(36)",
            "new_review_id": "VARCHAR(36)",
            "created_by": "VARCHAR(255)",
            "created_at": "DATETIME",
        }
        assert all(row[3] == 1 for row in info)  # 回退后 7 列全部 NOT NULL
        # 回退删列不影响既有复查关联行
        assert conn.execute(
            "select id, task_id, original_review_id, new_review_id "
            "from revision_checks order by id"
        ).fetchall() == [
            ("rc-1", "task-1", "review-old", "review-new"),
            ("rc-confirmed", "task-2", "review-old-2", "review-new-2"),
        ]
        indexes = {
            row[0]
            for row in conn.execute(
                "select name from sqlite_master where type='index' "
                "and tbl_name='revision_checks'"
            )
        }
        assert {
            "ix_revision_checks_tenant_id",
            "ix_revision_checks_task_id",
            "ix_revision_checks_original_review_id",
            "ix_revision_checks_new_review_id",
            "ix_revision_checks_tenant_task_created",
        } <= indexes
        unique_columns = []
        for index in conn.execute("pragma index_list(revision_checks)").fetchall():
            if index[2]:
                unique_columns.append(
                    tuple(
                        item[2]
                        for item in conn.execute(
                            f"pragma index_info('{index[1]}')"
                        )
                    )
                )
        assert ("tenant_id", "task_id", "new_review_id") in unique_columns
        fks = {
            (row[3], row[2], row[6])
            for row in conn.execute("pragma foreign_key_list(revision_checks)")
        }
        assert fks == {
            ("task_id", "remediation_tasks", "CASCADE"),
            ("original_review_id", "reviews", "CASCADE"),
            ("new_review_id", "reviews", "CASCADE"),
        }

    # 再次升级到 0096：确认列恢复，既有行全部回到未确认默认值
    reupgraded = _alembic(root, url, "upgrade", "0096_revision_confirmations")
    assert reupgraded.returncode == 0, reupgraded.stderr + reupgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0096_revision_confirmations",)
        ]
        columns = [row[1] for row in conn.execute("pragma table_info(revision_checks)")]
        assert {
            "confirmed_decision",
            "confirmed_note",
            "confirmed_by",
            "confirmed_at",
        } <= set(columns)
        assert conn.execute(
            "select id, confirmed_decision, confirmed_note, confirmed_by, "
            "confirmed_at from revision_checks order by id"
        ).fetchall() == [
            ("rc-1", "", "", "", None),
            ("rc-confirmed", "", "", "", None),
        ]

    # 回退两步到 0094：revision_checks 被清理，0094 报告快照与 0093 引用快照列仍在
    downgraded = _alembic(root, url, "downgrade", "0094_report_snapshots")
    assert downgraded.returncode == 0, downgraded.stderr + downgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0094_report_snapshots",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master where name='revision_checks'"
            ).fetchone()
            is None
        )
        assert (
            conn.execute(
                "select name from sqlite_master where type='index' "
                "and name like 'ix_revision_checks%'"
            ).fetchall()
            == []
        )
        assert (
            conn.execute(
                "select name from sqlite_master where name='report_snapshots'"
            ).fetchone()
            is not None
        )
        finding_columns = {
            row[1] for row in conn.execute("pragma table_info(findings)")
        }
        assert {"law_code", "citation_snapshot"} <= finding_columns

    # 再次升级到 0095
    reupgraded = _alembic(root, url, "upgrade", "0095_revision_checks")
    assert reupgraded.returncode == 0, reupgraded.stderr + reupgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0095_revision_checks",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master where name='revision_checks'"
            ).fetchone()
            is not None
        )

    # 从 0095 一路回退到 0093（经过 0094）：两张表都清理，findings 0093 列保留
    chain_down = _alembic(root, url, "downgrade", "0093_review_citation_snapshot")
    assert chain_down.returncode == 0, chain_down.stderr + chain_down.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0093_review_citation_snapshot",)
        ]
        for table in (
            "revision_checks",
            "revision_finding_dispositions",
            "report_snapshots",
            "law_impact_notices",
            "knowledge_qa_records",
        ):
            assert (
                conn.execute(
                    "select name from sqlite_master where name=?", (table,)
                ).fetchone()
                is None
            ), table
        finding_columns = {
            row[1] for row in conn.execute("pragma table_info(findings)")
        }
        assert {"law_code", "citation_snapshot"} <= finding_columns

    # 从 0093 重新升级到 head（0093 → … → 0099 → 0100 → 0101）
    final = _alembic(root, url, "upgrade", "head")
    assert final.returncode == 0, final.stderr + final.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0102_revision_check_amendments",)
        ]
        for table in (
            "revision_checks",
            "revision_finding_dispositions",
            "report_snapshots",
            "law_impact_notices",
            "knowledge_qa_records",
        ):
            assert (
                conn.execute(
                    "select name from sqlite_master where name=?", (table,)
                ).fetchone()
                is not None
            ), table
        revision_columns = {
            row[1] for row in conn.execute("pragma table_info(revision_checks)")
        }
        assert {
            "confirmed_decision",
            "confirmed_note",
            "confirmed_by",
            "confirmed_at",
        } <= revision_columns


def test_migration_0095_renders_postgres_ddl_offline():
    """离线生成 PostgreSQL DDL（不连接数据库）：验证类型/唯一约束/索引/CASCADE 兼容。"""
    root = Path(__file__).resolve().parents[1]
    postgres_url = "postgresql+asyncpg://idca:idca@127.0.0.1:5432/idca"
    upgraded = _alembic(
        root,
        postgres_url,
        "upgrade",
        "0094_report_snapshots:0095_revision_checks",
        "--sql",
    )
    if upgraded.returncode != 0 and "asyncpg" in (upgraded.stderr or ""):
        pytest.skip("未安装 asyncpg，跳过离线 PostgreSQL DDL 渲染")
    assert upgraded.returncode == 0, upgraded.stderr + upgraded.stdout
    ddl = upgraded.stdout
    assert "CREATE TABLE revision_checks" in ddl
    assert "created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in ddl
    assert (
        "CONSTRAINT uq_revision_checks_tenant_task_new_review UNIQUE "
        "(tenant_id, task_id, new_review_id)" in ddl
    )
    assert ddl.count("ON DELETE CASCADE") == 3
    for name in (
        "ix_revision_checks_tenant_id",
        "ix_revision_checks_task_id",
        "ix_revision_checks_original_review_id",
        "ix_revision_checks_new_review_id",
        "ix_revision_checks_tenant_task_created",
    ):
        assert f"CREATE INDEX {name}" in ddl, name

    downgraded = _alembic(
        root,
        postgres_url,
        "downgrade",
        "0095_revision_checks:0094_report_snapshots",
        "--sql",
    )
    assert downgraded.returncode == 0, downgraded.stderr + downgraded.stdout
    assert "DROP TABLE revision_checks" in downgraded.stdout
    assert "DROP INDEX ix_revision_checks_tenant_task_created" in downgraded.stdout


def test_migration_0096_renders_postgres_ddl_offline():
    """离线生成 PostgreSQL DDL（不连接数据库）：验证 0096 加列/删列兼容。"""
    root = Path(__file__).resolve().parents[1]
    postgres_url = "postgresql+asyncpg://idca:idca@127.0.0.1:5432/idca"
    upgraded = _alembic(
        root,
        postgres_url,
        "upgrade",
        "0095_revision_checks:0096_revision_confirmations",
        "--sql",
    )
    if upgraded.returncode != 0 and "asyncpg" in (upgraded.stderr or ""):
        pytest.skip("未安装 asyncpg，跳过离线 PostgreSQL DDL 渲染")
    assert upgraded.returncode == 0, upgraded.stderr + upgraded.stdout
    ddl = upgraded.stdout
    assert (
        "ALTER TABLE revision_checks ADD COLUMN confirmed_decision "
        "VARCHAR(16) DEFAULT '' NOT NULL;" in ddl
    )
    assert (
        "ALTER TABLE revision_checks ADD COLUMN confirmed_note "
        "TEXT DEFAULT '' NOT NULL;" in ddl
    )
    assert (
        "ALTER TABLE revision_checks ADD COLUMN confirmed_by "
        "VARCHAR(255) DEFAULT '' NOT NULL;" in ddl
    )
    assert (
        "ALTER TABLE revision_checks ADD COLUMN confirmed_at "
        "TIMESTAMP WITH TIME ZONE;" in ddl
    )

    downgraded = _alembic(
        root,
        postgres_url,
        "downgrade",
        "0096_revision_confirmations:0095_revision_checks",
        "--sql",
    )
    assert downgraded.returncode == 0, downgraded.stderr + downgraded.stdout
    for column in (
        "confirmed_at",
        "confirmed_by",
        "confirmed_note",
        "confirmed_decision",
    ):
        assert (
            f"ALTER TABLE revision_checks DROP COLUMN {column};"
            in downgraded.stdout
        ), column


# ---------------------------------------------------------------------------
# 纯函数级校验：比较不依赖数据库会话，且绝不返回原文全文
# ---------------------------------------------------------------------------


def test_build_comparison_is_pure_and_never_touches_state():
    """服务层纯函数核对：同一输入多次调用结果一致，不修改传入的 findings 列表。"""
    from types import SimpleNamespace

    def finding(fid, rule_id, severity, quote, status="pending"):
        return SimpleNamespace(
            id=fid,
            rule_id=rule_id,
            rule_name="规则",
            category="分类",
            severity=severity,
            law="法律",
            article="第一条",
            law_code="CODE",
            status=status,
            decision_note="",
            segment_index=1,
            evidences=[SimpleNamespace(quote=quote)] if quote is not None else [],
        )

    original = SimpleNamespace(
        rule_set_version="v1",
        status="completed",
        findings=[finding("o1", RULE_17, "high", "证据A", "accepted")],
    )
    new = SimpleNamespace(
        rule_set_version="v1",
        status="completed",
        findings=[finding("n1", RULE_17, "high", "证据A")],
    )
    before_original = list(original.findings)
    before_new = list(new.findings)
    first = build_comparison(original, new, "o1")
    second = build_comparison(original, new, "o1")
    assert first == second
    assert original.findings == before_original
    assert new.findings == before_new
    assert first["summary"]["still_present"] == 1
    assert first["old_findings"][0]["original"]["is_task_finding"] is True
    assert first["old_findings"][0]["matched"]["finding_id"] == "n1"
    # 状态派生同样只读
    ready = derive_status(original, new, "o1")
    assert ready[0] == "ready" and ready[2] is not None
    failed_new = SimpleNamespace(rule_set_version="v1", findings=[], status="failed")
    assert derive_status(original, failed_new, "o1") == (
        "new_review_failed",
        FAILED_MESSAGE,
        None,
    )


def test_revision_check_service_exported():
    """服务类可从 domains.reviews.revision_checks 导入（路由复用同一实现）。"""
    assert RevisionCheckService is not None


def test_migration_0102_upgrade_downgrade_roundtrip(tmp_path):
    """迁移 0102：升级建表（列/默认值/索引/外键），回退清理，再升级可重复。"""
    root = Path(__file__).resolve().parents[1]
    db_file = tmp_path / "revision-amendments-migrate.db"
    url = f"sqlite+aiosqlite:///{db_file.as_posix()}"

    # 先升到父版本 0101：更正记录表尚不存在
    parent = _alembic(root, url, "upgrade", "0101_tenant_time_indexes")
    assert parent.returncode == 0, parent.stderr + parent.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0101_tenant_time_indexes",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master "
                "where name='revision_check_amendments'"
            ).fetchone()
            is None
        )

    # 0101 → 0102（head）：建表、NOT NULL、默认值、索引与外键
    upgraded = _alembic(root, url, "upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr + upgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0102_revision_check_amendments",)
        ]
        info = conn.execute("pragma table_info(revision_check_amendments)").fetchall()
        assert {row[1]: row[2] for row in info} == {
            "id": "VARCHAR(36)",
            "tenant_id": "VARCHAR(36)",
            "revision_check_id": "VARCHAR(36)",
            "previous_decision": "VARCHAR(16)",
            "previous_note": "TEXT",
            "decision": "VARCHAR(16)",
            "note": "TEXT",
            "reason": "TEXT",
            "amended_by": "VARCHAR(255)",
            "created_at": "DATETIME",
        }
        assert all(row[3] == 1 for row in info)  # 全部 NOT NULL
        defaults = {row[1]: row[4] for row in info}
        for column in (
            "previous_decision",
            "previous_note",
            "decision",
            "note",
            "reason",
            "amended_by",
        ):
            assert defaults[column] == "''", column
        assert "CURRENT_TIMESTAMP" in (defaults["created_at"] or "").upper()
        indexes = {
            row[0]
            for row in conn.execute(
                "select name from sqlite_master where type='index' "
                "and tbl_name='revision_check_amendments'"
            )
        }
        assert {
            "ix_revision_check_amendments_tenant_id",
            "ix_revision_check_amendments_revision_check_id",
            "ix_revision_check_amendments_tenant_check",
        } <= indexes
        composite = tuple(
            item[2]
            for item in conn.execute(
                "pragma index_info('ix_revision_check_amendments_tenant_check')"
            )
        )
        assert composite == ("tenant_id", "revision_check_id")
        fks = conn.execute(
            "pragma foreign_key_list(revision_check_amendments)"
        ).fetchall()
        assert (fks[0][2], fks[0][3], fks[0][4], fks[0][6]) == (
            "revision_checks",
            "revision_check_id",
            "id",
            "CASCADE",
        )

    # 回退到 0101：表与索引被清理
    downgraded = _alembic(root, url, "downgrade", "0101_tenant_time_indexes")
    assert downgraded.returncode == 0, downgraded.stderr + downgraded.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0101_tenant_time_indexes",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master "
                "where name='revision_check_amendments'"
            ).fetchone()
            is None
        )

    # 再升回 head：可重复升级
    final = _alembic(root, url, "upgrade", "head")
    assert final.returncode == 0, final.stderr + final.stdout
    with sqlite3.connect(db_file) as conn:
        assert conn.execute("select version_num from alembic_version").fetchall() == [
            ("0102_revision_check_amendments",)
        ]
        assert (
            conn.execute(
                "select name from sqlite_master "
                "where name='revision_check_amendments'"
            ).fetchone()
            is not None
        )
