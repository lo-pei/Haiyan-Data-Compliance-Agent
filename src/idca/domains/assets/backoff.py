"""数据源同步失败退避与下次尝试时间。

失败后不按原间隔立即重试，而是按连续失败次数倍增等待时间
（`interval * 2^(n-1)`），避免连接异常时按巡检频率反复打远端；
上限由 `IDCA_ASSET_SYNC_BACKOFF_MAX_MINUTES` 控制，且不会低于源自身配置的间隔。
倍增结果再按 `IDCA_ASSET_SYNC_BACKOFF_JITTER_RATIO` 做确定性抖动，把多个源的
重试时刻打散，避免同一轮失败后整点「齐发」。
"""

import hashlib
from datetime import UTC, datetime, timedelta

from idca.platform.config import MAX_BACKOFF_JITTER_RATIO, get_settings
from idca.platform.models import DataSource

MAX_INTERVAL_MINUTES = 1440
# 倍增次数上限，避免 2 的幂溢出；超过后按封顶值等待
MAX_BACKOFF_EXPONENT = 10
# 抖动比例上限（与配置校验共用）：再大相邻失败次数的等待可能变短
MAX_JITTER_RATIO = MAX_BACKOFF_JITTER_RATIO


def sync_interval_minutes(source: DataSource) -> int:
    """读取源配置的自动同步间隔；非法值按关闭处理。"""
    try:
        value = int((source.config or {}).get("sync_interval_minutes") or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, min(value, MAX_INTERVAL_MINUTES))


def _jitter_offset(seed: str) -> float:
    """把种子哈希映射到 `[0,1)` 的确定性偏移，便于复现与对账。"""
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / float(1 << 64)


def _jitter_factor(seed: str, ratio: float) -> float:
    """确定性抖动系数：同一来源同一失败次数总得到同一系数。"""
    return 1.0 + ratio * (2 * _jitter_offset(seed) - 1)


def retry_delay_minutes(
    interval: int,
    failures: int,
    *,
    max_minutes: int,
    jitter_ratio: float = 0.0,
    seed: str = "",
) -> int:
    """失败重试等待分钟数：连续失败 n 次按 2^(n-1) 倍增，封顶且不低于原间隔。

    `jitter_ratio` 大于 0 时按 `seed` 做确定性偏移，把不同源的重试时间打散：
    未到封顶时上下浮动，到封顶后改为自封顶值向下偏移，全程不低于原间隔、
    不突破封顶。抖动只作用于失败之后的等待，未失败时固定返回原间隔；开启
    抖动必须提供 `seed`，否则不同源会得到相同偏移，打散失效。
    """
    if interval <= 0:
        return 0
    if failures <= 0:
        return interval
    cap = max(interval, max_minutes if max_minutes > 0 else MAX_INTERVAL_MINUTES)
    ratio = min(max(jitter_ratio, 0.0), MAX_JITTER_RATIO)
    if ratio > 0 and not seed:
        raise ValueError("开启退避抖动时必须提供 seed")
    base = interval * (2 ** min(failures - 1, MAX_BACKOFF_EXPONENT))
    if base >= cap:
        # 已到封顶：向上没有空间，改为自封顶值向下打散，
        # 避免所有源都等满上限、又不超过上限
        if ratio <= 0:
            return cap
        return max(interval, int(round(cap * (1.0 - ratio * _jitter_offset(seed)))))
    delay = base * _jitter_factor(seed, ratio) if ratio > 0 else base
    return max(interval, min(int(round(delay)), cap))


def next_attempt_at(source: DataSource) -> datetime | None:
    """下次自动同步时间。

    未配置间隔（0）返回 None；从未尝试过的源也返回 None，由调度器按「立即到期」
    处理。读取自 SQLite 的时间不带时区，统一按 UTC 返回。
    """
    interval = sync_interval_minutes(source)
    if interval <= 0:
        return None
    last = source.last_attempt_at or source.last_synced_at
    if last is None:
        return None
    if last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    failures = source.consecutive_failures or 0
    delay = retry_delay_minutes(
        interval,
        failures,
        max_minutes=get_settings().asset_sync_backoff_max_minutes,
        jitter_ratio=get_settings().asset_sync_backoff_jitter_ratio,
        # 用源 ID 与失败次数派生种子：每次读接口都算出同一个时间
        seed=f"{source.id or ''}:{failures}",
    )
    return last + timedelta(minutes=delay)