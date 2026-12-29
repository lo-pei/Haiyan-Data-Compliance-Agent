import asyncio
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from idca.domains.documents.service import DocumentService
from idca.domains.reviews.citations import (
    citation_comparison,
    load_rule_articles,
    snapshot_for_rule,
    utc_now_iso,
)
from idca.domains.reviews.report import TEMPLATES
from idca.knowledge.profile import build_trait_terms, is_coverage_gap, profile_text
from idca.llm.semantic import SemanticChannel, SemanticVerdict
from idca.platform.config import get_settings
from idca.platform.errors import AppError, NotFoundError
from idca.platform.models import (
    ArchiveDelivery,
    AuditLog,
    Document,
    Evidence,
    Finding,
    FindingDecision,
    RemediationTask,
    Review,
    ReviewJob,
)
from idca.rules.dsl import Rule
from idca.rules.engine import SEVERITY_ORDER, RuleEngine, RuleHit, load_rules

DECISIONS = {"accepted", "rejected", "pending"}
RULE_CONFIDENCE = 0.99
# 导出趋势的回看天数：含今天共 7 个自然日
EXPORT_TREND_DAYS = 7


@dataclass(slots=True)
class ReviewSummaryRow:
    """列表用轻量结构：不带 findings，只带统计。"""

    id: str
    document_id: str
    document_filename: str
    status: str
    rule_set_version: str
    semantic_status: str
    document_profile: dict
    error: str | None
    findings_count: int
    gap_count: int
    pending_count: int
    accepted_count: int
    rejected_count: int
    created_at: datetime
    job: ReviewJob | None = None


@dataclass(slots=True)
class MergedFinding:
    rule: Rule
    source: str
    confidence: float
    conflict: bool
    semantic_reason: str
    segment_index: int
    char_start: int
    char_end: int
    quote: str


@dataclass(slots=True)
class SegmentText:
    """送进线程的纯文本片段：不携带 ORM 实例，避免跨线程访问会话对象。"""

    index: int
    text: str
    char_start: int
    char_end: int


def _find_segment(segments: list[SegmentText], quote: str) -> SegmentText:
    if quote:
        for segment in segments:
            if quote in segment.text:
                return segment
    return segments[0]


def merge_channels(
    hits: list[RuleHit],
    verdicts: list[SemanticVerdict],
    rules: list[Rule],
    segments: list[SegmentText],
) -> list[MergedFinding]:
    """双通道合并。两路结论不一致时保留风险项并标记冲突，交由人工判断。"""
    rules_by_id = {rule.id: rule for rule in rules}
    verdict_by_rule = {verdict.rule_id: verdict for verdict in verdicts}
    hit_by_rule = {hit.rule.id: hit for hit in hits}
    merged: list[MergedFinding] = []

    for hit in hits:
        verdict = verdict_by_rule.get(hit.rule.id)
        if verdict is None:
            merged.append(
                MergedFinding(
                    hit.rule,
                    "rule",
                    RULE_CONFIDENCE,
                    False,
                    "",
                    hit.segment_index,
                    hit.char_start,
                    hit.char_end,
                    hit.quote,
                )
            )
        elif verdict.violated:
            merged.append(
                MergedFinding(
                    hit.rule,
                    "both",
                    max(RULE_CONFIDENCE, verdict.confidence),
                    False,
                    verdict.reason,
                    hit.segment_index,
                    hit.char_start,
                    hit.char_end,
                    verdict.quote or hit.quote,
                )
            )
        else:
            merged.append(
                MergedFinding(
                    hit.rule,
                    "rule",
                    RULE_CONFIDENCE,
                    True,
                    verdict.reason,
                    hit.segment_index,
                    hit.char_start,
                    hit.char_end,
                    hit.quote,
                )
            )

    for rule_id, verdict in verdict_by_rule.items():
        if not verdict.violated or rule_id in hit_by_rule:
            continue
        rule = rules_by_id.get(rule_id)
        if rule is None:
            continue
        segment = _find_segment(segments, verdict.quote)
        merged.append(
            MergedFinding(
                rule,
                "llm",
                verdict.confidence,
                True,
                verdict.reason,
                segment.index,
                segment.char_start,
                segment.char_end,
                verdict.quote or segment.text[:200],
            )
        )

    merged.sort(key=lambda item: (SEVERITY_ORDER.get(item.rule.severity, 9), item.rule.id))
    return merged


def _sort_findings(review: Review) -> None:
    """按严重度、规则编号排序；关系加载顺序不可依赖，故在服务层统一处理。"""
    review.findings.sort(
        key=lambda finding: (SEVERITY_ORDER.get(finding.severity, 9), finding.rule_id)
    )


def _as_utc(value: datetime) -> datetime:
    """SQLite 读回的时间不带时区，统一按 UTC 处理后才能做差。"""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class ReviewService:
    def __init__(
        self, session: AsyncSession, semantic: SemanticChannel | None = None
    ) -> None:
        self.session = session
        self.semantic = semantic

    async def _load(self, tenant_id: str, review_id: str) -> Review:
        statement = (
            select(Review)
            .options(selectinload(Review.findings).selectinload(Finding.evidences))
            .where(Review.id == review_id, Review.tenant_id == tenant_id)
            # 同一会话内先读过空的 findings，必须强制用库里的最新状态覆盖
            .execution_options(populate_existing=True)
        )
        review = await self.session.scalar(statement)
        if review is None:
            raise NotFoundError("审查任务不存在")
        _sort_findings(review)
        return review

    async def create(
        self, tenant_id: str, document_id: str, created_by: str, *, enqueue: bool = True
    ) -> Review:
        """落库并投递任务：审查与队列条目同一事务写入，由 worker 执行。

        `enqueue=False` 供测试等同步执行场景：不写队列，避免 worker 并发领取同一条审查。
        """
        document = await DocumentService(self.session).get(tenant_id, document_id)
        if document.status != "parsed":
            raise AppError("文档未完成解析，无法发起审查")
        if not document.segments:
            raise AppError("文档未切分出任何条款，无法发起审查")

        version, _ = load_rules()
        review = Review(
            tenant_id=tenant_id,
            document_id=document.id,
            document_filename=document.filename,
            status="running",
            rule_set_version=version,
            semantic_status="disabled",
            document_profile={},
            created_by=created_by,
        )
        self.session.add(review)
        await self.session.flush()
        # 与审查同一事务入队：避免出现「有审查、无任务」的孤儿记录
        if enqueue:
            self.session.add(
                ReviewJob(tenant_id=tenant_id, review_id=review.id, status="queued")
            )
        await self.session.commit()
        return await self._load(tenant_id, review.id)

    async def execute(self, tenant_id: str, review_id: str) -> Review:
        """执行审查。可被后台任务调用，异常由调用方负责置 failed。"""
        review = await self._load(tenant_id, review_id)
        job = await self.session.scalar(
            select(ReviewJob).where(ReviewJob.review_id == review.id)
        )
        # 重试的审查可能残留上次失败前的部分结论，先清空并提交，避免重复累积
        # 重跑会重建风险项：先记下旧 finding 的 id 与 rule_id，新结论落库后把历史结论重映射过去
        previous_findings = [
            (item.id, item.rule_id)
            for item in await self.session.scalars(
                select(Finding).where(Finding.review_id == review.id)
            )
        ]
        await self.session.execute(
            delete(Evidence).where(
                Evidence.finding_id.in_(
                    select(Finding.id).where(Finding.review_id == review.id)
                )
            )
        )
        await self.session.execute(delete(Finding).where(Finding.review_id == review.id))
        review.findings_count = 0
        if job is not None:
            job.progress = 10
        await self.session.commit()

        document = await DocumentService(self.session).get(tenant_id, review.document_id)
        if not document.segments:
            raise AppError("文档未切分出任何条款，无法发起审查")

        version, rules = load_rules()
        review.rule_set_version = version
        segments = [
            SegmentText(item.index, item.text, item.char_start, item.char_end)
            for item in document.segments
        ]
        full_text = "\n".join(segment.text for segment in segments)
        profile = profile_text(
            full_text,
            build_trait_terms(rules),
            declared_scope=document.declared_scope or "auto",
        )
        review.document_profile = profile.to_dict()
        if job is not None:
            job.progress = 25
            await self.session.commit()

        hits = await asyncio.to_thread(RuleEngine(rules).run, segments, profile.traits)
        # 引用快照在规则执行后立刻、按当时法规语料状态捕获（语义通道调用前固化），
        # 此后语料更新不改写历史依据。
        captured_at = utc_now_iso()
        articles_by_code = await load_rule_articles(self.session, rules)
        if job is not None:
            job.progress = 55
            await self.session.commit()

        verdicts: list[SemanticVerdict] = []
        if self.semantic is not None:
            review.semantic_status = "ok"
            # 先落模型与 Prompt 快照：调用失败时也能追溯「尝试了什么」
            review.semantic_model = self.semantic.model
            review.semantic_prompt_version = self.semantic.prompt_version
            try:
                verdicts = await self.semantic.evaluate(rules, full_text)
            except Exception:  # 模型不可用不影响规则结论，降级并记录
                review.semantic_status = "failed"
                verdicts = []

        if job is not None:
            job.progress = 85
            await self.session.commit()

        merged = merge_channels(hits, verdicts, rules, segments)
        new_by_rule: dict[str, str] = {}
        for item in merged:
            law_code, citation_snapshot = snapshot_for_rule(
                item.rule,
                document=document,
                rule_set_version=version,
                captured_at=captured_at,
                articles_by_code=articles_by_code,
            )
            finding = Finding(
                tenant_id=tenant_id,
                review_id=review.id,
                rule_id=item.rule.id,
                rule_name=item.rule.name,
                category=item.rule.category,
                severity=item.rule.severity,
                law=item.rule.law,
                article=item.rule.article,
                law_code=law_code,
                citation_snapshot=citation_snapshot,
                source=item.source,
                confidence=item.confidence,
                suggestion=item.rule.suggestion,
                conflict=item.conflict,
                semantic_reason=item.semantic_reason,
                segment_index=item.segment_index,
                char_start=item.char_start,
                char_end=item.char_end,
            )
            self.session.add(finding)
            await self.session.flush()
            new_by_rule[item.rule.id] = finding.id
            self.session.add(
                Evidence(
                    tenant_id=tenant_id,
                    finding_id=finding.id,
                    quote=item.quote,
                    char_start=item.char_start,
                    char_end=item.char_end,
                )
            )

        # 同一审查内 rule_id 唯一：按规则把历史结论指到重跑后的新风险项，恢复不再因重建失败
        for old_id, old_rule_id in previous_findings:
            new_finding_id = new_by_rule.get(old_rule_id)
            if new_finding_id is None or new_finding_id == old_id:
                continue
            await self.session.execute(
                update(FindingDecision)
                .where(
                    FindingDecision.review_id == review.id,
                    FindingDecision.finding_id == old_id,
                )
                .values(finding_id=new_finding_id)
            )

        review.status = "completed"
        review.findings_count = len(merged)
        review.error = None
        # 结论与任务终态同一事务写入：避免「审查已完成、任务仍显示执行中」的窗口
        if job is not None:
            job.status = "done"
            job.progress = 100
            job.error = None
            job.finished_at = datetime.now(UTC)
            # 结束即释放租约：此后旧执行实例的收尾不得再改动该行
            job.lease_owner = ""
            job.lease_expires_at = None
        await self.session.commit()
        return await self._load(tenant_id, review.id)

    async def get(self, tenant_id: str, review_id: str) -> Review:
        return await self._load(tenant_id, review_id)

    async def citation(
        self, tenant_id: str, review_id: str, finding_id: str
    ) -> dict:
        """单条结论的新旧引用对比：快照只读落库值，current 实时读取现行 LawArticle。"""
        review = await self._load(tenant_id, review_id)
        finding = next((item for item in review.findings if item.id == finding_id), None)
        if finding is None:
            raise NotFoundError("审查结论不存在")
        return await citation_comparison(self.session, finding)

    async def list_archive_deliveries(
        self,
        tenant_id: str,
        *,
        limit: int = 20,
        offset: int = 0,
        status: str | None = None,
    ) -> tuple[list[ArchiveDelivery], int]:
        """按租户查归档投递记录，时间倒序；`status` 可筛 success/failed。"""
        conditions = [ArchiveDelivery.tenant_id == tenant_id]
        if status:
            conditions.append(ArchiveDelivery.status == status)
        total = await self.session.scalar(
            select(func.count()).select_from(ArchiveDelivery).where(*conditions)
        )
        rows = await self.session.scalars(
            select(ArchiveDelivery)
            .where(*conditions)
            .order_by(ArchiveDelivery.created_at.desc(), ArchiveDelivery.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(rows), int(total or 0)

    async def stats(self, tenant_id: str) -> dict:
        """工作台进度看板：状态汇总、队列等待与近 1 小时吞吐。"""
        rows = await self.session.execute(
            select(Review.status, func.count())
            .where(Review.tenant_id == tenant_id)
            .group_by(Review.status)
        )
        counts = {status: int(count) for status, count in rows}
        documents = await self.session.scalar(
            select(func.count()).select_from(Document).where(Document.tenant_id == tenant_id)
        )
        queued = await self.session.scalar(
            select(func.count())
            .select_from(ReviewJob)
            .where(ReviewJob.tenant_id == tenant_id, ReviewJob.status == "queued")
        )
        # 整改回写：只统计由审查结论转出的任务（source=review），未关闭即视为进行中
        remediation_rows = await self.session.execute(
            select(RemediationTask.status, func.count())
            .where(
                RemediationTask.tenant_id == tenant_id,
                RemediationTask.source == "review",
            )
            .group_by(RemediationTask.status)
        )
        remediation_counts = {status: int(count) for status, count in remediation_rows}

        now = datetime.now(UTC)
        oldest = await self.session.scalar(
            select(func.min(ReviewJob.enqueued_at)).where(
                ReviewJob.tenant_id == tenant_id, ReviewJob.status == "queued"
            )
        )
        oldest_wait = (
            max(0, int((now - _as_utc(oldest)).total_seconds())) if oldest is not None else 0
        )

        # 平均等待取近 24 小时内被领取的任务，最多 200 条，避免全表扫描
        starts = await self.session.execute(
            select(ReviewJob.enqueued_at, ReviewJob.started_at)
            .where(
                ReviewJob.tenant_id == tenant_id,
                ReviewJob.started_at.is_not(None),
                ReviewJob.started_at >= now - timedelta(hours=24),
            )
            .order_by(ReviewJob.started_at.desc())
            .limit(200)
        )
        waits = [
            max(0.0, (_as_utc(started) - _as_utc(enqueued)).total_seconds())
            for enqueued, started in starts
        ]
        avg_wait = round(sum(waits) / len(waits), 1) if waits else 0.0

        finished = await self.session.scalar(
            select(func.count())
            .select_from(ReviewJob)
            .where(
                ReviewJob.tenant_id == tenant_id,
                ReviewJob.status == "done",
                ReviewJob.finished_at.is_not(None),
                ReviewJob.finished_at >= now - timedelta(hours=1),
            )
        )

        # 报告导出指标取审计流水：按模板统计近 24 小时，行数有限直接聚合
        exports = await self.session.execute(
            select(AuditLog.detail).where(
                AuditLog.tenant_id == tenant_id,
                AuditLog.event == "report_exported",
                AuditLog.created_at >= now - timedelta(hours=24),
            )
        )
        exports_by_template = {name: 0 for name in TEMPLATES}
        exports_total = 0
        for (detail,) in exports:
            exports_total += 1
            template = (detail or {}).get("template")
            if template in exports_by_template:
                exports_by_template[template] += 1

        # 趋势按服务器本地自然日分桶：页面时间也按本地展示，跨零点时才不会「少一天」
        today = now.astimezone().date()
        trend_start_date = today - timedelta(days=EXPORT_TREND_DAYS - 1)
        trend_start = datetime.combine(trend_start_date, datetime.min.time()).astimezone()
        stamps = await self.session.scalars(
            select(AuditLog.created_at).where(
                AuditLog.tenant_id == tenant_id,
                AuditLog.event == "report_exported",
                AuditLog.created_at >= trend_start,
            )
        )
        by_day = Counter(_as_utc(stamp).astimezone().date() for stamp in stamps)
        trend = [
            {"date": day.isoformat(), "count": by_day.get(day, 0)}
            for day in (
                trend_start_date + timedelta(days=offset)
                for offset in range(EXPORT_TREND_DAYS)
            )
        ]

        threshold = get_settings().report_export_alert_threshold
        export_alert = {
            "threshold": threshold,
            "count": exports_total,
            "triggered": threshold > 0 and exports_total >= threshold,
        }

        return {
            "total": sum(counts.values()),
            # 历史数据里 pending 与 running 都是「未完成」，看板合并展示
            "running": counts.get("running", 0) + counts.get("pending", 0),
            "queued": int(queued or 0),
            "completed": counts.get("completed", 0),
            "failed": counts.get("failed", 0),
            "documents": int(documents or 0),
            "avg_wait_seconds": avg_wait,
            "throughput_1h": int(finished or 0),
            "oldest_wait_seconds": oldest_wait,
            "remediation_total": sum(remediation_counts.values()),
            "remediation_open": sum(
                remediation_counts.get(status, 0)
                for status in ("open", "in_progress", "pending_review")
            ),
            "report_exports_24h": exports_total,
            "report_exports_by_template": exports_by_template,
            "report_exports_trend": trend,
            "report_export_alert": export_alert,
        }


    async def create_batch(
        self, tenant_id: str, document_ids: list[str], created_by: str
    ) -> tuple[list[dict], list[dict]]:
        """批量发起审查：逐条落库入队，单条失败只跳过并给出原因。"""
        created: list[dict] = []
        skipped: list[dict] = []
        seen: set[str] = set()
        for document_id in document_ids:
            if document_id in seen:
                continue
            seen.add(document_id)
            try:
                review = await self.create(tenant_id, document_id, created_by)
            except AppError as exc:
                skipped.append({"document_id": document_id, "reason": exc.message})
                continue
            created.append(
                {
                    "id": review.id,
                    "document_id": review.document_id,
                    "document_filename": review.document_filename,
                    "status": review.status,
                }
            )
        return created, skipped

    async def decide(
        self,
        tenant_id: str,
        finding_id: str,
        decision: str,
        note: str,
        user_id: str,
        user_email: str = "",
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
        now = datetime.now(UTC)
        finding.decided_at = now
        # 历史只追加不覆盖：同一风险项被反复复核时保留完整轨迹
        # 显式写入微秒级时间，避免 SQLite 服务端默认值只到秒、同秒两条无法稳定排序
        self.session.add(
            FindingDecision(
                tenant_id=tenant_id,
                review_id=finding.review_id,
                finding_id=finding.id,
                rule_id=finding.rule_id,
                rule_name=finding.rule_name,
                decision=decision,
                note=note,
                actor_id=user_id,
                actor_email=user_email,
                created_at=now,
            )
        )
        await self.session.commit()
        await self.session.refresh(finding)
        return finding

    async def decide_many(
        self,
        tenant_id: str,
        review_id: str,
        finding_ids: list[str],
        decision: str,
        note: str,
        user_id: str,
        user_email: str = "",
    ) -> Review:
        """一次复核同一审查下的多条风险项，返回刷新后的审查详情。

        任一条不属于该租户或该审查即整体拒绝，避免「部分成功」让前端状态难以判断。
        每条风险项各写一行历史，批量操作也能按条追溯。
        """
        if decision not in DECISIONS:
            raise AppError(f"复核结论无效：{decision}")
        unique_ids = list(dict.fromkeys(finding_ids))
        if not unique_ids:
            raise AppError("请选择至少一条风险项")

        review = await self._load(tenant_id, review_id)
        matched = list(
            await self.session.scalars(
                select(Finding).where(
                    Finding.tenant_id == tenant_id,
                    Finding.review_id == review.id,
                    Finding.id.in_(unique_ids),
                )
            )
        )
        if len(matched) != len(unique_ids):
            raise NotFoundError("部分风险项不存在或不属于该审查")

        now = datetime.now(UTC)
        for finding in matched:
            finding.status = decision
            finding.decision_note = note
            finding.decided_by = user_id
            finding.decided_at = now
            self.session.add(
                FindingDecision(
                    tenant_id=tenant_id,
                    review_id=review.id,
                    finding_id=finding.id,
                    rule_id=finding.rule_id,
                    rule_name=finding.rule_name,
                    decision=decision,
                    note=note,
                    actor_id=user_id,
                    actor_email=user_email,
                    created_at=now,
                )
            )
        await self.session.commit()
        return await self._load(tenant_id, review.id)

    async def list_decisions(
        self,
        tenant_id: str,
        review_id: str,
        *,
        limit: int = 50,
        offset: int = 0,
        decision: str | None = None,
        actor: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> tuple[list[FindingDecision], int]:
        """按审查查复核历史，时间倒序；审查不存在或跨租户直接 404。"""
        owned = await self.session.scalar(
            select(Review.id).where(
                Review.id == review_id, Review.tenant_id == tenant_id
            )
        )
        if owned is None:
            raise NotFoundError("审查任务不存在")
        conditions = [
            FindingDecision.tenant_id == tenant_id,
            FindingDecision.review_id == review_id,
        ]
        if decision:
            conditions.append(FindingDecision.decision == decision)
        if actor:
            conditions.append(FindingDecision.actor_email == actor)
        if since is not None:
            conditions.append(FindingDecision.created_at >= since)
        if until is not None:
            conditions.append(FindingDecision.created_at <= until)
        total = await self.session.scalar(
            select(func.count()).select_from(FindingDecision).where(*conditions)
        )
        rows = await self.session.scalars(
            select(FindingDecision)
            .where(*conditions)
            .order_by(FindingDecision.created_at.desc(), FindingDecision.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(rows), int(total or 0)

    async def restore_decision(
        self,
        tenant_id: str,
        review_id: str,
        decision_id: str,
        user_id: str,
        user_email: str = "",
    ) -> Review:
        """把某条历史结论恢复为当前状态：按原结论再写一行历史，不删除既有记录。"""
        review = await self._load(tenant_id, review_id)
        decision = await self.session.scalar(
            select(FindingDecision).where(
                FindingDecision.id == decision_id,
                FindingDecision.review_id == review.id,
                FindingDecision.tenant_id == tenant_id,
            )
        )
        if decision is None:
            raise NotFoundError("复核记录不存在")
        finding = next(
            (item for item in review.findings if item.id == decision.finding_id), None
        )
        if finding is None:
            raise AppError("该风险项已因重跑被重建，无法恢复历史结论")

        now = datetime.now(UTC)
        finding.status = decision.decision
        finding.decision_note = decision.note
        finding.decided_by = user_id
        finding.decided_at = now
        self.session.add(
            FindingDecision(
                tenant_id=tenant_id,
                review_id=review.id,
                finding_id=finding.id,
                rule_id=finding.rule_id,
                rule_name=finding.rule_name,
                decision=decision.decision,
                note=decision.note,
                actor_id=user_id,
                actor_email=user_email,
                restored_from=decision.id,
                created_at=now,
            )
        )
        await self.session.commit()
        return await self._load(tenant_id, review.id)

    async def restore_decisions_batch(
        self,
        tenant_id: str,
        review_id: str,
        decision_ids: list[str],
        user_id: str,
        user_email: str = "",
    ) -> Review:
        """批量恢复历史结论：整批校验后逐条重写并各追加一行恢复记录。

        任一记录不存在（含跨审查/跨租户）→ 404；任一目标风险项已被重跑重建 →
        `AppError` 且不落任何更改（先整批校验、后写入，一次提交）。同一风险项的
        多个历史按传入顺序依次应用（最后一条生效）。
        """
        review = await self._load(tenant_id, review_id)
        wanted = list(dict.fromkeys(decision_ids))
        rows = list(
            await self.session.scalars(
                select(FindingDecision).where(
                    FindingDecision.id.in_(wanted),
                    FindingDecision.review_id == review.id,
                    FindingDecision.tenant_id == tenant_id,
                )
            )
        )
        by_id = {item.id: item for item in rows}
        if len(by_id) != len(wanted):
            raise NotFoundError("复核记录不存在")
        findings = {item.id: item for item in review.findings}
        if any(by_id[decision_id].finding_id not in findings for decision_id in wanted):
            raise AppError("部分风险项已因重跑被重建，无法恢复历史结论")

        now = datetime.now(UTC)
        for decision_id in wanted:
            decision = by_id[decision_id]
            finding = findings[decision.finding_id]
            finding.status = decision.decision
            finding.decision_note = decision.note
            finding.decided_by = user_id
            finding.decided_at = now
            self.session.add(
                FindingDecision(
                    tenant_id=tenant_id,
                    review_id=review.id,
                    finding_id=finding.id,
                    rule_id=finding.rule_id,
                    rule_name=finding.rule_name,
                    decision=decision.decision,
                    note=decision.note,
                    actor_id=user_id,
                    actor_email=user_email,
                    restored_from=decision.id,
                    created_at=now,
                )
            )
        await self.session.commit()
        return await self._load(tenant_id, review.id)

    async def retry(self, tenant_id: str, review_id: str) -> Review:
        """重试失败的审查：清空错误、任务重新入队，由 worker 再次领取。"""
        review = await self._load(tenant_id, review_id)
        if review.status != "failed":
            raise AppError("只有失败的审查可以重试")
        job = await self.session.scalar(
            select(ReviewJob).where(ReviewJob.review_id == review.id)
        )
        now = datetime.now(UTC)
        if job is None:
            self.session.add(
                ReviewJob(
                    tenant_id=tenant_id,
                    review_id=review.id,
                    status="queued",
                    enqueued_at=now,
                )
            )
        else:
            job.status = "queued"
            job.error = None
            job.progress = 0
            job.enqueued_at = now
            # 手动重试忽略自动退避的等待时间，立即回到可领取状态
            job.next_run_at = None
            job.started_at = None
            job.finished_at = None
            # 重新入队的任务不再持有任何实例的租约
            job.lease_owner = ""
            job.lease_expires_at = None
        review.status = "running"
        review.error = None
        await self.session.commit()
        return await self._load(tenant_id, review.id)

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

    async def list_review_summaries(
        self,
        tenant_id: str,
        limit: int = 20,
        offset: int = 0,
        document_id: str | None = None,
        status: str | None = None,
        keyword: str | None = None,
    ) -> tuple[list[ReviewSummaryRow], int]:
        """轻量列表：不加载 findings，统计走一次分组查询。"""
        conditions = [Review.tenant_id == tenant_id]
        if document_id:
            conditions.append(Review.document_id == document_id)
        if status:
            conditions.append(Review.status == status)
        cleaned = (keyword or "").strip()
        if cleaned:
            conditions.append(Review.document_filename.ilike(f"%{cleaned}%"))

        total = await self.session.scalar(
            select(func.count()).select_from(Review).where(*conditions)
        )
        reviews = list(
            await self.session.scalars(
                select(Review)
                .where(*conditions)
                .order_by(Review.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
        )

        counts: dict[str, dict[str, int]] = {}
        gap_counts: dict[str, int] = {}
        if reviews:
            profiles = {review.id: review.document_profile or {} for review in reviews}
            rows = await self.session.execute(
                select(
                    Finding.review_id, Finding.category, Finding.status, func.count()
                )
                .where(Finding.review_id.in_([review.id for review in reviews]))
                .group_by(Finding.review_id, Finding.category, Finding.status)
            )
            for review_id, category, status, amount in rows:
                by_status = counts.setdefault(review_id, {})
                by_status[status] = by_status.get(status, 0) + amount
                if is_coverage_gap(category, profiles[review_id]):
                    gap_counts[review_id] = gap_counts.get(review_id, 0) + amount

        items = [
            ReviewSummaryRow(
                id=review.id,
                document_id=review.document_id,
                document_filename=review.document_filename,
                status=review.status,
                rule_set_version=review.rule_set_version,
                semantic_status=review.semantic_status,
                document_profile=review.document_profile or {},
                error=review.error,
                findings_count=sum(counts.get(review.id, {}).values()),
                gap_count=gap_counts.get(review.id, 0),
                pending_count=counts.get(review.id, {}).get("pending", 0),
                accepted_count=counts.get(review.id, {}).get("accepted", 0),
                rejected_count=counts.get(review.id, {}).get("rejected", 0),
                created_at=review.created_at,
                job=review.job,
            )
            for review in reviews
        ]
        return items, int(total or 0)
