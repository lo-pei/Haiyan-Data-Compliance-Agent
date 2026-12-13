"""安全事件通知：Webhook 与邮件双通道。

`IDCA_INCIDENT_ALERT_WEBHOOK_URL` 与 `IDCA_INCIDENT_ALERT_RECIPIENTS` 都留空时视为未配置，
由接口返回 422；配置了哪个通道就发哪个，各通道独立 best-effort，并逐通道写
`alert_deliveries`（event=`incident_notification`），失败不影响事件本身。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import httpx

from idca.domains.compliance.remediation_alerts import parse_recipients
from idca.platform import alert_delivery, email as email_channel
from idca.platform.config import get_settings
from idca.platform.models import DataIncident

logger = logging.getLogger(__name__)

EVENT = "incident_notification"
SEVERITY_LABELS = {"high": "高危", "medium": "中危", "low": "低危"}
STATUS_LABELS = {
    "reported": "已登记",
    "assessing": "评估中",
    "notifying": "通知中",
    "closed": "已关闭",
}


def build_payload(item: DataIncident) -> dict:
    """事件通知载荷：只含事件元信息，不含描述与措施正文。"""
    return {
        "event": EVENT,
        "tenant_id": item.tenant_id,
        "incident_id": item.id,
        "title": item.title,
        "severity": item.severity,
        "status": item.status,
        "categories": item.categories or [],
        "affected_count": item.affected_count,
        "discovered_at": item.discovered_at.isoformat(),
        "notify_regulator": item.notify_regulator,
        "notify_individuals": item.notify_individuals,
        "occurred_at": datetime.now(UTC).isoformat(),
    }


def build_email(payload: dict) -> tuple[str, str]:
    severity = SEVERITY_LABELS.get(payload["severity"], payload["severity"])
    status = STATUS_LABELS.get(payload["status"], payload["status"])
    categories = "、".join(payload["categories"]) or "—"
    regulator = "需要" if payload["notify_regulator"] else "不需要"
    individuals = "需要" if payload["notify_individuals"] else "不需要"
    subject = f"[IDCA] 安全事件通知：{payload['title']}"
    body = (
        f"安全事件：{payload['title']}\n"
        f"严重程度：{severity}\n"
        f"状态：{status}\n"
        f"类别：{categories}\n"
        f"影响人数：{payload['affected_count']}\n"
        f"发现时间：{payload['discovered_at']}\n"
        f"通知义务：监管 {regulator}；个人 {individuals}\n\n"
        "请登录 IDCA 查看事件详情，并在 72 小时时限内完成上报或通知。\n"
    )
    return subject, body


async def _send_webhook(payload: dict) -> tuple[bool, str]:
    settings = get_settings()
    url = settings.incident_alert_webhook_url.strip()
    if not url:
        return False, "未配置 Webhook"
    try:
        async with httpx.AsyncClient(
            timeout=settings.incident_alert_webhook_timeout_seconds
        ) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()
    except Exception as exc:  # noqa: BLE001 通知失败不影响事件本身
        logger.warning(
            "事件通知推送失败：incident=%s error=%s", payload.get("incident_id"), exc
        )
        return False, str(exc)[:500]
    return True, ""


async def notify_incident(session, item: DataIncident) -> list[dict]:
    """按配置发送 Webhook / 邮件并逐通道落投递记录；未配置任何通道抛 ValueError。"""
    settings = get_settings()
    recipients = parse_recipients(settings.incident_alert_recipients)
    url = settings.incident_alert_webhook_url.strip()
    if not recipients and not url:
        raise ValueError(
            "未配置事件通知通道（IDCA_INCIDENT_ALERT_RECIPIENTS / "
            "IDCA_INCIDENT_ALERT_WEBHOOK_URL）"
        )
    payload = build_payload(item)
    results: list[dict] = []
    if url:
        delivered, error = await _send_webhook(payload)
        await alert_delivery.record_delivery(
            session,
            tenant_id=item.tenant_id,
            event=EVENT,
            target=url,
            payload=payload,
            delivered=delivered,
            related_id=item.id,
            error=error,
            channel=alert_delivery.CHANNEL_WEBHOOK,
        )
        results.append({"channel": "webhook", "delivered": delivered, "error": error})
    if recipients:
        subject, body = build_email(payload)
        delivered, error = await email_channel.send_email(recipients, subject, body)
        await alert_delivery.record_delivery(
            session,
            tenant_id=item.tenant_id,
            event=EVENT,
            target=",".join(recipients),
            payload=payload,
            delivered=delivered,
            related_id=item.id,
            error=error,
            channel=alert_delivery.CHANNEL_EMAIL,
        )
        results.append({"channel": "email", "delivered": delivered, "error": error})
    return results
