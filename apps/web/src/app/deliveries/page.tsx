"use client";

import { useCallback, useEffect, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  getUser,
  listAlertDeliveries,
  retryAlertDelivery,
} from "@/lib/api";
import type { AlertDelivery } from "@/lib/types";

const PAGE_SIZE = 15;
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

export default function DeliveriesPage() {
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [items, setItems] = useState<AlertDelivery[]>([]);
  const [total, setTotal] = useState(0);
  const [pageIndex, setPageIndex] = useState(0);
  const [status, setStatus] = useState("");
  const [event, setEvent] = useState("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retrying, setRetrying] = useState("");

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
      const page = await listAlertDeliveries({
        status: status || undefined,
        event: event.trim() || undefined,
        since: dayStart(since),
        until: dayEnd(until),
        limit: PAGE_SIZE,
        offset: pageIndex * PAGE_SIZE,
      });
      setItems(page.items);
      setTotal(page.total);
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setAllowed(false);
      } else {
        setError(err instanceof ApiError ? err.message : "加载投递记录失败");
      }
    } finally {
      setLoading(false);
    }
  }, [pageIndex, status, event, since, until]);

  useEffect(() => {
    if (allowed) void refresh();
  }, [allowed, refresh]);

  async function retry(deliveryId: string) {
    setRetrying(deliveryId);
    setError("");
    try {
      await retryAlertDelivery(deliveryId);
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "重投失败");
    } finally {
      setRetrying("");
    }
  }

  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <AppShell active="deliveries">
      <main className="mx-auto max-w-[1440px] px-4 py-10 sm:px-6 lg:px-8 xl:px-12">
        <header className="flex flex-wrap items-end justify-between gap-4 border-b border-line pb-4">
          <div>
            <p className="font-mono text-xs tracking-[0.18em] text-ink-muted">DELIVERIES</p>
            <h1 className="mt-1 font-serif text-2xl text-ink">通知投递</h1>
            <p className="mt-2 text-sm text-ink-muted">
              Webhook 发送结果与失败重试记录；失败记录可手动重投。
            </p>
          </div>
          <span className="font-mono text-xs text-ink-muted">
            共 {total} 条 · 第 {pageIndex + 1} / {pageCount} 页
          </span>
        </header>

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
                  className="h-9 border border-line bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  <option value="">全部</option>
                  <option value="sent">已送达</option>
                  <option value="failed">失败</option>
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
                  className="h-9 w-72 border border-line bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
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
                  className="h-9 border border-line bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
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
                  className="h-9 border border-line bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
            </section>

            {error ? (
              <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
                {error}
              </p>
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
                      <div className="min-w-0">
                        <p className="font-mono text-xs text-ink">{item.event}</p>
                        <p className="mt-1 break-all text-xs text-ink-muted">
                          {item.channel} · {item.target}
                        </p>
                      </div>
                      <span className={`text-xs ${STATUS_COLOR[item.status] ?? "text-ink"}`}>
                        {STATUS_LABEL[item.status] ?? item.status}
                      </span>
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-4 font-mono text-[11px] text-ink-muted">
                      <span>尝试 {item.attempts} 次</span>
                      <span>创建 {formatTime(item.created_at)}</span>
                      <span>下次 {formatTime(item.next_attempt_at)}</span>
                      {item.related_id ? <span>关联 {item.related_id}</span> : null}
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
                  </li>
                ))}
              </ul>
            )}

            <div className="mt-6 flex items-center justify-between">
              <button
                type="button"
                onClick={() => setPageIndex((index) => Math.max(0, index - 1))}
                disabled={pageIndex === 0 || loading}
                className="h-9 border border-line px-4 text-xs text-ink disabled:opacity-40"
              >
                上一页
              </button>
              <button
                type="button"
                onClick={() =>
                  setPageIndex((index) => Math.min(pageCount - 1, index + 1))
                }
                disabled={pageIndex >= pageCount - 1 || loading}
                className="h-9 border border-line px-4 text-xs text-ink disabled:opacity-40"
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
