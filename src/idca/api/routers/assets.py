import csv
import io
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Query, Request, Response, UploadFile, status

from idca.api.deps import AssetReadUser, AssetWriteUser, SessionDep, audit_context
from idca.api.schemas import (
    AlertSilenceUpdate,
    ApiResponse,
    AssetStatsRead,
    ClassificationBatchResult,
    ClassificationBatchUpdate,
    ClassificationUpdate,
    DataFieldPage,
    DataFieldRead,
    DataImportResult,
    DataMapRead,
    DataSourceCreate,
    DataSourceDetail,
    DataSourceRead,
    DataSourceSyncPage,
    DataSourceSyncResult,
    SyncAlertRead,
)
from idca.domains.assets.service import AssetService
from idca.platform.audit import record_audit

router = APIRouter(prefix="/assets", tags=["assets"])

EXPORT_LIMIT = 10000
EXPORT_HEADER = [
    "数据源",
    "资产",
    "字段",
    "类型",
    "备注",
    "样例",
    "级别",
    "类别",
    "规则",
    "分级矩阵",
    "矩阵版本",
    "置信度",
    "来源",
    "状态",
    "复核人",
    "复核时间",
]
MAP_EXPORT_HEADER = [
    "数据源",
    "数据源类型",
    "资产",
    "字段数",
    "公开",
    "内部",
    "个人",
    "敏感",
    "未知",
    "敏感占比",
]
KIND_LABELS = {
    "csv": "CSV 导入",
    "manual": "手工",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "sqlite": "SQLite",
}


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
        config=payload.config.model_dump(by_alias=True),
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
            config=source.config or {},
            status=source.status,
            last_synced_at=source.last_synced_at,
            last_attempt_at=source.last_attempt_at,
            last_error=source.last_error,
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


@router.get("/map", response_model=ApiResponse[DataMapRead])
async def data_map(
    request: Request, session: SessionDep, user: AssetReadUser
) -> ApiResponse[DataMapRead]:
    """数据地图：数据源 → 资产两级，带各级别计数与敏感占比。"""
    data = await AssetService(session).data_map(user.tenant_id)
    return ApiResponse(data=DataMapRead(**data), trace_id=_trace(request))


@router.get("/map/export")
async def export_map(
    request: Request,
    session: SessionDep,
    user: AssetReadUser,
    format: Annotated[str, Query(pattern="^(csv|xlsx)$")] = "csv",
    granularity: Annotated[str, Query(pattern="^(asset|field)$")] = "asset",
    keyword: Annotated[str | None, Query(max_length=100)] = None,
) -> Response:
    """导出数据地图：资产汇总一行一资产，或字段明细一行一字段（可按字段名筛选）。"""
    service = AssetService(session)
    if granularity == "field":
        rows = await service.export_fields(
            user.tenant_id, keyword=keyword, limit=EXPORT_LIMIT
        )
        values = _export_values(rows)
        header = EXPORT_HEADER
        sheet_title = "数据地图字段明细"
        widths = [18, 18, 20, 12, 24, 28, 16, 14, 16, 14, 12, 10, 12, 10, 22, 18]
        source_count = len({row["source_name"] for row in rows})
        filename_prefix = "数据地图字段明细"
    else:
        data = await service.data_map(user.tenant_id)
        sources = data["sources"]
        values = []
        for source in sources:
            for asset in source["assets"]:
                levels = asset["by_level"]
                values.append(
                    [
                        source["name"],
                        KIND_LABELS.get(source["kind"], source["kind"]),
                        asset["name"],
                        str(asset["field_count"]),
                        str(levels.get("public", 0)),
                        str(levels.get("internal", 0)),
                        str(levels.get("personal", 0)),
                        str(levels.get("sensitive", 0)),
                        str(levels.get("unknown", 0)),
                        f"{asset['sensitive_ratio']:.3f}",
                    ]
                )
        header = MAP_EXPORT_HEADER
        sheet_title = "数据地图"
        widths = [22, 12, 24, 10, 8, 8, 8, 8, 8, 10]
        source_count = len(sources)
        filename_prefix = "数据地图"

    if format == "xlsx":
        from openpyxl import Workbook
        from openpyxl.utils import get_column_letter

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = sheet_title
        sheet.append(header)
        for line in values:
            sheet.append(line)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for index, width in enumerate(widths, start=1):
            sheet.column_dimensions[get_column_letter(index)].width = width
        buffer = io.BytesIO()
        workbook.save(buffer)
        content: bytes = buffer.getvalue()
        media_type = (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        suffix = "xlsx"
    else:
        text_buffer = io.StringIO()
        writer = csv.writer(text_buffer)
        writer.writerow(header)
        writer.writerows(values)
        content = ("\ufeff" + text_buffer.getvalue()).encode("utf-8")
        media_type = "text/csv; charset=utf-8"
        suffix = "csv"

    await record_audit(
        session,
        event="data_map_exported",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "format": format,
            "granularity": granularity,
            "sources": source_count,
            "assets": len(values) if granularity == "asset" else 0,
            "fields": len(values) if granularity == "field" else 0,
            "keyword": keyword or "",
        },
    )
    filename = quote(f"{filename_prefix}.{suffix}")
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.post("/sources/{source_id}/test", response_model=ApiResponse[dict])
async def test_source(
    request: Request, session: SessionDep, user: AssetWriteUser, source_id: str
) -> ApiResponse[dict]:
    """按 DSN 环境变量测试数据库连接，不读取表结构。"""
    await AssetService(session).test_source(user.tenant_id, source_id)
    return ApiResponse(data={"ok": True}, trace_id=_trace(request))


@router.post(
    "/sources/{source_id}/sync", response_model=ApiResponse[DataSourceSyncResult]
)
async def sync_source(
    request: Request,
    session: SessionDep,
    user: AssetWriteUser,
    source_id: str,
    full: Annotated[bool, Query()] = False,
) -> ApiResponse[DataSourceSyncResult]:
    """从数据库连接器拉取表/字段与样例，按当前矩阵增量识别分级。

    `full=true` 忽略指纹重新采样全部表，用于切换分级矩阵后刷新已有字段。
    """
    try:
        result = await AssetService(session).sync_source(
            user.tenant_id, source_id, full=full
        )
    except Exception as exc:
        # 失败也留一条审计，便于告警与追责；历史表已由服务层写入
        await record_audit(
            session,
            event="data_source_sync_failed",
            context=audit_context(request),
            tenant_id=user.tenant_id,
            actor_id=user.id,
            actor_email=user.email,
            detail={
                "source_id": source_id,
                "trigger": "manual",
                "full": full,
                "error": str(exc)[:200],
            },
        )
        raise
    await record_audit(
        session,
        event="data_source_synced",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "source_id": source_id,
            "assets_created": result["assets_created"],
            "fields_created": result["fields_created"],
            "fields_updated": result["fields_updated"],
            "sensitive_fields": result["sensitive_fields"],
            "tables_skipped": result["tables_skipped"],
            "assets_removed": result["assets_removed"],
            "fields_removed": result["fields_removed"],
            "trigger": "manual",
            "full": full,
        },
    )
    return ApiResponse(data=DataSourceSyncResult(**result), trace_id=_trace(request))


@router.get(
    "/sources/{source_id}/syncs", response_model=ApiResponse[DataSourceSyncPage]
)
async def list_source_syncs(
    request: Request,
    session: SessionDep,
    user: AssetReadUser,
    source_id: str,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[DataSourceSyncPage]:
    """同步历史：成功与失败逐条倒序，含耗时与计数快照。"""
    data = await AssetService(session).list_syncs(
        user.tenant_id, source_id, limit=limit, offset=offset
    )
    return ApiResponse(data=DataSourceSyncPage(**data), trace_id=_trace(request))


@router.get("/sync-alerts", response_model=ApiResponse[list[SyncAlertRead]])
async def sync_alerts(
    request: Request,
    session: SessionDep,
    user: AssetReadUser,
    min_failures: Annotated[int | None, Query(ge=1, le=100)] = None,
    include_silenced: Annotated[bool, Query()] = False,
) -> ApiResponse[list[SyncAlertRead]]:
    """连续同步失败达到阈值的数据源清单，供告警条与运维排查。

    阈值缺省取 `IDCA_ASSET_SYNC_ALERT_THRESHOLD`（默认 2），可用 `min_failures`
    覆盖；默认排除静默期内的源，`include_silenced=true` 一并返回。
    """
    data = await AssetService(session).sync_alerts(
        user.tenant_id,
        min_failures=min_failures,
        include_silenced=include_silenced,
    )
    return ApiResponse(
        data=[SyncAlertRead(**item) for item in data], trace_id=_trace(request)
    )


@router.post(
    "/sources/{source_id}/alert/ack", response_model=ApiResponse[SyncAlertRead]
)
async def acknowledge_sync_alert(
    request: Request, session: SessionDep, user: AssetWriteUser, source_id: str
) -> ApiResponse[SyncAlertRead]:
    """人工确认告警：记录操作者，条目仍留在清单中。"""
    data = await AssetService(session).acknowledge_alert(
        user.tenant_id, source_id, actor=user.email
    )
    await record_audit(
        session,
        event="data_source_alert_acked",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "source_id": source_id,
            "name": data["name"],
            "consecutive_failures": data["consecutive_failures"],
        },
    )
    return ApiResponse(data=SyncAlertRead(**data), trace_id=_trace(request))


@router.post(
    "/sources/{source_id}/alert/silence", response_model=ApiResponse[SyncAlertRead]
)
async def silence_sync_alert(
    request: Request,
    session: SessionDep,
    user: AssetWriteUser,
    source_id: str,
    payload: AlertSilenceUpdate,
) -> ApiResponse[SyncAlertRead]:
    """静默告警：`hours=0` 解除静默，1~720 小时内默认清单不再展示。"""
    data = await AssetService(session).silence_alert(
        user.tenant_id, source_id, hours=payload.hours
    )
    await record_audit(
        session,
        event="data_source_alert_silenced",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "source_id": source_id,
            "name": data["name"],
            "hours": payload.hours,
        },
    )
    return ApiResponse(data=SyncAlertRead(**data), trace_id=_trace(request))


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
    source_id: str | None = None,
    asset_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ApiResponse[DataFieldPage]:
    items, total = await AssetService(session).list_fields(
        user.tenant_id,
        level=level,
        status=status_filter,
        source_id=source_id,
        asset_id=asset_id,
        limit=limit,
        offset=offset,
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


def _export_values(rows: list[dict]) -> list[list[str]]:
    values: list[list[str]] = []
    for row in rows:
        field = row["field"]
        classification = row["classification"]
        reviewed_at = classification["reviewed_at"]
        values.append(
            [
                row["source_name"],
                row["asset_name"],
                field.name,
                field.data_type,
                field.comment,
                field.sample,
                classification["level_label"],
                classification["category"],
                classification["rule_id"],
                classification["matrix_id"],
                classification["matrix_version"],
                f"{classification['confidence']:.2f}",
                "人工确认" if classification["source"] == "manual" else "自动识别",
                "已确认" if classification["status"] == "confirmed" else "自动",
                classification["reviewed_by"],
                reviewed_at.strftime("%Y-%m-%d %H:%M") if reviewed_at else "",
            ]
        )
    return values


@router.get("/fields/export")
async def export_fields(
    request: Request,
    session: SessionDep,
    user: AssetReadUser,
    level: Annotated[
        str | None, Query(pattern="^(public|internal|personal|sensitive|unknown)$")
    ] = None,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    source_id: str | None = None,
    asset_id: str | None = None,
    format: Annotated[str, Query(pattern="^(csv|xlsx)$")] = "csv",
) -> Response:
    """导出分级台账：CSV（带 BOM）或 Excel（冻结表头 + 自动筛选）。"""
    rows = await AssetService(session).export_fields(
        user.tenant_id,
        level=level,
        status=status_filter,
        source_id=source_id,
        asset_id=asset_id,
        limit=EXPORT_LIMIT,
    )
    values = _export_values(rows)

    if format == "xlsx":
        from openpyxl import Workbook
        from openpyxl.utils import get_column_letter

        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "分级台账"
        sheet.append(EXPORT_HEADER)
        for line in values:
            sheet.append(line)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        widths = [18, 18, 20, 12, 24, 28, 16, 14, 16, 14, 12, 10, 12, 10, 22, 18]
        for index, width in enumerate(widths, start=1):
            sheet.column_dimensions[get_column_letter(index)].width = width
        buffer = io.BytesIO()
        workbook.save(buffer)
        content: bytes = buffer.getvalue()
        media_type = (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        suffix = "xlsx"
    else:
        text_buffer = io.StringIO()
        writer = csv.writer(text_buffer)
        writer.writerow(EXPORT_HEADER)
        writer.writerows(values)
        content = ("\ufeff" + text_buffer.getvalue()).encode("utf-8")
        media_type = "text/csv; charset=utf-8"
        suffix = "csv"

    await record_audit(
        session,
        event="data_fields_exported",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "count": len(rows),
            "format": format,
            "level": level or "",
            "status": status_filter or "",
            "source_id": source_id or "",
            "asset_id": asset_id or "",
        },
    )
    filename = quote(f"数据资产分级台账.{suffix}")
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.post("/fields/decisions", response_model=ApiResponse[ClassificationBatchResult])
async def reclassify_fields(
    request: Request,
    session: SessionDep,
    user: AssetWriteUser,
    payload: ClassificationBatchUpdate,
) -> ApiResponse[ClassificationBatchResult]:
    """批量人工确认：任一条越权即整批拒绝，全部成功才提交。"""
    updated = await AssetService(session).reclassify_many(
        user.tenant_id,
        payload.field_ids,
        level=payload.level,
        category=payload.category,
        reviewed_by=user.email,
    )
    await record_audit(
        session,
        event="data_fields_reclassified_batch",
        context=audit_context(request),
        tenant_id=user.tenant_id,
        actor_id=user.id,
        actor_email=user.email,
        detail={
            "updated": updated,
            "level": payload.level,
            "category": payload.category.strip(),
        },
    )
    return ApiResponse(
        data=ClassificationBatchResult(updated=updated, level=payload.level),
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
