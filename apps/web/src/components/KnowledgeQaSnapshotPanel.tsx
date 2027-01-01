"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";

import {
  ClientTimestamp,
  qaRecordErrorText,
  qaRecordStatusLabel,
} from "@/components/KnowledgeQaHistoryPanel";
import { formatFolderLabel, type KnowledgeQaCitation, type KnowledgeQaRecordDetail } from "@/lib/knowledge";
import {
  downloadWorkspaceQaRecordExport,
  getWorkspaceQaRecord,
} from "@/lib/knowledgeWorkspaceApi";

/** `changes` 键的中文标签；未识别的键原样显示，避免静默吞掉后端新增的差异项。 */
const CHANGE_FIELD_LABELS: Record<string, string> = {
  content: "正文",
  title: "标题",
  folder: "目录",
  heading: "标题层级",
  quote: "原句未在当前笔记中逐字出现",
};

/** 总体状态：文案固定；未知状态不冒充“一致”。 */
const COMPARISON_LABELS: Record<string, string> = {
  same: "与当前笔记一致",
  changed: "笔记有变化或缺失",
  no_citations: "本次问答未产生引用",
};

const COMPARISON_TONES: Record<string, string> = {
  same: "text-ok",
  changed: "text-warn",
  no_citations: "text-ink-muted",
};

/** 逐条引用状态：缺失 / 不可用不得显示为通过。 */
const CITATION_STATUS_LABELS: Record<string, string> = {
  same: "与当前笔记一致",
  changed: "笔记有变化",
  note_missing: "当前找不到该笔记",
  base_missing: "当前知识库不可用",
  unavailable: "当前笔记不可用",
};

const CITATION_STATUS_TONES: Record<string, string> = {
  same: "text-ok",
  changed: "text-warn",
  note_missing: "text-danger",
  base_missing: "text-danger",
  unavailable: "text-danger",
};

function textOr(value: unknown, fallback: string): string {
  return typeof value === "string" && value.trim() ? value : fallback;
}

function countOr(value: unknown, fallback = 0): number {
  return typeof value === "number" && Number.isFinite(value)
    ? Math.max(0, Math.floor(value))
    : fallback;
}

/** 按后端 `changes` 字段名去空、去重、保序；只认字符串，避免脏数据渲染成对象。 */
function normalizeChanges(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  const seen = new Set<string>();
  const fields: string[] = [];
  for (const item of value) {
    if (typeof item !== "string") continue;
    const field = item.trim();
    if (!field || seen.has(field)) continue;
    seen.add(field);
    fields.push(field);
  }
  return fields;
}

function changeFieldLabel(field: string): string {
  return CHANGE_FIELD_LABELS[field] ?? field;
}

/** sha256 只作指纹短前缀展示，不作为正文内容。 */
function shortFingerprint(value: unknown): string {
  const raw = typeof value === "string" ? value.trim() : "";
  return raw ? raw.slice(0, 8) : "—";
}

/** quote_present 三态：仅 true 表示当前仍能逐字找到原句；false / null 如实展示。 */
function quotePresence(value: unknown): { label: string; tone: string; raw: string } {
  if (value === true) {
    return { label: "当前仍能逐字找到原句", tone: "text-ok", raw: "true" };
  }
  if (value === false) {
    return { label: "当前笔记中找不到该原句", tone: "text-warn", raw: "false" };
  }
  return { label: "当前无法核对原句", tone: "text-ink-muted", raw: "null" };
}

function changeLabels(value: unknown): string[] {
  return normalizeChanges(value).map(changeFieldLabel);
}

/**
 * 单条保存时引用快照与当前笔记的对比卡片：
 * 快照字段（标题 / 目录 / 标题层级 / 原句 / 指纹）始终取问答时的值；
 * 当前笔记侧字段单独展示，且仅在 status=same 时显示“与当前笔记一致”。
 */
function SavedCitationCard({
  citation,
  position,
}: {
  citation: KnowledgeQaCitation;
  position: number;
}) {
  const status = typeof citation.status === "string" ? citation.status : "";
  const current = citation.current;
  const available = current?.available === true;
  // 防御：后端若把 same/changed 与 available=false 同时返回，不显示为通过或“有变化”，按不可用处理。
  const effectiveStatus =
    (status === "same" || status === "changed") && !available ? "unavailable" : status;
  const currentMessage = textOr(current?.message, "");
  const changes = changeLabels(citation.changes);
  const statusLabel =
    CITATION_STATUS_LABELS[effectiveStatus] ??
    (status ? `对比状态未知（${status}）` : "对比状态未知");
  const statusTone = CITATION_STATUS_TONES[effectiveStatus] ?? "text-ink-muted";
  const indexLabel = Number.isFinite(citation.index) ? citation.index : position + 1;
  const score =
    typeof citation.score === "number" && Number.isFinite(citation.score)
      ? citation.score.toFixed(4)
      : "";
  const quote = typeof citation.quote === "string" ? citation.quote : "";
  const snapshotTitle = textOr(citation.note_title, "未保存标题");
  const snapshotHeading = textOr(citation.heading, "无");
  const currentTitle = textOr(current?.note_title, "未返回标题");
  const currentFolder =
    current && typeof current.folder === "string" ? formatFolderLabel(current.folder) : "未返回目录";
  const presence = quotePresence(current?.quote_present);

  return (
    <li
      data-testid="qa-snapshot-citation"
      data-status={status || "unknown"}
      className="min-w-0 rounded-control border border-line bg-surface px-3 py-3"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <div className="flex min-w-0 flex-1 basis-[220px] items-start gap-2">
          <span className="mt-0.5 inline-flex h-[18px] min-w-[18px] shrink-0 items-center justify-center rounded-[5px] bg-accent-weak px-1 font-mono text-xs font-normal text-accent">
            {indexLabel}
          </span>
          <p className="min-w-0 flex-1 break-words text-xs leading-5 text-ink-muted">
            <span className="text-sm text-ink">快照引用 {indexLabel}</span>
            {score ? <span className="ml-2 font-mono text-[11px]">命中分 {score}</span> : null}
            {Number.isFinite(citation.chunk_index) ? (
              <span className="ml-2 font-mono text-[11px]">分块 #{citation.chunk_index}</span>
            ) : null}
          </p>
        </div>
        <span
          className={`inline-flex shrink-0 items-center rounded-control border border-line px-1.5 py-0.5 text-[11px] leading-5 ${statusTone}`}
        >
          {statusLabel}
        </span>
      </div>

      <dl className="mt-2 grid gap-x-4 gap-y-1.5 text-[11px] leading-5 sm:grid-cols-2">
        <div className="min-w-0">
          <dt className="text-ink-muted">快照标题（问答时）</dt>
          <dd className="wrap-anywhere text-ink">{snapshotTitle}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-ink-muted">快照目录（问答时）</dt>
          <dd className="wrap-anywhere text-ink">{formatFolderLabel(citation.folder)}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-ink-muted">标题层级（问答时）</dt>
          <dd className="wrap-anywhere text-ink">{snapshotHeading}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-ink-muted">快照指纹 / 字数（问答时）</dt>
          <dd className="break-all text-ink">
            <span className="font-mono">{shortFingerprint(citation.note_sha256)}</span>
            <span className="ml-1 text-ink-muted">· {countOr(citation.note_char_count, 0)} 字</span>
          </dd>
        </div>
      </dl>

      <div className="mt-2 border-t border-line pt-2">
        <p className="text-[11px] leading-5 text-ink-muted">快照原句（问答时）</p>
        {quote ? (
          <blockquote className="mt-1 whitespace-pre-wrap wrap-anywhere border-l-2 border-line pl-3 text-sm leading-6 text-ink">
            「{quote}」
          </blockquote>
        ) : (
          <p className="mt-1 text-[11px] leading-5 text-ink-muted">快照未保存原句。</p>
        )}
      </div>

      <div className="mt-2 border-t border-line pt-2">
        {effectiveStatus === "same" ? (
          <p className="wrap-anywhere text-xs leading-6 text-ink">
            <span className="text-ok">与当前笔记一致。</span>
            {currentMessage ? (
              <span className="ml-1 text-ink-muted">{currentMessage}</span>
            ) : null}
          </p>
        ) : effectiveStatus === "changed" ? (
          <>
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <h5 className="text-xs leading-6 text-ink">与当前笔记对比：有变化</h5>
              {changes.length > 0 ? (
                <ul aria-label="发生变化的字段" className="flex flex-wrap gap-1">
                  {changes.map((label) => (
                    <li
                      key={label}
                      className="rounded-control border border-line px-1.5 py-0.5 text-[11px] leading-5 text-warn"
                    >
                      {label}
                    </li>
                  ))}
                </ul>
              ) : (
                <span className="text-[11px] leading-5 text-ink-muted">
                  后端未列出具体变化项，请以当前笔记为准核对。
                </span>
              )}
            </div>
            <dl className="mt-2 grid gap-x-4 gap-y-1.5 text-[11px] leading-5 sm:grid-cols-2">
              <div className="min-w-0">
                <dt className="text-ink-muted">当前标题</dt>
                <dd className="wrap-anywhere text-ink">{currentTitle}</dd>
              </div>
              <div className="min-w-0">
                <dt className="text-ink-muted">当前目录</dt>
                <dd className="wrap-anywhere text-ink">{currentFolder}</dd>
              </div>
              <div className="min-w-0">
                <dt className="text-ink-muted">当前指纹 / 字数</dt>
                <dd className="break-all text-ink">
                  <span className="font-mono">{shortFingerprint(current?.note_sha256)}</span>
                  {typeof current?.note_char_count === "number" &&
                  Number.isFinite(current.note_char_count) ? (
                    <span className="ml-1 text-ink-muted">
                      · {countOr(current.note_char_count, 0)} 字
                    </span>
                  ) : null}
                </dd>
              </div>
              <div className="min-w-0">
                <dt className="text-ink-muted">当前能否逐字找到原句</dt>
                <dd className="wrap-anywhere leading-5">
                  <span className={presence.tone}>{presence.label}</span>
                  <span className="ml-1 font-mono text-ink-muted">
                    （quote_present={presence.raw}）
                  </span>
                </dd>
              </div>
            </dl>
            {currentMessage ? (
              <p className="mt-1.5 wrap-anywhere border-l-2 border-line pl-3 text-[11px] leading-5 text-ink-muted">
                {currentMessage}
              </p>
            ) : null}
          </>
        ) : effectiveStatus === "unavailable" ? (
          <p className="wrap-anywhere border-l-2 border-danger pl-3 text-xs leading-6 text-ink">
            <span className="text-danger">当前笔记不可用：</span>
            {currentMessage || "暂时无法核对当前笔记，未确认与快照一致。"}
          </p>
        ) : effectiveStatus === "note_missing" ? (
          <p className="wrap-anywhere border-l-2 border-danger pl-3 text-xs leading-6 text-ink">
            <span className="text-danger">当前找不到该笔记：</span>
            {currentMessage || "当前知识库中找不到这条引用对应的笔记（可能已重命名或移动）。"}
          </p>
        ) : effectiveStatus === "base_missing" ? (
          <p className="wrap-anywhere border-l-2 border-danger pl-3 text-xs leading-6 text-ink">
            <span className="text-danger">当前知识库不可用：</span>
            {currentMessage || "当前知识库不可用，暂时无法核对该引用。"}
          </p>
        ) : (
          <p className="wrap-anywhere border-l-2 border-line pl-3 text-xs leading-6 text-ink-muted">
            {status
              ? `对比状态未知（${status}），未确认与当前笔记一致。`
              : "未返回对比状态，未确认与当前笔记一致。"}
            {currentMessage ? ` ${currentMessage}` : ""}
          </p>
        )}
      </div>
    </li>
  );
}

export type KnowledgeQaSnapshotPanelProps = {
  /** 选中的问答记录 id（父组件按记录 id 作为 key，切换记录会重置本面板）。 */
  recordId: string;
  /** 当前知识库 id；详情归属不一致时不展示，避免串库。 */
  baseId: string;
  /** 删除该问答记录；失败时抛错，由本面板展示局部错误。成功后父组件会移除本面板。 */
  onDelete: (recordId: string) => Promise<void>;
};

/**
 * “问答引用快照”面板：按问答记录 id 读取保存的问题、回答、引用快照，
 * 并展示每条快照与当前笔记的对比结果。所有加载 / 错误 / 重试状态只在本区域内展示，
 * 不影响上方问答表单与内联回答；卸载或记录变化时作废在途响应。
 */
export default function KnowledgeQaSnapshotPanel({
  recordId,
  baseId,
  onDelete,
}: KnowledgeQaSnapshotPanelProps) {
  const headingId = useId();
  const normalizedId = (recordId ?? "").trim();

  const [data, setData] = useState<KnowledgeQaRecordDetail | null>(null);
  const [loading, setLoading] = useState(() => Boolean(normalizedId));
  const [error, setError] = useState("");
  const seqRef = useRef(0);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [exporting, setExporting] = useState<"" | "md" | "json">("");
  const [exportError, setExportError] = useState("");

  const load = useCallback(async () => {
    if (!normalizedId) return;
    const seq = seqRef.current + 1;
    seqRef.current = seq;
    setLoading(true);
    setError("");
    try {
      const detail = await getWorkspaceQaRecord(normalizedId);
      if (seqRef.current !== seq) return;
      // 防御：若返回的详情不属于当前知识库（切换 base 后的陈旧响应），不展示其快照。
      if (detail && detail.base_id && baseId && detail.base_id !== baseId) {
        setData(null);
        setError("这条问答记录不属于当前知识库，未显示其引用快照。");
        return;
      }
      setData(detail);
    } catch (cause) {
      if (seqRef.current !== seq) return;
      setError(qaRecordErrorText(cause, "读取问答引用快照失败，请稍后重试。"));
    } finally {
      if (seqRef.current === seq) setLoading(false);
    }
  }, [normalizedId, baseId]);

  useEffect(() => {
    // 切换记录（或知识库）时：作废在途响应、清空上一份快照，再自动读取一次。
    seqRef.current += 1;
    setData(null);
    setError("");
    setDeleteError("");
    setConfirmDelete(false);
    setDeleting(false);
    setExporting("");
    setExportError("");
    setLoading(Boolean(normalizedId));
    if (!normalizedId) return;
    void load();
    return () => {
      // 卸载或依赖变化后忽略陈旧响应。
      seqRef.current += 1;
    };
  }, [normalizedId, baseId, load]);

  async function confirmRemove() {
    if (!normalizedId || deleting) return;
    setDeleting(true);
    setDeleteError("");
    try {
      await onDelete(normalizedId);
      setDeleting(false);
    } catch (cause) {
      setDeleteError(qaRecordErrorText(cause, "删除问答记录失败，请稍后重试。"));
      setDeleting(false);
    }
  }

  async function exportRecord(format: "md" | "json") {
    if (!normalizedId || exporting) return;
    setExporting(format);
    setExportError("");
    try {
      await downloadWorkspaceQaRecordExport(normalizedId, format);
    } catch (cause) {
      setExportError(qaRecordErrorText(cause, "导出问答记录失败，请稍后重试。"));
    } finally {
      setExporting("");
    }
  }

  const citations = data && Array.isArray(data.citations) ? data.citations : [];
  const rawComparison = data && typeof data.comparison_status === "string" ? data.comparison_status : "";
  // 无引用时不可能“与当前笔记一致”，即使后端状态异常也不显示为通过。
  const comparisonKey = citations.length === 0 ? "no_citations" : rawComparison;
  const comparisonLabel =
    COMPARISON_LABELS[comparisonKey] ??
    (rawComparison ? `对比状态未知（${rawComparison}）` : "对比状态未知");
  const comparisonTone = COMPARISON_TONES[comparisonKey] ?? "text-ink-muted";
  const changedCount = data ? countOr(data.changed_count, 0) : 0;
  const missingCount = data ? countOr(data.missing_count, 0) : 0;
  const comparisonMessage = data ? textOr(data.comparison_message, "") : "";
  const answer = data && typeof data.answer === "string" ? data.answer : "";
  const errorPrefix = data ? "重新核对失败" : "读取问答引用快照失败";

  return (
    <section
      aria-labelledby={headingId}
      aria-busy={loading}
      data-testid="qa-snapshot-panel"
      data-record-id={normalizedId}
      data-status={rawComparison || "unknown"}
      className="mt-4 min-w-0 rounded-control border border-line bg-paper"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 border-b border-line px-3 py-3 sm:px-4">
        <div className="min-w-0 flex-1 basis-[220px]">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <h3 id={headingId} className="text-sm font-normal text-ink">
              问答引用快照
            </h3>
            {data ? (
              <span
                data-testid="qa-snapshot-status"
                data-status={comparisonKey}
                className={`inline-flex items-center rounded-control border border-line px-1.5 py-0.5 text-[11px] leading-5 ${comparisonTone}`}
              >
                {comparisonLabel}
              </span>
            ) : null}
          </div>
          <p className="mt-1 max-w-[78ch] text-[11px] leading-5 text-ink-muted">
            展示问答当时保存的回答与引用快照，并与当前笔记逐项对比；快照中的标题、目录、标题层级与原句保持问答时的内容。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            data-testid="qa-snapshot-recheck"
            onClick={() => void load()}
            disabled={loading || deleting || !normalizedId}
            aria-busy={loading}
            className="h-8 shrink-0 rounded-control border border-line bg-surface px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
          >
            {loading ? "核对中…" : "重新核对"}
          </button>
          {data ? (
            <>
              <button
                type="button"
                data-testid="qa-snapshot-export-md"
                onClick={() => void exportRecord("md")}
                disabled={exporting !== "" || deleting || loading}
                aria-busy={exporting === "md"}
                className="h-8 shrink-0 rounded-control border border-line bg-surface px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
              >
                {exporting === "md" ? "导出中…" : "导出 Markdown"}
              </button>
              <button
                type="button"
                data-testid="qa-snapshot-export-json"
                onClick={() => void exportRecord("json")}
                disabled={exporting !== "" || deleting || loading}
                aria-busy={exporting === "json"}
                className="h-8 shrink-0 rounded-control border border-line bg-surface px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
              >
                {exporting === "json" ? "导出中…" : "导出 JSON"}
              </button>
              <button
                type="button"
                data-testid="qa-snapshot-delete"
                onClick={() => {
                  setConfirmDelete(true);
                  setDeleteError("");
                }}
                disabled={deleting || confirmDelete}
                className="inline-flex h-8 shrink-0 items-center rounded-control border border-line bg-surface px-3 text-xs text-ink-muted transition-colors duration-150 hover:border-danger/40 hover:text-danger disabled:cursor-not-allowed disabled:opacity-40"
              >
                删除
              </button>
            </>
          ) : null}
        </div>
      </div>

      {exportError ? (
        <p
          role="alert"
          className="border-b border-line px-3 py-2 text-xs leading-6 text-danger sm:px-4"
        >
          导出失败：{exportError}
        </p>
      ) : null}

      {confirmDelete && data ? (
        <div
          role="group"
          aria-label="确认删除问答记录"
          className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2 border-b border-line bg-paper px-3 py-2.5 sm:px-4"
        >
          <div className="min-w-0 flex-1 basis-[220px]">
            <p className="wrap-anywhere text-xs leading-6 text-ink">
              确认删除这条问答记录？
              <span className="text-ink-muted">删除记录不会删除原始笔记。</span>
            </p>
            {deleteError ? (
              <p role="alert" className="mt-1 wrap-anywhere text-xs leading-6 text-danger">
                删除失败：{deleteError}
              </p>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              data-testid="qa-snapshot-delete-confirm"
              onClick={() => void confirmRemove()}
              disabled={deleting}
              className="inline-flex h-8 items-center rounded-control bg-ink px-3 text-xs text-paper transition-colors duration-150 hover:bg-danger disabled:cursor-not-allowed disabled:opacity-40"
            >
              {deleting ? "正在删除…" : deleteError ? "重试删除" : "确认删除"}
            </button>
            <button
              type="button"
              onClick={() => {
                setConfirmDelete(false);
                setDeleteError("");
              }}
              disabled={deleting}
              className="inline-flex h-8 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
            >
              取消
            </button>
          </div>
        </div>
      ) : null}

      <div className="px-3 py-3 text-xs sm:px-4">
        {loading && !data ? (
          <p role="status" className="leading-6 text-ink-muted">
            正在读取问答记录与引用快照…
          </p>
        ) : null}

        {error ? (
          <div
            role="alert"
            className="flex flex-wrap items-center gap-x-3 gap-y-1 border-l-2 border-danger pl-3 text-xs leading-6 text-danger"
          >
            <span className="min-w-0 wrap-anywhere">
              {errorPrefix}：{error}
            </span>
            <button
              type="button"
              onClick={() => void load()}
              disabled={loading}
              className="shrink-0 text-xs text-ink underline underline-offset-4 hover:text-ink-muted disabled:opacity-40"
            >
              {loading ? "重试中…" : "重试"}
            </button>
          </div>
        ) : null}

        {loading && data ? (
          <p role="status" className="mb-2 text-[11px] leading-5 text-ink-muted">
            正在重新核对问答引用快照…
          </p>
        ) : null}

        {!data && !loading && !error ? (
          <p className="leading-6 text-ink-muted">尚未读取到问答引用快照。</p>
        ) : null}

        {data ? (
          <div className="space-y-4">
            <div>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] leading-5 text-ink-muted">
                {data.base_name ? <span>知识库：{data.base_name}</span> : null}
                <span>
                  提问时间：
                  <ClientTimestamp value={data.created_at} />
                </span>
                <span>状态：{qaRecordStatusLabel(data.status)}</span>
                <span>引用 {citations.length} 条</span>
              </div>

              <h4 className="mt-3 text-xs text-ink-muted">保存的问题</h4>
              <p
                data-testid="qa-saved-question"
                className="mt-1 whitespace-pre-wrap wrap-anywhere text-sm leading-7 text-ink"
              >
                {textOr(data.question, "（未保存问题内容）")}
              </p>

              <h4 className="mt-3 text-xs text-ink-muted">保存的回答</h4>
              {answer.trim() ? (
                <p
                  data-testid="qa-saved-answer"
                  className="mt-1 whitespace-pre-wrap wrap-anywhere text-sm leading-7 text-ink"
                >
                  {answer}
                </p>
              ) : (
                <p className="mt-1 text-xs leading-6 text-ink-muted">本次问答未保存回答内容。</p>
              )}

              <p className="mt-2 break-words font-mono text-[12px] leading-6 text-ink-muted">
                engine={data.engine || "—"} · prompt_version={data.prompt_version || "—"}
                {data.model ? ` · model=${data.model}` : " · model=（未调用）"}
              </p>
              <p className="mt-0.5 text-[11px] leading-5 text-ink-muted">
                检索命中 {countOr(data.retrieved_count, 0)} 段 · top_k={countOr(data.top_k, 0)}
              </p>
              {data.degraded_reason ? (
                <p
                  data-testid="qa-saved-degraded"
                  className="mt-1 wrap-anywhere text-xs leading-6 text-ink-muted"
                >
                  {data.degraded_reason}
                </p>
              ) : null}
            </div>

            <div className="border-t border-line pt-3">
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <h4 className="text-xs text-ink-muted">总体对比</h4>
                <span
                  data-testid="qa-snapshot-counts"
                  data-changed-count={changedCount}
                  data-missing-count={missingCount}
                  className="font-mono text-[11px] leading-5 text-ink-muted"
                >
                  有变化 {changedCount} 条 · 缺失或不可用 {missingCount} 条 · 共 {citations.length} 条引用
                </span>
              </div>
              {comparisonMessage ? (
                <p
                  data-testid="qa-comparison-message"
                  className="mt-1.5 wrap-anywhere border-l-2 border-line pl-3 text-xs leading-6 text-ink"
                >
                  {comparisonMessage}
                </p>
              ) : null}

              {citations.length === 0 ? (
                <div
                  data-testid="qa-no-citations"
                  className="mt-2 rounded-control border border-dashed border-line px-3 py-3"
                >
                  <p className="text-xs leading-6 text-ink">本次问答未产生引用快照。</p>
                  <p className="mt-1 text-[11px] leading-5 text-ink-muted">
                    本次回答没有引用任何笔记片段，因此没有可对比的引用快照（无命中 / 依据不足的问答也会保存记录）。
                  </p>
                </div>
              ) : null}
            </div>

            {citations.length > 0 ? (
              <div>
                <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                  <h4 className="text-xs text-ink-muted">保存的引用快照与当前笔记对比</h4>
                  <span className="font-mono text-[11px] leading-5 text-ink-muted">
                    共 {citations.length} 条
                  </span>
                </div>
                <p className="mt-1 max-w-[78ch] text-[11px] leading-5 text-ink-muted">
                  每条先展示问答时的引用快照，再展示与当前笔记的对比；“笔记有变化”“当前找不到该笔记”“当前知识库不可用”均不视为通过。
                </p>
                <ol className="mt-2 space-y-2" data-testid="qa-snapshot-citations">
                  {citations.map((citation, index) => (
                    <SavedCitationCard
                      key={`${citation.index}-${citation.note_id}-${citation.chunk_index}-${index}`}
                      citation={citation}
                      position={index}
                    />
                  ))}
                </ol>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}
