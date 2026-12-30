"""复核结论转整改：单条、批量、幂等、租户隔离与报告/看板回写。"""

import pytest
from conftest import TENANT_A, auth_header

from idca.platform.audit import list_audit_logs
from idca.platform.models import Finding, RemediationTask, Review

SUMMARY = "/api/v1/reviews/{review_id}/findings/{finding_id}/remediation"
BATCH = "/api/v1/reviews/{review_id}/findings/remediation-batch"


async def _seed_review(session, findings, *, status: str = "completed") -> Review:
    """直接落一条已完成审查与若干风险项，避免依赖规则命中结果。"""
    review = Review(
        tenant_id=TENANT_A,
        document_id="doc-remediation-link",
        document_filename="隐私政策.txt",
        status=status,
        rule_set_version="2026.12.24",
        findings_count=len(findings),
    )
    session.add(review)
    await session.flush()
    for item in findings:
        session.add(
            Finding(
                tenant_id=TENANT_A,
                review_id=review.id,
                rule_id=item.get("rule_id", "CN-PIPL-23-001"),
                rule_name=item.get("rule_name", "未告知第三方共享"),
                category="共享与委托",
                severity=item.get("severity", "high"),
                law="中华人民共和国个人信息保护法",
                article="第二十三条",
                source="rule",
                confidence=0.99,
                suggestion="补充单独同意与接收方清单。",
                conflict=False,
                semantic_reason="",
                status=item.get("status", "accepted"),
                decision_note=item.get("note", ""),
                decided_by="",
                segment_index=None,
                char_start=0,
                char_end=0,
            )
        )
    await session.commit()
    await session.refresh(review)
    return review


async def _finding_ids(session, review_id: str) -> list[str]:
    from sqlalchemy import select

    rows = await session.scalars(select(Finding).where(Finding.review_id == review_id))
    return [row.id for row in rows]


async def test_create_task_from_accepted_finding(client, tokens, session):
    review = await _seed_review(session, [{}])
    [finding_id] = await _finding_ids(session, review.id)
    # 测试库在整轮 pytest 中共享；只断言本次操作新增一条，避免被其它用例的同类事件影响。
    _, audit_total_before = await list_audit_logs(
        session, TENANT_A, event="remediation_task_created_from_review", limit=1
    )

    response = await client.post(
        SUMMARY.format(review_id=review.id, finding_id=finding_id),
        json={"owner_email": "owner@idca.local", "note": "本周内补齐"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["created"] == 1
    assert data["existing"] == 0
    assert data["items"][0]["result"] == "created"

    detail = await client.get(
        f"/api/v1/reviews/{review.id}", headers=auth_header(tokens["reviewer"])
    )
    finding = detail.json()["data"]["findings"][0]
    assert finding["remediation_task_id"] == data["items"][0]["task_id"]
    assert finding["remediation_status"] == "open"

    task = await client.get(
        f"/api/v1/remediation/tasks/{data['items'][0]['task_id']}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert task.status_code == 200, task.text
    body = task.json()["data"]
    assert body["source"] == "review"
    assert body["source_id"] == review.id
    assert body["finding_id"] == finding_id
    assert body["severity"] == "high"
    assert body["owner_email"] == "owner@idca.local"
    assert "CN-PIPL-23-001" in body["title"]
    assert "本周内补齐" in body["description"]

    rows, total = await list_audit_logs(
        session, TENANT_A, event="remediation_task_created_from_review", limit=5
    )
    assert total == audit_total_before + 1
    assert rows[0].detail["finding_id"] == finding_id


async def test_repeat_is_idempotent(client, tokens, session):
    review = await _seed_review(session, [{}])
    [finding_id] = await _finding_ids(session, review.id)
    path = SUMMARY.format(review_id=review.id, finding_id=finding_id)

    first = await client.post(path, headers=auth_header(tokens["reviewer"]))
    second = await client.post(path, headers=auth_header(tokens["reviewer"]))
    assert first.status_code == 200 and second.status_code == 200
    assert second.json()["data"]["created"] == 0
    assert second.json()["data"]["existing"] == 1
    assert second.json()["data"]["items"][0]["task_id"] == (
        first.json()["data"]["items"][0]["task_id"]
    )

    from sqlalchemy import func, select

    count = await session.scalar(
        select(func.count())
        .select_from(RemediationTask)
        .where(RemediationTask.finding_id == finding_id)
    )
    assert count == 1


async def test_pending_and_rejected_are_skipped(client, tokens, session):
    review = await _seed_review(
        session,
        [
            {"rule_id": "CN-PIPL-17-001", "status": "pending"},
            {"rule_id": "CN-PIPL-30-001", "status": "rejected"},
        ],
    )
    pending_id, rejected_id = await _finding_ids(session, review.id)

    pending = await client.post(
        SUMMARY.format(review_id=review.id, finding_id=pending_id),
        headers=auth_header(tokens["reviewer"]),
    )
    assert pending.status_code == 200
    assert pending.json()["data"]["skipped"] == 1
    assert "尚未复核采纳" in pending.json()["data"]["items"][0]["reason"]

    rejected = await client.post(
        SUMMARY.format(review_id=review.id, finding_id=rejected_id),
        headers=auth_header(tokens["reviewer"]),
    )
    assert rejected.status_code == 200
    assert rejected.json()["data"]["skipped"] == 1
    assert "已驳回" in rejected.json()["data"]["items"][0]["reason"]


async def test_batch_mixes_created_existing_and_skipped(client, tokens, session):
    review = await _seed_review(
        session,
        [
            {"rule_id": "CN-PIPL-23-001", "status": "accepted"},
            {"rule_id": "CN-PIPL-30-001", "status": "rejected"},
            {"rule_id": "CN-PIPL-44-001", "status": "pending"},
        ],
    )
    accepted_id, rejected_id, pending_id = await _finding_ids(session, review.id)

    first = await client.post(
        BATCH.format(review_id=review.id),
        json={"finding_ids": [accepted_id]},
        headers=auth_header(tokens["reviewer"]),
    )
    assert first.status_code == 200 and first.json()["data"]["created"] == 1

    second = await client.post(
        BATCH.format(review_id=review.id),
        json={"finding_ids": [accepted_id, rejected_id, pending_id]},
        headers=auth_header(tokens["reviewer"]),
    )
    assert second.status_code == 200, second.text
    data = second.json()["data"]
    assert data["requested"] == 3
    assert data["created"] == 0
    assert data["existing"] == 1
    assert data["skipped"] == 2
    results = {item["finding_id"]: item["result"] for item in data["items"]}
    assert results[accepted_id] == "existing"
    assert results[rejected_id] == "skipped"
    assert results[pending_id] == "skipped"


async def test_review_must_be_completed_and_tenant_scoped(client, tokens, session):
    running = await _seed_review(session, [{}], status="running")
    [finding_id] = await _finding_ids(session, running.id)
    response = await client.post(
        SUMMARY.format(review_id=running.id, finding_id=finding_id),
        headers=auth_header(tokens["reviewer"]),
    )
    assert response.status_code == 400
    assert "尚未完成" in response.json()["message"]

    outsider = await client.post(
        SUMMARY.format(review_id=running.id, finding_id=finding_id),
        headers=auth_header(tokens["outsider"]),
    )
    assert outsider.status_code == 404


async def test_only_decide_permission_can_convert(client, tokens, session):
    review = await _seed_review(session, [{}])
    [finding_id] = await _finding_ids(session, review.id)
    response = await client.post(
        SUMMARY.format(review_id=review.id, finding_id=finding_id),
        headers=auth_header(tokens["auditor"]),
    )
    assert response.status_code == 403


async def test_report_and_stats_include_remediation(client, tokens, session):
    review = await _seed_review(session, [{"rule_id": "CN-PIPL-23-001"}])
    [finding_id] = await _finding_ids(session, review.id)
    created = await client.post(
        SUMMARY.format(review_id=review.id, finding_id=finding_id),
        headers=auth_header(tokens["reviewer"]),
    )
    assert created.status_code == 200
    task_id = created.json()["data"]["items"][0]["task_id"]

    # 让任务进入处理中：看板应计入未关闭，报告里状态显示处理中
    closed = await client.post(
        f"/api/v1/remediation/tasks/{task_id}/transition",
        json={"action": "start"},
        headers=auth_header(tokens["reviewer"]),
    )
    assert closed.status_code == 200, closed.text

    stats = await client.get(
        "/api/v1/reviews/stats", headers=auth_header(tokens["reviewer"])
    )
    assert stats.status_code == 200
    body = stats.json()["data"]
    # 同一测试库跨用例累积，这里断言「至少包含本用例创建的一条」
    assert body["remediation_total"] >= 1
    assert body["remediation_open"] >= 1

    report = await client.get(
        f"/api/v1/reviews/{review.id}/report?format=md",
        headers=auth_header(tokens["reviewer"]),
    )
    assert report.status_code == 200, report.text
    text = report.text
    assert "整改跟踪" in text
    assert "CN-PIPL-23-001" in text
    assert "处理中" in text
    assert "共转出整改任务 1 项" in text


@pytest.mark.parametrize("template", ["standard", "executive", "audit"])
async def test_report_templates_keep_remediation_section(client, tokens, session, template):
    review = await _seed_review(session, [{"rule_id": "CN-PIPL-23-001"}])
    [finding_id] = await _finding_ids(session, review.id)
    assert (
        await client.post(
            SUMMARY.format(review_id=review.id, finding_id=finding_id),
            headers=auth_header(tokens["reviewer"]),
        )
    ).status_code == 200

    report = await client.get(
        f"/api/v1/reviews/{review.id}/report?format=md&template={template}",
        headers=auth_header(tokens["reviewer"]),
    )
    assert report.status_code == 200, report.text
    assert "整改跟踪" in report.text
