"use client";

import { useEffect, useId, useRef, useState } from "react";

import {
  ApiError,
  createReportSnapshot,
  downloadReportSnapshot,
  listReportSnapshots,
} from "@/lib/api";
import type { ReportFormat, ReportSnapshot } from "@/lib/types";

/** 一次加载的版本数；与 GET /report-snapshots 契约的默认分页一致。 */
const SNAPSHOT_PAGE_SIZE = 20;

const REPORT_TEMPLATE_LABELS: Record<string, string> = {
  standard: "标准报告",
  executive: "管理层摘要",
  audit: "监管举证",
};

const REPORT_FORMAT_LABELS: Record<string, string> = {
  md: "Markdown",
  docx: "Word",
  pdf: "PDF",
};

const REPORT_FORMAT_OPTIONS: { value: ReportFormat; label: string }[] = [
  { value: "pdf", label: "PDF（.pdf）" },
  { value: "docx", label: "Word（.docx）" },
  { value: "md", label: "Markdown（.md）" },
];

function formatSnapshotTime(value: string): string {
  // 兼容旧响应中不带时区的 UTC 时间串（SQLite naive UTC），避免按本地时间误读。
  const normalized =
    /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value.trim()) ? value.trim() : `${value.trim()}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

/** 文件大小按 B / KB / MB / GB 取合适单位；非法值不猜测。 */
function formatSnapshotSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "—";
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const units = ["KB", "MB", "GB"];
  let size = bytes / 1024;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  const digits = size >= 100 ? 0 : size >= 10 ? 1 : 2;
  return `${size.toFixed(digits)} ${units[unit]}`;
}

function apiErrorMessage(err: unknown, fallback: string): string {
  return err instanceof ApiError && err.message ? err.message : fallback;
}

/** 冻结失败文案：403 明确说明缺少 review:write 权限，其余保留服务端可读原因。 */
function freezeErrorMessage(err: unknown): string {
  if (!(err instanceof ApiError)) return "冻结报告失败，请检查网络后重试";
  if (err.status === 403) {
    return `无权冻结报告版本（需要 review:write 权限）：${err.message || "请求被拒绝"}`;
  }
  return `冻结失败：${err.message || "请稍后重试"}`;
}

function sortByVersionDesc(items: ReportSnapshot[]): ReportSnapshot[] {
  return [...items].sort((left, right) => right.version - left.version);
}

type ReportSnapshotPanelProps = {
  reviewId: string;
  /** 页面顶部当前选择的报告模板；冻结时原样提交，不在面板内另行切换模板。 */
  template: string;
  /** 仅审查 completed 时为 true；旧版本下载不受此限制。 */
  canFreeze: boolean;
};

/**
 * “报告版本”面板：冻结当前报告为不可变版本并列出历史版本。
 * 版本列表、冻结与下载的加载/错误状态全部收敛在本组件内，不触碰页面级 error/busy，
 * 因此任何失败都不会影响复核、整改与侧栏。父组件以 reviewId 作为 key 挂载本组件。
 */
export default function ReportSnapshotPanel({
  reviewId,
  template,
  canFreeze,
}: ReportSnapshotPanelProps) {
  const headingId = useId();
  const descriptionId = useId();
  const formatId = useId();
  const hintId = useId();

  const [snapshots, setSnapshots] = useState<ReportSnapshot[]>([]);
  const [total, setTotal] = useState(0);
  const [listLoaded, setListLoaded] = useState(false);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [reloadToken, setReloadToken] = useState(0);
  const listSeqRef = useRef(0);

  const [format, setFormat] = useState<ReportFormat>("pdf");
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState("");
  const [createNotice, setCreateNotice] = useState("");
  const createSeqRef = useRef(0);
  // 同步闸门：同一 tick 内的重复点击也不能发出第二个冻结请求
  const creatingRef = useRef(false);

  const [downloadingIds, setDownloadingIds] = useState<string[]>([]);
  const [downloadError, setDownloadError] = useState("");
  const [downloadNotice, setDownloadNotice] = useState("");
  // 同步记录在途下载，避免同一行在 React 重渲染前被连点两次
  const downloadingRef = useRef<Set<string>>(new Set());

  /**
   * 读取版本列表。created 仅用于“冻结成功但刷新列表失败”的降级：
   * 把接口返回的新版本并入当前列表并提示刷新失败，避免用户误以为冻结没有成功。
   */
  async function refreshSnapshots(created?: ReportSnapshot) {
    const seq = listSeqRef.current + 1;
    listSeqRef.current = seq;
    setListLoading(true);
    setListError("");
    try {
      const data = await listReportSnapshots(reviewId, SNAPSHOT_PAGE_SIZE, 0);
      if (listSeqRef.current !== seq) return;
      setSnapshots(sortByVersionDesc(data.items));
      setTotal(Number.isFinite(data.total) ? Math.max(0, data.total) : 0);
      setListLoaded(true);
    } catch (err) {
      if (listSeqRef.current !== seq) return;
      const message = apiErrorMessage(err, "读取报告版本失败，请稍后重试");
      if (created) {
        setSnapshots((current) =>
          sortByVersionDesc([created, ...current.filter((item) => item.id !== created.id)]),
        );
        setListLoaded(true);
        setListError(`新版本已冻结，但刷新报告版本列表失败：${message}`);
      } else {
        setListError(`读取报告版本失败：${message}`);
      }
    } finally {
      if (listSeqRef.current === seq) setListLoading(false);
    }
  }

  useEffect(() => {
    void refreshSnapshots();
    return () => {
      // 卸载或重试时作废尚未返回的列表请求
      listSeqRef.current += 1;
    };
    // 组件随 reviewId 重新挂载；reloadToken 用于列表失败后的手动重试
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reviewId, reloadToken]);

  useEffect(
    () => () => {
      // 卸载后忽略在途的冻结响应
      createSeqRef.current += 1;
    },
    [],
  );

  async function freezeReport() {
    if (creatingRef.current || !canFreeze) return;
    creatingRef.current = true;
    const seq = createSeqRef.current + 1;
    createSeqRef.current = seq;
    // 以点击时的页面当前模板与所选格式为准
    const requestFormat = format;
    const requestTemplate = template;
    setCreating(true);
    setCreateError("");
    setCreateNotice("");
    setDownloadError("");
    setDownloadNotice("");
    try {
      const created = await createReportSnapshot(reviewId, requestFormat, requestTemplate);
      if (createSeqRef.current !== seq) return;
      setCreateNotice(`已冻结为报告版本 v${created.version}`);
      void refreshSnapshots(created);
    } catch (err) {
      if (createSeqRef.current !== seq) return;
      setCreateError(freezeErrorMessage(err));
    } finally {
      creatingRef.current = false;
      if (createSeqRef.current === seq) setCreating(false);
    }
  }

  async function downloadSnapshot(snapshot: ReportSnapshot) {
    if (downloadingRef.current.has(snapshot.id)) return;
    downloadingRef.current.add(snapshot.id);
    setDownloadingIds((current) => [...current, snapshot.id]);
    setDownloadError("");
    setDownloadNotice("");
    try {
      const filename = await downloadReportSnapshot(reviewId, snapshot.id, snapshot.filename);
      setDownloadNotice(`已开始下载 v${snapshot.version}${filename ? `：${filename}` : ""}`);
    } catch (err) {
      const message = apiErrorMessage(err, "请检查网络后重试");
      setDownloadError(`下载 v${snapshot.version} 失败：${message}`);
    } finally {
      downloadingRef.current.delete(snapshot.id);
      setDownloadingIds((current) => current.filter((id) => id !== snapshot.id));
    }
  }

  const versionCount = Math.max(total, snapshots.length);
  const templateName = REPORT_TEMPLATE_LABELS[template] ?? (template || "—");
  const hasNotice =
    Boolean(createNotice) || Boolean(createError) || Boolean(downloadNotice) || Boolean(downloadError);

  return (
    <section
      aria-labelledby={headingId}
      aria-describedby={descriptionId}
      className="mt-10 min-w-0 border border-line rounded-card bg-surface"
    >
      <div className="border-b border-line px-4 py-4 sm:px-5">
        <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
          <div className="min-w-0 flex-1 basis-[280px]">
            <h2 id={headingId} className="text-sm text-ink">
              报告版本
            </h2>
            <p
              id={descriptionId}
              className="mt-1 max-w-[78ch] text-xs leading-6 text-ink-muted"
            >
              冻结会保存当前模板与内容的完整文件字节；后续决策、模板、法规或整改变化不会改写已冻结版本。实时导出按钮仍是当前状态报告。
            </p>
          </div>
          <div className="flex flex-wrap items-end gap-2">
            <label
              htmlFor={formatId}
              className="flex flex-col gap-1 text-[11px] leading-4 text-ink-muted"
            >
              冻结格式
              <select
                id={formatId}
                value={format}
                onChange={(event) => setFormat(event.target.value as ReportFormat)}
                disabled={creating}
                aria-describedby={hintId}
                className="h-9 min-w-[132px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink disabled:opacity-40"
              >
                {REPORT_FORMAT_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              onClick={() => void freezeReport()}
              disabled={!canFreeze || creating}
              aria-busy={creating}
              title={
                canFreeze
                  ? "使用当前模板与所选格式，把当前状态报告冻结为历史版本"
                  : "审查完成后才能冻结报告版本；已有版本仍可下载"
              }
              className="h-9 border border-ink rounded-control bg-surface px-3 text-xs text-ink transition-colors hover:bg-accent-weak disabled:border-line disabled:opacity-40"
            >
              {creating ? "冻结中…" : "冻结当前报告"}
            </button>
          </div>
        </div>
        <p id={hintId} className="mt-2 wrap-anywhere text-[11px] leading-5 text-ink-muted">
          将使用页面当前模板：{templateName}（如需更换模板，请先在页面顶部“报告模板”中切换）。
          {canFreeze ? "" : "审查完成后才能冻结新版本；已有版本仍可下载。"}
        </p>
      </div>

      <div className="px-4 py-3 sm:px-5">
        {hasNotice ? (
          <div className="mb-3 space-y-1.5">
            {createNotice ? (
              <p role="status" className="wrap-anywhere border-l-2 border-ok pl-3 text-xs leading-6 text-ok">
                {createNotice}
              </p>
            ) : null}
            {createError ? (
              <p
                role="alert"
                className="wrap-anywhere border-l-2 border-danger pl-3 text-xs leading-6 text-danger"
              >
                {createError}
              </p>
            ) : null}
            {downloadNotice ? (
              <p
                role="status"
                className="wrap-anywhere border-l-2 border-line pl-3 text-xs leading-6 text-ink-muted"
              >
                {downloadNotice}
              </p>
            ) : null}
            {downloadError ? (
              <p
                role="alert"
                className="wrap-anywhere border-l-2 border-danger pl-3 text-xs leading-6 text-danger"
              >
                {downloadError}
              </p>
            ) : null}
          </div>
        ) : null}

        {listError ? (
          <div
            role="alert"
            className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 border-l-2 border-danger pl-3 text-xs leading-6 text-danger"
          >
            <span className="min-w-0 wrap-anywhere">{listError}</span>
            <button
              type="button"
              onClick={() => setReloadToken((value) => value + 1)}
              disabled={listLoading}
              className="shrink-0 text-xs text-ink underline underline-offset-4 hover:text-ink-muted disabled:opacity-40"
            >
              {listLoading ? "重试中…" : "重试加载版本列表"}
            </button>
          </div>
        ) : null}

        {!listLoaded && listLoading ? (
          <p role="status" className="text-xs leading-6 text-ink-muted">
            正在加载报告版本…
          </p>
        ) : null}

        {listLoaded && listLoading ? (
          <p role="status" className="text-[11px] leading-5 text-ink-muted">
            正在刷新版本列表…
          </p>
        ) : null}

        {listLoaded && !listLoading && snapshots.length === 0 ? (
          <div className="text-xs leading-6 text-ink-muted">
            <p>尚未冻结报告版本</p>
            <p className="mt-1 text-[11px] leading-5">
              {canFreeze
                ? "选择格式后点击“冻结当前报告”，即可保存当前模板与内容的完整文件字节，供后续查看与下载。"
                : "审查完成后可冻结当前报告；已有版本不受影响。"}
            </p>
          </div>
        ) : null}

        {snapshots.length > 0 ? (
          <>
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
              <h3 className="text-xs text-ink-muted">历史版本</h3>
              <span className="font-mono text-[11px] text-ink-muted">
                共 {versionCount} 个 · 新版本在前
              </span>
            </div>
            <ul
              aria-label="已冻结的报告版本"
              className="mt-1 divide-y divide-line border-t border-line"
            >
              {snapshots.map((snapshot) => {
                const downloading = downloadingIds.includes(snapshot.id);
                const hash = (snapshot.sha256 ?? "").trim();
                const creator = (snapshot.created_by ?? "").trim();
                const displayName =
                  (snapshot.filename ?? "").trim() ||
                  `v${snapshot.version}.${snapshot.format || "bin"}`;
                const templateLabel =
                  (snapshot.template_label ?? "").trim() ||
                  REPORT_TEMPLATE_LABELS[snapshot.template] ||
                  snapshot.template ||
                  "—";
                const formatLabel =
                  REPORT_FORMAT_LABELS[snapshot.format] ||
                  (snapshot.format ? snapshot.format.toUpperCase() : "—");
                return (
                  <li
                    key={snapshot.id}
                    className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 py-3 text-xs"
                  >
                    <div className="min-w-0 flex-1 basis-[220px] space-y-1">
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <span className="font-mono text-ink">v{snapshot.version}</span>
                        <span className="wrap-anywhere text-ink">{templateLabel}</span>
                        <span className="rounded-control border border-line px-1.5 py-0.5 text-[11px] leading-5 text-ink-muted">
                          {formatLabel}
                        </span>
                      </div>
                      <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] leading-5 text-ink-muted">
                        <span>
                          创建于{" "}
                          <time dateTime={snapshot.created_at || undefined}>
                            {formatSnapshotTime(snapshot.created_at)}
                          </time>
                        </span>
                        {creator ? <span className="wrap-anywhere">创建者 {creator}</span> : null}
                        <span>大小 {formatSnapshotSize(snapshot.size_bytes)}</span>
                        <span
                          className="font-mono"
                          title={hash ? `SHA-256：${hash}` : undefined}
                        >
                          sha256 {hash ? hash.slice(0, 12) : "—"}
                        </span>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => void downloadSnapshot(snapshot)}
                      disabled={downloading}
                      aria-busy={downloading}
                      aria-label={`下载报告版本 v${snapshot.version}（${displayName}）`}
                      title={`下载已冻结的原始文件：${displayName}`}
                      className="h-8 shrink-0 border border-line rounded-control bg-surface px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
                    >
                      {downloading ? "下载中…" : "下载"}
                    </button>
                  </li>
                );
              })}
            </ul>
            {versionCount > snapshots.length ? (
              <p className="mt-2 text-[11px] leading-5 text-ink-muted">
                共 {versionCount} 个已冻结版本，当前显示最近 {snapshots.length} 个（每次最多加载{" "}
                {SNAPSHOT_PAGE_SIZE} 个）。
              </p>
            ) : null}
          </>
        ) : null}
      </div>
    </section>
  );
}
