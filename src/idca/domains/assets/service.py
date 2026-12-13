"""数据资产与字段分级。

MVP 只做元数据导入与确定性识别：CSV 每行一个字段，按「样例值 → 字段名/注释」
顺序匹配内置矩阵，未命中落到 `unknown` 等人工确认；外部库连接器后续接入。
"""

import csv
import io
import logging
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from idca.domains.assets.alerts import build_payload, send_alert, should_notify
from idca.domains.assets.backoff import next_attempt_at
from idca.domains.assets.connectors import (
    DATABASE_KINDS,
    ConnectorError,
    introspect,
    normalize_config,
    test_connection,
)
from idca.domains.assets.masking import mask_samples
from idca.knowledge.classification import (
    LEVELS,
    build_custom_rules,
    classify_field,
    level_labels,
    load_matrix,
    matrix_info,
    normalize_matrix_id,
)
from idca.platform import alert_delivery
from idca.platform.config import get_settings
from idca.platform.errors import AppError, NotFoundError
from idca.platform.models import (
    Classification,
    DataAsset,
    DataField,
    DataSource,
    DataSourceSync,
    TenantSettings,
)

MAX_IMPORT_ROWS = 5000
MAX_IMPORT_BYTES = 5 * 1024 * 1024
logger = logging.getLogger(__name__)
REQUIRED_COLUMNS = ("asset", "field")
SAMPLE_MAX = 500
SOURCE_KINDS = {"csv", "manual"} | DATABASE_KINDS
# 数据地图内嵌字段热力的上限，超出只做聚合不做字段级展示
MAP_FIELDS_LIMIT = 2000


def _decode(data: bytes) -> str:
    if len(data) > MAX_IMPORT_BYTES:
        raise AppError("CSV 超过 5 MB，请拆分后导入")
    for encoding in ("utf-8-sig", "gbk"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise AppError("CSV 编码无法识别，请使用 UTF-8 或 GBK")


def _samples(value: str) -> list[str]:
    """样例列允许用 | 或 ; 分隔多个值，只保留前 500 字符。"""
    text = value.replace(";", "|")
    return [item.strip() for item in text.split("|") if item.strip()]


def _classification_read(classification: Classification | None) -> dict:
    labels = level_labels()
    if classification is None:
        return {
            "level": "unknown",
            "level_label": labels.get("unknown", "待确认"),
            "category": "未识别",
            "rule_id": "",
            "confidence": 0.0,
            "matrix_id": "",
            "matrix_version": "",
            "source": "rule",
            "status": "auto",
            "reviewed_by": "",
            "reviewed_at": None,
        }
    return {
        "level": classification.level,
        "level_label": labels.get(classification.level, classification.level),
        "category": classification.category,
        "rule_id": classification.rule_id,
        "confidence": classification.confidence,
        "matrix_id": classification.matrix_id,
        "matrix_version": classification.matrix_version,
        "source": classification.source,
        "status": classification.status,
        "reviewed_by": classification.reviewed_by,
        "reviewed_at": classification.reviewed_at,
    }


def _field_read(field: DataField, asset_name: str, classification: Classification | None) -> dict:
    return {
        "id": field.id,
        "asset_id": field.asset_id,
        "asset_name": asset_name,
        "name": field.name,
        "data_type": field.data_type,
        "comment": field.comment,
        "sample": field.sample,
        "classification": _classification_read(classification),
    }


def _elapsed_ms(started: float) -> int:
    """同步耗时（毫秒）。"""
    return max(0, int((time.perf_counter() - started) * 1000))


def _source_read(source: DataSource) -> dict:
    return {
        "id": source.id,
        "name": source.name,
        "kind": source.kind,
        "description": source.description,
        "config": source.config or {},
        "status": source.status,
        "last_synced_at": source.last_synced_at,
        "last_attempt_at": source.last_attempt_at,
        "last_error": source.last_error,
        "consecutive_failures": source.consecutive_failures,
        "next_attempt_at": next_attempt_at(source),
        "asset_count": 0,
        "field_count": 0,
        "created_at": source.created_at,
    }


def _sync_read(row: DataSourceSync) -> dict:
    return {
        "id": row.id,
        "source_id": row.source_id,
        "trigger": row.trigger,
        "full": row.full,
        "ok": row.ok,
        "started_at": row.started_at,
        "duration_ms": row.duration_ms,
        "error": row.error,
        "counts": row.counts or {},
    }


def _alert_read(source: DataSource, *, now: datetime | None = None) -> dict:
    """告警条目：静默是否仍在生效按读取时刻计算，避免前端本地时区判断。"""
    current = now or datetime.now(UTC)
    silenced_until = source.alert_silenced_until
    if silenced_until is not None and silenced_until.tzinfo is None:
        silenced_until = silenced_until.replace(tzinfo=UTC)
    return {
        "source_id": source.id,
        "name": source.name,
        "kind": source.kind,
        "status": source.status,
        "consecutive_failures": source.consecutive_failures,
        "last_error": source.last_error,
        "last_attempt_at": source.last_attempt_at,
        "next_attempt_at": next_attempt_at(source),
        "acknowledged_at": source.alert_acknowledged_at,
        "acknowledged_by": source.alert_acknowledged_by,
        "silenced_until": source.alert_silenced_until,
        "silenced": bool(silenced_until and silenced_until > current),
    }


class AssetService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _source(self, tenant_id: str, source_id: str) -> DataSource:
        source = await self.session.get(DataSource, source_id)
        if source is None or source.tenant_id != tenant_id:
            raise NotFoundError("数据源不存在")
        return source

    async def _matrix_id(self, tenant_id: str) -> str:
        """租户选择的分级矩阵；未配置或用历史非法值时回落默认模板。"""
        value = await self.session.scalar(
            select(TenantSettings.classification_matrix).where(
                TenantSettings.tenant_id == tenant_id
            )
        )
        return normalize_matrix_id(value or "")

    async def _classification_config(self, tenant_id: str) -> tuple[str, list[dict]]:
        """矩阵与自定义规则一次读出：两者必须同源，避免规则挂在另一套模板上。"""
        row = (
            await self.session.execute(
                select(
                    TenantSettings.classification_matrix,
                    TenantSettings.classification_custom_rules,
                ).where(TenantSettings.tenant_id == tenant_id)
            )
        ).first()
        if row is None:
            return normalize_matrix_id(""), []
        return normalize_matrix_id(row[0] or ""), list(row[1] or [])

    async def create_source(
        self,
        tenant_id: str,
        *,
        name: str,
        description: str,
        kind: str,
        created_by: str,
        config: dict | None = None,
    ) -> DataSource:
        name = name.strip()
        if not name:
            raise AppError("数据源名称不能为空")
        if kind not in SOURCE_KINDS:
            raise AppError("数据源类型只支持 csv / manual / postgresql / mysql / sqlite")
        try:
            normalized = normalize_config(kind, config)
        except ConnectorError as exc:
            raise AppError(str(exc)) from exc
        source = DataSource(
            tenant_id=tenant_id,
            name=name,
            description=description.strip(),
            kind=kind,
            config=normalized,
            created_by=created_by,
        )
        self.session.add(source)
        await self.session.commit()
        await self.session.refresh(source)
        return source

    async def list_sources(self, tenant_id: str) -> list[dict]:
        sources = list(
            await self.session.scalars(
                select(DataSource)
                .where(DataSource.tenant_id == tenant_id)
                .order_by(DataSource.created_at.desc())
            )
        )
        asset_counts = dict(
            (
                await self.session.execute(
                    select(DataAsset.source_id, func.count(DataAsset.id))
                    .where(DataAsset.tenant_id == tenant_id)
                    .group_by(DataAsset.source_id)
                )
            ).all()
        )
        field_counts = dict(
            (
                await self.session.execute(
                    select(DataAsset.source_id, func.count(DataField.id))
                    .join(DataField, DataField.asset_id == DataAsset.id)
                    .where(DataAsset.tenant_id == tenant_id)
                    .group_by(DataAsset.source_id)
                )
            ).all()
        )
        return [
            {
                **_source_read(source),
                "asset_count": int(asset_counts.get(source.id, 0)),
                "field_count": int(field_counts.get(source.id, 0)),
            }
            for source in sources
        ]

    async def get_source(self, tenant_id: str, source_id: str) -> dict:
        source = await self._source(tenant_id, source_id)
        assets = list(
            await self.session.scalars(
                select(DataAsset)
                .where(DataAsset.tenant_id == tenant_id, DataAsset.source_id == source_id)
                .order_by(DataAsset.name)
            )
        )
        asset_ids = [item.id for item in assets]
        fields_by_asset: dict[str, list[dict]] = {item.id: [] for item in assets}
        if asset_ids:
            rows = (
                await self.session.execute(
                    select(DataField, Classification)
                    .outerjoin(Classification, Classification.field_id == DataField.id)
                    .where(
                        DataField.tenant_id == tenant_id,
                        DataField.asset_id.in_(asset_ids),
                    )
                    .order_by(DataField.name)
                )
            ).all()
            names = {item.id: item.name for item in assets}
            for field, classification in rows:
                fields_by_asset[field.asset_id].append(
                    _field_read(field, names.get(field.asset_id, ""), classification)
                )
        return {
            "source": {
                **_source_read(source),
                "asset_count": len(assets),
                "field_count": sum(len(items) for items in fields_by_asset.values()),
            },
            "assets": [
                {
                    "id": item.id,
                    "name": item.name,
                    "description": item.description,
                    "field_count": len(fields_by_asset.get(item.id, [])),
                    "fields": fields_by_asset.get(item.id, []),
                }
                for item in assets
            ],
        }

    async def import_csv(
        self, tenant_id: str, source_id: str, data: bytes
    ) -> dict:
        await self._source(tenant_id, source_id)
        reader = csv.DictReader(io.StringIO(_decode(data)))
        if not reader.fieldnames:
            raise AppError("CSV 缺少表头")
        headers = {(name or "").strip().lower() for name in reader.fieldnames}
        missing = [name for name in REQUIRED_COLUMNS if name not in headers]
        if missing:
            raise AppError(f"CSV 缺少必需列：{', '.join(missing)}（asset, field）")

        rows: list[dict[str, str]] = []
        skipped = 0
        for raw in reader:
            row = {
                (key or "").strip().lower(): (value or "").strip()
                for key, value in raw.items()
                if key is not None
            }
            if not row.get("asset") or not row.get("field"):
                skipped += 1
                continue
            rows.append(row)
            if len(rows) > MAX_IMPORT_ROWS:
                raise AppError(f"单次最多导入 {MAX_IMPORT_ROWS} 行字段")

        if not rows:
            raise AppError("CSV 没有可导入的数据行")

        result = await self._upsert_rows(tenant_id, source_id, rows)
        result["skipped_rows"] = skipped
        return result

    async def _upsert_rows(
        self,
        tenant_id: str,
        source_id: str,
        rows: list[dict[str, str]],
        *,
        table_hashes: dict[str, str] | None = None,
        commit: bool = True,
    ) -> dict:
        """按资产名 + 字段名 upsert；人工确认的分级不被自动识别覆盖。

        `table_hashes` 只在连接器同步时传入，用于把表结构指纹写回资产；
        `commit=False` 由调用方在清理已删表/字段后统一提交。
        """
        assets = {
            item.name: item
            for item in await self.session.scalars(
                select(DataAsset).where(
                    DataAsset.tenant_id == tenant_id, DataAsset.source_id == source_id
                )
            )
        }
        existing_fields = {
            (item.asset_id, item.name): item
            for item in await self.session.scalars(
                select(DataField).where(
                    DataField.tenant_id == tenant_id,
                    DataField.asset_id.in_([asset.id for asset in assets.values()] or [""]),
                )
            )
        }
        classification_map = {
            item.field_id: item
            for item in await self.session.scalars(
                select(Classification).where(
                    Classification.tenant_id == tenant_id,
                    Classification.field_id.in_(
                        [field.id for field in existing_fields.values()] or [""]
                    ),
                )
            )
        }

        matrix_id, custom_rule_items = await self._classification_config(tenant_id)
        custom_rules = build_custom_rules(custom_rule_items)
        matrix_version = matrix_info(matrix_id)["version"]
        assets_created = 0
        fields_created = 0
        fields_updated = 0
        sensitive_fields: set[str] = set()

        for row in rows:
            asset_name = row["asset"]
            asset = assets.get(asset_name)
            if asset is None:
                asset = DataAsset(
                    tenant_id=tenant_id,
                    source_id=source_id,
                    name=asset_name,
                )
                self.session.add(asset)
                await self.session.flush()
                assets[asset_name] = asset
                assets_created += 1
            if table_hashes is not None and asset_name in table_hashes:
                asset.meta_hash = table_hashes[asset_name]

            key = (asset.id, row["field"])
            field = existing_fields.get(key)
            if field is None:
                field = DataField(
                    tenant_id=tenant_id,
                    asset_id=asset.id,
                    name=row["field"],
                )
                self.session.add(field)
                await self.session.flush()
                existing_fields[key] = field
                fields_created += 1
            else:
                fields_updated += 1

            field.data_type = (row.get("type") or "")[:50]
            field.comment = (row.get("comment") or "")[:255]
            samples = _samples(row.get("sample") or "")
            # 识别用原始样例，入库与导出只保留掩码后的值
            field.sample = " | ".join(mask_samples(samples))[:SAMPLE_MAX]

            classification = classification_map.get(field.id)
            if classification is not None and classification.status == "confirmed":
                # 人工确认结果不被自动识别覆盖，重导只更新元数据
                if classification.level == "sensitive":
                    sensitive_fields.add(field.id)
                continue

            result = classify_field(
                field.name,
                field.comment,
                samples,
                matrix_id=matrix_id,
                custom_rules=custom_rules,
            )
            if classification is None:
                classification = Classification(
                    tenant_id=tenant_id,
                    field_id=field.id,
                )
                self.session.add(classification)
                classification_map[field.id] = classification
            classification.level = result.level
            classification.category = result.category
            classification.rule_id = result.rule_id
            classification.confidence = result.confidence
            classification.matrix_id = matrix_id
            classification.matrix_version = matrix_version
            classification.source = "rule"
            classification.status = "auto"
            if result.level == "sensitive":
                sensitive_fields.add(field.id)

        if commit:
            await self.session.commit()
        return {
            "source_id": source_id,
            "assets_created": assets_created,
            "fields_created": fields_created,
            "fields_updated": fields_updated,
            "sensitive_fields": len(sensitive_fields),
            "skipped_rows": 0,
        }

    async def _delete_fields(self, tenant_id: str, field_ids: list[str]) -> None:
        """删除字段及其分级记录；表/字段在远端已不存在时使用。"""
        if not field_ids:
            return
        for model, condition in (
            (Classification, Classification.field_id.in_(field_ids)),
            (DataField, DataField.id.in_(field_ids)),
        ):
            await self.session.execute(
                delete(model)
                .where(model.tenant_id == tenant_id, condition)
                .execution_options(synchronize_session=False)
            )

    async def sync_source(
        self,
        tenant_id: str,
        source_id: str,
        *,
        trigger: str = "manual",
        full: bool = False,
    ) -> dict:
        """从数据库连接器拉取元数据，按表结构指纹做增量同步。

        1. 指纹（表名/注释/列名/类型/注释）与上次一致的表跳过采样与字段写入；
        2. 变化或新增的表照常 upsert，并删除该表已不存在的字段；
        3. 表清单未被 `max_tables` 截断时，删除远端已不存在的表及其字段与分级；
        4. 人工确认的分级不被自动识别覆盖，但远端删表/删列会连带清理记录。
        """
        source = await self._source(tenant_id, source_id)
        if source.kind not in DATABASE_KINDS:
            raise AppError("只有数据库类型的数据源支持同步")
        started_at = datetime.now(UTC)
        clock = time.perf_counter()
        try:
            counts = await self._run_sync(tenant_id, source, full=full)
        except Exception as exc:  # noqa: BLE001 失败同样留历史与计数，随后原样抛出
            await self._record_sync(
                source,
                trigger=trigger,
                full=full,
                started_at=started_at,
                duration_ms=_elapsed_ms(clock),
                error=str(exc)[:500] or exc.__class__.__name__,
                counts={},
            )
            raise
        finished_at = await self._record_sync(
            source,
            trigger=trigger,
            full=full,
            started_at=started_at,
            duration_ms=_elapsed_ms(clock),
            error="",
            counts=counts,
        )
        counts.update(trigger=trigger, last_synced_at=finished_at)
        return counts

    async def _run_sync(
        self, tenant_id: str, source: DataSource, *, full: bool
    ) -> dict:
        """执行一次内省与 upsert；状态与历史由 `_record_sync` 统一收尾。"""
        source_id = source.id
        assets = list(
            await self.session.scalars(
                select(DataAsset).where(
                    DataAsset.tenant_id == tenant_id,
                    DataAsset.source_id == source_id,
                )
            )
        )
        # 全量模式忽略已存指纹：重新采样并按当前模板识别，用于切换矩阵后刷新
        known = (
            {}
            if full
            else {item.name: item.meta_hash for item in assets if item.meta_hash}
        )
        try:
            result = await introspect(
                source.kind, source.config or {}, known_hashes=known
            )
        except ConnectorError as exc:
            raise AppError(str(exc)) from exc
        if not result.fields:
            raise AppError("未读取到任何表或字段，请检查 schema / 连接配置")

        changed = {
            name
            for name, digest in result.table_hashes.items()
            if known.get(name) != digest
        }
        remote_fields: dict[str, set[str]] = {}
        for item in result.fields:
            remote_fields.setdefault(item.asset, set()).add(item.field)
        rows = [
            {
                "asset": item.asset,
                "field": item.field,
                "type": item.data_type,
                "comment": item.comment,
                "sample": item.sample,
            }
            for item in result.fields
            if item.asset in changed
        ]

        if rows:
            counts = await self._upsert_rows(
                tenant_id,
                source_id,
                rows,
                table_hashes={name: result.table_hashes[name] for name in changed},
                commit=False,
            )
        else:
            counts = {
                "source_id": source_id,
                "assets_created": 0,
                "fields_created": 0,
                "fields_updated": 0,
                "sensitive_fields": 0,
                "skipped_rows": 0,
            }

        fields_removed = 0
        for asset in assets:
            if asset.name not in changed:
                continue
            existing = (
                await self.session.execute(
                    select(DataField.id, DataField.name).where(
                        DataField.tenant_id == tenant_id,
                        DataField.asset_id == asset.id,
                    )
                )
            ).all()
            removed_ids = [
                field_id
                for field_id, name in existing
                if name not in remote_fields.get(asset.name, set())
            ]
            await self._delete_fields(tenant_id, removed_ids)
            fields_removed += len(removed_ids)

        assets_removed = 0
        # 截断时远端表清单不完整，不能据此判定「表已删除」
        if not result.truncated:
            for asset in assets:
                if asset.name in result.table_hashes:
                    continue
                field_ids = list(
                    await self.session.scalars(
                        select(DataField.id).where(
                            DataField.tenant_id == tenant_id,
                            DataField.asset_id == asset.id,
                        )
                    )
                )
                await self._delete_fields(tenant_id, field_ids)
                await self.session.delete(asset)
                fields_removed += len(field_ids)
                assets_removed += 1

        counts.update(
            tables_skipped=len(result.table_hashes) - len(changed),
            assets_removed=assets_removed,
            fields_removed=fields_removed,
        )
        return counts

    async def _record_sync(
        self,
        source: DataSource,
        *,
        trigger: str,
        full: bool,
        started_at: datetime,
        duration_ms: int,
        error: str,
        counts: dict,
    ) -> datetime:
        """写一条同步历史，同时更新源状态、连续失败次数与最近尝试时间。

        跨过告警阈值（失败达到阈值 / 从阈值以上恢复）时，提交后 best-effort
        推送一次 Webhook；通知失败只记日志，不影响同步结果。
        """
        finished_at = datetime.now(UTC)
        previous_failures = source.consecutive_failures or 0
        threshold = max(1, get_settings().asset_sync_alert_threshold)
        source.last_attempt_at = finished_at
        if error:
            source.status = "error"
            source.last_error = error
            source.consecutive_failures = previous_failures + 1
        else:
            source.status = "ready"
            source.last_error = ""
            source.last_synced_at = finished_at
            source.consecutive_failures = 0
            # 告警期结束：确认与静默一并清空，下一轮故障重新开始
            source.alert_acknowledged_at = None
            source.alert_acknowledged_by = ""
            source.alert_silenced_until = None
        event = should_notify(previous_failures, source.consecutive_failures, threshold)
        payload = (
            build_payload(
                event=event,
                tenant_id=source.tenant_id,
                source_id=source.id,
                name=source.name,
                kind=source.kind,
                status=source.status,
                consecutive_failures=source.consecutive_failures,
                previous_failures=previous_failures,
                threshold=threshold,
                last_error=source.last_error,
                last_attempt_at=source.last_attempt_at,
            )
            if event
            else None
        )
        self.session.add(
            DataSourceSync(
                tenant_id=source.tenant_id,
                source_id=source.id,
                trigger=trigger,
                full=full,
                ok=not error,
                started_at=started_at,
                duration_ms=duration_ms,
                error=error,
                # 只存计数，时间与触发方式已在列上
                counts={
                    key: value
                    for key, value in counts.items()
                    if key not in {"source_id", "trigger", "last_synced_at"}
                },
            )
        )
        await self.session.commit()
        if payload is not None:
            delivered = await send_alert(payload)
            try:
                await alert_delivery.record_delivery(
                    self.session,
                    tenant_id=source.tenant_id,
                    event=payload["event"],
                    target=get_settings().asset_alert_webhook_url,
                    payload=payload,
                    delivered=delivered,
                    related_id=source.id,
                )
            except Exception:  # noqa: BLE001 投递记录失败不影响同步结果
                logger.warning(
                    "同步告警投递记录写入失败：source=%s", source.id, exc_info=True
                )
        return finished_at

    async def list_syncs(
        self, tenant_id: str, source_id: str, *, limit: int = 20, offset: int = 0
    ) -> dict:
        """同步历史分页，按开始时间倒序。"""
        await self._source(tenant_id, source_id)
        condition = (
            DataSourceSync.tenant_id == tenant_id,
            DataSourceSync.source_id == source_id,
        )
        total = await self.session.scalar(
            select(func.count(DataSourceSync.id)).where(*condition)
        )
        rows = await self.session.scalars(
            select(DataSourceSync)
            .where(*condition)
            .order_by(DataSourceSync.started_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return {
            "items": [_sync_read(row) for row in rows],
            "total": int(total or 0),
            "limit": limit,
            "offset": offset,
        }

    async def sync_alerts(
        self,
        tenant_id: str,
        *,
        min_failures: int | None = None,
        include_silenced: bool = False,
    ) -> list[dict]:
        """连续失败达到阈值的数据源，按失败次数倒序，供告警条与运维排查。

        阈值缺省取 `IDCA_ASSET_SYNC_ALERT_THRESHOLD`（默认 2）：单次瞬时失败只
        留在卡片徽标上，连续失败才进入告警清单。`min_failures` 由接口显式覆盖；
        默认排除静默期内的源，`include_silenced=True` 用于展示与取消静默。
        """
        threshold = max(
            1,
            get_settings().asset_sync_alert_threshold
            if min_failures is None
            else min_failures,
        )
        conditions = [
            DataSource.tenant_id == tenant_id,
            DataSource.consecutive_failures >= threshold,
        ]
        now = datetime.now(UTC)
        if not include_silenced:
            conditions.append(
                or_(
                    DataSource.alert_silenced_until.is_(None),
                    DataSource.alert_silenced_until <= now,
                )
            )
        rows = await self.session.scalars(
            select(DataSource)
            .where(*conditions)
            .order_by(
                DataSource.consecutive_failures.desc(),
                DataSource.last_attempt_at.desc(),
            )
        )
        return [_alert_read(source, now=now) for source in rows]

    async def acknowledge_alert(
        self, tenant_id: str, source_id: str, *, actor: str
    ) -> dict:
        """人工确认告警：记录操作者，条目仍留在清单中。"""
        source = await self._source(tenant_id, source_id)
        if (source.consecutive_failures or 0) < 1:
            raise AppError("该数据源当前没有失败告警")
        source.alert_acknowledged_at = datetime.now(UTC)
        source.alert_acknowledged_by = (actor or "")[:255]
        await self.session.commit()
        await self.session.refresh(source)
        return _alert_read(source)

    async def silence_alert(
        self, tenant_id: str, source_id: str, *, hours: int
    ) -> dict:
        """静默告警：hours=0 解除静默，1~720 小时内默认清单不再展示。"""
        source = await self._source(tenant_id, source_id)
        if not 0 <= hours <= 720:
            raise AppError("静默时长需在 0~720 小时之间")
        if hours and (source.consecutive_failures or 0) < 1:
            raise AppError("该数据源当前没有失败告警")
        source.alert_silenced_until = (
            datetime.now(UTC) + timedelta(hours=hours) if hours else None
        )
        await self.session.commit()
        await self.session.refresh(source)
        return _alert_read(source)

    async def test_source(self, tenant_id: str, source_id: str) -> None:
        source = await self._source(tenant_id, source_id)
        if source.kind not in DATABASE_KINDS:
            raise AppError("只有数据库类型的数据源支持连接测试")
        try:
            await test_connection(source.kind, source.config or {})
        except ConnectorError as exc:
            source.status = "error"
            source.last_error = str(exc)[:500]
            await self.session.commit()
            raise AppError(str(exc)) from exc
        source.status = "ready"
        source.last_error = ""
        await self.session.commit()

    async def data_map(self, tenant_id: str) -> dict:
        """数据地图：数据源 → 资产两级，带各级别计数与敏感占比。"""
        sources = list(
            await self.session.scalars(
                select(DataSource)
                .where(DataSource.tenant_id == tenant_id)
                .order_by(DataSource.created_at.desc())
            )
        )
        assets = list(
            await self.session.scalars(
                select(DataAsset)
                .where(DataAsset.tenant_id == tenant_id)
                .order_by(DataAsset.name)
            )
        )
        counts = (
            await self.session.execute(
                select(
                    DataField.asset_id,
                    Classification.level,
                    func.count(DataField.id),
                )
                .outerjoin(Classification, Classification.field_id == DataField.id)
                .where(DataField.tenant_id == tenant_id)
                .group_by(DataField.asset_id, Classification.level)
            )
        ).all()
        by_asset: dict[str, dict] = {}
        for asset_id, level, count in counts:
            entry = by_asset.setdefault(asset_id, {"total": 0, "levels": {}})
            entry["total"] += int(count)
            if level:
                entry["levels"][level] = entry["levels"].get(level, 0) + int(count)

        # 字段级热力：只取 id/名称/级别，限量避免地图响应过大
        field_rows = (
            await self.session.execute(
                select(DataField.id, DataField.asset_id, DataField.name, Classification.level)
                .outerjoin(Classification, Classification.field_id == DataField.id)
                .where(DataField.tenant_id == tenant_id)
                .order_by(DataField.asset_id, DataField.name)
                .limit(MAP_FIELDS_LIMIT + 1)
            )
        ).all()
        fields_truncated = len(field_rows) > MAP_FIELDS_LIMIT
        fields_by_asset: dict[str, list[dict]] = {}
        for field_id, asset_id, name, level in field_rows[:MAP_FIELDS_LIMIT]:
            fields_by_asset.setdefault(asset_id, []).append(
                {"id": field_id, "name": name, "level": level or "unknown"}
            )

        assets_by_source: dict[str, list[dict]] = {}
        for asset in assets:
            entry = by_asset.get(asset.id, {"total": 0, "levels": {}})
            levels = {name: int(entry["levels"].get(name, 0)) for name in LEVELS}
            total = int(entry["total"])
            assets_by_source.setdefault(asset.source_id, []).append(
                {
                    "id": asset.id,
                    "name": asset.name,
                    "field_count": total,
                    "by_level": levels,
                    "sensitive_ratio": round(levels["sensitive"] / total, 3) if total else 0.0,
                    "fields": fields_by_asset.get(asset.id, []),
                }
            )

        result = []
        for source in sources:
            source_assets = assets_by_source.get(source.id, [])
            levels = {name: 0 for name in LEVELS}
            for asset in source_assets:
                for name in LEVELS:
                    levels[name] += asset["by_level"][name]
            result.append(
                {
                    **_source_read(source),
                    "field_count": sum(asset["field_count"] for asset in source_assets),
                    "by_level": levels,
                    "assets": source_assets,
                }
            )
        return {"sources": result, "fields_truncated": fields_truncated}

    async def list_fields(
        self,
        tenant_id: str,
        *,
        level: str | None = None,
        status: str | None = None,
        source_id: str | None = None,
        asset_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        condition = [DataField.tenant_id == tenant_id]
        if level:
            condition.append(Classification.level == level)
        if status:
            condition.append(Classification.status == status)
        if source_id:
            condition.append(DataAsset.source_id == source_id)
        if asset_id:
            condition.append(DataField.asset_id == asset_id)
        base = (
            select(DataField, DataAsset.name, Classification)
            .join(DataAsset, DataAsset.id == DataField.asset_id)
            .outerjoin(Classification, Classification.field_id == DataField.id)
            .where(*condition)
        )
        rows = (
            await self.session.execute(
                base.order_by(DataAsset.name, DataField.name).limit(limit).offset(offset)
            )
        ).all()
        total = await self.session.scalar(
            select(func.count())
            .select_from(DataField)
            .join(DataAsset, DataAsset.id == DataField.asset_id)
            .outerjoin(Classification, Classification.field_id == DataField.id)
            .where(*condition)
        )
        return [
            _field_read(field, asset_name, classification)
            for field, asset_name, classification in rows
        ], int(total or 0)

    async def export_fields(
        self,
        tenant_id: str,
        *,
        level: str | None = None,
        status: str | None = None,
        source_id: str | None = None,
        asset_id: str | None = None,
        keyword: str | None = None,
        limit: int = 10000,
    ) -> list[dict]:
        """分级台账明细：含数据源名与分级依据，按数据源/资产/字段排序。"""
        condition = [DataField.tenant_id == tenant_id]
        if level:
            condition.append(Classification.level == level)
        if status:
            condition.append(Classification.status == status)
        if source_id:
            condition.append(DataAsset.source_id == source_id)
        if asset_id:
            condition.append(DataField.asset_id == asset_id)
        if keyword:
            condition.append(DataField.name.ilike(f"%{keyword}%"))
        rows = (
            await self.session.execute(
                select(DataField, DataAsset.name, DataSource.name, Classification)
                .join(DataAsset, DataAsset.id == DataField.asset_id)
                .join(DataSource, DataSource.id == DataAsset.source_id)
                .outerjoin(Classification, Classification.field_id == DataField.id)
                .where(*condition)
                .order_by(DataSource.name, DataAsset.name, DataField.name)
                .limit(limit)
            )
        ).all()
        return [
            {
                "source_name": source_name,
                "asset_name": asset_name,
                "field": field,
                "classification": _classification_read(classification),
            }
            for field, asset_name, source_name, classification in rows
        ]

    async def reclassify_field(
        self,
        tenant_id: str,
        field_id: str,
        *,
        level: str,
        category: str,
        reviewed_by: str,
    ) -> dict:
        if level not in LEVELS:
            raise AppError(f"不支持的分级：{level}")
        field = await self.session.get(DataField, field_id)
        if field is None or field.tenant_id != tenant_id:
            raise NotFoundError("字段不存在")
        asset_name = await self.session.scalar(
            select(DataAsset.name).where(DataAsset.id == field.asset_id)
        )
        classification = await self.session.scalar(
            select(Classification).where(Classification.field_id == field.id)
        )
        if classification is None:
            classification = Classification(tenant_id=tenant_id, field_id=field.id)
            self.session.add(classification)
        classification.level = level
        classification.category = (category or level_labels().get(level, level)).strip()[:50]
        classification.source = "manual"
        classification.status = "confirmed"
        classification.confidence = 1.0
        classification.reviewed_by = reviewed_by
        classification.reviewed_at = datetime.now(UTC)
        await self.session.commit()
        await self.session.refresh(classification)
        return _field_read(field, asset_name or "", classification)

    async def reclassify_many(
        self,
        tenant_id: str,
        field_ids: list[str],
        *,
        level: str,
        category: str,
        reviewed_by: str,
    ) -> int:
        """批量人工确认：任一条不存在或越权则整批拒绝，全部成功才提交。"""
        unique_ids = list(dict.fromkeys(field_ids))
        if not 1 <= len(unique_ids) <= 100:
            raise AppError("单次批量确认 1~100 个字段")
        if level not in LEVELS:
            raise AppError(f"不支持的分级：{level}")
        fields = list(
            await self.session.scalars(
                select(DataField).where(
                    DataField.tenant_id == tenant_id, DataField.id.in_(unique_ids)
                )
            )
        )
        if len(fields) != len(unique_ids):
            raise NotFoundError("部分字段不存在或不属于当前租户")
        classifications = {
            item.field_id: item
            for item in await self.session.scalars(
                select(Classification).where(Classification.field_id.in_(unique_ids))
            )
        }
        now = datetime.now(UTC)
        label = (category or level_labels().get(level, level)).strip()[:50]
        for field in fields:
            classification = classifications.get(field.id)
            if classification is None:
                classification = Classification(tenant_id=tenant_id, field_id=field.id)
                self.session.add(classification)
            classification.level = level
            classification.category = label
            classification.source = "manual"
            classification.status = "confirmed"
            classification.confidence = 1.0
            classification.reviewed_by = reviewed_by
            classification.reviewed_at = now
        await self.session.commit()
        return len(fields)

    async def stats(self, tenant_id: str) -> dict:
        by_level = {level: 0 for level in LEVELS}
        rows = await self.session.execute(
            select(Classification.level, func.count(Classification.id))
            .where(Classification.tenant_id == tenant_id)
            .group_by(Classification.level)
        )
        for level, count in rows:
            if level in by_level:
                by_level[level] = int(count)
        sources = await self.session.scalar(
            select(func.count()).select_from(DataSource).where(DataSource.tenant_id == tenant_id)
        )
        assets = await self.session.scalar(
            select(func.count()).select_from(DataAsset).where(DataAsset.tenant_id == tenant_id)
        )
        fields = await self.session.scalar(
            select(func.count()).select_from(DataField).where(DataField.tenant_id == tenant_id)
        )
        matrix = load_matrix(await self._matrix_id(tenant_id))
        return {
            "sources": int(sources or 0),
            "assets": int(assets or 0),
            "fields": int(fields or 0),
            "unknown_fields": by_level.get("unknown", 0),
            "by_level": by_level,
            "matrix_id": matrix.id,
            "matrix_name": matrix.name,
            "matrix_standard": matrix.standard,
            "matrix_version": matrix.version,
        }
