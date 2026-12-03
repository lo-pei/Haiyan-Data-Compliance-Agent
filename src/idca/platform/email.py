"""SMTP 邮件通道：告警通知与失败重投共用。

未配置 `IDCA_SMTP_HOST` 或收件人时视为关闭；发送失败返回错误文本，由调用方决定是否留痕。
邮件正文是载荷的 JSON 文本，与 Webhook 保持同一份内容，便于对照排障。
"""

from __future__ import annotations

import asyncio
import json
import logging
import smtplib
from email.message import EmailMessage

from idca.platform.config import get_settings

logger = logging.getLogger(__name__)


def smtp_configured() -> bool:
    """是否配置了 SMTP 服务器；发件人与账号在发送时再校验。"""
    return bool(get_settings().smtp_host.strip())


def split_recipients(raw: str) -> list[str]:
    """逗号或分号分隔的收件人列表，去空去重并保持顺序。"""
    items = [item.strip() for item in (raw or "").replace(";", ",").split(",")]
    return list(dict.fromkeys(item for item in items if item))


def build_message(recipients: list[str], subject: str, body: str) -> tuple[str, EmailMessage]:
    """生成待发送邮件；发件人取 `IDCA_SMTP_FROM`，未配置时回落账号。"""
    settings = get_settings()
    sender = settings.smtp_from.strip() or settings.smtp_username.strip()
    if not sender:
        raise ValueError("未配置 SMTP 发件人（IDCA_SMTP_FROM）")
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = ", ".join(recipients)
    message.set_content(body)
    return sender, message


def _send_sync(recipients: list[str], subject: str, body: str) -> None:
    settings = get_settings()
    _, message = build_message(recipients, subject, body)
    with smtplib.SMTP(
        settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout_seconds
    ) as client:
        if settings.smtp_starttls:
            client.starttls()
        if settings.smtp_username:
            client.login(settings.smtp_username, settings.smtp_password)
        client.send_message(message)


async def send_email(recipients: list[str], subject: str, body: str) -> tuple[bool, str]:
    """best-effort 发送：未配置或失败只返回错误，不向调用方抛出。"""
    targets = [item.strip() for item in recipients if item and item.strip()]
    if not targets:
        return False, "未配置收件人"
    if not smtp_configured():
        return False, "未配置 SMTP 服务器"
    try:
        await asyncio.to_thread(_send_sync, targets, subject, body)
    except Exception as exc:  # noqa: BLE001 邮件失败不能中断告警流程
        logger.warning("邮件发送失败：to=%s error=%s", ",".join(targets), exc)
        return False, str(exc)[:500]
    logger.info("邮件已发送：to=%s subject=%s", ",".join(targets), subject)
    return True, ""


def payload_email(payload: dict) -> tuple[str, str]:
    """把告警载荷转成邮件主题与正文。"""
    event = str(payload.get("event") or "通知")
    title = str(payload.get("title") or "").strip()
    subject = f"[IDCA] {event}" + (f"：{title}" if title else "")
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    return subject, body
