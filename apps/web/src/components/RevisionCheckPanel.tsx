"use client";

import Link from "next/link";
import { useEffect, useId, useRef, useState } from "react";

import {
  ApiError,
  amendRevisionCheck,
  clearRevisionDisposition,
  confirmRevisionCheck,
  createReview,
  createRevisionCheck,
  getRevisionCheck,
  listRevisionChecks,
  saveRevisionDisposition,
  uploadDocument,
} from "@/lib/api";
import type {
  RevisionCheck,
  RevisionCheckAmendment,
  RevisionCheckConfirmation,
  RevisionConfirmationDecision,
  RevisionDispositionDecision,
  RevisionDispositionSummary,
  RevisionEvidenceFinding,
  RevisionFindingDisposition,
  RevisionOldFindingResult,
} from "@/lib/types";

/** 与文档审查页上传 accept 保持一致。 */
const REVISION_FILE_ACCEPT = ".pdf,.docx,.txt,.md,.markdown";
/** 等待修订稿审查时的轮询间隔与自动轮询上限（约 3 分钟）。 */
const POLL_INTERVAL_MS = 2000;
const POLL_TIMEOUT_MS = 3 * 60 * 1000;

const SEVERITY_LABEL: Record<string, string> = { high: "高", medium: "中", low: "低" };
const SEVERITY_COLOR: Record<string, string> = {
  high: "text-danger",
  medium: "text-warn",
  low: "text-ink-muted",
};
const ORIGINAL_STATUS_LABEL: Record<string, string> = {
  pending: "待复核",
  accepted: "已采纳",
  rejected: "已驳回",
};
const ORIGINAL_STATUS_COLOR: Record<string, string> = {
  pending: "text-ink-muted",
  accepted: "text-ok",
  rejected: "text-ink-muted",
};
const OUTCOME_LABEL_FALLBACK: Record<string, string> = {
  still_present: "仍需处理（新稿再次命中）",
  possibly_resolved: "未再次命中（可能已解决或材料不足，需人工确认）",
  rule_unavailable: "旧规则不可用（无法确认）",
};
// 复查结论偏中性：未再次命中并不等于已解决，不用“成功/通过”色。
const OUTCOME_COLOR: Record<string, string> = {
  still_present: "text-warn",
  possibly_resolved: "text-ink",
  rule_unavailable: "text-ink-muted",
};

/** 人工确认与逐项处置共用的结论选项（标签与后端 decision_label 保持一致）。 */
const CONFIRM_DECISION_OPTIONS: ReadonlyArray<{
  value: RevisionConfirmationDecision;
  label: string;
}> = [
  { value: "resolved", label: "确认已整改" },
  { value: "still_open", label: "仍需处理" },
  { value: "insufficient", label: "材料不足，无法确认" },
];
const CONFIRM_DECISION_LABEL: Record<RevisionConfirmationDecision, string> = {
  resolved: "确认已整改",
  still_open: "仍需处理",
  insufficient: "材料不足，无法确认",
};
/** 与后端一致的意见上限；JS 长度按 UTF-16 计数，只会更严格。 */
const CONFIRM_NOTE_MAX = 2000;
/** 与后端一致的更正理由上限；理由必填，JS 长度只会更严格。 */
const AMEND_REASON_MAX = 500;
/** 逐项处置备注上限；备注可选，后端会 strip，JS 长度只会更严格。 */
const DISPOSITION_NOTE_MAX = 1000;
const CONFIRM_SCOPE_NOTE =
  "人工确认仅记录复查结论并写入之后的审查报告；不会自动提交复验、验收或更改整改任务状态，任务状态仍通过现有流程人工操作。逐项处置与整单确认均只记录复查结论，不会自动更改任务状态或验收；未保存的逐项处置草稿不会随整单确认自动保存，如需保留请先逐项保存。";
const CONFIRM_SAVED_NOTICE =
  "人工确认已保存。确认记录会进入之后的审查报告；不会自动提交复验、验收或更改整改任务状态，任务状态仍通过现有流程人工操作。";
const AMEND_SAVED_NOTICE =
  "已追加更正记录并更新当前有效确认。之后的审查报告将使用最新确认并附上更正记录；已冻结的历史报告不会回溯改写。";

type FlowPhase = "" | "uploading" | "review" | "check";

const PHASE_MESSAGE: Record<Exclude<FlowPhase, "">, string> = {
  uploading: "正在上传并解析修订稿…",
  review: "正在生成修订稿审查…",
  check: "正在创建复查记录…",
};

const PHASE_BUTTON_LABEL: Record<Exclude<FlowPhase, "">, string> = {
  uploading: "正在上传并解析…",
  review: "正在生成修订稿审查…",
  check: "正在创建复查记录…",
};

type CreatedReview = { id: string; filename: string };

function formatDateTime(value: string | null | undefined): string {
  const raw = (value ?? "").trim();
  if (!raw) return "—";
  // 兼容不带时区的 UTC 时间串（SQLite naive UTC），避免按本地时间误读。
  const normalized = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw) ? raw : `${raw}Z`;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof ApiError && err.message ? err.message : fallback;
}

function displayText(value: string | null | undefined, fallback = "—"): string {
  const trimmed = (value ?? "").trim();
  return trimmed || fallback;
}

/** 优先展示服务端标签；缺失时按固定映射回退，未知决策保留原值。 */
function confirmationDecisionText(confirmation: RevisionCheckConfirmation): string {
  const provided = (confirmation.decision_label ?? "").trim();
  if (provided) return provided;
  return (
    CONFIRM_DECISION_LABEL[confirmation.decision] ??
    displayText(confirmation.decision, "未记录")
  );
}

/** 保存人工确认失败文案：403/409 保留服务端可读原因，其余不泄露堆栈。 */
function confirmErrorMessage(err: unknown): string {
  if (!(err instanceof ApiError)) {
    return "保存人工确认失败，请检查网络后重试；本次确认尚未保存。";
  }
  const detail = (err.message ?? "").trim();
  if (err.status === 403) {
    return `无权保存人工确认（需要 review:write 和 workflow:write 权限）：${
      detail || "请求被拒绝"
    }`;
  }
  if (err.status === 409) {
    return `无法保存人工确认：${
      detail || "当前复查状态不允许确认，或该复查已被确认。"
    }`;
  }
  if (err.status === 404) {
    return `保存人工确认失败：${detail || "复查记录不存在或已不可访问。"}`;
  }
  return `保存人工确认失败：${detail || "请稍后重试；本次确认尚未保存。"}`;
}

/** 更正经整单确认失败文案：403/409 保留服务端可读原因，其余不泄露堆栈。 */
function amendErrorMessage(err: unknown): string {
  if (!(err instanceof ApiError)) {
    return "提交确认更正失败，请检查网络后重试；本次更正尚未保存。";
  }
  const detail = (err.message ?? "").trim();
  if (err.status === 403) {
    return `无权更正人工确认（需要 review:write 和 workflow:write 权限）：${
      detail || "请求被拒绝"
    }`;
  }
  if (err.status === 409) {
    return `无法更正人工确认：${
      detail || "该复查尚未确认、修订稿审查未完成或已失败。"
    }`;
  }
  if (err.status === 404) {
    return `提交确认更正失败：${detail || "复查记录不存在或已不可访问。"}`;
  }
  return `提交确认更正失败：${detail || "请稍后重试；本次更正尚未保存。"}`;
}

type DispositionAction = "save" | "clear";

/** 单行逐项处置的草稿/忙碌/提示；数组按 finding_id 隔离，避免互相覆盖。 */
type DispositionRowState = {
  decision?: RevisionDispositionDecision | "";
  note?: string;
  pending?: "" | DispositionAction;
  error?: string;
  notice?: string;
};

/** 逐项处置优先展示服务端标签；缺失时按固定映射回退，未知决策保留原值。 */
function dispositionDecisionText(disposition: RevisionFindingDisposition): string {
  const provided = (disposition.decision_label ?? "").trim();
  if (provided) return provided;
  return (
    CONFIRM_DECISION_LABEL[disposition.decision] ??
    displayText(disposition.decision, "未记录")
  );
}

/** 逐项处置失败文案：403/409/404 保留服务端可读原因，其余不泄露堆栈。 */
function dispositionErrorMessage(err: unknown, action: DispositionAction): string {
  const actionLabel = action === "save" ? "保存逐项处置" : "清除逐项处置";
  if (!(err instanceof ApiError)) {
    return `${actionLabel}失败，请检查网络后重试；本次${
      action === "save" ? "处置尚未保存" : "清除尚未生效"
    }。`;
  }
  const detail = (err.message ?? "").trim();
  if (err.status === 403) {
    return `无权${actionLabel}：${detail || "请求被拒绝，请确认是否具备复查结论的写入权限。"}`;
  }
  if (err.status === 409) {
    return `无法${actionLabel}：${
      detail || "当前复查状态不允许修改逐项处置，或该复查已完成整单确认。"
    }`;
  }
  if (err.status === 404) {
    return `${actionLabel}失败：${detail || "复查记录或该原问题不存在，或已不可访问。"}`;
  }
  return `${actionLabel}失败：${detail || "请稍后重试；本次修改尚未保存。"}`;
}

/** 逐项处置汇总：优先使用后端 disposition_summary，缺失时按已保存项回退计算。 */
function resolveDispositionSummary(
  check: RevisionCheck | null,
  oldFindings: RevisionOldFindingResult[],
): RevisionDispositionSummary {
  const provided = check?.disposition_summary;
  if (
    provided &&
    [
      provided.total,
      provided.resolved,
      provided.still_open,
      provided.insufficient,
      provided.undisposed,
    ].every((value) => typeof value === "number" && Number.isFinite(value))
  ) {
    return provided;
  }
  const savedById = new Map<string, RevisionFindingDisposition>();
  for (const disposition of check?.dispositions ?? []) {
    if (disposition?.finding_id) savedById.set(disposition.finding_id, disposition);
  }
  let resolved = 0;
  let stillOpen = 0;
  let insufficient = 0;
  let disposed = 0;
  for (const item of oldFindings) {
    const findingId = item.original.finding_id ?? "";
    const saved = findingId ? savedById.get(findingId) : undefined;
    if (!saved) continue;
    disposed += 1;
    if (saved.decision === "resolved") resolved += 1;
    else if (saved.decision === "still_open") stillOpen += 1;
    else if (saved.decision === "insufficient") insufficient += 1;
  }
  const total = oldFindings.length;
  return {
    total,
    resolved,
    still_open: stillOpen,
    insufficient,
    undisposed: Math.max(total - disposed, 0),
  };
}

/** 草稿是否与已保存处置不同（无保存项时：选了结论或填了备注即视为有草稿）。 */
function isDispositionDraftDirty(
  saved: RevisionFindingDisposition | undefined,
  decision: RevisionDispositionDecision | "",
  note: string,
): boolean {
  return decision !== (saved?.decision ?? "") || note !== (saved?.note ?? "");
}

/** 已保存的逐项处置明细：保存提示与整单确认后的只读展示共用，字段与时间格式保持一致。 */
function DispositionSavedDetail({
  disposition,
}: {
  disposition: RevisionFindingDisposition;
}) {
  const note = (disposition.note ?? "").trim();
  return (
    <div className="mt-2 min-w-0 rounded-control border border-line bg-paper px-2.5 py-2 text-xs leading-6">
      <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="text-ink-muted">处置结论：</span>
        <span className="rounded-control border border-line bg-surface px-1.5 py-0.5 text-[11px] leading-5 text-ink">
          {dispositionDecisionText(disposition)}
        </span>
      </p>
      <div className="mt-1.5 min-w-0">
        <p className="text-[11px] leading-5 text-ink-muted">备注</p>
        <p className="mt-0.5 wrap-anywhere whitespace-pre-wrap text-ink">
          {note || "未填写"}
        </p>
      </div>
      <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[11px] leading-5 text-ink-muted">
        <span className="wrap-anywhere">
          处置人：{displayText(disposition.decided_by, "未记录")}
        </span>
        <span>
          处置时间：
          <time dateTime={disposition.decided_at || undefined}>
            {formatDateTime(disposition.decided_at)}
          </time>
        </span>
      </div>
    </div>
  );
}

function OldFindingCard({
  item,
  index,
  findingId,
  editable,
  confirmationLocked,
  savedDisposition,
  decision,
  note,
  pending,
  actionsDisabled,
  dirty,
  dispositionError,
  dispositionNotice,
  onDecisionChange,
  onNoteChange,
  onSave,
  onClear,
}: {
  item: RevisionOldFindingResult;
  index: number;
  findingId: string;
  editable: boolean;
  confirmationLocked: boolean;
  savedDisposition: RevisionFindingDisposition | undefined;
  decision: RevisionDispositionDecision | "";
  note: string;
  pending: "" | DispositionAction;
  actionsDisabled: boolean;
  dirty: boolean;
  dispositionError: string;
  dispositionNotice: string;
  onDecisionChange: (decision: RevisionDispositionDecision) => void;
  onNoteChange: (note: string) => void;
  onSave: () => void;
  onClear: () => void;
}) {
  const decisionGroupName = useId();
  const noteId = useId();
  const noteHintId = useId();
  const saveHintId = useId();
  const original = item.original;
  const matched = item.matched;
  const statusLabel = ORIGINAL_STATUS_LABEL[original.status] ?? displayText(original.status, "未记录");
  const statusColor = ORIGINAL_STATUS_COLOR[original.status] ?? "text-ink-muted";
  const outcomeLabel = displayText(
    item.outcome_label,
    OUTCOME_LABEL_FALLBACK[item.outcome] ?? displayText(item.outcome, "未记录"),
  );
  const outcomeColor = OUTCOME_COLOR[item.outcome] ?? "text-ink";
  const decisionNote = (original.decision_note ?? "").trim();
  const originalQuote = (original.evidence_quote ?? "").trim();
  const hasFindingId = findingId.trim().length > 0;
  const busy = pending !== "";
  const controlsDisabled = busy || actionsDisabled;
  const noteTooLong = note.length > DISPOSITION_NOTE_MAX;
  const saveDisabled =
    controlsDisabled || !hasFindingId || !decision || noteTooLong;
  let saveDisabledReason = "";
  if (!busy && hasFindingId) {
    if (actionsDisabled) {
      saveDisabledReason = "当前暂不能修改逐项处置；请等待进行中的操作完成。";
    } else if (!decision) {
      saveDisabledReason = "请先选择处置结论后再保存。";
    } else if (noteTooLong) {
      saveDisabledReason = `处置备注最多 ${DISPOSITION_NOTE_MAX} 字，请精简后再保存。`;
    }
  }

  return (
    <li className="min-w-0 border border-line rounded-control bg-surface px-3 py-2.5">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-xs">
        <span className="font-mono text-ink-muted">{index + 1}.</span>
        <span className="wrap-anywhere text-ink">
          {displayText(original.rule_name, displayText(original.rule_id, "未命名规则"))}
        </span>
        <span className="wrap-anywhere font-mono text-[11px] text-ink-muted">
          {displayText(original.rule_id)}
        </span>
        <span
          className={`text-[11px] leading-5 ${
            SEVERITY_COLOR[original.severity] ?? "text-ink-muted"
          }`}
        >
          严重度 {SEVERITY_LABEL[original.severity] ?? displayText(original.severity, "未记录")}
        </span>
        {original.is_task_finding ? (
          <span className="rounded-control border border-line bg-accent-weak px-1.5 py-0.5 text-[11px] leading-5 text-ink">
            本任务对应问题
          </span>
        ) : null}
      </div>

      <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[11px] leading-5 text-ink-muted">
        <span>
          原复核状态：<span className={statusColor}>{statusLabel}</span>
        </span>
        {decisionNote ? (
          <span className="wrap-anywhere basis-full">复核意见：{decisionNote}</span>
        ) : (
          <span>复核意见：未填写</span>
        )}
      </div>

      <div className="mt-2 text-xs leading-6">
        <p className="text-[11px] leading-5 text-ink-muted">
          原证据
          {typeof original.segment_index === "number"
            ? ` · 片段序号 ${original.segment_index}`
            : ""}
        </p>
        <p className="wrap-anywhere whitespace-pre-wrap text-ink">
          {originalQuote || <span className="text-ink-muted">未记录原文证据</span>}
        </p>
      </div>

      {matched ? (
        <div className="mt-2 border-l-2 border-line pl-2 text-xs leading-6">
          <p className="text-[11px] leading-5 text-ink-muted">
            新稿证据
            {typeof matched.segment_index === "number"
              ? ` · 片段序号 ${matched.segment_index}`
              : ""}
          </p>
          <p className="wrap-anywhere whitespace-pre-wrap text-ink">
            {(matched.evidence_quote ?? "").trim() || (
              <span className="text-ink-muted">新稿再次命中，但未记录原文证据</span>
            )}
          </p>
        </div>
      ) : null}

      <div className="mt-2 border-t border-line pt-2 text-xs leading-6">
        <p className={`wrap-anywhere ${outcomeColor}`}>复查结论：{outcomeLabel}</p>
        {(item.note ?? "").trim() ? (
          <p className="wrap-anywhere text-ink-muted">{item.note}</p>
        ) : null}
      </div>

      {!hasFindingId ? (
        <div className="mt-2 border-t border-line pt-2 text-xs leading-6">
          <p className="text-[11px] leading-5 text-ink-muted">逐项人工处置</p>
          <p className="mt-1 text-ink-muted">
            该原问题缺少问题标识，暂无法记录逐项处置。
          </p>
        </div>
      ) : editable ? (
        <form
          data-testid="revision-disposition-form"
          aria-busy={busy}
          className="mt-2 min-w-0 border-t border-line pt-2"
          onSubmit={(event) => {
            event.preventDefault();
            onSave();
          }}
        >
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <span className="text-[11px] leading-5 text-ink-muted">
              逐项人工处置
            </span>
            {dirty ? (
              <span className="rounded-control border border-line bg-paper px-1.5 py-0.5 text-[11px] leading-5 text-warn">
                有未保存修改
              </span>
            ) : (
              <span className="text-[11px] leading-5 text-ink-muted">
                保存/清除仅记录本项复查结论，不改任务状态
              </span>
            )}
          </div>

          {savedDisposition ? (
            <div data-testid="revision-disposition-saved" className="min-w-0">
              <DispositionSavedDetail disposition={savedDisposition} />
              <p className="mt-1 wrap-anywhere text-[11px] leading-5 text-ink-muted">
                已保存的处置可再次修改（保存将更新原处置），也可清除处置。
              </p>
            </div>
          ) : null}

          <fieldset
            data-testid="revision-disposition-decision"
            disabled={controlsDisabled}
            className="mt-2 min-w-0"
          >
            <legend className="text-[11px] leading-5 text-ink-muted">
              处置结论（三选一，必选）
            </legend>
            <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1.5">
              {CONFIRM_DECISION_OPTIONS.map((option) => (
                <label
                  key={option.value}
                  className="flex items-center gap-1.5 text-xs leading-6 text-ink"
                >
                  <input
                    type="radio"
                    name={decisionGroupName}
                    value={option.value}
                    checked={decision === option.value}
                    onChange={() => onDecisionChange(option.value)}
                    data-testid={`revision-disposition-decision-${option.value}`}
                    className="h-3.5 w-3.5 shrink-0 accent-[var(--ink)] disabled:opacity-40"
                  />
                  <span className="wrap-anywhere">{option.label}</span>
                </label>
              ))}
            </div>

            <label
              htmlFor={noteId}
              className="mt-3 flex flex-col gap-1 text-xs text-ink-muted"
            >
              处置备注（可选，最多 {DISPOSITION_NOTE_MAX} 字）
              <textarea
                id={noteId}
                data-testid="revision-disposition-note"
                value={note}
                onChange={(event) => onNoteChange(event.target.value)}
                rows={2}
                maxLength={DISPOSITION_NOTE_MAX}
                disabled={controlsDisabled}
                aria-describedby={noteHintId}
                placeholder="可补充判断依据或仍需补充的材料（可选）。"
                className="w-full min-w-0 resize-y border border-line rounded-control bg-surface px-3 py-2 text-sm leading-6 text-ink outline-none focus:border-ink disabled:opacity-40"
              />
            </label>
            <p
              id={noteHintId}
              className="mt-1 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 text-[11px] leading-5 text-ink-muted"
            >
              <span>备注可选，保存时会去除首尾空白。</span>
              <span
                className={`font-mono ${noteTooLong ? "text-danger" : "text-ink-muted"}`}
              >
                {note.length} / {DISPOSITION_NOTE_MAX}
              </span>
            </p>

            {busy ? (
              <p
                role="status"
                className="mt-2 border-l-2 border-line pl-3 text-xs leading-6 text-ink-muted"
              >
                {pending === "save"
                  ? "正在保存逐项处置，请稍候…"
                  : "正在清除逐项处置，请稍候…"}
              </p>
            ) : null}

            {dispositionError ? (
              <p
                role="alert"
                className="mt-2 wrap-anywhere border-l-2 border-danger pl-3 text-xs leading-6 text-danger"
              >
                {dispositionError}
              </p>
            ) : null}

            {dispositionNotice && !busy ? (
              <p
                role="status"
                className="mt-2 wrap-anywhere border-l-2 border-ok pl-3 text-xs leading-6 text-ok"
              >
                {dispositionNotice}
              </p>
            ) : null}

            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2">
              <button
                type="submit"
                data-testid="revision-disposition-save"
                disabled={saveDisabled}
                aria-busy={pending === "save"}
                aria-describedby={saveDisabledReason ? saveHintId : undefined}
                className="h-8 shrink-0 rounded-control border border-line bg-surface px-3 text-xs text-ink transition-colors hover:border-ink disabled:opacity-40"
              >
                {pending === "save"
                  ? "正在保存…"
                  : savedDisposition
                    ? "更新处置"
                    : "保存处置"}
              </button>
              {savedDisposition ? (
                <button
                  type="button"
                  data-testid="revision-disposition-clear"
                  onClick={onClear}
                  disabled={controlsDisabled}
                  aria-busy={pending === "clear"}
                  className="h-8 shrink-0 rounded-control border border-line bg-surface px-3 text-xs text-ink transition-colors hover:border-ink disabled:opacity-40"
                >
                  {pending === "clear" ? "正在清除…" : "清除处置"}
                </button>
              ) : null}
              {saveDisabledReason ? (
                <span
                  id={saveHintId}
                  className="wrap-anywhere text-[11px] leading-5 text-ink-muted"
                >
                  {saveDisabledReason}
                </span>
              ) : null}
            </div>
          </fieldset>
        </form>
      ) : (
        <div
          data-testid="revision-disposition-readonly"
          className="mt-2 min-w-0 border-t border-line pt-2 text-xs leading-6"
        >
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <span className="text-[11px] leading-5 text-ink-muted">
              逐项人工处置（只读）
            </span>
            <span className="text-[11px] leading-5 text-ink-muted">
              {confirmationLocked
                ? "整单已确认，不可再修改或清除"
                : "当前复查状态不可修改逐项处置"}
            </span>
          </div>
          {savedDisposition ? (
            <>
              <DispositionSavedDetail disposition={savedDisposition} />
              <p className="mt-1 wrap-anywhere text-[11px] leading-5 text-ink-muted">
                {confirmationLocked
                  ? "整单确认后逐项处置已锁定为只读，不可再保存或清除。"
                  : "当前状态不可修改；以上为已保存的逐项处置结果。"}
              </p>
            </>
          ) : (
            <p className="mt-2 wrap-anywhere rounded-control border border-line bg-paper px-2.5 py-2 text-ink-muted">
              {confirmationLocked
                ? "整单确认前未保存本项逐项处置；整单已确认，逐项处置只读，不可再添加或修改。"
                : "未保存逐项处置；当前状态不可添加或修改。"}
            </p>
          )}
        </div>
      )}
    </li>
  );
}

function NewFindingCard({
  finding,
  index,
}: {
  finding: RevisionEvidenceFinding;
  index: number;
}) {
  const basis = [finding.law, finding.article]
    .map((part) => (part ?? "").trim())
    .filter(Boolean)
    .join(" ");
  const quote = (finding.evidence_quote ?? "").trim();

  return (
    <li className="min-w-0 border border-line rounded-control bg-surface px-3 py-2.5 text-xs leading-6">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
        <span className="font-mono text-ink-muted">{index + 1}.</span>
        <span className="wrap-anywhere text-ink">
          {displayText(finding.rule_name, displayText(finding.rule_id, "未命名规则"))}
        </span>
        <span className="wrap-anywhere font-mono text-[11px] text-ink-muted">
          {displayText(finding.rule_id)}
        </span>
        <span
          className={`text-[11px] leading-5 ${
            SEVERITY_COLOR[finding.severity] ?? "text-ink-muted"
          }`}
        >
          严重度 {SEVERITY_LABEL[finding.severity] ?? displayText(finding.severity, "未记录")}
        </span>
      </div>
      <p className="mt-1 wrap-anywhere text-[11px] leading-5 text-ink-muted">
        {basis || "未记录依据"}
      </p>
      <div className="mt-2">
        <p className="text-[11px] leading-5 text-ink-muted">
          新稿证据
          {typeof finding.segment_index === "number"
            ? ` · 片段序号 ${finding.segment_index}`
            : ""}
        </p>
        <p className="wrap-anywhere whitespace-pre-wrap text-ink">
          {quote || <span className="text-ink-muted">未记录原文证据</span>}
        </p>
      </div>
    </li>
  );
}

type RevisionCheckPanelProps = {
  taskId: string;
  source: string;
  sourceId: string;
};

/**
 * 整改任务详情内的“修订稿复查”面板。
 * 流程：上传修订稿（uploadDocument）→ 解析成功且有文本才 createReview → createRevisionCheck → 轮询。
 * 复查 ready 且比较结果存在时可保存一次性人工确认（confirmRevisionCheck，仅写复查记录并进入之后的审查报告）。
 * 同一条件下可对每个旧问题逐项保存/清除人工处置（saveRevisionDisposition / clearRevisionDisposition）；
 * 整单确认后逐项处置转为只读，未保存草稿不会自动保存，切换复查记录或卸载时忽略陈旧响应。
 * 面板不调用任何整改任务状态流转/结案/验收/PATCH 接口。
 * 父组件以 task.id 作为 key 挂载本组件；切换任务或卸载时清理轮询并忽略陈旧响应。
 */
export default function RevisionCheckPanel({
  taskId,
  source,
  sourceId,
}: RevisionCheckPanelProps) {
  const headingId = useId();
  const descriptionId = useId();
  const fileId = useId();
  const fileHintId = useId();
  const confirmHeadingId = useId();
  const confirmDecisionId = useId();
  const confirmNoteId = useId();
  const confirmNoteHintId = useId();
  const confirmHintId = useId();
  const amendDecisionId = useId();
  const amendNoteId = useId();
  const amendReasonId = useId();
  const amendHintId = useId();

  // 仅由审查结论生成的整改任务支持复查；其它来源只显示说明，不发请求。
  const supported = source === "review" && sourceId.trim().length > 0;

  const [check, setCheck] = useState<RevisionCheck | null>(null);
  const [loadLoading, setLoadLoading] = useState(supported);
  const [loadError, setLoadError] = useState("");
  const [reloadToken, setReloadToken] = useState(0);

  const [file, setFile] = useState<File | null>(null);
  const [fileInputKey, setFileInputKey] = useState(0);
  const [phase, setPhase] = useState<FlowPhase>("");
  const [flowError, setFlowError] = useState("");
  // createReview 已成功但 createRevisionCheck 失败时保留新审查，便于展示链接与重试。
  const [createdReview, setCreatedReview] = useState<CreatedReview | null>(null);

  const [pollTimedOut, setPollTimedOut] = useState(false);
  const [pollError, setPollError] = useState("");
  const [pollRetryToken, setPollRetryToken] = useState(0);

  // 人工确认表单：初始未选择结论，意见必填；保存后由 check.confirmation 驱动只读展示。
  const [confirmDecision, setConfirmDecision] = useState<
    RevisionConfirmationDecision | ""
  >("");
  const [confirmNote, setConfirmNote] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [confirmError, setConfirmError] = useState("");
  const [confirmNotice, setConfirmNotice] = useState("");
  // 整单确认成功时，若仍有未保存的逐项草稿，追加一条独立的提示（不改既有成功文案）。
  const [confirmDraftNotice, setConfirmDraftNotice] = useState("");

  // 更正经整单确认：已确认后追加更正记录（必须填写理由），表单独立于初始确认表单。
  const [amendDecision, setAmendDecision] = useState<
    RevisionConfirmationDecision | ""
  >("");
  const [amendNote, setAmendNote] = useState("");
  const [amendReason, setAmendReason] = useState("");
  const [amending, setAmending] = useState(false);
  const [amendError, setAmendError] = useState("");
  const [amendNotice, setAmendNotice] = useState("");

  // 逐项处置：草稿/忙碌/错误按 finding_id 独立保存，不写入整单确认表单，避免互相覆盖。
  const [dispositionRows, setDispositionRows] = useState<
    Record<string, DispositionRowState>
  >({});

  // 同步闸门：同一 tick 内的重复点击也不能启动第二个流程。
  const flowBusyRef = useRef(false);
  // 流程序号：卸载/切任务（组件重挂载）后令牌失效，在途步骤不再更新状态或继续调用接口。
  const flowSeqRef = useRef(0);
  // 人工确认的同步闸门与请求序号：防连点，卸载/切换复查记录后忽略陈旧响应。
  const confirmBusyRef = useRef(false);
  const confirmSeqRef = useRef(0);
  // 逐项处置的同步闸门、串行队列与 epoch：同一行防重复提交；切换复查记录/卸载后丢弃陈旧响应。
  const dispositionEpochRef = useRef(0);
  const dispositionQueueRef = useRef<Promise<void>>(Promise.resolve());
  const dispositionPendingRef = useRef<Record<string, DispositionAction>>({});

  useEffect(
    () => () => {
      flowSeqRef.current += 1;
      confirmSeqRef.current += 1;
      dispositionEpochRef.current += 1;
      dispositionQueueRef.current = Promise.resolve();
      dispositionPendingRef.current = {};
    },
    [],
  );

  // 进入任务时读取最近一次复查（新→旧第 1 条）。
  useEffect(() => {
    if (!supported) {
      setLoadLoading(false);
      setLoadError("");
      return;
    }
    let active = true;
    setLoadLoading(true);
    setLoadError("");
    listRevisionChecks(taskId, 1)
      .then((page) => {
        if (!active) return;
        setCheck(page.items[0] ?? null);
        setPollError("");
        setPollTimedOut(false);
      })
      .catch((err) => {
        if (!active) return;
        setLoadError(errorMessage(err, "读取复查记录失败，请稍后重试"));
      })
      .finally(() => {
        if (active) setLoadLoading(false);
      });
    return () => {
      active = false;
    };
  }, [supported, taskId, reloadToken]);

  const checkId = check?.id ?? "";
  const checkStatus = check?.status ?? "";
  const pending = checkStatus === "pending";

  // 切换任务或换成另一条复查记录时，清空确认表单、逐项草稿并作废尚未返回的请求。
  useEffect(() => {
    confirmSeqRef.current += 1;
    confirmBusyRef.current = false;
    setConfirming(false);
    setConfirmDecision("");
    setConfirmNote("");
    setConfirmError("");
    setConfirmNotice("");
    setConfirmDraftNotice("");
    setAmending(false);
    setAmendDecision("");
    setAmendNote("");
    setAmendReason("");
    setAmendError("");
    setAmendNotice("");
    dispositionEpochRef.current += 1;
    dispositionQueueRef.current = Promise.resolve();
    dispositionPendingRef.current = {};
    setDispositionRows({});
  }, [checkId]);

  // 复查为 pending 时轮询；状态落定、超时、查询失败或卸载时停止，下一次请求只在上一次返回后安排。
  useEffect(() => {
    if (!supported || !checkId || checkStatus !== "pending") return;
    if (pollTimedOut || pollError) return;

    let cancelled = false;
    let timer: number | null = null;
    const startedAt = Date.now();

    const scheduleNext = () => {
      if (cancelled) return;
      const remaining = POLL_TIMEOUT_MS - (Date.now() - startedAt);
      if (remaining <= 0) {
        setPollTimedOut(true);
        return;
      }
      timer = window.setTimeout(
        () => {
          timer = null;
          void pollOnce();
        },
        Math.min(POLL_INTERVAL_MS, remaining),
      );
    };

    const pollOnce = async () => {
      if (cancelled) return;
      try {
        const next = await getRevisionCheck(checkId);
        if (cancelled) return;
        setPollError("");
        if (next.status === "pending") {
          setCheck(next);
          scheduleNext();
        } else {
          setPollTimedOut(false);
          setCheck(next);
        }
      } catch (err) {
        if (cancelled) return;
        setPollError(errorMessage(err, "查询复查状态失败，请稍后重试"));
      }
    };

    scheduleNext();

    return () => {
      cancelled = true;
      if (timer !== null) window.clearTimeout(timer);
    };
    // 仅由复查 id/状态与手动重试信号驱动；同一 pending 记录的轮询推进不重置 3 分钟计时。
  }, [supported, checkId, checkStatus, pollTimedOut, pollError, pollRetryToken]);

  async function startRevisionCheck() {
    if (!supported || flowBusyRef.current) return;
    // 人工确认保存期间不允许发起新的上传/复查流程。
    if (confirmBusyRef.current) return;
    // 逐项处置尚未返回期间不切换/新建复查，避免把在途结果落到旧记录上。
    if (hasPendingDispositionOperation()) return;
    // 列表未加载/加载失败或仍有 pending 复查时不允许再发起，避免同时存在多个流程。
    if (loadLoading || loadError || checkStatus === "pending") return;
    if (!file) {
      setFlowError("请先选择修订稿文件。");
      return;
    }
    const pickedFile = file;
    const seq = flowSeqRef.current + 1;
    flowSeqRef.current = seq;
    flowBusyRef.current = true;
    setFlowError("");
    setPollError("");
    setPollTimedOut(false);
    setCreatedReview(null);
    setPhase("uploading");

    try {
      let document;
      try {
        document = await uploadDocument(pickedFile, "auto");
      } catch (err) {
        if (flowSeqRef.current !== seq) return;
        setFlowError(
          `修订稿上传失败，未创建审查或复查：${errorMessage(err, "请检查网络或文件格式后重试")}`,
        );
        return;
      }
      if (flowSeqRef.current !== seq) return;

      // 只有解析成功且确有正文时才继续；失败/无文本/未就绪都停在这里。
      if (document.status !== "parsed" || !(document.char_count > 0)) {
        if (document.status === "failed") {
          setFlowError(
            `修订稿解析失败，未创建审查或复查：${
              (document.error ?? "").trim() || "请检查文件格式后重试"
            }`,
          );
        } else if (document.status === "parsed") {
          setFlowError(
            "修订稿未解析到可用文本（可能为空文件或扫描件），未创建审查或复查。请更换文件后重试。",
          );
        } else {
          setFlowError(
            `修订稿尚未解析完成（状态：${
              document.status || "未知"
            }），未创建审查或复查。请稍后重试或更换文件。`,
          );
        }
        return;
      }

      setPhase("review");
      let review;
      try {
        review = await createReview(document.id);
      } catch (err) {
        if (flowSeqRef.current !== seq) return;
        setFlowError(
          `修订稿已解析并上传，但创建修订稿审查失败，未创建复查：${errorMessage(
            err,
            "请稍后重试",
          )}`,
        );
        return;
      }
      if (flowSeqRef.current !== seq) return;

      setCreatedReview({ id: review.id, filename: pickedFile.name });
      setPhase("check");
      let created: RevisionCheck;
      try {
        created = await createRevisionCheck(taskId, review.id);
      } catch (err) {
        if (flowSeqRef.current !== seq) return;
        setFlowError(
          `修订稿审查已创建，但创建复查失败：${errorMessage(
            err,
            "请稍后重试",
          )}。可点击“重试创建复查”，或打开新审查查看。`,
        );
        return;
      }
      if (flowSeqRef.current !== seq) return;

      setPollError("");
      setPollTimedOut(false);
      setCheck(created);
      setCreatedReview(null);
      setFile(null);
      setFileInputKey((key) => key + 1);
    } finally {
      flowBusyRef.current = false;
      if (flowSeqRef.current === seq) setPhase("");
    }
  }

  async function retryCreateCheck() {
    if (!createdReview || flowBusyRef.current) return;
    if (confirmBusyRef.current) return;
    if (hasPendingDispositionOperation()) return;
    const reviewId = createdReview.id;
    const seq = flowSeqRef.current + 1;
    flowSeqRef.current = seq;
    flowBusyRef.current = true;
    setFlowError("");
    setPhase("check");
    try {
      const created = await createRevisionCheck(taskId, reviewId);
      if (flowSeqRef.current !== seq) return;
      setPollError("");
      setPollTimedOut(false);
      setCheck(created);
      setCreatedReview(null);
      setFile(null);
      setFileInputKey((key) => key + 1);
    } catch (err) {
      if (flowSeqRef.current !== seq) return;
      setFlowError(
        `修订稿审查已创建，但创建复查失败：${errorMessage(
          err,
          "请稍后重试",
        )}。可点击“重试创建复查”，或打开新审查查看。`,
      );
    } finally {
      flowBusyRef.current = false;
      if (flowSeqRef.current === seq) setPhase("");
    }
  }

  /** 手动重新查询：清除超时/错误状态并重启一段新的轮询窗口（复查仍为 pending 时才生效）。 */
  function requery() {
    if (
      flowBusyRef.current ||
      confirmBusyRef.current ||
      hasPendingDispositionOperation()
    ) {
      return;
    }
    setPollError("");
    setPollTimedOut(false);
    setPollRetryToken((value) => value + 1);
  }

  /**
   * 保存人工确认：只调用 confirm 接口并写复查记录；
   * 不调用任何整改任务流转、结案、验收或 PATCH 接口，也不触发轮询/复查流程状态。
   */
  async function saveConfirmation() {
    if (flowBusyRef.current || confirmBusyRef.current) return;
    // 逐项处置在途时不并发整单确认，避免确认成功后收到旧的逐项处置响应。
    if (hasPendingDispositionOperation()) return;
    if (!supported || !check || check.status !== "ready" || !check.comparison) return;
    // 已确认（含刷新后带回的确认记录）不可再次提交。
    if (check.confirmation) return;
    if (loadLoading) return;
    if (!confirmDecision) {
      setConfirmError("请先选择确认结论，再保存人工确认。");
      return;
    }
    const trimmedNote = confirmNote.trim();
    if (!trimmedNote) {
      setConfirmError("请填写确认意见（不能只有空白字符），再保存人工确认。");
      return;
    }
    if (confirmNote.length > CONFIRM_NOTE_MAX || trimmedNote.length > CONFIRM_NOTE_MAX) {
      setConfirmError(`确认意见最多 ${CONFIRM_NOTE_MAX} 字，请精简后再保存。`);
      return;
    }

    const seq = confirmSeqRef.current + 1;
    // 记录提交时仍未保存的逐项草稿数：整单确认不会自动保存它们，成功后明确告知。
    const draftsAtSubmit = unsavedDraftCount;
    confirmSeqRef.current = seq;
    confirmBusyRef.current = true;
    setConfirming(true);
    setConfirmError("");
    setConfirmNotice("");
    setConfirmDraftNotice("");
    try {
      const updated = await confirmRevisionCheck(check.id, confirmDecision, trimmedNote);
      if (confirmSeqRef.current !== seq) return;
      setCheck(updated);
      setConfirmNotice(CONFIRM_SAVED_NOTICE);
      if (draftsAtSubmit > 0) {
        setConfirmDraftNotice(
          `整单确认已保存；此前 ${draftsAtSubmit} 项未保存的逐项处置草稿未随整单确认保存，逐项处置已转为只读。`,
        );
      }
    } catch (err) {
      if (confirmSeqRef.current !== seq) return;
      // 失败仅在本面板内展示；保留已选结论与意见，便于修正或重试。
      setConfirmError(confirmErrorMessage(err));
    } finally {
      if (confirmSeqRef.current === seq) {
        confirmBusyRef.current = false;
        setConfirming(false);
      }
    }
  }

  /**
   * 更正经整单确认：追加一条更正记录并更新当前有效确认；
   * 仅已确认且 ready 时可提交，必须填写更正理由；不改任务状态或原 finding。
   */
  async function amendConfirmation() {
    if (flowBusyRef.current || confirmBusyRef.current) return;
    if (hasPendingDispositionOperation()) return;
    if (!supported || !check || check.status !== "ready" || !check.confirmation) return;
    if (loadLoading) return;
    if (!amendDecision) {
      setAmendError("请先选择更正后的确认结论。");
      return;
    }
    const trimmedNote = amendNote.trim();
    if (!trimmedNote) {
      setAmendError("请填写更正后的确认意见（不能只有空白字符）。");
      return;
    }
    if (amendNote.length > CONFIRM_NOTE_MAX || trimmedNote.length > CONFIRM_NOTE_MAX) {
      setAmendError(`确认意见最多 ${CONFIRM_NOTE_MAX} 字，请精简后再提交。`);
      return;
    }
    const trimmedReason = amendReason.trim();
    if (!trimmedReason) {
      setAmendError("请填写更正理由（不能只有空白字符）。");
      return;
    }
    if (
      amendReason.length > AMEND_REASON_MAX ||
      trimmedReason.length > AMEND_REASON_MAX
    ) {
      setAmendError(`更正理由最多 ${AMEND_REASON_MAX} 字，请精简后再提交。`);
      return;
    }

    const seq = confirmSeqRef.current + 1;
    confirmSeqRef.current = seq;
    confirmBusyRef.current = true;
    setAmending(true);
    setAmendError("");
    setAmendNotice("");
    try {
      const updated = await amendRevisionCheck(
        check.id,
        amendDecision,
        trimmedNote,
        trimmedReason,
      );
      if (confirmSeqRef.current !== seq) return;
      setCheck(updated);
      setAmendDecision("");
      setAmendNote("");
      setAmendReason("");
      setAmendNotice(AMEND_SAVED_NOTICE);
    } catch (err) {
      if (confirmSeqRef.current !== seq) return;
      // 失败保留已选结论、意见与理由草稿，便于修改后重试
      setAmendError(amendErrorMessage(err));
    } finally {
      if (confirmSeqRef.current === seq) {
        confirmBusyRef.current = false;
        setAmending(false);
      }
    }
  }

  function hasPendingDispositionOperation(): boolean {
    return Object.keys(dispositionPendingRef.current).length > 0;
  }

  /** 仅更新目标行的字段，保留其他行草稿与整单确认表单状态。 */
  function patchDispositionRow(
    findingId: string,
    patch: Partial<DispositionRowState>,
  ): void {
    if (!findingId) return;
    setDispositionRows((prev) => ({
      ...prev,
      [findingId]: { ...(prev[findingId] ?? {}), ...patch },
    }));
  }

  /** 编辑某行草稿：仅改目标行，清除该行旧的错误/成功提示，不动其他行。 */
  function updateDispositionDraft(
    findingId: string,
    patch: { decision?: RevisionDispositionDecision | ""; note?: string },
  ): void {
    if (!findingId) return;
    const saved = dispositionByFindingId.get(findingId);
    setDispositionRows((prev) => {
      const current = prev[findingId] ?? {};
      return {
        ...prev,
        [findingId]: {
          decision:
            patch.decision !== undefined
              ? patch.decision
              : (current.decision ?? saved?.decision ?? ""),
          note:
            patch.note !== undefined
              ? patch.note
              : (current.note ?? saved?.note ?? ""),
          pending: current.pending ?? "",
          error: "",
          notice: "",
        },
      };
    });
  }

  /**
   * 逐项处置的保存/清除：按顺序串行发送请求，返回的 RevisionCheck 依次落地，
   * 既保留其他行草稿，也避免并发响应互相覆盖；epoch 变化（切换复查/卸载）后丢弃陈旧响应。
   */
  function enqueueDisposition(
    checkIdSnapshot: string,
    findingId: string,
    action: DispositionAction,
    payload: { decision: RevisionDispositionDecision; note: string } | null,
  ): void {
    if (action === "save" && !payload) return;
    const epoch = dispositionEpochRef.current;
    dispositionPendingRef.current = {
      ...dispositionPendingRef.current,
      [findingId]: action,
    };
    patchDispositionRow(findingId, { pending: action, error: "", notice: "" });

    const run = async () => {
      if (dispositionEpochRef.current !== epoch) return;
      try {
        const updated =
          action === "save" && payload
            ? await saveRevisionDisposition(
                checkIdSnapshot,
                findingId,
                payload.decision,
                payload.note,
              )
            : await clearRevisionDisposition(checkIdSnapshot, findingId);
        if (dispositionEpochRef.current !== epoch) return;
        const returned = (updated.dispositions ?? []).find(
          (item) => item.finding_id === findingId,
        );
        setCheck((prev) => (prev && prev.id === checkIdSnapshot ? updated : prev));
        setDispositionRows((prev) => ({
          ...prev,
          [findingId]: {
            decision:
              action === "save"
                ? (returned?.decision ?? payload?.decision ?? "")
                : "",
            note:
              action === "save" ? (returned?.note ?? payload?.note ?? "") : "",
            pending: "",
            error: "",
            notice:
              action === "save" ? "逐项处置已保存。" : "逐项处置已清除。",
          },
        }));
      } catch (err) {
        if (dispositionEpochRef.current !== epoch) return;
        // 失败保留该行输入与其他行草稿，仅在条目内提示可读原因。
        patchDispositionRow(findingId, {
          pending: "",
          error: dispositionErrorMessage(err, action),
          notice: "",
        });
      } finally {
        if (dispositionEpochRef.current === epoch) {
          const nextPending = { ...dispositionPendingRef.current };
          delete nextPending[findingId];
          dispositionPendingRef.current = nextPending;
        }
      }
    };

    dispositionQueueRef.current = dispositionQueueRef.current
      .then(run, run)
      .catch(() => {});
  }

  /** 点击保存/清除：同步校验可写条件与该行是否已在处理中，再进入串行队列。 */
  function submitDisposition(findingId: string, action: DispositionAction): void {
    if (!supported || !check || !check.id) return;
    if (check.status !== "ready" || check.confirmation !== null) return;
    if (confirmBusyRef.current || flowBusyRef.current) return;
    if (loadLoading || phase !== "") return;
    if (!findingId.trim()) return;
    if (dispositionPendingRef.current[findingId]) return;
    const saved = dispositionByFindingId.get(findingId);
    const row = dispositionRows[findingId];
    const decision = row?.decision ?? saved?.decision ?? "";
    const note = row?.note ?? saved?.note ?? "";

    if (action === "save") {
      if (!decision) {
        patchDispositionRow(findingId, {
          error: "请先选择处置结论，再保存逐项处置。",
          notice: "",
        });
        return;
      }
      const trimmedNote = note.trim();
      if (
        note.length > DISPOSITION_NOTE_MAX ||
        trimmedNote.length > DISPOSITION_NOTE_MAX
      ) {
        patchDispositionRow(findingId, {
          error: `处置备注最多 ${DISPOSITION_NOTE_MAX} 字，请精简后再保存。`,
          notice: "",
        });
        return;
      }
      enqueueDisposition(check.id, findingId, "save", {
        decision,
        note: trimmedNote,
      });
      return;
    }

    if (!saved) return;
    enqueueDisposition(check.id, findingId, "clear", null);
  }

  const comparison = check?.comparison ?? null;
  const oldFindings = comparison?.old_findings ?? [];
  const newFindings = comparison?.new_findings ?? [];
  const confirmation = check?.confirmation ?? null;
  const confirmedNote = confirmation ? (confirmation.note ?? "").trim() : "";

  // 逐项处置：已保存项以接口返回的 dispositions 为准，本地仅保留未保存草稿与每行状态。
  const dispositionByFindingId = new Map<string, RevisionFindingDisposition>();
  for (const disposition of check?.dispositions ?? []) {
    if (disposition?.finding_id) {
      dispositionByFindingId.set(disposition.finding_id, disposition);
    }
  }
  const dispositionEditable = check?.status === "ready" && confirmation === null;
  const dispositionBusy = Object.values(dispositionRows).some((row) =>
    Boolean(row?.pending),
  );
  const dispositionActionsDisabled = confirming || loadLoading || phase !== "";
  const dispositionSummary = resolveDispositionSummary(check, oldFindings);
  const disposedCount = Math.max(
    0,
    dispositionSummary.total - dispositionSummary.undisposed,
  );
  const oldFindingRows = oldFindings.map((item, index) => {
    const findingId = item.original.finding_id ?? "";
    const savedDisposition = findingId
      ? dispositionByFindingId.get(findingId)
      : undefined;
    const row = findingId ? dispositionRows[findingId] : undefined;
    const decision = row?.decision ?? savedDisposition?.decision ?? "";
    const note = row?.note ?? savedDisposition?.note ?? "";
    return {
      item,
      index,
      findingId,
      savedDisposition,
      decision,
      note,
      pending: row?.pending ?? "",
      dispositionError: row?.error ?? "",
      dispositionNotice: row?.notice ?? "",
      dirty:
        findingId.trim().length > 0 &&
        isDispositionDraftDirty(savedDisposition, decision, note),
    };
  });
  // 仅在可编辑（ready 且未整单确认）时统计未保存草稿，用于整单确认前的明确提醒。
  const unsavedDraftCount = dispositionEditable
    ? oldFindingRows.filter((row) => row.dirty).length
    : 0;

  const confirmNoteTrimmed = confirmNote.trim();
  const confirmNoteTooLong = confirmNote.length > CONFIRM_NOTE_MAX;
  const confirmNoteMissing = confirmNoteTrimmed.length === 0;
  const confirmFlowBlocked = loadLoading || phase !== "";
  const confirmSubmitDisabled =
    confirming ||
    confirmFlowBlocked ||
    dispositionBusy ||
    !confirmDecision ||
    confirmNoteMissing ||
    confirmNoteTooLong;
  let confirmDisabledReason = "";
  if (!confirming && !confirmation) {
    if (confirmFlowBlocked) {
      confirmDisabledReason = loadLoading
        ? "正在加载复查记录，暂时不能保存人工确认。"
        : "修订稿流程进行中，暂时不能保存人工确认；请等待其完成或失败后再试。";
    } else if (dispositionBusy) {
      confirmDisabledReason =
        "正在保存或清除逐项处置，请等待当前操作完成后再保存人工确认。";
    } else if (!confirmDecision && confirmNoteMissing) {
      confirmDisabledReason = "请选择确认结论并填写确认意见后再保存。";
    } else if (!confirmDecision) {
      confirmDisabledReason = "请选择确认结论后再保存。";
    } else if (confirmNoteMissing) {
      confirmDisabledReason = "请填写确认意见（不能只有空白字符）后再保存。";
    } else if (confirmNoteTooLong) {
      confirmDisabledReason = `确认意见最多 ${CONFIRM_NOTE_MAX} 字，请精简后再保存。`;
    }
  }
  const amendments = check?.amendments ?? [];
  const amendNoteTrimmed = amendNote.trim();
  const amendReasonTrimmed = amendReason.trim();
  const amendNoteTooLong = amendNote.length > CONFIRM_NOTE_MAX;
  const amendReasonTooLong = amendReason.length > AMEND_REASON_MAX;
  const amendFlowBlocked = loadLoading || phase !== "";
  const amendSubmitDisabled =
    amending ||
    amendFlowBlocked ||
    dispositionBusy ||
    !amendDecision ||
    amendNoteTrimmed.length === 0 ||
    amendNoteTooLong ||
    amendReasonTrimmed.length === 0 ||
    amendReasonTooLong;
  let amendDisabledReason = "";
  if (!amending) {
    if (amendFlowBlocked) {
      amendDisabledReason = loadLoading
        ? "正在加载复查记录，暂时不能更正确认。"
        : "修订稿流程进行中，暂时不能更正确认；请等待其完成或失败后再试。";
    } else if (dispositionBusy) {
      amendDisabledReason = "正在保存或清除逐项处置，请等待当前操作完成后再更正确认。";
    } else if (!amendDecision) {
      amendDisabledReason = "请选择更正后的确认结论后再提交。";
    } else if (amendNoteTrimmed.length === 0) {
      amendDisabledReason = "请填写更正后的确认意见（不能只有空白字符）。";
    } else if (amendNoteTooLong) {
      amendDisabledReason = `确认意见最多 ${CONFIRM_NOTE_MAX} 字，请精简后再提交。`;
    } else if (amendReasonTrimmed.length === 0) {
      amendDisabledReason = "请填写更正理由（不能只有空白字符）。";
    } else if (amendReasonTooLong) {
      amendDisabledReason = `更正理由最多 ${AMEND_REASON_MAX} 字，请精简后再提交。`;
    }
  }
  const formLocked =
    loadLoading ||
    Boolean(loadError) ||
    phase !== "" ||
    pending ||
    confirming ||
    amending ||
    dispositionBusy;
  const submitDisabled = !supported || formLocked || !file;
  const phaseMessage = phase ? PHASE_MESSAGE[phase] : "";

  return (
    <section
      aria-labelledby={headingId}
      aria-describedby={descriptionId}
      className="mt-4 border-t border-line pt-4"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h3 id={headingId} className="text-xs text-ink-muted">
          修订稿复查
        </h3>
        {supported ? (
          <span className="text-[11px] leading-5 text-ink-muted">
            仅提供复查线索，不自动结案或修改任务状态
          </span>
        ) : null}
      </div>
      <p
        id={descriptionId}
        className="mt-2 max-w-[78ch] text-xs leading-6 text-ink-muted"
      >
        上传修订稿后会生成一次新的审查，并按原审查的问题逐项比较，帮助人工判断整改是否有效。复查只读取并展示线索，不会修改整改状态、验收字段或原结论。
      </p>

      {!supported ? (
        <p className="mt-2 text-xs leading-6 text-ink-muted">
          仅由审查结论生成的整改任务支持修订稿复查。
        </p>
      ) : (
        <>
          {flowError ? (
            <div className="mt-3">
              <p
                role="alert"
                className="wrap-anywhere border-l-2 border-danger pl-3 text-xs leading-6 text-danger"
              >
                {flowError}
              </p>
              {createdReview ? (
                <div className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 pl-3 text-xs">
                  <Link
                    href={`/reviews/${encodeURIComponent(createdReview.id)}`}
                    className="wrap-anywhere text-accent underline underline-offset-4"
                  >
                    打开新审查查看（{createdReview.filename}）
                  </Link>
                  <button
                    type="button"
                    onClick={() => void retryCreateCheck()}
                    disabled={phase !== "" || confirming || dispositionBusy}
                    className="h-8 shrink-0 border border-line rounded-control bg-surface px-3 text-xs text-ink transition-colors hover:border-ink disabled:opacity-40"
                  >
                    {phase === "check" ? "正在创建复查…" : "重试创建复查"}
                  </button>
                </div>
              ) : null}
            </div>
          ) : null}

          {phaseMessage ? (
            <p
              role="status"
              className="mt-3 border-l-2 border-line pl-3 text-xs leading-6 text-ink-muted"
            >
              {phaseMessage}
            </p>
          ) : null}

          {loadLoading && !check ? (
            <p role="status" className="mt-3 text-xs leading-6 text-ink-muted">
              正在读取最近一次复查…
            </p>
          ) : null}

          {loadError && !check ? (
            <div
              role="alert"
              className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 border-l-2 border-danger pl-3 text-xs leading-6 text-danger"
            >
              <span className="wrap-anywhere">读取最近一次复查失败：{loadError}</span>
              <button
                type="button"
                onClick={() => setReloadToken((value) => value + 1)}
                disabled={loadLoading}
                className="h-8 shrink-0 border border-line rounded-control bg-surface px-3 text-xs text-ink transition-colors hover:border-ink disabled:opacity-40"
              >
                {loadLoading ? "重试中…" : "重试加载"}
              </button>
            </div>
          ) : null}

          {check ? (
            <div className="mt-3 min-w-0 border border-line rounded-control bg-paper px-3 py-3">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                <h4 className="text-xs text-ink">最近一次复查</h4>
                <span className="wrap-anywhere font-mono text-[11px] leading-5 text-ink-muted">
                  {check.created_by ? `提交人 ${check.created_by} · ` : ""}
                  <time dateTime={check.created_at || undefined}>
                    {formatDateTime(check.created_at)}
                  </time>
                </span>
              </div>

              <div className="mt-2 grid gap-x-4 gap-y-1 text-xs leading-6 text-ink-muted sm:grid-cols-2">
                <p className="min-w-0">
                  <span>原审查：</span>
                  <Link
                    href={`/reviews/${encodeURIComponent(check.original_review.id)}`}
                    className="wrap-anywhere text-ink underline underline-offset-4 hover:text-ink-muted"
                  >
                    {displayText(
                      check.original_review.document_filename,
                      check.original_review.id,
                    )}
                  </Link>
                  <span className="ml-2 font-mono text-[11px]">
                    规则集 {displayText(check.original_review.rule_set_version)}
                  </span>
                </p>
                <p className="min-w-0">
                  <span>修订稿审查：</span>
                  <Link
                    href={`/reviews/${encodeURIComponent(check.new_review.id)}`}
                    className="wrap-anywhere text-ink underline underline-offset-4 hover:text-ink-muted"
                  >
                    {displayText(check.new_review.document_filename, check.new_review.id)}
                  </Link>
                  <span className="ml-2 font-mono text-[11px]">
                    规则集 {displayText(check.new_review.rule_set_version)}
                  </span>
                </p>
              </div>

              {check.status === "pending" ? (
                <div className="mt-3 border-t border-line pt-3 text-xs leading-6">
                  <p role="status" className="text-ink">
                    {pollTimedOut
                      ? "已停止自动轮询；修订稿审查尚未完成，复查尚无结果。"
                      : "正在等待修订稿审查完成，完成后会自动显示逐项比较结果…"}
                  </p>
                  {check.message ? (
                    <p className="mt-1 wrap-anywhere text-ink-muted">{check.message}</p>
                  ) : null}
                  {pollError ? (
                    <p
                      role="alert"
                      className="mt-2 wrap-anywhere border-l-2 border-danger pl-3 text-danger"
                    >
                      查询复查状态失败：{pollError}
                    </p>
                  ) : null}
                  {pollTimedOut ? (
                    <p
                      role="alert"
                      className="mt-2 border-l-2 border-warn pl-3 text-warn"
                    >
                      已等待约 3 分钟仍未完成，已停止自动轮询。这不代表复查已完成或通过；请打开修订稿审查页查看进度，稍后点击“重新查询”。
                    </p>
                  ) : null}
                  <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2">
                    <Link
                      href={`/reviews/${encodeURIComponent(check.new_review.id)}`}
                      className="text-accent underline underline-offset-4"
                    >
                      打开修订稿审查页查看进度
                    </Link>
                    {pollTimedOut || pollError ? (
                      <button
                        type="button"
                        onClick={requery}
                        disabled={phase !== "" || confirming || dispositionBusy}
                        className="h-8 shrink-0 border border-line rounded-control bg-surface px-3 text-xs text-ink transition-colors hover:border-ink disabled:opacity-40"
                      >
                        重新查询
                      </button>
                    ) : null}
                  </div>
                </div>
              ) : null}

              {check.status === "new_review_failed" ? (
                <div className="mt-3 border-t border-line pt-3 text-xs leading-6">
                  <p
                    role="alert"
                    className="wrap-anywhere border-l-2 border-danger pl-3 text-danger"
                  >
                    {displayText(
                      check.message,
                      "修订稿审查失败，材料不足，无法比较。",
                    )}
                  </p>
                  <p className="mt-2 text-ink-muted">
                    本次复查没有比较结果；原问题清单与整改任务状态均未被修改。可打开修订稿审查查看失败原因，材料补齐后重新上传修订稿再发起复查。
                  </p>
                  <Link
                    href={`/reviews/${encodeURIComponent(check.new_review.id)}`}
                    className="mt-1 inline-block text-accent underline underline-offset-4"
                  >
                    打开修订稿审查
                  </Link>
                </div>
              ) : null}

              {check.status === "ready" && comparison ? (
                <div className="mt-3 border-t border-line pt-3">
                  <p className="text-xs leading-6 text-ink">
                    以下为复查线索：仍需处理、未再次命中均为比较结果，不能自动结案；逐项处置与人工确认只记录复查结论，整改任务状态仍需通过现有流程人工操作。
                  </p>

                  {comparison.rule_set_warning?.trim() ? (
                    <p
                      role="alert"
                      className="mt-2 wrap-anywhere border-l-2 border-warn pl-3 text-xs leading-6 text-warn"
                    >
                      {comparison.rule_set_warning}
                    </p>
                  ) : null}

                  <h5 className="mt-3 text-xs text-ink-muted">复查摘要</h5>
                  <dl className="mt-2 grid grid-cols-2 gap-px overflow-hidden border border-line rounded-control bg-line sm:grid-cols-5">
                    {[
                      { label: "原问题总数", value: comparison.summary.original_total },
                      { label: "仍需处理（新稿再次命中）", value: comparison.summary.still_present },
                      {
                        label: "未再次命中（可能已解决或材料不足）",
                        value: comparison.summary.possibly_resolved,
                      },
                      { label: "旧规则不可用（无法确认）", value: comparison.summary.rule_unavailable },
                      { label: "新增问题", value: comparison.summary.new_total },
                    ].map((item) => (
                      <div key={item.label} className="min-w-0 bg-surface px-3 py-2">
                        <dt className="text-[11px] leading-5 text-ink-muted">{item.label}</dt>
                        <dd className="font-mono text-base text-ink">
                          {Number.isFinite(item.value) ? item.value : 0}
                        </dd>
                      </div>
                    ))}
                  </dl>

                  <div className="mt-4">
                    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                      <h5 className="text-xs text-ink-muted">原问题逐项比较</h5>
                      <span className="font-mono text-[11px] leading-5 text-ink-muted">
                        共 {oldFindings.length} 项 · 按原审查问题顺序
                      </span>
                    </div>
                    <div
                      data-testid="revision-disposition-summary"
                      className="mt-2 min-w-0 rounded-control border border-line bg-surface px-3 py-2 text-[11px] leading-5 text-ink-muted"
                    >
                      <p className="wrap-anywhere text-xs leading-5 text-ink">
                        已逐项处置{" "}
                        <span className="font-mono">
                          {disposedCount}/{dispositionSummary.total}
                        </span>{" "}
                        项
                      </p>
                      <p className="mt-1 flex flex-wrap gap-x-3 gap-y-1">
                        <span>
                          确认已整改{" "}
                          <span className="font-mono text-ink">
                            {dispositionSummary.resolved}
                          </span>
                        </span>
                        <span>
                          仍需处理{" "}
                          <span className="font-mono text-ink">
                            {dispositionSummary.still_open}
                          </span>
                        </span>
                        <span>
                          材料不足，无法确认{" "}
                          <span className="font-mono text-ink">
                            {dispositionSummary.insufficient}
                          </span>
                        </span>
                        <span>
                          未处置{" "}
                          <span className="font-mono text-ink">
                            {dispositionSummary.undisposed}
                          </span>
                        </span>
                      </p>
                      <p className="mt-1 wrap-anywhere">
                        逐项处置仅记录复查结论，不会更改任务状态、验收或原问题结论；整单确认不会自动保存未保存的逐项草稿。
                      </p>
                    </div>
                    {oldFindings.length === 0 ? (
                      <p className="mt-2 text-xs leading-6 text-ink-muted">
                        原审查没有问题清单，暂无可逐项比较的原问题。
                      </p>
                    ) : (
                      <ol className="mt-2 flex flex-col gap-2">
                        {oldFindingRows.map((row) => (
                          <OldFindingCard
                            key={
                              `${check.id}:` +
                              (row.findingId ||
                                `${row.item.original.rule_id}-${row.index}`)
                            }
                            item={row.item}
                            index={row.index}
                            findingId={row.findingId}
                            editable={dispositionEditable}
                            confirmationLocked={confirmation !== null}
                            savedDisposition={row.savedDisposition}
                            decision={row.decision}
                            note={row.note}
                            pending={row.pending}
                            actionsDisabled={dispositionActionsDisabled}
                            dirty={row.dirty}
                            dispositionError={row.dispositionError}
                            dispositionNotice={row.dispositionNotice}
                            onDecisionChange={(decision) =>
                              updateDispositionDraft(row.findingId, { decision })
                            }
                            onNoteChange={(note) =>
                              updateDispositionDraft(row.findingId, { note })
                            }
                            onSave={() => submitDisposition(row.findingId, "save")}
                            onClear={() => submitDisposition(row.findingId, "clear")}
                          />
                        ))}
                      </ol>
                    )}
                  </div>

                  <div className="mt-4 border-t border-line pt-3">
                    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                      <h5 className="text-xs text-ink-muted">新增问题</h5>
                      <span className="font-mono text-[11px] leading-5 text-ink-muted">
                        共 {newFindings.length} 项 · 原清单之外的新命中
                      </span>
                    </div>
                    {newFindings.length === 0 ? (
                      <p className="mt-2 text-xs leading-6 text-ink-muted">
                        未发现原清单之外的新命中。该结果仅表示本次审查未出现新增命中，不代表文档合规，仍需人工核对。
                      </p>
                    ) : (
                      <ul className="mt-2 flex flex-col gap-2">
                        {newFindings.map((finding, index) => (
                          <NewFindingCard
                            key={finding.finding_id || `${finding.rule_id}-${index}`}
                            finding={finding}
                            index={index}
                          />
                        ))}
                      </ul>
                    )}
                  </div>

                  {comparison.disclaimer?.trim() ? (
                    <div className="mt-4 border-l-2 border-warn pl-3 text-xs leading-6 text-ink">
                      <p className="text-[11px] leading-5 text-ink-muted">
                        免责与人工确认说明
                      </p>
                      <p className="wrap-anywhere whitespace-pre-wrap">
                        {comparison.disclaimer}
                      </p>
                    </div>
                  ) : null}

                  <section
                    aria-labelledby={confirmHeadingId}
                    className="mt-4 min-w-0 border-t border-line pt-3"
                  >
                    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                      <h5 id={confirmHeadingId} className="text-xs text-ink">
                        人工确认
                      </h5>
                      <span className="text-[11px] leading-5 text-ink-muted">
                        {confirmation
                          ? "已确认 · 原确认保留，可追加更正记录"
                          : "一次性确认 · 之后只能追加更正记录"}
                      </span>
                    </div>
                    <p className="mt-2 max-w-[78ch] text-xs leading-6 text-ink-muted">
                      {CONFIRM_SCOPE_NOTE}
                    </p>

                    {!confirmation && unsavedDraftCount > 0 ? (
                      <p
                        data-testid="revision-disposition-unsaved-warning"
                        role="status"
                        className="mt-2 wrap-anywhere border-l-2 border-warn pl-3 text-xs leading-6 text-warn"
                      >
                        有 <span className="font-mono">{unsavedDraftCount}</span>{" "}
                        项逐项处置草稿尚未保存；整单确认不会自动保存这些草稿。如需保留，请先在上方逐项点击“保存处置”或“更新处置”；整单确认后逐项处置将转为只读。
                      </p>
                    ) : null}

                    {confirmNotice ? (
                      <p
                        role="status"
                        className="mt-2 wrap-anywhere border-l-2 border-ok pl-3 text-xs leading-6 text-ok"
                      >
                        {confirmNotice}
                      </p>
                    ) : null}

                    {confirmDraftNotice ? (
                      <p
                        role="status"
                        className="mt-2 wrap-anywhere border-l-2 border-warn pl-3 text-xs leading-6 text-warn"
                      >
                        {confirmDraftNotice}
                      </p>
                    ) : null}

                    {confirmation ? (
                      <div className="mt-2 min-w-0 rounded-control border border-line bg-surface px-3 py-2.5 text-xs leading-6">
                        <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                          <span className="text-ink-muted">确认结论：</span>
                          <span className="rounded-control border border-line bg-paper px-1.5 py-0.5 text-[11px] leading-5 text-ink">
                            {confirmationDecisionText(confirmation)}
                          </span>
                        </p>
                        <div className="mt-1.5 min-w-0">
                          <p className="text-[11px] leading-5 text-ink-muted">确认意见</p>
                          <p className="mt-0.5 wrap-anywhere whitespace-pre-wrap text-ink">
                            {confirmedNote || "未记录意见"}
                          </p>
                        </div>
                        <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[11px] leading-5 text-ink-muted">
                          <span className="wrap-anywhere">
                            确认人：{displayText(confirmation.confirmed_by, "未记录")}
                          </span>
                          <span>
                            确认时间：
                            <time dateTime={confirmation.confirmed_at || undefined}>
                              {formatDateTime(confirmation.confirmed_at)}
                            </time>
                          </span>
                        </div>
                        {amendments.length > 0 ? (
                          <div className="mt-2 min-w-0 border-t border-line pt-2">
                            <p className="text-[11px] leading-5 text-ink-muted">
                              更正记录（{amendments.length} 次，追加保存，不改写原确认）
                            </p>
                            <ol className="mt-1 list-decimal space-y-1 pl-5 text-[11px] leading-5 text-ink">
                              {amendments.map((item: RevisionCheckAmendment) => (
                                <li key={item.id} className="wrap-anywhere">
                                  <span className="font-mono text-ink-muted">
                                    {formatDateTime(item.created_at)}
                                  </span>{" "}
                                  <span>{displayText(item.amended_by, "未记录")}</span>
                                  ：「
                                  {displayText(
                                    item.previous_decision_label,
                                    item.previous_decision,
                                  )}
                                  」→「
                                  {displayText(item.decision_label, item.decision)}」
                                  ；更正理由：{displayText(item.reason, "未填写")}
                                  ；更正后意见：{displayText(item.note, "未记录")}
                                </li>
                              ))}
                            </ol>
                          </div>
                        ) : null}
                        <details className="mt-2 min-w-0 border-t border-line pt-2">
                          <summary className="cursor-pointer select-none text-xs text-accent underline-offset-4 hover:underline">
                            更正确认结论或意见
                          </summary>
                          <form
                            className="mt-2 min-w-0"
                            onSubmit={(event) => {
                              event.preventDefault();
                              void amendConfirmation();
                            }}
                          >
                            <label
                              htmlFor={amendDecisionId}
                              className="flex flex-col gap-1 text-xs text-ink-muted"
                            >
                              更正后的确认结论（必选）
                              <select
                                id={amendDecisionId}
                                value={amendDecision}
                                onChange={(event) => {
                                  setAmendDecision(
                                    event.target
                                      .value as RevisionConfirmationDecision | "",
                                  );
                                  setAmendError("");
                                }}
                                disabled={amending || amendFlowBlocked}
                                required
                                className="h-9 w-full min-w-0 max-w-md border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink disabled:opacity-40"
                              >
                                <option value="" disabled>
                                  请选择更正后的确认结论
                                </option>
                                {CONFIRM_DECISION_OPTIONS.map((option) => (
                                  <option key={option.value} value={option.value}>
                                    {option.label}
                                  </option>
                                ))}
                              </select>
                            </label>
                            <label
                              htmlFor={amendNoteId}
                              className="mt-3 flex flex-col gap-1 text-xs text-ink-muted"
                            >
                              更正后的确认意见（必填，最多 {CONFIRM_NOTE_MAX} 字）
                              <textarea
                                id={amendNoteId}
                                value={amendNote}
                                onChange={(event) => {
                                  setAmendNote(event.target.value);
                                  setAmendError("");
                                }}
                                rows={3}
                                maxLength={CONFIRM_NOTE_MAX}
                                required
                                disabled={amending || amendFlowBlocked}
                                placeholder="请填写更正后的完整确认意见（会替换当前确认意见）。"
                                className="w-full min-w-0 resize-y border border-line rounded-control bg-surface px-3 py-2 text-sm leading-6 text-ink outline-none focus:border-ink disabled:opacity-40"
                              />
                            </label>
                            <label
                              htmlFor={amendReasonId}
                              className="mt-3 flex flex-col gap-1 text-xs text-ink-muted"
                            >
                              更正理由（必填，最多 {AMEND_REASON_MAX} 字）
                              <textarea
                                id={amendReasonId}
                                value={amendReason}
                                onChange={(event) => {
                                  setAmendReason(event.target.value);
                                  setAmendError("");
                                }}
                                rows={2}
                                maxLength={AMEND_REASON_MAX}
                                required
                                disabled={amending || amendFlowBlocked}
                                placeholder="请说明为何改判或修改确认意见（会写入更正记录与之后的审查报告）。"
                                className="w-full min-w-0 resize-y border border-line rounded-control bg-surface px-3 py-2 text-sm leading-6 text-ink outline-none focus:border-ink disabled:opacity-40"
                              />
                            </label>
                            <p className="mt-1 text-[11px] leading-5 text-ink-muted">
                              提交后追加一条更正记录，当前有效确认更新为本次结论与意见；原确认保留可追溯，已冻结的历史报告不会改写。
                            </p>
                            {amendNotice ? (
                              <p
                                role="status"
                                className="mt-2 wrap-anywhere border-l-2 border-ok pl-3 text-xs leading-6 text-ok"
                              >
                                {amendNotice}
                              </p>
                            ) : null}
                            {amendError ? (
                              <p
                                role="alert"
                                className="mt-2 wrap-anywhere border-l-2 border-danger pl-3 text-xs leading-6 text-danger"
                              >
                                {amendError}
                              </p>
                            ) : null}
                            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2">
                              <button
                                type="submit"
                                disabled={amendSubmitDisabled}
                                aria-busy={amending}
                                aria-describedby={
                                  amendDisabledReason ? amendHintId : undefined
                                }
                                className="h-9 rounded-control border border-line bg-surface px-4 text-sm text-ink transition-colors hover:bg-accent-weak disabled:opacity-40"
                              >
                                {amending ? "正在提交更正…" : "提交确认更正"}
                              </button>
                              <span
                                id={amendHintId}
                                className="wrap-anywhere text-[11px] leading-5 text-ink-muted"
                              >
                                {amendDisabledReason}
                              </span>
                            </div>
                          </form>
                        </details>
                      </div>
                    ) : (
                      <form
                        className="mt-2 min-w-0"
                        onSubmit={(event) => {
                          event.preventDefault();
                          void saveConfirmation();
                        }}
                      >
                        <label
                          htmlFor={confirmDecisionId}
                          className="flex flex-col gap-1 text-xs text-ink-muted"
                        >
                          确认结论（必选）
                          <select
                            id={confirmDecisionId}
                            value={confirmDecision}
                            onChange={(event) => {
                              setConfirmDecision(
                                event.target.value as RevisionConfirmationDecision | "",
                              );
                              setConfirmError("");
                            }}
                            disabled={confirming || confirmFlowBlocked}
                            required
                            className="h-9 w-full min-w-0 max-w-md border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink disabled:opacity-40"
                          >
                            <option value="" disabled>
                              请选择人工确认结论
                            </option>
                            {CONFIRM_DECISION_OPTIONS.map((option) => (
                              <option key={option.value} value={option.value}>
                                {option.label}
                              </option>
                            ))}
                          </select>
                        </label>

                        <label
                          htmlFor={confirmNoteId}
                          className="mt-3 flex flex-col gap-1 text-xs text-ink-muted"
                        >
                          确认意见（必填，最多 {CONFIRM_NOTE_MAX} 字）
                          <textarea
                            id={confirmNoteId}
                            value={confirmNote}
                            onChange={(event) => {
                              setConfirmNote(event.target.value);
                              setConfirmError("");
                            }}
                            rows={4}
                            maxLength={CONFIRM_NOTE_MAX}
                            required
                            disabled={confirming || confirmFlowBlocked}
                            aria-describedby={confirmNoteHintId}
                            placeholder="请说明判断依据、仍需补充的材料或后续处理建议。"
                            className="w-full min-w-0 resize-y border border-line rounded-control bg-surface px-3 py-2 text-sm leading-6 text-ink outline-none focus:border-ink disabled:opacity-40"
                          />
                        </label>
                        <p
                          id={confirmNoteHintId}
                          className="mt-1 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1 text-[11px] leading-5 text-ink-muted"
                        >
                          <span>
                            意见会完整写入确认记录与之后的审查报告；确认后如需修改，只能通过追加更正记录。
                          </span>
                          <span
                            className={`font-mono ${
                              confirmNoteTooLong ? "text-danger" : "text-ink-muted"
                            }`}
                          >
                            {confirmNote.length} / {CONFIRM_NOTE_MAX}
                          </span>
                        </p>

                        {confirming ? (
                          <p
                            role="status"
                            className="mt-2 border-l-2 border-line pl-3 text-xs leading-6 text-ink-muted"
                          >
                            正在保存人工确认，请稍候；保存期间不能上传新的修订稿。
                          </p>
                        ) : null}

                        {confirmError ? (
                          <p
                            role="alert"
                            className="mt-2 wrap-anywhere border-l-2 border-danger pl-3 text-xs leading-6 text-danger"
                          >
                            {confirmError}
                          </p>
                        ) : null}

                        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2">
                          <button
                            type="submit"
                            disabled={confirmSubmitDisabled}
                            aria-busy={confirming}
                            aria-describedby={
                              confirmDisabledReason ? confirmHintId : undefined
                            }
                            className="h-9 rounded-control border border-line bg-surface px-4 text-sm text-ink transition-colors hover:bg-accent-weak disabled:opacity-40"
                          >
                            {confirming ? "正在保存…" : "保存人工确认"}
                          </button>
                          <span
                            id={confirmHintId}
                            className="wrap-anywhere text-[11px] leading-5 text-ink-muted"
                          >
                            {confirmDisabledReason}
                          </span>
                        </div>
                      </form>
                    )}
                  </section>
                </div>
              ) : null}

              {check.status === "ready" && !comparison ? (
                <p
                  role="alert"
                  className="mt-3 border-t border-line pt-3 text-xs leading-6 text-warn"
                >
                  复查状态已就绪，但未返回比较结果；请刷新页面或打开修订稿审查查看。本面板不会自动结案。
                </p>
              ) : null}
            </div>
          ) : null}

          <form
            className="mt-3 min-w-0 border-t border-line pt-3"
            onSubmit={(event) => {
              event.preventDefault();
              void startRevisionCheck();
            }}
          >
            <label
              htmlFor={fileId}
              className="flex flex-col gap-1 text-xs text-ink-muted"
            >
              修订稿文件
              <input
                key={fileInputKey}
                id={fileId}
                type="file"
                accept={REVISION_FILE_ACCEPT}
                disabled={formLocked}
                aria-describedby={fileHintId}
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                className="w-full min-w-0 text-xs text-ink-muted file:mr-3 file:border file:border-line file:bg-surface file:px-3 file:py-1.5 file:text-xs file:text-ink disabled:opacity-40"
              />
            </label>
            <p id={fileHintId} className="mt-1 text-[11px] leading-5 text-ink-muted">
              支持 pdf / docx / txt / md / markdown。仅当解析成功且提取到文本时，才会创建修订稿审查与复查；不会修改本任务状态。
            </p>
            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2">
              <button
                type="submit"
                disabled={submitDisabled}
                aria-busy={phase !== ""}
                className="h-9 rounded-control border border-line bg-surface px-4 text-sm text-ink transition-colors hover:bg-accent-weak disabled:opacity-40"
              >
                {phase === "" ? "上传修订稿并复查" : PHASE_BUTTON_LABEL[phase]}
              </button>
              {file && !formLocked ? (
                <span className="wrap-anywhere text-[11px] leading-5 text-ink-muted">
                  已选择：{file.name}
                </span>
              ) : null}
              {confirming ? (
                <span className="text-[11px] leading-5 text-ink-muted">
                  正在保存人工确认，暂时不能上传修订稿。
                </span>
              ) : null}
              {dispositionBusy ? (
                <span className="text-[11px] leading-5 text-ink-muted">
                  正在保存或清除逐项处置，暂时不能上传修订稿。
                </span>
              ) : null}
              {pending && !pollTimedOut && !pollError ? (
                <span className="text-[11px] leading-5 text-ink-muted">
                  修订稿审查完成前不能再次提交。
                </span>
              ) : null}
            </div>
          </form>
        </>
      )}
    </section>
  );
}
