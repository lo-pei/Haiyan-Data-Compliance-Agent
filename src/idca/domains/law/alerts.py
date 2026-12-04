"""法规来源抓取失败告警：跨阈值与恢复时推送 Webhook 与邮件。

只在「跨过阈值」的那一刻通知：连续失败达到 `IDCA_LAW_WATCH_ALERT_THRESHOLD`
发 `law_source_failed`，从阈值以上清零发 `law_source_recovered`，避免每次失败都重复推送。
Webhook（`IDCA_LAW_WATCH_ALERT_WEBHOOK_URL`）与邮件（`IDCA_SMTP_HOST` +
`IDCA_LAW_WATCH_ALERT_RECIPIENTS`）可并存，留空的通道不发送；发送失败只记应用日志，
不影响巡检与来源状态，由投递记录与重投脚本兜底。

另有一类不按阈值去重的告警：开启 `IDCA_LAW_WATCH_AUTO_DRAFT` 后自动建单失败，
按同一组通道发一次 `law_source_draft_failed`（一次内容变化只建单一次，不会反复推送），
提示人工补建更新单。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import httpx

from idca.platform import email as email_channel
from idca.platform.config import get_settings
from idca.platform.models import LawSourceWatch

logger = logging.getLogger(__name__)

EVENT_SOURCE_FAILED = "law_source_failed"
EVENT_SOURCE_RECOVERED = "law_source_recovered"
EVENT_DRAFT_FAILED = "law_source_draft_failed"


def should_notify(previous: int, current: int, threshold: int) -> str:
    """跨阈值才通知：失败达到阈值发 failed，从阈值以上清零发 recovered。"""
    threshold = max(1, threshold)
    if previous < threshold <= current:
        return EVENT_SOURCE_FAILED
    if previous >= threshold > current:
        return EVENT_SOURCE_RECOVERED
    return ""


def build_payload(
    *,
    event: str,
    source: LawSourceWatch,
    previous_failures: int,
    threshold: int,
    now: datetime | None = None,
) -> dict:
    return {
        "event": event,
        "source_id": source.id,
        "law_code": source.law_code,
        "law_name": source.law_name,
        "url": source.url,
        "status": source.status,
        "consecutive_failures": source.consecutive_failures or 0,
        "previous_failures": previous_failures,
        "threshold": threshold,
        "last_error": source.error,
        "last_checked_at": (
            source.last_checked_at.isoformat() if source.last_checked_at else None
        ),
        "occurred_at": (now or datetime.now(UTC)).isoformat(),
    }


def build_draft_failure_payload(
    *,
    source: LawSourceWatch,
    error: str,
    now: datetime | None = None,
) -> dict:
    """自动建单失败的告警载荷：只带来源与错误摘要，不包含正文。"""
    return {
        "event": EVENT_DRAFT_FAILED,
        "source_id": source.id,
        "law_code": source.law_code,
        "law_name": source.law_name,
        "url": source.url,
        "content_hash": source.content_hash,
        "changed_sections": list(source.changed_sections or [])[:50],
        "error": error[:500],
        "occurred_at": (now or datetime.now(UTC)).isoformat(),
    }


def parse_recipients(raw: str) -> list[str]:
    """逗号或分号分隔，去空去重、保持原顺序。"""
    return email_channel.split_recipients(raw)


def email_recipients() -> list[str]:
    """配置的告警收件人；留空表示不启用邮件通道。"""
    return parse_recipients(get_settings().law_watch_alert_recipients)


async def send_alert(payload: dict) -> bool:
    """best-effort 推送：未配置 URL 直接跳过，网络与远端异常只记日志。"""
    settings = get_settings()
    url = settings.law_watch_alert_webhook_url.strip()
    if not url:
        return False
    try:
        async with httpx.AsyncClient(
            timeout=settings.law_watch_alert_webhook_timeout_seconds
        ) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()
    except Exception as exc:  # noqa: BLE001 告警失败不能影响巡检
        logger.warning(
            "法规来源告警推送失败：event=%s source=%s error=%s",
            payload.get("event"),
            payload.get("source_id"),
            exc,
        )
        return False
    logger.info(
        "法规来源告警已推送：event=%s law=%s failures=%s",
        payload.get("event"),
        payload.get("law_code"),
        payload.get("consecutive_failures"),
    )
    return True


async def send_email_alert(payload: dict, recipients: list[str]) -> tuple[bool, str]:
    """best-effort 邮件：收件人为空或 SMTP 未配置时返回失败原因，不抛出。"""
    targets = [item.strip() for item in recipients if item and item.strip()]
    if not targets:
        return False, "未配置收件人"
    subject, body = email_channel.payload_email(payload)
    delivered, error = await email_channel.send_email(targets, subject, body)
    if not delivered:
        logger.warning(
            "法规来源邮件告警失败：event=%s source=%s error=%s",
            payload.get("event"),
            payload.get("source_id"),
            error,
        )
    return delivered, error
