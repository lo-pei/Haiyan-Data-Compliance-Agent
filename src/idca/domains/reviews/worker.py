"""审查任务 worker。

审查创建时把 `ReviewJob` 与 `Review` 放在同一事务落库，worker 轮询领取并执行。
领取用租约（lease）做互斥：UPDATE 条件带 `status='queued'`，多副本只有一个能改成功；
执行期按租约时长的 1/3 心跳续租，进程崩溃后租约过期，任务才允许被其它副本回收。
"""

import asyncio
import logging
import os
import socket
import time
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.reviews.service import ReviewService
from idca.llm import build_semantic_channel
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory, tenant_scope
from idca.platform.models import Review, ReviewJob

logger = logging.getLogger(__name__)

ORPHAN_ERROR = "审查进程中断（服务重启或任务超时），请重新发起审查"
# 停机宽限：等当前任务跑完再退出，超时才硬取消
STOP_GRACE_SECONDS = 5.0
# 运行期巡检间隔：崩溃实例留下的任务由任一存活实例在租约过期后接管
RECOVER_INTERVAL_SECONDS = 60.0
# 单次领取的候选批次：CAS 失败说明被别的副本抢先，换下一条继续尝试
CLAIM_BATCH = 10


@dataclass(frozen=True)
class ClaimedJob:
    id: str
    tenant_id: str
    review_id: str


def worker_identity() -> str:
    """实例标识：优先取配置，默认 hostname:pid，用于租约归属判定。"""
    configured = get_settings().review_job_worker_id.strip()
    return configured or f"{socket.gethostname()}:{os.getpid()}"


async def run_review_job(tenant_id: str, review_id: str) -> None:
    """执行一次审查：独立会话，失败把原因写回审查记录。

    整段执行包在 `tenant_scope` 里：审查链路读 documents / segments 且多次 commit()，
    事务级租户上下文要在每个新事务里自动重建（PostgreSQL RLS 策略按它过滤），
    任务结束即恢复，避免下一个租户的任务继承上一个的上下文。
    """
    async with tenant_scope(tenant_id):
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


async def claim_next(owner: str | None = None) -> ClaimedJob | None:
    """CAS 领取最早可执行任务并写入租约；没有待办或全被抢走时返回 None。

    先按入队顺序取一批候选，再对每条做条件更新：只有把 `queued` 改成 `running`
    的那次更新算领取成功，其它副本的同类更新会因条件不满足而影响 0 行。
    """
    owner = owner or worker_identity()
    settings = get_settings()
    now = datetime.now(UTC)
    lease_until = now + timedelta(seconds=settings.review_job_lease_seconds)
    async with get_session_factory()() as session:
        candidates = list(
            await session.scalars(
                select(ReviewJob.id)
                .where(
                    ReviewJob.status == "queued",
                    # 失败退避中的任务未到 next_run_at 前不领取，避免异常时立即空转重跑
                    or_(ReviewJob.next_run_at.is_(None), ReviewJob.next_run_at <= now),
                )
                .order_by(ReviewJob.enqueued_at, ReviewJob.id)
                .limit(CLAIM_BATCH)
            )
        )
        for job_id in candidates:
            claimed = await session.execute(
                update(ReviewJob)
                .where(ReviewJob.id == job_id, ReviewJob.status == "queued")
                .values(
                    status="running",
                    started_at=now,
                    next_run_at=None,
                    attempts=ReviewJob.attempts + 1,
                    lease_owner=owner,
                    lease_expires_at=lease_until,
                )
            )
            if claimed.rowcount != 1:
                continue
            job = await session.get(ReviewJob, job_id)
            await session.commit()
            if job is None:  # 并发删除的极端情况
                continue
            return ClaimedJob(id=job.id, tenant_id=job.tenant_id, review_id=job.review_id)
        await session.rollback()
        return None


def backoff_delay(attempts: int) -> float:
    """第 attempts 次失败后的退避秒数：base × 2^(attempts-1)，不超过上限。"""
    settings = get_settings()
    delay = settings.review_job_backoff_seconds * (2 ** max(attempts - 1, 0))
    return min(delay, settings.review_job_backoff_max_seconds)


def _apply_failure(
    job: ReviewJob, review: Review | None, error: str, now: datetime
) -> bool:
    """按尝试次数把失败任务退回队列或判终态，并同步审查状态；返回是否重排。"""
    settings = get_settings()
    attempts = job.attempts or 0
    retry = attempts < settings.review_job_max_attempts
    job.status = "queued" if retry else "failed"
    # 失败/重排后不再沿用上一轮的分阶段进度
    job.progress = 0
    job.error = error
    job.finished_at = None if retry else now
    job.next_run_at = now + timedelta(seconds=backoff_delay(attempts)) if retry else None
    if retry:
        job.started_at = None
    job.lease_owner = ""
    job.lease_expires_at = None
    if review is not None and review.status != "completed":
        # 退避期间审查仍算进行中，带上最近一次失败原因便于排查
        review.status = "running" if retry else "failed"
        review.error = error[:500]
    return retry


async def finish_job(
    job_id: str, review_id: str, error: str | None = None, owner: str | None = None
) -> None:
    """收尾：成功写 done；失败按退避重排或判 failed；无论成败都清空租约。

    `owner` 传入时校验租约归属：任务已被其它副本接管则不收尾，避免覆盖对方结果。
    """
    settings = get_settings()
    async with get_session_factory()() as session:
        job = await session.get(ReviewJob, job_id)
        review = await session.get(Review, review_id)
        now = datetime.now(UTC)
        if owner is not None and job is not None and (
            job.lease_owner != owner or job.status != "running"
        ):
            # 已被接管、手动重试或已由服务层收尾：旧实例不得再覆盖
            logger.warning(
                "任务租约已失效，跳过收尾：job=%s owner=%s current=%s status=%s",
                job_id,
                owner,
                job.lease_owner,
                job.status,
            )
            return
        if error is None:
            if job is not None:
                job.status = "done"
                job.error = None
                job.finished_at = now
                job.next_run_at = None
                job.lease_owner = ""
                job.lease_expires_at = None
        elif job is not None:
            if _apply_failure(job, review, error, now):
                logger.warning(
                    "审查任务失败，%.0f 秒后重试（第 %s/%s 次）：job=%s",
                    backoff_delay(job.attempts or 0),
                    job.attempts,
                    settings.review_job_max_attempts,
                    job_id,
                )
        elif review is not None and review.status != "completed":
            # 任务行缺失的极端情况：按首次失败处理
            retry = settings.review_job_max_attempts > 0
            review.status = "running" if retry else "failed"
            review.error = error[:500]
        await session.commit()


async def renew_lease(job_id: str, owner: str) -> bool:
    """把租约续到 now + lease_seconds；租约已易主或任务不在执行中返回 False。"""
    now = datetime.now(UTC)
    expires = now + timedelta(seconds=get_settings().review_job_lease_seconds)
    async with get_session_factory()() as session:
        result = await session.execute(
            update(ReviewJob)
            .where(
                ReviewJob.id == job_id,
                ReviewJob.status == "running",
                ReviewJob.lease_owner == owner,
            )
            .values(lease_expires_at=expires)
        )
        await session.commit()
        return result.rowcount == 1


async def _heartbeat(job_id: str, owner: str, interval: float) -> None:
    """执行期续租；租约已被回收时停止续租（任务由接管方负责收尾）。"""
    while True:
        await asyncio.sleep(interval)
        try:
            renewed = await renew_lease(job_id, owner)
        except Exception:  # noqa: BLE001 续租失败不能让任务直接中断
            logger.warning("审查任务续租失败：job=%s", job_id, exc_info=True)
            continue
        if not renewed:
            logger.warning("任务租约已被回收，停止续租：job=%s owner=%s", job_id, owner)
            return


async def recover_orphans() -> int:
    """回收租约已过期的 running 任务，返回回收条数。

    未过期的 `running` 说明执行实例仍然存活（多副本场景），不能动；回收走与失败
    重试相同的退避逻辑：未达上限回 `queued`，达上限才判 `failed`。
    """
    now = datetime.now(UTC)
    async with get_session_factory()() as session:
        jobs = list(
            await session.scalars(
                select(ReviewJob).where(
                    ReviewJob.status == "running",
                    # 加租约前的历史行没有到期时刻，按已过期处理
                    or_(
                        ReviewJob.lease_expires_at.is_(None),
                        ReviewJob.lease_expires_at < now,
                    ),
                )
            )
        )
        for job in jobs:
            review = await session.get(Review, job.review_id)
            _apply_failure(job, review, ORPHAN_ERROR, now)
        await session.commit()
        return len(jobs)


async def purge_finished_jobs(
    session: AsyncSession, *, retention_days: int, dry_run: bool = False
) -> int:
    """删除终态且早于保留期的任务行，返回删除（或 dry-run 下命中）条数。

    留存是平台级运维动作，不按租户拆分；只删 `done/failed` 且有 `finished_at`
    的行，未完成与近期任务不受影响；`retention_days <= 0` 视为不清理。
    """
    if retention_days <= 0:
        return 0
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    condition = and_(
        ReviewJob.status.in_(("done", "failed")),
        ReviewJob.finished_at.is_not(None),
        ReviewJob.finished_at < cutoff,
    )
    if dry_run:
        matched = await session.scalar(
            select(func.count()).select_from(ReviewJob).where(condition)
        )
        return int(matched or 0)
    # SQLite 读回的时间不带时区，交给会话内评估会与 tz-aware 的 cutoff 比较报错
    result = await session.execute(
        delete(ReviewJob).where(condition).execution_options(synchronize_session=False)
    )
    await session.commit()
    return int(result.rowcount or 0)


async def run_once(owner: str | None = None) -> bool:
    """领取并执行一个任务；返回是否做了活。"""
    owner = owner or worker_identity()
    job = await claim_next(owner)
    if job is None:
        return False

    settings = get_settings()
    timeout = settings.review_job_timeout_seconds
    interval = max(settings.review_job_lease_seconds / 3, 1.0)
    heartbeat = asyncio.create_task(
        _heartbeat(job.id, owner, interval), name="idca-review-lease"
    )
    try:
        try:
            await asyncio.wait_for(
                run_review_job(job.tenant_id, job.review_id), timeout=timeout
            )
        except TimeoutError:
            await finish_job(
                job.id,
                job.review_id,
                f"审查超时（超过 {timeout} 秒未完成），请重新发起审查",
                owner=owner,
            )
            return True
        except Exception as exc:  # noqa: BLE001 worker 不能因为单条任务异常而停摆
            logger.warning("审查任务执行异常：job=%s", job.id, exc_info=True)
            await finish_job(
                job.id, job.review_id, f"审查任务异常：{exc}"[:500], owner=owner
            )
            return True
    finally:
        heartbeat.cancel()
        with suppress(asyncio.CancelledError):
            await heartbeat

    # 任务本身不抛异常时，以审查记录的真实状态判定成败
    async with get_session_factory()() as session:
        review = await session.get(Review, job.review_id)
    if review is None:
        await finish_job(job.id, job.review_id, "审查记录不存在", owner=owner)
    elif review.status == "completed":
        await finish_job(job.id, job.review_id, owner=owner)
    else:
        await finish_job(
            job.id, job.review_id, review.error or "审查未产出结论", owner=owner
        )
    return True


class ReviewWorker:
    """进程内单并发 worker：轮询队列，空转时按配置间隔休眠。"""

    def __init__(self, identity: str | None = None) -> None:
        self._identity = identity or worker_identity()
        self._task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()

    async def start(self) -> None:
        recovered = await recover_orphans()
        if recovered:
            logger.warning("回收 %s 个租约过期的审查任务", recovered)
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
        last_recover = time.monotonic()
        while not self._stopping.is_set():
            if time.monotonic() - last_recover >= RECOVER_INTERVAL_SECONDS:
                try:
                    recovered = await recover_orphans()
                    if recovered:
                        logger.warning("回收 %s 个租约过期的审查任务", recovered)
                except Exception:  # noqa: BLE001 巡检失败不应让 worker 退出
                    logger.warning("回收过期审查任务失败", exc_info=True)
                last_recover = time.monotonic()
            try:
                worked = await run_once(self._identity)
            except Exception:  # noqa: BLE001 领取失败不应让 worker 退出
                logger.warning("审查 worker 轮询失败", exc_info=True)
                worked = False
            if worked:
                continue
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=poll)
            except TimeoutError:
                pass
