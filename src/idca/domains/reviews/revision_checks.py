"""修订稿复查：把整改任务、原审查与修订稿的新审查关联起来，
按原问题逐项输出比对线索，并允许人工一次性确认，**不自动结案**。

- 新审查由前端复用现有 uploadDocument + createReview 流程产生，本模块不执行
  规则、不创建审查；
- 只新增/读取 `revision_checks` 关联记录，创建或查询都不会改写整改任务、
  原 findings / 决策或审查状态；
- 比较结果不落库，按新审查的实时状态读时派生：
  completed → ready 并计算 comparison；failed → new_review_failed；
  其余（排队/运行中）→ pending；
- 同一 (tenant, task, new_review) 唯一，重复提交幂等返回已有记录。
- 人工确认（第二阶段）只在复查行上写入 confirmed_* 字段：仅 ready 可确认、
   一次性不可覆盖；确认写入不改整改任务、验收字段或原 finding 决策。
- 整单确认的更正（第四阶段）只针对已确认且仍 ready 的复查：追加一条
   `revision_check_amendments` 记录（保留更正前结论/意见与更正理由），并把
  confirmed_* 更新为当前有效确认；不删除历史，也不改任务或原 finding。
- 逐项人工处置（第三阶段）只针对原审查的旧问题逐条保存结论与说明；仅 ready
   且未整单确认时可写/可清，整单确认后只读；不改整单确认、任务、finding 或审查。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from difflib import SequenceMatcher

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.reviews.service import ReviewService
from idca.platform.errors import AppError, NotFoundError
from idca.platform.models import (
    Finding,
    RemediationTask,
    Review,
    RevisionCheck,
    RevisionCheckAmendment,
    RevisionFindingDisposition,
)
from idca.rules.engine import load_rules

OUTCOME_STILL_PRESENT = "still_present"
OUTCOME_POSSIBLY_RESOLVED = "possibly_resolved"
OUTCOME_RULE_UNAVAILABLE = "rule_unavailable"

LABEL_STILL_PRESENT = "仍需处理（新稿再次命中）"
LABEL_POSSIBLY_RESOLVED = "未再次命中（可能已解决或材料不足，需人工确认）"
LABEL_RULE_UNAVAILABLE = "旧规则不可用（无法确认）"

NOTE_STILL_PRESENT = (
    "修订稿再次命中同一规则，仍需处理；请人工复核该问题是否已整改。"
)
NOTE_POSSIBLY_RESOLVED = (
    "修订稿未再次命中该规则：可能是问题已解决，也可能是材料不足、章节被删除或"
    "解析失败。未命中不能自动结案，需人工确认后再更新整改状态。"
)
NOTE_RULE_UNAVAILABLE = (
    "该旧规则已不在当前内置规则集中，无法确认修订稿是否仍存在该问题，需人工复核。"
)

READY_MESSAGE = "修订稿审查已完成，已生成逐项比对线索；不能自动结案，需人工确认。"
PENDING_MESSAGE = "修订稿审查尚未完成，请等待审查完成后再查看比较结果。"
FAILED_MESSAGE = "修订稿审查失败，材料不足，无法比较"

DISCLAIMER = (
    "未再次命中只是复查线索：删除章节、解析失败、材料缺失或规则变化都可能导致"
    "未命中，不能自动结案，需人工确认后再更新整改状态。"
)

# 人工确认结论：固定取值与固定标签（接口与报告共用）
DECISION_RESOLVED = "resolved"
DECISION_STILL_OPEN = "still_open"
DECISION_INSUFFICIENT = "insufficient"
CONFIRMATION_DECISIONS: tuple[str, ...] = (
    DECISION_RESOLVED,
    DECISION_STILL_OPEN,
    DECISION_INSUFFICIENT,
)
DECISION_LABELS: dict[str, str] = {
    DECISION_RESOLVED: "确认已整改",
    DECISION_STILL_OPEN: "仍需处理",
    DECISION_INSUFFICIENT: "材料不足，无法确认",
}
CONFIRMATION_NOTE_MAX = 2000

CONFIRM_PENDING_MESSAGE = "修订稿审查尚未完成，不能人工确认，请等待审查完成后再确认。"
CONFIRM_FAILED_MESSAGE = "修订稿审查失败，不能人工确认。"
CONFIRM_ALREADY_MESSAGE = "该修订稿复查已人工确认，不能重复确认。"
CONFIRM_EMPTY_NOTE_MESSAGE = "确认意见不能为空"
CONFIRM_NOTE_TOO_LONG_MESSAGE = f"确认意见不能超过 {CONFIRMATION_NOTE_MAX} 字"

AMEND_REASON_MAX = 500
AMEND_UNCONFIRMED_MESSAGE = "该修订稿复查尚未人工确认，不能更正。"
AMEND_PENDING_MESSAGE = "修订稿审查尚未完成，不能更正人工确认，请等待审查完成后再操作。"
AMEND_FAILED_MESSAGE = "修订稿审查失败，不能更正人工确认。"
AMEND_REASON_REQUIRED_MESSAGE = "更正理由不能为空"
AMEND_REASON_TOO_LONG_MESSAGE = f"更正理由不能超过 {AMEND_REASON_MAX} 字"

DISPOSITION_NOTE_MAX = 1000
DISPOSITION_DECISION_MESSAGE = "逐项处置结论不合法"
DISPOSITION_NOTE_TOO_LONG_MESSAGE = f"处置说明不能超过 {DISPOSITION_NOTE_MAX} 字"
DISPOSITION_PENDING_MESSAGE = (
    "修订稿审查尚未完成，不能填写逐项处置，请等待审查完成后再操作。"
)
DISPOSITION_FAILED_MESSAGE = "修订稿审查失败，不能填写逐项处置。"
DISPOSITION_CONFIRMED_MESSAGE = "该修订稿复查已人工确认，逐项处置不可修改"

# 证据相似度只看归一化后的前若干字符，避免超长片段拖慢逐项匹配
QUOTE_COMPARE_LIMIT = 400


class RevisionCheckConflictError(AppError):
    """修订稿复查状态冲突：新审查未完成/失败或已确认时不可再次确认（409）。"""

    code = 1015
    status_code = 409
    message = "修订稿复查当前状态不能人工确认"


@dataclass(frozen=True)
class RevisionConfirmation:
    """一次人工确认的读模型（由 RevisionCheck 的 confirmed_* 字段派生）。"""

    decision: str
    decision_label: str
    note: str
    confirmed_by: str
    confirmed_at: datetime

    def as_dict(self) -> dict:
        return {
            "decision": self.decision,
            "decision_label": self.decision_label,
            "note": self.note,
            "confirmed_by": self.confirmed_by,
            "confirmed_at": self.confirmed_at,
        }


def confirmation_payload(check: RevisionCheck) -> dict:
    """已确认 → confirmation 字典；未确认 → 空字典（由调用方转 None）。"""
    decision = (check.confirmed_decision or "").strip()
    if not decision:
        return {}
    confirmed_at = check.confirmed_at or check.created_at
    return RevisionConfirmation(
        decision=decision,
        decision_label=DECISION_LABELS.get(decision, decision),
        note=check.confirmed_note or "",
        confirmed_by=check.confirmed_by or "",
        confirmed_at=_as_utc(confirmed_at),
    ).as_dict()


def disposition_payload(row: RevisionFindingDisposition) -> dict:
    """单条逐项处置的读模型：标签固定，时间统一标记为 UTC。"""
    decision = (row.decision or "").strip()
    return {
        "finding_id": row.finding_id,
        "decision": decision,
        "decision_label": DECISION_LABELS.get(decision, decision),
        "note": row.note or "",
        "decided_by": row.decided_by or "",
        "decided_at": _as_utc(row.decided_at or row.created_at),
    }


def amendment_payload(row: RevisionCheckAmendment) -> dict:
    """单条整单确认更正的读模型：前后结论都带固定标签，时间统一为 UTC。"""
    previous = (row.previous_decision or "").strip()
    decision = (row.decision or "").strip()
    return {
        "id": row.id,
        "previous_decision": previous,
        "previous_decision_label": DECISION_LABELS.get(previous, previous),
        "previous_note": row.previous_note or "",
        "decision": decision,
        "decision_label": DECISION_LABELS.get(decision, decision),
        "note": row.note or "",
        "reason": row.reason or "",
        "amended_by": row.amended_by or "",
        "created_at": _as_utc(row.created_at),
    }


def _normalize_quote(text: str) -> str:
    """去掉空白并忽略大小写，避免换行/空格差异影响证据配对。"""
    return "".join((text or "").split()).lower()


def _evidence_quote(finding: Finding) -> str:
    """取该 finding 的首条 Evidence.quote；没有证据时为空串。"""
    evidences = getattr(finding, "evidences", None) or []
    if not evidences:
        return ""
    return getattr(evidences[0], "quote", "") or ""


def _quote_similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    return SequenceMatcher(
        None, left[:QUOTE_COMPARE_LIMIT], right[:QUOTE_COMPARE_LIMIT]
    ).ratio()


def _review_info(review: Review) -> dict:
    return {
        "id": review.id,
        "document_filename": review.document_filename or "",
        "status": review.status,
        "rule_set_version": review.rule_set_version or "",
    }


def _as_utc(value: datetime) -> datetime:
    """SQLite 读回的时间不带时区，统一按 UTC 标记，保证创建与查询输出一致。"""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _original_finding(finding: Finding, task_finding_id: str) -> dict:
    return {
        "finding_id": finding.id,
        "rule_id": finding.rule_id,
        "rule_name": finding.rule_name or "",
        "category": finding.category or "",
        "severity": finding.severity,
        "law": finding.law or "",
        "article": finding.article or "",
        "law_code": finding.law_code or "",
        "status": finding.status,
        "decision_note": finding.decision_note or "",
        "evidence_quote": _evidence_quote(finding),
        "segment_index": finding.segment_index,
        "is_task_finding": finding.id == task_finding_id,
    }


def _new_finding(finding: Finding) -> dict:
    return {
        "finding_id": finding.id,
        "rule_id": finding.rule_id,
        "rule_name": finding.rule_name or "",
        "category": finding.category or "",
        "severity": finding.severity,
        "law": finding.law or "",
        "article": finding.article or "",
        "evidence_quote": _evidence_quote(finding),
        "segment_index": finding.segment_index,
    }


def _pick_match(
    old_quote: str, candidates: list[tuple[int, Finding]]
) -> tuple[int, Finding]:
    """在尚未消耗的同规则新 finding 中挑一条，返回 (新审查内下标, finding)。

    优先证据完全一致；否则取 quote 相似度最高者（含相同规则的多条出现时按
    一对一消耗）；证据均为空或相似度并列时退回新审查顺序的第一条，保持稳定。
    """
    target = _normalize_quote(old_quote)
    best = candidates[0]
    best_ratio = -1.0
    for candidate in candidates:
        ratio = _quote_similarity(target, _normalize_quote(_evidence_quote(candidate[1])))
        if ratio > best_ratio:
            best_ratio = ratio
            best = candidate
    return best


def build_comparison(
    original: Review, new: Review, task_finding_id: str = ""
) -> dict:
    """按原问题逐项比较两份审查的 findings（只读、纯计算）。

    传入的 `original.findings` / `new.findings` 应已按审查详情既有顺序
    （severity、rule_id）排好（`ReviewService.get` 会统一排序）。
    """
    _, rules = load_rules()
    current_rule_ids = {rule.id for rule in rules}

    new_items = list(new.findings)
    consumed: set[int] = set()
    old_results: list[dict] = []
    still_present = 0
    possibly_resolved = 0
    rule_unavailable = 0

    for finding in original.findings:
        original_payload = _original_finding(finding, task_finding_id)
        if finding.rule_id not in current_rule_ids:
            rule_unavailable += 1
            old_results.append(
                {
                    "original": original_payload,
                    "outcome": OUTCOME_RULE_UNAVAILABLE,
                    "outcome_label": LABEL_RULE_UNAVAILABLE,
                    "note": NOTE_RULE_UNAVAILABLE,
                    "matched": None,
                }
            )
            continue

        candidates = [
            (index, item)
            for index, item in enumerate(new_items)
            if index not in consumed and item.rule_id == finding.rule_id
        ]
        if candidates:
            index, matched_finding = _pick_match(
                _evidence_quote(finding), candidates
            )
            consumed.add(index)
            still_present += 1
            old_results.append(
                {
                    "original": original_payload,
                    "outcome": OUTCOME_STILL_PRESENT,
                    "outcome_label": LABEL_STILL_PRESENT,
                    "note": NOTE_STILL_PRESENT,
                    "matched": _new_finding(matched_finding),
                }
            )
            continue

        possibly_resolved += 1
        old_results.append(
            {
                "original": original_payload,
                "outcome": OUTCOME_POSSIBLY_RESOLVED,
                "outcome_label": LABEL_POSSIBLY_RESOLVED,
                "note": NOTE_POSSIBLY_RESOLVED,
                "matched": None,
            }
        )

    unmatched = [
        _new_finding(item)
        for index, item in enumerate(new_items)
        if index not in consumed
    ]

    original_version = original.rule_set_version or ""
    new_version = new.rule_set_version or ""
    rule_set_changed = original_version != new_version
    warning = (
        f"两次审查的规则集版本不同：{original_version} → {new_version}，"
        "旧问题变化可能来自规则变化或文档修改，需人工判断。"
        if rule_set_changed
        else ""
    )

    return {
        "rule_set_changed": rule_set_changed,
        "rule_set_warning": warning,
        "summary": {
            "original_total": len(old_results),
            "still_present": still_present,
            "possibly_resolved": possibly_resolved,
            "rule_unavailable": rule_unavailable,
            "new_total": len(unmatched),
        },
        "old_findings": old_results,
        "new_findings": unmatched,
        "disclaimer": DISCLAIMER,
    }


def derive_status(
    original: Review, new: Review, task_finding_id: str = ""
) -> tuple[str, str, dict | None]:
    """按新审查实时状态派生复查状态、提示语与比较结果。"""
    if new.status == "completed":
        return (
            "ready",
            READY_MESSAGE,
            build_comparison(original, new, task_finding_id),
        )
    if new.status == "failed":
        return "new_review_failed", FAILED_MESSAGE, None
    return "pending", PENDING_MESSAGE, None


class RevisionCheckService:
    """修订稿复查关联与只读比较。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _get_task(self, tenant_id: str, task_id: str) -> RemediationTask:
        task = await self.session.scalar(
            select(RemediationTask).where(
                RemediationTask.id == task_id,
                RemediationTask.tenant_id == tenant_id,
            )
        )
        if task is None:
            raise NotFoundError("整改任务不存在")
        return task

    async def _review_status(self, tenant_id: str, review_id: str) -> str | None:
        return await self.session.scalar(
            select(Review.status).where(
                Review.id == review_id, Review.tenant_id == tenant_id
            )
        )

    async def _existing(
        self, tenant_id: str, task_id: str, new_review_id: str
    ) -> RevisionCheck | None:
        return await self.session.scalar(
            select(RevisionCheck).where(
                RevisionCheck.tenant_id == tenant_id,
                RevisionCheck.task_id == task_id,
                RevisionCheck.new_review_id == new_review_id,
            )
        )

    async def create(
        self,
        *,
        tenant_id: str,
        task_id: str,
        new_review_id: str,
        created_by: str,
    ) -> tuple[RevisionCheck, bool]:
        """创建或幂等返回修订稿复查关联；返回 (check, 是否本次新建)。"""
        task = await self._get_task(tenant_id, task_id)
        if task.source != "review" or not task.source_id:
            raise AppError("只有来源为审查的整改任务才能创建修订稿复查")
        # 先取出 id：唯一约束冲突回滚后 ORM 实例会过期，不能再同步读属性
        task_ref_id = task.id
        original_review_id = task.source_id
        original_status = await self._review_status(tenant_id, original_review_id)
        if original_status is None:
            raise NotFoundError("原审查不存在")
        if original_status != "completed":
            raise AppError("原审查尚未完成，无法创建修订稿复查")

        existing = await self._existing(tenant_id, task_ref_id, new_review_id)
        if existing is not None:
            return existing, False

        if new_review_id == original_review_id:
            raise AppError("新审查不能与原审查相同")
        new_status = await self._review_status(tenant_id, new_review_id)
        if new_status is None:
            raise NotFoundError("修订稿审查不存在")

        check = RevisionCheck(
            tenant_id=tenant_id,
            task_id=task_ref_id,
            original_review_id=original_review_id,
            new_review_id=new_review_id,
            created_by=created_by,
            # 显式写微秒：SQLite 的 CURRENT_TIMESTAMP 只到秒，同秒内多条会无法稳定倒序
            created_at=datetime.now(UTC),
        )
        self.session.add(check)
        try:
            await self.session.commit()
        except IntegrityError:
            # 并发重复提交：唯一约束只放行一条，回滚后返回已落库的那条
            await self.session.rollback()
            existing = await self._existing(tenant_id, task_ref_id, new_review_id)
            if existing is None:
                raise AppError("修订稿复查创建冲突，请重试") from None
            return existing, False
        return check, True

    async def get(self, tenant_id: str, check_id: str) -> RevisionCheck:
        check = await self.session.scalar(
            select(RevisionCheck).where(
                RevisionCheck.id == check_id,
                RevisionCheck.tenant_id == tenant_id,
            )
        )
        if check is None:
            raise NotFoundError("修订稿复查记录不存在")
        return check

    async def confirm(
        self,
        *,
        tenant_id: str,
        check_id: str,
        decision: str,
        note: str,
        confirmed_by: str,
    ) -> RevisionCheck:
        """人工确认一条修订稿复查：仅 ready 可确认，一次性写入且不覆盖。

        只更新 revision_checks 自身的 confirmed_* 字段；不改整改任务状态或
        验收字段、原 finding 决策/意见、新审查状态或复查关联。
        """
        if decision not in DECISION_LABELS:
            raise AppError("人工确认结论不合法")
        text = (note or "").strip()
        if not text:
            raise AppError(CONFIRM_EMPTY_NOTE_MESSAGE)
        if len(text) > CONFIRMATION_NOTE_MAX:
            raise AppError(CONFIRM_NOTE_TOO_LONG_MESSAGE)

        check = await self.get(tenant_id, check_id)
        task = await self._get_task(tenant_id, check.task_id)
        reviews = ReviewService(self.session)
        original = await reviews.get(tenant_id, check.original_review_id)
        new = await reviews.get(tenant_id, check.new_review_id)
        status, _, _ = derive_status(original, new, task.finding_id or "")
        if status == "pending":
            raise RevisionCheckConflictError(CONFIRM_PENDING_MESSAGE)
        if status != "ready":
            raise RevisionCheckConflictError(CONFIRM_FAILED_MESSAGE)
        if (check.confirmed_decision or "").strip():
            raise RevisionCheckConflictError(CONFIRM_ALREADY_MESSAGE)

        # 条件更新兜底一次性语义：并发重复确认时只有一条能把空结论写成结果
        result = await self.session.execute(
            update(RevisionCheck)
            .where(
                RevisionCheck.id == check.id,
                RevisionCheck.tenant_id == tenant_id,
                RevisionCheck.confirmed_decision == "",
            )
            .values(
                confirmed_decision=decision,
                confirmed_note=text,
                confirmed_by=confirmed_by,
                confirmed_at=datetime.now(UTC),
            )
        )
        if result.rowcount != 1:
            await self.session.rollback()
            fresh = await self.get(tenant_id, check_id)
            if (fresh.confirmed_decision or "").strip():
                raise RevisionCheckConflictError(CONFIRM_ALREADY_MESSAGE)
            raise RevisionCheckConflictError()
        await self.session.commit()
        await self.session.refresh(check)
        return check

    async def amend(
        self,
        *,
        tenant_id: str,
        check_id: str,
        decision: str,
        note: str,
        reason: str,
        amended_by: str,
    ) -> tuple[RevisionCheck, RevisionCheckAmendment]:
        """追加式更正已保存的整单人工确认；不删除历史，不改任务/finding/审查。

        仅「已确认且新审查当前 ready」的复查可更正；追加一条更正记录并同步更新
        revision_checks.confirmed_* 为当前有效确认。未确认、审查未完成/失败 → 409；
        结论不合法、意见或理由为空/超长 → 422（由 AppError 层处理）。
        """
        if decision not in DECISION_LABELS:
            raise AppError("人工确认结论不合法")
        text = (note or "").strip()
        if not text:
            raise AppError(CONFIRM_EMPTY_NOTE_MESSAGE)
        if len(text) > CONFIRMATION_NOTE_MAX:
            raise AppError(CONFIRM_NOTE_TOO_LONG_MESSAGE)
        why = (reason or "").strip()
        if not why:
            raise AppError(AMEND_REASON_REQUIRED_MESSAGE)
        if len(why) > AMEND_REASON_MAX:
            raise AppError(AMEND_REASON_TOO_LONG_MESSAGE)

        check = await self.get(tenant_id, check_id)
        previous_decision = (check.confirmed_decision or "").strip()
        if not previous_decision:
            raise RevisionCheckConflictError(AMEND_UNCONFIRMED_MESSAGE)
        task = await self._get_task(tenant_id, check.task_id)
        reviews = ReviewService(self.session)
        original = await reviews.get(tenant_id, check.original_review_id)
        new = await reviews.get(tenant_id, check.new_review_id)
        status, _, _ = derive_status(original, new, task.finding_id or "")
        if status == "pending":
            raise RevisionCheckConflictError(AMEND_PENDING_MESSAGE)
        if status != "ready":
            raise RevisionCheckConflictError(AMEND_FAILED_MESSAGE)

        now = datetime.now(UTC)
        amendment = RevisionCheckAmendment(
            tenant_id=tenant_id,
            revision_check_id=check.id,
            previous_decision=previous_decision,
            previous_note=check.confirmed_note or "",
            decision=decision,
            note=text,
            reason=why,
            amended_by=amended_by,
            created_at=now,
        )
        self.session.add(amendment)
        check.confirmed_decision = decision
        check.confirmed_note = text
        check.confirmed_by = amended_by
        check.confirmed_at = now
        await self.session.commit()
        await self.session.refresh(check)
        await self.session.refresh(amendment)
        return check, amendment

    async def _disposition(
        self, tenant_id: str, check_id: str, finding_id: str
    ) -> RevisionFindingDisposition | None:
        return await self.session.scalar(
            select(RevisionFindingDisposition).where(
                RevisionFindingDisposition.tenant_id == tenant_id,
                RevisionFindingDisposition.revision_check_id == check_id,
                RevisionFindingDisposition.finding_id == finding_id,
            )
        )

    async def _writable_check(
        self, tenant_id: str, check_id: str, finding_id: str
    ) -> RevisionCheck:
        """逐项处置的写入前置校验：复查存在、finding 属于原审查、ready 且未确认。"""
        check = await self.get(tenant_id, check_id)
        task = await self._get_task(tenant_id, check.task_id)
        reviews = ReviewService(self.session)
        original = await reviews.get(tenant_id, check.original_review_id)
        new = await reviews.get(tenant_id, check.new_review_id)
        # 只允许原审查的旧问题逐项处置；新问题或其它审查的 finding 一律按不存在处理
        if not any(item.id == finding_id for item in original.findings):
            raise NotFoundError("原审查风险项不存在")
        # 整单确认后逐项处置永久只读（即使新审查之后失败/回到运行中也是锁定）
        if (check.confirmed_decision or "").strip():
            raise RevisionCheckConflictError(DISPOSITION_CONFIRMED_MESSAGE)
        status, _, _ = derive_status(original, new, task.finding_id or "")
        if status == "pending":
            raise RevisionCheckConflictError(DISPOSITION_PENDING_MESSAGE)
        if status != "ready":
            raise RevisionCheckConflictError(DISPOSITION_FAILED_MESSAGE)
        return check

    async def set_disposition(
        self,
        *,
        tenant_id: str,
        check_id: str,
        finding_id: str,
        decision: str,
        note: str,
        decided_by: str,
    ) -> tuple[RevisionCheck, bool]:
        """新增或更新一条旧问题的逐项处置；返回 (最新复查, 是否本次新建)。"""
        if decision not in DECISION_LABELS:
            raise AppError(DISPOSITION_DECISION_MESSAGE)
        text = (note or "").strip()
        if len(text) > DISPOSITION_NOTE_MAX:
            raise AppError(DISPOSITION_NOTE_TOO_LONG_MESSAGE)

        check = await self._writable_check(tenant_id, check_id, finding_id)
        check_ref = check.id
        existing = await self._disposition(tenant_id, check_ref, finding_id)
        now = datetime.now(UTC)
        if existing is not None:
            existing.decision = decision
            existing.note = text
            existing.decided_by = decided_by
            existing.decided_at = now
            existing.updated_at = now
            await self.session.commit()
            return await self.get(tenant_id, check_ref), False

        row = RevisionFindingDisposition(
            tenant_id=tenant_id,
            revision_check_id=check_ref,
            finding_id=finding_id,
            decision=decision,
            note=text,
            decided_by=decided_by,
            decided_at=now,
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        try:
            await self.session.commit()
        except IntegrityError:
            # 并发首次保存：唯一约束只放行一条，回滚后改为更新已落库的那条
            await self.session.rollback()
            existing = await self._disposition(tenant_id, check_ref, finding_id)
            if existing is None:
                raise AppError("逐项处置保存冲突，请重试") from None
            existing.decision = decision
            existing.note = text
            existing.decided_by = decided_by
            existing.decided_at = now
            existing.updated_at = now
            await self.session.commit()
            return await self.get(tenant_id, check_ref), False
        return await self.get(tenant_id, check_ref), True

    async def delete_disposition(
        self, *, tenant_id: str, check_id: str, finding_id: str
    ) -> tuple[RevisionCheck, bool, str]:
        """删除一条逐项处置；返回 (最新复查, 是否删除, 原结论)。不存在时幂等成功。"""
        check = await self._writable_check(tenant_id, check_id, finding_id)
        check_ref = check.id
        existing = await self._disposition(tenant_id, check_ref, finding_id)
        if existing is None:
            return check, False, ""
        previous_decision = existing.decision or ""
        await self.session.delete(existing)
        await self.session.commit()
        return await self.get(tenant_id, check_ref), True, previous_decision

    async def list_checks(
        self, tenant_id: str, task_id: str, *, limit: int = 10
    ) -> tuple[list[RevisionCheck], int]:
        """某整改任务的复查记录，新→旧；任务不存在或跨租户按 404 处理。"""
        task = await self._get_task(tenant_id, task_id)
        conditions = (
            RevisionCheck.tenant_id == tenant_id,
            RevisionCheck.task_id == task.id,
        )
        total = await self.session.scalar(
            select(func.count()).select_from(RevisionCheck).where(*conditions)
        )
        rows = await self.session.scalars(
            select(RevisionCheck)
            .where(*conditions)
            .order_by(RevisionCheck.created_at.desc(), RevisionCheck.id.desc())
            .limit(limit)
        )
        return list(rows), int(total or 0)

    async def read(self, tenant_id: str, check: RevisionCheck) -> dict:
        """装配 RevisionCheckRead 载荷：新审查状态实时派生，不写任何业务数据。"""
        task = await self._get_task(tenant_id, check.task_id)
        reviews = ReviewService(self.session)
        original = await reviews.get(tenant_id, check.original_review_id)
        new = await reviews.get(tenant_id, check.new_review_id)
        status, message, comparison = derive_status(
            original, new, task.finding_id or ""
        )
        dispositions, disposition_summary = await self._disposition_read(
            tenant_id, check.id, comparison
        )
        amendments = list(
            await self.session.scalars(
                select(RevisionCheckAmendment)
                .where(
                    RevisionCheckAmendment.tenant_id == tenant_id,
                    RevisionCheckAmendment.revision_check_id == check.id,
                )
                .order_by(
                    RevisionCheckAmendment.created_at.asc(),
                    RevisionCheckAmendment.id.asc(),
                )
            )
        )
        return {
            "id": check.id,
            "task_id": check.task_id,
            "task_finding_id": task.finding_id or "",
            "original_review": _review_info(original),
            "new_review": _review_info(new),
            "created_by": check.created_by or "",
            "created_at": _as_utc(check.created_at),
            "status": status,
            "message": message,
            "comparison": comparison,
            "confirmation": confirmation_payload(check) or None,
            "amendments": [amendment_payload(row) for row in amendments],
            "dispositions": dispositions,
            "disposition_summary": disposition_summary,
        }

    async def _disposition_read(
        self, tenant_id: str, check_id: str, comparison: dict | None
    ) -> tuple[list[dict], dict]:
        """按 comparison.old_findings 原顺序装配已保存的逐项处置与统计。"""
        rows = list(
            await self.session.scalars(
                select(RevisionFindingDisposition).where(
                    RevisionFindingDisposition.tenant_id == tenant_id,
                    RevisionFindingDisposition.revision_check_id == check_id,
                )
            )
        )
        by_finding = {row.finding_id: row for row in rows}
        old_items = (comparison or {}).get("old_findings") or []
        dispositions: list[dict] = []
        counts = {decision: 0 for decision in CONFIRMATION_DECISIONS}
        for item in old_items:
            original = (item or {}).get("original") or {}
            finding_id = original.get("finding_id") or ""
            row = by_finding.get(finding_id)
            if row is None:
                continue
            payload = disposition_payload(row)
            dispositions.append(payload)
            if payload["decision"] in counts:
                counts[payload["decision"]] += 1
        total = len(old_items)
        summary = {
            "total": total,
            "resolved": counts[DECISION_RESOLVED],
            "still_open": counts[DECISION_STILL_OPEN],
            "insufficient": counts[DECISION_INSUFFICIENT],
            "undisposed": max(total - len(dispositions), 0),
        }
        return dispositions, summary
