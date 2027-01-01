"use client";

import Link from "next/link";
import { useCallback, useEffect, useId, useRef, useState } from "react";

import { ApiError, actLawImpactNotice, getUser, listLawImpactNotices } from "@/lib/api";
import type {
  LawImpactNotice,
  LawImpactNoticeAction,
  LawImpactNoticeStatus,
} from "@/lib/types";

/** 收件箱 active 列表每页条数；超出部分用上一页/下一页翻页。 */
const ACTIVE_LIMIT = 20;
/** 与后端契约一致：备注/理由最长 1000 字。 */
const NOTE_MAX_LENGTH = 1000;

/** 状态标签与契约保持一致；active 列表实际只会返回 open 或已到期的 snoozed。 */
const STATUS_LABEL: Record<LawImpactNoticeStatus, string> = {
  open: "待处理",
  review_scheduled: "已安排复查",
  no_action: "无需处理",
  snoozed: "稍后提醒",
  withdrawn: "已撤回",
};

const STATUS_BADGE: Record<LawImpactNoticeStatus, string> = {
  open: "border-warn/40 bg-warn/5 text-warn",
  review_scheduled: "border-ok/40 bg-ok/5 text-ok",
  no_action: "border-line bg-surface text-ink-muted",
  snoozed: "border-line bg-surface text-ink-muted",
  withdrawn: "border-line bg-surface text-ink-muted",
};

const ACTION_LABEL: Record<LawImpactNoticeAction, string> = {
  schedule_review: "安排复查",
  no_action: "无需处理",
  snooze: "稍后提醒",
};

const ACTION_CONFIRM_LABEL: Record<LawImpactNoticeAction, string> = {
  schedule_review: "确认安排复查",
  no_action: "确认无需处理",
  snooze: "确认稍后提醒",
};

const ACTIONS: LawImpactNoticeAction[] = ["schedule_review", "no_action", "snooze"];

function formatTime(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("zh-CN", { hour12: false });
}

function isExpiredSnooze(notice: LawImpactNotice): boolean {
  if (notice.status !== "snoozed" || !notice.remind_at) return false;
  const remindAt = new Date(notice.remind_at).getTime();
  return !Number.isNaN(remindAt) && remindAt <= Date.now();
}

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError && err.message ? err.message : fallback;
}

/** 单条提示卡片：各自维护展开方式、输入草稿、busy 与错误，互不影响。 */
function NoticeCard({
  notice,
  onActed,
}: {
  notice: LawImpactNotice;
  onActed: (notice: LawImpactNotice, action: LawImpactNoticeAction) => Promise<void>;
}) {
  const baseId = useId();
  const [mode, setMode] = useState<LawImpactNoticeAction>("schedule_review");
  // 三种处理方式的草稿分开保存，切换方式不会丢失已填内容
  const [scheduleNote, setScheduleNote] = useState("");
  const [noActionNote, setNoActionNote] = useState("");
  const [snoozeRemindAt, setSnoozeRemindAt] = useState("");
  const [snoozeNote, setSnoozeNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState("");
  const busyRef = useRef(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const expired = isExpiredSnooze(notice);
  const statusLabel =
    notice.status === "snoozed" && expired
      ? "稍后提醒（已到期）"
      : (STATUS_LABEL[notice.status] ?? notice.status);
  const statusTone =
    notice.status === "snoozed" && expired
      ? "border-warn/40 bg-warn/5 text-warn"
      : (STATUS_BADGE[notice.status] ?? "border-line bg-surface text-ink-muted");

  const assignees = (Array.isArray(notice.assignee_emails) ? notice.assignee_emails : [])
    .map((email) => email.trim())
    .filter(Boolean);
  // 动作按负责人限制（与后端一致）：指定了负责人时仅负责人或超级管理员可处理；
  // 未指定负责人时由具备权限的成员处理。
  const viewer = getUser();
  const viewerEmail = (viewer?.email ?? "").trim().toLowerCase();
  const canAct =
    assignees.length === 0 ||
    Boolean(viewer?.is_superuser) ||
    (viewerEmail !== "" &&
      assignees.some((email) => email.trim().toLowerCase() === viewerEmail));
  const rules = Array.isArray(notice.rule_summaries) ? notice.rule_summaries : [];
  const taskIds = (Array.isArray(notice.task_ids) ? notice.task_ids : [])
    .map((id) => (typeof id === "string" ? id.trim() : ""))
    .filter(Boolean);
  const remindTime = formatTime(notice.remind_at);

  const previousVersion = (notice.previous_version ?? "").trim();
  const currentVersion = (notice.corpus_version ?? "").trim();
  const versionLabel =
    previousVersion && currentVersion && previousVersion !== currentVersion
      ? `${previousVersion} → ${currentVersion}`
      : currentVersion || previousVersion || "未标注";
  const lawHeading = `${notice.law_code || "—"} · ${notice.law_name || "未命名法规"}`;
  const filename = notice.document_filename || "未命名文档";

  const scheduleNoteId = `${baseId}-schedule-note`;
  const noActionNoteId = `${baseId}-no-action-note`;
  const snoozeRemindId = `${baseId}-snooze-remind-at`;
  const snoozeNoteId = `${baseId}-snooze-note`;

  const missingRequired =
    (mode === "no_action" && noActionNote.trim() === "") ||
    (mode === "snooze" && snoozeRemindAt === "");

  async function submitAction() {
    if (busyRef.current) return;

    let payload: { action: LawImpactNoticeAction; note?: string; remind_at?: string };
    if (mode === "schedule_review") {
      const note = scheduleNote.trim();
      if (note.length > NOTE_MAX_LENGTH) {
        setActionError(`备注不能超过 ${NOTE_MAX_LENGTH} 个字符`);
        return;
      }
      payload = { action: "schedule_review", note };
    } else if (mode === "no_action") {
      const note = noActionNote.trim();
      if (!note) {
        setActionError("请填写无需处理的理由");
        return;
      }
      if (note.length > NOTE_MAX_LENGTH) {
        setActionError(`无需处理的理由不能超过 ${NOTE_MAX_LENGTH} 个字符`);
        return;
      }
      payload = { action: "no_action", note };
    } else {
      if (!snoozeRemindAt) {
        setActionError("请选择稍后提醒的时间");
        return;
      }
      const remindDate = new Date(snoozeRemindAt);
      if (Number.isNaN(remindDate.getTime())) {
        setActionError("提醒时间格式无效，请重新选择");
        return;
      }
      if (remindDate.getTime() <= Date.now()) {
        setActionError("提醒时间必须晚于当前时间，请重新选择");
        return;
      }
      const note = snoozeNote.trim();
      if (note.length > NOTE_MAX_LENGTH) {
        setActionError(`备注不能超过 ${NOTE_MAX_LENGTH} 个字符`);
        return;
      }
      payload = { action: "snooze", remind_at: remindDate.toISOString(), note };
    }

    // 先占位再提交：同一帧内的重复点击也会被 busyRef 拦下
    busyRef.current = true;
    setBusy(true);
    setActionError("");
    try {
      const updated = await actLawImpactNotice(notice.id, payload);
      if (!mountedRef.current) return;
      // 成功后由父组件刷新 active 列表；刷新期间保持 busy，避免重复提交。
      await onActed(updated, payload.action);
    } catch (err) {
      if (!mountedRef.current) return;
      let message = errorText(err, "提交失败，请稍后重试");
      if (err instanceof ApiError && !err.message) {
        if (err.status === 409) {
          message = "该提示已被处理或已撤回，请刷新列表";
        } else if (err.status === 422) {
          message = "提交内容未通过校验，请检查后重试";
        }
      }
      // 出错时不重置输入草稿，便于修改后重试
      setActionError(message);
    } finally {
      busyRef.current = false;
      if (mountedRef.current) setBusy(false);
    }
  }

  return (
    <li
      aria-busy={busy}
      className="min-w-0 border border-line rounded-card bg-paper/40 px-4 py-3.5"
    >
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span
          className={`shrink-0 rounded-full border px-2 py-0.5 font-mono text-[11px] leading-4 ${statusTone}`}
        >
          {statusLabel}
        </span>
        {notice.status === "snoozed" && remindTime ? (
          <span className="wrap-anywhere font-mono text-[11px] leading-4 text-ink-muted">
            提醒时间 {remindTime}
          </span>
        ) : null}
      </div>

      <h3 className="wrap-anywhere mt-2 text-sm font-medium leading-5 text-ink">
        {lawHeading}
      </h3>

      <dl className="mt-1.5 flex flex-wrap gap-x-5 gap-y-1 text-xs leading-5">
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-1.5">
          <dt className="shrink-0 text-ink-muted">版本</dt>
          <dd className="wrap-anywhere font-mono text-[11px] text-ink">{versionLabel}</dd>
        </div>
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-1.5">
          <dt className="shrink-0 text-ink-muted">审查文件</dt>
          <dd className="min-w-0">
            {notice.review_id ? (
              <Link
                href={`/reviews/${encodeURIComponent(notice.review_id)}`}
                className="wrap-anywhere text-accent underline underline-offset-4"
              >
                {filename}
              </Link>
            ) : (
              <span className="wrap-anywhere text-ink">{filename}</span>
            )}
          </dd>
        </div>
      </dl>

      <div className="mt-2 text-xs leading-5">
        <p className="text-ink-muted">规则摘要</p>
        {rules.length > 0 ? (
          <ul className="mt-1 flex flex-wrap gap-1.5">
            {rules.map((rule, index) => (
              <li
                key={`${rule.rule_id || rule.rule_name}:${rule.article}:${index}`}
                className="inline-flex max-w-full flex-wrap items-baseline gap-x-1.5 border border-line rounded-control bg-surface px-2 py-0.5 text-[11px] leading-5 text-ink"
              >
                <span className="wrap-anywhere">
                  {rule.rule_name || rule.rule_id || "未命名规则"}
                </span>
                {rule.article ? (
                  <span className="wrap-anywhere font-mono text-ink-muted">
                    （{rule.article}）
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-0.5 text-ink-muted">未记录规则摘要</p>
        )}
      </div>

      <dl className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-xs leading-5">
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-1.5">
          <dt className="shrink-0 text-ink-muted">负责人</dt>
          <dd
            className={`wrap-anywhere ${
              assignees.length > 0 ? "text-ink" : "text-ink-muted"
            }`}
          >
            {assignees.length > 0 ? assignees.join("、") : "未指定负责人"}
          </dd>
        </div>
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-1.5">
          <dt className="shrink-0 text-ink-muted">关联整改任务</dt>
          <dd className="min-w-0 wrap-anywhere">
            {taskIds.length > 0 ? (
              <span className="inline-flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                {taskIds.map((taskId) => (
                  <Link
                    key={taskId}
                    href={`/remediation?task=${encodeURIComponent(taskId)}`}
                    className="font-mono text-ink underline underline-offset-4 hover:text-accent"
                  >
                    {taskId.slice(0, 8)}
                  </Link>
                ))}
              </span>
            ) : (
              <span className="font-mono text-ink">0 项</span>
            )}
          </dd>
        </div>
      </dl>

      {notice.note ? (
        <p className="wrap-anywhere mt-1.5 text-xs leading-5 text-ink-muted">
          备注：{notice.note}
        </p>
      ) : null}

      {canAct ? (
          <details className="mt-3">
            <summary className="cursor-pointer select-none text-xs font-medium text-accent underline-offset-4 hover:underline">
              处理这条提示
              <span className="sr-only">（{lawHeading}）</span>
            </summary>
            <div className="mt-2.5 border-t border-line pt-3">
              <fieldset disabled={busy} className="min-w-0">
                <legend className="text-xs text-ink-muted">选择处理方式</legend>
                <div className="mt-1.5 flex flex-wrap gap-2">
                  {ACTIONS.map((action) => {
                    const active = mode === action;
                    return (
                      <label
                        key={action}
                        className={`inline-flex cursor-pointer items-center gap-1.5 border rounded-control px-2.5 py-1.5 text-xs transition-colors ${
                          active
                            ? "border-accent/40 bg-accent-weak text-accent"
                            : "border-line bg-surface text-ink-muted hover:border-ink/40 hover:text-ink"
                        } ${busy ? "cursor-not-allowed opacity-60" : ""}`}
                      >
                        <input
                          type="radio"
                          name={`${baseId}-action`}
                          value={action}
                          checked={active}
                          onChange={() => {
                            setMode(action);
                            setActionError("");
                          }}
                          disabled={busy}
                          className="h-3.5 w-3.5 accent-[var(--ink)]"
                        />
                        <span>{ACTION_LABEL[action]}</span>
                      </label>
                    );
                  })}
                </div>
              </fieldset>

              <p className="mt-2 text-[11px] leading-5 text-ink-muted">
                {mode === "schedule_review"
                  ? "标记为已安排复查；不会自动修改原审查、整改结论或整改任务。"
                  : mode === "no_action"
                    ? "需填写无需处理的理由；提交后该提示从待处理列表移除。"
                    : "到期后重新出现在本列表，不发送站外通知。"}
              </p>

              {mode === "schedule_review" ? (
                <div className="mt-2">
                  <label htmlFor={scheduleNoteId} className="block text-xs text-ink-muted">
                    备注（可选，最多 {NOTE_MAX_LENGTH} 字）
                  </label>
                  <textarea
                    id={scheduleNoteId}
                    value={scheduleNote}
                    onChange={(event) => setScheduleNote(event.target.value)}
                    maxLength={NOTE_MAX_LENGTH}
                    rows={2}
                    disabled={busy}
                    placeholder="例如：已安排复核人于本周内复查"
                    className="mt-1 w-full resize-y border border-line rounded-control bg-surface px-2.5 py-2 text-xs leading-5 text-ink outline-none focus:border-ink disabled:opacity-60"
                  />
                </div>
              ) : null}

              {mode === "no_action" ? (
                <div className="mt-2">
                  <label htmlFor={noActionNoteId} className="block text-xs text-ink-muted">
                    无需处理的理由（必填，最多 {NOTE_MAX_LENGTH} 字）
                  </label>
                  <textarea
                    id={noActionNoteId}
                    value={noActionNote}
                    onChange={(event) => setNoActionNote(event.target.value)}
                    maxLength={NOTE_MAX_LENGTH}
                    rows={2}
                    required
                    aria-required="true"
                    disabled={busy}
                    placeholder="请说明判断依据或后续安排"
                    className="mt-1 w-full resize-y border border-line rounded-control bg-surface px-2.5 py-2 text-xs leading-5 text-ink outline-none focus:border-ink disabled:opacity-60"
                  />
                </div>
              ) : null}

              {mode === "snooze" ? (
                <>
                  <div className="mt-2">
                    <label htmlFor={snoozeRemindId} className="block text-xs text-ink-muted">
                      提醒时间（必填）
                    </label>
                    <input
                      id={snoozeRemindId}
                      type="datetime-local"
                      value={snoozeRemindAt}
                      onChange={(event) => setSnoozeRemindAt(event.target.value)}
                      required
                      aria-required="true"
                      disabled={busy}
                      className="mt-1 h-9 w-full max-w-full border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink disabled:opacity-60 sm:w-auto"
                    />
                    <p className="mt-1 text-[11px] leading-5 text-ink-muted">
                      到期后重新出现在本列表，不发送站外通知。
                    </p>
                  </div>
                  <div className="mt-2">
                    <label htmlFor={snoozeNoteId} className="block text-xs text-ink-muted">
                      备注（可选，最多 {NOTE_MAX_LENGTH} 字）
                    </label>
                    <textarea
                      id={snoozeNoteId}
                      value={snoozeNote}
                      onChange={(event) => setSnoozeNote(event.target.value)}
                      maxLength={NOTE_MAX_LENGTH}
                      rows={2}
                      disabled={busy}
                      placeholder="例如：待更新单正式施行后再复查"
                      className="mt-1 w-full resize-y border border-line rounded-control bg-surface px-2.5 py-2 text-xs leading-5 text-ink outline-none focus:border-ink disabled:opacity-60"
                    />
                  </div>
                </>
              ) : null}

              {actionError ? (
                <p
                  role="alert"
                  className="wrap-anywhere mt-2 border-l-2 border-danger pl-2 text-xs leading-5 text-danger"
                >
                  {actionError}
                </p>
              ) : null}

              <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2">
                <button
                  type="button"
                  onClick={() => void submitAction()}
                  disabled={busy || missingRequired}
                  className="h-8 shrink-0 border border-line rounded-control bg-surface px-3 text-xs text-ink transition-colors hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
                >
                  {busy ? "正在提交…" : ACTION_CONFIRM_LABEL[mode]}
                </button>
                <span className="text-[11px] leading-5 text-ink-muted">
                  提交后不可重复处理；提示将从待处理列表移除。
                </span>
              </div>
            </div>
          </details>
      ) : (
        <p className="mt-3 max-w-[78ch] text-xs leading-5 text-ink-muted">
          仅负责人可处理本提示；当前账号可查看内容，处理结论需由负责人提交。
        </p>
      )}
    </li>
  );
}

/**
 * 工作台「法规变更复查提示」收件箱。
 * 自行拉取 GET /api/v1/law/impact-notices?scope=active：无提示且无错误时整组收起；
 * 加载安静；错误只在组内提示并可重试；每条提示的负责人动作独立 busy/错误。
 */
export default function LawImpactNoticeInbox() {
  const headingId = useId();
  const descriptionId = useId();
  const [items, setItems] = useState<LawImpactNotice[] | null>(null);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [statusMessage, setStatusMessage] = useState("");
  // 请求序号 + 挂载标记：卸载或重复请求时忽略陈旧响应
  const requestSeq = useRef(0);
  const mountedRef = useRef(false);
  const offsetRef = useRef(0);

  const load = useCallback(async (targetOffset: number) => {
    const seq = ++requestSeq.current;
    setLoading(true);
    try {
      let requestOffset = Math.max(0, targetOffset);
      let nextItems: LawImpactNotice[] = [];
      let nextTotal = 0;
      // 处理/撤回后当前页可能变空：自动回退到最后一个有数据的页
      for (let attempt = 0; attempt < 2; attempt += 1) {
        const data = await listLawImpactNotices({
          scope: "active",
          limit: ACTIVE_LIMIT,
          offset: requestOffset,
        });
        if (!mountedRef.current || seq !== requestSeq.current) return;
        nextItems = Array.isArray(data?.items) ? data.items : [];
        nextTotal = typeof data?.total === "number" ? data.total : nextItems.length;
        if (nextItems.length === 0 && nextTotal > 0 && requestOffset > 0) {
          const lastOffset = Math.max(
            0,
            Math.floor((nextTotal - 1) / ACTIVE_LIMIT) * ACTIVE_LIMIT,
          );
          if (lastOffset !== requestOffset) {
            requestOffset = lastOffset;
            continue;
          }
        }
        break;
      }
      const normalizedOffset = nextTotal === 0 ? 0 : requestOffset;
      offsetRef.current = normalizedOffset;
      setOffset(normalizedOffset);
      setItems(nextItems);
      setTotal(nextTotal);
      setError("");
    } catch (err) {
      if (!mountedRef.current || seq !== requestSeq.current) return;
      setError(errorText(err, "加载法规变更复查提示失败"));
    } finally {
      if (mountedRef.current && seq === requestSeq.current) setLoading(false);
    }
  }, []);

  // 仅首次挂载自动加载；重试与动作成功后的刷新由组内触发
  useEffect(() => {
    mountedRef.current = true;
    void load(0);
    return () => {
      mountedRef.current = false;
      requestSeq.current += 1;
    };
  }, [load]);

  const handleActed = useCallback(
    async (updated: LawImpactNotice, action: LawImpactNoticeAction) => {
      const status = updated?.status;
      const label =
        (status && STATUS_LABEL[status]) || ACTION_LABEL[action];
      setStatusMessage(`已将提示标记为“${label}”。`);
      await load(offsetRef.current);
    },
    [load],
  );

  // 首次加载中保持安静；无提示且无错误时整组收起
  if (items === null && !error) return null;
  if (items !== null && items.length === 0 && !error) return null;

  const totalPages = Math.max(1, Math.ceil(total / ACTIVE_LIMIT));
  const currentPage = Math.min(totalPages, Math.floor(offset / ACTIVE_LIMIT) + 1);
  const hasPrev = offset > 0;
  const hasNext = items !== null && offset + items.length < total;

  return (
    <section
      aria-labelledby={headingId}
      aria-describedby={descriptionId}
      aria-busy={loading}
      className="mt-6 border border-line rounded-card shadow-card bg-surface px-4 py-4 sm:px-5"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id={headingId} className="font-serif text-lg text-ink">
          法规变更复查提示
        </h2>
        {items && items.length > 0 ? (
          <span className="font-mono text-[11px] leading-4 text-ink-muted">
            本页 {items.length} 条{total > items.length ? ` · 共 ${total} 条` : ""}
          </span>
        ) : null}
      </div>
      <p id={descriptionId} className="mt-1.5 max-w-[78ch] text-xs leading-6 text-ink-muted">
        仅按审查引用快照精确匹配，按“更新单 + 项目”去重；处理仅标记提示状态，不自动修改原审查、整改结论或整改任务。
      </p>

      {error ? (
        <div
          role="alert"
          className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 border-l-2 border-danger pl-3 text-xs leading-6 text-danger"
        >
          <span className="wrap-anywhere">{error}</span>
          <button
            type="button"
            onClick={() => void load(offsetRef.current)}
            disabled={loading}
            className="shrink-0 underline underline-offset-4 hover:text-ink disabled:opacity-40"
          >
            {loading ? "正在重试…" : "重试"}
          </button>
        </div>
      ) : null}

      <p
        role="status"
        aria-live="polite"
        className={
          statusMessage
            ? "mt-2 border-l-2 border-ok pl-3 text-xs leading-6 text-ok"
            : "sr-only"
        }
      >
        {statusMessage}
      </p>

      {items && items.length > 0 ? (
        <ul className="mt-3 grid gap-3">
          {items.map((notice) => (
            <NoticeCard key={notice.id} notice={notice} onActed={handleActed} />
          ))}
        </ul>
      ) : null}

      {items && items.length > 0 && total > ACTIVE_LIMIT ? (
        <nav
          aria-label="复查提示分页"
          aria-busy={loading}
          className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line pt-2.5 text-xs leading-5"
        >
          <button
            type="button"
            onClick={() => void load(Math.max(0, offset - ACTIVE_LIMIT))}
            disabled={loading || !hasPrev}
            className="shrink-0 border border-line rounded-control bg-surface px-2.5 py-1 text-ink hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
          >
            上一页
          </button>
          <span className="font-mono text-ink-muted">
            第 {currentPage} / {totalPages} 页 · 共 {total} 条
          </span>
          <button
            type="button"
            onClick={() => void load(offset + ACTIVE_LIMIT)}
            disabled={loading || !hasNext}
            className="shrink-0 border border-line rounded-control bg-surface px-2.5 py-1 text-ink hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
          >
            下一页
          </button>
        </nav>
      ) : null}
    </section>
  );
}
