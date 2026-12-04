"""数据源定时同步 worker。

进程内单循环：按 `IDCA_ASSET_SYNC_POLL_SECONDS` 巡检配置了
`sync_interval_minutes` 的数据库源，把到期的源逐个交给 `AssetService.sync_source`
做增量同步。上次尝试时刻（成功或失败）都会写入 `last_attempt_at`；失败按连续
失败次数倍增等待（见 `backoff.py`），避免连接异常时按巡检频率反复打远端。
"""

import asyncio
import logging
from contextlib import suppress
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select

from idca.domains.assets.backoff import next_attempt_at, sync_interval_minutes
from idca.domains.assets.connectors import DATABASE_KINDS
from idca.domains.assets.service import AssetService
from idca.domains.settings.service import SettingsService
from idca.knowledge.classification import matrix_info
from idca.platform.audit import AuditContext, record_audit
from idca.platform.config import get_settings
from idca.platform.db import get_session_factory
from idca.platform.models import DataSource
from idca.platform.pacing import instance_start_offset

logger = logging.getLogger(__name__)

STOP_GRACE_SECONDS = 5.0
# 单次巡检最多同步的数据源数，避免一次循环占用过久
SYNC_BATCH_LIMIT = 20


def is_due(source: DataSource, now: datetime | None = None) -> bool:
    """按上次尝试时刻 + 间隔（失败时倍增）判断是否到期；从未尝试过的源立即到期。"""
    if sync_interval_minutes(source) <= 0:
        return False
    if source.last_attempt_at is None and source.last_synced_at is None:
        return True
    now = now or datetime.now(UTC)
    due_at = next_attempt_at(source)
    return due_at is not None and due_at <= now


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
                await record_audit(
                    session,
                    event="data_source_sync_failed",
                    context=AuditContext(trace_id="asset-sync-worker"),
                    tenant_id=tenant_id,
                    actor_email="asset-sync",
                    detail={
                        "source_id": source_id,
                        "trigger": "auto",
                        "error": str(exc)[:200],
                    },
                )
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


async def full_sync_sources(
    *,
    tenant_id: str = "",
    source_id: str = "",
    dry_run: bool = False,
    actor_email: str = "ops-script",
) -> list[dict]:
    """对数据库源执行全量同步：忽略表结构指纹，按租户当前矩阵重新识别。

    切换分级矩阵后由 `scripts/full_sync_after_matrix.py` 调用。`dry_run=True`
    只返回将处理的数据源与当前矩阵，不采样、不写库；CSV / 手工源无法全量同步，
    结果标记 `skipped`，提示重新导入。
    """
    async with get_session_factory()() as session:
        query = select(DataSource).order_by(DataSource.tenant_id, DataSource.created_at)
        if tenant_id:
            query = query.where(DataSource.tenant_id == tenant_id)
        if source_id:
            query = query.where(DataSource.id == source_id)
        sources = [
            (item.id, item.tenant_id, item.name, item.kind)
            for item in await session.scalars(query)
        ]

    results: list[dict] = []
    for item_id, item_tenant, name, kind in sources:
        async with get_session_factory()() as session:
            matrix_id = await SettingsService(session).classification_matrix(item_tenant)
            base = {
                "source_id": item_id,
                "tenant_id": item_tenant,
                "name": name,
                "kind": kind,
                "matrix_id": matrix_id,
                "matrix_name": matrix_info(matrix_id)["name"],
            }
            if kind not in DATABASE_KINDS:
                results.append(
                    {
                        **base,
                        "ok": True,
                        "skipped": True,
                        "reason": "CSV / 手工源请重新导入元数据",
                    }
                )
                continue
            if dry_run:
                results.append(
                    {**base, "ok": True, "skipped": False, "dry_run": True}
                )
                continue
            try:
                counts = await AssetService(session).sync_source(
                    item_tenant, item_id, trigger="script", full=True
                )
            except Exception as exc:  # noqa: BLE001 单源失败不阻塞其它源，结果带回脚本
                logger.warning("全量同步失败：source=%s error=%s", item_id, exc)
                await record_audit(
                    session,
                    event="data_source_sync_failed",
                    context=AuditContext(trace_id=f"full-sync-{uuid4().hex[:8]}"),
                    tenant_id=item_tenant,
                    actor_email=actor_email,
                    detail={
                        "source_id": item_id,
                        "trigger": "script",
                        "full": True,
                        "error": str(exc)[:200],
                    },
                )
                results.append(
                    {
                        **base,
                        "ok": False,
                        "skipped": False,
                        "error": str(exc)[:300],
                    }
                )
                continue
            await record_audit(
                session,
                event="data_source_synced",
                context=AuditContext(trace_id=f"full-sync-{uuid4().hex[:8]}"),
                tenant_id=item_tenant,
                actor_email=actor_email,
                detail={
                    "source_id": item_id,
                    "trigger": "script",
                    "full": True,
                    "assets_created": counts["assets_created"],
                    "fields_created": counts["fields_created"],
                    "fields_updated": counts["fields_updated"],
                    "tables_skipped": counts["tables_skipped"],
                    "assets_removed": counts["assets_removed"],
                    "fields_removed": counts["fields_removed"],
                    "sensitive_fields": counts["sensitive_fields"],
                },
            )
            results.append(
                {**base, "ok": True, "skipped": False, "counts": counts}
            )
    return results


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
        settings = get_settings()
        poll = max(settings.asset_sync_poll_seconds, 1.0)
        offset = instance_start_offset(
            poll, settings.watch_instance_index, settings.watch_instance_count
        )
        if offset > 0:
            # 多副本错峰：首轮同步推迟到周期内的均匀位置，避免各副本同时巡检同一批数据源
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), timeout=offset)
        while not self._stopping.is_set():
            try:
                completed = await run_due_sources()
                if completed:
                    logger.info("定时同步完成 %s 个数据源", completed)
            except Exception:  # noqa: BLE001 巡检失败不应让 worker 退出
                logger.warning("数据源定时同步巡检失败", exc_info=True)
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), timeout=poll)
