"""整改提醒/升级的 Webhook 通知。

`IDCA_REMEDIATION_ALERT_WEBHOOK_URL` 留空即关闭；配置后把提醒与升级打成 JSON POST 出去，
接收人由 `IDCA_REMEDIATION_ALERT_RECIPIENTS`（逗号分隔）随载荷下发，怎么路由由接收方决定。
发送是 best-effort：失败只记日志，由调用方补写审计，不回滚提醒/升级状态；
同一任务同一动作只发一次，幂等由 `reminder_sent_at` / `escalated_at` 保证。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import httpx

from idca.platform.config import get_settings

logger = logging.getLogger(__name__)


def parse_recipients(raw: str) -> list[str]:
    """逗号或分号分隔，去空去重、保持原顺序。"""
    items = [item.strip() for item in raw.replace(";", ",").split(",")]
    return list(dict.fromkeys(item for item in items if item))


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
) -> dict:
    return {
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
