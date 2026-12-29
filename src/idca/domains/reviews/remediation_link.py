"""审查结论转整改：把复核采纳的风险项落成整改任务，并保证重复点击幂等。

只允许 `status=accepted` 的风险项转任务：复核驳回或尚未复核的结论不进入整改，
避免把误报直接变成待办。同一风险项已有任务时返回 `existing`，不重复创建。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.compliance import remediation as remediation_service
from idca.platform.errors import AppError, NotFoundError
from idca.platform.models import Finding, RemediationTask, Review

# 任务描述上限与 RemediationCreate.description 保持一致
DESCRIPTION_MAX = 4000
TITLE_MAX = 200
SEVERITY_LABEL = {"high": "高", "medium": "中", "low": "低"}


def _description(
    review: Review,
    finding: Finding,
    note: str,
) -> str:
    quote = ""
    if finding.evidences:
        quote = (finding.evidences[0].quote or "").strip()
    lines = [
        f"受审文档：{review.document_filename}",
        f"审查编号：{review.id}",
        f"规则：{finding.rule_id} {finding.rule_name}",
        f"依据：{finding.law} {finding.article}",
        f"严重度：{SEVERITY_LABEL.get(finding.severity, finding.severity)}",
    ]
    if finding.decision_note:
        lines.append(f"复核意见：{finding.decision_note}")
    if quote:
        lines.append(f"证据：{quote}")
    if finding.suggestion:
        lines.append(f"整改建议：{finding.suggestion}")
    if note:
        lines.append(f"附加说明：{note}")
    return "\n".join(lines)[:DESCRIPTION_MAX]


async def _load_review(
    session: AsyncSession, tenant_id: str, review_id: str
) -> Review:
    review = await session.scalar(
        select(Review).where(Review.id == review_id, Review.tenant_id == tenant_id)
    )
    if review is None:
        raise NotFoundError("审查不存在")
    return review


async def create_from_findings(
    session: AsyncSession,
    *,
    tenant_id: str,
    review_id: str,
    finding_ids: list[str],
    actor_email: str,
    owner_email: str = "",
    due_at: datetime | None = None,
    note: str = "",
) -> dict:
    """按风险项批量建整改任务，返回逐条结果与汇总计数。"""
    review = await _load_review(session, tenant_id, review_id)
    if review.status != "completed":
        raise AppError("审查尚未完成，无法转整改")

    wanted = list(dict.fromkeys(finding_ids))
    findings = {
        item.id: item
        for item in await session.scalars(
            select(Finding).where(
                Finding.review_id == review.id,
                Finding.tenant_id == tenant_id,
                Finding.id.in_(wanted),
            )
        )
    }
    existing = {
        item.finding_id: item
        for item in await session.scalars(
            select(RemediationTask).where(
                RemediationTask.tenant_id == tenant_id,
                RemediationTask.source == "review",
                RemediationTask.source_id == review.id,
                RemediationTask.finding_id.in_(wanted),
            )
        )
    }

    items: list[dict] = []
    created = 0
    existing_count = 0
    skipped = 0
    for finding_id in wanted:
        finding = findings.get(finding_id)
        if finding is None:
            skipped += 1
            items.append(
                {
                    "finding_id": finding_id,
                    "result": "skipped",
                    "reason": "风险项不存在或已被重跑重建",
                }
            )
            continue
        if finding.status == "rejected":
            skipped += 1
            items.append(
                {
                    "finding_id": finding_id,
                    "rule_id": finding.rule_id,
                    "rule_name": finding.rule_name,
                    "result": "skipped",
                    "reason": "结论已驳回，不生成整改任务",
                }
            )
            continue
        if finding.status != "accepted":
            skipped += 1
            items.append(
                {
                    "finding_id": finding_id,
                    "rule_id": finding.rule_id,
                    "rule_name": finding.rule_name,
                    "result": "skipped",
                    "reason": "结论尚未复核采纳",
                }
            )
            continue
        task = existing.get(finding_id)
        if task is not None:
            existing_count += 1
            items.append(
                {
                    "finding_id": finding_id,
                    "rule_id": finding.rule_id,
                    "rule_name": finding.rule_name,
                    "task_id": task.id,
                    "status": task.status,
                    "result": "existing",
                    "reason": "该结论已有整改任务",
                }
            )
            continue

        task = await remediation_service.create_task(
            session,
            tenant_id=tenant_id,
            created_by=actor_email,
            title=f"{finding.rule_id} {finding.rule_name}"[:TITLE_MAX],
            source="review",
            source_id=review.id,
            finding_id=finding.id,
            severity=finding.severity,
            owner_email=owner_email,
            due_at=due_at,
            description=_description(review, finding, note),
        )
        created += 1
        items.append(
            {
                "finding_id": finding_id,
                "rule_id": finding.rule_id,
                "rule_name": finding.rule_name,
                "task_id": task.id,
                "status": task.status,
                "result": "created",
            }
        )

    return {
        "requested": len(wanted),
        "created": created,
        "existing": existing_count,
        "skipped": skipped,
        "items": items,
    }
