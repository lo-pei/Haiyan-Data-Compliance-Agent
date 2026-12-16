"""安全事件通知：Webhook 与邮件双通道。

`IDCA_INCIDENT_ALERT_WEBHOOK_URL` 与 `IDCA_INCIDENT_ALERT_RECIPIENTS` 都留空时视为未配置，
由接口返回 422；配置了哪个通道就发哪个，各通道独立 best-effort，并逐通道写
`alert_deliveries`（event=`incident_notification`），失败不影响事件本身。
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime

import httpx

from idca.domains.compliance.remediation_alerts import parse_recipients
from idca.platform import alert_delivery
from idca.platform import email as email_channel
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
# 邮件模板：租户可在设置页覆盖主题与正文，占位符统一用 {{name}}，与整改邮件模板一致
DEFAULT_EMAIL_SUBJECT = "[IDCA] 安全事件通知：{{title}}"
DEFAULT_EMAIL_BODY = (
    "安全事件：{{title}}\n"
    "严重程度：{{severity}}\n"
    "状态：{{status}}\n"
    "类别：{{categories}}\n"
    "影响人数：{{affected_count}}\n"
    "发现时间：{{discovered_at}}\n"
    "通知义务：监管 {{notify_regulator}}；个人 {{notify_individuals}}\n\n"
    "请登录 IDCA 查看事件详情，并在 72 小时时限内完成上报或通知。\n"
)
EMAIL_TEMPLATE_PLACEHOLDERS = (
    "title",
    "severity",
    "status",
    "categories",
    "affected_count",
    "discovered_at",
    "notify_regulator",
    "notify_individuals",
)
MAX_EMAIL_SUBJECT_LENGTH = 200
MAX_EMAIL_BODY_LENGTH = 4000
_PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*([a-zA-Z_]+)\s*\}\}")


def template_fields(text: str) -> set[str]:
    """提取模板中的 {{name}} 占位符名，供设置接口按白名单校验。"""
    return {match.group(1) for match in _PLACEHOLDER_PATTERN.finditer(text)}


def test_payload() -> dict:
    """模板测试发送用的样例载荷：字段与真实事件一致，值固定便于核对渲染。"""
    return {
        "title": "模板测试事件",
        "severity": "high",
        "status": "reported",
        "categories": ["账号信息", "联系方式"],
        "affected_count": 150,
        "discovered_at": datetime.now(UTC).isoformat(),
        "notify_regulator": True,
        "notify_individuals": False,
    }


def render_template(text: str, values: dict[str, str]) -> str:
    """渲染 {{name}}；未知占位符渲染为空串，单花括号按普通文本保留。"""
    return _PLACEHOLDER_PATTERN.sub(
        lambda match: values.get(match.group(1), ""), text
    )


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


def template_values(payload: dict) -> dict[str, str]:
    """把事件载荷转成模板占位符值（严重程度/状态/类别做中文与连接处理）。"""
    return {
        "title": str(payload.get("title") or ""),
        "severity": SEVERITY_LABELS.get(
            payload.get("severity", ""), str(payload.get("severity") or "")
        ),
        "status": STATUS_LABELS.get(
            payload.get("status", ""), str(payload.get("status") or "")
        ),
        "categories": "、".join(payload.get("categories") or []) or "—",
        "affected_count": str(payload.get("affected_count", 0)),
        "discovered_at": str(payload.get("discovered_at") or ""),
        "notify_regulator": "需要" if payload.get("notify_regulator") else "不需要",
        "notify_individuals": "需要" if payload.get("notify_individuals") else "不需要",
    }


def build_email(payload: dict, template: dict | None = None) -> tuple[str, str]:
    """按租户模板渲染邮件；`template` 为空时使用内置默认模板。"""
    values = template_values(payload)
    subject_template = (template or {}).get("subject") or DEFAULT_EMAIL_SUBJECT
    body_template = (template or {}).get("body") or DEFAULT_EMAIL_BODY
    return render_template(subject_template, values), render_template(
        body_template, values
    )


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
        # 延迟导入避免与设置服务形成模块级循环依赖
        from idca.domains.settings.service import SettingsService

        _, template = await SettingsService(session).incident_email_template(
            item.tenant_id
        )
        subject, body = build_email(payload, template)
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
