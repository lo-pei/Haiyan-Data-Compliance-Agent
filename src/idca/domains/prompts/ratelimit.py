"""提示词优化的按用户限流：进程内 60 秒滑动窗口。

与开放接口的 QPS 窗口同一思路：每个用户一条时间戳队列，进程重启即清零；
多副本部署时各进程独立计数（可接受的近似）。limit <= 0 表示关闭。
"""

import time
from collections import defaultdict, deque

from idca.platform.errors import RateLimitExceededError

WINDOW_SECONDS = 60.0

# 每个用户的最近放行时间戳；进程内状态，进程重启即清零
_windows: dict[str, deque[float]] = defaultdict(deque)


def reset_windows() -> None:
    """清空进程内限流窗口（测试隔离用）。"""
    _windows.clear()


def check_user_rate_limit(
    user_id: str, limit: int, *, now: float | None = None
) -> None:
    """放行一次并在窗口内记一次；超限抛 429（带 Retry-After）。失败也计数。"""
    if limit <= 0:
        return
    now = time.monotonic() if now is None else now
    window = _windows[user_id]
    cutoff = now - WINDOW_SECONDS
    while window and window[0] <= cutoff:
        window.popleft()
    if len(window) >= limit:
        raise RateLimitExceededError(
            f"优化过于频繁（每分钟上限 {limit} 次），请稍后再试", retry_after=60
        )
    window.append(now)