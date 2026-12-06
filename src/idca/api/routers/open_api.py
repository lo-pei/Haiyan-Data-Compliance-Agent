"""对外开放只读接口（M2 试点）：审查结果查询、统计与导出/归档投递状态。

独立版本化前缀 `/open/v1`，用受限 API Key（X-API-Key）鉴权；只读，
不提供任何写操作。按 Key 限流与请求级审计已接入（v0.139/v0.140）；
版本标识随每个响应下发（X-API-Version），`/meta` 与面向集成方的
OpenAPI 子集 `/openapi.json` 自 v0.142 起公开，弃用策略（Deprecation/
Sunset，RFC 8594）经配置开关启用。
"""

from typing import Annotated

from fastapi import APIRouter, Query, Request

from idca import __version__
from idca.api.deps import OpenReportRead, OpenReviewRead, SessionDep
from idca.api.presenters import review_read
from idca.api.schemas import (
    ApiResponse,
    ArchiveDeliveryPage,
    ArchiveDeliveryRead,
    OpenApiMetaRead,
    ReviewPage,
    ReviewRead,
    ReviewStatsRead,
    ReviewSummary,
)
from idca.domains.open_api.openapi_subset import build_open_api_subset
from idca.domains.open_api.version import OPEN_API_VERSION, sunset_http_date
from idca.domains.reviews.service import ReviewService
from idca.platform.config import get_settings

router = APIRouter(tags=["open"])


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


@router.get("/meta", response_model=ApiResponse[OpenApiMetaRead])
async def open_api_meta(request: Request) -> ApiResponse[OpenApiMetaRead]:
    """版本元信息：当前版本、弃用状态与文档入口；无需 API Key。"""
    settings = get_settings()
    return ApiResponse(
        data=OpenApiMetaRead(
            version=OPEN_API_VERSION,
            deprecated=settings.open_api_deprecated,
            sunset_at=settings.open_api_sunset_at.strip(),
            sunset_header=sunset_http_date(),
            app_version=__version__,
            docs=str(request.base_url).rstrip("/") + "/docs",
        ),
        trace_id=_trace(request),
    )


@router.get("/openapi.json", response_model=None, include_in_schema=False)
async def open_api_openapi(request: Request) -> dict:
    """面向集成方的 OpenAPI 子集；结果缓存在 app.state，无需 API Key。"""
    subset = getattr(request.app.state, "open_api_subset", None)
    if subset is None:
        subset = build_open_api_subset(request.app.openapi())
        request.app.state.open_api_subset = subset
    return subset


@router.get("/reviews", response_model=ApiResponse[ReviewPage])
async def open_list_reviews(
    request: Request,
    session: SessionDep,
    context: OpenReviewRead,
    document_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[ReviewPage]:
    """审查结果查询：分页列表，只返回 Key 所属租户的数据。"""
    items, total = await ReviewService(session).list_review_summaries(
        context.tenant_id, limit=limit, offset=offset, document_id=document_id
    )
    return ApiResponse(
        data=ReviewPage(
            items=[ReviewSummary.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=_trace(request),
    )


@router.get("/stats", response_model=ApiResponse[ReviewStatsRead])
async def open_review_stats(
    request: Request, session: SessionDep, context: OpenReviewRead
) -> ApiResponse[ReviewStatsRead]:
    data = await ReviewService(session).stats(context.tenant_id)
    return ApiResponse(data=ReviewStatsRead(**data), trace_id=_trace(request))


@router.get("/archive-deliveries", response_model=ApiResponse[ArchiveDeliveryPage])
async def open_archive_deliveries(
    request: Request,
    session: SessionDep,
    context: OpenReportRead,
    status: str | None = Query(default=None, pattern="^(success|failed)$"),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[ArchiveDeliveryPage]:
    """导出状态：归档投递记录（成功与失败），每个归档文件一行。"""
    items, total = await ReviewService(session).list_archive_deliveries(
        context.tenant_id, limit=limit, offset=offset, status=status
    )
    return ApiResponse(
        data=ArchiveDeliveryPage(
            items=[ArchiveDeliveryRead.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=_trace(request),
    )


@router.get("/reviews/{review_id}", response_model=ApiResponse[ReviewRead])
async def open_get_review(
    request: Request, session: SessionDep, context: OpenReviewRead, review_id: str
) -> ApiResponse[ReviewRead]:
    """审查结果详情（含风险项与证据）；跨租户一律 404。"""
    review = await ReviewService(session).get(context.tenant_id, review_id)
    return ApiResponse(data=review_read(review), trace_id=_trace(request))