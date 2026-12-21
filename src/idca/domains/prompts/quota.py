"""提示词优化的每日额度：按用户 + UTC 日期计数，跨副本共享（CR-356）。

口径与开放接口每日配额一致：先读已用，放行后自增（先 UPDATE 后 INSERT，
唯一键冲突回退重试）；额度 <= 0 表示不限制。日界用 UTC。
"""

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.open_api.ratelimit import seconds_until_utc_midnight, utc_day
from idca.platform.errors import RateLimitExceededError
from idca.platform.models import PromptOptimizeUsage


async def daily_used(
    session: AsyncSession, user_id: str, day: str | None = None
) -> int:
    """指定 UTC 日（缺省今日）该用户已用的优化次数；无记录视为 0。"""
    target_day = day or utc_day()
    used = await session.scalar(
        select(PromptOptimizeUsage.count).where(
            PromptOptimizeUsage.user_id == user_id,
            PromptOptimizeUsage.day == target_day,
        )
    )
    return int(used or 0)


async def consume_daily_quota(
    session: AsyncSession, *, tenant_id: str, user_id: str, quota: int
) -> int:
    """检查并消耗一次当日额度，返回消耗后的已用次数。

    quota <= 0 不限制、不计数，只返回当前已用；超限抛 429（Retry-After 到 UTC 日界）。
    """
    day = utc_day()
    used = await daily_used(session, user_id, day)
    if quota <= 0:
        return used
    if used >= quota:
        raise RateLimitExceededError(
            f"今日优化额度已用尽（每日上限 {quota} 次），请明日再试",
            retry_after=seconds_until_utc_midnight(),
        )
    result = await session.execute(
        update(PromptOptimizeUsage)
        .where(
            PromptOptimizeUsage.user_id == user_id, PromptOptimizeUsage.day == day
        )
        .values(count=PromptOptimizeUsage.count + 1)
    )
    if not result.rowcount:
        session.add(
            PromptOptimizeUsage(
                tenant_id=tenant_id, user_id=user_id, day=day, count=1
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            # 并发首次写入：另一请求已插入，回滚后按更新重试
            await session.rollback()
            await session.execute(
                update(PromptOptimizeUsage)
                .where(
                    PromptOptimizeUsage.user_id == user_id,
                    PromptOptimizeUsage.day == day,
                )
                .values(count=PromptOptimizeUsage.count + 1)
            )
    await session.commit()
    return used + 1


def quota_snapshot(used: int, quota: int) -> tuple[int, int, int]:
    """把已用次数换算为 (每日上限, 已用, 剩余)；上限 <= 0 时剩余返回 -1（不限额）。"""
    limit = max(0, quota)
    if limit <= 0:
        return 0, used, -1
    return limit, used, max(0, limit - used)