"""对话助手 token / 运行用量账本与每日 token 配额（CR-375）。

口径：按用户 + UTC 日聚合，跨副本共享（数据库唯一键 + 原子自增）。每次运行
（含本地规划器无 token 的运行）计 `runs`/`tool_calls`；模型路径按 provider
usage 累加 `prompt_tokens` / `completion_tokens` / `total_tokens`；上下文压缩
计 `compressions` 并累加其模型 usage。每日配额只检查 `total_tokens`。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.open_api.ratelimit import seconds_until_utc_midnight, utc_day
from idca.platform.errors import RateLimitExceededError
from idca.platform.models import AssistantUsageDaily


def _non_negative_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def normalize_usage(usage: Any) -> tuple[int, int, int]:
    """从 provider usage 取 (prompt, completion, total)；total 缺失时用两者之和。"""
    if not isinstance(usage, dict):
        return 0, 0, 0
    prompt = _non_negative_int(usage.get("prompt_tokens"))
    completion = _non_negative_int(usage.get("completion_tokens"))
    total = _non_negative_int(usage.get("total_tokens"))
    if total <= 0 and (prompt or completion):
        total = prompt + completion
    return prompt, completion, total


async def usage_snapshot(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    quota: int = 0,
    day: str | None = None,
) -> dict[str, Any]:
    target_day = day or utc_day()
    row = await session.scalar(
        select(AssistantUsageDaily).where(
            AssistantUsageDaily.tenant_id == tenant_id,
            AssistantUsageDaily.user_id == user_id,
            AssistantUsageDaily.day == target_day,
        )
    )
    total = int(row.total_tokens or 0) if row else 0
    return {
        "day": target_day,
        "runs": int(row.runs or 0) if row else 0,
        "tool_calls": int(row.tool_calls or 0) if row else 0,
        "compressions": int(row.compressions or 0) if row else 0,
        "prompt_tokens": int(row.prompt_tokens or 0) if row else 0,
        "completion_tokens": int(row.completion_tokens or 0) if row else 0,
        "total_tokens": total,
        "quota_tokens": max(0, quota),
        "remaining_tokens": -1 if quota <= 0 else max(0, quota - total),
    }


async def usage_history(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    days: int = 14,
) -> list[dict[str, Any]]:
    """返回含今天的最近 days 天（UTC）用量序列；缺失日期补零，按日期升序。"""
    total_days = max(1, min(int(days or 14), 90))
    end_day = datetime.now(UTC).date()
    start_day = end_day - timedelta(days=total_days - 1)
    rows = (
        await session.scalars(
            select(AssistantUsageDaily)
            .where(
                AssistantUsageDaily.tenant_id == tenant_id,
                AssistantUsageDaily.user_id == user_id,
                AssistantUsageDaily.day >= start_day.isoformat(),
                AssistantUsageDaily.day <= end_day.isoformat(),
            )
            .order_by(AssistantUsageDaily.day.asc())
        )
    ).all()
    by_day = {row.day: row for row in rows}
    history: list[dict[str, Any]] = []
    for offset in range(total_days):
        day = (start_day + timedelta(days=offset)).isoformat()
        row = by_day.get(day)
        history.append(
            {
                "day": day,
                "runs": int(row.runs or 0) if row else 0,
                "tool_calls": int(row.tool_calls or 0) if row else 0,
                "compressions": int(row.compressions or 0) if row else 0,
                "prompt_tokens": int(row.prompt_tokens or 0) if row else 0,
                "completion_tokens": int(row.completion_tokens or 0) if row else 0,
                "total_tokens": int(row.total_tokens or 0) if row else 0,
            }
        )
    return history


async def enforce_daily_token_quota(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    quota: int,
    day: str | None = None,
) -> None:
    """启动运行/压缩前检查当日已用 tokens；配额 <= 0 不限制；超限 429。"""
    if quota <= 0:
        return
    snapshot = await usage_snapshot(
        session, tenant_id=tenant_id, user_id=user_id, quota=quota, day=day
    )
    if int(snapshot["total_tokens"]) >= quota:
        raise RateLimitExceededError(
            f"今日助手 token 配额已用尽（每日上限 {quota}），请明日再试",
            retry_after=seconds_until_utc_midnight(),
        )


async def record_usage(
    session: AsyncSession,
    *,
    tenant_id: str,
    user_id: str,
    usage: Any = None,
    runs: int = 0,
    tool_calls: int = 0,
    compressions: int = 0,
) -> None:
    """累加一次用量（运行完成/压缩完成时调用；跨副本安全 upsert）。"""
    prompt, completion, total = normalize_usage(usage)
    runs = max(0, int(runs or 0))
    tool_calls = max(0, int(tool_calls or 0))
    compressions = max(0, int(compressions or 0))
    if not any((runs, tool_calls, compressions, prompt, completion, total)):
        return
    day = utc_day()
    now = datetime.now(UTC)
    values = {
        "runs": AssistantUsageDaily.runs + runs,
        "tool_calls": AssistantUsageDaily.tool_calls + tool_calls,
        "compressions": AssistantUsageDaily.compressions + compressions,
        "prompt_tokens": AssistantUsageDaily.prompt_tokens + prompt,
        "completion_tokens": AssistantUsageDaily.completion_tokens + completion,
        "total_tokens": AssistantUsageDaily.total_tokens + total,
        "updated_at": now,
    }
    where = (
        AssistantUsageDaily.tenant_id == tenant_id,
        AssistantUsageDaily.user_id == user_id,
        AssistantUsageDaily.day == day,
    )
    result = await session.execute(
        update(AssistantUsageDaily)
        .where(*where)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    if not getattr(result, "rowcount", 0):
        session.add(
            AssistantUsageDaily(
                tenant_id=tenant_id,
                user_id=user_id,
                day=day,
                runs=runs,
                tool_calls=tool_calls,
                compressions=compressions,
                prompt_tokens=prompt,
                completion_tokens=completion,
                total_tokens=total,
                updated_at=now,
            )
        )
        try:
            await session.commit()
            return
        except IntegrityError:
            # 并发首次写入：另一请求已插入，回滚后按更新重试一次
            await session.rollback()
            await session.execute(
                update(AssistantUsageDaily)
                .where(*where)
                .values(**values)
                .execution_options(synchronize_session=False)
            )
    await session.commit()
