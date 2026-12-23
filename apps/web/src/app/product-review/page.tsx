"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  acknowledgeProductReviewerNote,
  acknowledgeProductReviewerNotes,
  ApiError,
  createProductReview,
  downloadProductReviewReport,
  getProductReview,
  ignoreProductReviewerNotes,
  unacknowledgeProductReviewerNotes,
  unignoreProductReviewerNotes,
  listProductReviews,
  retryProductReview,
  triggerProductReviewer,
} from "@/lib/api";
import type {
  ProductObservation,
  ProductReviewDetail,
  ProductReviewSummary,
  ProductReviewerNote,
} from "@/lib/types";

const PAGE_SIZE = 10;
const PAGE_SIZES = [10, 20, 50];

const STATUS_LABEL: Record<string, string> = {
  pending: "等待中",
  running: "审查中",
  completed: "已完成",
  failed: "失败",
};

const STATUS_COLOR: Record<string, string> = {
  pending: "text-ink-muted",
  running: "text-warn",
  completed: "text-ok",
  failed: "text-danger",
};

const VERDICT_COLOR: Record<string, string> = {
  high_risk: "text-danger",
  attention: "text-warn",
  no_issue: "text-ok",
};

// 与下拉选项一致；接口还接受 pending，但页面不提供该筛选
const PRODUCT_STATUS_VALUES = ["running", "completed", "failed"];
// 结论筛选：pending 是接口约定值，代表 verdict 为空（未定稿）
const PRODUCT_VERDICT_VALUES = ["high_risk", "attention", "no_issue", "pending"];
const PRODUCT_FETCH_VALUES = ["ok", "failed", "skipped"];
const PRODUCT_REVIEWER_VALUES = ["none", "ok", "failed"];

/** 从地址栏读取筛选、页码与页大小；非法值回落默认，保证分享/刷新后列表可还原。 */
function readProductListState(): {
  status: string;
  verdict: string;
  fetchStatus: string;
  reviewerStatus: string;
  keyword: string;
  pageIndex: number;
  pageSize: number;
} {
  if (typeof window === "undefined") {
    return {
      status: "",
      verdict: "",
      fetchStatus: "",
      reviewerStatus: "",
      keyword: "",
      pageIndex: 0,
      pageSize: PAGE_SIZE,
    };
  }
  const params = new URLSearchParams(window.location.search);
  const status = params.get("status") ?? "";
  const verdict = params.get("verdict") ?? "";
  const fetchStatus = params.get("fetch") ?? "";
  const reviewerStatus = params.get("reviewer") ?? "";
  const rawPage = Number.parseInt(params.get("page") ?? "1", 10);
  const page = Number.isInteger(rawPage) && rawPage >= 1 ? rawPage - 1 : 0;
  const rawSize = Number.parseInt(params.get("size") ?? String(PAGE_SIZE), 10);
  return {
    status: PRODUCT_STATUS_VALUES.includes(status) ? status : "",
    verdict: PRODUCT_VERDICT_VALUES.includes(verdict) ? verdict : "",
    fetchStatus: PRODUCT_FETCH_VALUES.includes(fetchStatus) ? fetchStatus : "",
    reviewerStatus: PRODUCT_REVIEWER_VALUES.includes(reviewerStatus) ? reviewerStatus : "",
    keyword: (params.get("q") ?? "").trim().slice(0, 100),
    pageIndex: page,
    pageSize: PAGE_SIZES.includes(rawSize) ? rawSize : PAGE_SIZE,
  };
}

const OBS_STATUS_LABEL: Record<string, string> = {
  present: "已观察到",
  absent: "未观察到",
  warning: "异常",
  unknown: "无法观测",
};

const SEVERITY_LABEL: Record<string, string> = {
  high: "高",
  medium: "中",
  low: "低",
  info: "提示",
};

const SEVERITY_COLOR: Record<string, string> = {
  high: "text-danger",
  medium: "text-warn",
  low: "text-ink-muted",
  info: "text-ink-muted",
};

const STANCE_LABEL: Record<string, string> = {
  support: "支持",
  question: "质疑",
  supplement: "补充",
};

const FETCH_LABEL: Record<string, string> = {
  ok: "抓取成功",
  failed: "抓取失败",
  skipped: "未抓取",
};

const POLICY_LABEL: Record<string, string> = {
  fetched: "已抓取政策文本",
  failed: "政策页抓取失败",
  absent: "未发现政策入口",
  unknown: "无法确认",
};

const REVIEWER_LABEL: Record<string, string> = {
  none: "尚未复核",
  ok: "复核完成",
  failed: "复核失败",
};

function formatTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

type ReviewerRunGroup = {
  runId: string;
  model: string;
  promptVersion: string;
  createdAt: string;
  notes: ProductReviewerNote[];
};

/** 按 run 归组复核意见：接口按时间倒序返回，这里保留首次出现顺序。 */
function groupNotesByRun(notes: ProductReviewerNote[]): ReviewerRunGroup[] {
  const groups: ReviewerRunGroup[] = [];
  const index = new Map<string, ReviewerRunGroup>();
  for (const note of notes) {
    let group = index.get(note.run_id);
    if (!group) {
      group = {
        runId: note.run_id,
        model: note.model,
        promptVersion: note.prompt_version,
        createdAt: note.created_at,
        notes: [],
      };
      index.set(note.run_id, group);
      groups.push(group);
    }
    group.notes.push(note);
    if (note.created_at > group.createdAt) group.createdAt = note.created_at;
  }
  return groups;
}

type ReviewerRunDiff = {
  added: string[];
  resolved: string[];
  changed: string[];
  same: string[];
};

/** 对比两次复核：按「目标类型:目标键」归类新增、不再提出、立场变化与延续。 */
function diffReviewerRuns(
  latest: ReviewerRunGroup,
  previous: ReviewerRunGroup,
): ReviewerRunDiff {
  const stanceMap = (group: ReviewerRunGroup) => {
    const map = new Map<string, string[]>();
    for (const note of group.notes) {
      const key = `${note.target_type}:${note.target_key}`;
      map.set(key, [...(map.get(key) ?? []), note.stance]);
    }
    return new Map(
      [...map.entries()].map(([key, stances]) => [key, [...stances].sort().join("/")]),
    );
  };
  const before = stanceMap(previous);
  const after = stanceMap(latest);
  const diff: ReviewerRunDiff = { added: [], resolved: [], changed: [], same: [] };
  for (const [key, stance] of after) {
    if (!before.has(key)) {
      diff.added.push(key);
    } else if (before.get(key) !== stance) {
      diff.changed.push(`${key}（${before.get(key)} → ${stance}）`);
    } else {
      diff.same.push(key);
    }
  }
  for (const key of before.keys()) {
    if (!after.has(key)) diff.resolved.push(key);
  }
  return diff;
}

export default function ProductReviewPage() {
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [pastedText, setPastedText] = useState("");
  const [items, setItems] = useState<ProductReviewSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [pageSize, setPageSize] = useState(PAGE_SIZE);
  // 页码跳转输入草稿：跳转后清空，占位符显示当前页
  const [pageJumpDraft, setPageJumpDraft] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  // 结论/取证/复核状态：下拉即时生效，随其他筛选一起入地址栏
  const [verdictFilter, setVerdictFilter] = useState("");
  const [fetchFilter, setFetchFilter] = useState("");
  const [reviewerFilter, setReviewerFilter] = useState("");
  const [keywordDraft, setKeywordDraft] = useState("");
  const [keywordFilter, setKeywordFilter] = useState("");
  // 轮询刷新要沿用当前页码，但不能让「页码变化」触发换页 effect：用 ref 记住偏移
  const offsetRef = useRef(0);
  // 地址栏恢复完成前不发请求；恢复的页码只在首次加载使用，之后筛选变化回第 1 页
  const [listRestored, setListRestored] = useState(false);
  const restoredOffsetRef = useRef(0);
  const restoredOnceRef = useRef(false);
  const [selected, setSelected] = useState<ProductReviewDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [reviewerBusy, setReviewerBusy] = useState(false);
  const [ackBusy, setAckBusy] = useState("");
  // 批量标记按 run 记录忙状态，避免同一时间重复提交
  const [ackRunBusy, setAckRunBusy] = useState("");
  // 「忽略」按 run 记录忙状态，与已处理互斥禁用
  const [ignoreRunBusy, setIgnoreRunBusy] = useState("");
  // 「取消忽略」按意见记录忙状态，与已处理/忽略共用互斥禁用
  const [unignoreBusy, setUnignoreBusy] = useState("");
  // 「撤销已处理」按意见记录忙状态，同上
  const [unackBusy, setUnackBusy] = useState("");
  // run 级撤销忙状态（值为 runId），与 run 级标记共用互斥禁用
  const [unackRunBusy, setUnackRunBusy] = useState("");
  const [unignoreRunBusy, setUnignoreRunBusy] = useState("");
  // 标记原因草稿：点「已处理/忽略」先展开原因输入（可选），确认后才提交
  const [markDraft, setMarkDraft] = useState<{
    kind: "ack" | "ignore";
    runId: string;
    noteId: string | null; // 单条锚定的意见；null 表示 run 级
    noteIds: string[];
  } | null>(null);
  const [markReason, setMarkReason] = useState("");
  const [markSubmitBusy, setMarkSubmitBusy] = useState(false);
  const [retryBusy, setRetryBusy] = useState(false);
  const [exporting, setExporting] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadList = useCallback(
    async (nextOffset: number) => {
      try {
        const page = await listProductReviews(pageSize, nextOffset, {
          status: statusFilter || undefined,
          verdict: verdictFilter || undefined,
          fetchStatus: fetchFilter || undefined,
          reviewerStatus: reviewerFilter || undefined,
          keyword: keywordFilter || undefined,
        });
        setItems(page.items);
        setTotal(page.total);
        setOffset(nextOffset);
        offsetRef.current = nextOffset;
        // 地址栏页码越界时钳到最后一页（无记录回第 1 页）
        const lastOffset =
          Math.max(0, Math.ceil(page.total / pageSize) - 1) * pageSize;
        if (nextOffset > lastOffset) {
          void loadList(lastOffset);
          return;
        }
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "读取产品审查列表失败");
      } finally {
        setLoading(false);
      }
    },
    [statusFilter, verdictFilter, fetchFilter, reviewerFilter, keywordFilter, pageSize],
  );

  // 挂载后先恢复地址栏筛选、页码与页大小，再发第一次列表请求
  useEffect(() => {
    const state = readProductListState();
    const restoredOffset = state.pageIndex * state.pageSize;
    setStatusFilter(state.status);
    setVerdictFilter(state.verdict);
    setFetchFilter(state.fetchStatus);
    setReviewerFilter(state.reviewerStatus);
    setKeywordDraft(state.keyword);
    setKeywordFilter(state.keyword);
    setPageSize(state.pageSize);
    restoredOffsetRef.current = restoredOffset;
    offsetRef.current = restoredOffset;
    setOffset(restoredOffset);
    setListRestored(true);
  }, []);

  // 恢复后用地址栏页码；此后状态或关键词变化回第 1 页重查，翻页不改变本回调
  useEffect(() => {
    if (!listRestored) return;
    const nextOffset = restoredOnceRef.current ? 0 : restoredOffsetRef.current;
    restoredOnceRef.current = true;
    void loadList(nextOffset);
  }, [listRestored, loadList]);

  useEffect(() => {
    if (!listRestored) return;
    const params = new URLSearchParams();
    if (statusFilter) params.set("status", statusFilter);
    if (verdictFilter) params.set("verdict", verdictFilter);
    if (fetchFilter) params.set("fetch", fetchFilter);
    if (reviewerFilter) params.set("reviewer", reviewerFilter);
    if (keywordFilter) params.set("q", keywordFilter);
    if (pageSize !== PAGE_SIZE) params.set("size", String(pageSize));
    if (offset > 0) params.set("page", String(Math.floor(offset / pageSize) + 1));
    const query = params.toString();
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}${query ? `?${query}` : ""}`,
    );
  }, [
    listRestored,
    statusFilter,
    verdictFilter,
    fetchFilter,
    reviewerFilter,
    keywordFilter,
    offset,
    pageSize,
  ]);

  function applyFilters() {
    setKeywordFilter(keywordDraft.trim());
  }

  /** 页码跳转：按 1 起解析，空/非数字不动作，越界钳到首/末页，跳转后清空输入。 */
  function jumpToPage() {
    const target = Number.parseInt(pageJumpDraft, 10);
    if (Number.isNaN(target)) return;
    const pageCount = Math.max(1, Math.ceil(total / pageSize));
    void loadList((Math.min(Math.max(target, 1), pageCount) - 1) * pageSize);
    setPageJumpDraft("");
  }

  function resetFilters() {
    setStatusFilter("");
    setVerdictFilter("");
    setFetchFilter("");
    setReviewerFilter("");
    setKeywordDraft("");
    setKeywordFilter("");
  }

  // 审查进行中时轮询详情与列表，完成后自动停
  useEffect(() => {
    if (!selected || selected.status !== "running") return;
    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const next = await getProductReview(selected.id);
          setSelected(next);
          await loadList(offsetRef.current);
        } catch {
          // 轮询失败静默，下一轮再试
        }
      })();
    }, 2000);
    return () => window.clearInterval(timer);
  }, [selected, loadList]);

  async function submit() {
    const trimmedTitle = title.trim();
    const trimmedUrl = url.trim();
    const trimmedPast = pastedText.trim();
    if (!trimmedTitle) {
      setError("请填写产品/平台名称");
      return;
    }
    if (!trimmedUrl && !trimmedPast) {
      setError("请提供产品网址，或粘贴页面正文/产品描述");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const payload: { title: string; url?: string; pasted_text?: string } = {
        title: trimmedTitle,
      };
      if (trimmedUrl) payload.url = trimmedUrl;
      if (trimmedPast) payload.pasted_text = trimmedPast;
      const detail = await createProductReview(payload);
      setSelected(detail);
      setTitle("");
      setUrl("");
      setPastedText("");
      await loadList(0);
      setNotice(
        detail.status === "running"
          ? "已抓取取证并发起内容审查，完成后会自动出现在详情中。"
          : "已完成取证与页面观测：未发现可审查的隐私政策文本，结论仅基于观测。",
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "创建产品审查失败");
    } finally {
      setBusy(false);
    }
  }

  async function openDetail(productId: string) {
    setError("");
    setNotice("");
    try {
      const detail = await getProductReview(productId);
      setSelected(detail);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "读取产品审查详情失败");
    }
  }

  async function runReviewer() {
    if (!selected) return;
    setReviewerBusy(true);
    setError("");
    setNotice("");
    try {
      await triggerProductReviewer(selected.id);
      const detail = await getProductReview(selected.id);
      setSelected(detail);
      setNotice("独立复核完成：意见与主结论并列展示，不改变主结论。");
      await loadList(offsetRef.current);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "独立复核失败");
      const detail = await getProductReview(selected.id).catch(() => null);
      if (detail) setSelected(detail);
    } finally {
      setReviewerBusy(false);
    }
  }

  async function retryReview() {
    if (!selected) return;
    setRetryBusy(true);
    setError("");
    setNotice("");
    try {
      await retryProductReview(selected.id);
      setSelected(await getProductReview(selected.id));
      await loadList(offsetRef.current);
      setNotice("已重新取证或重建审查，完成后会自动更新。");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "重试失败");
    } finally {
      setRetryBusy(false);
    }
  }

  async function acknowledgeNote(noteId: string, reason = ""): Promise<boolean> {
    if (!selected) return false;
    setAckBusy(noteId);
    setError("");
    try {
      await acknowledgeProductReviewerNote(selected.id, noteId, reason);
      setSelected(await getProductReview(selected.id));
      return true;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "标记复核意见失败");
      return false;
    } finally {
      setAckBusy("");
    }
  }

  async function acknowledgeRunNotes(
    runId: string,
    noteIds: string[],
    reason = "",
  ): Promise<boolean> {
    if (!selected || noteIds.length === 0) return false;
    setAckRunBusy(runId);
    setError("");
    try {
      await acknowledgeProductReviewerNotes(selected.id, noteIds, reason);
      setSelected(await getProductReview(selected.id));
      return true;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "批量标记复核意见失败");
      return false;
    } finally {
      setAckRunBusy("");
    }
  }

  async function ignoreRunNotes(
    runId: string,
    noteIds: string[],
    reason = "",
  ): Promise<boolean> {
    if (!selected || noteIds.length === 0) return false;
    setIgnoreRunBusy(runId);
    setError("");
    try {
      await ignoreProductReviewerNotes(selected.id, noteIds, reason);
      setSelected(await getProductReview(selected.id));
      return true;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "批量忽略复核意见失败");
      return false;
    } finally {
      setIgnoreRunBusy("");
    }
  }

  // 打开标记原因草稿；同一目标重复点击时保留已输入的原因
  function openMarkDraft(
    kind: "ack" | "ignore",
    runId: string,
    noteIds: string[],
    noteId: string | null,
  ) {
    const same =
      markDraft !== null &&
      markDraft.kind === kind &&
      markDraft.runId === runId &&
      markDraft.noteId === noteId;
    setMarkDraft({ kind, runId, noteId, noteIds });
    if (!same) setMarkReason("");
  }

  function closeMarkDraft() {
    setMarkDraft(null);
    setMarkReason("");
  }

  async function submitMarkDraft() {
    if (!markDraft) return;
    const reason = markReason.trim();
    setMarkSubmitBusy(true);
    const ok =
      markDraft.kind === "ack"
        ? markDraft.noteId
          ? await acknowledgeNote(markDraft.noteId, reason)
          : await acknowledgeRunNotes(markDraft.runId, markDraft.noteIds, reason)
        : await ignoreRunNotes(markDraft.runId, markDraft.noteIds, reason);
    setMarkSubmitBusy(false);
    if (ok) closeMarkDraft();
  }

  // 标记原因内联表单：单条与 run 级共用
  function renderMarkForm() {
    if (!markDraft) return null;
    const label = markDraft.kind === "ack" ? "已处理" : "忽略";
    return (
      <div className="mt-2 w-full border border-line rounded-control px-3 py-2">
        <label className="text-xs text-ink-muted" htmlFor="mark-reason-input">
          {markDraft.kind === "ack" ? "处理说明" : "忽略原因"}（可选，≤200
          字，将随标记保存并写入报告）
        </label>
        <textarea
          id="mark-reason-input"
          value={markReason}
          maxLength={200}
          rows={2}
          onChange={(event) => setMarkReason(event.target.value)}
          placeholder="记录判定依据，便于后续审计追溯"
          className="mt-1 w-full border border-line rounded-control bg-surface px-2 py-1 text-xs text-ink"
        />
        <div className="mt-1 flex justify-end gap-3">
          <button
            type="button"
            disabled={markSubmitBusy}
            onClick={() => void submitMarkDraft()}
            className="text-xs text-accent underline underline-offset-4 disabled:opacity-40"
          >
            {markSubmitBusy ? "提交中…" : `确认标记${label}`}
          </button>
          <button
            type="button"
            disabled={markSubmitBusy}
            onClick={closeMarkDraft}
            className="text-xs text-ink-muted underline underline-offset-4 disabled:opacity-40"
          >
            取消
          </button>
        </div>
      </div>
    );
  }

  async function unacknowledgeRunNotes(runId: string, noteIds: string[]) {
    if (!selected || noteIds.length === 0) return;
    setUnackRunBusy(runId);
    setError("");
    try {
      await unacknowledgeProductReviewerNotes(selected.id, noteIds);
      setSelected(await getProductReview(selected.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "批量撤销已处理失败");
    } finally {
      setUnackRunBusy("");
    }
  }

  async function unignoreRunNotes(runId: string, noteIds: string[]) {
    if (!selected || noteIds.length === 0) return;
    setUnignoreRunBusy(runId);
    setError("");
    try {
      await unignoreProductReviewerNotes(selected.id, noteIds);
      setSelected(await getProductReview(selected.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "批量撤销忽略失败");
    } finally {
      setUnignoreRunBusy("");
    }
  }

  async function unacknowledgeOne(noteId: string) {
    if (!selected) return;
    setUnackBusy(noteId);
    setError("");
    try {
      await unacknowledgeProductReviewerNotes(selected.id, [noteId]);
      setSelected(await getProductReview(selected.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "撤销已处理失败");
    } finally {
      setUnackBusy("");
    }
  }

  async function unignoreNotes(noteId: string) {
    if (!selected) return;
    setUnignoreBusy(noteId);
    setError("");
    try {
      await unignoreProductReviewerNotes(selected.id, [noteId]);
      setSelected(await getProductReview(selected.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "取消忽略复核意见失败");
    } finally {
      setUnignoreBusy("");
    }
  }

  async function exportReport(format: "md" | "docx" | "pdf") {
    if (!selected) return;
    setExporting(format);
    setError("");
    try {
      await downloadProductReviewReport(selected.id, selected.title, format);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导出报告失败");
    } finally {
      setExporting("");
    }
  }

  const observationsByKey: ProductObservation[] = selected?.observations ?? [];
  const notes: ProductReviewerNote[] = selected?.reviewer_notes ?? [];
  const noteGroups = groupNotesByRun(notes);
  const latestRun = noteGroups[0];
  const previousRun = noteGroups[1];
  const runDiff =
    latestRun && previousRun ? diffReviewerRuns(latestRun, previousRun) : null;

  return (
    <AppShell active="product-review">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-2xl text-ink">产品/平台合规审查</h1>
        </div>
        <p className="font-mono text-xs text-ink-muted">共 {total} 条产品审查</p>
      </div>

      <section className="mt-6 border border-line rounded-card shadow-card bg-surface px-6 py-6">
        <h2 className="text-sm text-ink">发起审查</h2>
        <div className="mt-4 grid gap-4 lg:grid-cols-2">
          <div>
            <label htmlFor="product-title" className="text-xs text-ink-muted">
              产品/平台名称
            </label>
            <input
              id="product-title"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="例如：示例商城 App"
              className="mt-1 h-11 w-full border border-line rounded-control bg-surface px-3 text-sm text-ink outline-none focus:border-ink"
            />
          </div>
          <div>
            <label htmlFor="product-url" className="text-xs text-ink-muted">
              产品网址（可选，与正文至少填一项）
            </label>
            <input
              id="product-url"
              value={url}
              onChange={(event) => setUrl(event.target.value)}
              placeholder="https://example.com/"
              className="mt-1 h-11 w-full border border-line rounded-control bg-surface px-3 font-mono text-sm text-ink outline-none focus:border-ink"
            />
          </div>
        </div>
        <div className="mt-4">
          <label htmlFor="product-pasted" className="text-xs text-ink-muted">
            粘贴页面正文/产品描述（抓取失败或页面由 JS 渲染时使用）
          </label>
          <textarea
            id="product-pasted"
            rows={4}
            value={pastedText}
            onChange={(event) => setPastedText(event.target.value)}
            placeholder="粘贴产品页可读正文、产品介绍或隐私政策文本；基于粘贴文本时无法观测页面结构。"
            className="mt-1 w-full border border-line rounded-control bg-surface p-2 text-xs leading-6 text-ink outline-none focus:border-ink"
          />
        </div>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
          <p className="text-xs leading-5 text-ink-muted">
            仅抓取公开页面，不执行 JS、不带登录态；单页上限 2 MB。无隐私政策入口将直接判定为「发现高风险项」。
          </p>
          <button
            type="button"
            onClick={() => void submit()}
            disabled={busy}
            className="h-11 border border-ink px-5 text-sm text-ink transition-colors duration-150 hover:bg-ink hover:text-paper disabled:opacity-40"
          >
            {busy ? "提交中…" : "发起产品审查"}
          </button>
        </div>
      </section>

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
        <div className="flex items-center justify-between border-b border-line pb-2">
          <h2 className="text-sm text-ink">审查记录</h2>
          <span className="text-xs text-ink-muted">按创建时间倒序</span>
        </div>
        <div className="mt-3 flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1 text-xs text-ink-muted">
            状态
            <select
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value)}
              className="h-9 min-w-[120px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
            >
              <option value="">全部</option>
              <option value="running">审查中</option>
              <option value="completed">已完成</option>
              <option value="failed">失败</option>
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-ink-muted">
            结论
            <select
              value={verdictFilter}
              onChange={(event) => setVerdictFilter(event.target.value)}
              className="h-9 min-w-[120px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
            >
              <option value="">全部</option>
              <option value="high_risk">发现高风险项</option>
              <option value="attention">发现需关注项</option>
              <option value="no_issue">未发现明显问题</option>
              <option value="pending">未定稿</option>
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-ink-muted">
            取证
            <select
              value={fetchFilter}
              onChange={(event) => setFetchFilter(event.target.value)}
              className="h-9 min-w-[110px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
            >
              <option value="">全部</option>
              <option value="ok">抓取成功</option>
              <option value="failed">抓取失败</option>
              <option value="skipped">未抓取</option>
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-ink-muted">
            复核
            <select
              value={reviewerFilter}
              onChange={(event) => setReviewerFilter(event.target.value)}
              className="h-9 min-w-[110px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
            >
              <option value="">全部</option>
              <option value="none">尚未复核</option>
              <option value="ok">复核完成</option>
              <option value="failed">复核失败</option>
            </select>
          </label>
          <label className="flex flex-col gap-1 text-xs text-ink-muted">
            产品名称
            <input
              value={keywordDraft}
              onChange={(event) => setKeywordDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") applyFilters();
              }}
              placeholder="按标题筛选"
              className="h-9 w-[200px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
            />
          </label>
          <button
            type="button"
            onClick={() => applyFilters()}
            className="h-9 border border-ink px-4 text-xs text-ink transition-colors duration-150 hover:bg-ink hover:text-paper"
          >
            查询
          </button>
          <button
            type="button"
            onClick={() => resetFilters()}
            className="h-9 text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
          >
            重置
          </button>
        </div>
        {loading ? (
          <p className="py-10 text-xs text-ink-muted">正在加载…</p>
        ) : items.length === 0 ? (
          <div className="py-12 text-center">
            <p className="text-sm text-ink">
              {statusFilter || verdictFilter || fetchFilter || reviewerFilter || keywordFilter
                ? "没有符合筛选条件的记录"
                : "还没有产品审查记录"}
            </p>
            <p className="mt-2 text-xs text-ink-muted">
              {statusFilter || verdictFilter || fetchFilter || reviewerFilter || keywordFilter
                ? "可调整状态、结论、取证、复核或产品名称后重试，或重置筛选。"
                : "在上方输入产品网址或粘贴正文后发起审查，页面观测与隐私政策结论会出现在这里。"}
            </p>
          </div>
        ) : (
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-line text-xs uppercase tracking-wider text-ink-muted">
                <th className="py-2 pr-4 font-normal">产品/平台</th>
                <th className="hidden py-2 pr-4 font-normal sm:table-cell">取证</th>
                <th className="hidden py-2 pr-4 font-normal md:table-cell">政策</th>
                <th className="py-2 pr-4 font-normal">结论</th>
                <th className="hidden py-2 pr-4 font-normal lg:table-cell">复核</th>
                <th className="hidden py-2 pr-4 font-normal lg:table-cell">创建时间</th>
                <th className="py-2 text-right font-normal">操作</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id} className="border-b border-line align-middle">
                  <td className="py-3 pr-4">
                    <span className="block max-w-[32ch] truncate text-sm text-ink">
                      {item.title}
                    </span>
                    <span className="font-mono text-xs text-ink-muted">
                      {item.source_kind === "pasted" ? "粘贴正文" : "在线抓取"} ·{" "}
                      <span className={STATUS_COLOR[item.status] ?? ""}>
                        {STATUS_LABEL[item.status] ?? item.status}
                      </span>
                    </span>
                  </td>
                  <td className="hidden py-3 pr-4 font-mono text-xs text-ink-muted sm:table-cell">
                    {FETCH_LABEL[item.fetch_status] ?? item.fetch_status}
                  </td>
                  <td className="hidden py-3 pr-4 text-xs text-ink-muted md:table-cell">
                    {POLICY_LABEL[item.policy_status] ?? item.policy_status}
                  </td>
                  <td className="py-3 pr-4 text-xs">
                    <span className={VERDICT_COLOR[item.verdict] ?? "text-ink-muted"}>
                      {item.verdict_label || "未定稿"}
                    </span>
                  </td>
                  <td className="hidden py-3 pr-4 text-xs text-ink-muted lg:table-cell">
                    {REVIEWER_LABEL[item.reviewer_status] ?? item.reviewer_status}
                  </td>
                  <td className="hidden py-3 pr-4 font-mono text-xs text-ink-muted lg:table-cell">
                    {formatTime(item.created_at)}
                  </td>
                  <td className="py-3 text-right">
                    <button
                      type="button"
                      onClick={() => void openDetail(item.id)}
                      className="text-xs text-accent underline underline-offset-4"
                    >
                      查看详情
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {items.length > 0 ? (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-xs text-ink-muted">
            <span className="flex items-center gap-2 font-mono">
              共 {total} 条
              <label className="flex items-center gap-1 font-sans">
                每页
                <select
                  value={pageSize}
                  onChange={(event) => {
                    setPageSize(Number(event.target.value));
                    setOffset(0);
                    offsetRef.current = 0;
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
            </span>
            <div className="flex items-center gap-4">
              <button
                type="button"
                onClick={() => void loadList(Math.max(0, offset - pageSize))}
                disabled={offset === 0}
                className="h-9 border border-line rounded-control px-3 disabled:opacity-40"
              >
                上一页
              </button>
              <span className="font-mono">
                第 {Math.floor(offset / pageSize) + 1} /{" "}
                {Math.max(1, Math.ceil(total / pageSize))} 页
              </span>
              <label className="flex items-center gap-1">
                跳至
                <input
                  value={pageJumpDraft}
                  onChange={(event) => setPageJumpDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") jumpToPage();
                  }}
                  inputMode="numeric"
                  placeholder={String(Math.floor(offset / pageSize) + 1)}
                  aria-label="跳转页码"
                  className="h-9 w-12 border border-line rounded-control bg-surface px-1 text-center font-mono text-xs text-ink outline-none focus:border-ink"
                />
                <button
                  type="button"
                  onClick={jumpToPage}
                  className="text-ink underline underline-offset-4"
                >
                  跳转
                </button>
              </label>
              <button
                type="button"
                onClick={() => void loadList(offset + pageSize)}
                disabled={offset + pageSize >= total}
                className="h-9 border border-line rounded-control px-3 disabled:opacity-40"
              >
                下一页
              </button>
            </div>
          </div>
        ) : null}
      </section>

      {selected ? (
        <section className="mt-10 border-t border-line pt-6">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <h2 className="font-serif text-xl text-ink">{selected.title}</h2>
              <p className="mt-1 text-xs text-ink-muted">
                <span className={STATUS_COLOR[selected.status] ?? ""}>
                  {STATUS_LABEL[selected.status] ?? selected.status}
                </span>
                {" · "}
                <span className={VERDICT_COLOR[selected.verdict] ?? "text-ink-muted"}>
                  {selected.verdict_label || "结论未定稿"}
                </span>
                {" · 复核："}
                {REVIEWER_LABEL[selected.reviewer_status] ?? selected.reviewer_status}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {selected.status === "failed" ? (
                <button
                  type="button"
                  onClick={() => void retryReview()}
                  disabled={retryBusy}
                  className="h-9 border border-ink px-3 text-xs text-ink transition-colors duration-150 hover:bg-ink hover:text-paper disabled:opacity-40"
                >
                  {retryBusy ? "重试中…" : "重试审查"}
                </button>
              ) : null}
              <button
                type="button"
                onClick={() => void exportReport("md")}
                disabled={Boolean(exporting) || selected.status !== "completed"}
                className="h-9 border border-line rounded-control px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
              >
                {exporting === "md" ? "导出中…" : "导出 Markdown"}
              </button>
              <button
                type="button"
                onClick={() => void exportReport("docx")}
                disabled={Boolean(exporting) || selected.status !== "completed"}
                className="h-9 border border-line rounded-control px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
              >
                {exporting === "docx" ? "导出中…" : "导出 Word"}
              </button>
              <button
                type="button"
                onClick={() => void exportReport("pdf")}
                disabled={Boolean(exporting) || selected.status !== "completed"}
                className="h-9 border border-line rounded-control px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
              >
                {exporting === "pdf" ? "导出中…" : "导出 PDF"}
              </button>
            </div>
          </div>

          {selected.fetch_error ? (
            <p role="alert" className="mt-3 border-l-2 border-danger pl-3 text-xs text-danger">
              {selected.fetch_error}
            </p>
          ) : null}
          {selected.content_warning ? (
            <p className="mt-2 border-l-2 border-warn pl-3 text-xs text-warn">
              {selected.content_warning}
            </p>
          ) : null}

          <dl className="mt-4 grid grid-cols-2 gap-3 border-t border-line pt-4 text-xs text-ink-muted md:grid-cols-4">
            <div>
              <dt>输入网址</dt>
              <dd className="truncate font-mono text-ink" title={selected.input_url}>
                {selected.input_url || "—"}
              </dd>
            </div>
            <div>
              <dt>取证来源</dt>
              <dd className="text-ink">
                {selected.source_kind === "pasted" ? "粘贴正文" : "在线抓取"}
                {" · "}
                {FETCH_LABEL[selected.fetch_status] ?? selected.fetch_status}
              </dd>
            </div>
            <div>
              <dt>隐私政策</dt>
              <dd className="text-ink">
                {POLICY_LABEL[selected.policy_status] ?? selected.policy_status}
              </dd>
            </div>
            <div>
              <dt>快照 SHA-256</dt>
              <dd className="truncate font-mono text-ink" title={selected.html_sha256}>
                {selected.html_sha256 ? `${selected.html_sha256.slice(0, 16)}…` : "—"}
              </dd>
            </div>
          </dl>
          {selected.policy_url ? (
            <p className="mt-2 truncate font-mono text-xs text-ink-muted">
              政策地址：{selected.policy_url}
            </p>
          ) : null}

          <div className="mt-6">
            <h3 className="text-xs uppercase tracking-wider text-ink-muted">
              页面可观测事实
            </h3>
            <table className="mt-2 w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-line text-xs text-ink-muted">
                  <th className="py-2 pr-3 font-normal">观测项</th>
                  <th className="py-2 pr-3 font-normal">结果</th>
                  <th className="py-2 pr-3 font-normal">严重度</th>
                  <th className="py-2 font-normal">证据</th>
                </tr>
              </thead>
              <tbody>
                {observationsByKey.map((item) => (
                  <tr key={item.key} className="border-b border-line align-top">
                    <td className="py-2 pr-3 text-ink">{item.label}</td>
                    <td className="py-2 pr-3 text-ink-muted">
                      {OBS_STATUS_LABEL[item.status] ?? item.status}
                    </td>
                    <td
                      className={`py-2 pr-3 ${SEVERITY_COLOR[item.severity] ?? "text-ink-muted"}`}
                    >
                      {SEVERITY_LABEL[item.severity] ?? item.severity}
                    </td>
                    <td className="py-2 text-ink-muted">{item.evidence || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-xs leading-5 text-ink-muted">
              观测为启发式：{observationsByKey[0]?.heuristic ?? ""}
              {observationsByKey.length > 0 ? " 等。" : ""}报告附录逐项列出方法与误报提示。
            </p>
          </div>

          <div className="mt-6 grid gap-6 lg:grid-cols-2">
            <div>
              <h3 className="text-xs uppercase tracking-wider text-ink-muted">
                隐私政策内容审查
              </h3>
              {selected.review_summary ? (
                <div className="mt-2 text-xs leading-7 text-ink">
                  <p>
                    结论 {selected.review_summary.findings_count} 条（高{" "}
                    {selected.review_summary.high} / 中 {selected.review_summary.medium} / 低{" "}
                    {selected.review_summary.low}，缺口 {selected.review_summary.gap_count}）；
                    规则集 {selected.review_summary.rule_set_version || "—"}
                  </p>
                  {selected.review_id ? (
                    <Link
                      href={`/reviews/${selected.review_id}`}
                      className="mt-1 inline-block text-xs text-accent underline underline-offset-4"
                    >
                      去逐条复核（采纳 / 驳回 / 意见留痕）
                    </Link>
                  ) : null}
                </div>
              ) : (
                <p className="mt-2 text-xs leading-7 text-ink-muted">
                  未发现可审查的隐私政策文本，内容审查未执行。建议补充公开可访问的隐私政策后重新发起。
                </p>
              )}
            </div>

            <div>
              <div className="flex items-center justify-between">
                <h3 className="text-xs uppercase tracking-wider text-ink-muted">
                  独立复核意见
                </h3>
                <button
                  type="button"
                  onClick={() => void runReviewer()}
                  disabled={
                    reviewerBusy ||
                    selected.status !== "completed"
                  }
                  className="h-9 border border-ink px-3 text-xs text-ink transition-colors duration-150 hover:bg-ink hover:text-paper disabled:opacity-40"
                >
                  {reviewerBusy ? "复核中…" : "发起独立复核"}
                </button>
              </div>
              <p className="mt-2 text-xs leading-5 text-ink-muted">
                复核由独立 AI 角色完成：只出意见（支持/质疑/补充），不改变主结论、不否决报告；最终裁决人为合规人员。
                需在服务端开启 IDCA_REVIEWER_ENABLED。
              </p>
              {latestRun && previousRun && runDiff ? (
                <details
                  key={`${selected.id}-${latestRun.runId}-${previousRun.runId}`}
                  className="mt-2 border border-line rounded-control px-3 py-2"
                >
                  <summary className="cursor-pointer text-xs text-ink-muted">
                    对比最近两次复核：{formatTime(previousRun.createdAt)} →{" "}
                    {formatTime(latestRun.createdAt)}
                  </summary>
                  <p className="mt-2 text-xs leading-5 text-ink-muted">
                    上次 {previousRun.notes.length} 条（{previousRun.model || "—"}）→ 本次{" "}
                    {latestRun.notes.length} 条（{latestRun.model || "—"}）；新增{" "}
                    {runDiff.added.length}、不再提出 {runDiff.resolved.length}、立场变化{" "}
                    {runDiff.changed.length}、延续 {runDiff.same.length}。
                  </p>
                  <ul className="mt-1 space-y-1 text-xs leading-5">
                    {runDiff.added.length ? (
                      <li className="text-warn">新增：{runDiff.added.join("、")}</li>
                    ) : null}
                    {runDiff.resolved.length ? (
                      <li className="text-ok">
                        不再提出：{runDiff.resolved.join("、")}
                      </li>
                    ) : null}
                    {runDiff.changed.length ? (
                      <li className="text-accent">
                        立场变化：{runDiff.changed.join("、")}
                      </li>
                    ) : null}
                    {runDiff.same.length ? (
                      <li className="text-ink-muted">延续：{runDiff.same.join("、")}</li>
                    ) : null}
                  </ul>
                  {runDiff.added.length +
                    runDiff.resolved.length +
                    runDiff.changed.length ===
                  0 ? (
                    <p className="mt-1 text-xs text-ink-muted">
                      两次复核的目标与立场一致。
                    </p>
                  ) : null}
                </details>
              ) : null}
              {selected.reviewer_error ? (
                <p className="mt-2 text-xs text-danger">{selected.reviewer_error}</p>
              ) : null}
              {noteGroups.length === 0 ? (
                <p className="mt-2 text-xs text-ink-muted">尚未执行独立复核。</p>
              ) : (
                noteGroups.map((group, groupIndex) => (
                  <details
                    key={group.runId}
                    open={groupIndex === 0}
                    className="mt-2 border border-line rounded-control px-3 py-2"
                  >
                    <summary className="cursor-pointer text-xs text-ink-muted">
                      {groupIndex === 0 ? "最近一次复核" : "历史复核"} ·{" "}
                      {group.model || "—"} · Prompt {group.promptVersion || "—"} ·{" "}
                      {formatTime(group.createdAt)} · {group.notes.length} 条
                    </summary>
                    {(() => {
                      const pending = group.notes.filter(
                        (note) => !note.acknowledged_at && !note.ignored_at,
                      );
                      const acknowledged = group.notes.filter(
                        (note) => note.acknowledged_at,
                      );
                      const ignored = group.notes.filter((note) => note.ignored_at);
                      if (
                        pending.length === 0 &&
                        acknowledged.length === 0 &&
                        ignored.length === 0
                      ) {
                        return null;
                      }
                      const busy =
                        Boolean(ackRunBusy) ||
                        Boolean(ignoreRunBusy) ||
                        Boolean(unackRunBusy) ||
                        Boolean(unignoreRunBusy) ||
                        Boolean(ackBusy) ||
                        Boolean(unackBusy) ||
                        Boolean(unignoreBusy) ||
                        Boolean(markSubmitBusy);
                      const runDraftOpen =
                        markDraft !== null &&
                        markDraft.noteId === null &&
                        markDraft.runId === group.runId;
                      return (
                        <div className="mt-2 flex flex-wrap justify-end gap-3">
                          {runDraftOpen ? renderMarkForm() : null}
                          {pending.length > 0 && !runDraftOpen ? (
                            <>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() =>
                                  openMarkDraft(
                                    "ack",
                                    group.runId,
                                    pending.map((note) => note.id),
                                    null,
                                  )
                                }
                                className="text-xs text-accent underline underline-offset-4 disabled:opacity-40"
                              >
                                {ackRunBusy === group.runId
                                  ? "处理中…"
                                  : `本 run 全部标记已处理（${pending.length}）`}
                              </button>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() =>
                                  openMarkDraft(
                                    "ignore",
                                    group.runId,
                                    pending.map((note) => note.id),
                                    null,
                                  )
                                }
                                className="text-xs text-ink-muted underline underline-offset-4 disabled:opacity-40"
                              >
                                {ignoreRunBusy === group.runId
                                  ? "处理中…"
                                  : `本 run 全部忽略（${pending.length}）`}
                              </button>
                            </>
                          ) : null}
                          {acknowledged.length > 0 ? (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() =>
                                void unacknowledgeRunNotes(
                                  group.runId,
                                  acknowledged.map((note) => note.id),
                                )
                              }
                              className="text-xs text-ink-muted underline underline-offset-4 disabled:opacity-40"
                            >
                              {unackRunBusy === group.runId
                                ? "处理中…"
                                : `本 run 全部撤销已处理（${acknowledged.length}）`}
                            </button>
                          ) : null}
                          {ignored.length > 0 ? (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() =>
                                void unignoreRunNotes(
                                  group.runId,
                                  ignored.map((note) => note.id),
                                )
                              }
                              className="text-xs text-ink-muted underline underline-offset-4 disabled:opacity-40"
                            >
                              {unignoreRunBusy === group.runId
                                ? "处理中…"
                                : `本 run 全部撤销忽略（${ignored.length}）`}
                            </button>
                          ) : null}
                        </div>
                      );
                    })()}
                    <ul className="mt-2 space-y-2">
                      {group.notes.map((note) => (
                        <li key={note.id} className="border-l-2 border-line pl-3 text-xs">
                          <p className="text-xs text-ink-muted">
                            <span
                              className={
                                note.stance === "question"
                                  ? "text-warn"
                                  : note.stance === "supplement"
                                    ? "text-accent"
                                    : "text-ok"
                              }
                            >
                              {STANCE_LABEL[note.stance] ?? note.stance}
                            </span>
                            {" · "}
                            {note.target_type}:{note.target_key}
                            {note.quote ? ` · 「${note.quote.slice(0, 40)}」` : ""}
                          </p>
                          <p className="mt-1 leading-6 text-ink">{note.comment}</p>
                          <p className="mt-1 text-xs text-ink-muted">
                            {note.ignored_at ? (
                              <>
                                {`已忽略 · ${note.ignored_by || "—"} · ${formatTime(note.ignored_at)}${note.ignored_reason ? ` · 原因：${note.ignored_reason}` : ""}`}
                                <span className="px-2">·</span>
                                <button
                                  type="button"
                                  onClick={() => void unignoreNotes(note.id)}
                                  disabled={
                                    unignoreBusy === note.id ||
                                    Boolean(ignoreRunBusy) ||
                                    Boolean(ackRunBusy)
                                  }
                                  className="text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                                >
                                  {unignoreBusy === note.id ? "处理中…" : "取消忽略"}
                                </button>
                              </>
                            ) : note.acknowledged_at ? (
                              <>
                                {`已处理 · ${note.acknowledged_by || "—"} · ${formatTime(note.acknowledged_at)}${note.acknowledged_reason ? ` · 原因：${note.acknowledged_reason}` : ""}`}
                                <span className="px-2">·</span>
                                <button
                                  type="button"
                                  onClick={() => void unacknowledgeOne(note.id)}
                                  disabled={
                                    unackBusy === note.id ||
                                    Boolean(ignoreRunBusy) ||
                                    Boolean(ackRunBusy)
                                  }
                                  className="text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                                >
                                  {unackBusy === note.id ? "处理中…" : "撤销已处理"}
                                </button>
                              </>
                            ) : (
                              <>
                                <button
                                  type="button"
                                  onClick={() =>
                                    openMarkDraft("ack", group.runId, [note.id], note.id)
                                  }
                                  disabled={
                                    ackBusy === note.id ||
                                    Boolean(ignoreRunBusy) ||
                                    Boolean(markSubmitBusy)
                                  }
                                  className="text-accent underline underline-offset-4 disabled:opacity-40"
                                >
                                  {ackBusy === note.id ? "处理中…" : "标记已处理"}
                                </button>
                                <span className="px-2">·</span>
                                <button
                                  type="button"
                                  onClick={() =>
                                    openMarkDraft("ignore", group.runId, [note.id], note.id)
                                  }
                                  disabled={
                                    Boolean(ignoreRunBusy) ||
                                    Boolean(ackRunBusy) ||
                                    ackBusy === note.id ||
                                    Boolean(markSubmitBusy)
                                  }
                                  className="text-ink-muted underline underline-offset-4 disabled:opacity-40"
                                >
                                  {ignoreRunBusy === group.runId ? "处理中…" : "忽略"}
                                </button>
                              </>
                            )}
                          </p>
                          {markDraft !== null &&
                          markDraft.noteId === note.id &&
                          !note.acknowledged_at &&
                          !note.ignored_at
                            ? renderMarkForm()
                            : null}
                        </li>
                      ))}
                    </ul>
                  </details>
                ))
              )}
            </div>
          </div>
        </section>
      ) : null}
    </AppShell>
  );
}