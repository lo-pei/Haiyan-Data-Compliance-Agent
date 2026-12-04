"""整改任务事件的主动通知：目前用于转派时告知新责任人。

复用整改告警的 Webhook（`IDCA_REMEDIATION_ALERT_WEBHOOK_URL`）与邮件（`IDCA_SMTP_HOST`）通道；
Webhook 载荷的 `recipients` 按任务严重度取租户配置的接收人（未覆盖回落全局，
CR-167 `SettingsService.alert_recipients_for`）供接收方路由；邮件收件人固定为新责任人——
转派通知的意图就是让接手人知道任务已转给自己，不受接收人配置影响。
每次发送按通道写投递记录（失败进入既有重试脚本），并写通知成功/失败审计；
发送全程 best-effort，失败不影响转派本身。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.compliance import remediation_alerts
from idca.domains.settings.service import SettingsService
from idca.platform import alert_delivery
from idca.platform import email as email_channel
from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.models import RemediationTask

logger = logging.getLogger(__name__)
TRANSFER_EVENT = "remediation_task_transferred"


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def record_delivery_safely(
    session: AsyncSession,
    *,
    item: RemediationTask,
    event: str,
    channel: str,
    target: str,
    payload: dict,
    delivered: bool,
    error: str = "",
) -> None:
    """投递记录写入失败不影响通知与审计。"""
    try:
        await alert_delivery.record_delivery(
            session,
            tenant_id=item.tenant_id,
            event=event,
            target=target,
            payload=payload,
            delivered=delivered,
            related_id=item.id,
            channel=channel,
            error=error,
        )
    except Exception:  # noqa: BLE001 投递记录失败不影响通知与审计
        logger.warning("整改通知投递记录写入失败：task=%s", item.id, exc_info=True)


async def notify_transfer(
    session: AsyncSession,
    item: RemediationTask,
    *,
    previous_owner: str,
    actor_email: str,
    now: datetime | None = None,
    trace_id: str = "",
) -> dict[str, bool]:
    """转派后通知新责任人；两个通道都未配置时不发送、不写审计，返回空字典。"""
    settings = get_settings()
    webhook_url = settings.remediation_alert_webhook_url.strip()
    owner = (item.owner_email or "").strip()
    use_email = bool(owner) and email_channel.smtp_configured()
    if not webhook_url and not use_email:
        return {}

    now = now or datetime.now(UTC)
    # 接收人与邮件模板按租户配置取，未覆盖时回落全局/内置默认（CR-167、CR-171）
    service = SettingsService(session)
    recipients = await service.alert_recipients_for(item.tenant_id, item.severity)
    _, templates, _ = await service.remediation_email_templates(item.tenant_id)
    payload = remediation_alerts.build_payload(
        event=TRANSFER_EVENT,
        tenant_id=item.tenant_id,
        task_id=item.id,
        title=item.title,
        status=item.status,
        severity=item.severity,
        owner_email=owner,
        due_at=_aware(item.due_at),
        checked_at=now,
        recipients=recipients,
        previous_owner=previous_owner,
        actor_email=actor_email,
    )
    results: dict[str, bool] = {}
    if webhook_url:
        results["webhook"] = await remediation_alerts.send_alert(payload)
        await record_delivery_safely(
            session,
            item=item,
            event=TRANSFER_EVENT,
            channel=alert_delivery.CHANNEL_WEBHOOK,
            target=webhook_url,
            payload=payload,
            delivered=results["webhook"],
        )
    if use_email:
        subject, body = email_channel.email_content(payload, templates)
        delivered, error = await email_channel.send_email([owner], subject, body)
        results["email"] = delivered
        await record_delivery_safely(
            session,
            item=item,
            event=TRANSFER_EVENT,
            channel=alert_delivery.CHANNEL_EMAIL,
            target=owner,
            payload=payload,
            delivered=delivered,
            error=error,
        )

    delivered_any = any(results.values())
    await record_audit(
        session,
        event="remediation_task_notified" if delivered_any else "remediation_task_notify_failed",
        context=AuditContext(trace_id=trace_id or "remediation-transfer"),
        tenant_id=item.tenant_id,
        actor_email=actor_email,
        detail={
            "task_id": item.id,
            "title": item.title,
            "status": item.status,
            "owner_email": owner,
            "previous_owner": previous_owner,
            "notify_event": TRANSFER_EVENT,
            "channel": ",".join(results),
            "channels": results,
            "recipients": recipients,
            "email_recipients": [owner] if use_email else [],
        },
    )
    return results