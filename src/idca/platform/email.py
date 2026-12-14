"""SMTP 邮件通道：告警通知与失败重投共用。

未配置 `IDCA_SMTP_HOST` 或收件人时视为关闭；发送失败返回错误文本，由调用方决定是否留痕。
整改提醒/升级/转派三类通知按事件模板渲染可读正文（内置中文模板，租户可覆盖，
CR-171）；其它事件仍回落载荷 JSON 文本，与 Webhook 保持同一份内容，便于对照排障。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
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


# ---------- 整改通知邮件模板（CR-171）：内置默认 + 租户覆盖 ----------

# 支持模板化的通知事件，与 remediation_watch / remediation_notify 发出的事件一致
TEMPLATE_EVENTS = (
    "remediation_task_reminded",
    "remediation_task_escalated",
    "remediation_task_transferred",
)
MAX_TEMPLATE_SUBJECT_LENGTH = 200
MAX_TEMPLATE_BODY_LENGTH = 4000

_COMMON_PLACEHOLDERS = (
    "event",
    "tenant_id",
    "task_id",
    "title",
    "status",
    "severity",
    "owner_email",
    "due_at",
    "checked_at",
    "occurred_at",
)

# 每个事件可用的占位符；渲染时用载荷字段替换，缺失字段渲染为空串
TEMPLATE_PLACEHOLDERS: dict[str, tuple[str, ...]] = {
    "remediation_task_reminded": _COMMON_PLACEHOLDERS + ("hours_left",),
    "remediation_task_escalated": _COMMON_PLACEHOLDERS + ("overdue_hours",),
    "remediation_task_transferred": _COMMON_PLACEHOLDERS
    + ("previous_owner", "actor_email"),
}

# 内置默认模板：主题与旧版 payload_email 一致，正文改为可读中文（旧版为 JSON 文本）
DEFAULT_EMAIL_TEMPLATES: dict[str, dict[str, str]] = {
    "remediation_task_reminded": {
        "subject": "[IDCA] {{event}}：{{title}}",
        "body": (
            "您好，\n\n"
            "以下整改任务即将到期，请及时处理：\n\n"
            "- 任务编号：{{task_id}}\n"
            "- 任务标题：{{title}}\n"
            "- 当前状态：{{status}}\n"
            "- 风险等级：{{severity}}\n"
            "- 责任人：{{owner_email}}\n"
            "- 截止时间：{{due_at}}\n"
            "- 剩余小时：{{hours_left}}\n\n"
            "本邮件由 IDCA 智能数据合规平台自动发送（事件：{{event}}）。"
        ),
    },
    "remediation_task_escalated": {
        "subject": "[IDCA] {{event}}：{{title}}",
        "body": (
            "您好，\n\n"
            "以下整改任务已逾期，请尽快处理：\n\n"
            "- 任务编号：{{task_id}}\n"
            "- 任务标题：{{title}}\n"
            "- 当前状态：{{status}}\n"
            "- 风险等级：{{severity}}\n"
            "- 责任人：{{owner_email}}\n"
            "- 截止时间：{{due_at}}\n"
            "- 逾期小时：{{overdue_hours}}\n\n"
            "本邮件由 IDCA 智能数据合规平台自动发送（事件：{{event}}）。"
        ),
    },
    "remediation_task_transferred": {
        "subject": "[IDCA] {{event}}：{{title}}",
        "body": (
            "您好，\n\n"
            "以下整改任务已转派，请知悉：\n\n"
            "- 任务编号：{{task_id}}\n"
            "- 任务标题：{{title}}\n"
            "- 当前状态：{{status}}\n"
            "- 风险等级：{{severity}}\n"
            "- 新责任人：{{owner_email}}\n"
            "- 原责任人：{{previous_owner}}\n"
            "- 操作人：{{actor_email}}\n"
            "- 截止时间：{{due_at}}\n\n"
            "本邮件由 IDCA 智能数据合规平台自动发送（事件：{{event}}）。"
        ),
    },
}

_PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*\}\}")


def template_sample_payload(event: str) -> dict:
    """模板预览/测试发送用的固定样例载荷：字段与真实通知一致，值固定便于核对。"""
    payload: dict = {
        "event": event,
        "tenant_id": "00000000-0000-0000-0000-000000000000",
        "task_id": "11111111-1111-1111-1111-111111111111",
        "title": "样例整改任务",
        "status": "in_progress",
        "severity": "high",
        "owner_email": "owner@example.com",
        "due_at": "2026-12-31T18:00:00+08:00",
        "checked_at": "2026-12-14T09:00:00+08:00",
        "occurred_at": "2026-12-14T09:00:00+08:00",
    }
    if event == "remediation_task_reminded":
        payload["hours_left"] = 24
    elif event == "remediation_task_escalated":
        payload["overdue_hours"] = 6
    elif event == "remediation_task_transferred":
        payload["previous_owner"] = "previous@example.com"
        payload["actor_email"] = "operator@example.com"
    return payload


def template_values(payload: dict) -> dict[str, str]:
    """载荷 → 模板占位符取值：缺失或 None 渲染为空串，列表用顿号连接。"""
    values: dict[str, str] = {}
    for key, value in payload.items():
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            values[key] = "、".join(str(item) for item in value)
        else:
            values[key] = str(value)
    return values


def render_template(template: str, values: dict[str, str]) -> str:
    """渲染 {{placeholder}}；未知占位符渲染为空串，避免残留原始花括号。"""
    return _PLACEHOLDER_PATTERN.sub(
        lambda match: values.get(match.group(1), ""), template
    )


def validate_email_template(event: str, subject: str, body: str) -> None:
    """校验单个事件模板（事件白名单/非空/长度/占位符），不合法抛 ValueError。"""
    allowed = TEMPLATE_PLACEHOLDERS.get(event)
    if allowed is None:
        raise ValueError(f"不支持的邮件模板事件：{event}")
    if not subject.strip():
        raise ValueError("邮件主题不能为空")
    if not body.strip():
        raise ValueError("邮件正文不能为空")
    if len(subject) > MAX_TEMPLATE_SUBJECT_LENGTH:
        raise ValueError(f"邮件主题最多 {MAX_TEMPLATE_SUBJECT_LENGTH} 个字符")
    if len(body) > MAX_TEMPLATE_BODY_LENGTH:
        raise ValueError(f"邮件正文最多 {MAX_TEMPLATE_BODY_LENGTH} 个字符")
    for field_label, text in (("主题", subject), ("正文", body)):
        for name in _PLACEHOLDER_PATTERN.findall(text):
            if name not in allowed:
                raise ValueError(f"邮件{field_label}包含不支持的占位符：{{{{{name}}}}}")


def email_content(payload: dict, templates: dict | None = None) -> tuple[str, str]:
    """按事件生成邮件主题与正文：租户模板优先，未覆盖回落内置默认。

    非模板化事件（如法规来源告警）仍由 `payload_email` 生成 JSON 正文。
    """
    event = str(payload.get("event") or "")
    template = (templates or {}).get(event)
    if (
        not isinstance(template, dict)
        or not str(template.get("subject") or "").strip()
        or not str(template.get("body") or "").strip()
    ):
        template = DEFAULT_EMAIL_TEMPLATES.get(event)
    if not template:
        return payload_email(payload)
    values = template_values(payload)
    return (
        render_template(str(template["subject"]), values),
        render_template(str(template["body"]), values),
    )
