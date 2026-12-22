"""对话助手按用户每分钟限流：进程内 60 秒滑动窗口（CR-375）。

与提示词优化的限流同思路；多副本部署时各进程独立计数（可接受的近似），
limit <= 0 表示关闭。429 响应带 Retry-After（由 RateLimitExceededError 处理）。
"""

from __future__ import annotations

import time
from collections import defaultdict, deque

from idca.platform.errors import RateLimitExceededError

WINDOW_SECONDS = 60.0

_windows: dict[str, deque[float]] = defaultdict(deque)


def reset_windows() -> None:
    """清空进程内限流窗口（测试隔离用）。"""
    _windows.clear()


def check_user_rate_limit(
    user_id: str, limit: int, *, now: float | None = None
) -> None:
    """放行一次并记入窗口；超限抛 429（带 Retry-After）。被拒的请求不记入窗口。"""
    if limit <= 0:
        return
    now = time.monotonic() if now is None else now
    window = _windows[user_id]
    cutoff = now - WINDOW_SECONDS
    while window and window[0] <= cutoff:
        window.popleft()
    if len(window) >= limit:
        raise RateLimitExceededError(
            f"助手请求过于频繁（每分钟上限 {limit} 次），请稍后再试",
            retry_after=60,
        )
    window.append(now)
