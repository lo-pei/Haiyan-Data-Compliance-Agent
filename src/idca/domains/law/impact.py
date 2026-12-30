"""法规更新单 → 当前租户历史审查/整改任务的只读精确影响清单。

匹配只读取审查结论中已保存的 ``finding.citation_snapshot``：快照里的法规代码
与更新单一致，且快照条号（单条、顿号列举或「第X条至第Y条」范围）与更新单
``diff.updated`` / ``diff.removed`` 的条号解析后有交集。条号按「基本条 + 后缀」
精确比较：「第四十五条」与「第四十五条之一」视为不同条文，互不命中
（CR-20261230-023）。新增条文（``added``）不影响历史审查中的既有引用；
没有快照的旧结论不回查现行 ``LawArticle`` 猜测。

另返回 ``possible_related``（只读折叠线索，CR-20261230-024）：仅针对没有有效
引用快照的旧 finding，按「法规+条号」或「本次变更影响规则」两条确定性线索列出
候选。它不进入精确清单、精确计数，也不会生成复查提示，需要人工打开原审查核实。

更新单本身是全租户共享的公共数据，清单只按当前租户查询审查、风险项与整改
任务。整个流程只读：不修改任何业务表，不写审计、不创建通知或待办。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import false, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.law.updates import (
    affected_rules_report,
    article_keys,
    law_code_from_name,
    law_name_key,
    normalize_law_code,
)
from idca.platform.models import (
    Finding,
    LawCorpusUpdate,
    RemediationTask,
    Review,
)

# 固定说明：顺序即接口 notes 的返回顺序。
IMPACT_NOTES: tuple[str, ...] = (
    "本清单仅匹配审查结论中已保存的审查时法条引用快照；未保存快照的历史审查/结论不列入精确清单。",
    (
        "本清单仅按条文精确引用匹配，不包含仅凭关键词或法规名称判定为‘可能相关’的项目；"
        "预览只读，不会自动创建待办或通知。"
    ),
    (
        "已复验（verified）与已关闭（closed）的整改任务仍会列出，"
        "但 active_task_count 仅统计未关闭任务。"
    ),
    (
        "“可能相关”仅为法规/条号或规则映射线索（无有效引用快照的旧结论），未核实："
        "不进入精确清单与精确计数，也不会生成复查提示，需人工打开原审查核对。"
    ),
)

# 「可能相关」只读折叠区：按审查分页（每页最多 20 个审查；总数与 truncated 始终反映全量）
POSSIBLE_RELATED_REVIEW_LIMIT = 20
POSSIBLE_RELATED_NOTE = (
    "仅为法规/条号或规则映射线索（无有效引用快照的旧结论），未核实；"
    "不进入精确清单与精确计数，也不会生成复查提示。"
)

# 「可能相关」匹配依据：law_article=法规与条号均指向本次变更条文；rule_mapping=命中本次变更影响规则
POSSIBLE_REASON_LAW_ARTICLE = "law_article"
POSSIBLE_REASON_RULE_MAPPING = "rule_mapping"

# 影响清单 API 展示列表上限（大租户防护）：summary 计数始终为全量，只截断返回列表；
# 复查提示生成调用 build_impact 不传上限，仍按全量审查生成（CR-20261230-028）。
IMPACT_REVIEW_LIST_LIMIT = 50
IMPACT_TASK_LIST_LIMIT = 200
# 单个审查返回的命中结论上限（API 展示用；summary 与 matched_finding_count 仍为全量）
IMPACT_FINDINGS_PER_REVIEW_LIMIT = 100

# 整改任务「已关闭」口径：复验通过（verified）与关闭（closed）都不计入活跃任务。
CLOSED_TASK_STATUSES: frozenset[str] = frozenset({"verified", "closed"})

# 组内 findings 排序：high > medium > low，未知严重级别排最后。
_SEVERITY_RANK: dict[str, int] = {"high": 0, "medium": 1, "low": 2}
_UNKNOWN_SEVERITY = len(_SEVERITY_RANK)
_MIN_UTC = datetime.min.replace(tzinfo=UTC)
_MAX_UTC = datetime.max.replace(tzinfo=UTC)


def _as_text(value: Any) -> str:
    """数据库文本列 → 字符串；None 转空串，避免响应字段出现 null。"""
    return "" if value is None else str(value)


def _snapshot_text(value: Any) -> str:
    """快照 JSON 字段只接受字符串，结构异常按空处理。"""
    return value.strip() if isinstance(value, str) else ""


def _utc(value: datetime | None, *, fallback: datetime) -> datetime:
    """排序用的 UTC 时间；SQLite 取出的 naive 时间按 UTC 处理。"""
    if value is None:
        return fallback
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def changed_articles(item: LawCorpusUpdate) -> list[str]:
    """从更新单 ``diff`` 取受影响的既有条文号（仅 updated + removed）。

    ``added`` 不纳入历史引用匹配。去重并保持首次出现顺序；diff 缺失、桶不是
    列表、条目不是对象或 ``article_no`` 不是非空字符串时按空处理。
    """
    diff = item.diff if isinstance(item.diff, dict) else {}
    result: list[str] = []
    for bucket in ("updated", "removed"):
        entries = diff.get(bucket)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            article_no = entry.get("article_no")
            if not isinstance(article_no, str):
                continue
            value = article_no.strip()
            if value and value not in result:
                result.append(value)
    return result


def _changed_keys(article_nos: list[str]) -> set[tuple[int, int]]:
    """把变更条号（单条/顿号/范围/之一）展开成 (条号, 后缀序号) 集合。"""
    keys: set[tuple[int, int]] = set()
    for article_no in article_nos:
        keys.update(article_keys(article_no))
    return keys


def match_snapshot(
    citation_snapshot: Any, law_code: str, changed_keys: set[tuple[int, int]]
) -> dict[str, str] | None:
    """判断一条 finding 的快照是否精确命中所列变更条号。

    要求快照 ``law`` 为非空对象、``law.law_code`` 归一后与更新单一致、
    ``law.article_no`` 解析出的 (条号, 后缀) 与 ``changed_keys`` 有交集；
    基本条与「之一/之二」后缀条互不命中。
    命中返回快照条号与原始 ``snapshot_status``（缺失时为空串）；否则返回 None。
    """
    if not isinstance(citation_snapshot, dict):
        return None
    law = citation_snapshot.get("law")
    if not isinstance(law, dict) or not law:
        return None
    if normalize_law_code(_snapshot_text(law.get("law_code"))) != law_code:
        return None
    article_no = _snapshot_text(law.get("article_no"))
    if not article_no:
        return None
    keys = article_keys(article_no)
    if not keys or not (keys & changed_keys):
        return None
    return {
        "snapshot_article_no": article_no,
        "snapshot_status": _snapshot_text(law.get("snapshot_status")),
    }


def _snapshot_authoritative(citation_snapshot: Any) -> bool:
    """快照已记录法规代码或条号时视为权威：不再按展示字段推断为“可能相关”。"""
    if not isinstance(citation_snapshot, dict):
        return False
    law = citation_snapshot.get("law")
    if not isinstance(law, dict) or not law:
        return False
    return bool(
        _snapshot_text(law.get("law_code")) or _snapshot_text(law.get("article_no"))
    )


def empty_possible_related() -> dict:
    """「可能相关」折叠区的空结构（无候选时仍保持字段稳定）。"""
    return {
        "note": POSSIBLE_RELATED_NOTE,
        "review_count": 0,
        "finding_count": 0,
        "truncated": False,
        "reviews": [],
    }


def _resolved_finding_law_code(finding: Any) -> str:
    """finding 记录的法规代码：优先 law_code 列，其次按展示法规名称反查。"""
    code = normalize_law_code(_as_text(getattr(finding, "law_code", "")))
    if code:
        return code
    return law_code_from_name(_as_text(getattr(finding, "law", "")))


def possible_related_match(
    finding: Any,
    *,
    law_code: str,
    update_law_name: str,
    changed_articles: list[str],
    changed_keys: set[tuple[int, int]],
    affected_rule_ids: set[str],
) -> dict | None:
    """判断一条无有效快照的旧 finding 是否只是“可能相关”线索（只读、未核实）。

    - ``law_article``：记录的法规（law_code 列或展示名称）与更新单一致，且展示
      条号与本次变更条号解析后有交集；
    - ``rule_mapping``：规则命中本次变更的影响规则（``affected_rules``），且记录的
      法规为空或与更新单一致。

    有权威快照（快照记录了法规代码或条号）的 finding 不参与：精确匹配以快照为准，
    不按展示字段复活。命中返回匹配依据与命中条文，否则返回 None。
    """
    if _snapshot_authoritative(getattr(finding, "citation_snapshot", None)):
        return None
    rule_id = _as_text(getattr(finding, "rule_id", ""))
    law_text = _as_text(getattr(finding, "law", ""))
    article_text = _as_text(getattr(finding, "article", "")).strip()
    code = _resolved_finding_law_code(finding)
    name_key = law_name_key(law_text)
    update_name_key = law_name_key(update_law_name)
    law_match = code == law_code if code else bool(
        name_key and name_key == update_name_key
    )
    hit_keys = article_keys(article_text) & changed_keys
    matched_articles = [
        article for article in changed_articles if article_keys(article) & hit_keys
    ]
    if law_match and hit_keys:
        return {
            "match_reason": POSSIBLE_REASON_LAW_ARTICLE,
            "match_detail": (
                f"无有效引用快照；记录法规与条号「{article_text}」"
                f"命中本次变更条文 {'、'.join(matched_articles) or '—'}"
            ),
            "matched_articles": matched_articles,
        }
    if rule_id in affected_rule_ids and (not code or code == law_code):
        return {
            "match_reason": POSSIBLE_REASON_RULE_MAPPING,
            "match_detail": f"无有效引用快照；规则 {rule_id} 命中本次变更的影响规则映射",
            "matched_articles": matched_articles,
        }
    return None


def _finding_sort_key(finding: Any) -> tuple:
    severity = _as_text(finding.severity)
    return (
        _SEVERITY_RANK.get(severity, _UNKNOWN_SEVERITY),
        severity,
        _as_text(finding.rule_id),
        _as_text(finding.id),
    )


def _task_sort_key(task: Any) -> tuple:
    """未关闭优先 → due_at 升序（空置后）→ title → id 稳定排序。"""
    return (
        0 if _as_text(task.status) not in CLOSED_TASK_STATUSES else 1,
        task.due_at is None,
        _utc(task.due_at, fallback=_MAX_UTC),
        _as_text(task.title),
        _as_text(task.id),
    )


async def _build_possible_related(
    session: AsyncSession,
    item: LawCorpusUpdate,
    *,
    tenant_id: str,
    law_code: str,
    changed: list[str],
    changed_keys: set[tuple[int, int]],
    exact_finding_ids: set[str],
    possible_offset: int = 0,
    possible_limit: int | None = None,
) -> dict:
    """构造“可能相关”只读折叠区（仅线索，不进精确计数、不生成提示）。

    按审查分页：``possible_offset`` 跳过前若干审查，``possible_limit`` 为每页
    审查数上限（默认 ``POSSIBLE_RELATED_REVIEW_LIMIT``）；``review_count`` /
    ``finding_count`` 始终是全量总数，``truncated`` 表示当前页之后还有未展示审查。
    """
    report = affected_rules_report(changed, law_code)
    affected_rule_ids = {
        _as_text(rule.get("rule_id"))
        for rule in report.get("rules") or []
        if isinstance(rule, dict) and _as_text(rule.get("rule_id"))
    }
    conditions = [
        Finding.tenant_id == tenant_id,
        or_(
            Finding.law_code == law_code,
            Finding.law_code == "",
            Finding.law_code.is_(None),
            (
                Finding.rule_id.in_(sorted(affected_rule_ids))
                if affected_rule_ids
                else false()
            ),
        ),
    ]
    if exact_finding_ids:
        conditions.append(Finding.id.not_in(sorted(exact_finding_ids)))
    rows = (
        await session.execute(
            select(
                Finding.id,
                Finding.review_id,
                Finding.rule_id,
                Finding.rule_name,
                Finding.severity,
                Finding.law,
                Finding.article,
                Finding.law_code,
                Finding.status,
                Finding.decision_note,
                Finding.citation_snapshot,
            ).where(*conditions)
        )
    ).all()

    update_name = _as_text(getattr(item, "law_name", ""))
    grouped: dict[str, list[tuple[Any, dict]]] = {}
    for row in rows:
        matched = possible_related_match(
            row,
            law_code=law_code,
            update_law_name=update_name,
            changed_articles=changed,
            changed_keys=changed_keys,
            affected_rule_ids=affected_rule_ids,
        )
        if matched is not None:
            grouped.setdefault(row.review_id, []).append((row, matched))
    if not grouped:
        return empty_possible_related()

    review_rows = (
        await session.execute(
            select(
                Review.id,
                Review.document_filename,
                Review.status,
                Review.created_at,
            ).where(
                Review.tenant_id == tenant_id,
                Review.id.in_(list(grouped)),
            )
        )
    ).all()
    reviews_by_id = {row.id: row for row in review_rows}
    grouped = {
        review_id: entries
        for review_id, entries in grouped.items()
        if review_id in reviews_by_id
    }
    if not grouped:
        return empty_possible_related()

    total_finding_count = sum(len(entries) for entries in grouped.values())
    total_review_count = len(grouped)
    ordered_reviews = sorted(
        (reviews_by_id[review_id] for review_id in grouped),
        key=lambda row: (_utc(row.created_at, fallback=_MIN_UTC), row.id),
        reverse=True,
    )
    page_limit = (
        POSSIBLE_RELATED_REVIEW_LIMIT if possible_limit is None else max(0, possible_limit)
    )
    page_start = max(0, possible_offset)
    page_reviews = ordered_reviews[page_start : page_start + page_limit]

    reviews_payload: list[dict] = []
    for review in page_reviews:
        candidates = [
            {
                "finding_id": finding.id,
                "rule_id": _as_text(finding.rule_id),
                "rule_name": _as_text(finding.rule_name),
                "severity": _as_text(finding.severity),
                "law": _as_text(finding.law),
                "article": _as_text(finding.article),
                "decision_status": _as_text(finding.status),
                "decision_note": _as_text(finding.decision_note),
                "match_reason": matched["match_reason"],
                "match_detail": matched["match_detail"],
                "matched_articles": list(matched["matched_articles"]),
            }
            for finding, matched in sorted(
                grouped[review.id], key=lambda pair: _finding_sort_key(pair[0])
            )
        ]
        reviews_payload.append(
            {
                "review_id": review.id,
                "document_filename": _as_text(review.document_filename),
                "review_status": _as_text(review.status),
                "created_at": review.created_at,
                "candidates": candidates,
            }
        )

    return {
        "note": POSSIBLE_RELATED_NOTE,
        "review_count": total_review_count,
        "finding_count": total_finding_count,
        "truncated": page_start + len(reviews_payload) < total_review_count,
        "reviews": reviews_payload,
    }


async def build_impact(
    session: AsyncSession,
    item: LawCorpusUpdate,
    tenant_id: str,
    *,
    max_reviews: int | None = None,
    max_tasks: int | None = None,
    review_offset: int = 0,
    task_offset: int = 0,
    possible_offset: int = 0,
    possible_limit: int | None = None,
    max_findings_per_review: int | None = None,
) -> dict:
    """生成更新单对当前租户历史审查/整改任务的只读影响清单（纯查询，无写入）。

    ``max_reviews`` / ``max_tasks`` 与 ``review_offset`` / ``task_offset`` 仅用于
    ``reviews`` / ``tasks`` 返回列表的分页（API 大租户防护）；``possible_offset`` /
    ``possible_limit`` 用于「可能相关」折叠区按审查分页（默认每页
    ``POSSIBLE_RELATED_REVIEW_LIMIT``）；``max_findings_per_review`` 限制单个审查
    返回的 ``matched_findings`` 条数，同时以 ``matched_finding_count`` 返回该审查
    命中总数。``summary`` 与 ``possible_related`` 计数始终按全量匹配计算；
    复查提示生成依赖全量 ``reviews`` 与 findings，内部调用不传分页/截断参数。
    """
    law_code = normalize_law_code(item.law_code)
    changed = changed_articles(item)
    result: dict = {
        "update_id": item.id,
        "law_code": _as_text(item.law_code),
        "law_name": _as_text(item.law_name),
        "update_status": _as_text(item.status),
        "summary": {
            "changed_articles": changed,
            "affected_review_count": 0,
            "affected_finding_count": 0,
            "affected_task_count": 0,
            "active_task_count": 0,
        },
        "reviews": [],
        "tasks": [],
        "possible_related": empty_possible_related(),
        "notes": list(IMPACT_NOTES),
    }
    if not tenant_id or not law_code:
        return result
    changed_keys = _changed_keys(changed)
    if not changed_keys:
        # 仅新增条文 / 空 diff / 条号全部无法解析：没有可精确匹配的既有条文
        return result

    # 先按租户与法规代码预筛（Finding.law_code 为空的历史行交由快照判定），
    # 最终是否命中一律以 citation_snapshot.law 为准，不读取现行 LawArticle。
    finding_rows = (
        await session.execute(
            select(
                Finding.id,
                Finding.review_id,
                Finding.rule_id,
                Finding.rule_name,
                Finding.severity,
                Finding.law,
                Finding.article,
                Finding.status,
                Finding.decision_note,
                Finding.citation_snapshot,
            ).where(
                Finding.tenant_id == tenant_id,
                or_(
                    Finding.law_code == law_code,
                    Finding.law_code == "",
                    Finding.law_code.is_(None),
                ),
            )
        )
    ).all()

    grouped: dict[str, list[tuple[Any, dict[str, str]]]] = {}
    exact_finding_ids: set[str] = set()
    for row in finding_rows:
        matched = match_snapshot(row.citation_snapshot, law_code, changed_keys)
        if matched is not None:
            grouped.setdefault(row.review_id, []).append((row, matched))
            exact_finding_ids.add(row.id)

    # 「可能相关」只读线索与精确清单相互独立：精确无命中时也要生成。
    result["possible_related"] = await _build_possible_related(
        session,
        item,
        tenant_id=tenant_id,
        law_code=law_code,
        changed=changed,
        changed_keys=changed_keys,
        exact_finding_ids=exact_finding_ids,
        possible_offset=possible_offset,
        possible_limit=possible_limit,
    )
    if not grouped:
        return result

    # 审查必须属于当前租户：只取需要的列，避免 selectin 关系加载额外数据。
    review_rows = (
        await session.execute(
            select(
                Review.id,
                Review.document_filename,
                Review.status,
                Review.created_at,
            ).where(
                Review.tenant_id == tenant_id,
                Review.id.in_(list(grouped)),
            )
        )
    ).all()
    reviews_by_id = {row.id: row for row in review_rows}
    grouped = {
        review_id: entries
        for review_id, entries in grouped.items()
        if review_id in reviews_by_id
    }
    if not grouped:
        return result

    ordered_reviews = sorted(
        (reviews_by_id[review_id] for review_id in grouped),
        key=lambda row: (_utc(row.created_at, fallback=_MIN_UTC), row.id),
        reverse=True,
    )

    reviews_payload: list[dict] = []
    findings_by_id: dict[str, Any] = {}
    review_start = max(0, review_offset)
    review_end = None if max_reviews is None else review_start + max(0, max_reviews)
    for index, review in enumerate(ordered_reviews):
        if index < review_start or (review_end is not None and index >= review_end):
            # 当前页之外的审查不进入返回列表，但命中 finding 仍参与任务查询与全量计数
            for finding, _snapshot in grouped[review.id]:
                findings_by_id[finding.id] = finding
            continue
        entries = sorted(grouped[review.id], key=lambda pair: _finding_sort_key(pair[0]))
        for finding, _snapshot in entries:
            findings_by_id[finding.id] = finding
        shown_entries = (
            entries
            if max_findings_per_review is None
            else entries[: max(0, max_findings_per_review)]
        )
        matched_findings: list[dict] = [
            {
                "finding_id": finding.id,
                "rule_id": _as_text(finding.rule_id),
                "rule_name": _as_text(finding.rule_name),
                "severity": _as_text(finding.severity),
                "law": _as_text(finding.law),
                "article": _as_text(finding.article),
                "decision_status": _as_text(finding.status),
                "decision_note": _as_text(finding.decision_note),
                "snapshot_article_no": snapshot["snapshot_article_no"],
                "snapshot_status": snapshot["snapshot_status"],
            }
            for finding, snapshot in shown_entries
        ]
        reviews_payload.append(
            {
                "review_id": review.id,
                "document_filename": _as_text(review.document_filename),
                "review_status": _as_text(review.status),
                "created_at": review.created_at,
                # 该审查精确命中总数（列表被 max_findings_per_review 截断时仍为全量）
                "matched_finding_count": len(entries),
                "matched_findings": matched_findings,
            }
        )

    # 整改任务：当前租户内 finding_id 属于匹配 finding 的任务；其它来源没有
    # finding_id 自然不会命中，不额外限定 source。
    task_rows = (
        await session.execute(
            select(
                RemediationTask.id,
                RemediationTask.title,
                RemediationTask.status,
                RemediationTask.owner_email,
                RemediationTask.due_at,
                RemediationTask.finding_id,
            ).where(
                RemediationTask.tenant_id == tenant_id,
                RemediationTask.finding_id.in_(list(findings_by_id)),
            )
        )
    ).all()
    ordered_tasks = sorted(task_rows, key=_task_sort_key)
    total_task_count = len(ordered_tasks)
    active_task_count = sum(
        1
        for task in ordered_tasks
        if _as_text(task.status) not in CLOSED_TASK_STATUSES
    )
    task_start = max(0, task_offset)
    task_end = None if max_tasks is None else task_start + max(0, max_tasks)
    shown_tasks = ordered_tasks[task_start:task_end]
    tasks_payload: list[dict] = []
    for task in shown_tasks:
        finding = findings_by_id[task.finding_id]
        tasks_payload.append(
            {
                "task_id": task.id,
                "title": _as_text(task.title),
                "status": _as_text(task.status),
                "owner_email": _as_text(task.owner_email),
                "due_at": task.due_at,
                "finding_id": task.finding_id,
                "review_id": finding.review_id,
                "rule_id": _as_text(finding.rule_id),
                "rule_name": _as_text(finding.rule_name),
            }
        )

    result["summary"] = {
        "changed_articles": changed,
        "affected_review_count": len(ordered_reviews),
        "affected_finding_count": len(findings_by_id),
        "affected_task_count": total_task_count,
        "active_task_count": active_task_count,
    }
    result["reviews"] = reviews_payload
    result["tasks"] = tasks_payload
    return result
