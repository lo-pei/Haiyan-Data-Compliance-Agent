"""审查留存清理的进程内调度。

默认关闭：只有同时配置 `IDCA_REVIEW_RETENTION_DAYS > 0` 与
`IDCA_REVIEW_PURGE_INTERVAL_HOURS > 0` 才会启动；启动后先等一个间隔再清理，
失败只记日志、不阻塞 API，也不在归档/投递失败时删除任何数据。
"""

import asyncio
import logging
from contextlib import suppress
from pathlib import Path

from idca.domains.reviews.retention import PurgeReport, purge_reviews
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory

STOP_GRACE_SECONDS = 5.0
# 最小间隔：避免误配成极小值导致频繁扫库
MIN_INTERVAL_SECONDS = 60.0

logger = logging.getLogger(__name__)


class ReviewRetentionWorker:
    """按固定间隔执行审查留存清理的轻量 worker。"""

    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    async def start(self) -> None:
        settings = get_settings()
        if settings.review_retention_days <= 0 or settings.review_purge_interval_hours <= 0:
            return
        self._stopping.clear()
        self._task = asyncio.create_task(self._loop(), name="idca-review-retention")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is None:
            return
        self._stopping.set()
        try:
            await asyncio.wait_for(task, timeout=STOP_GRACE_SECONDS)
        except TimeoutError:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def run_once(self) -> PurgeReport:
        """执行一次清理：归档目录取配置，投递/加密/签名按配置生效。"""
        settings = get_settings()
        async with get_session_factory()() as session:
            return await purge_reviews(
                session,
                retention_days=settings.review_retention_days,
                archive_dir=Path(settings.review_archive_dir),
            )

    async def _loop(self) -> None:
        interval = max(get_settings().review_purge_interval_hours * 3600, MIN_INTERVAL_SECONDS)
        while not self._stopping.is_set():
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=interval)
                return
            except TimeoutError:
                pass
            try:
                report = await self.run_once()
                if report.deleted:
                    logger.warning(
                        "定时清理 %s 条审查：归档 %s 条，投递 %s 个文件",
                        report.deleted,
                        report.archived,
                        report.delivered,
                    )
            except Exception:  # noqa: BLE001 调度失败只记日志，下一轮再试
                logger.warning("定时清理审查留存失败", exc_info=True)
