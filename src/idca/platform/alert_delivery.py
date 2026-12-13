"""通知投递记录与失败重试

Webhook 与邮件每次发送都把结果写成一行 `alert_deliveries`：成功置 `sent`，失败置 `failed`
并按 `attempts` 指数退避写 `next_attempt_at`。重试由 `scripts/retry_alert_deliveries.py`
按到期时间驱动，发送成功或达到上限后不再自动重试；重发按 `channel` 选择 Webhook 或 SMTP。

这里是平台级能力，不依赖具体告警模块；载荷原样保存，重试时按记录里的目标地址重发。
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform import email as email_channel
from idca.platform.config import MAX_BACKOFF_JITTER_RATIO, get_settings
from idca.platform.models import AlertDelivery

logger = logging.getLogger(__name__)

CHANNEL_WEBHOOK = "webhook"
CHANNEL_EMAIL = "email"
STATUS_SENT = "sent"
STATUS_FAILED = "failed"
# 首次失败后最多再重试 4 次（总尝试 5 次）
MAX_ATTEMPTS = 5
RETRY_BASE_SECONDS = 300
RETRY_MAX_SECONDS = 86400
SEND_TIMEOUT_SECONDS = 5.0
PURGE_DEFAULT_DAYS = 90
STATS_DEFAULT_DAYS = 7
# 失败原因固定桶：与 classify_failure_reason 的返回值一一对应，供筛选与统计共用
FAILURE_REASONS = (
    "超时",
    "域名解析",
    "证书/TLS",
    "HTTP 4xx",
    "HTTP 5xx",
    "连接失败",
    "其他",
    "无错误信息",
)


def classify_failure_reason(message: str) -> str:
    """把投递失败原因归类到固定桶（只用于统计展示，不改变原始错误文本）。"""
    text = (message or "").strip()
    if not text:
        return "无错误信息"
    lowered = text.lower()
    if "timeout" in lowered or "timed out" in lowered:
        return "超时"
    if (
        "dns" in lowered
        or "getaddrinfo" in lowered
        or "name or service not known" in lowered
        or "nodename nor servname" in lowered
    ):
        return "域名解析"
    if "certificate" in lowered or "ssl" in lowered or "tls" in lowered:
        return "证书/TLS"
    if "http 4" in lowered:
        return "HTTP 4xx"
    if "http 5" in lowered:
        return "HTTP 5xx"
    if (
        "connection refused" in lowered
        or "connection reset" in lowered
        or "connect" in lowered
        or "unreachable" in lowered
    ):
        return "连接失败"
    return "其他"


async def delivery_stats(
    session: AsyncSession,
    tenant_id: str,
    *,
    days: int = STATS_DEFAULT_DAYS,
    since: datetime | None = None,
    until: datetime | None = None,
) -> dict:
    """投递成功率与失败事件：默认近 N 天，也支持显式起止（两端都给、最长 90 天）。"""
    now = datetime.now(UTC)
    if since is not None or until is not None:
        if since is None or until is None:
            raise ValueError("自定义区间需同时提供开始与结束时间")
        if until <= since:
            raise ValueError("结束时间必须晚于开始时间")
        if until - since > timedelta(days=90):
            raise ValueError("统计区间不能超过 90 天")
        base = [
            AlertDelivery.tenant_id == tenant_id,
            AlertDelivery.created_at >= since,
            AlertDelivery.created_at <= until,
        ]
        day_list = [
            (since.date() + timedelta(days=offset)).isoformat()
            for offset in range((until.date() - since.date()).days + 1)
        ]
    else:
        if days <= 0:
            raise ValueError("统计窗口必须大于 0")
        cutoff = now - timedelta(days=days)
        base = [
            AlertDelivery.tenant_id == tenant_id,
            AlertDelivery.created_at >= cutoff,
        ]
        day_list = [
            (now.date() - timedelta(days=offset)).isoformat()
            for offset in range(days - 1, -1, -1)
        ]

    total = await session.scalar(
        select(func.count()).select_from(AlertDelivery).where(*base)
    )
    sent = await session.scalar(
        select(func.count())
        .select_from(AlertDelivery)
        .where(*base, AlertDelivery.status == STATUS_SENT)
    )
    failed = await session.scalar(
        select(func.count())
        .select_from(AlertDelivery)
        .where(*base, AlertDelivery.status == STATUS_FAILED)
    )
    total, sent, failed = int(total or 0), int(sent or 0), int(failed or 0)

    rows = await session.execute(
        select(AlertDelivery.event, AlertDelivery.status, func.count())
        .where(*base)
        .group_by(AlertDelivery.event, AlertDelivery.status)
    )
    by_event: dict[str, dict] = {}
    for event, status, count in rows:
        key = event or "—"
        entry = by_event.setdefault(key, {"event": key, "sent": 0, "failed": 0})
        if status == STATUS_SENT:
            entry["sent"] += int(count)
        elif status == STATUS_FAILED:
            entry["failed"] += int(count)
    events = []
    for entry in by_event.values():
        entry["total"] = entry["sent"] + entry["failed"]
        events.append(entry)
    events.sort(key=lambda item: (-item["total"], item["event"]))

    channel_rows = await session.execute(
        select(AlertDelivery.channel, AlertDelivery.status, func.count())
        .where(*base)
        .group_by(AlertDelivery.channel, AlertDelivery.status)
    )
    by_channel: dict[str, dict] = {}
    for channel, status, count in channel_rows:
        key = channel or "webhook"
        entry = by_channel.setdefault(key, {"channel": key, "sent": 0, "failed": 0})
        if status == STATUS_SENT:
            entry["sent"] += int(count)
        elif status == STATUS_FAILED:
            entry["failed"] += int(count)
    channels = []
    for entry in by_channel.values():
        entry["total"] = entry["sent"] + entry["failed"]
        channels.append(entry)
    channels.sort(key=lambda item: (-item["total"], item["channel"]))

    # 逐日趋势：SQLite 与 PostgreSQL 的 date() 都可用，键统一转成 YYYY-MM-DD
    daily_rows = await session.execute(
        select(func.date(AlertDelivery.created_at), AlertDelivery.status, func.count())
        .where(*base)
        .group_by(func.date(AlertDelivery.created_at), AlertDelivery.status)
    )
    daily_map: dict[str, dict] = {}
    for day, status, count in daily_rows:
        key = str(day)
        entry = daily_map.setdefault(key, {"sent": 0, "failed": 0})
        if status == STATUS_SENT:
            entry["sent"] += int(count)
        elif status == STATUS_FAILED:
            entry["failed"] += int(count)
    daily = []
    for day in day_list:
        entry = daily_map.get(day, {"sent": 0, "failed": 0})
        daily.append(
            {
                "date": day,
                "sent": entry["sent"],
                "failed": entry["failed"],
                "total": entry["sent"] + entry["failed"],
            }
        )

    reason_rows = await session.execute(
        select(AlertDelivery.last_error).where(
            *base, AlertDelivery.status == STATUS_FAILED
        )
    )
    reason_counts: dict[str, int] = {}
    for (last_error,) in reason_rows:
        reason = classify_failure_reason(last_error or "")
        reason_counts[reason] = reason_counts.get(reason, 0) + 1
    reasons = [
        {"reason": reason, "count": count} for reason, count in reason_counts.items()
    ]
    reasons.sort(key=lambda item: (-item["count"], item["reason"]))

    return {
        "window_days": len(day_list),
        "since": since.isoformat() if since else None,
        "until": until.isoformat() if until else None,
        "total": total,
        "sent": sent,
        "failed": failed,
        "success_rate": (sent / total) if total else None,
        "by_event": events[:5],
        "by_channel": channels,
        "daily": daily,
        "by_reason": reasons[:5],
    }

Sender = Callable[[str, dict], Awaitable[tuple[bool, str]]]


def _jitter_factor(seed: str, ratio: float) -> float:
    """确定性抖动系数：同一条记录同一尝试次数总得到同一系数，便于对账。"""
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    unit = int.from_bytes(digest[:8], "big") / float(1 << 64)
    return 1.0 + ratio * (2 * unit - 1)


def retry_delay_seconds(
    attempts: int, *, jitter_ratio: float = 0.0, seed: str = ""
) -> int:
    """失败 attempts 次后的等待秒数：300 × 2^(n-1)，封顶 1 天。

    `jitter_ratio` 大于 0 时按 `seed` 在上下浮动区间内偏移，把同时失败的多条
    投递的重试时刻打散；偏移后仍为正数且不超过封顶。未失败时固定返回 0。
    """
    if attempts <= 0:
        return 0
    base = min(RETRY_BASE_SECONDS * 2 ** (attempts - 1), RETRY_MAX_SECONDS)
    ratio = min(max(jitter_ratio, 0.0), MAX_BACKOFF_JITTER_RATIO)
    if ratio <= 0:
        return base
    delay = int(round(base * _jitter_factor(seed, ratio)))
    return min(max(1, delay), RETRY_MAX_SECONDS)


def payload_digest(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(raw).hexdigest()


def payload_dict(item: AlertDelivery) -> dict:
    """解析记录里的原始载荷；损坏或非对象时退回空字典，供详情展示与重发共用。"""
    try:
        payload = json.loads(item.payload or "{}")
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


async def record_delivery(
    session: AsyncSession,
    *,
    tenant_id: str,
    event: str,
    target: str,
    payload: dict,
    delivered: bool,
    related_id: str = "",
    error: str = "",
    channel: str = CHANNEL_WEBHOOK,
    now: datetime | None = None,
) -> AlertDelivery:
    """发送后落一条投递记录：失败写首次退避时间（含确定性抖动），成功清空。"""
    now = now or datetime.now(UTC)
    delay = retry_delay_seconds(
        1,
        jitter_ratio=get_settings().alert_delivery_retry_jitter_ratio,
        # 落库前还没有记录 ID，用事件 + 目标 + 通道派生种子
        seed=f"{event}:{target}:{channel}",
    )
    item = AlertDelivery(
        tenant_id=tenant_id or "",
        channel=channel,
        event=event,
        target=target[:512],
        payload=json.dumps(payload, ensure_ascii=False),
        payload_digest=payload_digest(payload),
        status=STATUS_SENT if delivered else STATUS_FAILED,
        attempts=1,
        last_error="" if delivered else (error or "推送失败")[:1000],
        related_id=related_id,
        next_attempt_at=None if delivered else now + timedelta(seconds=delay),
        created_at=now,
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return item


async def list_due(
    session: AsyncSession,
    *,
    limit: int = 50,
    now: datetime | None = None,
    tenant_id: str | None = None,
) -> list[AlertDelivery]:
    """到期且未达重试上限的失败记录，按下次尝试时间正序。"""
    now = now or datetime.now(UTC)
    conditions = [
        AlertDelivery.status == STATUS_FAILED,
        AlertDelivery.attempts < MAX_ATTEMPTS,
        AlertDelivery.next_attempt_at.is_not(None),
        AlertDelivery.next_attempt_at <= now,
    ]
    if tenant_id is not None:
        conditions.append(AlertDelivery.tenant_id == tenant_id)
    rows = await session.scalars(
        select(AlertDelivery)
        .where(*conditions)
        .order_by(
            AlertDelivery.next_attempt_at.asc(), AlertDelivery.created_at.asc()
        )
        .limit(limit)
    )
    return list(rows)


async def mark_attempt(
    session: AsyncSession,
    item: AlertDelivery,
    *,
    delivered: bool,
    error: str = "",
    now: datetime | None = None,
) -> AlertDelivery:
    """记录一次重试结果；达到上限后清空下次时间，停止自动重试。"""
    now = now or datetime.now(UTC)
    item.attempts = (item.attempts or 0) + 1
    item.status = STATUS_SENT if delivered else STATUS_FAILED
    item.last_error = "" if delivered else (error or "推送失败")[:1000]
    if delivered or item.attempts >= MAX_ATTEMPTS:
        item.next_attempt_at = None
    else:
        item.next_attempt_at = now + timedelta(
            seconds=retry_delay_seconds(
                item.attempts,
                jitter_ratio=get_settings().alert_delivery_retry_jitter_ratio,
                seed=f"{item.id or item.related_id}:{item.attempts}",
            )
        )
    await session.commit()
    await session.refresh(item)
    return item


async def post_payload(
    target: str, payload: dict, *, timeout: float | None = None
) -> tuple[bool, str]:
    """按记录里的地址重发 JSON；网络与远端异常只返回错误，不抛出。"""
    if not target.strip():
        return False, "未配置投递地址"
    try:
        async with httpx.AsyncClient(timeout=timeout or SEND_TIMEOUT_SECONDS) as client:
            response = await client.post(target, json=payload)
            response.raise_for_status()
    except Exception as exc:  # noqa: BLE001 重试失败不能中断脚本
        logger.warning("通知重投失败：target=%s error=%s", target, exc)
        return False, str(exc)[:500]
    return True, ""


async def dispatch(
    item: AlertDelivery,
    payload: dict,
    *,
    sender: Sender | None = None,
) -> tuple[bool, str]:
    """按记录的通道重发；邮件走 SMTP，其余按 Webhook 处理，`sender` 仅测试注入。"""
    if sender is not None:
        return await sender(item.target, payload)
    if item.channel == CHANNEL_EMAIL:
        subject, body = email_channel.payload_email(payload)
        return await email_channel.send_email(
            email_channel.split_recipients(item.target), subject, body
        )
    return await post_payload(item.target, payload)


async def retry_due(
    session: AsyncSession,
    *,
    limit: int = 50,
    dry_run: bool = False,
    sender: Sender | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    """重投到期失败记录；`dry_run` 只统计不发送。"""
    rows = await list_due(session, limit=limit, now=now)
    report = {"due": len(rows), "attempted": 0, "succeeded": 0, "failed": 0}
    if dry_run:
        return report
    for item in rows:
        delivered, error = await dispatch(item, payload_dict(item), sender=sender)
        await mark_attempt(session, item, delivered=delivered, error=error, now=now)
        report["attempted"] += 1
        report["succeeded" if delivered else "failed"] += 1
    return report


async def retry_one(
    session: AsyncSession,
    item: AlertDelivery,
    *,
    sender: Sender | None = None,
    now: datetime | None = None,
) -> AlertDelivery:
    """手动重投一条失败记录；不改自动重试上限，结果写回记录。"""
    delivered, error = await dispatch(item, payload_dict(item), sender=sender)
    return await mark_attempt(session, item, delivered=delivered, error=error, now=now)


async def get_record(
    session: AsyncSession, tenant_id: str, delivery_id: str
) -> AlertDelivery | None:
    """按租户取一条投递记录；跨租户与不存在都按不存在处理。"""
    item = await session.get(AlertDelivery, delivery_id)
    if item is None or item.tenant_id != tenant_id:
        return None
    return item


async def retry_many(
    session: AsyncSession,
    items: list[AlertDelivery],
    *,
    sender: Sender | None = None,
    now: datetime | None = None,
) -> dict:
    """批量手动重投：逐条发送并写回结果，返回汇总与逐条结果。

    调用方必须先整体校验（存在、属于本租户、状态为失败）再调用，
    这里不做部分校验，避免发送到一半才发现参数不合法。
    """
    results: list[dict] = []
    for item in items:
        updated = await retry_one(session, item, sender=sender, now=now)
        results.append(
            {
                "id": updated.id,
                "delivered": updated.status == STATUS_SENT,
                "attempts": updated.attempts,
                "error": updated.last_error,
            }
        )
    succeeded = sum(1 for row in results if row["delivered"])
    return {
        "attempted": len(results),
        "succeeded": succeeded,
        "failed": len(results) - succeeded,
        "items": results,
    }


async def list_records(
    session: AsyncSession,
    tenant_id: str,
    *,
    status: str | None = None,
    event: str | None = None,
    reason: str | None = None,
    channel: str | None = None,
    related_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[AlertDelivery], int]:
    """租户内的投递记录分页，按创建时间倒序；可按状态、事件、失败原因、通道、关联对象与时间过滤。"""
    conditions = [AlertDelivery.tenant_id == tenant_id]
    if status:
        conditions.append(AlertDelivery.status == status)
    if event:
        conditions.append(AlertDelivery.event == event)
    if channel:
        conditions.append(AlertDelivery.channel == channel)
    if related_id:
        conditions.append(AlertDelivery.related_id == related_id)
    if since is not None:
        conditions.append(AlertDelivery.created_at >= since)
    if until is not None:
        conditions.append(AlertDelivery.created_at <= until)
    wanted = (reason or "").strip()
    if not wanted:
        total = await session.scalar(
            select(func.count()).select_from(AlertDelivery).where(*conditions)
        )
        rows = await session.scalars(
            select(AlertDelivery)
            .where(*conditions)
            .order_by(AlertDelivery.created_at.desc(), AlertDelivery.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(rows), int(total or 0)
    # 失败原因是错误文本的启发式归类，无法在 SQL 过滤：只取失败记录、读时过滤后再分页
    conditions.append(AlertDelivery.status == STATUS_FAILED)
    rows = list(
        await session.scalars(
            select(AlertDelivery)
            .where(*conditions)
            .order_by(AlertDelivery.created_at.desc(), AlertDelivery.id.desc())
        )
    )
    matched = [
        item for item in rows if classify_failure_reason(item.last_error or "") == wanted
    ]
    return matched[offset : offset + limit], len(matched)


async def purge_sent(
    session: AsyncSession,
    *,
    days: int = PURGE_DEFAULT_DAYS,
    dry_run: bool = False,
    now: datetime | None = None,
) -> int:
    """删除超过保留期的已送达记录并返回条数；失败记录保留待处理。

    `dry_run` 只统计不删除；保留天数必须为正，避免误清空全部历史。
    """
    if days <= 0:
        raise ValueError("保留天数必须大于 0")
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    condition = (
        AlertDelivery.status == STATUS_SENT,
        AlertDelivery.created_at < cutoff,
    )
    if dry_run:
        total = await session.scalar(
            select(func.count()).select_from(AlertDelivery).where(*condition)
        )
        return int(total or 0)
    result = await session.execute(
        delete(AlertDelivery)
        .where(*condition)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return int(result.rowcount or 0)
