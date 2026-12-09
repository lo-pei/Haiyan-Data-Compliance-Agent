"""产品审查留存清理：按创建时间删除，连带观测与复核意见，dry-run 只计数。"""

from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from conftest import TENANT_A
from sqlalchemy import delete, func, select

from idca.domains.compliance.product import purge_products
from idca.platform.db import init_db
from idca.platform.models import ProductObservation, ProductReview, ProductReviewerNote


@pytest_asyncio.fixture(autouse=True)
async def _schema_ready(session):
    await init_db()
    await session.execute(delete(ProductReviewerNote))
    await session.execute(delete(ProductObservation))
    await session.execute(delete(ProductReview))
    await session.commit()
    yield


async def _create(session, *, title: str, days_ago: int) -> ProductReview:
    product = ProductReview(
        tenant_id=TENANT_A,
        title=title,
        status="completed",
        verdict="no_issue",
        verdict_basis={},
        created_at=datetime.now(UTC) - timedelta(days=days_ago),
    )
    session.add(product)
    await session.flush()
    session.add(
        ProductObservation(
            tenant_id=TENANT_A,
            product_review_id=product.id,
            key="https_transport",
            label="HTTPS 传输",
            status="present",
            severity="info",
        )
    )
    session.add(
        ProductReviewerNote(
            tenant_id=TENANT_A,
            product_review_id=product.id,
            run_id="run-purge",
            target_type="conclusion",
            target_key="verdict",
            stance="support",
            comment="ok",
        )
    )
    await session.commit()
    return product


async def test_purges_old_products_with_children(session):
    old = await _create(session, title="旧产品审查", days_ago=120)
    recent = await _create(session, title="新产品审查", days_ago=10)

    deleted = await purge_products(session, days=90)
    assert deleted == 1

    remaining = list(await session.scalars(select(ProductReview.id)))
    assert remaining == [recent.id]
    assert (
        await session.scalar(select(func.count()).select_from(ProductObservation)) == 1
    )
    assert (
        await session.scalar(select(func.count()).select_from(ProductReviewerNote)) == 1
    )
    assert await session.get(ProductReview, old.id) is None


async def test_dry_run_counts_without_deleting(session):
    await _create(session, title="旧产品审查", days_ago=120)

    assert await purge_products(session, days=90, dry_run=True) == 1
    assert await session.scalar(select(func.count()).select_from(ProductReview)) == 1

    assert await purge_products(session, days=90) == 1
    assert await session.scalar(select(func.count()).select_from(ProductReview)) == 0


async def test_rejects_non_positive_days(session):
    with pytest.raises(ValueError, match="保留天数必须大于 0"):
        await purge_products(session, days=0)