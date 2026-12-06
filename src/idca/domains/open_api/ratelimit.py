"""开放接口按 Key 限流：进程内 QPS 滑动窗口 + 库内每日配额。

口径与边界：
- QPS 计数在进程内（多副本各自计数，最坏按副本数放大），固定 1 秒滑动窗口；
- 每日配额计数落在 `api_key_usage` 表（跨副本共享），按 UTC 日界重置；
  检查与自增不在同一事务，多副本同时打满边界时可能轻微超出；
- 只有放行的请求才消耗额度：鉴权通过即计入（含因权限范围不足被拒的请求），
  401（Key 无效/吊销/过期）不经过本模块；
- 限流值 0 表示该类限制关闭；Key 上的覆盖为 NULL 时回落全局配置。
"""

import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from idca.platform.config import get_settings
from idca.platform.errors import RateLimitExceededError
from idca.platform.models import ApiKey, ApiKeyUsage

# QPS 滑动窗口长度（秒）
WINDOW_SECONDS = 1.0

# 每个 Key 的最近放行时间戳；进程内状态，进程重启即清零
_windows: dict[str, deque[float]] = defaultdict(deque)


def reset_qps_windows() -> None:
    """清空进程内 QPS 窗口（测试隔离用）。"""
    _windows.clear()


@dataclass(frozen=True)
class RateLimitState:
    """本次请求的限额快照，用于回写响应头。limit<=0 表示该类限制关闭。"""

    qps_limit: int
    qps_remaining: int
    daily_limit: int
    daily_remaining: int


def resolve_limits(key: ApiKey) -> tuple[int, int]:
    """Key 级覆盖优先；NULL 回落全局配置；0/负值按关闭处理。"""
    settings = get_settings()
    qps = settings.open_api_rate_limit_qps if key.rate_limit_qps is None else key.rate_limit_qps
    daily = settings.open_api_daily_quota if key.daily_quota is None else key.daily_quota
    return max(0, qps), max(0, daily)


def consume_qps(key_id: str, limit: int, *, now: float | None = None) -> tuple[bool, int]:
    """滑动窗口放行一次；返回 (是否放行, 窗口内剩余次数)。limit<=0 不限制。"""
    if limit <= 0:
        return True, 0
    now = time.monotonic() if now is None else now
    window = _windows[key_id]
    cutoff = now - WINDOW_SECONDS
    while window and window[0] <= cutoff:
        window.popleft()
    if len(window) >= limit:
        return False, 0
    window.append(now)
    return True, limit - len(window)


def utc_day(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).astimezone(UTC).date().isoformat()


def seconds_until_utc_midnight(now: datetime | None = None) -> int:
    """距下一个 UTC 日界的秒数（至少 1），用于配额耗尽的 Retry-After。"""
    now = (now or datetime.now(UTC)).astimezone(UTC)
    tomorrow = datetime(now.year, now.month, now.day, tzinfo=UTC) + timedelta(days=1)
    return max(1, int((tomorrow - now).total_seconds()) + 1)


async def daily_usage(session: AsyncSession, key_id: str, day: str) -> int:
    used = await session.scalar(
        select(ApiKeyUsage.count).where(
            ApiKeyUsage.key_id == key_id, ApiKeyUsage.day == day
        )
    )
    return int(used or 0)


async def daily_usage_map(
    session: AsyncSession, key_ids: list[str], day: str
) -> dict[str, int]:
    """批量读取指定 Key 在给定 UTC 日期的已用次数；无记录视为 0。"""
    if not key_ids:
        return {}
    rows = await session.execute(
        select(ApiKeyUsage.key_id, ApiKeyUsage.count).where(
            ApiKeyUsage.key_id.in_(key_ids), ApiKeyUsage.day == day
        )
    )
    return {key_id: int(count or 0) for key_id, count in rows}


# 用量趋势窗口上限：与默认留存（90 天）对齐，更早的按日行默认已清理
MAX_USAGE_HISTORY_DAYS = 90


async def usage_history(
    session: AsyncSession, key_id: str, *, days: int
) -> list[tuple[str, int]]:
    """最近 days 天（含今日，UTC 日界）的按日用量，缺日补 0，日期升序。"""
    days = max(1, min(days, MAX_USAGE_HISTORY_DAYS))
    today = datetime.now(UTC).date()
    start = today - timedelta(days=days - 1)
    rows = await session.execute(
        select(ApiKeyUsage.day, ApiKeyUsage.count).where(
            ApiKeyUsage.key_id == key_id,
            ApiKeyUsage.day >= start.isoformat(),
            ApiKeyUsage.day <= today.isoformat(),
        )
    )
    counts = {day: int(count or 0) for day, count in rows}
    series: list[tuple[str, int]] = []
    for offset in range(days):
        day = (start + timedelta(days=offset)).isoformat()
        series.append((day, counts.get(day, 0)))
    return series


async def purge_usage(
    session: AsyncSession, *, days: int, dry_run: bool = False
) -> int:
    """删除早于保留期的按日用量行，返回删除（或 dry-run 命中）条数。

    留存是平台级运维动作，不按租户拆分；`days <= 0` 视为长期保留，不清理。
    """
    if days <= 0:
        return 0
    cutoff = (datetime.now(UTC) - timedelta(days=days)).date().isoformat()
    condition = ApiKeyUsage.day < cutoff
    if dry_run:
        matched = await session.scalar(
            select(func.count()).select_from(ApiKeyUsage).where(condition)
        )
        return int(matched or 0)
    result = await session.execute(delete(ApiKeyUsage).where(condition))
    await session.commit()
    return int(result.rowcount or 0)


async def _increment_daily_usage(session: AsyncSession, key_id: str, day: str) -> int:
    """自增当日计数并返回新值；先 UPDATE 后 INSERT，唯一键冲突时回退重试。"""
    result = await session.execute(
        update(ApiKeyUsage)
        .where(ApiKeyUsage.key_id == key_id, ApiKeyUsage.day == day)
        .values(count=ApiKeyUsage.count + 1)
    )
    if not result.rowcount:
        session.add(ApiKeyUsage(key_id=key_id, day=day, count=1))
        try:
            await session.commit()
        except IntegrityError:
            # 并发首次写入：另一请求已插入，回滚后按更新重试
            await session.rollback()
            await session.execute(
                update(ApiKeyUsage)
                .where(ApiKeyUsage.key_id == key_id, ApiKeyUsage.day == day)
                .values(count=ApiKeyUsage.count + 1)
            )
    await session.commit()
    return await daily_usage(session, key_id, day)


async def enforce(session: AsyncSession, key: ApiKey) -> RateLimitState:
    """先 QPS 后每日配额；超限抛 429（带 Retry-After），放行则消耗额度。"""
    qps_limit, daily_limit = resolve_limits(key)
    allowed, qps_remaining = consume_qps(key.id, qps_limit)
    if not allowed:
        raise RateLimitExceededError(
            f"请求过于频繁（每秒上限 {qps_limit} 次），请稍后重试", retry_after=1
        )

    daily_remaining = 0
    if daily_limit > 0:
        day = utc_day()
        used = await daily_usage(session, key.id, day)
        if used >= daily_limit:
            raise RateLimitExceededError(
                f"当日调用配额已用尽（每日上限 {daily_limit} 次），请明日再试",
                retry_after=seconds_until_utc_midnight(),
            )
        used = await _increment_daily_usage(session, key.id, day)
        daily_remaining = max(0, daily_limit - used)

    return RateLimitState(
        qps_limit=qps_limit,
        qps_remaining=qps_remaining if qps_limit > 0 else 0,
        daily_limit=daily_limit,
        daily_remaining=daily_remaining,
    )