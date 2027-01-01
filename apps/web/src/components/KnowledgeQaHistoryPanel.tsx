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
  /** 当前页的问答记录（由 AskPanel 按范围与页码加载；切换知识库 / 范围会重置）。 */
  items: KnowledgeQaRecordSummary[];
  /** 当前范围内的总条数（不是当前页条数）。 */
  total: number;
  loading: boolean;
  error: string;
  /** 当前选中的问答记录 id（快照面板据此加载详情）。 */
  selectedId: string;
  /** 与当前内联回答对应的记录 id；用于在列表里标记“当前回答”。 */
  currentId: string;
  /** 历史范围：当前知识库 / 全部知识库（含已删除知识库的历史）。 */
  scope: "base" | "all";
  onScopeChange: (scope: "base" | "all") => void;
  /** 每页条数与当前页起始偏移，用于分页控件。 */
  pageSize: number;
  offset: number;
  onPageChange: (offset: number) => void;
  /** 删除当前范围内的全部记录；失败信息由父组件传入，列表内局部展示。 */
  deletingAll: boolean;
  deleteAllError: string;
  deleteAllNotice: string;
  onDeleteAll: () => Promise<void>;
  onSelect: (recordId: string) => void;
  onRetry: () => void;
  /** 删除一条问答记录；失败时抛错，由本组件在对应行内展示局部错误。 */
  onDelete: (recordId: string) => Promise<void>;
};

/**
 * “问答记录”列表：按范围（当前知识库 / 全部知识库）分页展示问答（问题、时间、状态、引用条数），
 * 支持点击查看快照、行内二次确认删除与「删除全部」。数据请求与分页状态由父组件管理，
 * 本组件只负责展示与行内确认状态；删除记录不会删除原始笔记。
 */
export default function KnowledgeQaHistoryPanel({
  items,
  total,
  loading,
  error,
  selectedId,
  currentId,
  scope,
  onScopeChange,
  pageSize,
  offset,
  onPageChange,
  deletingAll,
  deleteAllError,
  deleteAllNotice,
  onDeleteAll,
  onSelect,
  onRetry,
  onDelete,
}: KnowledgeQaHistoryPanelProps) {
  const headingId = useId();
  const [confirmingId, setConfirmingId] = useState("");
  const [deletingId, setDeletingId] = useState("");
  const [deleteError, setDeleteError] = useState<{ id: string; message: string } | null>(null);
  const [confirmAll, setConfirmAll] = useState(false);

  const list = Array.isArray(items) ? items : [];
  const totalCount =
    typeof total === "number" && Number.isFinite(total) ? Math.max(total, list.length) : list.length;
  const size = pageSize > 0 ? pageSize : 20;
  const pageIndex = Math.floor(Math.max(0, offset) / size) + 1;
  const pageCount = Math.max(1, Math.ceil(totalCount / size));
  const showLoadingBox = loading && list.length === 0;
  const scopeLabel = scope === "base" ? "当前知识库" : "全部知识库";

  async function runDeleteAll() {
    if (deletingAll) return;
    try {
      await onDeleteAll();
      setConfirmAll(false);
    } catch {
      // 失败详情由父组件写入 deleteAllError，这里保持确认区打开以便重试。
    }
  }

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
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1 basis-[220px]">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <h3 id={headingId} className="text-sm font-normal text-ink">
              问答记录
            </h3>
            {!loading && !error ? (
              <span className="font-mono text-[11px] leading-5 text-ink-muted">
                共 {totalCount} 条
                {pageCount > 1 ? ` · 第 ${pageIndex}/${pageCount} 页` : ""}
              </span>
            ) : null}
          </div>
          <p className="mt-1 max-w-[78ch] text-[11px] leading-5 text-ink-muted">
            {scope === "base"
              ? "只显示当前知识库的问答记录；切换到「全部知识库」可查看已删除知识库的历史。"
              : "显示本账号全部知识库的问答记录（含已删除知识库的历史）。"}
            问答记录与引用快照仅保存在当前账号，可随时删除；删除记录不会删除原始笔记。
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <div
            role="group"
            aria-label="问答记录范围"
            className="inline-flex rounded-control border border-line p-0.5"
          >
            {(["base", "all"] as const).map((value) => (
              <button
                key={value}
                type="button"
                data-testid={`qa-history-scope-${value}`}
                aria-pressed={scope === value}
                onClick={() => {
                  setConfirmingId("");
                  setDeleteError(null);
                  setConfirmAll(false);
                  onScopeChange(value);
                }}
                disabled={deletingAll}
                className={`h-7 rounded-[5px] px-2 text-[11px] transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-40 ${
                  scope === value ? "bg-ink text-paper" : "text-ink-muted hover:text-ink"
                }`}
              >
                {value === "base" ? "本知识库" : "全部知识库"}
              </button>
            ))}
          </div>
          {totalCount > 0 ? (
            <button
              type="button"
              data-testid="qa-history-delete-all"
              onClick={() => {
                setConfirmAll(true);
                setDeleteError(null);
                setConfirmingId("");
              }}
              disabled={deletingAll || confirmingId !== ""}
              className="inline-flex h-7 shrink-0 items-center rounded-control border border-line px-2 text-[11px] text-ink-muted transition-colors duration-150 hover:border-danger/40 hover:text-danger disabled:cursor-not-allowed disabled:opacity-40"
            >
              删除全部
            </button>
          ) : null}
          {loading && list.length > 0 ? (
            <span role="status" className="shrink-0 text-[11px] leading-5 text-ink-muted">
              正在刷新问答记录…
            </span>
          ) : null}
        </div>
      </div>

      {confirmAll ? (
        <div
          role="group"
          aria-label="确认删除全部问答记录"
          className="mt-2 rounded-control border border-danger/25 bg-danger/5 px-3 py-2"
        >
          <p className="wrap-anywhere text-xs leading-6 text-ink">
            确认删除{scopeLabel}的 <span className="font-mono">{totalCount}</span> 条问答记录？
            <span className="text-ink-muted">
              删除记录不会删除原始笔记；删除后不可恢复（留存清理脚本另按保留期生效）。
            </span>
          </p>
          {deleteAllError ? (
            <p role="alert" className="mt-1 wrap-anywhere text-xs leading-6 text-danger">
              删除失败：{deleteAllError}
            </p>
          ) : null}
          <div className="mt-1.5 flex flex-wrap items-center gap-2">
            <button
              type="button"
              data-testid="qa-history-delete-all-confirm"
              onClick={() => void runDeleteAll()}
              disabled={deletingAll}
              className="inline-flex h-7 items-center rounded-control bg-ink px-2.5 text-[11px] text-paper transition-colors duration-150 hover:bg-danger disabled:cursor-not-allowed disabled:opacity-40"
            >
              {deletingAll ? "正在删除…" : deleteAllError ? "重试删除" : "确认删除"}
            </button>
            <button
              type="button"
              onClick={() => setConfirmAll(false)}
              disabled={deletingAll}
              className="inline-flex h-7 items-center rounded-control border border-line px-2.5 text-[11px] text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
            >
              取消
            </button>
          </div>
        </div>
      ) : deleteAllNotice ? (
        <p
          role="status"
          data-testid="qa-history-delete-all-done"
          className="mt-2 wrap-anywhere rounded-control border border-line bg-paper px-3 py-2 text-xs leading-6 text-ink-muted"
        >
          {deleteAllNotice}
        </p>
      ) : null}

      {showLoadingBox ? (
        <div
          role="status"
          className="mt-2 flex items-center gap-2 rounded-control border border-line bg-paper px-3 py-3 text-xs text-ink-muted"
        >
          <span
            className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-line border-t-accent"
            aria-hidden="true"
          />
          正在加载问答记录…
        </div>
      ) : null}

      {error ? (
        <div
          role="alert"
          className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger"
        >
          <span className="min-w-0 wrap-anywhere">问答记录加载失败：{error}</span>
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

      {pageCount > 1 ? (
        <nav
          aria-label="问答记录分页"
          className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] leading-5 text-ink-muted"
        >
          <button
            type="button"
            data-testid="qa-history-prev"
            onClick={() => onPageChange(Math.max(0, offset - size))}
            disabled={loading || offset <= 0}
            className="inline-flex h-7 items-center rounded-control border border-line px-2.5 text-[11px] text-ink transition-colors duration-150 hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
          >
            上一页
          </button>
          <span className="font-mono">
            第 {pageIndex}/{pageCount} 页 · 共 {totalCount} 条
          </span>
          <button
            type="button"
            data-testid="qa-history-next"
            onClick={() => onPageChange(offset + size)}
            disabled={loading || pageIndex >= pageCount}
            className="inline-flex h-7 items-center rounded-control border border-line px-2.5 text-[11px] text-ink transition-colors duration-150 hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
          >
            下一页
          </button>
        </nav>
      ) : null}
    </section>
  );
}
