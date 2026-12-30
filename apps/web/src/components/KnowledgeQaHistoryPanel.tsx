"use client";

import { useEffect, useId, useState } from "react";

import { ApiError } from "@/lib/api";
import type { KnowledgeQaRecordSummary } from "@/lib/knowledge";

const GENERIC_API_MESSAGE = "请求失败，请稍后重试";

/** 问答记录请求失败的局部文案：优先使用后端业务 message；404 明示记录可能已删除。 */
export function qaRecordErrorText(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    const message = error.message && error.message !== GENERIC_API_MESSAGE ? error.message : "";
    if (error.status === 404) return message || "问答记录不存在或已被删除";
    if (message) return message;
    return fallback;
  }
  if (error instanceof Error && error.message) return error.message;
  return fallback;
}

/** 问答状态中文标签；未知状态不冒充已回答。 */
export function qaRecordStatusLabel(status: string | null | undefined): string {
  switch (status) {
    case "answered":
      return "已回答";
    case "insufficient":
      return "依据不足";
    default:
      return status ? `状态未知（${status}）` : "状态未知";
  }
}

/** 客户端本地时间格式（只在挂载后调用，避免 SSR / 水合差异）。 */
export function formatQaRecordTime(value: string | null | undefined): string {
  const raw = typeof value === "string" ? value.trim() : "";
  if (!raw) return "时间未知";
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) return "时间未知";
  return date.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

/** 时间文本仅在客户端挂载后渲染；挂载前显示固定占位，服务端与首次水合输出一致。 */
export function ClientTimestamp({
  value,
  fallback = "—",
  className,
}: {
  value: string | null | undefined;
  fallback?: string;
  className?: string;
}) {
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    setMounted(true);
  }, []);
  const raw = typeof value === "string" && value.trim() ? value : undefined;
  return (
    <time dateTime={raw} className={className}>
      {mounted ? formatQaRecordTime(value) : fallback}
    </time>
  );
}

function textOr(value: unknown, fallback: string): string {
  return typeof value === "string" && value.trim() ? value : fallback;
}

function countOr(value: unknown, fallback = 0): number {
  return typeof value === "number" && Number.isFinite(value)
    ? Math.max(0, Math.floor(value))
    : fallback;
}

function shortQuestion(value: string, max = 36): string {
  return value.length > max ? `${value.slice(0, max)}…` : value;
}

export type KnowledgeQaHistoryPanelProps = {
  /** 当前知识库的最近问答（由 AskPanel 按 base.id 加载并传入；切换知识库会重置）。 */
  items: KnowledgeQaRecordSummary[];
  total: number;
  loading: boolean;
  error: string;
  /** 当前选中的问答记录 id（快照面板据此加载详情）。 */
  selectedId: string;
  /** 与当前内联回答对应的记录 id；用于在列表里标记“当前回答”。 */
  currentId: string;
  onSelect: (recordId: string) => void;
  onRetry: () => void;
  /** 删除一条问答记录；失败时抛错，由本组件在对应行内展示局部错误。 */
  onDelete: (recordId: string) => Promise<void>;
};

/**
 * “最近问答”列表：展示当前知识库最近 20 条问答（问题、时间、状态、引用条数），
 * 支持点击查看快照、行内二次确认删除。数据请求与错误重试由父组件管理，
 * 本组件只负责展示与行内确认状态；删除记录不会删除原始笔记。
 */
export default function KnowledgeQaHistoryPanel({
  items,
  total,
  loading,
  error,
  selectedId,
  currentId,
  onSelect,
  onRetry,
  onDelete,
}: KnowledgeQaHistoryPanelProps) {
  const headingId = useId();
  const [confirmingId, setConfirmingId] = useState("");
  const [deletingId, setDeletingId] = useState("");
  const [deleteError, setDeleteError] = useState<{ id: string; message: string } | null>(null);

  const list = Array.isArray(items) ? items : [];
  const totalCount =
    typeof total === "number" && Number.isFinite(total) ? Math.max(total, list.length) : list.length;
  const showLoadingBox = loading && list.length === 0;

  async function confirmDelete(recordId: string) {
    if (deletingId) return;
    setDeletingId(recordId);
    setDeleteError(null);
    try {
      await onDelete(recordId);
      setConfirmingId((previous) => (previous === recordId ? "" : previous));
    } catch (cause) {
      setDeleteError({
        id: recordId,
        message: qaRecordErrorText(cause, "删除问答记录失败，请稍后重试。"),
      });
    } finally {
      setDeletingId("");
    }
  }

  return (
    <section
      aria-labelledby={headingId}
      aria-busy={loading}
      data-testid="qa-history-panel"
      className="min-w-0"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <div className="min-w-0 flex-1 basis-[220px]">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <h3 id={headingId} className="text-sm font-normal text-ink">
              最近问答
            </h3>
            {!loading && !error ? (
              <span className="font-mono text-[11px] leading-5 text-ink-muted">
                共 {totalCount} 条
                {totalCount > list.length ? ` · 显示最近 ${list.length} 条` : ""}
              </span>
            ) : null}
          </div>
          <p className="mt-1 max-w-[78ch] text-[11px] leading-5 text-ink-muted">
            问答记录与引用快照仅保存在当前账号，可随时删除；删除记录不会删除原始笔记。
          </p>
        </div>
        {loading && list.length > 0 ? (
          <span role="status" className="shrink-0 text-[11px] leading-5 text-ink-muted">
            正在刷新最近问答…
          </span>
        ) : null}
      </div>

      {showLoadingBox ? (
        <div
          role="status"
          className="mt-2 flex items-center gap-2 rounded-control border border-line bg-paper px-3 py-3 text-xs text-ink-muted"
        >
          <span
            className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-line border-t-accent"
            aria-hidden="true"
          />
          正在加载最近问答…
        </div>
      ) : null}

      {error ? (
        <div
          role="alert"
          className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger"
        >
          <span className="min-w-0 wrap-anywhere">最近问答加载失败：{error}</span>
          <button
            type="button"
            onClick={onRetry}
            disabled={loading}
            className="shrink-0 text-xs text-ink underline underline-offset-4 hover:text-ink-muted disabled:opacity-40"
          >
            {loading ? "重试中…" : "重试"}
          </button>
        </div>
      ) : null}

      {!loading && !error && list.length === 0 ? (
        <p
          data-testid="qa-history-empty"
          className="mt-2 rounded-control border border-dashed border-line px-3 py-3 text-xs leading-6 text-ink-muted"
        >
          还没有问答记录。提交一次问答后，会自动保存到当前账号。
        </p>
      ) : null}

      {list.length > 0 ? (
        <ol className="mt-2 space-y-2" data-testid="qa-history-list">
          {list.map((item) => {
            const question = textOr(item.question, "（未保存问题内容）");
            const isSelected = selectedId === item.id;
            const isCurrent = Boolean(currentId) && currentId === item.id;
            const confirming = confirmingId === item.id;
            const deleting = deletingId === item.id;
            const rowError = deleteError && deleteError.id === item.id ? deleteError.message : "";
            const citationCount = countOr(item.citation_count, 0);
            return (
              <li
                key={item.id}
                data-testid="qa-history-item"
                data-record-id={item.id}
                data-selected={isSelected ? "true" : "false"}
                className="min-w-0"
              >
                <div
                  className={`min-w-0 rounded-control border px-3 py-2 transition-colors duration-150 ${
                    isSelected ? "border-ink bg-surface" : "border-line bg-paper hover:border-ink"
                  }`}
                >
                  <div className="flex items-start gap-2">
                    <button
                      type="button"
                      data-testid="qa-history-select"
                      aria-pressed={isSelected}
                      onClick={() => {
                        onSelect(item.id);
                        setConfirmingId("");
                        setDeleteError(null);
                      }}
                      className="min-w-0 flex-1 text-left outline-none focus-visible:rounded-control focus-visible:ring-1 focus-visible:ring-ink"
                    >
                      <span className="block min-w-0">
                        <span className="line-clamp-2 break-words text-xs leading-6 text-ink">
                          {question}
                        </span>
                      </span>
                      <span className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] leading-5 text-ink-muted">
                        <span>
                          <ClientTimestamp value={item.created_at} />
                        </span>
                        <span aria-hidden="true">·</span>
                        <span>{qaRecordStatusLabel(item.status)}</span>
                        <span aria-hidden="true">·</span>
                        <span>引用 {citationCount} 条</span>
                        {isCurrent ? (
                          <span
                            data-testid="qa-history-current-tag"
                            className="rounded-control border border-line bg-paper px-1.5 text-[11px] leading-5 text-ink"
                          >
                            当前回答
                          </span>
                        ) : null}
                        {isSelected ? (
                          <span className="rounded-control bg-accent-weak px-1.5 text-[11px] leading-5 text-accent">
                            已选中
                          </span>
                        ) : null}
                      </span>
                    </button>
                    <button
                      type="button"
                      data-testid="qa-history-delete"
                      aria-label={`删除问答记录：${shortQuestion(question)}`}
                      onClick={() => {
                        setConfirmingId(item.id);
                        setDeleteError(null);
                      }}
                      disabled={deleting || confirming}
                      className="inline-flex h-7 shrink-0 items-center rounded-control border border-line px-2 text-[11px] text-ink-muted transition-colors duration-150 hover:border-danger/40 hover:text-danger disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      删除
                    </button>
                  </div>

                  {confirming ? (
                    <div
                      role="group"
                      aria-label="确认删除问答记录"
                      className="mt-2 border-t border-line pt-2"
                    >
                      <p className="text-xs leading-6 text-ink">
                        确认删除这条问答记录？
                        <span className="text-ink-muted">删除记录不会删除原始笔记。</span>
                      </p>
                      {rowError ? (
                        <p role="alert" className="mt-1 wrap-anywhere text-xs leading-6 text-danger">
                          删除失败：{rowError}
                        </p>
                      ) : null}
                      <div className="mt-1.5 flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          data-testid="qa-history-delete-confirm"
                          onClick={() => void confirmDelete(item.id)}
                          disabled={deleting}
                          className="inline-flex h-7 items-center rounded-control bg-ink px-2.5 text-[11px] text-paper transition-colors duration-150 hover:bg-danger disabled:cursor-not-allowed disabled:opacity-40"
                        >
                          {deleting ? "正在删除…" : rowError ? "重试删除" : "确认删除"}
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            setConfirmingId("");
                            setDeleteError(null);
                          }}
                          disabled={deleting}
                          className="inline-flex h-7 items-center rounded-control border border-line px-2.5 text-[11px] text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
                        >
                          取消
                        </button>
                      </div>
                    </div>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ol>
      ) : null}
    </section>
  );
}
