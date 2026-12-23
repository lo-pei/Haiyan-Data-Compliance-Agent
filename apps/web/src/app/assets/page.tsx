"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  acknowledgeSyncAlert,
  ApiError,
  batchReclassifyAssetFields,
  createAssetSource,
  exportAssetFields,
  exportAssetMap,
  getAssetMap,
  getAssetStats,
  getSourceSyncs,
  getSyncAlerts,
  getUser,
  importAssetFields,
  listAssetFields,
  listAssetSources,
  reclassifyAssetField,
  silenceSyncAlert,
  syncAssetSource,
  testAssetSource,
} from "@/lib/api";
import type {
  AssetField,
  AssetStats,
  ClassificationLevel,
  DataMap,
  DataSourceItem,
  SourceSyncItem,
  SyncAlert,
} from "@/lib/types";

const LEVELS: { value: ClassificationLevel; label: string; tone: string }[] = [
  { value: "sensitive", label: "敏感个人信息", tone: "text-danger" },
  { value: "personal", label: "个人信息", tone: "text-warn" },
  { value: "internal", label: "内部数据", tone: "text-ink" },
  { value: "public", label: "公开数据", tone: "text-ok" },
  { value: "unknown", label: "待确认", tone: "text-ink-muted" },
];

const LEVEL_LABEL: Record<string, string> = Object.fromEntries(
  LEVELS.map((item) => [item.value, item.label]),
);

const LEVEL_TONE: Record<string, string> = Object.fromEntries(
  LEVELS.map((item) => [item.value, item.tone]),
);

const LEVEL_BAR = [
  { key: "sensitive", className: "bg-danger" },
  { key: "personal", className: "bg-warn" },
  { key: "internal", className: "bg-ink" },
  { key: "public", className: "bg-ok" },
  { key: "unknown", className: "bg-line" },
];

const LEVEL_BG: Record<string, string> = Object.fromEntries(
  LEVEL_BAR.map((item) => [item.key, item.className]),
);

const PAGE_SIZE = 20;
const PAGE_SIZES = [20, 50, 100];

const KIND_LABEL: Record<string, string> = {
  csv: "CSV 导入",
  manual: "手工",
  postgresql: "PostgreSQL",
  mysql: "MySQL",
  sqlite: "SQLite",
};

const DATABASE_KINDS = new Set(["postgresql", "mysql", "sqlite"]);

const formatRetry = (value: string | null | undefined): string =>
  value
    ? new Date(value).toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      })
    : "";
const WRITE_ROLES = ["platform_admin", "tenant_admin", "steward"];

const SYNC_TRIGGER_LABEL: Record<string, string> = {
  manual: "手动",
  auto: "定时",
  script: "脚本",
};

function LevelBar({ counts }: { counts: Record<string, number> }) {
  const total = Object.values(counts).reduce((sum, value) => sum + value, 0);
  if (total === 0) return <div className="h-1.5 bg-line" />;
  return (
    <div className="flex h-1.5 overflow-hidden">
      {LEVEL_BAR.map((item) => {
        const count = counts[item.key] ?? 0;
        if (count === 0) return null;
        return (
          <div
            key={item.key}
            className={item.className}
            style={{ width: `${(count / total) * 100}%` }}
            title={`${LEVEL_LABEL[item.key]} ${count}`}
          />
        );
      })}
    </div>
  );
}

/** 从地址栏读取数据源、资产、分级、页码与页大小；非法值回落默认，保证分享/刷新后台账可还原。 */
function readAssetListState(): {
  sourceId: string;
  assetId: string;
  level: "" | ClassificationLevel;
  pageIndex: number;
  pageSize: number;
} {
  if (typeof window === "undefined") {
    return { sourceId: "", assetId: "", level: "", pageIndex: 0, pageSize: PAGE_SIZE };
  }
  const params = new URLSearchParams(window.location.search);
  const level = params.get("level") ?? "";
  const rawPage = Number.parseInt(params.get("page") ?? "1", 10);
  const rawSize = Number.parseInt(params.get("size") ?? String(PAGE_SIZE), 10);
  return {
    sourceId: (params.get("source") ?? "").trim().slice(0, 64),
    assetId: (params.get("asset") ?? "").trim().slice(0, 64),
    level: LEVELS.some((item) => item.value === level)
      ? (level as ClassificationLevel)
      : "",
    pageIndex: Number.isInteger(rawPage) && rawPage >= 1 ? rawPage - 1 : 0,
    pageSize: PAGE_SIZES.includes(rawSize) ? rawSize : PAGE_SIZE,
  };
}

export default function AssetsPage() {
  const [stats, setStats] = useState<AssetStats | null>(null);
  const [sources, setSources] = useState<DataSourceItem[]>([]);
  const [dataMap, setDataMap] = useState<DataMap | null>(null);
  // 数据地图字段名筛选：只看含匹配字段的资产，匹配范围受热力快照上限约束
  const [mapFieldQuery, setMapFieldQuery] = useState("");
  // 地图导出粒度：资产汇总（一行一资产）或字段明细（一行一字段，可带字段名筛选）
  const [mapGranularity, setMapGranularity] = useState<"asset" | "field">("asset");
  const [activeId, setActiveId] = useState("");
  const [assetFilter, setAssetFilter] = useState("");
  const [levelFilter, setLevelFilter] = useState<"" | ClassificationLevel>("");
  const [pageItems, setPageItems] = useState<AssetField[]>([]);
  const [pageTotal, setPageTotal] = useState(0);
  const [pageIndex, setPageIndex] = useState(0);
  const [pageSize, setPageSize] = useState(PAGE_SIZE);
  // 页码跳转输入草稿：跳转后清空，占位符显示当前页
  const [pageJumpDraft, setPageJumpDraft] = useState("");
  const [fieldsLoading, setFieldsLoading] = useState(false);
  const [canWrite, setCanWrite] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [kind, setKind] = useState<"csv" | "postgresql" | "mysql" | "sqlite">("csv");
  const [dsnEnv, setDsnEnv] = useState("");
  const [schemaName, setSchemaName] = useState("");
  const [syncInterval, setSyncInterval] = useState("0");
  const [creating, setCreating] = useState(false);
  const [importing, setImporting] = useState(false);
  const [syncing, setSyncing] = useState<"" | "incremental" | "full">("");
  const [testing, setTesting] = useState(false);
  const [savingField, setSavingField] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [batchLevel, setBatchLevel] = useState<ClassificationLevel>("internal");
  const [batchBusy, setBatchBusy] = useState(false);
  const [exporting, setExporting] = useState<"" | "csv" | "xlsx">("");
  const [mapExporting, setMapExporting] = useState<"" | "csv" | "xlsx">("");
  const [alerts, setAlerts] = useState<SyncAlert[]>([]);
  const [alertBusy, setAlertBusy] = useState("");
  const [syncs, setSyncs] = useState<SourceSyncItem[]>([]);
  const [syncsOpen, setSyncsOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  // 地址栏恢复完成前不写回地址栏；数据源与资产只在首次概览返回时应用一次
  const [listRestored, setListRestored] = useState(false);
  const restoredRef = useRef<ReturnType<typeof readAssetListState> | null>(null);
  const restoreAppliedRef = useRef(false);
  const initialActiveRef = useRef(true);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const user = getUser();
    setCanWrite(
      Boolean(
        user &&
          (user.is_superuser ||
            user.roles.some((role) => WRITE_ROLES.includes(role))),
      ),
    );
  }, []);

  const loadOverview = useCallback(async () => {
    try {
      const [nextStats, nextSources, nextMap, nextAlerts] = await Promise.all([
        getAssetStats(),
        listAssetSources(),
        getAssetMap(),
        getSyncAlerts(true),
      ]);
      setStats(nextStats);
      setSources(nextSources);
      setDataMap(nextMap);
      setAlerts(nextAlerts);
      // 地址栏数据源存在才采用，否则回落第一个；资产只在两者匹配时恢复一次
      const restored = restoredRef.current;
      const wantedSource = restored?.sourceId ?? "";
      const appliedSource =
        wantedSource && nextSources.some((item) => item.id === wantedSource)
          ? wantedSource
          : nextSources[0]?.id || "";
      setActiveId((current) => current || appliedSource);
      if (restored && !restoreAppliedRef.current) {
        restoreAppliedRef.current = true;
        setAssetFilter(
          appliedSource && appliedSource === wantedSource ? restored.assetId : "",
        );
      }
      setError("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "读取数据资产失败");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadSyncs = useCallback(async () => {
    if (!activeId) {
      setSyncs([]);
      return;
    }
    try {
      const page = await getSourceSyncs(activeId, 5);
      setSyncs(page.items);
    } catch {
      setSyncs([]);
    }
  }, [activeId]);

  const loadFields = useCallback(async () => {
    if (!activeId) {
      setPageItems([]);
      setPageTotal(0);
      return;
    }
    setFieldsLoading(true);
    try {
      const page = await listAssetFields({
        level: levelFilter || undefined,
        sourceId: activeId,
        assetId: assetFilter || undefined,
        limit: pageSize,
        offset: pageIndex * pageSize,
      });
      setPageItems(page.items);
      setPageTotal(page.total);
      setError("");
      // 地址栏页码越界时钳到最后一页（无记录回第 1 页）
      const lastPage = Math.max(0, Math.ceil(page.total / pageSize) - 1);
      if (pageIndex > lastPage) {
        setPageIndex(lastPage);
        return;
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "读取字段台账失败");
    } finally {
      setFieldsLoading(false);
    }
  }, [activeId, levelFilter, assetFilter, pageIndex, pageSize]);

  // 挂载后先读取地址栏；数据源需等概览返回后再匹配
  useEffect(() => {
    const state = readAssetListState();
    restoredRef.current = state;
    setLevelFilter(state.level);
    setPageIndex(state.pageIndex);
    setPageSize(state.pageSize);
    setListRestored(true);
  }, []);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  // 首次确定数据源时保留地址栏带来的资产与页码，之后切换数据源才清空
  useEffect(() => {
    if (!activeId) return;
    if (initialActiveRef.current) {
      initialActiveRef.current = false;
      return;
    }
    setAssetFilter("");
    setPageIndex(0);
  }, [activeId]);

  useEffect(() => {
    void loadFields();
  }, [loadFields]);

  // 非默认才写入地址栏：首数据源不写 source，资产需与数据源同现，页码需有数据源
  useEffect(() => {
    if (!listRestored || loading) return;
    const params = new URLSearchParams();
    const firstSourceId = sources[0]?.id ?? "";
    if (activeId && activeId !== firstSourceId) params.set("source", activeId);
    if (activeId && assetFilter) params.set("asset", assetFilter);
    if (levelFilter) params.set("level", levelFilter);
    if (pageSize !== PAGE_SIZE) params.set("size", String(pageSize));
    if (activeId && pageIndex > 0) params.set("page", String(pageIndex + 1));
    const query = params.toString();
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}${query ? `?${query}` : ""}`,
    );
  }, [listRestored, loading, activeId, sources, assetFilter, levelFilter, pageIndex, pageSize]);

  const activeSource = sources.find((item) => item.id === activeId) ?? null;
  const fields = pageItems;
  const pageCount = Math.max(1, Math.ceil(pageTotal / pageSize));

  /** 页码跳转：按 1 起解析，空/非数字不动作，越界钳到首/末页，跳转后清空输入。 */
  function jumpToPage() {
    const target = Number.parseInt(pageJumpDraft, 10);
    if (Number.isNaN(target)) return;
    setPageIndex(Math.min(Math.max(target, 1), pageCount) - 1);
    setPageJumpDraft("");
  }

  useEffect(() => {
    setSelectedIds([]);
  }, [activeId, assetFilter, levelFilter, pageIndex]);

  const allSelected =
    fields.length > 0 && fields.every((field) => selectedIds.includes(field.id));

  function toggleField(fieldId: string) {
    setSelectedIds((current) =>
      current.includes(fieldId)
        ? current.filter((item) => item !== fieldId)
        : [...current, fieldId],
    );
  }

  function toggleAll() {
    setSelectedIds(allSelected ? [] : fields.map((field) => field.id));
  }

  async function submitBatch() {
    if (selectedIds.length === 0) return;
    setBatchBusy(true);
    setNotice("");
    try {
      const result = await batchReclassifyAssetFields(selectedIds, batchLevel);
      setNotice(
        `已批量确认 ${result.updated} 个字段为「${LEVEL_LABEL[batchLevel]}」`,
      );
      setSelectedIds([]);
      const [nextStats, nextMap] = await Promise.all([getAssetStats(), getAssetMap()]);
      setStats(nextStats);
      setDataMap(nextMap);
      await loadFields();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "批量确认失败");
    } finally {
      setBatchBusy(false);
    }
  }

  async function submitExport(format: "csv" | "xlsx") {
    setExporting(format);
    setNotice("");
    try {
      await exportAssetFields({
        level: levelFilter || undefined,
        sourceId: activeId || undefined,
        assetId: assetFilter || undefined,
        format,
      });
      setNotice(`台账已导出（${format.toUpperCase()}）`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导出台账失败");
    } finally {
      setExporting("");
    }
  }

  async function submitMapExport(format: "csv" | "xlsx") {
    setMapExporting(format);
    setNotice("");
    try {
      await exportAssetMap(format, {
        granularity: mapGranularity,
        keyword: mapGranularity === "field" ? mapFieldQuery.trim() : undefined,
      });
      setNotice(
        mapGranularity === "field"
          ? `字段明细已导出（${format.toUpperCase()}）`
          : `数据地图已导出（${format.toUpperCase()}）`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导出数据地图失败");
    } finally {
      setMapExporting("");
    }
  }

  async function submitSource(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) {
      setError("数据源名称不能为空");
      return;
    }
    if (kind !== "csv" && !dsnEnv.trim()) {
      setError("数据库连接器需要填写 DSN 环境变量名");
      return;
    }
    setCreating(true);
    setNotice("");
    try {
      const source = await createAssetSource({
        name: name.trim(),
        description: description.trim(),
        kind,
        config:
          kind === "csv"
            ? undefined
            : {
                dsn_env: dsnEnv.trim(),
                schema: schemaName.trim(),
                max_tables: 50,
                sample_rows: 3,
                sync_interval_minutes: Number(syncInterval) || 0,
              },
      });
      setName("");
      setDescription("");
      setDsnEnv("");
      setSchemaName("");
      setSyncInterval("0");
      setNotice(
        kind === "csv"
          ? `已创建数据源「${source.name}」，可导入字段元数据`
          : `已创建数据源「${source.name}」，请先测试连接再同步元数据`,
      );
      await loadOverview();
      setActiveId(source.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "创建数据源失败");
    } finally {
      setCreating(false);
    }
  }

  async function submitImport() {
    const file = fileRef.current?.files?.[0];
    if (!file) {
      setError("请选择 CSV 文件");
      return;
    }
    setImporting(true);
    setNotice("");
    try {
      const result = await importAssetFields(activeId, file);
      setNotice(
        `导入完成：新增资产 ${result.assets_created} 个、字段 ${result.fields_created} 个，` +
          `更新 ${result.fields_updated} 个，敏感字段 ${result.sensitive_fields} 个，` +
          `跳过 ${result.skipped_rows} 行`,
      );
      if (fileRef.current) fileRef.current.value = "";
      await Promise.all([loadOverview(), loadFields()]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导入失败");
    } finally {
      setImporting(false);
    }
  }

  async function submitSync(full = false) {
    setSyncing(full ? "full" : "incremental");
    setNotice("");
    try {
      const result = await syncAssetSource(activeId, full);
      setNotice(
        `${full ? "全量同步" : "同步"}完成：新增资产 ${result.assets_created} 个、字段 ${result.fields_created} 个，` +
          `更新 ${result.fields_updated} 个，敏感字段 ${result.sensitive_fields} 个，` +
          `跳过未变表 ${result.tables_skipped} 个` +
          (result.assets_removed || result.fields_removed
            ? `，清理远端已删资产 ${result.assets_removed} 个、字段 ${result.fields_removed} 个`
            : ""),
      );
      await Promise.all([loadOverview(), loadFields()]);
      if (syncsOpen) await loadSyncs();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "同步失败");
      await loadOverview();
      if (syncsOpen) await loadSyncs();
    } finally {
      setSyncing("");
    }
  }

  async function toggleSyncs() {
    const next = !syncsOpen;
    setSyncsOpen(next);
    if (next) await loadSyncs();
  }

  async function acknowledgeAlert(sourceId: string) {
    setAlertBusy(sourceId);
    setNotice("");
    try {
      await acknowledgeSyncAlert(sourceId);
      await loadOverview();
      setNotice("已确认该告警");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "确认告警失败");
    } finally {
      setAlertBusy("");
    }
  }

  async function silenceAlert(sourceId: string, hours: number) {
    setAlertBusy(sourceId);
    setNotice("");
    try {
      await silenceSyncAlert(sourceId, hours);
      await loadOverview();
      setNotice(hours ? `已静默 ${hours} 小时` : "已取消静默");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "静默告警失败");
    } finally {
      setAlertBusy("");
    }
  }

  async function submitTest() {
    setTesting(true);
    setNotice("");
    try {
      await testAssetSource(activeId);
      setNotice("连接成功");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "连接失败");
    } finally {
      setTesting(false);
    }
  }

  async function changeLevel(field: AssetField, level: ClassificationLevel) {
    setSavingField(field.id);
    setNotice("");
    try {
      const updated = await reclassifyAssetField(field.id, level);
      setPageItems((current) =>
        current.map((item) => (item.id === field.id ? updated : item)),
      );
      const [nextStats, nextMap] = await Promise.all([getAssetStats(), getAssetMap()]);
      setStats(nextStats);
      setDataMap(nextMap);
      setNotice(
        `已确认 ${field.asset_name}.${field.name} 为「${LEVEL_LABEL[level]}」`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存分级失败");
    } finally {
      setSavingField("");
    }
  }

  const activeMap = dataMap?.sources.find((item) => item.id === activeId) ?? null;
  const mapQuery = mapFieldQuery.trim().toLowerCase();
  // 字段名筛选：按资产过滤热力方块；匹配范围是地图快照内的字段（可能被 2000 上限截断）
  const mapSources = (dataMap?.sources ?? [])
    .map((source) => ({
      source,
      assets: source.assets
        .map((asset) => ({
          asset,
          fields: mapQuery
            ? asset.fields.filter((field) => field.name.toLowerCase().includes(mapQuery))
            : asset.fields,
        }))
        .filter((row) => !mapQuery || row.fields.length > 0),
    }))
    .filter((row) => !mapQuery || row.assets.length > 0);

  return (
    <AppShell active="assets">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-2xl text-ink">数据资产</h1>
        </div>
        <p className="font-mono text-xs text-ink-muted">
          敏感 {stats?.by_level.sensitive ?? 0} · 待确认 {stats?.unknown_fields ?? 0}
        </p>
      </div>

      <section className="mt-6 grid grid-cols-2 gap-px border border-line rounded-card shadow-card overflow-hidden bg-line sm:grid-cols-4">
        {[
          { label: "数据源", value: stats?.sources ?? 0 },
          { label: "数据资产", value: stats?.assets ?? 0 },
          { label: "字段", value: stats?.fields ?? 0 },
          { label: "敏感字段", value: stats?.by_level.sensitive ?? 0 },
        ].map((item) => (
          <div key={item.label} className="bg-surface px-4 py-3">
            <p className="text-xs text-ink-muted">{item.label}</p>
            <p className="mt-1 font-mono text-xl text-ink">{item.value}</p>
          </div>
        ))}
      </section>

      {alerts.length > 0 ? (
        <section className="mt-6 border-l-2 border-danger bg-surface px-4 py-3">
          <p className="text-sm text-ink">
            同步失败告警：{alerts.filter((item) => !item.silenced).length} 个数据源连续失败
            {alerts.some((item) => item.silenced)
              ? `，另有 ${alerts.filter((item) => item.silenced).length} 条已静默`
              : ""}
            ，失败后按 2 倍间隔退避重试，请检查连接配置或 DSN 环境变量
          </p>
          <ul className="mt-2 space-y-1.5">
            {alerts.map((item) => (
              <li
                key={item.source_id}
                className={`flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-muted ${
                  item.silenced ? "opacity-60" : ""
                }`}
              >
                <span className={item.silenced ? "text-ink-muted" : "text-danger"}>
                  {item.name}
                </span>
                <span>{`连续失败 ${item.consecutive_failures} 次`}</span>
                {item.next_attempt_at ? (
                  <span>{`下次重试 ${formatRetry(item.next_attempt_at)}`}</span>
                ) : null}
                {item.acknowledged_by ? (
                  <span className="font-mono text-ok">
                    已确认 · {item.acknowledged_by}
                  </span>
                ) : null}
                {item.silenced && item.silenced_until ? (
                  <span>静默至 {formatRetry(item.silenced_until)}</span>
                ) : null}
                {item.last_error ? <span className="break-all">{item.last_error}</span> : null}
                {canWrite ? (
                  <span className="flex items-center gap-3">
                    {!item.acknowledged_by ? (
                      <button
                        type="button"
                        disabled={alertBusy === item.source_id}
                        onClick={() => void acknowledgeAlert(item.source_id)}
                        className="underline underline-offset-4 hover:text-ink disabled:cursor-not-allowed disabled:text-ink-muted/50"
                      >
                        确认
                      </button>
                    ) : null}
                    <button
                      type="button"
                      disabled={alertBusy === item.source_id}
                      onClick={() =>
                        void silenceAlert(item.source_id, item.silenced ? 0 : 24)
                      }
                      className="underline underline-offset-4 hover:text-ink disabled:cursor-not-allowed disabled:text-ink-muted/50"
                    >
                      {item.silenced ? "取消静默" : "静默 24 小时"}
                    </button>
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section className="mt-8">
        <div className="flex flex-wrap items-end justify-between gap-2 border-b border-line pb-2">
          <h2 className="text-sm text-ink">数据地图</h2>
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-xs text-ink-muted">
              颜色越靠红表示敏感字段占比越高；点资产可跳到字段台账
              {dataMap?.fields_truncated ? " · 字段过多，热力仅展示前 2000 个" : ""}
              {mapGranularity === "field" ? " · 字段明细最多 1 万条，按当前字段名筛选导出" : ""}
            </p>
            <input
              value={mapFieldQuery}
              onChange={(event) => setMapFieldQuery(event.target.value)}
              placeholder="按字段名筛选热力"
              aria-label="按字段名筛选数据地图"
              className="h-8 w-40 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
            />
            <label className="flex items-center gap-1 text-xs text-ink-muted">
              导出粒度
              <select
                value={mapGranularity}
                onChange={(event) =>
                  setMapGranularity(event.target.value === "field" ? "field" : "asset")
                }
                className="h-8 border border-line rounded-control bg-surface px-1 text-xs text-ink outline-none focus:border-ink"
              >
                <option value="asset">资产汇总</option>
                <option value="field">字段明细</option>
              </select>
            </label>
            <button
              type="button"
              onClick={() => void submitMapExport("csv")}
              className="text-xs text-ink underline underline-offset-4 hover:text-accent"
            >
              {mapExporting === "csv" ? "导出中…" : "导出 CSV"}
            </button>
            <button
              type="button"
              onClick={() => void submitMapExport("xlsx")}
              className="text-xs text-ink underline underline-offset-4 hover:text-accent"
            >
              {mapExporting === "xlsx" ? "导出中…" : "导出 Excel"}
            </button>
          </div>
        </div>
        <div className="mt-4 space-y-5">
          {mapSources.map(({ source, assets }) => (
            <div key={source.id} className="border border-line rounded-card shadow-card bg-surface px-4 py-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm text-ink">{source.name}</span>
                  <span className="font-mono text-xs text-ink-muted">
                    {KIND_LABEL[source.kind] ?? source.kind} · {source.field_count} 字段
                  </span>
                  {source.status === "error" ? (
                    <span className="font-mono text-xs text-danger">同步失败</span>
                  ) : null}
                  {(source.consecutive_failures ?? 0) > 0 ? (
                    <span className="font-mono text-xs text-danger">
                      连续失败 {source.consecutive_failures} 次
                    </span>
                  ) : null}
                  {(source.consecutive_failures ?? 0) > 0 &&
                  source.next_attempt_at ? (
                    <span className="font-mono text-xs text-ink-muted">
                      下次重试 {formatRetry(source.next_attempt_at)}
                    </span>
                  ) : null}
                </div>
                <button
                  type="button"
                  onClick={() => {
                    setActiveId(source.id);
                    setAssetFilter("");
                    setPageIndex(0);
                  }}
                  className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                >
                  查看台账
                </button>
              </div>
              <div className="mt-2">
                <LevelBar counts={source.by_level} />
              </div>
              <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {assets.map(({ asset, fields: matchedFields }) => {
                  const risky = asset.sensitive_ratio >= 0.3;
                  const warn = asset.sensitive_ratio > 0 && !risky;
                  return (
                    <button
                      key={asset.id}
                      type="button"
                      onClick={() => {
                        setActiveId(source.id);
                        setAssetFilter(asset.id);
                        setPageIndex(0);
                      }}
                      className={`border-l-2 bg-paper px-3 py-2 text-left transition-colors duration-150 hover:bg-surface ${
                        risky ? "border-danger" : warn ? "border-warn" : "border-line"
                      } ${assetFilter === asset.id ? "outline outline-1 outline-ink" : ""}`}
                    >
                      <p className="font-mono text-xs text-ink">{asset.name}</p>
                      <p className="mt-1 text-xs text-ink-muted">
                        {asset.field_count} 字段 · 敏感 {asset.by_level.sensitive ?? 0} ·
                        个人信息 {asset.by_level.personal ?? 0}
                      </p>
                      {mapQuery ? (
                        <p className="mt-0.5 text-xs text-accent">
                          匹配 {matchedFields.length} 个字段
                        </p>
                      ) : null}
                      {matchedFields.length > 0 ? (
                        <span className="mt-1.5 flex flex-wrap items-center gap-0.5">
                          {matchedFields.slice(0, 80).map((item) => (
                            <span
                              key={item.id}
                              title={`${item.name} · ${LEVEL_LABEL[item.level] ?? item.level}`}
                              className={`h-2 w-2 ${LEVEL_BG[item.level] ?? "bg-line"}`}
                            />
                          ))}
                          {matchedFields.length > 80 ? (
                            <span className="text-xs text-ink-muted">
                              +{matchedFields.length - 80}
                            </span>
                          ) : null}
                        </span>
                      ) : null}
                    </button>
                  );
                })}
                {assets.length === 0 ? (
                  <p className="text-xs text-ink-muted">
                    尚无资产，导入 CSV 或同步连接器后展示。
                  </p>
                ) : null}
              </div>
              {source.status === "error" && source.last_error ? (
                <p className="mt-2 border-l-2 border-danger pl-2 text-xs text-danger">
                  {source.last_error}
                </p>
              ) : null}
            </div>
          ))}
          {(dataMap?.sources ?? []).length === 0 ? (
            <p className="text-xs text-ink-muted">尚无数据源，先创建一个再导入或同步。</p>
          ) : null}
          {mapQuery && mapSources.length === 0 ? (
            <p className="text-xs text-ink-muted">
              没有字段名匹配「{mapFieldQuery.trim()}」的资产；热力只覆盖快照内的前 2000 个字段。
            </p>
          ) : null}
        </div>
      </section>

      {canWrite ? (
        <form
          onSubmit={submitSource}
          className="mt-8 flex flex-wrap items-end gap-3 border border-line rounded-card shadow-card bg-surface px-5 py-4"
        >
          <label className="flex min-w-[180px] flex-1 flex-col gap-1 text-xs text-ink-muted">
            新建数据源
            <input
              value={name}
              onChange={(event) => setName(event.target.value)}
              maxLength={120}
              placeholder="例如：CRM 生产库"
              className="h-9 border border-line rounded-control bg-paper px-2 text-sm text-ink outline-none focus:border-ink"
            />
          </label>
          <label className="flex min-w-[130px] flex-col gap-1 text-xs text-ink-muted">
            类型
            <select
              value={kind}
              onChange={(event) =>
                setKind(event.target.value as "csv" | "postgresql" | "mysql" | "sqlite")
              }
              className="h-9 border border-line rounded-control bg-paper px-2 text-xs text-ink outline-none focus:border-ink"
            >
              <option value="csv">CSV 导入</option>
              <option value="postgresql">PostgreSQL</option>
              <option value="mysql">MySQL</option>
              <option value="sqlite">SQLite</option>
            </select>
          </label>
          {kind !== "csv" ? (
            <>
              <label className="flex min-w-[200px] flex-1 flex-col gap-1 text-xs text-ink-muted">
                DSN 环境变量名
                <input
                  value={dsnEnv}
                  onChange={(event) => setDsnEnv(event.target.value)}
                  maxLength={120}
                  placeholder="例如：IDCA_CONN_CRM_DSN"
                  className="h-9 border border-line rounded-control bg-paper px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex min-w-[120px] flex-col gap-1 text-xs text-ink-muted">
                Schema / 数据库（可选）
                <input
                  value={schemaName}
                  onChange={(event) => setSchemaName(event.target.value)}
                  maxLength={64}
                  placeholder={kind === "mysql" ? "默认取 DSN 中的库" : "public"}
                  className="h-9 border border-line rounded-control bg-paper px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex min-w-[130px] flex-col gap-1 text-xs text-ink-muted">
                自动同步（分钟）
                <input
                  type="number"
                  min={0}
                  max={1440}
                  value={syncInterval}
                  onChange={(event) => setSyncInterval(event.target.value)}
                  className="h-9 border border-line rounded-control bg-paper px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
            </>
          ) : null}
          <label className="flex min-w-[180px] flex-1 flex-col gap-1 text-xs text-ink-muted">
            说明（可选）
            <input
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              maxLength={255}
              placeholder="负责人、系统用途等"
              className="h-9 border border-line rounded-control bg-paper px-2 text-sm text-ink outline-none focus:border-ink"
            />
          </label>
          <button
            type="submit"
            disabled={creating}
            className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
          >
            {creating ? "创建中…" : "创建"}
          </button>
          <p className="w-full text-xs leading-5 text-ink-muted">
            凭据不落库：数据库连接器只保存 DSN 所在的环境变量名，DSN 由部署侧注入；同步时按新样例重新识别，人工确认结果不覆盖。
          </p>
        </form>
      ) : null}

      {error ? (
        <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
          {error}
        </p>
      ) : null}
      {notice ? (
        <p role="status" className="mt-4 border-l-2 border-ok pl-3 text-xs text-ok">
          {notice}
        </p>
      ) : null}

      <section className="mt-8">
        <div className="flex flex-wrap items-center gap-2 border-b border-line pb-3">
          <span className="mr-2 text-xs text-ink-muted">数据源</span>
          {sources.length === 0 && !loading ? (
            <span className="text-xs text-ink-muted">尚无数据源，先创建一个再导入 CSV。</span>
          ) : null}
          {sources.map((source) => (
            <button
              key={source.id}
              type="button"
              onClick={() => setActiveId(source.id)}
              className={`rounded-control border px-3 py-1.5 text-xs transition-colors duration-150 ${
                source.id === activeId
                  ? "border-ink bg-ink text-paper"
                  : "border-line text-ink-muted hover:border-ink hover:text-ink"
              }`}
            >
              {source.name}
              <span className="ml-2 font-mono text-xs opacity-70">
                {source.field_count}
              </span>
              {source.status === "error" ? (
                <span className="ml-1 font-mono text-xs text-danger">!</span>
              ) : null}
            </button>
          ))}
        </div>

        {activeId ? (
          <div className="mt-5 flex flex-wrap items-end gap-3">
            {canWrite && activeSource?.kind === "csv" ? (
              <>
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  字段元数据 CSV
                  <input
                    ref={fileRef}
                    type="file"
                    accept=".csv,text/csv"
                    className="h-9 max-w-[320px] border border-line rounded-control bg-surface px-2 text-xs text-ink file:mr-3 file:h-7 file:border-0 file:bg-paper file:text-xs file:text-ink"
                  />
                </label>
                <button
                  type="button"
                  onClick={() => void submitImport()}
                  disabled={importing}
                  className="h-9 border border-line rounded-control bg-surface px-4 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
                >
                  {importing ? "导入中…" : "导入"}
                </button>
              </>
            ) : null}
            {canWrite && activeSource && DATABASE_KINDS.has(activeSource.kind) ? (
              <>
                <button
                  type="button"
                  onClick={() => void submitTest()}
                  disabled={testing}
                  className="h-9 border border-line rounded-control bg-surface px-4 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
                >
                  {testing ? "测试中…" : "测试连接"}
                </button>
                <button
                  type="button"
                  onClick={() => void submitSync()}
                  disabled={syncing !== ""}
                  className="h-9 border border-ink rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
                >
                  {syncing === "incremental" ? "同步中…" : "同步元数据"}
                </button>
                <button
                  type="button"
                  onClick={() => void submitSync(true)}
                  disabled={syncing !== ""}
                  title="忽略表结构指纹，重新采样全部表并按当前矩阵识别"
                  className="h-9 border border-line rounded-control bg-surface px-4 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
                >
                  {syncing === "full" ? "全量同步中…" : "全量同步"}
                </button>
                <button
                  type="button"
                  onClick={() => void toggleSyncs()}
                  aria-expanded={syncsOpen}
                  className="h-9 border border-line rounded-control bg-surface px-4 text-xs text-ink transition-colors duration-150 hover:border-ink"
                >
                  {syncsOpen ? "收起同步记录" : "同步记录"}
                </button>
                <span className="text-xs text-ink-muted">
                  {activeSource.last_synced_at
                    ? `最近同步 ${new Date(activeSource.last_synced_at).toLocaleString("zh-CN", { hour12: false })}`
                    : "尚未同步"}
                  {Number(activeSource.config.sync_interval_minutes ?? 0) > 0
                    ? ` · 自动同步每 ${Number(activeSource.config.sync_interval_minutes)} 分钟`
                    : " · 自动同步关闭"}
                </span>
              </>
            ) : null}
            <button
              type="button"
              onClick={() => void submitExport("csv")}
              disabled={exporting !== ""}
              className="ml-auto h-9 border border-line rounded-control bg-surface px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
            >
              {exporting === "csv" ? "导出中…" : "导出 CSV"}
            </button>
            <button
              type="button"
              onClick={() => void submitExport("xlsx")}
              disabled={exporting !== ""}
              className="h-9 border border-line rounded-control bg-surface px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
            >
              {exporting === "xlsx" ? "导出中…" : "导出 Excel"}
            </button>
            <label className="flex flex-col gap-1 text-xs text-ink-muted">
              分级筛选
              <select
                value={levelFilter}
                onChange={(event) => {
                  setLevelFilter(event.target.value as "" | ClassificationLevel);
                  setPageIndex(0);
                }}
                className="h-9 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
              >
                <option value="">全部</option>
                {LEVELS.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
          </div>
        ) : null}

        {syncsOpen && activeSource && DATABASE_KINDS.has(activeSource.kind) ? (
          <div className="mt-3 border border-line rounded-control bg-surface px-3 py-2">
            <p className="text-xs text-ink-muted">
              最近 5 次同步（成功与失败都留痕）
            </p>
            {syncs.length === 0 ? (
              <p className="mt-1 text-xs text-ink-muted">暂无同步记录。</p>
            ) : (
              <ul className="mt-1 divide-y divide-line">
                {syncs.map((item) => (
                  <li
                    key={item.id}
                    className="flex flex-wrap items-baseline gap-x-3 gap-y-1 py-1 text-xs"
                  >
                    <span className={item.ok ? "text-ok" : "text-danger"}>
                      {item.ok ? "成功" : "失败"}
                    </span>
                    <span className="font-mono text-ink-muted">
                      {new Date(item.started_at).toLocaleString("zh-CN", {
                        hour12: false,
                      })}
                    </span>
                    <span className="text-ink-muted">
                      {SYNC_TRIGGER_LABEL[item.trigger] ?? item.trigger}
                      {item.full ? " · 全量" : ""} · {item.duration_ms} ms
                    </span>
                    <span className={item.ok ? "text-ink-muted" : "text-danger"}>
                      {item.ok
                        ? `新增字段 ${item.counts.fields_created ?? 0} · 更新 ${item.counts.fields_updated ?? 0} · 跳过表 ${item.counts.tables_skipped ?? 0}`
                        : item.error}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : null}

        {assetFilter ? (
          <p className="mt-3 text-xs text-ink-muted">
            已按资产筛选：{activeMap?.assets.find((item) => item.id === assetFilter)?.name}
            <button
              type="button"
              onClick={() => {
                setAssetFilter("");
                setPageIndex(0);
              }}
              className="ml-2 underline underline-offset-4 hover:text-ink"
            >
              清除
            </button>
          </p>
        ) : null}

        {selectedIds.length > 0 ? (
          <div className="mt-3 flex flex-wrap items-center gap-3 border border-line rounded-control bg-surface px-3 py-2 text-xs">
            <span className="text-ink-muted">已选 {selectedIds.length} 个字段</span>
            <select
              value={batchLevel}
              onChange={(event) =>
                setBatchLevel(event.target.value as ClassificationLevel)
              }
              className="h-8 border border-line rounded-control bg-paper px-2 text-xs text-ink outline-none focus:border-ink"
            >
              {LEVELS.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => void submitBatch()}
              disabled={batchBusy}
              className="h-8 border border-ink rounded-control bg-ink px-3 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
            >
              {batchBusy ? "确认中…" : "批量确认"}
            </button>
            <button
              type="button"
              onClick={() => setSelectedIds([])}
              className="text-ink-muted underline underline-offset-4 hover:text-ink"
            >
              取消选择
            </button>
          </div>
        ) : null}

        <p className="mt-3 text-xs leading-5 text-ink-muted">
          CSV 列：asset, field 必填，type / comment / sample 可选；sample 多个值用 | 分隔。
          识别按样例值优先、字段名与注释其次，未命中落到「待确认」。
        </p>

        <div className="mt-4 overflow-x-auto border border-line rounded-card shadow-card overflow-hidden bg-surface">
          <table className="w-full min-w-[920px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-line text-ink-muted">
                <th className="w-8 px-4 py-2.5 font-normal">
                  <input
                    type="checkbox"
                    aria-label="全选字段"
                    checked={allSelected}
                    onChange={toggleAll}
                    className="h-3.5 w-3.5 accent-ink"
                  />
                </th>
                <th className="px-4 py-2.5 font-normal">资产</th>
                <th className="px-4 py-2.5 font-normal">字段</th>
                <th className="px-4 py-2.5 font-normal">备注 / 样例</th>
                <th className="px-4 py-2.5 font-normal">分级</th>
                <th className="px-4 py-2.5 font-normal">来源</th>
                <th className="px-4 py-2.5 font-normal">人工确认</th>
              </tr>
            </thead>
            <tbody>
              {fields.map((field) => (
                <tr key={field.id} className="border-b border-line last:border-0">
                  <td className="px-4 py-3">
                    <input
                      type="checkbox"
                      aria-label={`选择 ${field.asset_name}.${field.name}`}
                      checked={selectedIds.includes(field.id)}
                      onChange={() => toggleField(field.id)}
                      className="h-3.5 w-3.5 accent-ink"
                    />
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-ink-muted">
                    {field.asset_name}
                  </td>
                  <td className="px-4 py-3">
                    <p className="font-mono text-xs text-ink">{field.name}</p>
                    <p className="mt-0.5 text-xs text-ink-muted">
                      {field.data_type || "—"}
                    </p>
                  </td>
                  <td className="max-w-[280px] px-4 py-3 text-ink-muted">
                    <p className="truncate" title={field.comment}>
                      {field.comment || "—"}
                    </p>
                    <p className="mt-0.5 truncate font-mono text-xs" title={field.sample}>
                      {field.sample || "—"}
                    </p>
                  </td>
                  <td className="px-4 py-3">
                    <span
                      className={`font-mono text-xs ${
                        LEVEL_TONE[field.classification.level] ?? "text-ink"
                      }`}
                    >
                      {field.classification.level_label}
                    </span>
                    <p className="mt-0.5 text-xs text-ink-muted">
                      {field.classification.category}
                      {field.classification.rule_id
                        ? ` · ${field.classification.rule_id}`
                        : ""}
                    </p>
                  </td>
                  <td className="px-4 py-3 text-xs text-ink-muted">
                    {field.classification.source === "manual" ? "人工确认" : "自动识别"}
                    {field.classification.status === "confirmed"
                      ? ` · ${field.classification.reviewed_by || "已确认"}`
                      : ""}
                  </td>
                  <td className="px-4 py-3">
                    {canWrite ? (
                      <select
                        value={field.classification.level}
                        disabled={savingField === field.id}
                        onChange={(event) =>
                          void changeLevel(
                            field,
                            event.target.value as ClassificationLevel,
                          )
                        }
                        className="h-8 border border-line rounded-control bg-paper px-2 text-xs text-ink outline-none focus:border-ink disabled:opacity-40"
                      >
                        {LEVELS.map((item) => (
                          <option key={item.value} value={item.value}>
                            {item.label}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <span className="text-xs text-ink-muted">只读</span>
                    )}
                  </td>
                </tr>
              ))}
              {fields.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-10 text-center text-xs text-ink-muted">
                    {fieldsLoading
                      ? "字段读取中…"
                      : activeId
                        ? "当前筛选下没有字段；导入 CSV 或同步连接器后会自动识别分级。"
                        : "选择或创建一个数据源后查看字段。"}
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 font-mono text-xs text-ink-muted">
          <span className="flex flex-wrap items-center gap-2">
            共 {pageTotal} 条 · 第 {pageIndex + 1}/{pageCount} 页
            <label className="flex items-center gap-1 font-sans text-xs">
              每页
              <select
                value={pageSize}
                onChange={(event) => {
                  setPageSize(Number(event.target.value));
                  setPageIndex(0);
                }}
                className="h-8 border border-line rounded-control bg-surface px-1 text-xs text-ink outline-none focus:border-ink"
              >
                {PAGE_SIZES.map((size) => (
                  <option key={size} value={size}>
                    {size}
                  </option>
                ))}
              </select>
              条
            </label>
            {fieldsLoading ? " · 读取中…" : ""}
          </span>
          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-1 font-sans text-xs">
              跳至
              <input
                value={pageJumpDraft}
                onChange={(event) => setPageJumpDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") jumpToPage();
                }}
                inputMode="numeric"
                placeholder={String(pageIndex + 1)}
                aria-label="跳转页码"
                className="h-8 w-12 border border-line rounded-control bg-surface px-1 text-center font-mono text-xs text-ink outline-none focus:border-ink"
              />
              <button
                type="button"
                onClick={jumpToPage}
                className="text-ink underline underline-offset-4"
              >
                跳转
              </button>
            </label>
            <button
              type="button"
              disabled={pageIndex === 0 || fieldsLoading}
              onClick={() => setPageIndex((index) => Math.max(0, index - 1))}
              className="h-8 border border-line rounded-control bg-surface px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
            >
              上一页
            </button>
            <button
              type="button"
              disabled={pageIndex + 1 >= pageCount || fieldsLoading}
              onClick={() => setPageIndex((index) => index + 1)}
              className="h-8 border border-line rounded-control bg-surface px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
            >
              下一页
            </button>
          </div>
        </div>
      </section>
    </AppShell>
  );
}
