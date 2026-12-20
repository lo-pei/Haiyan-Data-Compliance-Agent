"""整改提醒与超期升级：临近到期写一次提醒，逾期写一次升级。

两类动作都只置位一次（`reminder_sent_at` / `escalated_at`），巡检重复执行不会重复写审计，
也不会重复推送通知。通知通道为 Webhook（`IDCA_REMEDIATION_ALERT_WEBHOOK_URL`）与邮件
（`IDCA_SMTP_HOST`）二选一或并存，均未配置时只写审计；任一通道成功即算通知成功，
全部失败才写失败审计，且不回滚已置位的提醒/升级状态。
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.compliance import remediation_alerts
from idca.domains.compliance.remediation_notify import record_delivery_safely
from idca.domains.settings.service import SettingsService
from idca.platform import alert_delivery
from idca.platform import email as email_channel
from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory
from idca.platform.models import RemediationTask
from idca.platform.pacing import instance_start_offset

logger = logging.getLogger(__name__)
STOP_GRACE_SECONDS = 5.0
OPEN_STATUSES = ("open", "in_progress", "pending_review")


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _aware_due(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def _audit(
    session: AsyncSession,
    event: str,
    item: RemediationTask,
    *,
    now: datetime,
    detail: dict | None = None,
) -> None:
    await record_audit(
        session,
        event=event,
        context=AuditContext(trace_id="remediation-watch-worker"),
        tenant_id=item.tenant_id,
        actor_email="remediation-watch",
        detail={
            "task_id": item.id,
            "title": item.title,
            "status": item.status,
            "owner_email": item.owner_email,
            "due_at": _aware(item.due_at).isoformat() if item.due_at else "",
            "checked_at": now.isoformat(),
            **(detail or {}),
        },
    )


async def _notify(
    session: AsyncSession,
    event: str,
    item: RemediationTask,
    *,
    now: datetime,
    detail: dict,
    summary: dict[str, int],
) -> None:
    """Webhook 与邮件各自独立发送：任一通道成功即算通知成功，全部失败才算失败。"""
    settings = get_settings()
    webhook_url = settings.remediation_alert_webhook_url.strip()
    # 接收人与邮件模板按租户配置取，未覆盖时回落全局/内置默认（CR-167、CR-171）
    service = SettingsService(session)
    recipients = await service.alert_recipients_for(item.tenant_id, item.severity)
    _, templates, _ = await service.remediation_email_templates(item.tenant_id)
    email_targets = remediation_alerts.email_recipients(item.owner_email, recipients)
    use_email = bool(email_targets) and email_channel.smtp_configured()
    if not webhook_url and not use_email:
        return
    payload = remediation_alerts.build_payload(
        event=event,
        tenant_id=item.tenant_id,
        task_id=item.id,
        title=item.title,
        status=item.status,
        severity=item.severity,
        owner_email=item.owner_email,
        due_at=_aware(item.due_at),
        checked_at=now,
        recipients=recipients,
        hours_left=detail.get("hours_left"),
        overdue_hours=detail.get("overdue_hours"),
    )
    results: dict[str, bool] = {}
    if webhook_url:
        results["webhook"] = await remediation_alerts.send_alert(payload)
        await record_delivery_safely(
            session,
            item=item,
            event=event,
            channel=alert_delivery.CHANNEL_WEBHOOK,
            target=webhook_url,
            payload=payload,
            delivered=results["webhook"],
        )
    if use_email:
        delivered, error = await remediation_alerts.send_email_alert(
            payload,
            item.owner_email,
            recipients=email_targets,
            templates=templates,
        )
        results["email"] = delivered
        await record_delivery_safely(
            session,
            item=item,
            event=event,
            channel=alert_delivery.CHANNEL_EMAIL,
            target=", ".join(email_targets),
            payload=payload,
            delivered=delivered,
            error=error,
        )

    delivered_any = any(results.values())
    await _audit(
        session,
        "remediation_task_notified" if delivered_any else "remediation_task_notify_failed",
        item,
        now=now,
        detail={
            "notify_event": event,
            "channel": ",".join(results),
            "channels": results,
            "recipients": recipients,
            "email_recipients": email_targets,
        },
    )
    summary["notified" if delivered_any else "notify_failed"] += 1


async def claim_escalation(session: AsyncSession, task_id: str, now: datetime) -> bool:
    """原子领取「升级」置位：条件更新只命中开放且从未升级的任务（CR-327）。

    并发巡检（多副本或重入）同时读到未置位时，只有一个 UPDATE 能命中行；
    其余 rowcount=0 直接跳过，不会再写审计或重复推送通知。
    """
    result = await session.execute(
        update(RemediationTask)
        .where(
            RemediationTask.id == task_id,
            RemediationTask.status.in_(OPEN_STATUSES),
            RemediationTask.escalated_at.is_(None),
        )
        .values(escalated_at=now)
    )
    await session.commit()
    return result.rowcount == 1


async def claim_reminder(session: AsyncSession, task_id: str, now: datetime) -> bool:
    """原子领取「提醒」置位：仅开放、未提醒且未升级的任务能被置位（CR-327）。"""
    result = await session.execute(
        update(RemediationTask)
        .where(
            RemediationTask.id == task_id,
            RemediationTask.status.in_(OPEN_STATUSES),
            RemediationTask.reminder_sent_at.is_(None),
            RemediationTask.escalated_at.is_(None),
        )
        .values(reminder_sent_at=now)
    )
    await session.commit()
    return result.rowcount == 1


async def run_remediation_watch(
    *, now: datetime | None = None, reminder_hours: int | None = None
) -> dict[str, int]:
    """扫描未关闭任务：临近到期提醒、逾期升级，并推送通知；单任务异常不影响其它任务。"""
    now = now or datetime.now(UTC)
    hours = (
        get_settings().remediation_reminder_hours if reminder_hours is None else reminder_hours
    )
    window_end = now + timedelta(hours=max(hours, 0))
    summary = {"reminded": 0, "escalated": 0, "notified": 0, "notify_failed": 0}

    async with get_session_factory()() as session:
        # 只取 id：每个任务按需在独立会话里重读，避免整轮巡检把全部任务实体载入内存
        task_ids = list(
            await session.scalars(
                select(RemediationTask.id).where(
                    RemediationTask.status.in_(OPEN_STATUSES),
                    RemediationTask.due_at.is_not(None),
                )
            )
        )

    for task_id in task_ids:
        async with get_session_factory()() as session:
            item = await session.get(RemediationTask, task_id)
            if item is None or item.due_at is None:
                continue
            due = _aware_due(item.due_at)
            try:
                if due < now:
                    # 领取即校验：期间被关闭/已升级的任务 rowcount=0，不解锁审计与通知
                    if not await claim_escalation(session, task_id, now):
                        continue
                    await session.refresh(item)
                    detail = {"overdue_hours": round((now - due).total_seconds() / 3600, 1)}
                    await _audit(
                        session, "remediation_task_escalated", item, now=now, detail=detail
                    )
                    summary["escalated"] += 1
                    await _notify(
                        session,
                        "remediation_task_escalated",
                        item,
                        now=now,
                        detail=detail,
                        summary=summary,
                    )
                elif now <= due <= window_end:
                    if not await claim_reminder(session, task_id, now):
                        continue
                    await session.refresh(item)
                    detail = {"hours_left": round((due - now).total_seconds() / 3600, 1)}
                    await _audit(
                        session, "remediation_task_reminded", item, now=now, detail=detail
                    )
                    summary["reminded"] += 1
                    await _notify(
                        session,
                        "remediation_task_reminded",
                        item,
                        now=now,
                        detail=detail,
                        summary=summary,
                    )
            except Exception:  # noqa: BLE001 单任务失败不应中断整轮巡检
                logger.warning("整改提醒巡检失败：task=%s", task_id, exc_info=True)
    return summary


class RemediationWatchWorker:
    """进程内巡检；`IDCA_REMEDIATION_WATCH_INTERVAL_MINUTES` 为 0 时不启动。"""

    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()

    async def start(self) -> None:
        if get_settings().remediation_watch_interval_minutes <= 0:
            return
        self._stopping.clear()
        self._task = asyncio.create_task(
            self._loop(), name="idca-remediation-watch-worker"
        )

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is None:
            return
        self._stopping.set()
        try:
            await asyncio.wait_for(task, timeout=STOP_GRACE_SECONDS)
        except TimeoutError:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _loop(self) -> None:
        settings = get_settings()
        poll = max(settings.remediation_watch_interval_minutes * 60, 30.0)
        offset = instance_start_offset(
            poll, settings.watch_instance_index, settings.watch_instance_count
        )
        if offset > 0:
            # 多副本错峰：首轮提醒巡检推迟到周期内的均匀位置，避免各副本同时扫描任务
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), timeout=offset)
        while not self._stopping.is_set():
            try:
                summary = await run_remediation_watch()
                if summary["reminded"] or summary["escalated"]:
                    logger.info(
                        "整改提醒巡检：提醒 %s 个，升级 %s 个，通知成功 %s 条，失败 %s 条",
                        summary["reminded"],
                        summary["escalated"],
                        summary["notified"],
                        summary["notify_failed"],
                    )
            except Exception:  # noqa: BLE001 巡检失败不应让 worker 退出
                logger.warning("整改提醒巡检失败", exc_info=True)
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), timeout=poll)
