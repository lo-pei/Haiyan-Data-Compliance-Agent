from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from idca.domains.documents.service import DocumentService
from idca.platform.errors import AppError, NotFoundError
from idca.platform.models import Evidence, Finding, Review
from idca.rules.engine import SEVERITY_ORDER, RuleEngine, load_rules

DECISIONS = {"accepted", "rejected", "pending"}


def _sort_findings(review: Review) -> None:
    """按严重度、规则编号排序；关系加载顺序不可依赖，故在服务层统一处理。"""
    review.findings.sort(
        key=lambda finding: (SEVERITY_ORDER.get(finding.severity, 9), finding.rule_id)
    )


class ReviewService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _load(self, tenant_id: str, review_id: str) -> Review:
        statement = (
            select(Review)
            .options(selectinload(Review.findings).selectinload(Finding.evidences))
            .where(Review.id == review_id, Review.tenant_id == tenant_id)
        )
        review = await self.session.scalar(statement)
        if review is None:
            raise NotFoundError("审查任务不存在")
        _sort_findings(review)
        return review

    async def create(self, tenant_id: str, document_id: str, created_by: str) -> Review:
        document = await DocumentService(self.session).get(tenant_id, document_id)
        if document.status != "parsed":
            raise AppError("文档未完成解析，无法发起审查")
        if not document.segments:
            raise AppError("文档未切分出任何条款，无法发起审查")

        version, rules = load_rules()
        review = Review(
            tenant_id=tenant_id,
            document_id=document.id,
            document_filename=document.filename,
            status="running",
            rule_set_version=version,
            created_by=created_by,
        )
        self.session.add(review)
        await self.session.flush()

        hits = RuleEngine(rules).run(document.segments)
        for hit in hits:
            finding = Finding(
                tenant_id=tenant_id,
                review_id=review.id,
                rule_id=hit.rule.id,
                rule_name=hit.rule.name,
                category=hit.rule.category,
                severity=hit.rule.severity,
                law=hit.rule.law,
                article=hit.rule.article,
                source="rule",
                confidence=0.99,
                suggestion=hit.rule.suggestion,
                segment_index=hit.segment_index,
                char_start=hit.char_start,
                char_end=hit.char_end,
            )
            self.session.add(finding)
            await self.session.flush()
            self.session.add(
                Evidence(
                    tenant_id=tenant_id,
                    finding_id=finding.id,
                    quote=hit.quote,
                    char_start=hit.char_start,
                    char_end=hit.char_end,
                )
            )

        review.status = "completed"
        review.findings_count = len(hits)
        await self.session.commit()
        return await self._load(tenant_id, review.id)

    async def get(self, tenant_id: str, review_id: str) -> Review:
        return await self._load(tenant_id, review_id)

    async def decide(
        self,
        tenant_id: str,
        finding_id: str,
        decision: str,
        note: str,
        user_id: str,
    ) -> Finding:
        if decision not in DECISIONS:
            raise AppError(f"复核结论无效：{decision}")
        finding = await self.session.scalar(
            select(Finding)
            .options(selectinload(Finding.evidences))
            .where(Finding.id == finding_id, Finding.tenant_id == tenant_id)
        )
        if finding is None:
            raise NotFoundError("风险项不存在")

        finding.status = decision
        finding.decision_note = note
        finding.decided_by = user_id
        finding.decided_at = datetime.now(UTC)
        await self.session.commit()
        await self.session.refresh(finding)
        return finding

    async def list_reviews(
        self,
        tenant_id: str,
        limit: int = 20,
        offset: int = 0,
        document_id: str | None = None,
    ) -> list[Review]:
        statement = (
            select(Review)
            .options(selectinload(Review.findings).selectinload(Finding.evidences))
            .where(Review.tenant_id == tenant_id)
        )
        if document_id:
            statement = statement.where(Review.document_id == document_id)
        reviews = await self.session.scalars(
            statement.order_by(Review.created_at.desc()).limit(limit).offset(offset)
        )
        items = list(reviews)
        for review in items:
            _sort_findings(review)
        return items
