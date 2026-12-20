"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  decideFinding,
  decideFindings,
  downloadReport,
  getDocument,
  getReview,
  getReportSettings,
  getSegments,
  listFindingDecisions,
  restoreFindingDecision,
  restoreFindingDecisionsBatch,
  retryReview,
} from "@/lib/api";
import type {
  DocumentItem,
  Finding,
  FindingDecision,
  Review,
  Segment,
} from "@/lib/types";

const SEVERITY = {
  high: { label: "高", color: "var(--danger)" },
  medium: { label: "中", color: "var(--warn)" },
  low: { label: "低", color: "var(--ink-muted)" },
} as const;

const DECISION_LABEL: Record<string, string> = {
  accepted: "采纳",
  rejected: "驳回",
  pending: "待复核",
};

/** 恢复预览行：当前风险项状态 vs 某条历史结论（同一风险项多条时取最后选中）。 */
type RestorePreviewRow = {
  findingId: string;
  ruleId: string;
  ruleName: string;
  currentDecision: string;
  currentNote: string;
  targetDecision: string;
  targetNote: string;
  changed: boolean;
};

type RestorePreviewState = {
  batch: boolean;
  decision: FindingDecision | null;
  decisionIds: string[];
  rows: RestorePreviewRow[];
};

const HISTORY_PAGE_SIZE = 10;
const HISTORY_PAGE_SIZES = [10, 20, 50];

function formatHistoryTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

const SEVERITY_VALUES = ["high", "medium", "low"];
const STATUS_VALUES = ["pending", "accepted", "rejected"];
const SELECTION_STORAGE_PREFIX = "idca.review-selection.";
const SELECTED_FINDING_STORAGE_PREFIX = "idca.review-selected-finding.";
const HISTORY_PAGE_STORAGE_PREFIX = "idca.review-history-page.";
const HISTORY_SIZE_STORAGE_PREFIX = "idca.review-history-size.";
const TEMPLATE_STORAGE_KEY = "idca.report-template";
const TEMPLATE_VALUES = ["standard", "executive", "audit"];
const NOTE_DRAFT_STORAGE_PREFIX = "idca.review-note-drafts.";
const BATCH_NOTE_KEY = "@batch";

/** 从地址栏读取筛选条件；非法值一律回落「全部」，类别由数据加载后再校验。 */
function readUrlFilters(): { category: string; severity: string; status: string } {
  if (typeof window === "undefined") {
    return { category: "all", severity: "all", status: "all" };
  }
  const params = new URLSearchParams(window.location.search);
  const severity = params.get("severity") ?? "all";
  const status = params.get("status") ?? "all";
  return {
    category: params.get("category") ?? "all",
    severity: SEVERITY_VALUES.includes(severity) ? severity : "all",
    status: STATUS_VALUES.includes(status) ? status : "all",
  };
}

/** 读取本标签页内该审查已勾选的风险项（刷新后恢复批量操作上下文）。 */
function readSelection(reviewId: string): string[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.sessionStorage.getItem(`${SELECTION_STORAGE_PREFIX}${reviewId}`);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((item): item is string => typeof item === "string");
  } catch {
    return [];
  }
}

/** 读取本标签页内该审查上次选中的风险项 id；不存在或已失效由加载后回落默认项。 */
function readSelectedFinding(reviewId: string): string {
  if (typeof window === "undefined") return "";
  try {
    return window.sessionStorage.getItem(`${SELECTED_FINDING_STORAGE_PREFIX}${reviewId}`) ?? "";
  } catch {
    return "";
  }
}

/** 读取本标签页内该审查上次停留的复核记录页码；越界由加载后按总数钳制。 */
function readHistoryPage(reviewId: string): number {
  if (typeof window === "undefined") return 0;
  try {
    const raw = window.sessionStorage.getItem(`${HISTORY_PAGE_STORAGE_PREFIX}${reviewId}`);
    if (!raw) return 0;
    const page = Number.parseInt(raw, 10);
    return Number.isInteger(page) && page >= 0 ? page : 0;
  } catch {
    return 0;
  }
}

/** 读取本标签页内该审查上次的复核记录页大小；非法值回落默认。 */
function readHistorySize(reviewId: string): number {
  if (typeof window === "undefined") return HISTORY_PAGE_SIZE;
  try {
    const raw = window.sessionStorage.getItem(`${HISTORY_SIZE_STORAGE_PREFIX}${reviewId}`);
    const size = Number.parseInt(raw ?? "", 10);
    return HISTORY_PAGE_SIZES.includes(size) ? size : HISTORY_PAGE_SIZE;
  } catch {
    return HISTORY_PAGE_SIZE;
  }
}

/** 导出模板是跨审查的个人偏好，存 localStorage；非法值视为未保存。 */
function readTemplate(): string {
  if (typeof window === "undefined") return "";
  try {
    const raw = window.localStorage.getItem(TEMPLATE_STORAGE_KEY);
    return raw && TEMPLATE_VALUES.includes(raw) ? raw : "";
  } catch {
    return "";
  }
}

function writeTemplate(value: string): void {
  try {
    window.localStorage.setItem(TEMPLATE_STORAGE_KEY, value);
  } catch {
    // 隐私模式或配额耗尽时放弃持久化，不影响导出
  }
}

/** 读取该审查的意见草稿表（风险项 id → 未提交的复核意见；@batch 为批量意见）。 */
function readDrafts(reviewId: string): Record<string, string> {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.sessionStorage.getItem(`${NOTE_DRAFT_STORAGE_PREFIX}${reviewId}`);
    if (!raw) return {};
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    const drafts: Record<string, string> = {};
    for (const [key, value] of Object.entries(parsed)) {
      if (typeof value === "string") drafts[key] = value;
    }
    return drafts;
  } catch {
    return {};
  }
}

function readDraft(reviewId: string, key: string): string | null {
  const drafts = readDrafts(reviewId);
  return Object.prototype.hasOwnProperty.call(drafts, key) ? drafts[key] : null;
}

/** 意见草稿按「审查 + 风险项」存 sessionStorage；空文本即删除键。 */
function writeDraft(reviewId: string, key: string, text: string): void {
  try {
    const storageKey = `${NOTE_DRAFT_STORAGE_PREFIX}${reviewId}`;
    const drafts = readDrafts(reviewId);
    if (text.trim() === "") {
      delete drafts[key];
    } else {
      drafts[key] = text;
    }
    if (Object.keys(drafts).length === 0) {
      window.sessionStorage.removeItem(storageKey);
    } else {
      window.sessionStorage.setItem(storageKey, JSON.stringify(drafts));
    }
  } catch {
    // 隐私模式或配额耗尽时放弃持久化，不影响复核
  }
}

function clearDraft(reviewId: string, key: string): void {
  writeDraft(reviewId, key, "");
}

const STATUS = {
  pending: { label: "待复核", color: "var(--ink-muted)" },
  accepted: { label: "已采纳", color: "var(--ok)" },
  rejected: { label: "已驳回", color: "var(--ink-muted)" },
} as const;

const SOURCE_LABEL: Record<string, string> = {
  rule: "规则通道",
  llm: "语义通道",
  both: "规则 + 语义",
};

const SEMANTIC_LABEL: Record<string, string> = {
  disabled: "未启用",
  ok: "已启用",
  failed: "调用失败，已降级",
};

export default function ReviewPage() {
  const params = useParams<{ id: string }>();
  const reviewId = params.id;

  const [review, setReview] = useState<Review | null>(null);
  const [document, setDocument] = useState<DocumentItem | null>(null);
  const [segments, setSegments] = useState<Segment[]>([]);
  const [decisions, setDecisions] = useState<FindingDecision[]>([]);
  const [decisionTotal, setDecisionTotal] = useState(0);
  // 初始页码直接取存储：回写 effect 在挂载后立即执行，若先用 0 会把已存页码冲掉
  const [decisionPage, setDecisionPage] = useState(() => readHistoryPage(reviewId));
  // 复核记录页大小：随页码一起按审查持久化到 sessionStorage
  const [historyPageSize, setHistoryPageSize] = useState(() => readHistorySize(reviewId));
  // 复核记录页码跳转输入草稿：跳转后清空，占位符显示当前页
  const [historyJumpDraft, setHistoryJumpDraft] = useState("");
  // 复核记录结论筛选：本地状态，切换后回第 1 页重查
  const [historyDecision, setHistoryDecision] = useState("");
  // 复核记录操作者/时间筛选：草稿 + 已应用，点「查询」才生效
  const [historyActorDraft, setHistoryActorDraft] = useState("");
  const [historySinceDraft, setHistorySinceDraft] = useState("");
  const [historyUntilDraft, setHistoryUntilDraft] = useState("");
  const [historyActor, setHistoryActor] = useState("");
  const [historySince, setHistorySince] = useState("");
  const [historyUntil, setHistoryUntil] = useState("");
  const [decisionError, setDecisionError] = useState("");
  const [restoringId, setRestoringId] = useState("");
  // 复核记录勾选：翻页 / 重新加载后清空，避免跨页残留
  const [historyChecked, setHistoryChecked] = useState<string[]>([]);
  const [batchRestoring, setBatchRestoring] = useState(false);
  // 恢复预览：确认后才真正改写当前结论，先展示与历史值的差异
  const [restorePreview, setRestorePreview] = useState<RestorePreviewState | null>(null);
  // 初始值直接取存储：回写 effect 在挂载后立即执行，若先用空串会先把已存选择冲掉
  const [selectedId, setSelectedId] = useState(() => readSelectedFinding(reviewId));
  const [note, setNote] = useState("");
  const [checkedIds, setCheckedIds] = useState<string[]>([]);
  const [batchNote, setBatchNote] = useState("");
  const [category, setCategory] = useState("all");
  const [severityFilter, setSeverityFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [template, setTemplate] = useState("standard");
  const [busy, setBusy] = useState(false);
  const [exporting, setExporting] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [viewRestored, setViewRestored] = useState(false);

  /** 首选选中的风险项：上次停留的（若仍存在）→ 首个证据类 → 首条。 */
  function preferredFinding(items: Finding[]): Finding | undefined {
    const savedId = readSelectedFinding(reviewId);
    const saved = savedId ? items.find((item) => item.id === savedId) : undefined;
    return saved ?? items.find((item) => !item.is_gap) ?? items[0];
  }

  async function loadHistory(
    page = 0,
    options?: {
      decision?: string;
      size?: number;
      actor?: string;
      since?: string;
      until?: string;
    },
  ) {
    const decision = options?.decision ?? historyDecision;
    const size = options?.size ?? historyPageSize;
    const actor = options?.actor ?? historyActor;
    const since = options?.since ?? historySince;
    const until = options?.until ?? historyUntil;
    const applied = { decision, size, actor, since, until };
    try {
      const data = await listFindingDecisions(
        reviewId,
        size,
        page * size,
        { decision, actor, since, until },
      );
      setDecisions(data.items);
      setDecisionTotal(data.total);
      setDecisionPage(page);
      setHistoryChecked([]);
      setRestorePreview(null);
      setDecisionError("");
      if (page > 0 && data.items.length === 0) {
        // 记录变少后页码越界：钳制到最后一页
        const lastPage = Math.max(0, Math.ceil(data.total / size) - 1);
        if (lastPage !== page) void loadHistory(lastPage, applied);
      }
    } catch (err) {
      setDecisionError(err instanceof ApiError ? err.message : "读取复核记录失败");
    }
  }

  /** 复核记录页码跳转：按 1 起解析，空/非数字不动作，越界钳到首/末页。 */
  function jumpHistoryPage() {
    const target = Number.parseInt(historyJumpDraft, 10);
    if (Number.isNaN(target)) return;
    const pageCount = Math.max(1, Math.ceil(decisionTotal / historyPageSize));
    void loadHistory(Math.min(Math.max(target, 1), pageCount) - 1);
    setHistoryJumpDraft("");
  }

  /** 应用操作者/时间筛选：同时更新草稿与已应用值，回第 1 页重查。 */
  function applyHistoryFilters() {
    const actor = historyActorDraft.trim();
    const since = historySinceDraft;
    const until = historyUntilDraft;
    setHistoryActor(actor);
    setHistorySince(since);
    setHistoryUntil(until);
    void loadHistory(0, { actor, since, until });
  }

  function clearHistoryFilters() {
    setHistoryActorDraft("");
    setHistorySinceDraft("");
    setHistoryUntilDraft("");
    setHistoryActor("");
    setHistorySince("");
    setHistoryUntil("");
    void loadHistory(0, { actor: "", since: "", until: "" });
  }

  function toggleHistoryCheck(decisionId: string) {
    setHistoryChecked((current) =>
      current.includes(decisionId)
        ? current.filter((id) => id !== decisionId)
        : [...current, decisionId],
    );
  }

  /** 全选/取消全选本页可恢复记录；页面按时间倒序，反序追加让最新一条最后生效。 */
  function toggleHistoryPageSelection() {
    const pageIds = restorableHistory.map((item) => item.id);
    if (pageIds.length === 0) return;
    setHistoryChecked((current) => {
      const allSelected = pageIds.every((id) => current.includes(id));
      if (allSelected) {
        return current.filter((id) => !pageIds.includes(id));
      }
      const pageIdSet = new Set(pageIds);
      return [
        ...current.filter((id) => !pageIdSet.has(id)),
        ...[...pageIds].reverse(),
      ];
    });
  }

  /** 恢复预览：同一风险项多条时以最后选中的为准，与后端按传入顺序应用一致。 */
  function openRestorePreview(items: FindingDecision[], batch: boolean) {
    const byFinding = new Map<string, FindingDecision>();
    for (const item of items) byFinding.set(item.finding_id, item);
    const rows: RestorePreviewRow[] = [];
    for (const item of byFinding.values()) {
      const finding = findings.find((entry) => entry.id === item.finding_id);
      // 已被重跑重建的风险项不可恢复，按钮本身也不展示
      if (!finding) continue;
      rows.push({
        findingId: finding.id,
        ruleId: item.rule_id,
        ruleName: item.rule_name,
        currentDecision: finding.status,
        currentNote: finding.decision_note,
        targetDecision: item.decision,
        targetNote: item.note,
        changed:
          finding.status !== item.decision || finding.decision_note !== item.note,
      });
    }
    if (rows.length === 0) return;
    setDecisionError("");
    setRestorePreview({
      batch,
      decision: batch ? null : items[0],
      decisionIds: [...new Set(items.map((item) => item.id))],
      rows,
    });
  }

  function requestBatchRestore() {
    if (historyChecked.length === 0 || batchRestoring) return;
    const byId = new Map(decisions.map((item) => [item.id, item]));
    const picked = historyChecked
      .map((id) => byId.get(id))
      .filter((item): item is FindingDecision => Boolean(item));
    openRestorePreview(picked, true);
  }

  async function confirmRestorePreview() {
    const preview = restorePreview;
    if (!preview) return;
    setRestorePreview(null);
    if (preview.batch) {
      await restoreSelectedDecisions(preview.decisionIds);
    } else if (preview.decision) {
      await restoreDecision(preview.decision);
    }
  }

  async function restoreSelectedDecisions(ids: string[] = historyChecked) {
    if (ids.length === 0 || batchRestoring) return;
    setBatchRestoring(true);
    setDecisionError("");
    try {
      const updated = await restoreFindingDecisionsBatch(reviewId, ids);
      setReview(updated);
      // 恢复出的结论成为当前状态：清掉对应风险项残留的未提交草稿
      const restored = decisions.filter((item) => ids.includes(item.id));
      for (const findingId of new Set(restored.map((item) => item.finding_id))) {
        clearDraft(reviewId, findingId);
      }
      const last = restored[restored.length - 1];
      if (last) {
        setSelectedId(last.finding_id);
        setNote(last.note);
      }
      await loadHistory(decisionPage);
    } catch (err) {
      setDecisionError(err instanceof ApiError ? err.message : "批量恢复历史结论失败");
    } finally {
      setBatchRestoring(false);
    }
  }

  async function restoreDecision(decision: FindingDecision) {
    setRestoringId(decision.id);
    setDecisionError("");
    try {
      const updated = await restoreFindingDecision(reviewId, decision.id);
      setReview(updated);
      setSelectedId(decision.finding_id);
      setNote(decision.note);
      // 恢复出的历史意见成为当前结论，清掉该风险项残留的未提交草稿
      clearDraft(reviewId, decision.finding_id);
      await loadHistory(decisionPage);
    } catch (err) {
      setDecisionError(err instanceof ApiError ? err.message : "恢复历史结论失败");
    } finally {
      setRestoringId("");
    }
  }

  useEffect(() => {
    // 导出模板：优先恢复用户上次的选择；否则取租户默认配置，读取失败回落标准模板
    const savedTemplate = readTemplate();
    if (savedTemplate) setTemplate(savedTemplate);
    void getReportSettings()
      .then((data) => {
        // 请求返回前用户可能已手动选择，以最新存储为准
        if (!readTemplate()) setTemplate(data.default_template);
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function load() {
      try {
        const current = await getReview(reviewId);
        const [doc, segs] = await Promise.all([
          getDocument(current.document_id),
          getSegments(current.document_id),
        ]);
        if (cancelled) return;
        setReview(current);
        setDocument(doc);
        setSegments(segs);
        const preferred = preferredFinding(current.findings);
        setSelectedId(preferred?.id ?? "");
        setNote(
          (preferred ? readDraft(reviewId, preferred.id) : null) ?? preferred?.decision_note ?? "",
        );
        setBatchNote(readDraft(reviewId, BATCH_NOTE_KEY) ?? "");
        void loadHistory(readHistoryPage(reviewId));
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.message : "加载审查结果失败");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void load();
    return () => {
      cancelled = true;
    };
  }, [reviewId]);

  // 审查已改后台执行：未到终态时轮询进度，完成后自动装载结论
  useEffect(() => {
    const status = review?.status;
    if (status !== "running" && status !== "pending") return;

    let cancelled = false;
    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const next = await getReview(reviewId);
          if (cancelled) return;
          setReview(next);
          if (next.status === "completed") {
            const preferred = preferredFinding(next.findings);
            setSelectedId(preferred?.id ?? "");
            setNote(
              (preferred ? readDraft(reviewId, preferred.id) : null) ??
                preferred?.decision_note ??
                "",
            );
          }
        } catch (err) {
          if (!cancelled) {
            setError(err instanceof ApiError ? err.message : "获取审查进度失败");
          }
        }
      })();
    }, 1500);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [review?.status, reviewId]);

  const findings = review?.findings ?? [];
  // 复核记录中可恢复的行：风险项仍存在（重跑后历史已重映射，正常都会存在）
  const restorableHistory = decisions.filter((item) =>
    findings.some((finding) => finding.id === item.finding_id),
  );
  const historyAllSelected =
    restorableHistory.length > 0 &&
    restorableHistory.every((item) => historyChecked.includes(item.id));
  const completed = review?.status === "completed";
  const evidenceCount = completed
    ? (review?.findings_count ?? 0) - (review?.gap_count ?? 0)
    : null;
  const categories = useMemo(() => {
    const counts = new Map<string, number>();
    for (const finding of findings) {
      counts.set(finding.category, (counts.get(finding.category) ?? 0) + 1);
    }
    return [...counts.entries()].sort((left, right) => left[0].localeCompare(right[0], "zh-CN"));
  }, [findings]);

  // —— 视图上下文持久化：筛选进 URL，勾选进 sessionStorage ——
  // 先恢复再回写（viewRestored 闸门），避免首帧用一个「全部」的空状态把地址栏参数冲掉。
  useEffect(() => {
    const filters = readUrlFilters();
    setCategory(filters.category);
    setSeverityFilter(filters.severity);
    setStatusFilter(filters.status);
    setCheckedIds(readSelection(reviewId));
    setViewRestored(true);
  }, [reviewId]);

  useEffect(() => {
    if (!viewRestored) return;
    const params = new URLSearchParams();
    if (category !== "all") params.set("category", category);
    if (severityFilter !== "all") params.set("severity", severityFilter);
    if (statusFilter !== "all") params.set("status", statusFilter);
    const query = params.toString();
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}${query ? `?${query}` : ""}`,
    );
  }, [viewRestored, category, severityFilter, statusFilter]);

  useEffect(() => {
    if (!viewRestored) return;
    const key = `${SELECTION_STORAGE_PREFIX}${reviewId}`;
    try {
      if (checkedIds.length === 0) {
        window.sessionStorage.removeItem(key);
      } else {
        window.sessionStorage.setItem(key, JSON.stringify(checkedIds));
      }
    } catch {
      // 隐私模式或配额耗尽时放弃持久化，不影响页面功能
    }
  }, [viewRestored, reviewId, checkedIds]);

  // URL 里的类别可能在重跑后不复存在，结论就绪后回落「全部」
  useEffect(() => {
    if (!viewRestored || review?.status !== "completed") return;
    if (category !== "all" && !categories.some(([name]) => name === category)) {
      setCategory("all");
    }
  }, [viewRestored, review?.status, category, categories]);

  // 勾选里可能残留已被重跑替换的旧风险项，剔除已不存在的 id
  useEffect(() => {
    if (!viewRestored || review?.status !== "completed") return;
    const valid = new Set(review.findings.map((finding) => finding.id));
    setCheckedIds((current) => {
      if (current.every((id) => valid.has(id))) return current;
      return current.filter((id) => valid.has(id));
    });
  }, [viewRestored, review]);

  // 当前选中的风险项按审查持久化：同标签页刷新后回到同一处上下文
  useEffect(() => {
    if (!viewRestored) return;
    const key = `${SELECTED_FINDING_STORAGE_PREFIX}${reviewId}`;
    try {
      if (selectedId === "") {
        window.sessionStorage.removeItem(key);
      } else {
        window.sessionStorage.setItem(key, selectedId);
      }
    } catch {
      // 隐私模式或配额耗尽时放弃持久化
    }
  }, [viewRestored, reviewId, selectedId]);

  // 复核记录页码按审查持久化（0 为默认页，不落键）
  useEffect(() => {
    if (!viewRestored) return;
    const key = `${HISTORY_PAGE_STORAGE_PREFIX}${reviewId}`;
    try {
      if (decisionPage === 0) {
        window.sessionStorage.removeItem(key);
      } else {
        window.sessionStorage.setItem(key, String(decisionPage));
      }
    } catch {
      // 隐私模式或配额耗尽时放弃持久化
    }
  }, [viewRestored, reviewId, decisionPage]);

  // 复核记录页大小按审查持久化（默认 10 不落键）
  useEffect(() => {
    if (!viewRestored) return;
    const key = `${HISTORY_SIZE_STORAGE_PREFIX}${reviewId}`;
    try {
      if (historyPageSize === HISTORY_PAGE_SIZE) {
        window.sessionStorage.removeItem(key);
      } else {
        window.sessionStorage.setItem(key, String(historyPageSize));
      }
    } catch {
      // 隐私模式或配额耗尽时放弃持久化
    }
  }, [viewRestored, reviewId, historyPageSize]);

  // 草稿表里可能残留已被重跑替换的旧风险项，剔除已不存在的 id（批量意见保留）
  useEffect(() => {
    if (!viewRestored || review?.status !== "completed") return;
    const valid = new Set(review.findings.map((finding) => finding.id));
    try {
      const drafts = readDrafts(reviewId);
      let changed = false;
      for (const key of Object.keys(drafts)) {
        if (key !== BATCH_NOTE_KEY && !valid.has(key)) {
          delete drafts[key];
          changed = true;
        }
      }
      if (changed) {
        const storageKey = `${NOTE_DRAFT_STORAGE_PREFIX}${reviewId}`;
        if (Object.keys(drafts).length === 0) {
          window.sessionStorage.removeItem(storageKey);
        } else {
          window.sessionStorage.setItem(storageKey, JSON.stringify(drafts));
        }
      }
    } catch {
      // 存储不可用时放弃修剪
    }
  }, [viewRestored, review, reviewId]);

  const visibleFindings = useMemo(
    () =>
      findings.filter(
        (item) =>
          (category === "all" || item.category === category) &&
          (severityFilter === "all" || item.severity === severityFilter) &&
          (statusFilter === "all" || item.status === statusFilter),
      ),
    [findings, category, severityFilter, statusFilter],
  );
  const evidenceFindings = useMemo(
    () => visibleFindings.filter((item) => !item.is_gap),
    [visibleFindings],
  );
  const gapFindings = useMemo(
    () => visibleFindings.filter((item) => item.is_gap),
    [visibleFindings],
  );
  const allVisibleSelected =
    visibleFindings.length > 0 && visibleFindings.every((item) => checkedIds.includes(item.id));
  const selected = useMemo(
    () => findings.find((item) => item.id === selectedId) ?? findings[0] ?? null,
    [findings, selectedId],
  );

  const flaggedSegments = useMemo(() => {
    const map = new Map<number, Finding[]>();
    for (const finding of findings) {
      if (finding.is_gap || finding.segment_index === null) continue;
      const list = map.get(finding.segment_index) ?? [];
      list.push(finding);
      map.set(finding.segment_index, list);
    }
    return map;
  }, [findings]);

  function jumpTo(finding: Finding) {
    setSelectedId(finding.id);
    setNote(readDraft(reviewId, finding.id) ?? finding.decision_note);
    if (finding.is_gap || finding.segment_index === null) return;
    const anchor = window.document.getElementById(`segment-${finding.segment_index}`);
    anchor?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  async function decide(decision: "accepted" | "rejected") {
    if (!selected) return;
    setBusy(true);
    setError("");
    try {
      await decideFinding(selected.id, decision, note);
      clearDraft(reviewId, selected.id);
      const refreshed = await getReview(reviewId);
      setReview(refreshed);
      setNote(
        refreshed.findings.find((item) => item.id === selected.id)?.decision_note ?? note,
      );
      void loadHistory(0);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "复核失败");
    } finally {
      setBusy(false);
    }
  }

  function toggleChecked(findingId: string) {
    setCheckedIds((current) =>
      current.includes(findingId)
        ? current.filter((item) => item !== findingId)
        : [...current, findingId],
    );
  }

  function toggleSelectAll() {
    const visibleIds = visibleFindings.map((item) => item.id);
    if (allVisibleSelected) {
      setCheckedIds((current) => current.filter((id) => !visibleIds.includes(id)));
      return;
    }
    setCheckedIds((current) => [...new Set([...current, ...visibleIds])]);
  }

  async function decideBatch(decision: "accepted" | "rejected") {
    if (checkedIds.length === 0) return;
    setBusy(true);
    setError("");
    try {
      const updated = await decideFindings(reviewId, checkedIds, decision, batchNote);
      setReview(updated);
      setCheckedIds([]);
      setBatchNote("");
      clearDraft(reviewId, BATCH_NOTE_KEY);
      void loadHistory(0);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "批量复核失败");
    } finally {
      setBusy(false);
    }
  }

  async function retryRun() {
    setBusy(true);
    setError("");
    try {
      const updated = await retryReview(reviewId);
      setReview(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "重试失败");
    } finally {
      setBusy(false);
    }
  }

  async function exportReport(format: "md" | "docx" | "pdf") {
    setExporting(format);
    setError("");
    try {
      await downloadReport(reviewId, format, template);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导出失败");
    } finally {
      setExporting("");
    }
  }

  function renderFinding(finding: Finding) {
    const severity = SEVERITY[finding.severity] ?? SEVERITY.low;
    const status = STATUS[finding.status] ?? STATUS.pending;
    const active = selected?.id === finding.id;
    return (
      <li
        key={finding.id}
        className="flex items-stretch border-l-[3px]"
        style={{ borderLeftColor: severity.color }}
      >
        <label className="flex cursor-pointer items-center pl-2">
          <input
            type="checkbox"
            aria-label={`选择风险项 ${finding.rule_name}`}
            checked={checkedIds.includes(finding.id)}
            onChange={() => toggleChecked(finding.id)}
            className="h-4 w-4 cursor-pointer accent-[var(--ink)]"
          />
        </label>
        <button
          type="button"
          onClick={() => jumpTo(finding)}
          aria-pressed={active}
          className={`block min-w-0 flex-1 py-4 pl-2 pr-3 text-left transition-colors duration-150 ${
            active ? "bg-accent-weak/50" : "hover:bg-surface"
          }`}
        >
          <div className="flex items-center justify-between gap-3">
            <span className="text-sm text-ink">{finding.rule_name}</span>
            <span className="font-mono text-xs" style={{ color: severity.color }}>
              {severity.label}
            </span>
          </div>
          <div className="mt-1 flex items-center justify-between gap-3 font-mono text-xs text-ink-muted">
            <span>{finding.rule_id}</span>
            <span className="flex items-center gap-2">
              {finding.conflict ? <span className="text-warn">通道冲突</span> : null}
              <span style={{ color: status.color }}>{status.label}</span>
            </span>
          </div>
        </button>
      </li>
    );
  }

  return (
    <AppShell active="workbench">
      <div className="flex flex-wrap items-center gap-3 text-xs text-ink-muted">
        <Link href="/workbench" className="underline underline-offset-4 hover:text-ink">
          返回工作台
        </Link>
        <span>/</span>
        <span className="font-mono">审查 {reviewId.slice(0, 8)}</span>
      </div>

      <div className="mt-4 flex flex-wrap items-end justify-between gap-4 border-b border-line pb-5">
        <div>
          <h1 className="font-serif text-2xl text-ink">
            {document?.filename ?? "加载中…"}
          </h1>
          <p className="mt-1 font-mono text-xs text-ink-muted">
            规则集 {review?.rule_set_version ?? "—"} · 语义{" "}
            {SEMANTIC_LABEL[review?.semantic_status ?? "disabled"] ?? review?.semantic_status}
            {review?.semantic_prompt_version
              ? `（${review.semantic_prompt_version}${
                  review.semantic_model ? ` · ${review.semantic_model}` : ""
                }）`
              : ""}{" "}
            · 文本 {document?.char_count ?? 0} 字 · 条款 {segments.length} 条
          </p>
          <p className="mt-1 text-xs text-ink-muted">
            文档画像：
            {review?.document_profile?.labels?.length
              ? review.document_profile.labels.join("、")
              : "未识别到特定场景"}
            {" · 完整性："}
            {review?.document_profile?.scope === "fragment" ? "片段" : "全文"}
            （
            {!review?.document_profile?.declared_scope ||
            review.document_profile.declared_scope === "auto"
              ? "自动识别"
              : "手动声明"}
            ；
            {review?.document_profile?.section_labels?.length
              ? `覆盖 ${review.document_profile.section_labels.join("、")}`
              : "未识别到章节"}
            ）
          </p>
        </div>
        <div className="flex items-end gap-6">
          <div className="text-right">
            <p className="text-xs text-ink-muted">证据类风险</p>
            <p className="font-mono text-2xl text-ink">{evidenceCount ?? "—"}</p>
            <p className="font-mono text-[11px] text-ink-muted">
              {completed ? `另有缺口 ${review?.gap_count ?? 0} 项` : "审查尚未完成"}
            </p>
          </div>
          <div className="flex items-end gap-2">
            <select
              aria-label="报告模板"
              value={template}
              onChange={(event) => {
                setTemplate(event.target.value);
                writeTemplate(event.target.value);
              }}
              className="h-9 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
            >
              <option value="standard">标准报告</option>
              <option value="executive">管理层摘要</option>
              <option value="audit">监管举证</option>
            </select>
            <button
              type="button"
              onClick={() => void exportReport("md")}
              disabled={Boolean(exporting) || loading || !completed}
              className="h-9 border border-line rounded-control px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
            >
              {exporting === "md" ? "导出中…" : "导出 Markdown"}
            </button>
            <button
              type="button"
              onClick={() => void exportReport("docx")}
              disabled={Boolean(exporting) || loading || !completed}
              className="h-9 border border-line rounded-control px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
            >
              {exporting === "docx" ? "导出中…" : "导出 Word"}
            </button>
            <button
              type="button"
              onClick={() => void exportReport("pdf")}
              disabled={Boolean(exporting) || loading || !completed}
              className="h-9 border border-line rounded-control px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
            >
              {exporting === "pdf" ? "导出中…" : "导出 PDF"}
            </button>
          </div>
        </div>
      </div>

      {error ? (
        <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
          {error}
        </p>
      ) : null}

      {loading ? (
        <p className="py-16 text-xs text-ink-muted">正在加载审查结果…</p>
      ) : review && review.status !== "completed" ? (
        <section aria-live="polite" className="mt-6 border border-line rounded-card shadow-card bg-surface px-6 py-8">
          {review.status === "failed" ? (
            <>
              <p className="text-sm text-ink">审查失败</p>
              <p className="mt-2 max-w-[60ch] text-xs leading-6 text-ink-muted">
                {review.error || "后台任务异常中断，未产出任何结论。"}
              </p>
              <p className="mt-2 text-xs leading-6 text-ink-muted">
                可直接重试，或回到工作台重新发起；任务会重新入队，本页会自动刷新。
              </p>
              <div className="mt-4 flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  onClick={() => void retryRun()}
                  disabled={busy}
                  className="h-9 border border-ink px-3 text-xs text-ink transition-colors duration-150 hover:bg-ink hover:text-paper disabled:opacity-40"
                >
                  {busy ? "提交中…" : "重试审查"}
                </button>
                <Link
                  href="/workbench"
                  className="inline-block h-9 border border-line rounded-control px-3 text-xs leading-8 text-ink transition-colors duration-150 hover:border-ink"
                >
                  返回工作台
                </Link>
              </div>
            </>
          ) : (
            <>
              <p className="text-sm text-ink">审查进行中</p>
              <p className="mt-2 max-w-[60ch] text-xs leading-6 text-ink-muted">
                规则与语义通道正在后台执行，本页每 1.5 秒自动刷新，完成后结论会直接出现在这里。
              </p>
              <p className="mt-3 font-mono text-xs text-ink-muted">
                规则集 {review.rule_set_version || "—"} ·{" "}
                {review.job?.status === "queued"
                  ? review.job.attempts > 0
                    ? `等待自动重试（已尝试 ${review.job.attempts} 次）`
                    : "排队中"
                  : `执行中${review.job?.attempts ? `（第 ${review.job.attempts} 次）` : ""} · 进度 ${review.job?.progress ?? 0}%`}
              </p>
            </>
          )}
        </section>
      ) : (
        <>
        <div className="mt-6 grid gap-8 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1.1fr)]">
          <section aria-label="原文条款">
            <h2 className="mb-3 text-xs uppercase tracking-wider text-ink-muted">原文</h2>
            <div className="max-h-[68vh] overflow-y-auto border-t border-line pr-2">
              {segments.map((segment) => {
                const hits = flaggedSegments.get(segment.index) ?? [];
                const isSelected =
                  selected?.segment_index !== null && selected?.segment_index === segment.index;
                const body = segment.text.startsWith(segment.heading)
                  ? segment.text.slice(segment.heading.length).trimStart()
                  : segment.text;
                return (
                  <article
                    key={segment.index}
                    id={`segment-${segment.index}`}
                    className={`border-b border-line py-4 pl-4 ${
                      hits.length
                        ? "border-l-[3px] border-l-danger"
                        : "border-l-[3px] border-l-transparent"
                    } ${isSelected ? "bg-accent-weak/40" : ""}`}
                  >
                    <div className="flex items-baseline gap-3">
                      <span className="font-mono text-xs text-ink-muted">
                        {String(segment.index + 1).padStart(2, "0")}
                      </span>
                      <h3 className="font-serif text-[15px] text-ink">{segment.heading}</h3>
                    </div>
                    {body ? (
                      <p className="mt-2 whitespace-pre-wrap text-[13px] leading-7 text-ink">
                        {body}
                      </p>
                    ) : null}
                  </article>
                );
              })}
            </div>
          </section>

          <section
            aria-label="风险清单"
            className="xl:max-h-[74vh] xl:overflow-y-auto xl:border-l xl:border-line xl:pl-8 xl:pr-2"
          >
            <div className="mb-3 flex items-baseline justify-between">
              <h2 className="text-xs uppercase tracking-wider text-ink-muted">风险清单</h2>
              <span className="font-mono text-xs text-ink-muted">
                待 {review?.pending_count ?? 0} · 采纳 {review?.accepted_count ?? 0} · 驳回{" "}
                {review?.rejected_count ?? 0}
              </span>
            </div>

            {findings.length > 0 ? (
              <div className="mb-3 flex flex-wrap items-center gap-2 border-t border-line pt-3 text-xs">
                <label htmlFor="category-filter" className="text-ink-muted">
                  类别
                </label>
                <select
                  id="category-filter"
                  value={category}
                  onChange={(event) => setCategory(event.target.value)}
                  className="h-8 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  <option value="all">全部（{findings.length}）</option>
                  {categories.map(([name, count]) => (
                    <option key={name} value={name}>
                      {name}（{count}）
                    </option>
                  ))}
                </select>
                <label htmlFor="severity-filter" className="ml-2 text-ink-muted">
                  严重度
                </label>
                <select
                  id="severity-filter"
                  value={severityFilter}
                  onChange={(event) => setSeverityFilter(event.target.value)}
                  className="h-8 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  <option value="all">全部</option>
                  <option value="high">高</option>
                  <option value="medium">中</option>
                  <option value="low">低</option>
                </select>
                <label htmlFor="status-filter" className="ml-2 text-ink-muted">
                  状态
                </label>
                <select
                  id="status-filter"
                  value={statusFilter}
                  onChange={(event) => setStatusFilter(event.target.value)}
                  className="h-8 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  <option value="all">全部</option>
                  <option value="pending">待复核</option>
                  <option value="accepted">已采纳</option>
                  <option value="rejected">已驳回</option>
                </select>
                <button
                  type="button"
                  onClick={toggleSelectAll}
                  className="text-ink-muted underline underline-offset-4 hover:text-ink"
                >
                  {allVisibleSelected ? "取消全选" : "全选当前"}
                </button>
              </div>
            ) : null}

            {checkedIds.length > 0 ? (
              <div className="mb-3 flex flex-wrap items-center gap-2 border border-line rounded-control bg-surface px-2 py-2 text-xs">
                <span className="font-mono text-ink-muted">已选 {checkedIds.length} 项</span>
                <input
                  aria-label="批量复核意见"
                  placeholder="批量意见（可选）"
                  value={batchNote}
                  onChange={(event) => {
                    setBatchNote(event.target.value);
                    writeDraft(reviewId, BATCH_NOTE_KEY, event.target.value);
                  }}
                  className="h-8 min-w-0 flex-1 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                />
                <button
                  type="button"
                  onClick={() => void decideBatch("accepted")}
                  disabled={busy}
                  className="h-8 border border-ink px-3 text-xs text-ink transition-colors duration-150 hover:bg-ink hover:text-paper disabled:opacity-40"
                >
                  批量采纳
                </button>
                <button
                  type="button"
                  onClick={() => void decideBatch("rejected")}
                  disabled={busy}
                  className="h-8 border border-line rounded-control px-3 text-xs text-ink-muted hover:text-ink disabled:opacity-40"
                >
                  批量驳回
                </button>
                <button
                  type="button"
                  onClick={() => setCheckedIds([])}
                  className="text-ink-muted underline underline-offset-4 hover:text-ink"
                >
                  取消
                </button>
              </div>
            ) : null}

            {findings.length === 0 ? (
              <div className="border border-line rounded-card shadow-card bg-surface p-5">
                <p className="text-sm text-ink">内置规则未发现风险</p>
                <p className="mt-2 text-xs leading-6 text-ink-muted">
                  这只代表当前规则集覆盖的检查项通过，不等同于整体合规。语义判定通道尚未接入。
                </p>
              </div>
            ) : visibleFindings.length === 0 ? (
              <p className="border border-line rounded-card shadow-card bg-surface px-4 py-6 text-xs text-ink-muted">
                当前筛选条件下没有风险项，可放宽类别、严重度或状态后重试。
              </p>
            ) : (
              <div className="space-y-6">
                <div>
                  <div className="flex items-baseline justify-between border-t border-line pt-2">
                    <h3 className="text-[11px] uppercase tracking-wider text-ink-muted">
                      证据类风险
                    </h3>
                    <span className="font-mono text-[11px] text-ink-muted">
                      {evidenceFindings.length}
                    </span>
                  </div>
                  {evidenceFindings.length === 0 ? (
                    <p className="py-3 text-xs text-ink-muted">
                      文档已覆盖章节内未发现风险。
                    </p>
                  ) : (
                    <ul className="divide-y divide-line">
                      {evidenceFindings.map((finding) => renderFinding(finding))}
                    </ul>
                  )}
                </div>

                {gapFindings.length > 0 ? (
                  <div>
                    <div className="flex items-baseline justify-between border-t border-line pt-2">
                      <h3 className="text-[11px] uppercase tracking-wider text-ink-muted">
                        覆盖缺口
                      </h3>
                      <span className="font-mono text-[11px] text-ink-muted">
                        {gapFindings.length}
                      </span>
                    </div>
                    <p className="mt-2 text-xs leading-6 text-ink-muted">
                      {review?.document_profile?.scope === "fragment"
                        ? "下列章节未出现在本文档中，无法区分「确实缺失」与「未包含在本片段内」，仅供参考。"
                        : "文档已判定为完整政策，下列章节在文中确实缺失，建议补充相关内容后重新审查。"}
                    </p>
                    <ul className="divide-y divide-line">
                      {gapFindings.map((finding) => renderFinding(finding))}
                    </ul>
                  </div>
                ) : null}
              </div>
            )}
          </section>

          <section
            aria-label="证据"
            className="xl:max-h-[74vh] xl:overflow-y-auto xl:border-l xl:border-line xl:pl-8 xl:pr-2"
          >
            <h2 className="mb-3 text-xs uppercase tracking-wider text-ink-muted">
              证据与依据
            </h2>
            {selected ? (
              <div className="space-y-6">
                <div>
                  <p className="text-xs text-ink-muted">{selected.category}</p>
                  <p className="mt-1 text-sm text-ink">{selected.law}</p>
                  <p className="font-mono text-[13px] text-ink">{selected.article}</p>
                </div>

                <div>
                  <p className="text-xs text-ink-muted">原文引用</p>
                  {selected.is_gap ? (
                    <p className="mt-1 text-[13px] leading-7 text-ink-muted">
                      该结论属覆盖缺口：文档未包含「{selected.category}
                      」对应章节，没有可定位的原文。请对照完整文档确认后再决定是否采纳。
                    </p>
                  ) : (
                    <>
                      <blockquote className="mt-1 border-l-2 border-line pl-4 text-[13px] leading-7 text-ink">
                        {selected.evidences[0]?.quote || "该规则为缺失项判定，无对应原文引用。"}
                      </blockquote>
                      {selected.evidences[0] ? (
                        <p className="mt-1 font-mono text-xs text-ink-muted">
                          位置 {selected.evidences[0].char_start}–
                          {selected.evidences[0].char_end}
                        </p>
                      ) : null}
                    </>
                  )}
                </div>

                <div>
                  <p className="text-xs text-ink-muted">整改建议</p>
                  <p className="mt-1 text-[13px] leading-7 text-ink">{selected.suggestion}</p>
                </div>

                {selected.conflict ? (
                  <div className="border-l-2 border-warn pl-4">
                    <p className="text-xs text-warn">通道冲突</p>
                    <p className="mt-1 text-[13px] leading-7 text-ink">
                      规则与语义结论不一致，请结合原文判断后复核。
                    </p>
                  </div>
                ) : null}

                {selected.semantic_reason ? (
                  <div>
                    <p className="text-xs text-ink-muted">语义判断</p>
                    <p className="mt-1 text-[13px] leading-7 text-ink">
                      {selected.semantic_reason}
                    </p>
                  </div>
                ) : null}

                <dl className="grid grid-cols-2 gap-3 border-t border-line pt-4 text-xs text-ink-muted">
                  <div>
                    <dt>判定来源</dt>
                    <dd className="text-ink">
                      {SOURCE_LABEL[selected.source] ?? selected.source}
                    </dd>
                  </div>
                  <div>
                    <dt>置信度</dt>
                    <dd className="font-mono text-ink">{selected.confidence.toFixed(2)}</dd>
                  </div>
                </dl>

                <div className="border-t border-line pt-4">
                  <label htmlFor="decision-note" className="text-xs text-ink-muted">
                    复核意见
                  </label>
                  <textarea
                    id="decision-note"
                    rows={3}
                    value={note}
                    onChange={(event) => {
                      setNote(event.target.value);
                      writeDraft(reviewId, selected.id, event.target.value);
                    }}
                    placeholder="可选，记录采纳或驳回的理由"
                    className="mt-1 w-full border border-line rounded-control bg-surface p-2 text-[13px] text-ink outline-none focus:border-ink"
                  />
                  <div className="mt-2 flex gap-2">
                    <button
                      type="button"
                      onClick={() => void decide("accepted")}
                      disabled={busy}
                      className="h-9 border border-ink px-4 text-xs text-ink transition-colors duration-150 hover:bg-ink hover:text-paper disabled:opacity-40"
                    >
                      {busy ? "提交中…" : "采纳"}
                    </button>
                    <button
                      type="button"
                      onClick={() => void decide("rejected")}
                      disabled={busy}
                      className="h-9 border border-line rounded-control px-4 text-xs text-ink-muted hover:text-ink disabled:opacity-40"
                    >
                      驳回
                    </button>
                  </div>
                </div>
              </div>
            ) : (
              <p className="text-xs text-ink-muted">选择左侧风险项查看依据。</p>
            )}
          </section>
        </div>
        <section aria-label="复核记录" className="mt-10">
          <div className="flex flex-wrap items-end justify-between gap-3 border-b border-line pb-2">
            <h2 className="text-xs uppercase tracking-wider text-ink-muted">复核记录</h2>
            <div className="flex flex-wrap items-center gap-3 font-mono text-[11px] text-ink-muted">
              {restorableHistory.length > 0 ? (
                <button
                  type="button"
                  disabled={batchRestoring}
                  onClick={toggleHistoryPageSelection}
                  className="font-sans text-xs underline underline-offset-4 hover:text-ink disabled:opacity-40"
                >
                  {historyAllSelected
                    ? "取消全选本页"
                    : `全选本页（${restorableHistory.length}）`}
                </button>
              ) : null}
              {historyChecked.length > 0 ? (
                <>
                  <button
                    type="button"
                    disabled={batchRestoring}
                    onClick={requestBatchRestore}
                    className="h-8 border border-ink rounded-control bg-ink px-3 font-sans text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
                  >
                    {batchRestoring ? "恢复中…" : `恢复所选（${historyChecked.length}）`}
                  </button>
                  <button
                    type="button"
                    disabled={batchRestoring}
                    onClick={() => setHistoryChecked([])}
                    className="font-sans text-xs underline underline-offset-4 hover:text-ink disabled:opacity-40"
                  >
                    清空
                  </button>
                </>
              ) : null}
              <label className="flex items-center gap-2 font-sans text-xs">
                结论
                <select
                  value={historyDecision}
                  onChange={(event) => {
                    const next = event.target.value;
                    setHistoryDecision(next);
                    setHistoryChecked([]);
                    void loadHistory(0, { decision: next });
                  }}
                  className="h-8 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  <option value="">全部</option>
                  <option value="accepted">采纳</option>
                  <option value="rejected">驳回</option>
                </select>
              </label>
              <span className="flex flex-wrap items-center gap-2">
                共 {decisionTotal} 条 · 最近在前
                <label className="flex items-center gap-1 font-sans">
                  每页
                  <select
                    value={historyPageSize}
                    onChange={(event) => {
                      const size = Number(event.target.value);
                      setHistoryPageSize(size);
                      void loadHistory(0, { size });
                    }}
                    className="h-8 border border-line rounded-control bg-surface px-1 text-xs text-ink outline-none focus:border-ink"
                  >
                    {HISTORY_PAGE_SIZES.map((size) => (
                      <option key={size} value={size}>
                        {size}
                      </option>
                    ))}
                  </select>
                  条
                </label>
              </span>
            </div>
          </div>
          <div className="mt-2 flex flex-wrap items-end gap-2 text-xs">
            <label className="flex flex-col gap-1 text-ink-muted">
              操作者邮箱
              <input
                value={historyActorDraft}
                onChange={(event) => setHistoryActorDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") applyHistoryFilters();
                }}
                placeholder="完整邮箱"
                className="h-8 w-[200px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
              />
            </label>
            <label className="flex flex-col gap-1 text-ink-muted">
              起始日期
              <input
                type="date"
                value={historySinceDraft}
                onChange={(event) => setHistorySinceDraft(event.target.value)}
                className="h-8 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
              />
            </label>
            <label className="flex flex-col gap-1 text-ink-muted">
              截止日期
              <input
                type="date"
                value={historyUntilDraft}
                onChange={(event) => setHistoryUntilDraft(event.target.value)}
                className="h-8 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
              />
            </label>
            <button
              type="button"
              onClick={applyHistoryFilters}
              className="h-8 border border-ink px-3 text-xs text-ink transition-colors duration-150 hover:bg-ink hover:text-paper"
            >
              查询
            </button>
            <button
              type="button"
              onClick={clearHistoryFilters}
              className="h-8 text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
            >
              清除条件
            </button>
          </div>
          {decisionError ? (
            <p role="alert" className="mt-2 border-l-2 border-danger pl-3 text-xs text-danger">
              {decisionError}
            </p>
          ) : null}
          {restorePreview ? (
            <div className="mt-3 border border-line rounded-card shadow-card bg-surface px-4 py-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="text-sm text-ink">恢复预览</p>
                  <p className="mt-1 text-xs leading-5 text-ink-muted">
                    将改写 {restorePreview.rows.length} 个风险项：
                    {restorePreview.rows.filter((row) => row.changed).length} 项与当前不同，
                    {restorePreview.rows.filter((row) => !row.changed).length} 项一致；确认后追加恢复记录，历史记录保留。
                    {restorePreview.batch
                      ? "同一风险项选中多条时以最后选中的为准。"
                      : ""}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setRestorePreview(null)}
                  className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                >
                  取消
                </button>
              </div>
              <div className="mt-3 overflow-x-auto">
                <table className="w-full border-collapse text-[13px]">
                  <thead>
                    <tr className="text-left text-xs text-ink-muted">
                      <th className="py-2 pr-3 font-normal">规则</th>
                      <th className="py-2 pr-3 font-normal">当前结论 / 意见</th>
                      <th className="py-2 font-normal">恢复后结论 / 意见</th>
                    </tr>
                  </thead>
                  <tbody>
                    {restorePreview.rows.map((row) => (
                      <tr key={row.findingId} className="border-t border-line align-top">
                        <td className="py-2 pr-3 text-ink">
                          <span className="font-mono text-[11px] text-ink-muted">
                            {row.ruleId}
                          </span>{" "}
                          {row.ruleName}
                        </td>
                        <td className="py-2 pr-3 text-ink-muted">
                          {DECISION_LABEL[row.currentDecision] ?? row.currentDecision}
                          <span className="mt-1 block text-xs">
                            意见：{row.currentNote || "—"}
                          </span>
                        </td>
                        <td className="py-2">
                          <span
                            className={
                              row.targetDecision === "accepted"
                                ? "text-ok"
                                : row.targetDecision === "rejected"
                                  ? "text-danger"
                                  : "text-ink-muted"
                            }
                          >
                            {DECISION_LABEL[row.targetDecision] ?? row.targetDecision}
                          </span>
                          <span
                            className={`ml-2 text-[11px] ${
                              row.changed ? "text-warn" : "text-ink-muted"
                            }`}
                          >
                            {row.changed ? "有变化" : "一致"}
                          </span>
                          <span className="mt-1 block text-xs text-ink-muted">
                            意见：{row.targetNote || "—"}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="mt-3 flex items-center gap-3">
                <button
                  type="button"
                  onClick={() => void confirmRestorePreview()}
                  disabled={Boolean(restoringId) || batchRestoring}
                  className="h-8 border border-ink rounded-control bg-ink px-3 text-xs text-paper transition-colors duration-150 hover:bg-ink/90 disabled:opacity-40"
                >
                  {restoringId || batchRestoring ? "恢复中…" : "确认恢复"}
                </button>
                <button
                  type="button"
                  onClick={() => setRestorePreview(null)}
                  className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                >
                  取消
                </button>
              </div>
            </div>
          ) : null}
          {decisions.length === 0 ? (
            <p className="mt-3 text-xs text-ink-muted">
              {historyDecision || historyActor || historySince || historyUntil
                ? "当前筛选下没有复核记录。"
                : "尚无复核记录；采纳或驳回后在此留档，重跑审查也不覆盖。"}
            </p>
          ) : (
            <>
            <ul className="mt-3 divide-y divide-line border-t border-line sm:hidden">
              {decisions.map((item) => (
                <li key={item.id} className="py-3 text-[13px]">
                  <div className="flex items-baseline justify-between gap-3">
                    <label className="flex items-center gap-2">
                      {findings.some((finding) => finding.id === item.finding_id) ? (
                        <input
                          type="checkbox"
                          checked={historyChecked.includes(item.id)}
                          onChange={() => toggleHistoryCheck(item.id)}
                          aria-label={`选择复核记录 ${item.id}`}
                          className="h-3.5 w-3.5 accent-[var(--ink)]"
                        />
                      ) : null}
                      <span className="font-mono text-[11px] text-ink-muted">
                        {formatHistoryTime(item.created_at)}
                      </span>
                    </label>
                    <span
                      className={
                        item.decision === "accepted"
                          ? "text-ok"
                          : item.decision === "rejected"
                            ? "text-danger"
                            : "text-ink-muted"
                      }
                    >
                      {DECISION_LABEL[item.decision] ?? item.decision}
                    </span>
                  </div>
                  <p className="mt-1 text-ink">
                    <span className="font-mono text-[11px] text-ink-muted">{item.rule_id}</span>{" "}
                    {item.rule_name}
                  </p>
                  <p className="mt-1 text-ink-muted">{item.note || "—"}</p>
                  <p className="mt-1 text-xs text-ink-muted">
                    {item.actor_email || item.actor_id || "—"}
                    {item.restored_from ? " · 恢复记录" : ""}
                  </p>
                  {findings.some((finding) => finding.id === item.finding_id) ? (
                    <button
                      type="button"
                      disabled={Boolean(restoringId)}
                      onClick={() => openRestorePreview([item], false)}
                      className="mt-2 text-[11px] text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
                    >
                      {restoringId === item.id ? "恢复中…" : "恢复此结论"}
                    </button>
                  ) : null}
                </li>
              ))}
            </ul>
            <table className="mt-3 hidden w-full border-collapse text-[13px] sm:table">
              <thead>
                <tr className="text-left text-xs text-ink-muted">
                  <th className="w-8 py-2 font-normal" aria-label="选择" />
                  <th className="w-40 py-2 font-normal">时间</th>
                  <th className="py-2 font-normal">规则</th>
                  <th className="w-16 py-2 font-normal">结论</th>
                  <th className="py-2 font-normal">意见</th>
                  <th className="w-44 py-2 font-normal">操作者</th>
                  <th className="w-24 py-2 font-normal">操作</th>
                </tr>
              </thead>
              <tbody>
                {decisions.map((item) => (
                  <tr key={item.id} className="border-t border-line align-top">
                    <td className="py-2">
                      {findings.some((finding) => finding.id === item.finding_id) ? (
                        <input
                          type="checkbox"
                          checked={historyChecked.includes(item.id)}
                          onChange={() => toggleHistoryCheck(item.id)}
                          aria-label={`选择复核记录 ${item.id}`}
                          className="h-3.5 w-3.5 accent-[var(--ink)]"
                        />
                      ) : null}
                    </td>
                    <td className="py-2 font-mono text-[11px] text-ink-muted">
                      {formatHistoryTime(item.created_at)}
                    </td>
                    <td className="py-2 text-ink">
                      <span className="font-mono text-[11px] text-ink-muted">{item.rule_id}</span>{" "}
                      {item.rule_name}
                    </td>
                    <td
                      className={`py-2 ${
                        item.decision === "accepted"
                          ? "text-ok"
                          : item.decision === "rejected"
                            ? "text-danger"
                            : "text-ink-muted"
                      }`}
                    >
                      {DECISION_LABEL[item.decision] ?? item.decision}
                    </td>
                    <td className="py-2 text-ink-muted">{item.note || "—"}</td>
                    <td className="py-2 text-xs text-ink-muted">
                      {item.actor_email || item.actor_id || "—"}
                      {item.restored_from ? " · 恢复记录" : ""}
                    </td>
                    <td className="py-2 text-xs">
                      {findings.some((finding) => finding.id === item.finding_id) ? (
                        <button
                          type="button"
                          disabled={Boolean(restoringId)}
                          onClick={() => openRestorePreview([item], false)}
                          className="text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
                        >
                          {restoringId === item.id ? "恢复中…" : "恢复"}
                        </button>
                      ) : (
                        <span className="text-ink-muted">已重建</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            </>
          )}
          {decisionTotal > historyPageSize ? (
            <div className="mt-3 flex items-center justify-between font-mono text-[11px] text-ink-muted">
              <button
                type="button"
                disabled={decisionPage === 0}
                onClick={() => void loadHistory(decisionPage - 1)}
                className="h-8 border border-line rounded-control px-3 disabled:opacity-40"
              >
                上一页
              </button>
              <span className="flex items-center gap-2">
                第 {decisionPage + 1} / {Math.ceil(decisionTotal / historyPageSize)} 页
                <span className="flex items-center gap-1 font-sans">
                  跳至
                  <input
                    value={historyJumpDraft}
                    onChange={(event) => setHistoryJumpDraft(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") jumpHistoryPage();
                    }}
                    inputMode="numeric"
                    placeholder={String(decisionPage + 1)}
                    aria-label="跳转复核记录页码"
                    className="h-8 w-12 border border-line rounded-control bg-surface px-1 text-center font-mono text-xs text-ink outline-none focus:border-ink"
                  />
                  <button
                    type="button"
                    onClick={jumpHistoryPage}
                    className="text-ink underline underline-offset-4"
                  >
                    跳转
                  </button>
                </span>
              </span>
              <button
                type="button"
                disabled={(decisionPage + 1) * historyPageSize >= decisionTotal}
                onClick={() => void loadHistory(decisionPage + 1)}
                className="h-8 border border-line rounded-control px-3 disabled:opacity-40"
              >
                下一页
              </button>
            </div>
          ) : null}
        </section>
        </>
      )}
    </AppShell>
  );
}
