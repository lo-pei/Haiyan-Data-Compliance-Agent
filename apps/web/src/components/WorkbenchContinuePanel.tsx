"use client";

import Link from "next/link";
import { useCallback, useEffect, useId, useRef, useState } from "react";

import { ApiError, getWorkbenchContinue } from "@/lib/api";
import type { WorkbenchContinueItem, WorkbenchContinueKind } from "@/lib/types";

/** timestamp 随 kind 含义不同：审查时间 / 到期时间 / 中断时间。 */
const TIME_LABEL: Record<WorkbenchContinueKind, string> = {
  review: "审查时间",
  remediation: "到期时间",
  assistant: "中断时间",
};

/**
 * 与项目其他页面一致的本地日期时间格式。
 * 仅在客户端加载完成后渲染（初始加载不输出任何时间），避免 SSR 水合差异。
 */
function formatContinueTime(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("zh-CN", { hour12: false });
}

/**
 * Phase 4 工作台「继续处理」。
 * 自行拉取 GET /api/v1/workbench/continue：无待办整组收起；加载安静；错误只在组内提示并可重试。
 * 后端已按 待我复核 → 临近到期 → 上次中断 筛选且最多 3 项，这里保持返回顺序与数量，不重排不截断。
 */
export default function WorkbenchContinuePanel() {
  const headingId = useId();
  const [items, setItems] = useState<WorkbenchContinueItem[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  // 请求序号 + 挂载标记：卸载或重复请求时忽略陈旧响应
  const requestSeq = useRef(0);
  const mountedRef = useRef(false);

  const load = useCallback(async () => {
    const seq = ++requestSeq.current;
    setLoading(true);
    try {
      const data = await getWorkbenchContinue();
      if (!mountedRef.current || seq !== requestSeq.current) return;
      setItems(Array.isArray(data?.items) ? data.items : []);
      setError("");
    } catch (err) {
      if (!mountedRef.current || seq !== requestSeq.current) return;
      setError(err instanceof ApiError ? err.message : "加载继续处理事项失败");
    } finally {
      if (mountedRef.current && seq === requestSeq.current) setLoading(false);
    }
  }, []);

  // 仅首次挂载自动加载，重试只由组内按钮触发
  useEffect(() => {
    mountedRef.current = true;
    void load();
    return () => {
      mountedRef.current = false;
      requestSeq.current += 1;
    };
  }, [load]);

  // 首次加载中保持安静；无待办且无错误时整组收起
  if (items === null && !error) return null;
  if (items !== null && items.length === 0 && !error) return null;

  return (
    <section
      aria-labelledby={headingId}
      aria-busy={loading}
      className="mt-6 border border-line rounded-card shadow-card bg-surface px-5 py-4"
    >
      <h2 id={headingId} className="font-serif text-lg text-ink">
        继续处理
      </h2>

      {error ? (
        <div
          role="alert"
          className="mt-3 flex flex-wrap items-center gap-3 border-l-2 border-danger pl-3 text-xs text-danger"
        >
          <span>{error}</span>
          <button
            type="button"
            onClick={() => void load()}
            disabled={loading}
            className="underline underline-offset-4 hover:text-ink disabled:opacity-40"
          >
            {loading ? "正在重试…" : "重试"}
          </button>
        </div>
      ) : null}

      {items && items.length > 0 ? (
        <ul className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {items.map((item, index) => {
            const time = formatContinueTime(item.timestamp);
            const timeLabel = TIME_LABEL[item.kind] ?? "时间";
            return (
              <li key={`${item.kind}:${item.target_id}:${index}`} className="min-w-0">
                <Link
                  href={item.href}
                  className="group flex h-full flex-col gap-1.5 rounded-card border border-line bg-paper/50 px-4 py-3 transition-colors duration-150 hover:border-ink/40 hover:bg-paper"
                >
                  {item.badge ? (
                    <span className="self-start rounded-full border border-line px-2 py-0.5 font-mono text-[11px] leading-4 text-ink-muted">
                      {item.badge}
                    </span>
                  ) : null}
                  <span className="text-sm font-medium leading-5 text-ink group-hover:underline group-hover:underline-offset-4">
                    {item.title}
                  </span>
                  {item.detail ? (
                    <span className="text-xs leading-5 text-ink-muted">{item.detail}</span>
                  ) : null}
                  {time ? (
                    <span className="mt-auto pt-1 font-mono text-[11px] text-ink-muted">
                      {timeLabel} {time}
                    </span>
                  ) : null}
                </Link>
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}
