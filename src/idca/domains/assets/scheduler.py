"""数据源定时同步 worker。

进程内单循环：按 `IDCA_ASSET_SYNC_POLL_SECONDS` 巡检配置了
`sync_interval_minutes` 的数据库源，把到期的源逐个交给 `AssetService.sync_source`
做增量同步。上次尝试时刻（成功或失败）都会写入 `last_attempt_at`，失败也等一个
间隔再重试，避免连接异常时按巡检频率反复打远端。
"""

import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from idca.domains.assets.connectors import DATABASE_KINDS
from idca.domains.assets.service import AssetService
from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory
from idca.platform.models import DataSource

logger = logging.getLogger(__name__)

STOP_GRACE_SECONDS = 5.0
MAX_INTERVAL_MINUTES = 1440
# 单次巡检最多同步的数据源数，避免一次循环占用过久
SYNC_BATCH_LIMIT = 20


def sync_interval_minutes(source: DataSource) -> int:
    """读取源配置的自动同步间隔；非法值按关闭处理。"""
    try:
        value = int((source.config or {}).get("sync_interval_minutes") or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, min(value, MAX_INTERVAL_MINUTES))


def is_due(source: DataSource, now: datetime | None = None) -> bool:
    """按上次尝试时刻 + 间隔判断是否到期；从未尝试过的源立即到期。"""
    interval = sync_interval_minutes(source)
    if interval <= 0:
        return False
    now = now or datetime.now(UTC)
    last = source.last_attempt_at or source.last_synced_at
    if last is None:
        return True
    # SQLite 读回的时间不带时区，统一按 UTC 比较
    if last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    return last + timedelta(minutes=interval) <= now


async def run_due_sources(now: datetime | None = None, limit: int = SYNC_BATCH_LIMIT) -> int:
    """同步所有到期数据源，返回成功条数；单源失败只记日志不影响其它源。"""
    now = now or datetime.now(UTC)
    async with get_session_factory()() as session:
        sources = list(
            await session.scalars(
                select(DataSource).where(DataSource.kind.in_(DATABASE_KINDS))
            )
        )
        due = [
            (source.tenant_id, source.id)
            for source in sources
            if is_due(source, now)
        ][:limit]

    completed = 0
    for tenant_id, source_id in due:
        async with get_session_factory()() as session:
            try:
                result = await AssetService(session).sync_source(
                    tenant_id, source_id, trigger="auto"
                )
            except Exception as exc:  # noqa: BLE001 单源失败不能让巡检停摆
                logger.warning("定时同步失败：source=%s error=%s", source_id, exc)
                continue
            await record_audit(
                session,
                event="data_source_synced",
                context=AuditContext(trace_id="asset-sync-worker"),
                tenant_id=tenant_id,
                actor_email="asset-sync",
                detail={
                    "source_id": source_id,
                    "trigger": "auto",
                    "assets_created": result["assets_created"],
                    "fields_created": result["fields_created"],
                    "fields_updated": result["fields_updated"],
                    "tables_skipped": result["tables_skipped"],
                    "assets_removed": result["assets_removed"],
                    "fields_removed": result["fields_removed"],
                },
            )
            completed += 1
    return completed


class AssetSyncWorker:
    """进程内巡检循环；只处理到期的数据库源，空转时按配置间隔休眠。"""

    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()

    async def start(self) -> None:
        self._stopping.clear()
        self._task = asyncio.create_task(self._loop(), name="idca-asset-sync-worker")

    async def stop(self) -> None:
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
        poll = max(get_settings().asset_sync_poll_seconds, 1.0)
        while not self._stopping.is_set():
            try:
                completed = await run_due_sources()
                if completed:
                    logger.info("定时同步完成 %s 个数据源", completed)
            except Exception:  # noqa: BLE001 巡检失败不应让 worker 退出
                logger.warning("数据源定时同步巡检失败", exc_info=True)
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), timeout=poll)
