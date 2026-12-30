"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import AppShell from "@/components/AppShell";
import LawImpactNoticeInbox from "@/components/LawImpactNoticeInbox";
import WorkbenchContinuePanel from "@/components/WorkbenchContinuePanel";
import {
  ApiError,
  batchCreateReviews,
  createReview,
  getReviewStats,
  getRuleSetMeta,
  listDocuments,
  listReviews,
  retryReview,
  uploadDocument,
} from "@/lib/api";
import type { DocumentItem, ReviewStats, ReviewSummary } from "@/lib/types";

const PAGE_SIZE_OPTIONS = [10, 20, 50] as const;
const DEFAULT_REVIEW_PAGE_SIZE = 10;
// 「最近文档」默认每页条数；请求时多取一条用来判断是否还有下一页
const DEFAULT_DOC_PAGE_SIZE = 20;
// P0-2：首页「转到文档审查」经查询参数带入的问题草稿与仅文件名列表（不含文件本体）。
const DRAFT_QUESTION_MAX_CHARS = 2000;
const DRAFT_FILES_MAX = 20;
const DRAFT_FILE_NAME_MAX_CHARS = 200;

const REVIEW_STATUS_VALUES = ["pending", "running", "completed", "failed"];

const REVIEW_STATUS_FILTERS = [
  { value: "all", label: "全部状态" },
  { value: "pending", label: "排队中" },
  { value: "running", label: "审查中" },
  { value: "completed", label: "已完成" },
  { value: "failed", label: "失败" },
] as const;

/** 从地址栏读取审查列表的页码（1 起，转 0 起）与状态筛选；非法值回落默认。 */
function readReviewListState(): {
  page: number;
  status: string;
  keyword: string;
  documentId: string;
  size: number;
} {
  if (typeof window === "undefined") {
    return {
      page: 0,
      status: "all",
      keyword: "",
      documentId: "",
      size: DEFAULT_REVIEW_PAGE_SIZE,
    };
  }
  const params = new URLSearchParams(window.location.search);
  const rawPage = Number.parseInt(params.get("page") ?? "1", 10);
  const page = Number.isInteger(rawPage) && rawPage >= 1 ? rawPage - 1 : 0;
  const status = params.get("status") ?? "all";
  const rawSize = Number.parseInt(params.get("size") ?? "", 10);
  const size = (PAGE_SIZE_OPTIONS as readonly number[]).includes(rawSize)
    ? rawSize
    : DEFAULT_REVIEW_PAGE_SIZE;
  return {
    page,
    status: REVIEW_STATUS_VALUES.includes(status) ? status : "all",
    keyword: (params.get("q") ?? "").trim().slice(0, 100),
    documentId: (params.get("rdoc") ?? "").trim().slice(0, 64),
    size,
  };
}

/** 从地址栏读取「最近文档」的页大小、页码（1 起）与搜索词；非法值回落默认。 */
function readDocListState(): { offset: number; query: string; size: number } {
  if (typeof window === "undefined") {
    return { offset: 0, query: "", size: DEFAULT_DOC_PAGE_SIZE };
  }
  const params = new URLSearchParams(window.location.search);
  const rawSize = Number.parseInt(params.get("dsize") ?? "", 10);
  const size = (PAGE_SIZE_OPTIONS as readonly number[]).includes(rawSize)
    ? rawSize
    : DEFAULT_DOC_PAGE_SIZE;
  const rawPage = Number.parseInt(params.get("dpage") ?? "1", 10);
  const page = Number.isInteger(rawPage) && rawPage >= 1 ? rawPage - 1 : 0;
  return {
    offset: page * size,
    query: (params.get("dq") ?? "").trim().slice(0, 100),
    size,
  };
}

/** 从地址栏读取首页带入的问题草稿与文件名（仅文件名，未上传、未读取正文）。 */
function readCarryOverDraft(): { question: string; files: string[] } {
  if (typeof window === "undefined") return { question: "", files: [] };
  const params = new URLSearchParams(window.location.search);
  const question = (params.get("draft") ?? "").trim().slice(0, DRAFT_QUESTION_MAX_CHARS);
  const files: string[] = [];
  const seen = new Set<string>();
  for (const raw of params.getAll("file")) {
    const name = raw.trim().slice(0, DRAFT_FILE_NAME_MAX_CHARS);
    if (!name || seen.has(name)) continue;
    seen.add(name);
    files.push(name);
    if (files.length >= DRAFT_FILES_MAX) break;
  }
  return { question, files };
}

const SCOPES = [
  { value: "auto", label: "自动识别" },
  { value: "full", label: "完整政策" },
  { value: "fragment", label: "节选片段" },
] as const;

type ScopeValue = (typeof SCOPES)[number]["value"];

const STATUS_LABEL: Record<string, string> = {
  parsed: "已解析",
  uploaded: "待解析",
  failed: "解析失败",
};

const STATUS_COLOR: Record<string, string> = {
  parsed: "text-ok",
  uploaded: "text-warn",
  failed: "text-danger",
};

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function formatTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

function formatDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return "0 秒";
  if (seconds < 60) return `${Math.round(seconds)} 秒`;
  return `${(seconds / 60).toFixed(1)} 分钟`;
}

export default function WorkbenchPage() {
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [reviews, setReviews] = useState<ReviewSummary[]>([]);
  const [reviewTotal, setReviewTotal] = useState(0);
  const [stats, setStats] = useState<ReviewStats | null>(null);
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([]);
  const [pageIndex, setPageIndex] = useState(0);
  // 审查记录页码跳转输入草稿：跳转后清空，占位符显示当前页
  const [reviewJumpDraft, setReviewJumpDraft] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  // 审查记录的文档维度筛选：选项来自「最近文档」当前页，地址栏带 rdoc
  const [docFilter, setDocFilter] = useState("");
  const [listRestored, setListRestored] = useState(false);
  // 「最近文档」按文件名搜索与分页（多取一条判断是否还有下一页）
  const [docOffset, setDocOffset] = useState(0);
  const [docQuery, setDocQuery] = useState("");
  const [docKeyword, setDocKeyword] = useState("");
  const [docHasMore, setDocHasMore] = useState(false);
  const [reviewPageSize, setReviewPageSize] = useState(DEFAULT_REVIEW_PAGE_SIZE);
  const [docPageSize, setDocPageSize] = useState(DEFAULT_DOC_PAGE_SIZE);
  // 审查记录按文件名搜索（写入 URL 的 q 参数，与状态下拉一致）
  const [reviewKeywordInput, setReviewKeywordInput] = useState("");
  const [reviewQuery, setReviewQuery] = useState("");
  const [scope, setScope] = useState<ScopeValue>("auto");
  const [ruleVersion, setRuleVersion] = useState("");
  const [ruleCount, setRuleCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [dragging, setDragging] = useState(false);
  // P0-2：从首页草稿带入的问题与文件名，仅在页面展示 / 复制，不自动上传或提交。
  const [draftQuestion, setDraftQuestion] = useState("");
  const [draftFileNames, setDraftFileNames] = useState<string[]>([]);
  const [draftCopyNotice, setDraftCopyNotice] = useState("");

  const refresh = useCallback(
    async (
      index = pageIndex,
      status = statusFilter,
      docIndex = docOffset,
      keyword = docQuery,
    ) => {
      try {
        const [documentList, reviewPage, reviewStats] = await Promise.all([
          listDocuments(docPageSize + 1, docIndex, keyword),
          // 默认视图不携带状态参数，避免后端把 "all" 当作非法枚举
          listReviews(
            reviewPageSize,
            index * reviewPageSize,
            status === "all" ? "" : status,
            reviewQuery,
            docFilter,
          ),
          getReviewStats(),
        ]);
        setDocuments(documentList.slice(0, docPageSize));
        setDocHasMore(documentList.length > docPageSize);
        if (docIndex > 0 && documentList.length === 0) {
          // 手改链接等造成的越界页：安全地回落到第 1 页
          setDocOffset(0);
        }
        setReviews(reviewPage.items);
        setReviewTotal(reviewPage.total);
        setStats(reviewStats);
        setError("");
        const lastPage = Math.max(
          0,
          Math.ceil(reviewPage.total / reviewPageSize) - 1,
        );
        if (index > lastPage) {
          // 筛选或记录数变化后页码越界：回落到最后一页
          setPageIndex(lastPage);
        }
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "加载文档失败");
      } finally {
        setLoading(false);
      }
    },
    [
      pageIndex,
      statusFilter,
      docFilter,
      docOffset,
      docQuery,
      reviewQuery,
      reviewPageSize,
      docPageSize,
    ],
  );

  // 先恢复地址栏里的筛选与页码，再发第一次列表请求（避免先请求默认视图再纠正）
  useEffect(() => {
    const state = readReviewListState();
    setStatusFilter(state.status);
    setDocFilter(state.documentId);
    setPageIndex(state.page);
    setReviewKeywordInput(state.keyword);
    setReviewQuery(state.keyword);
    setReviewPageSize(state.size);
    const docState = readDocListState();
    setDocOffset(docState.offset);
    setDocQuery(docState.query);
    setDocKeyword(docState.query);
    setDocPageSize(docState.size);
    const carryOver = readCarryOverDraft();
    setDraftQuestion(carryOver.question);
    setDraftFileNames(carryOver.files);
    setListRestored(true);
  }, []);

  useEffect(() => {
    if (!listRestored) return;
    const params = new URLSearchParams();
    if (statusFilter !== "all") params.set("status", statusFilter);
    if (docFilter) params.set("rdoc", docFilter);
    if (reviewQuery) params.set("q", reviewQuery);
    if (reviewPageSize !== DEFAULT_REVIEW_PAGE_SIZE) {
      params.set("size", String(reviewPageSize));
    }
    if (pageIndex > 0) params.set("page", String(pageIndex + 1));
    if (docQuery) params.set("dq", docQuery);
    if (docPageSize !== DEFAULT_DOC_PAGE_SIZE) {
      params.set("dsize", String(docPageSize));
    }
    if (docOffset > 0) {
      params.set("dpage", String(Math.floor(docOffset / docPageSize) + 1));
    }
    // 保留首页带入的草稿参数，刷新后仍可看到同一份问题与文件名；清空后自动从地址栏移除。
    if (draftQuestion) params.set("draft", draftQuestion);
    for (const name of draftFileNames) params.append("file", name);
    const query = params.toString();
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}${query ? `?${query}` : ""}`,
    );
  }, [
    listRestored,
    statusFilter,
    docFilter,
    reviewQuery,
    reviewPageSize,
    pageIndex,
    docQuery,
    docPageSize,
    docOffset,
    draftQuestion,
    draftFileNames,
  ]);

  useEffect(() => {
    if (!listRestored) return;
    // 会话由 httpOnly Cookie 承载，401 时由 api 层自动续期或跳回登录页
    void refresh();
    void getRuleSetMeta()
      .then((meta) => {
        setRuleVersion(meta.version);
        setRuleCount(meta.count);
      })
      .catch(() => {
        setRuleVersion("");
        setRuleCount(0);
      });
  }, [refresh, listRestored]);

  /** 审查记录页码跳转：按 1 起解析，空/非数字不动作，越界钳到首/末页，跳转后清空输入。 */
  function jumpReviewPage() {
    const target = Number.parseInt(reviewJumpDraft, 10);
    if (Number.isNaN(target)) return;
    const pageCount = Math.max(1, Math.ceil(reviewTotal / reviewPageSize));
    setPageIndex(Math.min(Math.max(target, 1), pageCount) - 1);
    setReviewJumpDraft("");
  }

  // 有审查在后台执行时自动刷新列表，避免用户手动刷页面
  const hasRunning =
    reviews.some((review) => review.status === "running" || review.status === "pending") ||
    (stats?.running ?? 0) > 0;

  const parsedDocIds = documents
    .filter((document) => document.status === "parsed")
    .map((document) => document.id);
  const allParsedSelected =
    parsedDocIds.length > 0 && parsedDocIds.every((id) => selectedDocIds.includes(id));

  function toggleDoc(documentId: string) {
    setSelectedDocIds((current) =>
      current.includes(documentId)
        ? current.filter((id) => id !== documentId)
        : [...current, documentId],
    );
  }

  function toggleAllDocs() {
    setSelectedDocIds(allParsedSelected ? [] : parsedDocIds);
  }

  function applyDocSearch() {
    const keyword = docKeyword.trim();
    setDocOffset(0);
    setDocQuery(keyword);
  }

  function applyReviewSearch() {
    setReviewQuery(reviewKeywordInput.trim());
    setPageIndex(0);
  }

  function clearCarryOverDraft() {
    setDraftQuestion("");
    setDraftFileNames([]);
    setDraftCopyNotice("");
  }

  async function copyDraftQuestion() {
    if (!draftQuestion) return;
    try {
      await navigator.clipboard.writeText(draftQuestion);
      setDraftCopyNotice("已复制问题");
    } catch {
      setDraftCopyNotice("复制失败，请手动选中文字复制");
    }
    window.setTimeout(() => setDraftCopyNotice(""), 2200);
  }

  async function runBatchReviews() {
    if (selectedDocIds.length === 0) return;
    setBusy("正在批量发起审查…");
    setError("");
    setNotice("");
    try {
      const result = await batchCreateReviews(selectedDocIds);
      setSelectedDocIds([]);
      // 新审查按创建时间倒序排在最前：回到第 1 页才能看到刚发起的记录
      setPageIndex(0);
      await refresh(0);
      const skipped = result.skipped.length
        ? `，跳过 ${result.skipped.length} 条（${result.skipped[0].reason}）`
        : "";
      setNotice(`已发起 ${result.created.length} 条审查${skipped}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "批量发起审查失败");
    } finally {
      setBusy("");
    }
  }

  useEffect(() => {
    if (!hasRunning) return;
    const timer = window.setInterval(() => void refresh(), 4000);
    return () => window.clearInterval(timer);
  }, [hasRunning, refresh]);

  async function ingest(file: File) {
    setBusy("正在解析文档…");
    setError("");
    try {
      const document = await uploadDocument(file, scope);
      if (document.status === "failed") {
        setError(document.error || "文档解析失败，请检查文件格式");
        await refresh();
        return;
      }
      setBusy("正在发起审查…");
      const review = await createReview(document.id);
      router.push(`/reviews/${review.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "处理失败，请稍后重试");
      await refresh();
    } finally {
      setBusy("");
    }
  }

  async function runReview(documentId: string) {
    setBusy("正在发起审查…");
    setError("");
    setNotice("");
    try {
      const review = await createReview(documentId);
      router.push(`/reviews/${review.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "审查失败");
    } finally {
      setBusy("");
    }
  }

  async function retry(reviewId: string) {
    setBusy("正在重新发起审查…");
    setError("");
    setNotice("");
    try {
      await retryReview(reviewId);
      await refresh();
      setNotice("已重新入队，结论产出后列表会自动刷新");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "重试失败");
    } finally {
      setBusy("");
    }
  }

  // 导出趋势：柱高按窗口内最大值归一，零值保留 1px 基线，避免整行空白
  const trend = stats?.report_exports_trend ?? [];
  const trendMax = Math.max(1, ...trend.map((point) => point.count));
  const trendTotal = trend.reduce((sum, point) => sum + point.count, 0);
  const barHeight = (count: number) =>
    count > 0 ? Math.max(3, Math.round((count / trendMax) * 16)) : 1;

  return (
    <AppShell active="workbench">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-2xl text-ink">文档审查</h1>
        </div>
        <div className="font-mono text-xs text-ink-muted">
          本页 {documents.length} 份文档{docQuery ? "（已筛选）" : ""} · {reviewTotal} 次审查
          {ruleVersion
            ? ` · 规则集 ${ruleVersion}${ruleCount > 0 ? `（${ruleCount} 条）` : ""}`
            : ""}
        </div>
      </div>

      <WorkbenchContinuePanel />

      <LawImpactNoticeInbox />

      <section className="mt-6 grid grid-cols-2 gap-px border border-line rounded-card shadow-card overflow-hidden bg-line sm:grid-cols-3 xl:grid-cols-6">
        {[
          { label: "审查进行中", value: stats?.running ?? 0, tone: "text-warn" },
          { label: "排队中", value: stats?.queued ?? 0, tone: "text-ink-muted" },
          { label: "已完成", value: stats?.completed ?? 0, tone: "text-ok" },
          { label: "失败", value: stats?.failed ?? 0, tone: "text-danger" },
          { label: "文档总数", value: stats?.documents ?? documents.length, tone: "text-ink" },
          {
            label: "待整改（来自审查）",
            value: stats?.remediation_open ?? 0,
            tone: "text-ink",
          },
        ].map((item) => (
          <div key={item.label} className="bg-surface p-4">
            <p className="text-xs text-ink-muted">{item.label}</p>
            <p className={`mt-2 font-mono text-2xl leading-none ${item.value ? item.tone : "text-ink"}`}>{item.value}</p>
          </div>
        ))}
      </section>

      <section className="mt-2 flex flex-wrap items-center gap-x-6 gap-y-2 font-mono text-xs text-ink-muted">
        <span>平均等待 {formatDuration(stats?.avg_wait_seconds ?? 0)}</span>
        <span>队首等待 {formatDuration(stats?.oldest_wait_seconds ?? 0)}</span>
        <span>近 1 小时完成 {stats?.throughput_1h ?? 0} 次</span>
        <span>近 24 小时导出 {stats?.report_exports_24h ?? 0} 次</span>
        {trend.length > 0 && (
          <span className="flex items-center gap-2">
            近 7 天导出
            <span className="flex h-4 items-end gap-[2px]" aria-hidden>
              {trend.map((point) => (
                <span
                  key={point.date}
                  title={`${point.date} · ${point.count} 次`}
                  className={`w-[6px] ${point.count > 0 ? "bg-ink-muted" : "bg-line"}`}
                  style={{ height: `${barHeight(point.count)}px` }}
                />
              ))}
            </span>
            <span>{trendTotal} 次</span>
          </span>
        )}
      </section>

      {stats?.report_export_alert?.triggered && (
        <p className="mt-2 border-l-2 border-danger bg-surface px-3 py-2 text-xs text-danger">
          近 24 小时导出 {stats.report_export_alert?.count ?? 0} 次，已达告警阈值{" "}
          {stats.report_export_alert?.threshold ?? 0} 次，请确认是否存在批量外发。
        </p>
      )}

      <section
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          const file = event.dataTransfer.files?.[0];
          if (file) void ingest(file);
        }}
        className={`mt-6 rounded-card border border-dashed p-5 sm:p-6 transition-colors duration-150 ${
          dragging ? "border-accent bg-accent-weak" : "border-line bg-surface"
        }`}
      >
        {draftQuestion || draftFileNames.length > 0 ? (
          <div
            data-home-draft="true"
            className="mb-4 rounded-control border border-line bg-paper/60 px-3 py-2.5 text-xs"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="flex items-center gap-2 font-medium text-ink">
                <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-warn" aria-hidden="true" />
                从首页带入的草稿
              </p>
              <div className="flex flex-wrap items-center gap-3">
                {draftCopyNotice ? (
                  <span role="status" className="text-[11px] text-ink-muted">
                    {draftCopyNotice}
                  </span>
                ) : null}
                {draftQuestion ? (
                  <button
                    type="button"
                    onClick={() => void copyDraftQuestion()}
                    className="text-[11px] text-ink-muted underline underline-offset-4 transition-colors duration-150 hover:text-ink"
                  >
                    复制问题
                  </button>
                ) : null}
                <button
                  type="button"
                  onClick={clearCarryOverDraft}
                  className="text-[11px] text-ink-muted underline underline-offset-4 transition-colors duration-150 hover:text-ink"
                >
                  清除带入内容
                </button>
              </div>
            </div>
            {draftFileNames.length > 0 ? (
              <div className="mt-2">
                <p className="text-[11px] leading-relaxed text-ink-muted">
                  首页只添加了文件名，尚未上传或读取正文。请在下方重新选择这些文件；上传、解析与发起审查都在本页完成。
                </p>
                <ul className="mt-1.5 flex flex-wrap gap-1.5">
                  {draftFileNames.map((name) => (
                    <li
                      key={name}
                      className="inline-flex max-w-full items-center gap-1 rounded-[4px] border border-line bg-surface px-1.5 py-0.5 text-[11px] text-ink"
                    >
                      <span className="max-w-[260px] truncate" title={name}>
                        {name}
                      </span>
                      <span className="shrink-0 text-ink-muted">· 仅文件名</span>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {draftQuestion ? (
              <div className="mt-2">
                <p className="text-[11px] leading-relaxed text-ink-muted">
                  从首页带入的问题（仅作草稿展示，不会自动提交给文档审查；当前审查不读取这段文字）
                </p>
                <p className="mt-1 cursor-text select-text whitespace-pre-wrap break-words rounded-control border border-line bg-surface px-2.5 py-2 leading-relaxed text-ink">
                  {draftQuestion}
                </p>
              </div>
            ) : null}
          </div>
        ) : null}
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-lg text-ink">拖入文档或选择本地文件</h2>
            <p className="mt-1 text-xs text-ink-muted">
              支持 PDF、DOCX、TXT、Markdown，单文件上限 200 MB
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-4">
            <div className="flex flex-wrap items-center gap-1" role="group" aria-label="文档类型">
              <span className="mr-1 text-xs text-ink-muted">文档类型</span>
              {SCOPES.map((option) => (
                <button
                  key={option.value}
                  type="button"
                  onClick={() => setScope(option.value)}
                  aria-pressed={scope === option.value}
                  className={`h-8 rounded-control border px-2 text-xs transition-colors duration-150 ${
                    scope === option.value
                      ? "border-accent/30 bg-accent-weak text-accent"
                      : "border-line text-ink-muted hover:border-ink hover:text-ink"
                  }`}
                >
                  {option.label}
                </button>
              ))}
            </div>
            <button
              type="button"
              onClick={() => inputRef.current?.click()}
              disabled={Boolean(busy)}
              className="primary-action h-10 px-4 disabled:opacity-40"
            >
              {busy || "选择文件"}
            </button>
          </div>
          <input
            ref={inputRef}
            type="file"
            accept=".pdf,.docx,.txt,.md,.markdown"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void ingest(file);
              event.target.value = "";
            }}
          />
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
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line pb-2">
          <h2 className="text-sm text-ink">审查记录</h2>
          <div className="flex flex-wrap items-center gap-3">
            <label htmlFor="review-status-filter" className="text-xs text-ink-muted">
              状态
            </label>
            <select
              id="review-status-filter"
              value={statusFilter}
              onChange={(event) => {
                setStatusFilter(event.target.value);
                setPageIndex(0);
              }}
              className="h-8 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
            >
              {REVIEW_STATUS_FILTERS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
            <label htmlFor="review-doc-filter" className="text-xs text-ink-muted">
              文档
            </label>
            <select
              id="review-doc-filter"
              value={docFilter}
              onChange={(event) => {
                setDocFilter(event.target.value);
                setPageIndex(0);
              }}
              className="h-8 max-w-[200px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
            >
              <option value="">全部文档</option>
              {docFilter && !documents.some((item) => item.id === docFilter) ? (
                // 已选文档不在「最近文档」当前页时仍要回显，避免下拉显示为空
                <option value={docFilter}>
                  {reviews.find((item) => item.document_id === docFilter)?.document_filename ??
                    "已选文档"}
                </option>
              ) : null}
              {documents.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.filename}
                </option>
              ))}
            </select>
            <input
              id="review-keyword"
              value={reviewKeywordInput}
              onChange={(event) => setReviewKeywordInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") applyReviewSearch();
              }}
              placeholder="按文档文件名搜索"
              className="h-8 w-40 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
            />
            <button
              type="button"
              onClick={applyReviewSearch}
              className="h-8 border border-line rounded-control px-3 text-xs text-ink-muted hover:border-ink hover:text-ink"
            >
              搜索
            </button>
            {reviewQuery ? (
              <button
                type="button"
                onClick={() => {
                  setReviewKeywordInput("");
                  setReviewQuery("");
                  setPageIndex(0);
                }}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
              >
                清空
              </button>
            ) : null}
            <label htmlFor="review-page-size" className="text-xs text-ink-muted">
              每页
            </label>
            <select
              id="review-page-size"
              value={reviewPageSize}
              onChange={(event) => {
                setReviewPageSize(Number(event.target.value));
                setPageIndex(0);
              }}
              className="h-8 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
            >
              {PAGE_SIZE_OPTIONS.map((option) => (
                <option key={option} value={option}>
                  {option} 条
                </option>
              ))}
            </select>
            <span className="text-xs text-ink-muted">按审查时间倒序</span>
          </div>
        </div>

        {loading ? (
          <p className="py-10 text-xs text-ink-muted">正在加载…</p>
        ) : reviews.length === 0 ? (
          <div className="py-12 text-center">
            <p className="text-sm text-ink">
              {reviewQuery
                ? `没有匹配「${reviewQuery}」的审查记录`
                : docFilter
                  ? "该文档没有符合条件的审查记录"
                  : statusFilter === "all"
                    ? "还没有审查记录"
                    : "当前状态下没有审查记录"}
            </p>
            <p className="mt-2 text-xs text-ink-muted">
              {reviewQuery
                ? "可换关键词或点「清空」恢复完整列表。"
                : docFilter
                  ? "可切换文档或状态筛选查看其他记录。"
                  : statusFilter === "all"
                    ? "上传文档或从下方文档列表发起审查，结论会出现在这里。"
                    : "可切换状态筛选查看其他记录。"}
            </p>
          </div>
        ) : (
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-line text-xs text-ink-muted">
                <th className="py-2 pr-4 font-normal">文档</th>
                <th className="py-2 pr-4 text-right font-normal">证据 / 缺口</th>
                <th className="hidden py-2 pr-4 text-right font-normal sm:table-cell">待复核</th>
                <th className="hidden py-2 pr-4 text-right font-normal md:table-cell">已采纳</th>
                <th className="hidden py-2 pr-4 font-normal lg:table-cell">规则集</th>
                <th className="hidden py-2 pr-4 font-normal lg:table-cell">审查时间</th>
                <th className="py-2 text-right font-normal">操作</th>
              </tr>
            </thead>
            <tbody>
              {reviews.map((review) => (
                <tr key={review.id} className="border-b border-line align-middle">
                  <td className="py-3 pr-4">
                    <span className="block max-w-[36ch] truncate text-sm text-ink">
                      {review.document_filename}
                    </span>
                    <span className="font-mono text-xs text-ink-muted">
                      {review.document_profile?.scope === "fragment" ? "片段审查" : "全文审查"}
                      {review.status === "running" || review.status === "pending" ? (
                        <span className="ml-2 text-warn">
                          {review.job?.status === "queued"
                            ? review.job.attempts > 0
                              ? "等待重试"
                              : "排队中"
                            : "审查中"}
                          {review.job?.attempts ? ` · 第 ${review.job.attempts} 次` : ""}
                          {review.job && review.job.status !== "queued"
                            ? ` · ${review.job.progress ?? 0}%`
                            : ""}
                        </span>
                      ) : null}
                      {review.status === "failed" ? (
                        <span className="ml-2 text-danger">审查失败</span>
                      ) : null}
                    </span>
                  </td>
                  <td className="py-3 pr-4 text-right">
                    <span className="block font-mono text-xs text-ink">
                      {review.findings_count - review.gap_count}
                    </span>
                    <span className="block font-mono text-xs text-ink-muted">
                      缺口 {review.gap_count}
                    </span>
                  </td>
                  <td className="hidden py-3 pr-4 text-right font-mono text-xs text-ink-muted sm:table-cell">
                    {review.pending_count}
                  </td>
                  <td className="hidden py-3 pr-4 text-right font-mono text-xs text-ink-muted md:table-cell">
                    {review.accepted_count}
                  </td>
                  <td className="hidden py-3 pr-4 font-mono text-xs text-ink-muted lg:table-cell">
                    {review.rule_set_version}
                  </td>
                  <td className="hidden py-3 pr-4 font-mono text-xs text-ink-muted lg:table-cell">
                    {formatTime(review.created_at)}
                  </td>
                  <td className="py-3 text-right">
                    <div className="flex items-center justify-end gap-3">
                      {review.status === "failed" ? (
                        <button
                          type="button"
                          onClick={() => void retry(review.id)}
                          disabled={Boolean(busy)}
                          className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
                        >
                          重试
                        </button>
                      ) : null}
                      <button
                        type="button"
                        onClick={() => router.push(`/reviews/${review.id}`)}
                        className="text-xs text-accent underline underline-offset-4"
                      >
                        进入复核
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {reviews.length > 0 ? (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-xs text-ink-muted">
            <span className="font-mono">
              共 {reviewTotal} 条 · 每页 {reviewPageSize} 条
            </span>
            <div className="flex items-center gap-4">
              <button
                type="button"
                onClick={() => setPageIndex((index) => Math.max(0, index - 1))}
                disabled={pageIndex === 0}
                className="text-ink underline underline-offset-4 disabled:text-ink-muted/40 disabled:no-underline"
              >
                上一页
              </button>
              <span className="font-mono">
                第 {pageIndex + 1} /{" "}
                {Math.max(1, Math.ceil(reviewTotal / reviewPageSize))} 页
              </span>
              <span className="flex items-center gap-1">
                跳至
                <input
                  value={reviewJumpDraft}
                  onChange={(event) => setReviewJumpDraft(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") jumpReviewPage();
                  }}
                  inputMode="numeric"
                  placeholder={String(pageIndex + 1)}
                  aria-label="跳转页码"
                  className="h-8 w-12 border border-line rounded-control bg-surface px-1 text-center font-mono text-xs text-ink outline-none focus:border-ink"
                />
                <button
                  type="button"
                  onClick={jumpReviewPage}
                  className="text-ink underline underline-offset-4"
                >
                  跳转
                </button>
              </span>
              <button
                type="button"
                onClick={() => setPageIndex((index) => index + 1)}
                disabled={(pageIndex + 1) * reviewPageSize >= reviewTotal}
                className="text-ink underline underline-offset-4 disabled:text-ink-muted/40 disabled:no-underline"
              >
                下一页
              </button>
            </div>
          </div>
        ) : null}
      </section>

      <section className="mt-8">
        <div className="flex items-center justify-between border-b border-line pb-2">
          <h2 className="text-sm text-ink">最近文档</h2>
          <div className="flex flex-wrap items-center gap-3">
            <input
              id="doc-keyword"
              value={docKeyword}
              onChange={(event) => setDocKeyword(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") applyDocSearch();
              }}
              placeholder="按文件名搜索"
              className="h-8 w-40 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
            />
            <button
              type="button"
              onClick={applyDocSearch}
              className="h-8 border border-line rounded-control px-3 text-xs text-ink-muted hover:border-ink hover:text-ink"
            >
              搜索
            </button>
            {docQuery ? (
              <button
                type="button"
                onClick={() => {
                  setDocKeyword("");
                  setDocOffset(0);
                  setDocQuery("");
                }}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
              >
                清空
              </button>
            ) : null}
            <label htmlFor="doc-page-size" className="text-xs text-ink-muted">
              每页
            </label>
            <select
              id="doc-page-size"
              value={docPageSize}
              onChange={(event) => {
                setDocPageSize(Number(event.target.value));
                setDocOffset(0);
              }}
              className="h-8 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
            >
              {PAGE_SIZE_OPTIONS.map((option) => (
                <option key={option} value={option}>
                  {option} 份
                </option>
              ))}
            </select>
            <span className="text-xs text-ink-muted">按上传时间倒序</span>
            {selectedDocIds.length > 0 ? (
              <button
                type="button"
                onClick={() => void runBatchReviews()}
                disabled={Boolean(busy)}
                className="h-8 rounded-control border border-line bg-surface px-3 text-sm text-ink transition-colors hover:bg-accent-weak disabled:opacity-40"
              >
                {busy ? "提交中…" : `批量发起审查（${selectedDocIds.length}）`}
              </button>
            ) : null}
          </div>
        </div>

        {loading ? (
          <p className="py-10 text-xs text-ink-muted">正在加载…</p>
        ) : documents.length === 0 ? (
          <div className="py-14 text-center">
            <p className="text-sm text-ink">
              {docQuery ? `没有匹配「${docQuery}」的文档` : "还没有文档"}
            </p>
            <p className="mt-2 text-xs text-ink-muted">
              {docQuery
                ? "可换关键词或点「清空」恢复完整列表。"
                : "上传第一份隐私政策后，系统会自动切分条款并生成风险清单。"}
            </p>
          </div>
        ) : (
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-line text-xs text-ink-muted">
                <th className="w-8 py-2 pr-2 font-normal">
                  <input
                    type="checkbox"
                    aria-label="全选可审查文档"
                    checked={allParsedSelected}
                    onChange={toggleAllDocs}
                    disabled={parsedDocIds.length === 0}
                    className="h-4 w-4 cursor-pointer accent-[var(--ink)]"
                  />
                </th>
                <th className="py-2 pr-4 font-normal">文档</th>
                <th className="hidden py-2 pr-4 font-normal sm:table-cell">状态</th>
                <th className="hidden py-2 pr-4 text-right font-normal md:table-cell">字符</th>
                <th className="hidden py-2 pr-4 text-right font-normal md:table-cell">页数</th>
                <th className="hidden py-2 pr-4 font-normal lg:table-cell">上传时间</th>
                <th className="py-2 text-right font-normal">操作</th>
              </tr>
            </thead>
            <tbody>
              {documents.map((document) => (
                <tr key={document.id} className="border-b border-line align-middle">
                  <td className="py-3 pr-2">
                    <input
                      type="checkbox"
                      aria-label={`选择文档 ${document.filename}`}
                      checked={selectedDocIds.includes(document.id)}
                      onChange={() => toggleDoc(document.id)}
                      disabled={document.status !== "parsed"}
                      className="h-4 w-4 cursor-pointer accent-[var(--ink)] disabled:cursor-not-allowed disabled:opacity-40"
                    />
                  </td>
                  <td className="py-3 pr-4">
                    <span className="block max-w-[36ch] truncate text-sm text-ink">
                      {document.filename}
                    </span>
                    <span className="font-mono text-xs text-ink-muted">
                      {formatSize(document.size_bytes)}
                    </span>
                  </td>
                  <td className="hidden py-3 pr-4 text-xs sm:table-cell">
                    <span className={STATUS_COLOR[document.status] ?? "text-ink-muted"}>
                      {STATUS_LABEL[document.status] ?? document.status}
                    </span>
                  </td>
                  <td className="hidden py-3 pr-4 text-right font-mono text-xs text-ink-muted md:table-cell">
                    {document.char_count}
                  </td>
                  <td className="hidden py-3 pr-4 text-right font-mono text-xs text-ink-muted md:table-cell">
                    {document.page_count || "—"}
                  </td>
                  <td className="hidden py-3 pr-4 font-mono text-xs text-ink-muted lg:table-cell">
                    {formatTime(document.created_at)}
                  </td>
                  <td className="py-3 text-right">
                    <button
                      type="button"
                      onClick={() => void runReview(document.id)}
                      disabled={document.status !== "parsed" || Boolean(busy)}
                      className="text-xs text-accent underline underline-offset-4 disabled:text-ink-muted/40 disabled:no-underline"
                    >
                      发起审查
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {documents.length > 0 || docOffset > 0 ? (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-xs text-ink-muted">
            <span className="font-mono">
              每页 {docPageSize} 份 · 第 {Math.floor(docOffset / docPageSize) + 1} 页
              {docQuery ? ` · 搜索「${docQuery}」` : ""}
            </span>
            <div className="flex items-center gap-4">
              <button
                type="button"
                onClick={() => setDocOffset(Math.max(0, docOffset - docPageSize))}
                disabled={docOffset === 0}
                className="h-9 border border-line rounded-control px-3 disabled:opacity-40"
              >
                上一页
              </button>
              <button
                type="button"
                onClick={() => setDocOffset(docOffset + docPageSize)}
                disabled={!docHasMore}
                className="h-9 border border-line rounded-control px-3 disabled:opacity-40"
              >
                下一页
              </button>
            </div>
          </div>
        ) : null}
      </section>
    </AppShell>
  );
}
