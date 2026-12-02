from typing import Annotated

from fastapi import APIRouter, File, Query, Request, UploadFile, status

from idca.api.deps import AssetReadUser, AssetWriteUser, SessionDep, audit_context
from idca.api.schemas import (
    ApiResponse,
    AssetStatsRead,
    ClassificationUpdate,
    DataFieldPage,
    DataFieldRead,
    DataImportResult,
    DataSourceCreate,
    DataSourceDetail,
    DataSourceRead,
)
from idca.domains.assets.service import AssetService
from idca.platform.audit import record_audit

router = APIRouter(prefix="/assets", tags=["assets"])


def _trace(request: Request) -> str:
    return getattr(request.state, "trace_id", "")


@router.get("/stats", response_model=ApiResponse[AssetStatsRead])
async def asset_stats(
    request: Request, session: SessionDep, user: AssetReadUser
) -> ApiResponse[AssetStatsRead]:
    """分级总览：数据源/资产/字段数量与各级别分布。"""
    data = await AssetService(session).stats(user.tenant_id)
    return ApiResponse(data=AssetStatsRead(**data), trace_id=_trace(request))


@router.get("/sources", response_model=ApiResponse[list[DataSourceRead]])
async def list_sources(
    request: Request, session: SessionDep, user: AssetReadUser
) -> ApiResponse[list[DataSourceRead]]:
    items = await AssetService(session).list_sources(user.tenant_id)
    return ApiResponse(
        data=[DataSourceRead(**item) for item in items], trace_id=_trace(request)
    )


@router.post(
    "/sources",
    status_code=status.HTTP_201_CREATED,
    response_model=ApiResponse[DataSourceRead],
)
async def create_source(
    request: Request,
    session: SessionDep,
    user: AssetWriteUser,
    payload: DataSourceCreate,
) -> ApiResponse[DataSourceRead]:
    source = await AssetService(session).create_source(
        user.tenant_id,
        name=payload.name,
        description=payload.description,
        kind=payload.kind,
        created_by=user.id,
    )
    await record_audit(
        session,
        event="data_source_created",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={"source_id": source.id, "name": source.name, "kind": source.kind},
    )
    return ApiResponse(
        data=DataSourceRead(
            id=source.id,
            name=source.name,
            kind=source.kind,
            description=source.description,
            created_at=source.created_at,
        ),
        trace_id=_trace(request),
    )


@router.get("/sources/{source_id}", response_model=ApiResponse[DataSourceDetail])
async def get_source(
    request: Request, session: SessionDep, user: AssetReadUser, source_id: str
) -> ApiResponse[DataSourceDetail]:
    data = await AssetService(session).get_source(user.tenant_id, source_id)
    return ApiResponse(data=DataSourceDetail(**data), trace_id=_trace(request))


@router.post(
    "/sources/{source_id}/import", response_model=ApiResponse[DataImportResult]
)
async def import_fields(
    request: Request,
    session: SessionDep,
    user: AssetWriteUser,
    source_id: str,
    file: Annotated[UploadFile, File()],
) -> ApiResponse[DataImportResult]:
    """导入字段元数据 CSV：列 asset, field, type, comment, sample（后三列可选）。"""
    data = await file.read()
    result = await AssetService(session).import_csv(user.tenant_id, source_id, data)
    await record_audit(
        session,
        event="data_fields_imported",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "source_id": source_id,
            "filename": file.filename or "",
            **result,
        },
    )
    return ApiResponse(data=DataImportResult(**result), trace_id=_trace(request))


@router.get("/fields", response_model=ApiResponse[DataFieldPage])
async def list_fields(
    request: Request,
    session: SessionDep,
    user: AssetReadUser,
    level: Annotated[
        str | None, Query(pattern="^(public|internal|personal|sensitive|unknown)$")
    ] = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[DataFieldPage]:
    items, total = await AssetService(session).list_fields(
        user.tenant_id, level=level, status=status_filter, limit=limit, offset=offset
    )
    return ApiResponse(
        data=DataFieldPage(
            items=[DataFieldRead(**item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        ),
        trace_id=_trace(request),
    )


@router.patch("/fields/{field_id}", response_model=ApiResponse[DataFieldRead])
async def reclassify_field(
    request: Request,
    session: SessionDep,
    user: AssetWriteUser,
    field_id: str,
    payload: ClassificationUpdate,
) -> ApiResponse[DataFieldRead]:
    """人工确认分级：覆盖自动识别结果并标记 confirmed。"""
    data = await AssetService(session).reclassify_field(
        user.tenant_id,
        field_id,
        level=payload.level,
        category=payload.category,
        reviewed_by=user.email,
    )
    await record_audit(
        session,
        event="data_field_reclassified",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "field_id": field_id,
            "level": payload.level,
            "category": data["classification"]["category"],
        },
    )
    return ApiResponse(data=DataFieldRead(**data), trace_id=_trace(request))
