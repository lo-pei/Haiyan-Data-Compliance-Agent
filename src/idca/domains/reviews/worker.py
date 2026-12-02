"""审查任务 worker。

审查创建时把 `ReviewJob` 与 `Review` 放在同一事务落库，worker 轮询领取并执行。
单进程单并发：同一时刻只跑一个任务，进程重启留下的 `running` 条目在启动时回收。
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select

from idca.domains.reviews.service import ReviewService
from idca.llm import build_semantic_channel
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory
from idca.platform.models import Review, ReviewJob

logger = logging.getLogger(__name__)

ORPHAN_ERROR = "审查进程中断（服务重启或任务超时），请重新发起审查"
# 停机宽限：等当前任务跑完再退出，超时才硬取消
STOP_GRACE_SECONDS = 5.0


@dataclass(frozen=True)
class ClaimedJob:
    id: str
    tenant_id: str
    review_id: str


async def run_review_job(tenant_id: str, review_id: str) -> None:
    """执行一次审查：独立会话，失败把原因写回审查记录。"""
    try:
        async with get_session_factory()() as session:
            await ReviewService(session, semantic=build_semantic_channel()).execute(
                tenant_id, review_id
            )
    except Exception as exc:  # noqa: BLE001 任何失败都必须落到记录上，不能静默丢任务
        async with get_session_factory()() as session:
            review = await session.get(Review, review_id)
            if review is None:
                return
            review.status = "failed"
            review.error = str(exc)[:500]
            await session.commit()


async def claim_next() -> ClaimedJob | None:
    """领取最早入队且已到可执行时刻的任务并置为 running；没有待办时返回 None。"""
    now = datetime.now(UTC)
    async with get_session_factory()() as session:
        job = await session.scalar(
            select(ReviewJob)
            .where(
                ReviewJob.status == "queued",
                # 失败退避中的任务未到 next_run_at 前不领取，避免异常时立即空转重跑
                or_(ReviewJob.next_run_at.is_(None), ReviewJob.next_run_at <= now),
            )
            .order_by(ReviewJob.enqueued_at, ReviewJob.id)
            .limit(1)
        )
        if job is None:
            return None
        job.status = "running"
        job.started_at = now
        job.next_run_at = None
        job.attempts = (job.attempts or 0) + 1
        await session.commit()
        return ClaimedJob(id=job.id, tenant_id=job.tenant_id, review_id=job.review_id)


def backoff_delay(attempts: int) -> float:
    """第 attempts 次失败后的退避秒数：base × 2^(attempts-1)，不超过上限。"""
    settings = get_settings()
    delay = settings.review_job_backoff_seconds * (2 ** max(attempts - 1, 0))
    return min(delay, settings.review_job_backoff_max_seconds)


async def finish_job(job_id: str, review_id: str, error: str | None = None) -> None:
    """收尾：成功写 done；失败未达最大次数按退避重新入队，达上限才判 failed。"""
    settings = get_settings()
    async with get_session_factory()() as session:
        job = await session.get(ReviewJob, job_id)
        review = await session.get(Review, review_id)
        now = datetime.now(UTC)
        if error is None:
            if job is not None:
                job.status = "done"
                job.error = None
                job.finished_at = now
                job.next_run_at = None
        else:
            attempts = job.attempts if job is not None else 0
            retry = attempts < settings.review_job_max_attempts
            if job is not None:
                job.status = "queued" if retry else "failed"
                job.error = error
                job.finished_at = None if retry else now
                job.next_run_at = (
                    now + timedelta(seconds=backoff_delay(attempts)) if retry else None
                )
                if retry:
                    job.started_at = None
            if review is not None and review.status != "completed":
                # 退避期间审查仍算进行中，带上最近一次失败原因便于排查
                review.status = "running" if retry else "failed"
                review.error = error[:500]
            if retry:
                logger.warning(
                    "审查任务失败，%.0f 秒后重试（第 %s/%s 次）：job=%s",
                    backoff_delay(attempts),
                    attempts,
                    settings.review_job_max_attempts,
                    job_id,
                )
        await session.commit()


async def recover_orphans() -> int:
    """启动时回收上一进程遗留的 running 任务，返回回收条数。"""
    async with get_session_factory()() as session:
        jobs = list(
            await session.scalars(select(ReviewJob).where(ReviewJob.status == "running"))
        )
        now = datetime.now(UTC)
        for job in jobs:
            job.status = "failed"
            job.error = ORPHAN_ERROR
            job.finished_at = now
            review = await session.get(Review, job.review_id)
            if review is not None and review.status != "completed":
                review.status = "failed"
                review.error = ORPHAN_ERROR
        await session.commit()
        return len(jobs)


async def run_once() -> bool:
    """领取并执行一个任务；返回是否做了活。"""
    job = await claim_next()
    if job is None:
        return False

    timeout = get_settings().review_job_timeout_seconds
    try:
        await asyncio.wait_for(
            run_review_job(job.tenant_id, job.review_id), timeout=timeout
        )
    except TimeoutError:
        await finish_job(
            job.id,
            job.review_id,
            f"审查超时（超过 {timeout} 秒未完成），请重新发起审查",
        )
        return True
    except Exception as exc:  # noqa: BLE001 worker 不能因为单条任务异常而停摆
        logger.warning("审查任务执行异常：job=%s", job.id, exc_info=True)
        await finish_job(job.id, job.review_id, f"审查任务异常：{exc}"[:500])
        return True

    # 任务本身不抛异常时，以审查记录的真实状态判定成败
    async with get_session_factory()() as session:
        review = await session.get(Review, job.review_id)
    if review is None:
        await finish_job(job.id, job.review_id, "审查记录不存在")
    elif review.status == "completed":
        await finish_job(job.id, job.review_id)
    else:
        await finish_job(job.id, job.review_id, review.error or "审查未产出结论")
    return True


class ReviewWorker:
    """进程内单并发 worker：轮询队列，空转时按配置间隔休眠。"""

    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()

    async def start(self) -> None:
        recovered = await recover_orphans()
        if recovered:
            logger.warning("回收 %s 个中断的审查任务", recovered)
        self._stopping.clear()
        self._task = asyncio.create_task(self._loop(), name="idca-review-worker")

    async def stop(self) -> None:
        """先停循环再退出：不在事务中途硬取消，避免留下未释放的写锁。"""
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
        poll = get_settings().review_job_poll_seconds
        while not self._stopping.is_set():
            try:
                worked = await run_once()
            except Exception:  # noqa: BLE001 领取失败不应让 worker 退出
                logger.warning("审查 worker 轮询失败", exc_info=True)
                worked = False
            if worked:
                continue
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=poll)
            except TimeoutError:
                pass
