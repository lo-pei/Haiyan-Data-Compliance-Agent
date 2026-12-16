"""个人信息安全事件：通知义务判定、72 小时上报时限与报送材料草稿。

判定口径是确定性的启发式规则（第五十七条），用于把「是否必须上报」这件事前置暴露，
最终仍由合规人员判断；时间统一按 UTC 计算，避免本地时区把截止时间算错。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.models import DataIncident, RemediationTask

SLA_HOURS = 72
STATUSES = ("reported", "assessing", "notifying", "closed")
SEVERITIES = ("high", "medium", "low")
# 一旦涉及这些类别，默认认为对个人权益有重大影响
SENSITIVE_CATEGORIES = {
    "生物识别",
    "医疗健康",
    "金融账户",
    "行踪轨迹",
    "宗教信仰",
    "特定身份",
    "不满十四周岁未成年人",
}
REGULATOR_THRESHOLD = 100
INDIVIDUAL_THRESHOLD = 1000


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def assess(*, severity: str, categories: list[str], affected_count: int) -> dict:
    """判定是否应当通知监管与个人，并给出理由。"""
    sensitive = sorted(set(categories) & SENSITIVE_CATEGORIES)
    notify_regulator = (
        severity == "high" or bool(sensitive) or affected_count >= REGULATOR_THRESHOLD
    )
    notify_individuals = (
        severity == "high" or bool(sensitive) or affected_count >= INDIVIDUAL_THRESHOLD
    )
    reasons: list[str] = []
    if sensitive:
        reasons.append(f"涉及敏感类别：{'、'.join(sensitive)}")
    if affected_count >= INDIVIDUAL_THRESHOLD:
        reasons.append(f"影响人数达到 {affected_count}，超过个人通知阈值")
    elif affected_count >= REGULATOR_THRESHOLD:
        reasons.append(f"影响人数达到 {affected_count}，超过监管上报阈值")
    if severity == "high":
        reasons.append("严重程度为高")
    if not reasons:
        reasons.append("未触发上报阈值，仍建议留档并按内部流程处置")
    return {
        "notify_regulator": notify_regulator,
        "notify_individuals": notify_individuals,
        "reasons": reasons,
    }


def deadline_of(discovered_at: datetime) -> datetime:
    return _aware(discovered_at) + timedelta(hours=SLA_HOURS)


def sla_state(item: DataIncident, now: datetime | None = None) -> dict:
    """72 小时时限状态：仅对「应当上报监管」的事件计逾期，与看板口径一致。

    无上报义务的事件（低危、非敏感且人数低于阈值）过了 72 小时也不算逾期；
    已标记上报即视为达成，不再计逾期（CR-323）。
    """
    current = _aware(now or datetime.now(UTC))
    deadline = deadline_of(item.discovered_at)
    left = round((deadline - current).total_seconds() / 3600, 2)
    notified_at = item.notified_regulator_at
    return {
        "deadline": deadline.isoformat(),
        "hours_left": left,
        "overdue": bool(item.notify_regulator) and notified_at is None and left < 0,
        "regulator_notified": notified_at is not None,
        "notified_at": _aware(notified_at).isoformat() if notified_at else "",
    }


async def create_incident(
    session: AsyncSession,
    *,
    tenant_id: str,
    created_by: str,
    title: str,
    discovered_at: datetime,
    categories: list[str],
    affected_count: int,
    severity: str,
    description: str = "",
    measures: str = "",
    occurred_at: datetime | None = None,
) -> DataIncident:
    verdict = assess(
        severity=severity, categories=categories, affected_count=affected_count
    )
    item = DataIncident(
        tenant_id=tenant_id,
        title=title.strip()[:200],
        discovered_at=_aware(discovered_at),
        occurred_at=_aware(occurred_at) if occurred_at else None,
        categories=list(categories),
        affected_count=affected_count,
        severity=severity,
        description=description.strip(),
        measures=measures.strip(),
        status="reported",
        notify_regulator=verdict["notify_regulator"],
        notify_individuals=verdict["notify_individuals"],
        created_by=created_by,
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return item


async def list_incidents(
    session: AsyncSession,
    tenant_id: str,
    *,
    status: str | None = None,
    category: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[DataIncident], int]:
    conditions = [DataIncident.tenant_id == tenant_id]
    if status:
        conditions.append(DataIncident.status == status)
    wanted = (category or "").strip()
    if not wanted:
        total = await session.scalar(
            select(func.count()).select_from(DataIncident).where(*conditions)
        )
        rows = await session.scalars(
            select(DataIncident)
            .where(*conditions)
            .order_by(DataIncident.discovered_at.desc(), DataIncident.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(rows), int(total or 0)
    # 类别存在 JSON 列，SQLite / PostgreSQL 的包含查询语法不同：读时过滤后再分页
    rows = list(
        await session.scalars(
            select(DataIncident)
            .where(*conditions)
            .order_by(DataIncident.discovered_at.desc(), DataIncident.id.desc())
        )
    )
    matched = [item for item in rows if wanted in (item.categories or [])]
    return matched[offset : offset + limit], len(matched)


async def get_incident(
    session: AsyncSession, tenant_id: str, incident_id: str
) -> DataIncident | None:
    item = await session.get(DataIncident, incident_id)
    if item is None or item.tenant_id != tenant_id:
        return None
    return item


async def stats(
    session: AsyncSession,
    tenant_id: str,
    *,
    days: int = 7,
    now: datetime | None = None,
) -> dict:
    """租户事件看板：状态/严重度计数、通知义务履行与近 N 天登记趋势。

    逾期口径与详情页一致：应当通知监管、尚未标记上报且已过 72 小时；
    趋势按 `created_at` 的 UTC 自然日分桶，近 N 天（含今天，1~90）缺日补 0、日期升序。
    """
    if not 1 <= days <= 90:
        raise ValueError("趋势窗口需在 1~90 天之间")
    current = _aware(now or datetime.now(UTC))
    rows = list(
        await session.scalars(
            select(DataIncident).where(DataIncident.tenant_id == tenant_id)
        )
    )
    by_status = {name: 0 for name in STATUSES}
    by_severity = {name: 0 for name in SEVERITIES}
    by_category: dict[str, int] = {}
    notify_required = 0
    notified_regulator = 0
    overdue_regulator = 0
    window = [
        current.date() - timedelta(days=offset) for offset in range(days - 1, -1, -1)
    ]
    trend = {day.isoformat(): 0 for day in window}
    for item in rows:
        if item.status in by_status:
            by_status[item.status] += 1
        if item.severity in by_severity:
            by_severity[item.severity] += 1
        # 一条事件可含多个类别：按出现次数计，空类别不入统计
        for category in item.categories or []:
            key = str(category).strip()
            if key:
                by_category[key] = by_category.get(key, 0) + 1
        if item.notify_regulator or item.notify_individuals:
            notify_required += 1
        if item.notified_regulator_at is not None:
            notified_regulator += 1
        elif item.notify_regulator and deadline_of(item.discovered_at) < current:
            overdue_regulator += 1
        key = _aware(item.created_at).date().isoformat()
        if key in trend:
            trend[key] += 1
    task_source_ids: list[str] = []
    if rows:
        task_source_ids = list(
            await session.scalars(
                select(RemediationTask.source_id).where(
                    RemediationTask.tenant_id == tenant_id,
                    RemediationTask.source == "incident",
                    RemediationTask.source_id.in_([item.id for item in rows]),
                )
            )
        )
    return {
        "total": len(rows),
        "by_status": by_status,
        "by_severity": by_severity,
        "by_category": dict(
            sorted(by_category.items(), key=lambda entry: (-entry[1], entry[0]))
        ),
        "notify_required": notify_required,
        "notified_regulator": notified_regulator,
        "overdue_regulator": overdue_regulator,
        "remediation_tasks": len(task_source_ids),
        "incidents_with_remediation": len({sid for sid in task_source_ids if sid}),
        "trend": [{"date": day, "count": count} for day, count in trend.items()],
    }


async def update_incident(
    session: AsyncSession,
    item: DataIncident,
    *,
    status: str | None = None,
    measures: str | None = None,
    description: str | None = None,
    notified_regulator: bool | None = None,
    notified_individuals: bool | None = None,
) -> DataIncident:
    """更新处置进展；通知动作一旦打点即记录时间，重复标记不覆盖首次时间。"""
    if status:
        item.status = status
    if measures is not None:
        item.measures = measures.strip()
    if description is not None:
        item.description = description.strip()
    now = datetime.now(UTC)
    if notified_regulator and item.notified_regulator_at is None:
        item.notified_regulator_at = now
        item.notify_regulator = True
        if item.status in {"reported", "assessing"}:
            item.status = "notifying"
    if notified_individuals and item.notified_individuals_at is None:
        item.notified_individuals_at = now
        item.notify_individuals = True
        if item.status in {"reported", "assessing"}:
            item.status = "notifying"
    await session.commit()
    await session.refresh(item)
    return item


def _fmt(value: datetime | None) -> str:
    return _aware(value).strftime("%Y-%m-%d %H:%M UTC") if value else "待确认"


def report_markdown(item: DataIncident, now: datetime | None = None) -> str:
    """监管报送材料草稿：事件概览、影响面、已采取措施与时限状态。"""
    verdict = assess(
        severity=item.severity,
        categories=item.categories or [],
        affected_count=item.affected_count,
    )
    status_label = {
        "reported": "已登记",
        "assessing": "评估中",
        "notifying": "通知中",
        "closed": "已关闭",
    }
    regulator_line = _fmt(item.notified_regulator_at) if item.notified_regulator_at else "未上报"
    individual_line = (
        _fmt(item.notified_individuals_at) if item.notified_individuals_at else "未通知"
    )
    lines = [
        f"# 个人信息安全事件报告 · {item.title}",
        "",
        "## 一、事件概览",
        "",
        "| 项 | 内容 |",
        "| --- | --- |",
        f"| 事件编号 | {item.id} |",
        f"| 发现时间 | {_fmt(item.discovered_at)} |",
        f"| 发生时间 | {_fmt(item.occurred_at)} |",
        f"| 严重程度 | {item.severity} |",
        f"| 影响人数 | {item.affected_count} |",
        f"| 涉及类别 | {'、'.join(item.categories or []) or '未明确'} |",
        f"| 处置状态 | {status_label.get(item.status, item.status)} |",
        "",
        "## 二、事件描述",
        "",
        item.description or "（未填写）",
        "",
        "## 三、已采取措施",
        "",
        item.measures or "（未填写）",
        "",
        "## 四、通知义务判定",
        "",
        f"- 是否通知监管：{'是' if verdict['notify_regulator'] else '否'}",
        f"- 是否通知个人：{'是' if verdict['notify_individuals'] else '否'}",
        f"- 判定依据：{'；'.join(verdict['reasons'])}",
        "",
        f"- 72 小时时限：{sla_state(item, now)['deadline']}",
        f"- 监管通知时间：{regulator_line}",
        f"- 个人通知时间：{individual_line}",
        "",
        "## 五、后续计划",
        "",
        "1. 补全影响面与数据流向，确认是否涉及出境或第三方；",
        "2. 完成监管报送与个人通知（如适用），保留送达凭证；",
        "3. 整改根因并复验，关闭事件后归档材料。",
        "",
        "说明：本报告为系统生成的草稿，正式报送前须经合规人员复核。",
    ]
    return "\n".join(lines)
