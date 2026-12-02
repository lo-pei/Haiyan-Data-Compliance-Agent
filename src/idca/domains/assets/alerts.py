"""同步告警通知：跨阈值时推送 Webhook。

只在「跨过阈值」的那一刻通知：失败次数达到阈值发 `sync_failed`，从阈值以上
清零发 `sync_recovered`，避免每次失败都重复推送。Webhook 留空即关闭；
发送失败只记应用日志，不影响同步主流程。
"""

import logging
from datetime import UTC, datetime

import httpx

from idca.platform.config import get_settings

logger = logging.getLogger(__name__)

EVENT_SYNC_FAILED = "sync_failed"
EVENT_SYNC_RECOVERED = "sync_recovered"


def should_notify(previous: int, current: int, threshold: int) -> str:
    """跨阈值才通知：失败达到阈值发 failed，从阈值以上清零发 recovered。"""
    threshold = max(1, threshold)
    if previous < threshold <= current:
        return EVENT_SYNC_FAILED
    if previous >= threshold > current:
        return EVENT_SYNC_RECOVERED
    return ""


def build_payload(
    *,
    event: str,
    tenant_id: str,
    source_id: str,
    name: str,
    kind: str,
    status: str,
    consecutive_failures: int,
    previous_failures: int,
    threshold: int,
    last_error: str,
    last_attempt_at: datetime | None,
) -> dict:
    return {
        "event": event,
        "tenant_id": tenant_id,
        "source_id": source_id,
        "name": name,
        "kind": kind,
        "status": status,
        "consecutive_failures": consecutive_failures,
        "previous_failures": previous_failures,
        "threshold": threshold,
        "last_error": last_error,
        "last_attempt_at": last_attempt_at.isoformat() if last_attempt_at else None,
        "occurred_at": datetime.now(UTC).isoformat(),
    }


async def send_alert(payload: dict) -> bool:
    """best-effort 推送：未配置 URL 直接跳过，网络与远端异常只记日志。"""
    settings = get_settings()
    url = settings.asset_alert_webhook_url.strip()
    if not url:
        return False
    try:
        async with httpx.AsyncClient(
            timeout=settings.asset_alert_webhook_timeout_seconds
        ) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()
    except Exception as exc:  # noqa: BLE001 通知失败不能影响同步结果
        logger.warning(
            "同步告警推送失败：event=%s error=%s", payload.get("event"), exc
        )
        return False
    logger.info(
        "同步告警已推送：event=%s source=%s",
        payload.get("event"),
        payload.get("source_id"),
    )
    return True
