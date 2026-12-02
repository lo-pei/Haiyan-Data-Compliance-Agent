"""数据源同步失败退避与下次尝试时间。

失败后不按原间隔立即重试，而是按连续失败次数倍增等待时间
（`interval * 2^(n-1)`），避免连接异常时按巡检频率反复打远端；
上限由 `IDCA_ASSET_SYNC_BACKOFF_MAX_MINUTES` 控制，且不会低于源自身配置的间隔。
"""

from datetime import UTC, datetime, timedelta

from idca.platform.config import get_settings
from idca.platform.models import DataSource

MAX_INTERVAL_MINUTES = 1440
# 倍增次数上限，避免 2 的幂溢出；超过后按封顶值等待
MAX_BACKOFF_EXPONENT = 10


def sync_interval_minutes(source: DataSource) -> int:
    """读取源配置的自动同步间隔；非法值按关闭处理。"""
    try:
        value = int((source.config or {}).get("sync_interval_minutes") or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, min(value, MAX_INTERVAL_MINUTES))


def retry_delay_minutes(interval: int, failures: int, *, max_minutes: int) -> int:
    """失败重试等待分钟数：连续失败 n 次按 2^(n-1) 倍增，封顶且不低于原间隔。"""
    if interval <= 0:
        return 0
    if failures <= 0:
        return interval
    cap = max(interval, max_minutes if max_minutes > 0 else MAX_INTERVAL_MINUTES)
    delay = interval * (2 ** min(failures - 1, MAX_BACKOFF_EXPONENT))
    return min(delay, cap)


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
    delay = retry_delay_minutes(
        interval,
        source.consecutive_failures or 0,
        max_minutes=get_settings().asset_sync_backoff_max_minutes,
    )
    return last + timedelta(minutes=delay)
