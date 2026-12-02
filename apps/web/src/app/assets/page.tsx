"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  createAssetSource,
  getAssetSource,
  getAssetStats,
  getUser,
  importAssetFields,
  listAssetSources,
  reclassifyAssetField,
} from "@/lib/api";
import type {
  AssetField,
  AssetStats,
  ClassificationLevel,
  DataSourceDetail,
  DataSourceItem,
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

const WRITE_ROLES = ["platform_admin", "tenant_admin", "steward"];

export default function AssetsPage() {
  const [stats, setStats] = useState<AssetStats | null>(null);
  const [sources, setSources] = useState<DataSourceItem[]>([]);
  const [activeId, setActiveId] = useState("");
  const [detail, setDetail] = useState<DataSourceDetail | null>(null);
  const [levelFilter, setLevelFilter] = useState<"" | ClassificationLevel>("");
  const [canWrite, setCanWrite] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [creating, setCreating] = useState(false);
  const [importing, setImporting] = useState(false);
  const [savingField, setSavingField] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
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
      const [nextStats, nextSources] = await Promise.all([
        getAssetStats(),
        listAssetSources(),
      ]);
      setStats(nextStats);
      setSources(nextSources);
      setActiveId((current) => current || nextSources[0]?.id || "");
      setError("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "读取数据资产失败");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadDetail = useCallback(async (sourceId: string) => {
    if (!sourceId) {
      setDetail(null);
      return;
    }
    try {
      setDetail(await getAssetSource(sourceId));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "读取数据源详情失败");
    }
  }, []);

  useEffect(() => {
    void loadOverview();
  }, [loadOverview]);

  useEffect(() => {
    void loadDetail(activeId);
  }, [activeId, loadDetail]);

  const fields = useMemo(() => {
    const all = (detail?.assets ?? []).flatMap((asset) => asset.fields);
    if (!levelFilter) return all;
    return all.filter((item) => item.classification.level === levelFilter);
  }, [detail, levelFilter]);

  async function submitSource(event: React.FormEvent) {
    event.preventDefault();
    if (!name.trim()) {
      setError("数据源名称不能为空");
      return;
    }
    setCreating(true);
    setNotice("");
    try {
      const source = await createAssetSource({
        name: name.trim(),
        description: description.trim(),
        kind: "csv",
      });
      setName("");
      setDescription("");
      setNotice(`已创建数据源「${source.name}」，可导入字段元数据`);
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
      await Promise.all([loadOverview(), loadDetail(activeId)]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导入失败");
    } finally {
      setImporting(false);
    }
  }

  async function changeLevel(field: AssetField, level: ClassificationLevel) {
    setSavingField(field.id);
    setNotice("");
    try {
      const updated = await reclassifyAssetField(field.id, level);
      setDetail((current) => {
        if (!current) return current;
        return {
          ...current,
          assets: current.assets.map((asset) => ({
            ...asset,
            fields: asset.fields.map((item) => (item.id === field.id ? updated : item)),
          })),
        };
      });
      setStats(await getAssetStats());
      setNotice(
        `已确认 ${field.asset_name}.${field.name} 为「${LEVEL_LABEL[level]}」`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存分级失败");
    } finally {
      setSavingField("");
    }
  }

  return (
    <AppShell active="assets">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-2xl text-ink">数据资产</h1>
          <p className="mt-1 text-xs text-ink-muted">
            字段级敏感识别与分级台账；识别矩阵版本 {stats?.matrix_version || "—"}，低置信度与未命中项交人工确认。
          </p>
        </div>
        <p className="font-mono text-xs text-ink-muted">
          敏感 {stats?.by_level.sensitive ?? 0} · 待确认 {stats?.unknown_fields ?? 0}
        </p>
      </div>

      <section className="mt-6 grid grid-cols-2 gap-px border border-line bg-line sm:grid-cols-4">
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

      {canWrite ? (
        <form
          onSubmit={submitSource}
          className="mt-6 flex flex-wrap items-end gap-3 border border-line bg-surface px-5 py-4"
        >
          <label className="flex min-w-[200px] flex-1 flex-col gap-1 text-xs text-ink-muted">
            新建数据源
            <input
              value={name}
              onChange={(event) => setName(event.target.value)}
              maxLength={120}
              placeholder="例如：CRM 生产库"
              className="h-9 border border-line bg-paper px-2 text-sm text-ink outline-none focus:border-ink"
            />
          </label>
          <label className="flex min-w-[220px] flex-1 flex-col gap-1 text-xs text-ink-muted">
            说明（可选）
            <input
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              maxLength={255}
              placeholder="负责人、系统用途等"
              className="h-9 border border-line bg-paper px-2 text-sm text-ink outline-none focus:border-ink"
            />
          </label>
          <button
            type="submit"
            disabled={creating}
            className="h-9 border border-ink bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
          >
            {creating ? "创建中…" : "创建"}
          </button>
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
              className={`border px-3 py-1.5 text-xs transition-colors duration-150 ${
                source.id === activeId
                  ? "border-ink bg-ink text-paper"
                  : "border-line text-ink-muted hover:border-ink hover:text-ink"
              }`}
            >
              {source.name}
              <span className="ml-2 font-mono text-[11px] opacity-70">
                {source.field_count}
              </span>
            </button>
          ))}
        </div>

        {activeId ? (
          <div className="mt-5 flex flex-wrap items-end gap-3">
            {canWrite ? (
              <>
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  字段元数据 CSV
                  <input
                    ref={fileRef}
                    type="file"
                    accept=".csv,text/csv"
                    className="h-9 max-w-[320px] border border-line bg-surface px-2 text-xs text-ink file:mr-3 file:h-7 file:border-0 file:bg-paper file:text-xs file:text-ink"
                  />
                </label>
                <button
                  type="button"
                  onClick={() => void submitImport()}
                  disabled={importing}
                  className="h-9 border border-line bg-surface px-4 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
                >
                  {importing ? "导入中…" : "导入"}
                </button>
              </>
            ) : null}
            <label className="ml-auto flex flex-col gap-1 text-xs text-ink-muted">
              分级筛选
              <select
                value={levelFilter}
                onChange={(event) =>
                  setLevelFilter(event.target.value as "" | ClassificationLevel)
                }
                className="h-9 border border-line bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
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

        <p className="mt-3 text-[11px] leading-5 text-ink-muted">
          CSV 列：asset, field 必填，type / comment / sample 可选；sample 多个值用 | 分隔。
          识别按样例值优先、字段名与注释其次，未命中落到「待确认」。
        </p>

        <div className="mt-4 overflow-x-auto border border-line bg-surface">
          <table className="w-full min-w-[880px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-line text-ink-muted">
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
                  <td className="px-4 py-3 font-mono text-[11px] text-ink-muted">
                    {field.asset_name}
                  </td>
                  <td className="px-4 py-3">
                    <p className="font-mono text-xs text-ink">{field.name}</p>
                    <p className="mt-0.5 text-[11px] text-ink-muted">
                      {field.data_type || "—"}
                    </p>
                  </td>
                  <td className="max-w-[280px] px-4 py-3 text-ink-muted">
                    <p className="truncate" title={field.comment}>
                      {field.comment || "—"}
                    </p>
                    <p className="mt-0.5 truncate font-mono text-[11px]" title={field.sample}>
                      {field.sample || "—"}
                    </p>
                  </td>
                  <td className="px-4 py-3">
                    <span
                      className={`font-mono text-[11px] ${
                        LEVEL_TONE[field.classification.level] ?? "text-ink"
                      }`}
                    >
                      {field.classification.level_label}
                    </span>
                    <p className="mt-0.5 text-[11px] text-ink-muted">
                      {field.classification.category}
                      {field.classification.rule_id
                        ? ` · ${field.classification.rule_id}`
                        : ""}
                    </p>
                  </td>
                  <td className="px-4 py-3 text-[11px] text-ink-muted">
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
                        className="h-8 border border-line bg-paper px-2 text-xs text-ink outline-none focus:border-ink disabled:opacity-40"
                      >
                        {LEVELS.map((item) => (
                          <option key={item.value} value={item.value}>
                            {item.label}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <span className="text-[11px] text-ink-muted">只读</span>
                    )}
                  </td>
                </tr>
              ))}
              {fields.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-10 text-center text-xs text-ink-muted">
                    {activeId
                      ? "当前筛选下没有字段；导入 CSV 后会自动识别分级。"
                      : "选择或创建一个数据源后查看字段。"}
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </section>
    </AppShell>
  );
}
