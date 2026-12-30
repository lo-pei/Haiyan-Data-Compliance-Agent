"""审查报告冻结：不可变字节快照 + 按审查递增的版本号。

- 创建时用 report_render.render_report 生成完整字节（与实时下载同源），
  sha256 / size_bytes 与 content 同一次提交落库；
- 版本号 = 同一 (tenant_id, review_id) 下当前最大版本 + 1，由唯一约束
  uq_report_snapshots_tenant_review_version 兜底；
- 并发写入冲突（唯一约束冲突，或 SQLite/PostgreSQL 的锁/死锁/序列化错误）时
  回滚、短暂退避后重新读取最大版本再试，多次仍失败返回可读的 409。
"""

import asyncio
import hashlib
import logging

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from idca.domains.reviews.report_render import render_report
from idca.domains.reviews.service import ReviewService
from idca.platform.errors import AppError, NotFoundError
from idca.platform.models import ReportSnapshot, Review

logger = logging.getLogger(__name__)

# 唯一约束/锁冲突时的最大尝试次数；冲突方回滚后重新读取当前最大版本
MAX_VERSION_ATTEMPTS = 8


class ReportSnapshotConflictError(AppError):
    """并发冻结同一审查时版本分配失败；客户端可稍后重试。"""

    code = 1014
    status_code = 409
    message = "报告冻结并发冲突，请稍后重试"


def _is_retryable_lock_error(exc: OperationalError) -> bool:
    message = str(getattr(exc, "orig", exc)).lower()
    return any(
        token in message
        for token in ("locked", "busy", "deadlock", "could not serialize")
    )


class ReportSnapshotService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _ensure_review(self, tenant_id: str, review_id: str) -> None:
        exists = await self.session.scalar(
            select(Review.id).where(
                Review.id == review_id, Review.tenant_id == tenant_id
            )
        )
        if exists is None:
            raise NotFoundError("审查任务不存在")

    async def _next_version(self, tenant_id: str, review_id: str) -> int:
        current = await self.session.scalar(
            select(func.max(ReportSnapshot.version)).where(
                ReportSnapshot.tenant_id == tenant_id,
                ReportSnapshot.review_id == review_id,
            )
        )
        return int(current or 0) + 1

    async def create(
        self,
        *,
        tenant_id: str,
        review_id: str,
        created_by: str,
        format: str = "md",
        template: str | None = None,
    ) -> ReportSnapshot:
        """按当前审查状态渲染并冻结一份完整报告，返回新版本元数据（含 content）。"""
        review = await ReviewService(self.session).get(tenant_id, review_id)
        rendered = await render_report(
            self.session, tenant_id, review, format=format, template=template
        )
        digest = hashlib.sha256(rendered.content).hexdigest()
        size_bytes = len(rendered.content)

        for attempt in range(MAX_VERSION_ATTEMPTS):
            try:
                version = await self._next_version(tenant_id, review_id)
                snapshot = ReportSnapshot(
                    tenant_id=tenant_id,
                    review_id=review_id,
                    version=version,
                    format=rendered.format,
                    template=rendered.template,
                    filename=rendered.filename,
                    media_type=rendered.media_type,
                    sha256=digest,
                    size_bytes=size_bytes,
                    content=rendered.content,
                    created_by=created_by,
                )
                self.session.add(snapshot)
                await self.session.commit()
            except IntegrityError:
                # 并发请求读到同一个最大版本：唯一约束只允许一个落库
                await self.session.rollback()
                logger.warning(
                    "报告快照版本冲突，重试：review_id=%s attempt=%s",
                    review_id,
                    attempt + 1,
                )
            except OperationalError as exc:
                await self.session.rollback()
                if not _is_retryable_lock_error(exc):
                    raise
                logger.warning(
                    "报告快照写入遇锁冲突，重试：review_id=%s attempt=%s",
                    review_id,
                    attempt + 1,
                )
            else:
                await self.session.refresh(snapshot)
                return snapshot
            if attempt + 1 < MAX_VERSION_ATTEMPTS:
                # 短暂退避，避开并发写入窗口；最后一次失败后不再等待
                await asyncio.sleep(0.02 * (attempt + 1))
        raise ReportSnapshotConflictError()

    async def list(
        self, tenant_id: str, review_id: str, *, limit: int = 20, offset: int = 0
    ) -> tuple[list[ReportSnapshot], int]:
        """版本列表：只查元数据（延迟加载 content），按 version 降序。"""
        await self._ensure_review(tenant_id, review_id)
        conditions = (
            ReportSnapshot.tenant_id == tenant_id,
            ReportSnapshot.review_id == review_id,
        )
        total = await self.session.scalar(
            select(func.count()).select_from(ReportSnapshot).where(*conditions)
        )
        rows = await self.session.scalars(
            select(ReportSnapshot)
            .options(defer(ReportSnapshot.content))
            .where(*conditions)
            .order_by(ReportSnapshot.version.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(rows), int(total or 0)

    async def get(
        self, tenant_id: str, review_id: str, snapshot_id: str
    ) -> ReportSnapshot:
        """按 tenant + review + snapshot 三重条件取快照；任一不匹配均按不存在处理。"""
        snapshot = await self.session.scalar(
            select(ReportSnapshot).where(
                ReportSnapshot.id == snapshot_id,
                ReportSnapshot.tenant_id == tenant_id,
                ReportSnapshot.review_id == review_id,
            )
        )
        if snapshot is None:
            raise NotFoundError("报告快照不存在")
        return snapshot
