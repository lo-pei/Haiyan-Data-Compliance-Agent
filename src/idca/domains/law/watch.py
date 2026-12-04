"""法规来源变更监听：抓取来源页 → 归一化正文 → 指纹比对 → 状态与失败累计。

监听对象全租户共享（与 `law_articles` 一致）。检测到变化只把来源置为 `changed`
并写审计，不自动生成更新单：正文变化可能是导航栏调整，仍要人工下载官方文本，
走 `domains/law/updates.py` 的「提交 → 比对 → 确认 → 应用」流程。

指纹只覆盖折叠空白后的文本，页面排版与多余换行不会误判为内容变化；抓取失败
保留上一次的指纹，恢复后仍能与基线继续比对。连续失败按 2 的幂退避检查间隔，
跨过 `IDCA_LAW_WATCH_ALERT_THRESHOLD` 与恢复时各推一次告警（Webhook 与邮件可并存，
各自落一条投递记录，失败可重投）。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.law import alerts, updates
from idca.platform import alert_delivery
from idca.platform import email as email_channel
from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory
from idca.platform.models import LawArticle, LawSourceChange, LawSourceWatch

logger = logging.getLogger(__name__)

_WHITESPACE = re.compile(r"\s+")
DEFAULT_INTERVAL_MINUTES = 1440
MIN_INTERVAL_MINUTES = 15
MAX_INTERVAL_MINUTES = 10080  # 7 天
MAX_BACKOFF_EXPONENT = 10
ERROR_LIMIT = 300
USER_AGENT = "IDCA-Law-Watch/1.0 (+compliance corpus monitor)"
STOP_GRACE_SECONDS = 5.0
CHECK_BATCH_LIMIT = 10

Fetcher = Callable[[str], Awaitable[str]]


def normalize_source_text(text: str) -> str:
    """折叠空白：来源页排版调整不应被判成内容变化。"""
    return _WHITESPACE.sub(" ", text or "").strip()


def content_hash(text: str) -> str:
    """归一化正文的 SHA-256；空内容也返回稳定指纹，便于发现「页面变空」。"""
    return hashlib.sha256(normalize_source_text(text).encode("utf-8")).hexdigest()


# 只把「行首或空白之后」的「第X条」当作条文标题，避免把「依据第四十五条规定」误切成段
_ARTICLE_HEADING = re.compile(r"(?:^|(?<=\s))第([一二三四五六七八九十百零〇两]+)条")
_CN_DIGITS = {
    "零": 0,
    "〇": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}


def _chinese_number(raw: str) -> int:
    """解析「七十四」「二十」「十一」这类条号数字。"""
    total = 0
    current = 0
    for char in raw:
        if char in _CN_DIGITS:
            current = _CN_DIGITS[char]
        elif char == "十":
            total += (current or 1) * 10
            current = 0
        elif char == "百":
            total += (current or 1) * 100
            current = 0
    return total + current


def article_number(label: str) -> int:
    """条号排序键：无法解析的标签排到最后。"""
    raw = label.removeprefix("第").removesuffix("条")
    value = _chinese_number(raw)
    return value if value > 0 else 10**6


def split_articles(text: str) -> dict[str, str]:
    """按「第X条」切段；没有条文标题时返回空字典。"""
    normalized = normalize_source_text(text)
    matches = list(_ARTICLE_HEADING.finditer(normalized))
    if not matches:
        return {}
    segments: dict[str, str] = {}
    for index, match in enumerate(matches):
        start = match.start()
        end = (
            matches[index + 1].start()
            if index + 1 < len(matches)
            else len(normalized)
        )
        label = f"第{match.group(1)}条"
        # 同一篇里重复出现同一条号时合并内容，避免键冲突
        segments[label] = segments.get(label, "") + normalized[start:end].strip()
    return segments


def segment_fingerprints(text: str) -> dict[str, str]:
    """逐段 SHA-256；无条文标题时返回空字典（仍由整页指纹判断变化）。"""
    return {
        label: hashlib.sha256(segment.encode("utf-8")).hexdigest()
        for label, segment in split_articles(text).items()
    }


def changed_articles(previous: dict, current: dict) -> list[str]:
    """对比两次抓取的逐段指纹，返回新增、修改与删除的条号（按条号排序）。"""
    changed = {
        label
        for label, digest in (current or {}).items()
        if (previous or {}).get(label) != digest
    }
    removed = {label for label in (previous or {}) if label not in (current or {})}
    return sorted(changed | removed, key=article_number)


async def fetch_source(url: str) -> str:
    """抓取来源页文本；用例通过注入 fetcher 覆盖，不在测试里访问外网。"""
    timeout = get_settings().law_watch_timeout_seconds
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        response = await client.get(url, headers={"User-Agent": USER_AGENT})
        response.raise_for_status()
        return response.text


def _aware(value: datetime | None) -> datetime | None:
    """SQLite 读出的时间不带时区，统一按 UTC 处理。"""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def retry_delay_minutes(interval: int, failures: int, *, max_minutes: int) -> int:
    """失败重试等待分钟数：连续失败 n 次按 2^(n-1) 倍增，封顶且不低于原间隔。"""
    if interval <= 0:
        return 0
    if failures <= 0:
        return interval
    cap = max(interval, max_minutes if max_minutes > 0 else MAX_INTERVAL_MINUTES)
    delay = interval * (2 ** min(failures - 1, MAX_BACKOFF_EXPONENT))
    return min(delay, cap)


def next_attempt_at(watch: LawSourceWatch) -> datetime | None:
    """下次检查时间：停用或从未检查过返回 None（从未检查视为立即到期）。"""
    if not watch.enabled or watch.check_interval_minutes <= 0:
        return None
    last = _aware(watch.last_checked_at)
    if last is None:
        return None
    delay = retry_delay_minutes(
        watch.check_interval_minutes,
        watch.consecutive_failures or 0,
        max_minutes=get_settings().law_watch_backoff_max_minutes,
    )
    return last + timedelta(minutes=delay)


def is_due(watch: LawSourceWatch, now: datetime | None = None) -> bool:
    """停用或间隔非法时不到期；从未检查过的来源立即到期；失败按退避延后。"""
    if not watch.enabled or watch.check_interval_minutes <= 0:
        return False
    next_at = next_attempt_at(watch)
    if next_at is None:
        return True
    return next_at <= (now or datetime.now(UTC))


def source_read(item: LawSourceWatch) -> dict:
    """API 响应字段：附带服务端计算的下次检查时间（失败按次数退避）。"""
    return {
        "id": item.id,
        "law_code": item.law_code,
        "law_name": item.law_name,
        "url": item.url,
        "status": item.status,
        "error": item.error,
        "check_interval_minutes": item.check_interval_minutes,
        "consecutive_failures": item.consecutive_failures or 0,
        "enabled": item.enabled,
        "last_checked_at": item.last_checked_at,
        "last_changed_at": item.last_changed_at,
        "next_attempt_at": next_attempt_at(item),
        # 逐段指纹覆盖的条数与最近一次变化涉及的条号
        "segment_count": len(item.segment_fingerprints or {}),
        "changed_sections": list(item.changed_sections or []),
        "draft_update_id": item.draft_update_id or "",
        "created_at": item.created_at,
    }


def validate_url(url: str) -> str:
    """只接受 http/https 绝对地址，避免监听指向本地文件或数据库 DSN。"""
    value = (url or "").strip()
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("来源地址必须是 http(s) 绝对地址")
    return value


def validate_interval(minutes: int) -> int:
    if not MIN_INTERVAL_MINUTES <= minutes <= MAX_INTERVAL_MINUTES:
        raise ValueError(
            f"检查间隔需在 {MIN_INTERVAL_MINUTES}~{MAX_INTERVAL_MINUTES} 分钟之间"
        )
    return minutes


async def list_sources(
    session: AsyncSession,
    *,
    status: str = "",
    law_code: str = "",
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[LawSourceWatch], int]:
    conditions = []
    if status:
        conditions.append(LawSourceWatch.status == status.strip())
    if law_code:
        conditions.append(LawSourceWatch.law_code == law_code.strip().upper())
    total = await session.scalar(
        select(func.count()).select_from(LawSourceWatch).where(*conditions)
    )
    rows = list(
        await session.scalars(
            select(LawSourceWatch)
            .where(*conditions)
            .order_by(LawSourceWatch.created_at.asc(), LawSourceWatch.id.asc())
            .limit(limit)
            .offset(offset)
        )
    )
    return rows, int(total or 0)


async def get_source(session: AsyncSession, source_id: str) -> LawSourceWatch | None:
    return await session.get(LawSourceWatch, source_id)


async def create_source(
    session: AsyncSession,
    *,
    law_code: str,
    law_name: str = "",
    url: str,
    check_interval_minutes: int = DEFAULT_INTERVAL_MINUTES,
    enabled: bool = True,
) -> LawSourceWatch:
    """新建监听；同一法规的同一地址只允许一条，避免重复抓取同一页面。"""
    code = (law_code or "").strip().upper()
    if not code:
        raise ValueError("法规代号不能为空")
    value = validate_url(url)
    interval = validate_interval(check_interval_minutes)
    exists = await session.scalar(
        select(LawSourceWatch.id).where(
            LawSourceWatch.law_code == code, LawSourceWatch.url == value
        )
    )
    if exists:
        raise ValueError("该法规已监听同一来源地址")
    item = LawSourceWatch(
        law_code=code,
        law_name=(law_name or "").strip(),
        url=value,
        check_interval_minutes=interval,
        enabled=enabled,
    )
    session.add(item)
    await session.commit()
    await session.refresh(item)
    return item


async def update_source(
    session: AsyncSession,
    item: LawSourceWatch,
    *,
    law_name: str | None = None,
    url: str | None = None,
    check_interval_minutes: int | None = None,
    enabled: bool | None = None,
) -> LawSourceWatch:
    """改配置；换地址时清空指纹与状态，下次检查重新建立基线。"""
    if law_name is not None:
        item.law_name = law_name.strip()
    if check_interval_minutes is not None:
        item.check_interval_minutes = validate_interval(check_interval_minutes)
    if enabled is not None:
        item.enabled = enabled
    if url is not None:
        value = validate_url(url)
        if value != item.url:
            duplicate = await session.scalar(
                select(LawSourceWatch.id).where(
                    LawSourceWatch.law_code == item.law_code,
                    LawSourceWatch.url == value,
                    LawSourceWatch.id != item.id,
                )
            )
            if duplicate:
                raise ValueError("该法规已监听同一来源地址")
            item.url = value
            item.content_hash = ""
            item.segment_fingerprints = {}
            item.changed_sections = []
            item.status = "ok"
            item.error = ""
            item.consecutive_failures = 0
            item.last_changed_at = None
    await session.commit()
    await session.refresh(item)
    return item


async def check_source(
    session: AsyncSession,
    item: LawSourceWatch,
    *,
    fetcher: Fetcher | None = None,
    now: datetime | None = None,
    trigger: str = "auto",
) -> dict:
    """抓取一次并更新状态；返回本次结果，审计由调用方决定写哪些事件。

    判定变化时同时追一条 `law_source_changes` 历史（`trigger` 区分巡检与人工触发）。
    """
    fetch = fetcher or fetch_source
    now = now or datetime.now(UTC)
    previous = item.status
    previous_failures = item.consecutive_failures or 0
    item.last_checked_at = now
    try:
        text = await fetch(item.url)
    except Exception as exc:  # noqa: BLE001 抓取失败要落状态，不能让巡检中断
        item.status = "error"
        item.error = str(exc)[:ERROR_LIMIT]
        item.consecutive_failures = previous_failures + 1
        await session.commit()
        await session.refresh(item)
        return {
            "changed": False,
            "first_baseline": False,
            "previous_status": previous,
            "previous_failures": previous_failures,
            "status": item.status,
            "error": item.error,
            "segment_count": len(item.segment_fingerprints or {}),
            "changed_sections": list(item.changed_sections or []),
        }

    digest = content_hash(text)
    first = not item.content_hash
    changed = bool(item.content_hash) and item.content_hash != digest
    text_segments = split_articles(text)
    segments = segment_fingerprints(text)
    changed_sections = (
        changed_articles(item.segment_fingerprints or {}, segments) if changed else []
    )
    item.content_hash = digest
    item.segment_fingerprints = segments
    item.consecutive_failures = 0
    item.error = ""
    if changed:
        item.status = "changed"
        item.last_changed_at = now
        item.changed_sections = changed_sections
        session.add(
            LawSourceChange(
                source_id=item.id,
                law_code=item.law_code,
                changed_sections=changed_sections,
                content_hash=digest,
                trigger=trigger,
                detected_at=now,
            )
        )
    elif item.status != "changed":
        # 已标记变化时保留标记，等人工确认后再回到 ok
        item.status = "ok"
    await session.commit()
    await session.refresh(item)
    return {
        "changed": changed,
        "first_baseline": first,
        "previous_status": previous,
        "previous_failures": previous_failures,
        "status": item.status,
        "error": "",
        "segment_count": len(segments),
        "changed_sections": changed_sections,
        # 仅变化时带出本次切段正文，供自动建单使用；不落库、不进接口响应
        "segments": text_segments if changed else {},
    }


async def acknowledge_source(
    session: AsyncSession, item: LawSourceWatch, *, actor_email: str = ""
) -> LawSourceWatch:
    """人工确认已处理变化：状态回到 ok，指纹保持为最新一次抓取的结果。

    同一次操作把该来源尚未确认的变化历史逐条置确认时间与确认人，记录本身保留。
    """
    if item.status != "changed":
        raise ValueError("来源当前没有待确认的变化")
    item.status = "ok"
    item.changed_sections = []
    now = datetime.now(UTC)
    rows = await session.scalars(
        select(LawSourceChange).where(
            LawSourceChange.source_id == item.id,
            LawSourceChange.acknowledged_at.is_(None),
        )
    )
    for row in rows:
        row.acknowledged_at = now
        row.acknowledged_by = (actor_email or "")[:128]
    await session.commit()
    await session.refresh(item)
    return item


def change_read(item: LawSourceChange) -> dict:
    """变化历史响应字段：只给条号与时间，不回传正文与整页指纹。"""
    return {
        "id": item.id,
        "source_id": item.source_id,
        "law_code": item.law_code,
        "changed_sections": list(item.changed_sections or []),
        "trigger": item.trigger,
        "detected_at": item.detected_at,
        "acknowledged_at": item.acknowledged_at,
        "acknowledged_by": item.acknowledged_by or "",
    }


async def list_changes(
    session: AsyncSession,
    source_id: str,
    *,
    acknowledged: bool | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[LawSourceChange], int]:
    """某来源的变化历史，按发现时间倒序分页。

    `acknowledged` 为 True 只看已确认、False 只看待确认、None 不筛；`since` / `until`
    按发现时间闭区间过滤，便于定位某次监管发布前后的变化。
    """
    conditions = [LawSourceChange.source_id == source_id]
    if acknowledged is True:
        conditions.append(LawSourceChange.acknowledged_at.is_not(None))
    elif acknowledged is False:
        conditions.append(LawSourceChange.acknowledged_at.is_(None))
    if since is not None:
        conditions.append(LawSourceChange.detected_at >= since)
    if until is not None:
        conditions.append(LawSourceChange.detected_at <= until)

    total = await session.scalar(
        select(func.count()).select_from(LawSourceChange).where(*conditions)
    )
    rows = list(
        await session.scalars(
            select(LawSourceChange)
            .where(*conditions)
            .order_by(
                LawSourceChange.detected_at.desc(), LawSourceChange.id.desc()
            )
            .limit(limit)
            .offset(offset)
        )
    )
    return rows, int(total or 0)


async def pending_change_count(session: AsyncSession, source_id: str) -> int:
    """该来源尚未确认的变化条数：页面在收起状态下也能提示待办。"""
    total = await session.scalar(
        select(func.count())
        .select_from(LawSourceChange)
        .where(
            LawSourceChange.source_id == source_id,
            LawSourceChange.acknowledged_at.is_(None),
        )
    )
    return int(total or 0)


def draft_signature(item: LawSourceWatch, changed_sections: list[str]) -> str:
    """去重签名：同一法规、同一批变化条号与同一内容指纹只自动建单一次。"""
    raw = f"{item.law_code}|{','.join(sorted(changed_sections))}|{item.content_hash}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def draft_articles(segments: dict[str, str], topics: dict[str, str]) -> list[dict]:
    """把「第X条 + 正文」切成语料条目：去掉条号标题，沿用同条号既有主题。"""
    articles: list[dict] = []
    for label in sorted(segments, key=article_number):
        text = segments[label].removeprefix(label).strip()
        if not text:
            continue
        articles.append(
            {"article_no": label, "topic": topics.get(label, ""), "text": text}
        )
    return articles


async def maybe_draft_corpus_update(
    session: AsyncSession,
    item: LawSourceWatch,
    result: dict,
    *,
    context: AuditContext | None = None,
    actor_email: str = "law-watch",
) -> str:
    """来源内容变化后按最新抓取自动生成待审更新单；只建单，绝不自动应用。

    保守默认：开关 `IDCA_LAW_WATCH_AUTO_DRAFT` 关闭、页面切不出条文、或该法规
    在库中还没有现行语料时都不建单；同一「法规 + 变化条号 + 内容指纹」只建一次。
    """
    if not get_settings().law_watch_auto_draft:
        return ""
    changed_sections = list(result.get("changed_sections") or [])
    segments = result.get("segments") or {}
    if not result.get("changed") or not changed_sections or not segments:
        return ""
    signature = draft_signature(item, changed_sections)
    if item.draft_signature == signature:
        return ""

    rows = list(
        await session.scalars(
            select(LawArticle).where(LawArticle.law_code == item.law_code)
        )
    )
    if not rows:
        # 只对已有语料的法规建单，避免把任意网页当成新法规写进参考库
        return ""
    articles = draft_articles(segments, {row.article_no: row.topic for row in rows})
    if not articles:
        return ""

    payload = {
        "law_code": item.law_code,
        # 法规元信息沿用现行语料，避免把来源页地址写成所有条文的出处
        "law_name": rows[0].law_name or item.law_name,
        "effective_date": max(
            (row.effective_date for row in rows if row.effective_date), default=""
        ),
        "source_url": max(
            (row.source_url for row in rows if row.source_url), default=""
        ),
        # 自动版本号带来源指纹，应用前须人工改成正式语料版本
        "corpus_version": f"{datetime.now(UTC):%Y.%m.%d}-watch-{item.content_hash[:6]}",
        "articles": articles,
    }
    try:
        update = await updates.create_update(
            session,
            payload,
            note=(
                "来源变化自动生成：应用前须人工核对正文与语料版本，不会自动生效；"
                f"来源 {item.url}"
            ),
            created_by=actor_email,
        )
    except ValueError as exc:
        logger.info("来源 %s 自动建单跳过：%s", item.id, exc)
        return ""
    except Exception:  # noqa: BLE001 自动建单失败不能影响来源状态与巡检
        logger.warning("来源 %s 自动建单失败", item.id, exc_info=True)
        return ""

    item.draft_update_id = update.id
    item.draft_signature = signature
    await session.commit()
    await session.refresh(item)
    await record_audit(
        session,
        event="law_source_draft_created",
        context=context or AuditContext(trace_id="law-watch-draft"),
        tenant_id=get_settings().default_tenant_id,
        actor_email=actor_email,
        detail={
            "source_id": item.id,
            "law_code": item.law_code,
            "update_id": update.id,
            "corpus_version": update.corpus_version,
            "changed_sections": changed_sections[:50],
        },
    )
    return update.id


async def audit_check_result(
    session: AsyncSession,
    item: LawSourceWatch,
    result: dict,
    *,
    context: AuditContext | None = None,
    actor_email: str = "law-watch",
) -> None:
    """变化与首次失败写审计：只记来源信息与错误摘要，不记正文。"""
    context = context or AuditContext(trace_id="law-watch-worker")
    detail = {
        "source_id": item.id,
        "law_code": item.law_code,
        "url": item.url,
        "status": result["status"],
    }
    if result["changed"]:
        changed_at = (
            item.last_changed_at.isoformat() if item.last_changed_at else ""
        )
        await record_audit(
            session,
            event="law_source_changed",
            context=context,
            tenant_id=get_settings().default_tenant_id,
            actor_email=actor_email,
            detail={
                **detail,
                "changed_at": changed_at,
                "changed_sections": (result.get("changed_sections") or [])[:50],
            },        )
    if result["status"] == "error" and result["previous_status"] != "error":
        await record_audit(
            session,
            event="law_source_check_failed",
            context=context,
            tenant_id=get_settings().default_tenant_id,
            actor_email=actor_email,
            detail={**detail, "error": result["error"][:200]},
        )


async def _record_alert_delivery(
    session: AsyncSession | None,
    item: LawSourceWatch,
    *,
    event: str,
    channel: str,
    target: str,
    payload: dict,
    delivered: bool,
    error: str = "",
) -> None:
    """写一条投递记录；记录失败不影响来源状态与告警。"""
    if session is None:
        return
    try:
        await alert_delivery.record_delivery(
            session,
            tenant_id=get_settings().default_tenant_id,
            event=event,
            target=target,
            payload=payload,
            delivered=delivered,
            related_id=item.id,
            channel=channel,
            error=error,
        )
    except Exception:  # noqa: BLE001 投递记录失败不影响来源状态与告警
        logger.warning("法规告警投递记录写入失败：source=%s", item.id, exc_info=True)


async def notify_check_result(
    item: LawSourceWatch,
    result: dict,
    *,
    now: datetime | None = None,
    session: AsyncSession | None = None,
) -> bool:
    """跨阈值失败与恢复时按已配置通道各发一次，任一成功即算通知成功。

    未配置的通道不发送也不留投递记录；全部失败时保留 `failed` 记录，
    供 `scripts/retry_alert_deliveries.py` 按通道重投。
    """
    threshold = max(1, get_settings().law_watch_alert_threshold)
    previous_failures = int(result.get("previous_failures") or 0)
    event = alerts.should_notify(
        previous_failures, item.consecutive_failures or 0, threshold
    )
    if not event:
        return False
    settings = get_settings()
    webhook_url = settings.law_watch_alert_webhook_url.strip()
    recipients = alerts.email_recipients()
    use_email = bool(recipients) and email_channel.smtp_configured()
    if not webhook_url and not use_email:
        return False
    payload = alerts.build_payload(
        event=event,
        source=item,
        previous_failures=previous_failures,
        threshold=threshold,
        now=now,
    )
    results: dict[str, bool] = {}
    if webhook_url:
        results[alert_delivery.CHANNEL_WEBHOOK] = await alerts.send_alert(payload)
        await _record_alert_delivery(
            session,
            item,
            event=event,
            channel=alert_delivery.CHANNEL_WEBHOOK,
            target=webhook_url,
            payload=payload,
            delivered=results[alert_delivery.CHANNEL_WEBHOOK],
        )
    if use_email:
        delivered, error = await alerts.send_email_alert(payload, recipients)
        results[alert_delivery.CHANNEL_EMAIL] = delivered
        await _record_alert_delivery(
            session,
            item,
            event=event,
            channel=alert_delivery.CHANNEL_EMAIL,
            target=", ".join(recipients),
            payload=payload,
            delivered=delivered,
            error=error,
        )
    return any(results.values())


async def run_due_sources(
    *,
    force: bool = False,
    source_id: str = "",
    limit: int = CHECK_BATCH_LIMIT,
    now: datetime | None = None,
    fetcher: Fetcher | None = None,
) -> dict[str, int]:
    """检查到期来源（或指定来源），返回检查/变化/失败计数；单源异常不影响其它源。"""
    now = now or datetime.now(UTC)
    async with get_session_factory()() as session:
        query = select(LawSourceWatch).order_by(LawSourceWatch.created_at.asc())
        if source_id:
            query = query.where(LawSourceWatch.id == source_id)
        else:
            query = query.where(LawSourceWatch.enabled.is_(True))
        watches = list(await session.scalars(query))
    due = [
        item.id
        for item in watches
        if source_id or force or is_due(item, now)
    ][:limit]

    summary = {"checked": 0, "changed": 0, "failed": 0, "drafted": 0}
    for watch_id in due:
        async with get_session_factory()() as session:
            item = await session.get(LawSourceWatch, watch_id)
            if item is None:
                continue
            try:
                result = await check_source(session, item, fetcher=fetcher, now=now)
            except Exception as exc:  # noqa: BLE001 单源失败只记日志，继续其它源
                logger.warning("法规来源检查失败：source=%s error=%s", watch_id, exc)
                continue
            await audit_check_result(session, item, result)
            await notify_check_result(item, result, now=now, session=session)
            drafted = await maybe_draft_corpus_update(session, item, result)
            summary["checked"] += 1
            if result["changed"]:
                summary["changed"] += 1
            if result["status"] == "error":
                summary["failed"] += 1
            if drafted:
                summary["drafted"] += 1
    return summary


class LawWatchWorker:
    """进程内巡检；`IDCA_LAW_WATCH_INTERVAL_MINUTES` 为 0 时不启动，可改用脚本 cron。"""

    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()

    async def start(self) -> None:
        if get_settings().law_watch_interval_minutes <= 0:
            return
        self._stopping.clear()
        self._task = asyncio.create_task(self._loop(), name="idca-law-watch-worker")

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
        poll = max(get_settings().law_watch_interval_minutes * 60, 30.0)
        while not self._stopping.is_set():
            try:
                summary = await run_due_sources()
                if summary["checked"]:
                    logger.info(
                        "法规来源巡检：检查 %s 个，变化 %s 个，失败 %s 个",
                        summary["checked"],
                        summary["changed"],
                        summary["failed"],
                    )
            except Exception:  # noqa: BLE001 巡检失败不应让 worker 退出
                logger.warning("法规来源巡检失败", exc_info=True)
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), timeout=poll)
