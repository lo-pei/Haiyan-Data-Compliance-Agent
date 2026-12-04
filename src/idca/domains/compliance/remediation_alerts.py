"""整改提醒/升级的 Webhook 通知。

`IDCA_REMEDIATION_ALERT_WEBHOOK_URL` 留空即关闭；配置后把提醒与升级打成 JSON POST 出去，
接收人随载荷下发，怎么路由由接收方决定：默认取全局 `IDCA_REMEDIATION_ALERT_RECIPIENTS`
（逗号分隔），租户可在设置里按严重程度（high/medium/low）覆盖（CR-167，
`SettingsService.alert_recipients_for`）。
发送是 best-effort：失败只记日志，由调用方补写审计，不回滚提醒/升级状态；
同一任务同一动作只发一次，幂等由 `reminder_sent_at` / `escalated_at` 保证。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import httpx

from idca.platform import email as email_channel
from idca.platform.config import get_settings

logger = logging.getLogger(__name__)

# 与自动会签人（remediation.MAX_APPROVERS）同口径的按严重度分档与单档上限
ALERT_SEVERITIES = ("high", "medium", "low")
MAX_ALERT_RECIPIENTS = 10


def parse_recipients(raw: str) -> list[str]:
    """逗号或分号分隔，去空去重、保持原顺序。"""
    items = [item.strip() for item in raw.replace(";", ",").split(",")]
    return list(dict.fromkeys(item for item in items if item))


def email_recipients(
    owner_email: str, configured: list[str] | None = None
) -> list[str]:
    """邮件收件人：配置的接收人优先，为空时回落任务责任人。

    `configured` 为调用方已按租户/严重度解析好的接收人；缺省时取全局配置。
    """
    targets = (
        parse_recipients(get_settings().remediation_alert_recipients)
        if configured is None
        else configured
    )
    if targets:
        return list(targets)
    owner = (owner_email or "").strip()
    return [owner] if owner else []


def build_payload(
    *,
    event: str,
    tenant_id: str,
    task_id: str,
    title: str,
    status: str,
    severity: str,
    owner_email: str,
    due_at: datetime | None,
    checked_at: datetime,
    recipients: list[str],
    hours_left: float | None = None,
    overdue_hours: float | None = None,
    previous_owner: str = "",
    actor_email: str = "",
) -> dict:
    payload = {
        "event": event,
        "tenant_id": tenant_id,
        "task_id": task_id,
        "title": title,
        "status": status,
        "severity": severity,
        "owner_email": owner_email,
        "due_at": due_at.isoformat() if due_at else None,
        "checked_at": checked_at.isoformat(),
        "hours_left": hours_left,
        "overdue_hours": overdue_hours,
        "recipients": recipients,
        "occurred_at": datetime.now(UTC).isoformat(),
    }
    # 转派事件附带的来源信息；提醒/升级载荷保持原有键集不变
    if previous_owner:
        payload["previous_owner"] = previous_owner
    if actor_email:
        payload["actor_email"] = actor_email
    return payload


async def send_alert(payload: dict) -> bool:
    """best-effort 推送：未配置 URL 直接跳过，网络与远端异常只记日志。"""
    settings = get_settings()
    url = settings.remediation_alert_webhook_url.strip()
    if not url:
        return False
    try:
        async with httpx.AsyncClient(
            timeout=settings.remediation_alert_webhook_timeout_seconds
        ) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()
    except Exception as exc:  # noqa: BLE001 通知失败不能影响整改任务状态
        logger.warning(
            "整改通知推送失败：event=%s task=%s error=%s",
            payload.get("event"),
            payload.get("task_id"),
            exc,
        )
        return False
    logger.info(
        "整改通知已推送：event=%s task=%s recipients=%s",
        payload.get("event"),
        payload.get("task_id"),
        ",".join(payload.get("recipients") or []) or "-",
    )
    return True


async def send_email_alert(
    payload: dict,
    owner_email: str,
    *,
    recipients: list[str] | None = None,
    templates: dict | None = None,
) -> tuple[bool, str]:
    """best-effort 邮件通知：SMTP 未配置或收件人为空时直接返回失败。

    `recipients` 为调用方按租户/严重度解析好的接收人（缺省回落全局配置再回落责任人）；
    `templates` 为生效中的租户邮件模板，未传时按内置默认模板渲染（CR-171）。
    """
    targets = email_recipients(owner_email, recipients)
    subject, body = email_channel.email_content(payload, templates)
    delivered, error = await email_channel.send_email(targets, subject, body)
    if not delivered:
        logger.warning(
            "整改邮件通知失败：event=%s task=%s error=%s",
            payload.get("event"),
            payload.get("task_id"),
            error,
        )
    return delivered, error
