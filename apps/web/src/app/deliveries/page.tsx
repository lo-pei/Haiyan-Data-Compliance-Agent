"use client";

import { useCallback, useEffect, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  getAlertDelivery,
  getAlertDeliveryStats,
  getUser,
  listAlertDeliveries,
  retryAlertDelivery,
  retryAlertDeliveries,
} from "@/lib/api";
import type { AlertDelivery, AlertDeliveryDetail, AlertDeliveryStats } from "@/lib/types";

const PAGE_SIZE = 15;
const PAGE_SIZES = [15, 30, 50];
const WORKFLOW_ROLES = ["platform_admin", "tenant_admin", "reviewer", "auditor", "submitter"];
const STATUS_LABEL: Record<string, string> = { sent: "已送达", failed: "失败" };
const STATUS_COLOR: Record<string, string> = {
  sent: "text-ink",
  failed: "text-danger",
};

function formatTime(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

/** 日期输入按本地时区取当天起止，再转成接口需要的 UTC 时间戳。 */
function dayStart(value: string): string | undefined {
  if (!value) return undefined;
  const date = new Date(`${value}T00:00:00`);
  return Number.isNaN(date.getTime()) ? undefined : date.toISOString();
}

function dayEnd(value: string): string | undefined {
  if (!value) return undefined;
  const date = new Date(`${value}T23:59:59.999`);
  return Number.isNaN(date.getTime()) ? undefined : date.toISOString();
}

/** 日期输入控件的值：按本地时区格式化为 YYYY-MM-DD。 */
function dateInputValue(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

const STATUS_VALUES = ["sent", "failed"];
const CHANNEL_VALUES = ["webhook", "email"];
const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;
// 失败原因固定桶：与后端 alert_delivery.FAILURE_REASONS 保持同序
const REASON_OPTIONS = [
  "超时",
  "域名解析",
  "证书/TLS",
  "HTTP 4xx",
  "HTTP 5xx",
  "连接失败",
  "其他",
  "无错误信息",
];

/** 从地址栏读取筛选、页码与页大小；非法值回落默认，保证分享/刷新后视图可还原。 */
function readDeliveryListState(): {
  page: number;
  pageSize: number;
  status: string;
  event: string;
  reason: string;
  channel: string;
  related: string;
  since: string;
  until: string;
} {
  if (typeof window === "undefined") {
    return {
      page: 0,
      pageSize: PAGE_SIZE,
      status: "",
      event: "",
      reason: "",
      channel: "",
      related: "",
      since: "",
      until: "",
    };
  }
  const params = new URLSearchParams(window.location.search);
  const rawPage = Number.parseInt(params.get("page") ?? "1", 10);
  const page = Number.isInteger(rawPage) && rawPage >= 1 ? rawPage - 1 : 0;
  const rawSize = Number.parseInt(params.get("size") ?? String(PAGE_SIZE), 10);
  const rawStatus = params.get("status") ?? "";
  const date = (value: string | null): string => {
    const text = (value ?? "").trim();
    if (!DATE_PATTERN.test(text)) return "";
    const parsed = new Date(`${text}T00:00:00`);
    // 回写比对可挡住 2026-02-31 这类被 Date 自动进位的假日期
    if (Number.isNaN(parsed.getTime())) return "";
    return dateInputValue(parsed) === text ? text : "";
  };
  const rawReason = params.get("reason") ?? "";
  const rawChannel = params.get("channel") ?? "";
  return {
    page,
    pageSize: PAGE_SIZES.includes(rawSize) ? rawSize : PAGE_SIZE,
    status: STATUS_VALUES.includes(rawStatus) ? rawStatus : "",
    event: (params.get("event") ?? "").trim().slice(0, 100),
    reason: REASON_OPTIONS.includes(rawReason) ? rawReason : "",
    channel: CHANNEL_VALUES.includes(rawChannel) ? rawChannel : "",
    related: (params.get("related") ?? "").trim().slice(0, 64),
    since: date(params.get("since")),
    until: date(params.get("until")),
  };
}

export default function DeliveriesPage() {
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [items, setItems] = useState<AlertDelivery[]>([]);
  const [total, setTotal] = useState(0);
  const [pageIndex, setPageIndex] = useState(0);
  const [pageSize, setPageSize] = useState(PAGE_SIZE);
  // 页码跳转输入草稿：跳转后清空，占位符显示当前页
  const [pageJumpDraft, setPageJumpDraft] = useState("");
  const [status, setStatus] = useState("");
  const [event, setEvent] = useState("");
  const [reason, setReason] = useState("");
  const [channel, setChannel] = useState("");
  // 关联对象：按 related_id 精确定位某条事件/任务/数据源的投递记录
  const [related, setRelated] = useState("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retrying, setRetrying] = useState("");
  const [notice, setNotice] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [batchBusy, setBatchBusy] = useState(false);
  const [openId, setOpenId] = useState("");
  const [detail, setDetail] = useState<AlertDeliveryDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [stats, setStats] = useState<AlertDeliveryStats | null>(null);
  // 地址栏恢复完成前不发请求，避免先拉默认视图再纠正
  const [listRestored, setListRestored] = useState(false);

  useEffect(() => {
    const current = getUser();
    const roles = current?.roles ?? [];
    const ok =
      Boolean(current?.is_superuser) ||
      roles.some((role) => WORKFLOW_ROLES.includes(role));
    setAllowed(ok);
    if (!ok) setLoading(false);
  }, []);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [page, overview] = await Promise.all([
        listAlertDeliveries({
          status: status || undefined,
          event: event.trim() || undefined,
          reason: reason || undefined,
          channel: channel || undefined,
          related_id: related.trim() || undefined,
          since: dayStart(since),
          until: dayEnd(until),
          limit: pageSize,
          offset: pageIndex * pageSize,
        }),
        getAlertDeliveryStats({
          days: 7,
          // 统计接口要求自定义区间两端齐备：只选一端时回落到近 7 天
          since: since && until ? dayStart(since) : undefined,
          until: since && until ? dayEnd(until) : undefined,
        }),
      ]);
      setItems(page.items);
      setTotal(page.total);
      setStats(overview);
      setSelected([]);
      // 地址栏带来的页码可能越界：钳制到最后一页（无记录时回第 1 页）
      const lastPage = Math.max(0, Math.ceil(page.total / pageSize) - 1);
      if (pageIndex > lastPage) setPageIndex(lastPage);
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setAllowed(false);
      } else {
        setError(err instanceof ApiError ? err.message : "加载投递记录失败");
      }
    } finally {
      setLoading(false);
    }
  }, [pageIndex, status, event, reason, channel, related, since, until, pageSize]);

  useEffect(() => {
    const state = readDeliveryListState();
    setStatus(state.status);
    setEvent(state.event);
    setReason(state.reason);
    setChannel(state.channel);
    setRelated(state.related);
    setSince(state.since);
    setUntil(state.until);
    setPageIndex(state.page);
    setPageSize(state.pageSize);
    setListRestored(true);
  }, []);

  useEffect(() => {
    if (!listRestored) return;
    const params = new URLSearchParams();
    if (status) params.set("status", status);
    if (event.trim()) params.set("event", event.trim());
    if (reason) params.set("reason", reason);
    if (channel) params.set("channel", channel);
    if (related.trim()) params.set("related", related.trim());
    if (since) params.set("since", since);
    if (until) params.set("until", until);
    if (pageSize !== PAGE_SIZE) params.set("size", String(pageSize));
    if (pageIndex > 0) params.set("page", String(pageIndex + 1));
    const query = params.toString();
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}${query ? `?${query}` : ""}`,
    );
  }, [listRestored, status, event, reason, related, since, until, pageIndex, pageSize]);

  useEffect(() => {
    if (allowed && listRestored) void refresh();
  }, [allowed, listRestored, refresh]);

  /** 快捷区间：本地自然日、含今天，两端齐备后由 refresh 依赖自动重查。 */
  function applyQuickRange(days: number) {
    const today = new Date();
    const start = new Date(
      today.getFullYear(),
      today.getMonth(),
      today.getDate() - (days - 1),
    );
    setSince(dateInputValue(start));
    setUntil(dateInputValue(today));
    setPageIndex(0);
  }

  function clearRange() {
    setSince("");
    setUntil("");
    setPageIndex(0);
  }

  async function retry(deliveryId: string) {
    setRetrying(deliveryId);
    setError("");
    setNotice("");
    try {
      await retryAlertDelivery(deliveryId);
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "重投失败");
    } finally {
      setRetrying("");
    }
  }

  function toggleSelected(deliveryId: string) {
    setSelected((current) =>
      current.includes(deliveryId)
        ? current.filter((value) => value !== deliveryId)
        : [...current, deliveryId],
    );
  }

  async function retrySelected() {
    if (selected.length === 0) return;
    setBatchBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await retryAlertDeliveries(selected);
      setNotice(
        `批量重投完成：成功 ${result.succeeded} 条，失败 ${result.failed} 条（共 ${result.attempted} 条）。`,
      );
      setOpenId("");
      setDetail(null);
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "批量重投失败");
    } finally {
      setBatchBusy(false);
    }
  }

  async function toggleDetail(item: AlertDelivery) {
    const next = openId === item.id ? "" : item.id;
    setOpenId(next);
    setDetail(null);
    if (!next) return;
    setDetailLoading(true);
    try {
      setDetail(await getAlertDelivery(item.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载详情失败");
      setOpenId("");
    } finally {
      setDetailLoading(false);
    }
  }

  const failedIds = items
    .filter((item) => item.status === "failed")
    .map((item) => item.id);
  const allFailedSelected =
    failedIds.length > 0 && failedIds.every((id) => selected.includes(id));

  function toggleSelectAll() {
    setSelected(allFailedSelected ? [] : failedIds);
  }

  const pageCount = Math.max(1, Math.ceil(total / pageSize));

  /** 页码跳转：按 1 起解析，空/非数字不动作，越界钳到首/末页，跳转后清空输入。 */
  function jumpToPage() {
    const target = Number.parseInt(pageJumpDraft, 10);
    if (Number.isNaN(target)) return;
    setPageIndex(Math.min(Math.max(target, 1), pageCount) - 1);
    setPageJumpDraft("");
  }

  const dailyMax = Math.max(1, ...(stats?.daily ?? []).map((point) => point.total));
  const rangeLabel =
    since && until ? `${since} ~ ${until}` : `近 ${stats?.window_days ?? 7} 天`;

  return (
    <AppShell active="deliveries">
      <main className="mx-auto max-w-[1440px] px-4 py-10 sm:px-6 lg:px-8 xl:px-12">
        <header className="flex flex-wrap items-end justify-between gap-4 border-b border-line pb-4">
          <div>
            <p className="font-mono text-xs tracking-[0.18em] text-ink-muted">DELIVERIES</p>
            <h1 className="mt-1 font-serif text-2xl text-ink">通知投递</h1>
          </div>
          <span className="font-mono text-xs text-ink-muted">
            共 {total} 条 · 第 {pageIndex + 1} / {pageCount} 页
          </span>
        </header>

        {allowed !== false && stats ? (
          <section className="mt-4 flex flex-wrap items-center gap-x-6 gap-y-2 border border-line rounded-control bg-surface px-4 py-3 text-xs text-ink-muted">
            <span className="font-mono">{rangeLabel}</span>
            <span>
              投递 <span className="font-mono text-ink">{stats.total}</span>
            </span>
            <span>
              已送达 <span className="font-mono text-ink">{stats.sent}</span>
            </span>
            <span>
              失败{" "}
              <span
                className={`font-mono ${stats.failed > 0 ? "text-danger" : "text-ink"}`}
              >
                {stats.failed}
              </span>
            </span>
            <span>
              成功率{" "}
              <span className="font-mono text-ink">
                {stats.success_rate === null
                  ? "—"
                  : `${Math.round(stats.success_rate * 1000) / 10}%`}
              </span>
            </span>
            {stats.by_event.some((entry) => entry.failed > 0) ? (
              <span className="min-w-0">
                失败最多：
                {stats.by_event
                  .filter((entry) => entry.failed > 0)
                  .slice(0, 3)
                  .map((entry) => `${entry.event}（${entry.failed}）`)
                  .join("、")}
              </span>
            ) : null}
            {stats.by_reason.length > 0 ? (
              <span className="flex flex-wrap items-center gap-x-1">
                失败原因：
                {stats.by_reason.map((entry, index) => (
                  <span key={entry.reason} className="inline-flex items-center gap-x-1">
                    {index > 0 ? <span aria-hidden>、</span> : null}
                    {REASON_OPTIONS.includes(entry.reason) ? (
                      <button
                        type="button"
                        onClick={() => {
                          const next = reason === entry.reason ? "" : entry.reason;
                          setReason(next);
                          // 失败原因只存在于失败记录：下钻时同步把状态切到「失败」
                          if (next) setStatus("failed");
                          setPageIndex(0);
                        }}
                        className={`underline-offset-4 hover:text-ink ${
                          reason === entry.reason
                            ? "text-ink underline"
                            : "hover:underline"
                        }`}
                      >
                        {entry.reason}（{entry.count}）
                      </button>
                    ) : (
                      <span>
                        {entry.reason}（{entry.count}）
                      </span>
                    )}
                  </span>
                ))}
              </span>
            ) : null}
            {stats.by_channel.length > 0 ? (
              <span>
                通道：
                {stats.by_channel
                  .map(
                    (entry) =>
                      `${entry.channel === "email" ? "邮件" : "Webhook"} 送达 ${entry.sent} / 失败 ${entry.failed}`,
                  )
                  .join("、")}
              </span>
            ) : null}
            <span className="flex items-center gap-2">
              趋势
              <span className="flex h-5 items-end gap-[2px]" aria-hidden>
                {stats.daily.map((point) => {
                  const totalHeight =
                    point.total > 0
                      ? Math.max(4, Math.round((point.total / dailyMax) * 20))
                      : 2;
                  const failedHeight =
                    point.total > 0
                      ? Math.round((point.failed / point.total) * totalHeight)
                      : 0;
                  return (
                    <span
                      key={point.date}
                      title={`${point.date} · 送达 ${point.sent} / 失败 ${point.failed}`}
                      className="flex w-2 flex-col justify-end"
                    >
                      <span
                        style={{ height: `${failedHeight}px` }}
                        className={`${failedHeight > 0 ? "bg-danger" : ""}`}
                      />
                      <span
                        style={{ height: `${totalHeight - failedHeight}px` }}
                        className="bg-ink-muted"
                      />
                    </span>
                  );
                })}
              </span>
            </span>
            <span className="text-xs">按当前租户统计</span>
          </section>
        ) : null}

        {allowed === false ? (
          <p className="mt-10 text-sm text-ink-muted">
            当前账号无流程权限，无法查看通知投递记录。
          </p>
        ) : (
          <>
            <section className="mt-6 flex flex-wrap items-end gap-4">
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                状态
                <select
                  value={status}
                  onChange={(input) => {
                    setStatus(input.target.value);
                    setPageIndex(0);
                  }}
                  className="h-9 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  <option value="">全部</option>
                  <option value="sent">已送达</option>
                  <option value="failed">失败</option>
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                通道
                <select
                  value={channel}
                  onChange={(input) => {
                    setChannel(input.target.value);
                    setPageIndex(0);
                  }}
                  className="h-9 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  <option value="">全部</option>
                  <option value="webhook">Webhook</option>
                  <option value="email">邮件</option>
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                失败原因
                <select
                  value={reason}
                  onChange={(input) => {
                    setReason(input.target.value);
                    // 原因筛选只对失败记录生效，选中原因时把状态一并切到「失败」
                    if (input.target.value) setStatus("failed");
                    setPageIndex(0);
                  }}
                  className="h-9 min-w-[120px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  <option value="">全部</option>
                  {REASON_OPTIONS.map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                事件
                <input
                  value={event}
                  onChange={(input) => {
                    setEvent(input.target.value);
                    setPageIndex(0);
                  }}
                  placeholder="如 remediation_task_escalated"
                  className="h-9 w-72 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                关联对象
                <input
                  value={related}
                  onChange={(input) => {
                    setRelated(input.target.value);
                    setPageIndex(0);
                  }}
                  maxLength={64}
                  placeholder="事件/整改任务/数据源 ID"
                  className="h-9 w-64 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                开始日期
                <input
                  type="date"
                  value={since}
                  max={until || undefined}
                  onChange={(input) => {
                    setSince(input.target.value);
                    setPageIndex(0);
                  }}
                  className="h-9 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                结束日期
                <input
                  type="date"
                  value={until}
                  min={since || undefined}
                  onChange={(input) => {
                    setUntil(input.target.value);
                    setPageIndex(0);
                  }}
                  className="h-9 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <div className="flex items-center gap-3 pb-2 text-xs">
                {[
                  { days: 7, label: "近 7 天" },
                  { days: 30, label: "近 30 天" },
                  { days: 90, label: "近 90 天" },
                ].map((option) => (
                  <button
                    key={option.days}
                    type="button"
                    onClick={() => applyQuickRange(option.days)}
                    className="text-ink-muted underline underline-offset-4 hover:text-ink"
                  >
                    {option.label}
                  </button>
                ))}
                <button
                  type="button"
                  onClick={() => clearRange()}
                  className="text-ink-muted underline underline-offset-4 hover:text-ink"
                >
                  清除
                </button>
              </div>
            </section>

            {error ? (
              <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
                {error}
              </p>
            ) : null}
            {notice ? (
              <p role="status" className="mt-4 border-l-2 border-ink pl-3 text-xs text-ink">
                {notice}
              </p>
            ) : null}

            {failedIds.length > 0 ? (
              <div className="mt-4 flex flex-wrap items-center gap-4 text-xs text-ink-muted">
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={allFailedSelected}
                    onChange={toggleSelectAll}
                  />
                  全选本页失败（{failedIds.length} 条）
                </label>
                <button
                  type="button"
                  onClick={() => void retrySelected()}
                  disabled={selected.length === 0 || batchBusy}
                  className="h-9 border border-line rounded-control px-4 text-xs text-ink disabled:opacity-40"
                >
                  {batchBusy ? "批量重投中…" : `批量重投（${selected.length}）`}
                </button>
              </div>
            ) : null}

            {loading ? (
              <p className="py-16 text-sm text-ink-muted">加载中…</p>
            ) : items.length === 0 ? (
              <p className="py-16 text-sm text-ink-muted">
                暂无投递记录；告警配置 Webhook 后发送结果会出现在这里。
              </p>
            ) : (
              <ul className="mt-6 divide-y divide-line border-y border-line">
                {items.map((item) => (
                  <li key={item.id} className="py-4">
                    <div className="flex flex-wrap items-baseline justify-between gap-3">
                      <div className="flex min-w-0 items-start gap-2">
                        {item.status === "failed" ? (
                          <input
                            type="checkbox"
                            checked={selected.includes(item.id)}
                            onChange={() => toggleSelected(item.id)}
                            aria-label={`选择投递记录 ${item.event}`}
                            className="mt-0.5"
                          />
                        ) : null}
                        <div className="min-w-0">
                          <p className="font-mono text-xs text-ink">{item.event}</p>
                          <p className="mt-1 break-all text-xs text-ink-muted">
                            {item.channel} · {item.target}
                          </p>
                        </div>
                      </div>
                      <span className={`text-xs ${STATUS_COLOR[item.status] ?? "text-ink"}`}>
                        {STATUS_LABEL[item.status] ?? item.status}
                      </span>
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-4 font-mono text-xs text-ink-muted">
                      <span>尝试 {item.attempts} 次</span>
                      <span>创建 {formatTime(item.created_at)}</span>
                      <span>下次 {formatTime(item.next_attempt_at)}</span>
                      {item.related_id ? <span>关联 {item.related_id}</span> : null}
                      <button
                        type="button"
                        onClick={() => void toggleDetail(item)}
                        className="text-ink underline underline-offset-4"
                      >
                        {openId === item.id ? "收起详情" : "详情"}
                      </button>
                      {item.status === "failed" ? (
                        <button
                          type="button"
                          onClick={() => void retry(item.id)}
                          disabled={retrying === item.id}
                          className="text-ink underline underline-offset-4 disabled:opacity-40"
                        >
                          {retrying === item.id ? "重投中…" : "手动重投"}
                        </button>
                      ) : null}
                    </div>
                    {item.last_error ? (
                      <p className="mt-2 border-l-2 border-danger pl-3 text-xs text-danger">
                        {item.last_error}
                      </p>
                    ) : null}
                    {openId === item.id ? (
                      <div className="mt-3 border border-line rounded-control bg-surface p-3">
                        {detailLoading ? (
                          <p className="text-xs text-ink-muted">加载详情中…</p>
                        ) : detail ? (
                          <>
                            <p className="font-mono text-xs text-ink-muted">
                              载荷签名 sha256:{detail.payload_digest || "—"}
                            </p>
                            <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap break-all font-mono text-xs leading-5 text-ink">
                              {JSON.stringify(detail.payload, null, 2)}
                            </pre>
                          </>
                        ) : (
                          <p className="text-xs text-ink-muted">暂无详情。</p>
                        )}
                      </div>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}

            <div className="mt-6 flex items-center justify-between">
              <button
                type="button"
                onClick={() => setPageIndex((index) => Math.max(0, index - 1))}
                disabled={pageIndex === 0 || loading}
                className="h-9 border border-line rounded-control px-4 text-xs text-ink disabled:opacity-40"
              >
                上一页
              </button>
              <span className="flex items-center gap-2 font-mono text-xs text-ink-muted">
                第 {pageIndex + 1} / {pageCount} 页
                <label className="flex items-center gap-1 font-sans">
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
                <span className="flex items-center gap-1 font-sans">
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
                </span>
              </span>
              <button
                type="button"
                onClick={() =>
                  setPageIndex((index) => Math.min(pageCount - 1, index + 1))
                }
                disabled={pageIndex >= pageCount - 1 || loading}
                className="h-9 border border-line rounded-control px-4 text-xs text-ink disabled:opacity-40"
              >
                下一页
              </button>
            </div>
          </>
        )}
      </main>
    </AppShell>
  );
}
