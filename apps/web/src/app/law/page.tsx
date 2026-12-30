"use client";

import Link from "next/link";
import { useCallback, useEffect, useId, useRef, useState } from "react";

import AppShell from "@/components/AppShell";
import QaCitationSnapshotPanel from "@/components/QaCitationSnapshotPanel";
import {
  ApiError,
  acknowledgeLawSource,
  acknowledgeAllLawSourceChanges,
  acknowledgeLawSourceChanges,
  applyLawCorpusUpdate,
  approveLawCorpusUpdate,
  askLaw,
  cancelLawCorpusRollback,
  checkLawSource,
  createLawCorpusUpdate,
  createLawSource,
  decideLawCorpusRollback,
  clearLawQaSessionTitle,
  deleteLawQaRecord,
  deleteLawQaSession,
  renameLawQaSession,
  discardLawCorpusUpdate,
  downloadLawQaReport,
  downloadLawQaSessionReport,
  generateLawImpactNotices,
  getApprovalGroups,
  getLawCorpusUpdate,
  getLawQaFeedbackStats,
  getLawQaSession,
  getLawUpdateImpact,
  getUser,
  listLawArticles,
  listLawCorpusUpdates,
  listLawImpactNotices,
  listLawQaRecords,
  listLawQaSessions,
  listLawSourceChanges,
  listLawSources,
  listLaws,
  rollbackLawCorpusUpdate,
  submitLawQaFeedback,
  updateLawSource,
} from "@/lib/api";
import type {
  ApprovalGroup,
  LawArticle,
  LawAskResult,
  LawCatalogItem,
  LawCorpusStructuredDiff,
  LawCorpusUpdate,
  LawCorpusUpdateApproval,
  LawImpactNotice,
  LawImpactNoticeGenerateResult,
  LawQaFeedbackStats,
  LawQaRecord,
  LawQaReferenceCheck,
  LawQaSession,
  LawQaSessionSummary,
  LawSource,
  LawSourceChange,
  LawSourceChangeDiff,
  LawUpdateImpact,
} from "@/lib/types";

const PAGE_SIZE = 10;
// 问答记录每页条数：默认紧凑，可在 5/10/20 之间切换
const QA_PAGE_SIZES = [5, 10, 20];
const QA_PAGE_SIZE = QA_PAGE_SIZES[0];
const QA_PAGE_QUERY = "qaPage";
const QA_SIZE_QUERY = "qaSize";
// 问答筛选入地址栏的参数名；状态只接受与下拉一致的取值
const QA_STATUS_VALUES = ["answered", "refused"];
const QA_STATUS_QUERY = "qaStatus";
const QA_LAW_QUERY = "qaLaw";
const QA_KEYWORD_QUERY = "qaKeyword";
const QA_SINCE_QUERY = "qaSince";
const QA_UNTIL_QUERY = "qaUntil";
// 当前多轮会话编号：刷新或分享后按编号恢复整段对话
const QA_SESSION_QUERY = "qaSession";
// 反馈统计时间窗口单独入地址栏：只影响统计看板，不影响记录列表
const FEEDBACK_SINCE_QUERY = "fbSince";
const FEEDBACK_UNTIL_QUERY = "fbUntil";
// 条文检索区筛选与页码入地址栏（与问答记录的 qa* 参数分开命名）
const SEARCH_Q_QUERY = "searchQ";
const SEARCH_LAW_QUERY = "searchLaw";
const SEARCH_ARTICLE_QUERY = "searchArticle";
const SEARCH_PAGE_QUERY = "searchPage";
// 变化历史每页条数：来源详情里的小列表，翻页成本很低
const CHANGE_PAGE_SIZE = 5;
// 最近会话每页条数：接口支持 1–50，固定 10 与其余小列表保持一致
const SESSION_PAGE_SIZE = 10;
const LAW_ROLES = ["platform_admin", "tenant_admin", "reviewer", "auditor"];
const LAW_WRITE_ROLES = ["platform_admin", "tenant_admin"];
const TOP_K_OPTIONS = [3, 5, 8];
const UPDATE_STATUS_LABELS: Record<string, string> = {
  pending: "待审",
  applied: "已应用",
  discarded: "已弃用",
  rolled_back: "已回滚",
};
const DECISION_LABEL: Record<string, string> = {
  pending: "待审批",
  approved: "已通过",
  rejected: "已驳回",
};
const DECISION_COLOR: Record<string, string> = {
  pending: "text-ink-muted",
  approved: "text-ok",
  rejected: "text-danger",
};

function approvedCount(item: LawCorpusUpdate): number {
  return item.approvals.filter((row: LawCorpusUpdateApproval) => row.decision === "approved")
    .length;
}

function approvedRollbackCount(item: LawCorpusUpdate): number {
  return item.rollback_approvals.filter(
    (row: LawCorpusUpdateApproval) => row.decision === "approved",
  ).length;
}

function canApply(item: LawCorpusUpdate): boolean {
  return item.approvers.length === 0 || approvedCount(item) >= item.approval_threshold;
}
// 受影响历史工作面板：审查状态与工作台标签一致
const REVIEW_STATUS_LABELS: Record<string, string> = {
  pending: "排队中",
  running: "审查中",
  completed: "已完成",
  failed: "失败",
};
// 复核状态与审查详情页标签一致
const FINDING_DECISION_LABELS: Record<string, string> = {
  pending: "待复核",
  accepted: "已采纳",
  rejected: "已驳回",
};
const FINDING_DECISION_COLORS: Record<string, string> = {
  pending: "text-ink-muted",
  accepted: "text-ok",
  rejected: "text-ink-muted",
};
// 严重度与整改闭环页标签一致
const SEVERITY_LABELS: Record<string, string> = { high: "高", medium: "中", low: "低" };
const SEVERITY_COLORS: Record<string, string> = {
  high: "text-danger",
  medium: "text-warn",
  low: "text-ink-muted",
};
// 影响面板「可能相关」线索类型（只读折叠区）
const POSSIBLE_REASON_LABELS: Record<string, string> = {
  law_article: "法规/条号线索",
  rule_mapping: "规则映射线索",
};
// 整改任务状态沿用整改闭环页标签
const TASK_STATUS_LABELS: Record<string, string> = {
  open: "待处理",
  in_progress: "整改中",
  pending_review: "待复验",
  verified: "已复验",
  closed: "已关闭",
};
const TASK_STATUS_COLORS: Record<string, string> = {
  open: "text-warn",
  in_progress: "text-ink",
  pending_review: "text-accent",
  verified: "text-ok",
  closed: "text-ink-muted",
};
// 复查提示状态标签与颜色：与后端 law_impact_notices.status 及工作台收件箱一致
const NOTICE_STATUS_LABELS: Record<string, string> = {
  open: "待处理",
  review_scheduled: "已安排复查",
  no_action: "无需处理",
  snoozed: "稍后提醒",
  withdrawn: "已撤回",
};
const NOTICE_STATUS_COLORS: Record<string, string> = {
  open: "text-warn",
  review_scheduled: "text-accent",
  no_action: "text-ok",
  snoozed: "text-ink",
  withdrawn: "text-ink-muted",
};
// 法规页按更新单查看提示：每页 50 条（scope=all 含已处理与已撤回）
const NOTICE_LIST_LIMIT = 50;
// 影响清单每页展示上限：与后端 IMPACT_REVIEW_LIST_LIMIT / IMPACT_TASK_LIST_LIMIT 一致
const REVIEW_LIST_LIMIT = 50;
const TASK_LIST_LIMIT = 200;
// 「可能相关」折叠区每页审查数：与后端 POSSIBLE_RELATED_REVIEW_LIMIT 一致
const POSSIBLE_REVIEW_LIMIT = 20;
// 单个审查展示的命中结论上限：与后端 IMPACT_FINDINGS_PER_REVIEW_LIMIT 一致
const FINDINGS_PER_REVIEW_LIMIT = 100;
// 引用快照收录状态说明：取值与后端审查引用快照一致（captured 无需额外说明）
const SNAPSHOT_STATUS_NOTES: Record<string, string> = {
  article_not_indexed:
    "审查时语料未收录该条文原文：法规代码可识别，但当时无法保存条文原文，不能直接比对原文差异。",
  law_code_missing:
    "规则未写法规代码且无法按法规名称反查：审查时未定位到具体法规语料，快照无法保留条文原文与版本。",
};

function snapshotStatusNote(status: string): string {
  if (status === "captured") return "";
  if (SNAPSHOT_STATUS_NOTES[status]) return SNAPSHOT_STATUS_NOTES[status];
  return status
    ? `引用快照收录状态为 ${status}：未确认审查时已收录条文原文。`
    : "未记录引用快照收录状态：旧记录可能未保存条文原文，请以审查快照为准。";
}

const SOURCE_STATUS_LABELS: Record<string, string> = {
  ok: "正常",
  changed: "有变化",
  error: "抓取失败",
};
const EMPTY_SOURCE_FORM = { law_code: "PIPL", law_name: "", url: "", interval: "1440" };

// 变化历史筛选：全部 / 待确认 / 已确认
type ChangeFilter = "all" | "pending" | "acked";
const CHANGE_FILTERS: { key: ChangeFilter; label: string }[] = [
  { key: "all", label: "全部" },
  { key: "pending", label: "待确认" },
  { key: "acked", label: "已确认" },
];
const CHANGE_EMPTY_TEXT: Record<ChangeFilter, string> = {
  all: "暂无变化记录：建立基线后内容一致，或尚未发生指纹变化。",
  pending: "没有待确认的变化。",
  acked: "没有已确认的变化。",
};
const DIFF_STATUS_LABELS: Record<string, string> = {
  added: "新增条",
  removed: "删除条",
  updated: "修订",
};
// 结构化款/项差异：变化类型的中文与着色
const STRUCTURED_CHANGE_LABELS: Record<string, string> = {
  added: "新增",
  removed: "删除",
  updated: "修订",
};
const STRUCTURED_CHANGE_COLORS: Record<string, string> = {
  added: "text-ok",
  removed: "text-danger",
  updated: "text-warn",
};
// 差评原因分类：与后端 qa_history.FEEDBACK_REASONS 保持同码同序
const QA_FEEDBACK_REASONS: { value: string; label: string }[] = [
  { value: "citation_issue", label: "引用不准确或缺失" },
  { value: "conclusion_wrong", label: "结论不正确" },
  { value: "incomplete", label: "回答不完整" },
  { value: "outdated", label: "法规文本过期" },
  { value: "irrelevant", label: "答非所问" },
  { value: "other", label: "其他原因" },
];
const QA_FEEDBACK_REASON_LABELS: Record<string, string> = Object.fromEntries(
  QA_FEEDBACK_REASONS.map((item) => [item.value, item.label]),
);

/** 结构化款/项差异：变化列表 + 并排款/项视图；无变化时返回 null，由调用方回落统一 diff。 */
function LawStructuredDiffView({ diff }: { diff: Partial<LawCorpusStructuredDiff> }) {
  const changes = diff.changes ?? [];
  const summary = diff.summary;
  const oldUnits = diff.old_units ?? [];
  const newUnits = diff.new_units ?? [];
  if (changes.length === 0) {
    return null;
  }
  // 下标 → 高亮色：修订两侧都标黄，删除只标旧侧红、新增只标新侧绿
  const oldFlags = new Map<number, string>();
  const newFlags = new Map<number, string>();
  for (const change of changes) {
    if (change.old_index !== null && change.old_index !== undefined) {
      oldFlags.set(change.old_index, change.type === "updated" ? "warn" : "danger");
    }
    if (change.new_index !== null && change.new_index !== undefined) {
      newFlags.set(change.new_index, change.type === "updated" ? "warn" : "ok");
    }
  }
  const sideStyle = (flag: string | undefined) =>
    flag === "danger"
      ? "border-l-2 border-danger pl-1 text-danger"
      : flag === "ok"
        ? "border-l-2 border-ok pl-1 text-ok"
        : flag === "warn"
          ? "border-l-2 border-warn pl-1 text-warn"
          : "border-l-2 border-line pl-1";
  return (
    <div className="mt-1">
      <p className="leading-5">
        {summary
          ? `款/项变化：修订 ${summary.updated} · 删除 ${summary.removed} · 新增 ${summary.added}（款 ${summary.paragraphs_old}→${summary.paragraphs_new}，项 ${summary.items_old}→${summary.items_new}）`
          : `款/项变化：${changes.length} 条`}
        {diff.truncated ? "，超出上限已截断" : ""}
      </p>
      <ul className="mt-1 space-y-1">
        {changes.map((change, index) => (
          <li
            key={index}
            className={`leading-5 ${STRUCTURED_CHANGE_COLORS[change.type] ?? "text-ink-muted"}`}
          >
            <span className="font-mono">
              【{STRUCTURED_CHANGE_LABELS[change.type] ?? change.type}】
              {change.kind === "item" ? "项" : "款"} {change.new_label || change.old_label}
            </span>
            {change.type === "updated" ? (
              <>
                <span className="block whitespace-pre-wrap text-danger">- {change.old}</span>
                <span className="block whitespace-pre-wrap text-ok">+ {change.new}</span>
              </>
            ) : (
              <span className="block whitespace-pre-wrap">
                {change.type === "added" ? `+ ${change.new}` : `- ${change.old}`}
              </span>
            )}
          </li>
        ))}
      </ul>
      <details className="mt-1">
        <summary className="cursor-pointer select-none">
          并排款/项视图（旧 {oldUnits.length} · 新 {newUnits.length}）
        </summary>
        <div className="mt-1 grid gap-2 md:grid-cols-2">
          <div>
            <p className="mb-1 font-mono text-ink">旧版正文</p>
            {oldUnits.map((unit, index) => (
              <p
                key={index}
                className={`flex gap-1 whitespace-pre-wrap leading-5 ${sideStyle(
                  oldFlags.get(index),
                )}`}
              >
                <span className="shrink-0 font-mono">{unit.label}</span>
                <span>{unit.text}</span>
              </p>
            ))}
          </div>
          <div>
            <p className="mb-1 font-mono text-ink">新版正文</p>
            {newUnits.map((unit, index) => (
              <p
                key={index}
                className={`flex gap-1 whitespace-pre-wrap leading-5 ${sideStyle(
                  newFlags.get(index),
                )}`}
              >
                <span className="shrink-0 font-mono">{unit.label}</span>
                <span>{unit.text}</span>
              </p>
            ))}
          </div>
        </div>
      </details>
    </div>
  );
}

/** 逐字差异：删除段红色删除线、新增段绿色下划线，相同段正常显示。 */
function LawSourceDiffView({ diff }: { diff: LawSourceChangeDiff }) {
  const sections = diff.sections ?? [];
  if (sections.length === 0) {
    return (
      <p className="mt-1 text-xs text-ink-muted">
        无逐字差异（缺少上一次正文快照或超出存储上限）。
      </p>
    );
  }
  return (
    <div className="mt-1 flex flex-col gap-2 border-l border-line pl-2">
      {sections.map((section) => {
        const structured = section.structured;
        const structuredChanges = structured?.changes ?? [];
        return (
          <div key={section.article_no} className="text-xs leading-5">
            <div className="flex flex-wrap items-center gap-2 text-ink-muted">
              <span className="font-mono">{section.article_no}</span>
              <span>{DIFF_STATUS_LABELS[section.status] ?? section.status}</span>
            </div>
            <p className="whitespace-pre-wrap break-all text-ink">
              {section.segments.map((segment, index) =>
                segment.op === "delete" ? (
                  <span key={index} className="text-danger line-through">
                    {segment.text}
                  </span>
                ) : segment.op === "insert" ? (
                  <span key={index} className="text-ok underline underline-offset-2">
                    {segment.text}
                  </span>
                ) : (
                  <span key={index}>{segment.text}</span>
                ),
              )}
            </p>
            {structured && structuredChanges.length > 0 ? (
              <div className="mt-1 border-l-2 border-warn/40 pl-2">
                <p className="text-ink-muted">
                  {structured.summary
                    ? `款/项对齐：修订 ${structured.summary.updated} · 删除 ${structured.summary.removed} · 新增 ${structured.summary.added}（款 ${structured.summary.paragraphs_old}→${structured.summary.paragraphs_new}，项 ${structured.summary.items_old}→${structured.summary.items_new}）`
                    : `款/项对齐：${structuredChanges.length} 条`}
                  {structured.truncated ? "，超出上限已截断" : ""}
                </p>
                <ul className="mt-1 space-y-1">
                  {structuredChanges.map((change, index) => (
                    <li
                      key={index}
                      className={STRUCTURED_CHANGE_COLORS[change.type] ?? "text-ink-muted"}
                    >
                      <span className="font-mono">
                        【{STRUCTURED_CHANGE_LABELS[change.type] ?? change.type}】
                        {change.kind === "item" ? "项" : "款"} {change.new_label || change.old_label}
                      </span>
                      {change.type === "updated" ? (
                        <>
                          <span className="block whitespace-pre-wrap text-danger">- {change.old}</span>
                          <span className="block whitespace-pre-wrap text-ok">+ {change.new}</span>
                        </>
                      ) : (
                        <span className="block whitespace-pre-wrap">
                          {change.type === "added" ? `+ ${change.new}` : `- ${change.old}`}
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </div>
        );
      })}
      {diff.truncated ? (
        <p className="text-xs text-ink-muted">差异较长，已截断显示。</p>
      ) : null}
      {diff.structured_truncated ? (
        <p className="text-xs text-ink-muted">
          部分条号的款/项对齐超出存储上限，已省略。
        </p>
      ) : null}
    </div>
  );
}

function formatTime(value: string | null): string {
  if (!value) return "—";
  return new Date(value).toLocaleString("zh-CN", { hour12: false });
}

/** 复查提示生成反馈：created/refreshed/unchanged/skipped 的中文摘要；重复生成明确提示已存在。 */
function noticeGenerationFeedback(result: LawImpactNoticeGenerateResult): string {
  const counts = `新建 ${result.created} · 更新 ${result.refreshed} · 已存在 ${result.unchanged} · 已处理跳过 ${result.skipped}`;
  if (result.created > 0 || result.refreshed > 0) {
    return `已生成复查提示：${counts}。`;
  }
  if (result.unchanged > 0) {
    return `复查提示已存在，未重复创建：${counts}。`;
  }
  if (result.skipped > 0) {
    return `相关提示已处理，本次全部跳过：${counts}。`;
  }
  return `本次没有新建或更新的复查提示：${counts}。`;
}

/** 日期选择转接口时间窗：起始日含 00:00，截止日含 23:59:59（按浏览器本地时区）。 */
function dateWindow(sinceDate: string, untilDate: string) {
  return {
    since: sinceDate ? new Date(`${sinceDate}T00:00:00`).toISOString() : undefined,
    until: untilDate ? new Date(`${untilDate}T23:59:59.999`).toISOString() : undefined,
  };
}

const EMPTY_FILTERS = { q: "", law: "", article: "" };

type Filters = typeof EMPTY_FILTERS;

const EMPTY_QA_FILTERS = {
  status: "",
  lawCode: "",
  keyword: "",
  since: "",
  until: "",
};

type QaFilters = typeof EMPTY_QA_FILTERS;

/** 地址栏日期只接受能解析的 YYYY-MM-DD；其余（含不可能的月份）视为未填。 */
function readQueryDate(value: string | null): string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return "";
  return Number.isNaN(new Date(`${value}T00:00:00`).getTime()) ? "" : value;
}

/** 从地址栏读取问答记录页码、页大小、筛选与反馈统计窗口；非法值回落默认，页码越界由首次加载后钳制。 */
function readQaListState(): {
  page: number;
  size: number;
  filters: QaFilters;
  feedbackSince: string;
  feedbackUntil: string;
  session: string;
  search: { q: string; law: string; article: string; pageIndex: number };
} {
  const empty = {
    page: 0,
    size: QA_PAGE_SIZE,
    filters: { ...EMPTY_QA_FILTERS },
    feedbackSince: "",
    feedbackUntil: "",
    session: "",
    search: { q: "", law: "", article: "", pageIndex: 0 },
  };
  if (typeof window === "undefined") return empty;
  const params = new URLSearchParams(window.location.search);
  const page = Number.parseInt(params.get(QA_PAGE_QUERY) ?? "", 10);
  const size = Number.parseInt(params.get(QA_SIZE_QUERY) ?? "", 10);
  const status = params.get(QA_STATUS_QUERY) ?? "";
  const session = params.get(QA_SESSION_QUERY) ?? "";
  return {
    page: Number.isInteger(page) && page >= 0 ? page : 0,
    size: QA_PAGE_SIZES.includes(size) ? size : QA_PAGE_SIZE,
    filters: {
      status: QA_STATUS_VALUES.includes(status) ? status : "",
      lawCode: params.get(QA_LAW_QUERY) ?? "",
      keyword: params.get(QA_KEYWORD_QUERY) ?? "",
      since: readQueryDate(params.get(QA_SINCE_QUERY)),
      until: readQueryDate(params.get(QA_UNTIL_QUERY)),
    },
    feedbackSince: readQueryDate(params.get(FEEDBACK_SINCE_QUERY)),
    feedbackUntil: readQueryDate(params.get(FEEDBACK_UNTIL_QUERY)),
    session: /^[A-Za-z0-9_-]{1,36}$/.test(session) ? session : "",
    search: {
      q: params.get(SEARCH_Q_QUERY) ?? "",
      law: params.get(SEARCH_LAW_QUERY) ?? "",
      article: params.get(SEARCH_ARTICLE_QUERY) ?? "",
      pageIndex: (() => {
        const page = Number.parseInt(params.get(SEARCH_PAGE_QUERY) ?? "", 10);
        return Number.isInteger(page) && page > 0 ? page : 0;
      })(),
    },
  };
}

/**
 * 受影响历史工作面板：每个更新单各自持有状态，点击后才读取影响面；
 * 失败只在本条目内提示并允许重试，不影响其它更新单、检索与问答。
 * 复查提示独立加载、独立报错：具备法规维护权限且更新单待审/已应用、
 * 存在精确受影响审查时可手动生成；提示动作留给工作台收件箱。
 */
function LawUpdateImpactPanel({
  updateId,
  canWrite,
}: {
  updateId: string;
  canWrite: boolean;
}) {
  const panelId = useId();
  const requestSeq = useRef(0);
  const noticeSeq = useRef(0);
  const generateSeq = useRef(0);
  const generatingRef = useRef(false);
  const mountedRef = useRef(true);
  const [expanded, setExpanded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [impact, setImpact] = useState<LawUpdateImpact | null>(null);
  const [reviewOffset, setReviewOffset] = useState(0);
  const [taskOffset, setTaskOffset] = useState(0);
  const [possibleOffset, setPossibleOffset] = useState(0);
  const reviewOffsetRef = useRef(0);
  const taskOffsetRef = useRef(0);
  const possibleOffsetRef = useRef(0);
  // 复查提示：null 表示尚未加载成功（加载中/失败），空数组表示已加载且无提示
  const [notices, setNotices] = useState<LawImpactNotice[] | null>(null);
  const [noticeTotal, setNoticeTotal] = useState(0);
  const [noticeOffset, setNoticeOffset] = useState(0);
  const noticeOffsetRef = useRef(0);
  const [noticesLoading, setNoticesLoading] = useState(false);
  const [noticesError, setNoticesError] = useState("");
  const [generating, setGenerating] = useState(false);
  const [generateError, setGenerateError] = useState("");
  const [generateMessage, setGenerateMessage] = useState("");

  // 卸载或切换更新单后忽略在途响应，避免把旧结果写回当前条目
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      requestSeq.current += 1;
      noticeSeq.current += 1;
      generateSeq.current += 1;
    };
  }, []);

  async function loadImpact(
    targetReviewOffset: number,
    targetTaskOffset: number,
    targetPossibleOffset: number,
  ) {
    const seq = requestSeq.current + 1;
    requestSeq.current = seq;
    setLoading(true);
    setError("");
    setImpact(null);
    try {
      let rOffset = Math.max(0, targetReviewOffset);
      let tOffset = Math.max(0, targetTaskOffset);
      let pOffset = Math.max(0, targetPossibleOffset);
      let data: LawUpdateImpact | null = null;
      // 数据变化导致当前页变空时，自动回退到最后一个有数据的页（最多两次请求）
      for (let attempt = 0; attempt < 2; attempt += 1) {
        const result = await getLawUpdateImpact(updateId, {
          reviewLimit: REVIEW_LIST_LIMIT,
          reviewOffset: rOffset,
          taskLimit: TASK_LIST_LIMIT,
          taskOffset: tOffset,
          possibleLimit: POSSIBLE_REVIEW_LIMIT,
          possibleOffset: pOffset,
          findingLimit: FINDINGS_PER_REVIEW_LIMIT,
        });
        if (requestSeq.current !== seq) return;
        data = result;
        let retry = false;
        if (
          result.reviews.length === 0 &&
          result.summary.affected_review_count > 0 &&
          rOffset > 0
        ) {
          const lastOffset = Math.max(
            0,
            Math.floor(
              (result.summary.affected_review_count - 1) / REVIEW_LIST_LIMIT,
            ) * REVIEW_LIST_LIMIT,
          );
          if (lastOffset !== rOffset) {
            rOffset = lastOffset;
            retry = true;
          }
        }
        if (
          result.tasks.length === 0 &&
          result.summary.affected_task_count > 0 &&
          tOffset > 0
        ) {
          const lastOffset = Math.max(
            0,
            Math.floor(
              (result.summary.affected_task_count - 1) / TASK_LIST_LIMIT,
            ) * TASK_LIST_LIMIT,
          );
          if (lastOffset !== tOffset) {
            tOffset = lastOffset;
            retry = true;
          }
        }
        if (
          result.possible_related.reviews.length === 0 &&
          result.possible_related.review_count > 0 &&
          pOffset > 0
        ) {
          const lastOffset = Math.max(
            0,
            Math.floor(
              (result.possible_related.review_count - 1) / POSSIBLE_REVIEW_LIMIT,
            ) * POSSIBLE_REVIEW_LIMIT,
          );
          if (lastOffset !== pOffset) {
            pOffset = lastOffset;
            retry = true;
          }
        }
        if (!retry) break;
      }
      if (requestSeq.current !== seq || data === null) return;
      const nextReviewOffset =
        data.summary.affected_review_count === 0 ? 0 : rOffset;
      const nextTaskOffset = data.summary.affected_task_count === 0 ? 0 : tOffset;
      const nextPossibleOffset =
        data.possible_related.review_count === 0 ? 0 : pOffset;
      reviewOffsetRef.current = nextReviewOffset;
      setReviewOffset(nextReviewOffset);
      taskOffsetRef.current = nextTaskOffset;
      setTaskOffset(nextTaskOffset);
      possibleOffsetRef.current = nextPossibleOffset;
      setPossibleOffset(nextPossibleOffset);
      setImpact(data);
    } catch (err) {
      if (requestSeq.current === seq) {
        setError(
          err instanceof ApiError ? err.message : "读取受影响历史工作失败，请稍后重试",
        );
      }
    } finally {
      if (requestSeq.current === seq) setLoading(false);
    }
  }

  // 提示列表与影响清单分开请求、分开报错：任一失败都不阻断另一块
  async function loadNotices(targetOffset = 0) {
    const seq = noticeSeq.current + 1;
    noticeSeq.current = seq;
    setNoticesLoading(true);
    setNoticesError("");
    setNotices(null);
    setNoticeTotal(0);
    try {
      let requestOffset = Math.max(0, targetOffset);
      let nextItems: LawImpactNotice[] = [];
      let nextTotal = 0;
      // 提示被撤回/页面变空时自动回退到最后一个有数据的页
      for (let attempt = 0; attempt < 2; attempt += 1) {
        const data = await listLawImpactNotices({
          updateId,
          scope: "all",
          limit: NOTICE_LIST_LIMIT,
          offset: requestOffset,
        });
        if (noticeSeq.current !== seq) return;
        nextItems = Array.isArray(data?.items) ? data.items : [];
        nextTotal = typeof data?.total === "number" ? data.total : nextItems.length;
        if (nextItems.length === 0 && nextTotal > 0 && requestOffset > 0) {
          const lastOffset = Math.max(
            0,
            Math.floor((nextTotal - 1) / NOTICE_LIST_LIMIT) * NOTICE_LIST_LIMIT,
          );
          if (lastOffset !== requestOffset) {
            requestOffset = lastOffset;
            continue;
          }
        }
        break;
      }
      const normalizedOffset = nextTotal === 0 ? 0 : requestOffset;
      noticeOffsetRef.current = normalizedOffset;
      setNoticeOffset(normalizedOffset);
      setNotices(nextItems);
      setNoticeTotal(nextTotal);
    } catch (err) {
      if (noticeSeq.current === seq) {
        setNoticesError(
          err instanceof ApiError ? err.message : "读取复查提示失败，请稍后重试",
        );
      }
    } finally {
      if (noticeSeq.current === seq) setNoticesLoading(false);
    }
  }

  function toggleImpact() {
    if (expanded) {
      setExpanded(false);
      return;
    }
    setExpanded(true);
    void loadImpact(0, 0, 0);
    void loadNotices(0);
  }

  // 影响清单错误态重试：只重载影响清单，不打断已加载的提示；保持当前页
  function refreshImpact() {
    if (loading) return;
    void loadImpact(
      reviewOffsetRef.current,
      taskOffsetRef.current,
      possibleOffsetRef.current,
    );
  }

  // 顶部“刷新”：影响清单与复查提示一起同步，各自独立报错；提示保持当前页
  function refreshAll() {
    if (loading) return;
    void loadImpact(
      reviewOffsetRef.current,
      taskOffsetRef.current,
      possibleOffsetRef.current,
    );
    void loadNotices(noticeOffsetRef.current);
  }

  function refreshNotices() {
    if (noticesLoading) return;
    void loadNotices(noticeOffsetRef.current);
  }

  const updateStatus = impact?.update_status ?? "";
  const updateAllowsGenerate = updateStatus === "pending" || updateStatus === "applied";
  const canGenerate =
    canWrite &&
    impact !== null &&
    updateAllowsGenerate &&
    impact.summary.affected_review_count > 0;

  // 生成复查提示：成功后用返回的全部提示更新本地列表，并使更早发出的列表请求失效
  async function generateNotices() {
    if (generatingRef.current || !canGenerate) return;
    generatingRef.current = true;
    const seq = generateSeq.current + 1;
    generateSeq.current = seq;
    setGenerating(true);
    setGenerateError("");
    setGenerateMessage("");
    try {
      const result = await generateLawImpactNotices(updateId);
      if (!mountedRef.current || generateSeq.current !== seq) return;
      noticeSeq.current += 1;
      // 生成接口返回该更新单全部提示：本地先展示第一页，超出部分用分页继续读取
      noticeOffsetRef.current = 0;
      setNoticeOffset(0);
      setNotices(result.notices.slice(0, NOTICE_LIST_LIMIT));
      setNoticeTotal(result.notices.length);
      setNoticesLoading(false);
      setNoticesError("");
      setGenerateMessage(noticeGenerationFeedback(result));
    } catch (err) {
      if (!mountedRef.current || generateSeq.current !== seq) return;
      setGenerateError(
        err instanceof ApiError ? err.message : "生成复查提示失败，请稍后重试",
      );
    } finally {
      if (generateSeq.current === seq) {
        generatingRef.current = false;
        if (mountedRef.current) setGenerating(false);
      }
    }
  }

  const changedArticles = impact?.summary.changed_articles ?? [];
  const updateStatusLabel =
    UPDATE_STATUS_LABELS[updateStatus] ?? (updateStatus || "未记录");
  // canWrite 但没有可生成项目时给出准确原因；非 canWrite 不显示生成按钮
  let generateHint = "";
  if (canWrite && !canGenerate) {
    if (impact === null) {
      generateHint = error
        ? "影响清单读取失败，暂不能生成复查提示；可先重试读取影响清单。"
        : "待影响清单读取完成后可生成复查提示。";
    } else if (!updateAllowsGenerate) {
      generateHint = `更新单${updateStatusLabel}，不能再生成复查提示；已有提示保留可查看。`;
    } else {
      generateHint = "当前没有精确受影响项目，无需生成复查提示";
    }
  }

  const noticeTotalPages = Math.max(1, Math.ceil(noticeTotal / NOTICE_LIST_LIMIT));
  const noticePage = Math.min(
    noticeTotalPages,
    Math.floor(noticeOffset / NOTICE_LIST_LIMIT) + 1,
  );
  const noticeHasPrev = noticeOffset > 0;
  const noticeHasNext =
    notices !== null && noticeOffset + notices.length < noticeTotal;

  const reviewTotalCount = impact?.summary.affected_review_count ?? 0;
  const reviewTotalPages = Math.max(
    1,
    Math.ceil(reviewTotalCount / REVIEW_LIST_LIMIT),
  );
  const reviewPage = Math.min(
    reviewTotalPages,
    Math.floor(reviewOffset / REVIEW_LIST_LIMIT) + 1,
  );
  const reviewHasPrev = reviewOffset > 0;
  const reviewHasNext =
    impact !== null && reviewOffset + impact.reviews.length < reviewTotalCount;
  const taskTotalCount = impact?.summary.affected_task_count ?? 0;
  const taskTotalPages = Math.max(1, Math.ceil(taskTotalCount / TASK_LIST_LIMIT));
  const taskPage = Math.min(
    taskTotalPages,
    Math.floor(taskOffset / TASK_LIST_LIMIT) + 1,
  );
  const taskHasPrev = taskOffset > 0;
  const taskHasNext =
    impact !== null && taskOffset + impact.tasks.length < taskTotalCount;

  const possibleReviewCount = impact?.possible_related?.review_count ?? 0;
  const possibleTotalPages = Math.max(
    1,
    Math.ceil(possibleReviewCount / POSSIBLE_REVIEW_LIMIT),
  );
  const possiblePage = Math.min(
    possibleTotalPages,
    Math.floor(possibleOffset / POSSIBLE_REVIEW_LIMIT) + 1,
  );
  const possibleHasPrev = possibleOffset > 0;
  const possibleHasNext =
    impact !== null &&
    possibleOffset + impact.possible_related.reviews.length < possibleReviewCount;

  return (
    <div className="mt-2 min-w-0">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <button
          type="button"
          onClick={toggleImpact}
          disabled={loading}
          aria-expanded={expanded}
          aria-controls={panelId}
          aria-busy={loading}
          className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
        >
          {loading ? "检查中…" : expanded ? "收起受影响历史工作" : "受影响历史工作"}
        </button>
        <span className="text-xs text-ink-muted">
          影响清单只读 · 生成后形成租户内复查提示
        </span>
      </div>
      {expanded ? (
        <div
          id={panelId}
          role="region"
          aria-label="受影响历史工作与复查提示"
          aria-busy={loading}
          className="mt-2 min-w-0 border border-line rounded-control bg-paper px-3 py-2.5 text-xs text-ink"
        >
          {loading ? (
            <p role="status" className="leading-5 text-ink-muted">
              正在读取受影响历史工作…
            </p>
          ) : null}
          {error ? (
            <div
              role="alert"
              className="flex flex-wrap items-center gap-x-3 gap-y-1 border-l-2 border-danger pl-2 text-danger"
            >
              <span className="wrap-anywhere leading-5">读取受影响历史工作失败：{error}</span>
              <button
                type="button"
                onClick={refreshImpact}
                disabled={loading}
                className="shrink-0 border border-line rounded-control bg-surface px-2.5 py-1 text-xs text-ink hover:border-ink disabled:opacity-40"
              >
                重试
              </button>
            </div>
          ) : null}
          {impact ? (
            <div className="flex min-w-0 flex-col gap-2.5">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
                <p className="min-w-0 wrap-anywhere leading-5 text-ink-muted">
                  <span className="font-mono text-ink">
                    {impact.law_code || "未记录法规代号"}
                  </span>
                  {impact.law_name ? ` ${impact.law_name}` : ""}
                  {" · 更新单状态："}
                  {UPDATE_STATUS_LABELS[impact.update_status] ??
                    (impact.update_status || "未记录")}
                </p>
                <button
                  type="button"
                  onClick={refreshAll}
                  disabled={loading}
                  className="shrink-0 text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                >
                  刷新
                </button>
              </div>

              <div className="min-w-0 border border-line rounded-control bg-surface px-3 py-2">
                <p className="font-mono text-ink">影响摘要</p>
                <div className="mt-1 flex flex-wrap gap-x-5 gap-y-1 leading-5">
                  <span>
                    受影响审查：
                    <span className="font-mono text-ink">
                      {impact.summary.affected_review_count}
                    </span>
                  </span>
                  <span>
                    受影响结论：
                    <span className="font-mono text-ink">
                      {impact.summary.affected_finding_count}
                    </span>
                  </span>
                  <span>
                    整改任务：
                    <span className="font-mono text-ink">
                      {impact.summary.affected_task_count}
                    </span>
                    （未关闭{" "}
                    <span className="font-mono text-ink">
                      {impact.summary.active_task_count}
                    </span>
                    ）
                  </span>
                </div>
                <p className="mt-1 wrap-anywhere leading-5 text-ink-muted">
                  变更条文（{changedArticles.length}）：
                  {changedArticles.length > 0 ? changedArticles.join("、") : "未记录"}
                </p>
                <p className="mt-1 leading-5 text-ink-muted">
                  仅按已保存的引用快照精确匹配受影响历史审查与整改任务；旧记录若仅有法规/条号或规则映射线索，列在下方“可能相关”折叠区，不进入精确统计，也不会生成复查提示。本摘要按历史审查引用快照统计，与更新单“影响规则”的规则库口径不同，数量不一一对应。影响清单只读，不会修改审查或整改数据；复查提示需手动生成，仅记录提示状态。
                </p>
              </div>

              <section aria-label="受影响审查" className="min-w-0">
                <p className="text-ink-muted">
                  受影响审查（{impact.summary.affected_review_count}）
                </p>
                {impact.reviews.length === 0 ? (
                  <p className="mt-1 border-l-2 border-line pl-2 leading-5 text-ink-muted">
                    未发现已保存引用快照的受影响审查或整改。
                  </p>
                ) : (
                  <ul className="mt-1 flex flex-col gap-2">
                    {impact.reviews.map((review) => (
                      <li
                        key={review.review_id}
                        className="min-w-0 border-l-2 border-line pl-2"
                      >
                        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 leading-5">
                          <Link
                            href={`/reviews/${encodeURIComponent(review.review_id)}`}
                            className="wrap-anywhere text-ink underline underline-offset-4 hover:text-accent"
                          >
                            {review.document_filename ||
                              `审查 ${review.review_id.slice(0, 8)}`}
                          </Link>
                          <span className="text-ink-muted">
                            {REVIEW_STATUS_LABELS[review.review_status] ??
                              (review.review_status || "未记录状态")}
                          </span>
                          <span className="font-mono text-ink-muted">
                            {formatTime(review.created_at)}
                          </span>
                        </div>
                        {review.matched_findings.length === 0 ? (
                          <p className="mt-1 leading-5 text-ink-muted">
                            未记录命中的审查结论。
                          </p>
                        ) : (
                          <ul className="mt-1 flex flex-col gap-1.5">
                            {review.matched_findings.map((finding) => {
                              const snapshotNote = snapshotStatusNote(finding.snapshot_status);
                              const citedArticle =
                                [finding.law, finding.article].filter(Boolean).join(" ") ||
                                "未记录";
                              return (
                                <li
                                  key={finding.finding_id}
                                  className="min-w-0 border-l border-line pl-2"
                                >
                                  <p className="wrap-anywhere leading-5 text-ink">
                                    <span className="font-mono">
                                      {finding.rule_id || "未记录规则编号"}
                                    </span>
                                    {finding.rule_name ? ` ${finding.rule_name}` : ""}
                                  </p>
                                  <p className="wrap-anywhere leading-5 text-ink-muted">
                                    {"严重度："}
                                    <span
                                      className={
                                        SEVERITY_COLORS[finding.severity] ?? "text-ink-muted"
                                      }
                                    >
                                      {SEVERITY_LABELS[finding.severity] ??
                                        (finding.severity || "未标注")}
                                    </span>
                                    {" · 结论引用："}
                                    {citedArticle}
                                    {" · 快照条文："}
                                    <span className="font-mono">
                                      {finding.snapshot_article_no || "—"}
                                    </span>
                                    {" · 复核状态："}
                                    <span
                                      className={
                                        FINDING_DECISION_COLORS[finding.decision_status] ??
                                        "text-ink-muted"
                                      }
                                    >
                                      {FINDING_DECISION_LABELS[finding.decision_status] ??
                                        (finding.decision_status || "未标注")}
                                    </span>
                                  </p>
                                  {finding.decision_note ? (
                                    <p className="wrap-anywhere leading-5 text-ink-muted">
                                      复核备注：{finding.decision_note}
                                    </p>
                                  ) : null}
                                  {snapshotNote ? (
                                    <p className="wrap-anywhere leading-5 text-warn">
                                      快照说明：{snapshotNote}
                                    </p>
                                  ) : null}
                                </li>
                              );
                            })}
                          </ul>
                        )}
                        {review.matched_finding_count > review.matched_findings.length ? (
                          <p className="mt-1 wrap-anywhere leading-5 text-warn">
                            共 {review.matched_finding_count} 条命中结论，仅显示前{" "}
                            {review.matched_findings.length} 条（按严重度、规则编号排序）；其余请打开原审查查看。
                          </p>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                )}
                {impact.reviews.length > 0 && reviewTotalCount > REVIEW_LIST_LIMIT ? (
                  <nav
                    aria-label="受影响审查分页"
                    aria-busy={loading}
                    className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs leading-5"
                  >
                    <button
                      type="button"
                      onClick={() =>
                        void loadImpact(
                          Math.max(0, reviewOffset - REVIEW_LIST_LIMIT),
                          taskOffsetRef.current,
                          possibleOffsetRef.current,
                        )
                      }
                      disabled={loading || !reviewHasPrev}
                      className="shrink-0 border border-line rounded-control bg-surface px-2.5 py-1 text-ink hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      上一页
                    </button>
                    <span className="font-mono text-ink-muted">
                      第 {reviewPage} / {reviewTotalPages} 页 · 共 {reviewTotalCount} 个审查
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        void loadImpact(
                          reviewOffset + REVIEW_LIST_LIMIT,
                          taskOffsetRef.current,
                          possibleOffsetRef.current,
                        )
                      }
                      disabled={loading || !reviewHasNext}
                      className="shrink-0 border border-line rounded-control bg-surface px-2.5 py-1 text-ink hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      下一页
                    </button>
                  </nav>
                ) : null}
              </section>

              <section aria-label="受影响整改任务" className="min-w-0">
                <p className="text-ink-muted">
                  受影响整改任务（{impact.summary.affected_task_count}）
                </p>
                {impact.tasks.length === 0 ? (
                  <p className="mt-1 border-l-2 border-line pl-2 leading-5 text-ink-muted">
                    未发现受这些条文变更影响的整改任务。
                  </p>
                ) : (
                  <ul className="mt-1 flex flex-col gap-1.5">
                    {impact.tasks.map((task) => (
                      <li
                        key={task.task_id}
                        className="min-w-0 border-l-2 border-line pl-2"
                      >
                        <p className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 leading-5">
                          <Link
                            href={`/remediation?task=${encodeURIComponent(task.task_id)}`}
                            className="wrap-anywhere text-ink underline underline-offset-4 hover:text-accent"
                          >
                            {task.title || "未命名整改任务"}
                          </Link>
                          <span
                            className={TASK_STATUS_COLORS[task.status] ?? "text-ink-muted"}
                          >
                            {TASK_STATUS_LABELS[task.status] ??
                              (task.status || "未记录状态")}
                          </span>
                        </p>
                        <p className="wrap-anywhere leading-5 text-ink-muted">
                          责任人：{task.owner_email || "未指派"}
                          {" · 到期日："}
                          <span className="font-mono">{formatTime(task.due_at)}</span>
                          {" · 规则："}
                          <span className="font-mono">
                            {task.rule_id || "未记录规则编号"}
                          </span>
                          {task.rule_name ? ` ${task.rule_name}` : ""}
                        </p>
                      </li>
                    ))}
                  </ul>
                )}
                {impact.tasks.length > 0 && taskTotalCount > TASK_LIST_LIMIT ? (
                  <nav
                    aria-label="受影响整改任务分页"
                    aria-busy={loading}
                    className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs leading-5"
                  >
                    <button
                      type="button"
                      onClick={() =>
                        void loadImpact(
                          reviewOffsetRef.current,
                          Math.max(0, taskOffset - TASK_LIST_LIMIT),
                          possibleOffsetRef.current,
                        )
                      }
                      disabled={loading || !taskHasPrev}
                      className="shrink-0 border border-line rounded-control bg-surface px-2.5 py-1 text-ink hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      上一页
                    </button>
                    <span className="font-mono text-ink-muted">
                      第 {taskPage} / {taskTotalPages} 页 · 共 {taskTotalCount} 个任务
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        void loadImpact(
                          reviewOffsetRef.current,
                          taskOffset + TASK_LIST_LIMIT,
                          possibleOffsetRef.current,
                        )
                      }
                      disabled={loading || !taskHasNext}
                      className="shrink-0 border border-line rounded-control bg-surface px-2.5 py-1 text-ink hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      下一页
                    </button>
                  </nav>
                ) : null}
                <p className="mt-1 leading-5 text-ink-muted">
                  点击任务标题可在{" "}
                  <Link
                    href="/remediation"
                    className="text-ink underline underline-offset-4 hover:text-accent"
                  >
                    整改闭环
                  </Link>{" "}
                  打开对应任务；本面板只读，不修改任务。
                </p>
              </section>

              {impact.possible_related ? (
                <details className="min-w-0 border border-line rounded-control bg-surface px-3 py-2">
                  <summary className="cursor-pointer select-none leading-5 text-ink">
                    可能相关（仅线索，未核实）
                    <span className="ml-1 font-mono text-ink-muted">
                      {impact.possible_related.finding_count} 条结论 /{" "}
                      {impact.possible_related.review_count} 个审查
                    </span>
                  </summary>
                  <p className="mt-1 wrap-anywhere leading-5 text-ink-muted">
                    {impact.possible_related.note}
                  </p>
                  {impact.possible_related.reviews.length === 0 ? (
                    <p className="mt-1 border-l-2 border-line pl-2 leading-5 text-ink-muted">
                      未发现无有效引用快照、但有法规/条号或规则映射线索的旧结论。
                    </p>
                  ) : (
                    <ul className="mt-2 flex flex-col gap-2">
                      {impact.possible_related.reviews.map((review) => (
                        <li
                          key={review.review_id}
                          className="min-w-0 border-l-2 border-line pl-2"
                        >
                          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 leading-5">
                            <Link
                              href={`/reviews/${encodeURIComponent(review.review_id)}`}
                              className="wrap-anywhere text-ink underline underline-offset-4 hover:text-accent"
                            >
                              {review.document_filename ||
                                `审查 ${review.review_id.slice(0, 8)}`}
                            </Link>
                            <span className="text-ink-muted">
                              {REVIEW_STATUS_LABELS[review.review_status] ??
                                (review.review_status || "未记录状态")}
                            </span>
                            <span className="font-mono text-ink-muted">
                              {formatTime(review.created_at)}
                            </span>
                          </div>
                          <ul className="mt-1 flex flex-col gap-1.5">
                            {review.candidates.map((candidate) => (
                              <li
                                key={candidate.finding_id}
                                className="min-w-0 border-l border-line pl-2"
                              >
                                <p className="wrap-anywhere leading-5 text-ink">
                                  <span className="font-mono">
                                    {candidate.rule_id || "未记录规则编号"}
                                  </span>
                                  {candidate.rule_name ? ` ${candidate.rule_name}` : ""}
                                </p>
                                <p className="wrap-anywhere leading-5 text-ink-muted">
                                  {"严重度："}
                                  <span
                                    className={
                                      SEVERITY_COLORS[candidate.severity] ?? "text-ink-muted"
                                    }
                                  >
                                    {SEVERITY_LABELS[candidate.severity] ??
                                      (candidate.severity || "未标注")}
                                  </span>
                                  {" · 记录法规："}
                                  {[candidate.law, candidate.article].filter(Boolean).join(" ") ||
                                    "未记录"}
                                  {" · 线索："}
                                  {POSSIBLE_REASON_LABELS[candidate.match_reason] ??
                                    (candidate.match_reason || "未标注")}
                                  {" · 复核状态："}
                                  <span
                                    className={
                                      FINDING_DECISION_COLORS[candidate.decision_status] ??
                                      "text-ink-muted"
                                    }
                                  >
                                    {FINDING_DECISION_LABELS[candidate.decision_status] ??
                                      (candidate.decision_status || "未标注")}
                                  </span>
                                </p>
                                <p className="wrap-anywhere leading-5 text-ink-muted">
                                  {candidate.match_detail}
                                </p>
                                {candidate.decision_note ? (
                                  <p className="wrap-anywhere leading-5 text-ink-muted">
                                    复核备注：{candidate.decision_note}
                                  </p>
                                ) : null}
                              </li>
                            ))}
                          </ul>
                        </li>
                      ))}
                    </ul>
                  )}
                  {impact.possible_related.reviews.length > 0 &&
                  possibleReviewCount > POSSIBLE_REVIEW_LIMIT ? (
                    <nav
                      aria-label="可能相关分页"
                      aria-busy={loading}
                      className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line pt-2 text-xs leading-5"
                    >
                      <button
                        type="button"
                        onClick={() =>
                          void loadImpact(
                            reviewOffsetRef.current,
                            taskOffsetRef.current,
                            Math.max(0, possibleOffset - POSSIBLE_REVIEW_LIMIT),
                          )
                        }
                        disabled={loading || !possibleHasPrev}
                        className="shrink-0 border border-line rounded-control bg-surface px-2.5 py-1 text-ink hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        上一页
                      </button>
                      <span className="font-mono text-ink-muted">
                        第 {possiblePage} / {possibleTotalPages} 页 · 共 {possibleReviewCount}{" "}
                        个审查（{impact.possible_related.finding_count} 条结论）
                      </span>
                      <button
                        type="button"
                        onClick={() =>
                          void loadImpact(
                            reviewOffsetRef.current,
                            taskOffsetRef.current,
                            possibleOffset + POSSIBLE_REVIEW_LIMIT,
                          )
                        }
                        disabled={loading || !possibleHasNext}
                        className="shrink-0 border border-line rounded-control bg-surface px-2.5 py-1 text-ink hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        下一页
                      </button>
                    </nav>
                  ) : null}
                </details>
              ) : null}

              {impact.notes.length > 0 ? (
                <section aria-label="说明与边界" className="min-w-0">
                  <p className="text-ink-muted">说明与边界</p>
                  <ul className="mt-1 list-disc space-y-0.5 pl-4 leading-5 text-ink-muted">
                    {impact.notes.map((note, index) => (
                      <li key={index} className="wrap-anywhere">
                        {note}
                      </li>
                    ))}
                  </ul>
                </section>
              ) : null}
            </div>
          ) : null}

          <section
            aria-label="复查提示"
            aria-busy={noticesLoading || generating}
            className="mt-2.5 min-w-0 border-t border-line pt-2.5"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
              <p className="text-ink-muted">
                复查提示
                {notices !== null
                  ? `（本页 ${notices.length} 条${
                      noticeTotal > notices.length ? ` · 共 ${noticeTotal} 条` : ""
                    }）`
                  : ""}
              </p>
              {notices !== null && noticeTotal > NOTICE_LIST_LIMIT ? (
                <span className="font-mono text-ink-muted">
                  第 {noticePage} / {noticeTotalPages} 页
                </span>
              ) : null}
            </div>

            {canWrite ? (
              canGenerate ? (
                <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
                  <button
                    type="button"
                    onClick={() => void generateNotices()}
                    disabled={generating}
                    aria-busy={generating}
                    className="shrink-0 border border-line rounded-control bg-surface px-2.5 py-1 text-xs text-ink hover:border-ink disabled:opacity-40"
                  >
                    {generating ? "生成中…" : "生成复查提示"}
                  </button>
                  <span className="wrap-anywhere text-ink-muted">
                    按精确受影响审查生成或刷新提示；重复生成不会重复创建，已处理的提示不会重开。
                  </span>
                </div>
              ) : generateHint ? (
                <p className="mt-1 leading-5 text-ink-muted">{generateHint}</p>
              ) : null
            ) : (
              <p className="mt-1 leading-5 text-ink-muted">
                当前账号无生成权限，仅可查看已有复查提示；生成复查提示需具备法规维护权限。
              </p>
            )}

            {generateMessage ? (
              <p
                role="status"
                aria-live="polite"
                className="mt-1.5 wrap-anywhere border-l-2 border-ok pl-2 leading-5 text-ok"
              >
                {generateMessage}
              </p>
            ) : null}
            {generateError ? (
              <div
                role="alert"
                className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 border-l-2 border-danger pl-2 text-danger"
              >
                <span className="wrap-anywhere leading-5">
                  生成复查提示失败：{generateError}
                </span>
                <button
                  type="button"
                  onClick={() => void generateNotices()}
                  disabled={generating || !canGenerate}
                  className="shrink-0 border border-line rounded-control bg-surface px-2.5 py-1 text-xs text-ink hover:border-ink disabled:opacity-40"
                >
                  重试
                </button>
              </div>
            ) : null}

            {noticesLoading ? (
              <p role="status" className="mt-1.5 leading-5 text-ink-muted">
                正在读取复查提示…
              </p>
            ) : null}
            {noticesError ? (
              <div
                role="alert"
                className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 border-l-2 border-danger pl-2 text-danger"
              >
                <span className="wrap-anywhere leading-5">
                  读取复查提示失败：{noticesError}
                </span>
                <button
                  type="button"
                  onClick={refreshNotices}
                  disabled={noticesLoading}
                  className="shrink-0 border border-line rounded-control bg-surface px-2.5 py-1 text-xs text-ink hover:border-ink disabled:opacity-40"
                >
                  重试
                </button>
              </div>
            ) : null}

            {notices !== null ? (
              notices.length === 0 ? (
                <p className="mt-1.5 border-l-2 border-line pl-2 leading-5 text-ink-muted">
                  {canWrite
                    ? "该更新单尚未生成复查提示。"
                    : "该更新单暂无复查提示。"}
                </p>
              ) : (
                <ul className="mt-1.5 flex flex-col gap-2">
                  {notices.map((notice) => {
                    const ruleText =
                      notice.rule_summaries.length > 0
                        ? notice.rule_summaries
                            .map((rule) => {
                              const name =
                                rule.rule_name || rule.rule_id || "未记录规则";
                              return rule.article ? `${name}（${rule.article}）` : name;
                            })
                            .join("；")
                        : "未记录命中规则";
                    const acted = Boolean(notice.acted_by || notice.acted_at);
                    return (
                      <li
                        key={notice.id}
                        className="min-w-0 border-l-2 border-line pl-2"
                      >
                        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 leading-5">
                          <span
                            className={`shrink-0 ${
                              NOTICE_STATUS_COLORS[notice.status] ?? "text-ink-muted"
                            }`}
                          >
                            {NOTICE_STATUS_LABELS[notice.status] ??
                              (notice.status || "未记录状态")}
                          </span>
                          <span className="min-w-0 wrap-anywhere text-ink">
                            <span className="font-mono">
                              {notice.law_code || "未记录法规代号"}
                            </span>
                            {notice.law_name ? ` ${notice.law_name}` : ""}
                          </span>
                          <span className="font-mono text-ink-muted">
                            {notice.previous_version || "未入库"} →{" "}
                            {notice.corpus_version || "未记录版本"}
                          </span>
                        </div>
                        <p className="mt-0.5 wrap-anywhere leading-5">
                          <span className="text-ink-muted">审查：</span>
                          {notice.review_id ? (
                            <Link
                              href={`/reviews/${encodeURIComponent(notice.review_id)}`}
                              className="text-ink underline underline-offset-4 hover:text-accent"
                            >
                              {notice.document_filename ||
                                `审查 ${notice.review_id.slice(0, 8)}`}
                            </Link>
                          ) : (
                            <span className="text-ink">
                              {notice.document_filename || "未记录审查"}
                            </span>
                          )}
                        </p>
                        <p className="mt-0.5 wrap-anywhere leading-5 text-ink-muted">
                          规则：{ruleText}
                        </p>
                        {notice.task_ids.length > 0 ? (
                          <p className="mt-0.5 wrap-anywhere leading-5 text-ink-muted">
                            关联整改任务：
                            {notice.task_ids.map((taskId, index) => (
                              <span key={taskId}>
                                {index > 0 ? "、" : ""}
                                <Link
                                  href={`/remediation?task=${encodeURIComponent(taskId)}`}
                                  className="font-mono text-ink underline underline-offset-4 hover:text-accent"
                                >
                                  任务 {taskId.slice(0, 8)}
                                </Link>
                              </span>
                            ))}
                          </p>
                        ) : null}
                        <p className="mt-0.5 wrap-anywhere leading-5 text-ink-muted">
                          负责人：
                          {notice.assignee_emails.length > 0
                            ? notice.assignee_emails.join("、")
                            : "未指定负责人"}
                        </p>
                        <p className="mt-0.5 wrap-anywhere leading-5 text-ink-muted">
                          {acted ? (
                            <>
                              处理人：{notice.acted_by || "未记录"}
                              {" · 处理时间："}
                              <span className="font-mono">
                                {formatTime(notice.acted_at)}
                              </span>
                            </>
                          ) : (
                            "处理：尚未处理"
                          )}
                        </p>
                        {notice.remind_at ? (
                          <p className="mt-0.5 wrap-anywhere leading-5 text-ink-muted">
                            稍后提醒时间：
                            <span className="font-mono">
                              {formatTime(notice.remind_at)}
                            </span>
                          </p>
                        ) : null}
                        {notice.note && notice.note.trim() ? (
                          <p className="mt-0.5 whitespace-pre-wrap wrap-anywhere leading-5 text-ink-muted">
                            备注：{notice.note}
                          </p>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              )
            ) : null}

            {notices !== null && notices.length > 0 && noticeTotal > NOTICE_LIST_LIMIT ? (
              <nav
                aria-label="复查提示分页"
                aria-busy={noticesLoading}
                className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs leading-5"
              >
                <button
                  type="button"
                  onClick={() =>
                    void loadNotices(Math.max(0, noticeOffset - NOTICE_LIST_LIMIT))
                  }
                  disabled={noticesLoading || !noticeHasPrev}
                  className="shrink-0 border border-line rounded-control bg-surface px-2.5 py-1 text-ink hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
                >
                  上一页
                </button>
                <span className="font-mono text-ink-muted">
                  第 {noticePage} / {noticeTotalPages} 页 · 共 {noticeTotal} 条
                </span>
                <button
                  type="button"
                  onClick={() => void loadNotices(noticeOffset + NOTICE_LIST_LIMIT)}
                  disabled={noticesLoading || !noticeHasNext}
                  className="shrink-0 border border-line rounded-control bg-surface px-2.5 py-1 text-ink hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
                >
                  下一页
                </button>
              </nav>
            ) : null}

            <p className="mt-1.5 leading-5 text-ink-muted">
              复查提示的“安排复查 / 无需处理 / 稍后提醒”请在{" "}
              <Link
                href="/new"
                className="text-ink underline underline-offset-4 hover:text-accent"
              >
                工作台
              </Link>{" "}
              的“法规变更复查提示”中处理；本页不提供动作按钮，也不会修改审查、结论或整改任务。
            </p>
          </section>
        </div>
      ) : null}
    </div>
  );
}

export default function LawPage() {
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [laws, setLaws] = useState<LawCatalogItem[]>([]);

  // 问答区
  const [question, setQuestion] = useState("");
  const [askLawCode, setAskLawCode] = useState("PIPL");
  const [topK, setTopK] = useState(5);
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<LawAskResult | null>(null);
  // 多轮问答：首轮由后端生成会话编号，后续追问携带该编号；空串表示未开始会话
  // 地址栏会话号只能在挂载后读取：若在首次渲染（含 SSR 水合）读取，
  // 服务端拿不到 window，带 qaSession 的直达链接会出现水合不一致。
  const [initialAskSession, setInitialAskSession] = useState("");
  const [askSessionId, setAskSessionId] = useState(initialAskSession);
  const [askTurns, setAskTurns] = useState<
    { question: string; result: LawAskResult }[]
  >([]);
  const [resumingSessionId, setResumingSessionId] = useState("");
  const [askError, setAskError] = useState("");
  // 最近会话：最多展示 10 个，作为刷新后恢复对话的入口
  const [askSessions, setAskSessions] = useState<LawQaSessionSummary[]>([]);
  const [askSessionTotal, setAskSessionTotal] = useState(0);
  const [askSessionPage, setAskSessionPage] = useState(0);
  const [askSessionsError, setAskSessionsError] = useState("");
  const [qaRecords, setQaRecords] = useState<LawQaRecord[]>([]);
  const [qaRecordTotal, setQaRecordTotal] = useState(0);
  // 页码与页大小直接从地址栏初始化，避免首查用默认值再回写把参数冲掉
  const [qaUrlState] = useState(readQaListState);
  const [qaRecordPage, setQaRecordPage] = useState(qaUrlState.page);
  const [qaPageSize, setQaPageSize] = useState(qaUrlState.size);
  // 页码跳转输入草稿：跳转后清空，占位符显示当前页
  const [qaPageDraft, setQaPageDraft] = useState("");
  const [qaFeedbackStats, setQaFeedbackStats] = useState<LawQaFeedbackStats | null>(null);
  // 反馈统计时间范围（YYYY-MM-DD，按提问时间过滤；留空为全部历史），随地址栏恢复
  const [feedbackSince, setFeedbackSince] = useState(qaUrlState.feedbackSince);
  const [feedbackUntil, setFeedbackUntil] = useState(qaUrlState.feedbackUntil);
  const [qaHistoryError, setQaHistoryError] = useState("");
  // 已应用的筛选与草稿都从地址栏恢复：恢复后草稿与生效条件一致，避免显示与结果不符
  const [qaDraft, setQaDraft] = useState<QaFilters>(() => ({ ...qaUrlState.filters }));
  const [qaFilters, setQaFilters] = useState<QaFilters>(qaUrlState.filters);
  const [deletingQaId, setDeletingQaId] = useState("");
  const [deletingSessionId, setDeletingSessionId] = useState("");

  // 检索区：已应用筛选与草稿都从地址栏恢复，页码越界由加载后钳制
  const [draft, setDraft] = useState<Filters>(() => ({
    q: qaUrlState.search.q,
    law: qaUrlState.search.law,
    article: qaUrlState.search.article,
  }));
  const [filters, setFilters] = useState<Filters>(() => ({
    q: qaUrlState.search.q,
    law: qaUrlState.search.law,
    article: qaUrlState.search.article,
  }));
  const [pageIndex, setPageIndex] = useState(qaUrlState.search.pageIndex);
  // 条文检索页码跳转输入草稿：跳转后清空，占位符显示当前页
  const [searchJumpDraft, setSearchJumpDraft] = useState("");
  const [items, setItems] = useState<LawArticle[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [searchError, setSearchError] = useState("");
  const [selected, setSelected] = useState<LawArticle | null>(null);

  // 语料更新区（仅 law:write）
  const [canWrite, setCanWrite] = useState(false);
  const [updates, setUpdates] = useState<LawCorpusUpdate[]>([]);
  const [updateYaml, setUpdateYaml] = useState("");
  const [updateNote, setUpdateNote] = useState("");
  const [updateApprovers, setUpdateApprovers] = useState("");
  const [updateThreshold, setUpdateThreshold] = useState("");
  const [approvalGroups, setApprovalGroups] = useState<ApprovalGroup[]>([]);
  const [userEmail, setUserEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [updateBusy, setUpdateBusy] = useState("");
  const [updateError, setUpdateError] = useState("");
  const [updateMessage, setUpdateMessage] = useState("");
  const [qaChecks, setQaChecks] = useState<Record<string, LawQaReferenceCheck>>({});
  const [qaCheckBusy, setQaCheckBusy] = useState("");

  // 来源监听区（仅 law:write）
  const [sources, setSources] = useState<LawSource[]>([]);
  const [sourceForm, setSourceForm] = useState(EMPTY_SOURCE_FORM);
  const [sourceBusy, setSourceBusy] = useState("");
  const [sourceError, setSourceError] = useState("");
  const [sourceMessage, setSourceMessage] = useState("");
  // 变化历史：按来源懒加载与筛选（全部 / 待确认 / 已确认），再次点击收起
  const [sourceChanges, setSourceChanges] = useState<Record<string, LawSourceChange[]>>({});
  const [changeFilters, setChangeFilters] = useState<Record<string, ChangeFilter>>({});
  const [changePending, setChangePending] = useState<Record<string, number>>({});
  // 批量确认：勾选的记录 ID；时间筛选：起止日期（YYYY-MM-DD），均按来源分别保存
  const [changeSelected, setChangeSelected] = useState<Record<string, string[]>>({});
  const [changeSince, setChangeSince] = useState<Record<string, string>>({});
  const [changeUntil, setChangeUntil] = useState<Record<string, string>>({});
  // 逐字差异展开状态：按变化记录 ID 单独记忆
  const [changeDiffOpen, setChangeDiffOpen] = useState<Record<string, boolean>>({});
  // 变化历史分页：当前页码与筛选后的总条数按来源分别保存
  const [changePages, setChangePages] = useState<Record<string, number>>({});
  const [changeTotals, setChangeTotals] = useState<Record<string, number>>({});
  // 变化历史页码跳转输入草稿：按来源分别保存，跳转后清空
  const [changeJumps, setChangeJumps] = useState<Record<string, string>>({});

  /** 把会话读取结果回填到问答区；没有有效轮次时清空当前答案。 */
  const applyAskSession = useCallback((data: LawQaSession) => {
    const turns = data.items
      .filter((item) => Boolean(item.result?.status))
      .map((item) => {
        const result = item.result;
        // 旧会话的 result.record_id 可能为空（保存后才赋值）；用记录 id 防御性回填，
        // 其它字段原样保留，确保恢复历史会话后仍能读取问答引用快照。
        const recordId =
          typeof result.record_id === "string" ? result.record_id.trim() : "";
        return {
          question: item.question,
          result: recordId ? result : { ...result, record_id: item.id },
        };
      });
    setAskSessionId(data.session_id);
    setAskTurns(turns);
    setAnswer(turns.length > 0 ? turns[turns.length - 1].result : null);
    if (data.items[0]?.law_code) setAskLawCode(data.items[0].law_code);
  }, []);

  // 地址栏带会话编号时，挂载后恢复整段会话；编号失效则清空并提示
  useEffect(() => {
    if (!initialAskSession) {
      const session = readQaListState().session;
      if (session) {
        setInitialAskSession(session);
        setAskSessionId(session);
      }
      return;
    }
    let active = true;
    setResumingSessionId(initialAskSession);
    void getLawQaSession(initialAskSession)
      .then((data) => {
        if (active) applyAskSession(data);
      })
      .catch(() => {
        if (!active) return;
        setAskSessionId("");
        setAskError("会话不存在或已过期，已转为新会话");
      })
      .finally(() => {
        if (active) setResumingSessionId("");
      });
    return () => {
      active = false;
    };
  }, [initialAskSession, applyAskSession]);

  /** 加载最近会话（分页）：用于刷新后或从列表恢复整段对话，返回加载结果供调用方处理越界。 */
  const loadAskSessions = useCallback(async (pageIndex = 0) => {
    try {
      const page = await listLawQaSessions({
        limit: SESSION_PAGE_SIZE,
        offset: pageIndex * SESSION_PAGE_SIZE,
      });
      setAskSessions(page.items);
      setAskSessionTotal(page.total);
      setAskSessionPage(pageIndex);
      setAskSessionsError("");
      return page;
    } catch (err) {
      setAskSessions([]);
      setAskSessionTotal(0);
      setAskSessionsError(
        err instanceof ApiError ? err.message : "加载会话列表失败",
      );
      return null;
    }
  }, []);

  useEffect(() => {
    if (allowed) void loadAskSessions();
  }, [allowed, loadAskSessions]);

  useEffect(() => {
    const user = getUser();
    setUserEmail(user?.email ?? "");
    setAllowed(
      Boolean(
        user && (user.is_superuser || user.roles.some((role) => LAW_ROLES.includes(role))),
      ),
    );
    setCanWrite(
      Boolean(
        user && (user.is_superuser || user.roles.some((role) => LAW_WRITE_ROLES.includes(role))),
      ),
    );
  }, []);

  useEffect(() => {
    if (!allowed) return;
    void listLaws()
      .then((data) => {
        setLaws(data);
        if (data.length > 0 && !data.some((item) => item.law_code === askLawCode)) {
          setAskLawCode(data[0].law_code);
        }
      })
      .catch(() => setLaws([]));
    // 法规清单只在进入页面时拉一次
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [allowed]);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const page = await listLawArticles({
        q: filters.q.trim() || undefined,
        law: filters.law || undefined,
        article: filters.article.trim() || undefined,
        limit: PAGE_SIZE,
        offset: pageIndex * PAGE_SIZE,
      });
      setItems(page.items);
      setTotal(page.total);
      setSearchError("");
      // 恢复的页码可能超出筛选结果：钳到最后一页并重查
      const lastPage = Math.max(0, Math.ceil(page.total / PAGE_SIZE) - 1);
      if (pageIndex > lastPage) setPageIndex(lastPage);
    } catch (err) {
      setSearchError(err instanceof ApiError ? err.message : "加载法规条文失败");
    } finally {
      setLoading(false);
    }
  }, [filters, pageIndex]);

  useEffect(() => {
    if (allowed) void refresh();
  }, [allowed, refresh]);

  const loadQaRecords = useCallback(async () => {
    setQaHistoryError("");
    try {
      const window = dateWindow(qaFilters.since, qaFilters.until);
      const [page, stats] = await Promise.all([
        listLawQaRecords({
          limit: qaPageSize,
          offset: qaRecordPage * qaPageSize,
          status: qaFilters.status || undefined,
          lawCode: qaFilters.lawCode.trim() || undefined,
          keyword: qaFilters.keyword.trim() || undefined,
          since: window.since,
          until: window.until,
        }),
        getLawQaFeedbackStats(dateWindow(feedbackSince, feedbackUntil)),
      ]);
      setQaRecords(page.items);
      setQaRecordTotal(page.total);
      setQaFeedbackStats(stats);
      // 记录被删除或留存清理后页码可能越界：钳到最后一页
      const lastPage = Math.max(0, Math.ceil(page.total / qaPageSize) - 1);
      if (qaRecordPage > lastPage) setQaRecordPage(lastPage);
    } catch (err) {
      setQaHistoryError(err instanceof ApiError ? err.message : "加载问答记录失败");
    }
  }, [qaFilters, qaRecordPage, qaPageSize, feedbackSince, feedbackUntil]);

  useEffect(() => {
    if (allowed) void loadQaRecords();
  }, [allowed, loadQaRecords]);

  // 问答记录页码、页大小、已应用筛选与反馈统计窗口写入地址栏（非默认才写、其余参数原样保留），刷新与分享可恢复
  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    if (qaRecordPage > 0) params.set(QA_PAGE_QUERY, String(qaRecordPage));
    else params.delete(QA_PAGE_QUERY);
    if (qaPageSize !== QA_PAGE_SIZE) params.set(QA_SIZE_QUERY, String(qaPageSize));
    else params.delete(QA_SIZE_QUERY);
    const filterParams: [string, string][] = [
      [QA_STATUS_QUERY, qaFilters.status],
      [QA_LAW_QUERY, qaFilters.lawCode],
      [QA_KEYWORD_QUERY, qaFilters.keyword],
      [QA_SINCE_QUERY, qaFilters.since],
      [QA_UNTIL_QUERY, qaFilters.until],
    ];
    for (const [key, value] of filterParams) {
      if (value) params.set(key, value);
      else params.delete(key);
    }
    // 反馈统计窗口只影响统计看板，与记录筛选分开入地址栏
    const feedbackParams: [string, string][] = [
      [FEEDBACK_SINCE_QUERY, feedbackSince],
      [FEEDBACK_UNTIL_QUERY, feedbackUntil],
    ];
    for (const [key, value] of feedbackParams) {
      if (value) params.set(key, value);
      else params.delete(key);
    }
    // 条文检索：筛选非空才写、页码非 0 才写
    const searchParams: [string, string][] = [
      [SEARCH_Q_QUERY, filters.q],
      [SEARCH_LAW_QUERY, filters.law],
      [SEARCH_ARTICLE_QUERY, filters.article],
    ];
    for (const [key, value] of searchParams) {
      if (value) params.set(key, value);
      else params.delete(key);
    }
    if (pageIndex > 0) params.set(SEARCH_PAGE_QUERY, String(pageIndex));
    else params.delete(SEARCH_PAGE_QUERY);
    // 当前多轮会话：有编号才写，新会话或恢复失败时移除
    if (askSessionId) params.set(QA_SESSION_QUERY, askSessionId);
    else params.delete(QA_SESSION_QUERY);
    const current = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    const search = params.toString();
    const next = `${window.location.pathname}${search ? `?${search}` : ""}${window.location.hash}`;
    if (next !== current) window.history.replaceState(null, "", next);
  }, [
    qaFilters,
    qaRecordPage,
    qaPageSize,
    feedbackSince,
    feedbackUntil,
    filters,
    pageIndex,
    askSessionId,
  ]);

  function applyQaFilters() {
    setQaFilters(qaDraft);
    setQaRecordPage(0);
  }

  function resetQaFilters() {
    setQaDraft(EMPTY_QA_FILTERS);
    setQaFilters(EMPTY_QA_FILTERS);
    setQaRecordPage(0);
  }

  /** 切换每页条数：页码归零，避免用旧页码落在新页大小之外。 */
  function switchQaPageSize(size: number) {
    setQaPageSize(size);
    setQaRecordPage(0);
  }

  /** 页码跳转：输入按 1 起、越界钳到首/末页；空或非数字不动作。 */
  function jumpQaPage() {
    const target = Number.parseInt(qaPageDraft, 10);
    if (Number.isNaN(target)) return;
    setQaRecordPage(Math.min(Math.max(target, 1), qaPageCount) - 1);
    setQaPageDraft("");
  }

  async function submitQuestion() {
    const text = question.trim();
    if (text.length < 2) {
      setAskError("请先输入完整问题（至少 2 个字），再提交。");
      return;
    }
    setAsking(true);
    setAskError("");
    setAnswer(null);
    try {
      const result = await askLaw({
        question: text,
        law: askLawCode,
        topK,
        sessionId: askSessionId || undefined,
      });
      setAskSessionId(result.session_id);
      setAskTurns((turns) => [...turns, { question: text, result }]);
      setAnswer(result);
      // 会话按最近更新倒序：提问后回到第 1 页
      setAskSessionPage(0);
      void loadAskSessions(0);
      // 新记录排在最前：回到第 1 页；已在第 1 页时直接刷新
      if (qaRecordPage === 0) void loadQaRecords();
      else setQaRecordPage(0);
    } catch (err) {
      if (err instanceof ApiError && err.status === 503) {
        setAskError("后端尚未配置语义模型，问答暂不可用；可先用下方条文检索核对依据。");
      } else {
        setAskError(err instanceof ApiError ? err.message : "提问失败，请稍后重试");
      }
    } finally {
      setAsking(false);
    }
  }

  /** 结束当前会话：清空会话编号与本次对话，下一次提问重新开一轮。 */
  function startNewAskSession() {
    setAskSessionId("");
    setAskTurns([]);
    setAnswer(null);
    setAskError("");
    setQuestion("");
  }

  /** 从历史记录或会话列表恢复整段会话：回填全部轮次与最近一轮答案。 */
  async function resumeAskSession(sessionId: string) {
    if (!sessionId) return;
    setResumingSessionId(sessionId);
    setAskError("");
    try {
      applyAskSession(await getLawQaSession(sessionId));
    } catch (err) {
      setAskError(
        err instanceof ApiError ? err.message : "恢复会话失败，请稍后重试",
      );
    } finally {
      setResumingSessionId("");
    }
  }

  /** 导出整段会话 Markdown：会话信息与逐轮问答，便于评审留档。 */
  async function exportAskSession(sessionId: string) {
    setAskSessionsError("");
    try {
      await downloadLawQaSessionReport(sessionId);
    } catch (err) {
      setAskSessionsError(err instanceof ApiError ? err.message : "导出会话失败");
    }
  }

  /** 重命名会话：留空恢复首问标题（清除覆盖）；仅 law:write 可用。 */
  async function renameAskSession(
    sessionId: string,
    currentTitle: string,
    isCustom: boolean,
  ) {
    const input = window.prompt(
      "会话标题（1–60 字；留空恢复为首条问题）",
      isCustom ? currentTitle : "",
    );
    if (input === null) return;
    const title = input.trim();
    setAskSessionsError("");
    if (title.length > 60) {
      setAskSessionsError("标题不能超过 60 字");
      return;
    }
    try {
      if (title === "") {
        if (isCustom) await clearLawQaSessionTitle(sessionId);
      } else {
        await renameLawQaSession(sessionId, title);
      }
      await loadAskSessions(askSessionPage);
    } catch (err) {
      setAskSessionsError(err instanceof ApiError ? err.message : "重命名会话失败");
    }
  }

  /** 删除整段会话：连同全部轮次的问答记录，硬删除、不可恢复。 */
  async function deleteAskSession(sessionId: string, turns: number) {
    if (
      !window.confirm(
        `删除整段会话（${turns} 轮）及其全部问答记录？删除后不可恢复；如需留档请先导出。`,
      )
    ) {
      return;
    }
    setDeletingSessionId(sessionId);
    setAskSessionsError("");
    try {
      await deleteLawQaSession(sessionId);
      if (askSessionId === sessionId) setAskSessionId("");
      const page = await loadAskSessions(askSessionPage);
      // 删除的是当前页最后一条：回落到上一页
      if (page && askSessionPage > 0 && page.items.length === 0 && page.total > 0) {
        await loadAskSessions(askSessionPage - 1);
      }
      void loadQaRecords();
    } catch (err) {
      setAskSessionsError(err instanceof ApiError ? err.message : "删除会话失败");
    } finally {
      setDeletingSessionId("");
    }
  }

  async function rateQaRecord(
    recordId: string,
    useful: boolean,
    reason = "",
    existingNote?: string,
  ) {
    let note = existingNote ?? "";
    if (!useful && existingNote === undefined) {
      const input = window.prompt("这个答案哪里没用？（可留空）", "");
      if (input === null) return;
      note = input;
    }
    const nextReason = useful ? "" : reason;
    setQaHistoryError("");
    try {
      await submitLawQaFeedback(recordId, { useful, note, reason: nextReason });
      setQaRecords((rows) =>
        rows.map((row) =>
          row.id === recordId
            ? {
                ...row,
                feedback: useful ? "helpful" : "unhelpful",
                feedback_note: note,
                feedback_reason: nextReason,
              }
            : row,
        ),
      );
      void loadQaRecords();
    } catch (err) {
      setQaHistoryError(err instanceof ApiError ? err.message : "提交反馈失败");
    }
  }

  async function exportQaRecord(recordId: string) {
    setQaHistoryError("");
    try {
      await downloadLawQaReport(recordId);
    } catch (err) {
      setQaHistoryError(
        err instanceof ApiError ? err.message : "导出问答记录失败",
      );
    }
  }

  async function deleteQaRecord(recordId: string) {
    if (
      !window.confirm(
        "删除这条问答记录？删除后不可恢复；如需留档请先导出记录。",
      )
    ) {
      return;
    }
    setDeletingQaId(recordId);
    setQaHistoryError("");
    try {
      await deleteLawQaRecord(recordId);
      // 删除的是本页最后一条且不在首页：回上一页，由加载 effect 重查
      if (qaRecords.length === 1 && qaRecordPage > 0) {
        setQaRecordPage(qaRecordPage - 1);
      } else {
        void loadQaRecords();
      }
    } catch (err) {
      setQaHistoryError(err instanceof ApiError ? err.message : "删除问答记录失败");
    } finally {
      setDeletingQaId("");
    }
  }

  function applyFilters() {
    setPageIndex(0);
    setFilters(draft);
  }

  function resetFilters() {
    setDraft(EMPTY_FILTERS);
    setFilters(EMPTY_FILTERS);
    setPageIndex(0);
  }

  /** 条文检索页码跳转：按 1 起解析，空/非数字不动作，越界钳到首/末页，跳转后清空输入。 */
  function jumpSearchPage() {
    const target = Number.parseInt(searchJumpDraft, 10);
    if (Number.isNaN(target)) return;
    setPageIndex(Math.min(Math.max(target, 1), pageCount) - 1);
    setSearchJumpDraft("");
  }

  const refreshUpdates = useCallback(async () => {
    if (!canWrite) return;
    try {
      const page = await listLawCorpusUpdates({ limit: 5 });
      setUpdates(page.items);
    } catch {
      // 无权或后端未就绪时静默，避免干扰检索主流程
    }
  }, [canWrite]);

  useEffect(() => {
    if (canWrite) void refreshUpdates();
  }, [canWrite, refreshUpdates]);

  // 审批组只是填写辅助：读取失败（无权或未配置）时静默隐藏下拉
  useEffect(() => {
    getApprovalGroups()
      .then((data) => setApprovalGroups(data.effective_groups))
      .catch(() => setApprovalGroups([]));
  }, []);

  async function submitCorpusUpdate() {
    const text = updateYaml.trim();
    if (!text) {
      setUpdateError("请先粘贴完整语料 YAML 再提交。");
      return;
    }
    const approvers = updateApprovers
      .split(/[,，\s]+/)
      .map((item) => item.trim())
      .filter(Boolean);
    const threshold = updateThreshold.trim() ? Number(updateThreshold) : null;
    if (approvers.length > 0 && threshold !== null && !Number.isInteger(threshold)) {
      setUpdateError("通过人数必须是整数。");
      return;
    }
    if (approvers.length > 0 && threshold !== null && (threshold < 1 || threshold > approvers.length)) {
      setUpdateError(`通过人数需在 1~${approvers.length} 之间。`);
      return;
    }
    setSubmitting(true);
    setUpdateError("");
    setUpdateMessage("");
    try {
      const item = await createLawCorpusUpdate({
        yaml: text,
        note: updateNote.trim(),
        // 未手填时不传，由后端按租户「法规更新会签人」配置自动带出
        approvers: approvers.length > 0 ? approvers : undefined,
        approval_threshold: threshold,
      });
      const ruleImpactText =
        item.affected_rules.length > 0
          ? `${item.affected_rules.length} 条`
          : item.diff.affected_rules_status === "unmapped"
            ? "暂未建立该法规的规则映射，不能视为零影响"
            : item.diff.affected_rules_status === "no_match"
              ? "已核对，无关联规则"
              : "无（历史记录未记录核对状态）";
      setUpdateMessage(
        `已生成待审更新单：新增 ${item.diff.added.length}、变化 ${item.diff.updated.length}、` +
          `删除 ${item.diff.removed.length}，影响规则 ${ruleImpactText}。` +
          (item.approvers.length > 0
            ? `需 ${item.approval_threshold} 位会签人通过后才能应用；`
            : "") +
          "条文库未改动，确认无误后点「应用」才会生效。",
      );
      setUpdateYaml("");
      setUpdateNote("");
      setUpdateApprovers("");
      setUpdateThreshold("");
      await refreshUpdates();
    } catch (err) {
      setUpdateError(err instanceof ApiError ? err.message : "提交语料失败，请稍后重试");
    } finally {
      setSubmitting(false);
    }
  }

  async function applyCorpusUpdate(item: LawCorpusUpdate) {
    const confirmed = window.confirm(
      `应用 ${item.law_name} 语料 ${item.corpus_version}？将重写条文表并重建检索索引。`,
    );
    if (!confirmed) return;
    setUpdateBusy(item.id);
    setUpdateError("");
    setUpdateMessage("");
    try {
      const result = await applyLawCorpusUpdate(item.id);
      setUpdateMessage(
        `已应用：条文 ${String(result.index.articles)} 条，删除 ${String(
          result.index.removed,
        )} 条，语料版本 ${item.corpus_version}。`,
      );
      await Promise.all([
        refreshUpdates(),
        listLaws()
          .then(setLaws)
          .catch(() => undefined),
        refresh(),
      ]);
    } catch (err) {
      setUpdateError(err instanceof ApiError ? err.message : "应用失败，请稍后重试");
    } finally {
      setUpdateBusy("");
    }
  }

  async function discardCorpusUpdate(item: LawCorpusUpdate) {
    const reason = window.prompt("弃用原因（可留空）：", "");
    if (reason === null) return;
    setUpdateBusy(item.id);
    setUpdateError("");
    setUpdateMessage("");
    try {
      await discardLawCorpusUpdate(item.id, reason.trim());
      setUpdateMessage(`已弃用更新单 ${item.id.slice(0, 8)}，条文库未改动。`);
      await refreshUpdates();
    } catch (err) {
      setUpdateError(err instanceof ApiError ? err.message : "弃用失败，请稍后重试");
    } finally {
      setUpdateBusy("");
    }
  }

  async function decideCorpusUpdate(item: LawCorpusUpdate, action: "approve" | "reject") {
    const note = window.prompt(action === "approve" ? "会签意见（可留空）：" : "驳回理由：", "");
    if (note === null) return;
    if (action === "reject" && !note.trim()) {
      setUpdateError("驳回需填写理由。");
      return;
    }
    setUpdateBusy(item.id);
    setUpdateError("");
    setUpdateMessage("");
    try {
      const updated = await approveLawCorpusUpdate(item.id, action, note.trim());
      if (action === "reject") {
        setUpdateMessage(`已驳回并弃用更新单 ${item.id.slice(0, 8)}，条文库未改动。`);
      } else {
        const approved = updated.approvals.filter((row) => row.decision === "approved").length;
        setUpdateMessage(
          approved >= updated.approval_threshold
            ? `会签已满足（${approved}/${updated.approval_threshold}），可以应用。`
            : `已记录会签（${approved}/${updated.approval_threshold}），等待其他会签人。`,
        );
      }
      await refreshUpdates();
    } catch (err) {
      setUpdateError(err instanceof ApiError ? err.message : "会签失败，请稍后重试");
    } finally {
      setUpdateBusy("");
    }
  }

  async function checkQaReferences(updateId: string) {
    setQaCheckBusy(updateId);
    setUpdateError("");
    try {
      const detail = await getLawCorpusUpdate(updateId);
      setQaChecks((current) => ({
        ...current,
        [updateId]: detail.qa_references ?? {
          article_nos: [],
          qa_records: 0,
          scanned: 0,
          truncated: false,
        },
      }));
    } catch (err) {
      setUpdateError(err instanceof ApiError ? err.message : "引用检查失败，请稍后重试");
    } finally {
      setQaCheckBusy("");
    }
  }

  async function rollbackCorpusUpdate(item: LawCorpusUpdate) {
    const needsApproval = item.approvers.length > 0;
    const confirmed = window.confirm(
      needsApproval
        ? `回滚 ${item.law_name} 需要会签：提交回滚申请后由会签人审批，达到通过人数即自动执行。仅当没有更晚的更新单生效时可回滚。`
        : `回滚 ${item.law_name} 到应用前的条文快照？仅当没有更晚的更新单生效时可回滚。`,
    );
    if (!confirmed) return;
    setUpdateBusy(item.id);
    setUpdateError("");
    setUpdateMessage("");
    try {
      const result = await rollbackLawCorpusUpdate(item.id);
      if (result.pending) {
        setUpdateMessage(
          `已登记回滚申请：等待会签（0/${result.update.approval_threshold}），达到通过人数后自动执行回滚。`,
        );
      } else {
        setUpdateMessage(
          `已回滚：恢复 ${String(result.result.restored)} 条、删除新增 ${String(
            result.result.deleted,
          )} 条，语料版本回到 ${String(result.result.corpus_version) || "应用前"}。`,
        );
      }
      await Promise.all([
        refreshUpdates(),
        listLaws()
          .then(setLaws)
          .catch(() => undefined),
        refresh(),
      ]);
    } catch (err) {
      setUpdateError(err instanceof ApiError ? err.message : "回滚失败，请稍后重试");
    } finally {
      setUpdateBusy("");
    }
  }

  async function decideRollback(item: LawCorpusUpdate, action: "approve" | "reject") {
    const note = window.prompt(action === "approve" ? "回滚会签意见（可留空）：" : "驳回回滚的理由：", "");
    if (note === null) return;
    if (action === "reject" && !note.trim()) {
      setUpdateError("驳回回滚需填写理由。");
      return;
    }
    setUpdateBusy(item.id);
    setUpdateError("");
    setUpdateMessage("");
    try {
      const result = await decideLawCorpusRollback(item.id, action, note.trim());
      if (action === "reject") {
        setUpdateMessage("已驳回回滚申请，更新单保持已应用。");
      } else if (result.pending) {
        setUpdateMessage(
          `已记录回滚会签（${approvedRollbackCount(result.update)}/${
            result.update.approval_threshold
          }），等待其他会签人。`,
        );
      } else {
        setUpdateMessage(
          `回滚会签已满足并通过，已执行回滚：恢复 ${String(
            result.result.restored,
          )} 条、删除新增 ${String(result.result.deleted)} 条。`,
        );
      }
      await Promise.all([
        refreshUpdates(),
        listLaws()
          .then(setLaws)
          .catch(() => undefined),
        refresh(),
      ]);
    } catch (err) {
      setUpdateError(err instanceof ApiError ? err.message : "回滚会签失败，请稍后重试");
    } finally {
      setUpdateBusy("");
    }
  }

  async function cancelRollback(item: LawCorpusUpdate) {
    if (!window.confirm("撤回该回滚申请？更新单保持已应用，之后可以重新申请。")) return;
    setUpdateBusy(item.id);
    setUpdateError("");
    setUpdateMessage("");
    try {
      await cancelLawCorpusRollback(item.id);
      setUpdateMessage("已撤回回滚申请，更新单保持已应用。");
      await refreshUpdates();
    } catch (err) {
      setUpdateError(err instanceof ApiError ? err.message : "撤回失败，请稍后重试");
    } finally {
      setUpdateBusy("");
    }
  }

  const refreshSources = useCallback(async () => {
    if (!canWrite) return;
    try {
      const page = await listLawSources({ limit: 20 });
      setSources(page.items);
    } catch {
      // 无权或后端未就绪时静默，避免干扰检索主流程
    }
  }, [canWrite]);

  useEffect(() => {
    if (canWrite) void refreshSources();
  }, [canWrite, refreshSources]);

  async function addSource() {
    const url = sourceForm.url.trim();
    if (!url) {
      setSourceError("请先填写来源地址，再登记。");
      return;
    }
    setSourceBusy("create");
    setSourceError("");
    setSourceMessage("");
    try {
      const item = await createLawSource({
        law_code: sourceForm.law_code.trim(),
        law_name: sourceForm.law_name.trim(),
        url,
        check_interval_minutes: Number(sourceForm.interval) || 1440,
      });
      setSourceMessage(`已登记来源 ${item.law_code}，首次检查会建立内容基线。`);
      setSourceForm(EMPTY_SOURCE_FORM);
      await refreshSources();
    } catch (err) {
      setSourceError(err instanceof ApiError ? err.message : "新增来源失败，请稍后重试");
    } finally {
      setSourceBusy("");
    }
  }

  async function runSourceCheck(item: LawSource) {
    setSourceBusy(item.id);
    setSourceError("");
    setSourceMessage("");
    try {
      const result = await checkLawSource(item.id);
      setSourceMessage(
        result.first_baseline
          ? `已建立 ${item.law_code} 的内容基线，后续检查才能判断变化。`
          : result.changed
            ? result.source.draft_update_id
              ? `${item.law_code} 来源内容有变化，已自动生成待审更新单，请在「语料更新」中核对后应用。`
              : `${item.law_code} 来源内容有变化，请下载官方文本后提交语料更新单。`
            : `${item.law_code} 来源内容与基线一致。`,
      );
      await refreshSources();
    } catch (err) {
      setSourceError(err instanceof ApiError ? err.message : "检查失败，请稍后重试");
    } finally {
      setSourceBusy("");
    }
  }

  async function ackSource(item: LawSource) {
    setSourceBusy(item.id);
    setSourceError("");
    setSourceMessage("");
    try {
      await acknowledgeLawSource(item.id);
      setSourceMessage(`已确认 ${item.law_code} 的变更，状态回到正常。`);
      setSourceChanges((prev) => {
        const next = { ...prev };
        delete next[item.id];
        return next;
      });
      await refreshSources();
    } catch (err) {
      setSourceError(err instanceof ApiError ? err.message : "确认失败，请稍后重试");
    } finally {
      setSourceBusy("");
    }
  }

  async function loadSourceChanges(
    item: LawSource,
    filter: ChangeFilter,
    sinceDate = changeSince[item.id] ?? "",
    untilDate = changeUntil[item.id] ?? "",
    pageOverride?: number,
  ) {
    setSourceError("");
    // 重新加载后列表内容可能变化，旧勾选不再适用
    setChangeSelected((prev) => ({ ...prev, [item.id]: [] }));
    const page = pageOverride ?? changePages[item.id] ?? 0;
    try {
      const result = await listLawSourceChanges(item.id, {
        limit: CHANGE_PAGE_SIZE,
        offset: page * CHANGE_PAGE_SIZE,
        acknowledged: filter === "pending" ? false : filter === "acked" ? true : undefined,
        ...dateWindow(sinceDate, untilDate),
      });
      // 当前页被确认或清理到空时回退一页，避免停在空白页
      if (result.items.length === 0 && page > 0 && result.total > 0) {
        setChangePages((prev) => ({ ...prev, [item.id]: page - 1 }));
        await loadSourceChanges(item, filter, sinceDate, untilDate, page - 1);
        return;
      }
      setChangePages((prev) => ({ ...prev, [item.id]: page }));
      setChangeTotals((prev) => ({ ...prev, [item.id]: result.total }));
      setSourceChanges((prev) => ({ ...prev, [item.id]: result.items }));
      setChangePending((prev) => ({ ...prev, [item.id]: result.pending_total }));
    } catch (err) {
      setSourceError(err instanceof ApiError ? err.message : "加载变化历史失败，请稍后重试");
    }
  }

  function applyChangeWindow(item: LawSource, key: "since" | "until" | "clear", value = "") {
    const since = key === "clear" ? "" : key === "since" ? value : (changeSince[item.id] ?? "");
    const until = key === "clear" ? "" : key === "until" ? value : (changeUntil[item.id] ?? "");
    setChangeSince((prev) => ({ ...prev, [item.id]: since }));
    setChangeUntil((prev) => ({ ...prev, [item.id]: until }));
    // 时间窗变化即回到第一页，避免停留在越界页码
    setChangePages((prev) => ({ ...prev, [item.id]: 0 }));
    void loadSourceChanges(item, changeFilters[item.id] ?? "all", since, until, 0);
  }

  /** 变化历史页码跳转：按 1 起解析，空/非数字不动作，越界钳到首/末页。 */
  function jumpChangePage(item: LawSource, filter: ChangeFilter, pageCount: number) {
    const target = Number.parseInt(changeJumps[item.id] ?? "", 10);
    if (Number.isNaN(target)) return;
    setChangeJumps((prev) => ({ ...prev, [item.id]: "" }));
    void loadSourceChanges(
      item,
      filter,
      undefined,
      undefined,
      Math.min(Math.max(target, 1), pageCount) - 1,
    );
  }

  function toggleChangeSelected(item: LawSource, changeId: string) {
    setChangeSelected((prev) => {
      const current = prev[item.id] ?? [];
      return {
        ...prev,
        [item.id]: current.includes(changeId)
          ? current.filter((id) => id !== changeId)
          : [...current, changeId],
      };
    });
  }

  function toggleSelectAllPending(item: LawSource, changes: LawSourceChange[]) {
    const pendingIds = changes
      .filter((change) => !change.acknowledged_at)
      .map((change) => change.id);
    setChangeSelected((prev) => {
      const current = prev[item.id] ?? [];
      const allSelected =
        pendingIds.length > 0 && pendingIds.every((id) => current.includes(id));
      return { ...prev, [item.id]: allSelected ? [] : pendingIds };
    });
  }

  async function ackSelectedChanges(item: LawSource) {
    const ids = changeSelected[item.id] ?? [];
    if (ids.length === 0) return;
    setSourceBusy(item.id);
    setSourceError("");
    setSourceMessage("");
    try {
      const result = await acknowledgeLawSourceChanges(item.id, ids);
      setSourceMessage(
        result.acknowledged === 0
          ? "所选变化此前已确认，无需重复操作。"
          : result.pending_total === 0
            ? `已确认 ${result.acknowledged} 条变化，${item.law_code} 状态回到正常。`
            : `已确认 ${result.acknowledged} 条变化，还有 ${result.pending_total} 条待确认。`,
      );
      await refreshSources();
      await loadSourceChanges(item, changeFilters[item.id] ?? "all");
    } catch (err) {
      setSourceError(err instanceof ApiError ? err.message : "批量确认失败，请稍后重试");
    } finally {
      setSourceBusy("");
    }
  }

  /** 确认该来源的全部待确认变化（跨页，含当前筛选外与未勾选的记录）。 */
  async function ackAllChanges(item: LawSource) {
    const pending = changePending[item.id] ?? 0;
    if (pending === 0) return;
    if (
      !window.confirm(
        `确认全部 ${pending} 条待确认变化？该操作会跨越当前页与筛选，且确认不可撤销。`,
      )
    ) {
      return;
    }
    setSourceBusy(item.id);
    setSourceError("");
    setSourceMessage("");
    try {
      const result = await acknowledgeAllLawSourceChanges(item.id);
      setSourceMessage(
        result.acknowledged === 0
          ? "此前已全部确认，无需重复操作。"
          : `已确认 ${result.acknowledged} 条变化，${item.law_code} 状态回到正常。`,
      );
      await refreshSources();
      await loadSourceChanges(item, changeFilters[item.id] ?? "all");
    } catch (err) {
      setSourceError(err instanceof ApiError ? err.message : "确认全部失败，请稍后重试");
    } finally {
      setSourceBusy("");
    }
  }

  async function toggleSourceChanges(item: LawSource) {
    if (sourceChanges[item.id]) {
      setSourceChanges((prev) => {
        const next = { ...prev };
        delete next[item.id];
        return next;
      });
      return;
    }
    // 每次展开都从第一页看起
    await loadSourceChanges(item, changeFilters[item.id] ?? "all", undefined, undefined, 0);
  }

  function switchSourceChangeFilter(item: LawSource, filter: ChangeFilter) {
    if ((changeFilters[item.id] ?? "all") === filter) return;
    setChangeFilters((prev) => ({ ...prev, [item.id]: filter }));
    // 切换筛选后总数变化，回到第一页
    void loadSourceChanges(item, filter, undefined, undefined, 0);
  }

  async function toggleSource(item: LawSource) {
    setSourceBusy(item.id);
    setSourceError("");
    setSourceMessage("");
    try {
      await updateLawSource(item.id, { enabled: !item.enabled });
      setSourceMessage(item.enabled ? "已停用该来源的定时检查。" : "已恢复该来源的定时检查。");
      await refreshSources();
    } catch (err) {
      setSourceError(err instanceof ApiError ? err.message : "更新失败，请稍后重试");
    } finally {
      setSourceBusy("");
    }
  }

  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const qaPageCount = Math.max(1, Math.ceil(qaRecordTotal / qaPageSize));
  // 当前答案由下方单独渲染，追问上下文只列它之前的轮次
  const priorAskTurns = answer ? askTurns.slice(0, -1) : askTurns;
  return (
    <AppShell active="law">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-2xl text-ink">法规检索与问答</h1>
        </div>
        <div className="font-mono text-xs text-ink-muted">
          {laws.reduce((sum, item) => sum + item.article_count, 0)} 条入库存文
        </div>
      </div>

      {allowed === false ? (
        <div className="mt-10 border border-line rounded-card shadow-card bg-surface px-6 py-12 text-center">
          <p className="text-sm text-ink">当前角色无权使用法规检索</p>
          <p className="mt-2 text-xs text-ink-muted">
            法规检索与问答对合规专员、审计员与管理员开放，请联系管理员调整角色。
          </p>
        </div>
      ) : (
        <>
          <section className="mt-8 border border-line rounded-card shadow-card bg-surface px-5 py-5">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2">
              <h2 className="font-serif text-lg text-ink">提问</h2>
              <div className="flex items-center gap-3 text-xs text-ink-muted">
                <span>
                  {askSessionId
                    ? `多轮会话 · 已完成 ${askTurns.length} 轮`
                    : "单轮问答 · 结论可追溯到条文"}
                </span>
                {askSessionId ? (
                  <button
                    type="button"
                    onClick={startNewAskSession}
                    className="text-ink underline underline-offset-4 hover:text-accent"
                  >
                    新会话
                  </button>
                ) : null}
              </div>
            </div>

            <div className="mt-4 flex flex-col gap-4">
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                问题（必填）
                <textarea
                  value={question}
                  onChange={(event) => setQuestion(event.target.value)}
                  rows={3}
                  maxLength={500}
                  placeholder="例如：用户要求查阅并复制自己的个人信息，企业应当提供哪些途径？"
                  className="w-full resize-y border border-line rounded-control bg-surface px-3 py-2 text-sm leading-6 text-ink outline-none focus:border-ink"
                />
              </label>
              <div className="flex flex-wrap items-end gap-4">
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  法规
                  <select
                    value={askLawCode}
                    onChange={(event) => setAskLawCode(event.target.value)}
                    className="h-11 min-w-[220px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                  >
                    {laws.length === 0 ? (
                      <option value="PIPL">个人信息保护法</option>
                    ) : (
                      laws.map((item) => (
                        <option key={item.law_code} value={item.law_code}>
                          {item.law_name}
                        </option>
                      ))
                    )}
                  </select>
                </label>
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  召回条文数
                  <select
                    value={topK}
                    onChange={(event) => setTopK(Number(event.target.value))}
                    className="h-11 min-w-[120px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                  >
                    {TOP_K_OPTIONS.map((value) => (
                      <option key={value} value={value}>
                        {value}
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  type="button"
                  onClick={() => void submitQuestion()}
                  disabled={asking}
                  className="primary-action h-11 px-6 disabled:opacity-40"
                >
                  {asking ? "正在生成…" : "提交问题"}
                </button>
              </div>
            </div>

            {askError ? (
              <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
                {askError}
              </p>
            ) : null}

            {priorAskTurns.length > 0 ? (
              <div className="mt-4 border border-line rounded-control bg-paper px-4 py-3">
                <p className="text-xs text-ink-muted">
                  本次会话追问上下文
                </p>
                <ol className="mt-2 flex flex-col gap-2">
                  {priorAskTurns.map((turn, index) => (
                    <li
                      key={`${index}-${turn.question.slice(0, 20)}`}
                      className="text-xs leading-5"
                    >
                      <span className="font-mono text-xs text-ink-muted">
                        第 {index + 1} 轮
                      </span>
                      <p className="text-ink">问：{turn.question}</p>
                      <p className="text-ink-muted">
                        答：
                        {turn.result.status === "answered"
                          ? turn.result.conclusion
                          : `拒答：${turn.result.refusal_reason || "现有条文不足"}`}
                      </p>
                    </li>
                  ))}
                </ol>
              </div>
            ) : null}

            {answer ? (
              <div className="mt-6 border-t border-line pt-5">
                <div className="flex flex-wrap items-center gap-3 text-xs text-ink-muted">
                  <span
                    className={`inline-flex items-center gap-1 ${
                      answer.status === "answered" ? "text-ok" : "text-warn"
                    }`}
                  >
                    <span
                      aria-hidden
                      className={`inline-block h-1.5 w-1.5 ${
                        answer.status === "answered" ? "bg-ok" : "bg-warn"
                      }`}
                    />
                    {answer.status === "answered" ? "已给出结论" : "拒答"}
                  </span>
                  <span className="font-mono">
                    置信度 {answer.confidence.toFixed(2)}
                  </span>
                  <span className="font-mono">{answer.prompt_version}</span>
                  <span className="font-mono">召回 {answer.retrieved.length} 条</span>
                </div>

                {answer.status === "refused" ? (
                  <p className="mt-3 border-l-2 border-warn pl-3 text-sm leading-6 text-ink">
                    {answer.refusal_reason || "现有条文不足以回答该问题。"}
                  </p>
                ) : (
                  <div className="mt-4 flex flex-col gap-5">
                    <p className="font-serif text-lg leading-7 text-ink">
                      {answer.conclusion}
                    </p>
                    <div className="grid gap-5 md:grid-cols-3">
                      <div>
                        <h3 className="text-xs text-ink-muted">适用条件</h3>
                        <p className="mt-1 text-sm leading-6 text-ink">{answer.conditions || "—"}</p>
                      </div>
                      <div>
                        <h3 className="text-xs text-ink-muted">例外情形</h3>
                        <p className="mt-1 text-sm leading-6 text-ink">{answer.exceptions || "—"}</p>
                      </div>
                      <div>
                        <h3 className="text-xs text-ink-muted">操作建议</h3>
                        <p className="mt-1 text-sm leading-6 text-ink">{answer.advice || "—"}</p>
                      </div>
                    </div>

                    <div>
                      <h3 className="text-xs text-ink-muted">引用条文</h3>
                      <ul className="mt-2 flex flex-col gap-3">
                        {answer.basis.map((citation) => (
                          <li key={citation.article_no} className="border-l-2 border-accent pl-3">
                            <div className="flex flex-wrap items-baseline gap-2">
                              <span className="font-mono text-xs text-ink">
                                {citation.law_name} · {citation.article_no}
                              </span>
                              {citation.quote ? null : (
                                <span className="text-xs text-warn">原文片段未能核验</span>
                              )}
                            </div>
                            {citation.quote ? (
                              <blockquote className="mt-1 whitespace-pre-line text-sm leading-6 text-ink">
                                「{citation.quote}」
                              </blockquote>
                            ) : null}
                            <p className="mt-1 text-xs leading-5 text-ink-muted">
                              {citation.reason || "该条支撑上述结论。"}
                            </p>
                          </li>
                        ))}
                      </ul>
                    </div>

                    {answer.retrieved.length > 0 ? (
                      <p className="font-mono text-xs text-ink-muted">
                        本次召回：{answer.retrieved.map((item) => item.article_no).join("、")}
                      </p>
                    ) : null}
                  </div>
                )}

                <QaCitationSnapshotPanel
                  key={(answer.record_id ?? "").trim() || "no-record"}
                  recordId={answer.record_id ?? ""}
                />
              </div>
            ) : null}
          </section>

          <section className="mt-8">
            <div className="flex flex-wrap items-baseline justify-between gap-3 border-b border-line pb-2">
              <h2 className="font-serif text-lg text-ink">最近会话</h2>
              <span className="font-mono text-xs text-ink-muted">
                共 {askSessionTotal} 个 · 每页 {SESSION_PAGE_SIZE} 个
              </span>
            </div>
            {askSessionsError ? (
              <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
                {askSessionsError}
              </p>
            ) : askSessions.length === 0 ? (
              <p className="py-6 text-xs text-ink-muted">
                暂无多轮会话；提问后自动生成，可按会话继续追问。
              </p>
            ) : (
              <ul className="divide-y divide-line">
                {askSessions.map((item) => (
                  <li
                    key={item.session_id}
                    className="flex flex-wrap items-start justify-between gap-3 py-3"
                  >
                    <div className="min-w-0">
                      <p className="break-words text-sm text-ink">{item.title}</p>
                      <p className="mt-1 font-mono text-xs text-ink-muted">
                        {item.turns} 轮 · {item.law_code || "全部法规"} ·{" "}
                        {item.last_status === "answered" ? "已回答" : "拒答"} · 最近{" "}
                        {formatTime(item.updated_at)}
                        {item.custom_title ? " · 已重命名" : ""}
                      </p>
                    </div>
                    <div className="flex shrink-0 items-center gap-3">
                      {canWrite ? (
                        <button
                          type="button"
                          onClick={() =>
                            void renameAskSession(
                              item.session_id,
                              item.title,
                              Boolean(item.custom_title),
                            )
                          }
                          className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                        >
                          重命名
                        </button>
                      ) : null}
                      <button
                        type="button"
                        onClick={() => void exportAskSession(item.session_id)}
                        className="text-xs text-ink underline underline-offset-4 hover:text-accent"
                      >
                        导出会话
                      </button>
                      <button
                        type="button"
                        onClick={() => void resumeAskSession(item.session_id)}
                        disabled={resumingSessionId === item.session_id}
                        className="text-xs text-accent underline underline-offset-4 hover:text-ink disabled:opacity-40"
                      >
                        {resumingSessionId === item.session_id
                          ? "恢复中…"
                          : "继续会话"}
                      </button>
                      {canWrite ? (
                        <button
                          type="button"
                          onClick={() =>
                            void deleteAskSession(item.session_id, item.turns)
                          }
                          disabled={deletingSessionId === item.session_id}
                          className="text-xs text-danger underline underline-offset-4 hover:text-ink disabled:opacity-40"
                        >
                          {deletingSessionId === item.session_id
                            ? "删除中…"
                            : "删除会话"}
                        </button>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {askSessionTotal > SESSION_PAGE_SIZE ? (
              <div className="mt-3 flex items-center justify-between font-mono text-xs text-ink-muted">
                <button
                  type="button"
                  disabled={askSessionPage === 0}
                  onClick={() => void loadAskSessions(askSessionPage - 1)}
                  className="h-8 border border-line rounded-control px-3 disabled:opacity-40"
                >
                  上一页
                </button>
                <span>
                  第 {askSessionPage + 1} /{" "}
                  {Math.max(1, Math.ceil(askSessionTotal / SESSION_PAGE_SIZE))} 页
                </span>
                <button
                  type="button"
                  disabled={
                    (askSessionPage + 1) * SESSION_PAGE_SIZE >= askSessionTotal
                  }
                  onClick={() => void loadAskSessions(askSessionPage + 1)}
                  className="h-8 border border-line rounded-control px-3 disabled:opacity-40"
                >
                  下一页
                </button>
              </div>
            ) : null}
          </section>

          <section className="mt-8">
            <div className="flex flex-wrap items-baseline justify-between gap-3 border-b border-line pb-2">
              <h2 className="font-serif text-lg text-ink">问答记录</h2>
              <div className="flex flex-wrap items-center gap-3 font-mono text-xs text-ink-muted">
                {qaFeedbackStats &&
                qaFeedbackStats.helpful + qaFeedbackStats.unhelpful > 0 ? (
                  <span>
                    反馈：好评 {qaFeedbackStats.helpful} /{" "}
                    {qaFeedbackStats.helpful + qaFeedbackStats.unhelpful}（
                    {Math.round(qaFeedbackStats.helpful_ratio * 100)}%）· 未评价{" "}
                    {qaFeedbackStats.unrated}
                  </span>
                ) : null}
                <label className="flex items-center gap-1">
                  统计起始
                  <input
                    type="date"
                    value={feedbackSince}
                    max={feedbackUntil || undefined}
                    onChange={(event) => setFeedbackSince(event.target.value)}
                    className="h-8 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                  />
                </label>
                <label className="flex items-center gap-1">
                  截止
                  <input
                    type="date"
                    value={feedbackUntil}
                    min={feedbackSince || undefined}
                    onChange={(event) => setFeedbackUntil(event.target.value)}
                    className="h-8 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                  />
                </label>
                <span>
                  共 {qaRecordTotal} 条 · 第 {qaRecordPage + 1} / {qaPageCount} 页
                </span>
              </div>
            </div>
            {qaFeedbackStats && qaFeedbackStats.by_prompt.length > 0 ? (
              <p className="mt-2 font-mono text-xs leading-5 text-ink-muted">
                按 Prompt 版本：
                {qaFeedbackStats.by_prompt
                  .slice(0, 6)
                  .map((row) => {
                    const rated = row.helpful + row.unhelpful;
                    const ratio = rated
                      ? `（${Math.round(row.helpful_ratio * 100)}%）`
                      : "";
                    return `${row.prompt_version || "未记录"} 好评 ${row.helpful}/${rated}${ratio}、共 ${row.total} 条`;
                  })
                  .join(" · ")}
              </p>
            ) : null}
            {qaFeedbackStats && qaFeedbackStats.by_reason.length > 0 ? (
              <p className="mt-1 font-mono text-xs leading-5 text-ink-muted">
                差评原因：
                {qaFeedbackStats.by_reason
                  .slice(0, 8)
                  .map((row) => `${row.label} ${row.count}`)
                  .join(" · ")}
              </p>
            ) : null}
            <div className="mt-3 flex flex-wrap items-end gap-3">
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                状态
                <select
                  value={qaDraft.status}
                  onChange={(event) => setQaDraft({ ...qaDraft, status: event.target.value })}
                  className="h-9 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  <option value="">全部</option>
                  <option value="answered">已给出结论</option>
                  <option value="refused">拒答</option>
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                法规代号
                <input
                  value={qaDraft.lawCode}
                  onChange={(event) => setQaDraft({ ...qaDraft, lawCode: event.target.value })}
                  placeholder="如 PIPL"
                  className="h-9 w-[140px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                问题关键词
                <input
                  value={qaDraft.keyword}
                  onChange={(event) => setQaDraft({ ...qaDraft, keyword: event.target.value })}
                  placeholder="按问题原文匹配"
                  className="h-9 w-[220px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                提问起始
                <input
                  type="date"
                  value={qaDraft.since}
                  max={qaDraft.until || undefined}
                  onChange={(event) =>
                    setQaDraft({ ...qaDraft, since: event.target.value })
                  }
                  className="h-9 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                提问截止
                <input
                  type="date"
                  value={qaDraft.until}
                  min={qaDraft.since || undefined}
                  onChange={(event) =>
                    setQaDraft({ ...qaDraft, until: event.target.value })
                  }
                  className="h-9 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <div className="flex items-center gap-3 pb-0.5">
                <button
                  type="button"
                  onClick={applyQaFilters}
                  className="h-9 rounded-control border border-line bg-surface px-4 text-sm text-ink transition-colors hover:bg-accent-weak"
                >
                  查询
                </button>
                <button
                  type="button"
                  onClick={resetQaFilters}
                  className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                >
                  重置
                </button>
              </div>
            </div>
            {qaHistoryError ? (
              <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
                {qaHistoryError}
              </p>
            ) : qaRecords.length === 0 ? (
              <p className="py-6 text-xs text-ink-muted">
                {qaFilters.status ||
                qaFilters.lawCode ||
                qaFilters.keyword ||
                qaFilters.since ||
                qaFilters.until
                  ? "没有符合筛选条件的问答记录，可调整条件或重置。"
                  : "暂无问答记录；提问成功或拒答后自动留档。"}
              </p>
            ) : (
              <>
              <ul className="divide-y divide-line">
                {qaRecords.map((record) => (
                  <li
                    key={record.id}
                    className="flex flex-wrap items-start justify-between gap-3 py-3"
                  >
                    <div className="min-w-0">
                      <p className="break-words text-sm text-ink">{record.question}</p>
                      <p className="mt-1 font-mono text-xs text-ink-muted">
                        {record.status === "answered" ? "已给出结论" : "拒答"} ·{" "}
                        {record.law_code || "全部法规"} · {record.created_by || "—"} ·{" "}
                        {formatTime(record.created_at)}
                      </p>
                      {record.status === "refused" && record.refusal_reason ? (
                        <p className="mt-1 text-xs text-ink-muted">
                          {record.refusal_reason}
                        </p>
                      ) : null}
                      {record.feedback ? (
                        <p className="mt-1 text-xs text-ink-muted">
                          反馈：{record.feedback === "helpful" ? "有用" : "没用"}
                          {record.feedback === "unhelpful" &&
                          record.feedback_reason
                            ? ` · ${
                                QA_FEEDBACK_REASON_LABELS[record.feedback_reason] ??
                                record.feedback_reason
                              }`
                            : ""}
                          {record.feedback_note ? ` · ${record.feedback_note}` : ""}
                        </p>
                      ) : null}
                    </div>
                    <div className="flex shrink-0 items-center gap-3">
                      <button
                        type="button"
                        onClick={() => void rateQaRecord(record.id, true)}
                        className={`text-xs underline underline-offset-4 ${
                          record.feedback === "helpful"
                            ? "text-ok"
                            : "text-ink-muted hover:text-ink"
                        }`}
                      >
                        有用
                      </button>
                      <button
                        type="button"
                        onClick={() => void rateQaRecord(record.id, false)}
                        className={`text-xs underline underline-offset-4 ${
                          record.feedback === "unhelpful"
                            ? "text-warn"
                            : "text-ink-muted hover:text-ink"
                        }`}
                      >
                        没用
                      </button>
                      {record.feedback === "unhelpful" ? (
                        <select
                          value={record.feedback_reason}
                          onChange={(event) =>
                            void rateQaRecord(
                              record.id,
                              false,
                              event.target.value,
                              record.feedback_note,
                            )
                          }
                          aria-label="差评原因"
                          className="h-8 border border-line rounded-control bg-surface px-1 text-xs text-ink outline-none focus:border-ink"
                        >
                          <option value="">未注明原因</option>
                          {QA_FEEDBACK_REASONS.map((reason) => (
                            <option key={reason.value} value={reason.value}>
                              {reason.label}
                            </option>
                          ))}
                        </select>
                      ) : null}
                      {record.session_id ? (
                        <button
                          type="button"
                          onClick={() => void resumeAskSession(record.session_id)}
                          disabled={resumingSessionId === record.session_id}
                          className="text-xs text-accent underline underline-offset-4 hover:text-ink disabled:opacity-40"
                        >
                          {resumingSessionId === record.session_id
                            ? "恢复中…"
                            : "继续会话"}
                        </button>
                      ) : null}
                      <button
                        type="button"
                        onClick={() => void exportQaRecord(record.id)}
                        className="text-xs text-ink underline underline-offset-4 hover:text-accent"
                      >
                        导出记录
                      </button>
                      {canWrite ? (
                        <button
                          type="button"
                          onClick={() => void deleteQaRecord(record.id)}
                          disabled={deletingQaId === record.id}
                          className="text-xs text-danger underline underline-offset-4 hover:text-ink disabled:opacity-40"
                        >
                          {deletingQaId === record.id ? "删除中…" : "删除"}
                        </button>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ul>
              <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
                <label className="flex items-center gap-2 text-xs text-ink-muted">
                  每页
                  <select
                    value={qaPageSize}
                    onChange={(event) => switchQaPageSize(Number(event.target.value))}
                    className="h-9 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                  >
                    {QA_PAGE_SIZES.map((size) => (
                      <option key={size} value={size}>
                        {size} 条
                      </option>
                    ))}
                  </select>
                </label>
                <div className="flex flex-wrap items-center gap-3">
                  <label className="flex items-center gap-2 text-xs text-ink-muted">
                    跳至
                    <input
                      value={qaPageDraft}
                      onChange={(event) => setQaPageDraft(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") jumpQaPage();
                      }}
                      inputMode="numeric"
                      placeholder={String(qaRecordPage + 1)}
                      aria-label="跳转页码"
                      className="h-9 w-14 border border-line rounded-control bg-surface px-2 text-center font-mono text-xs text-ink outline-none focus:border-ink"
                    />
                    页
                  </label>
                  <button
                    type="button"
                    onClick={jumpQaPage}
                    className="h-9 rounded-control border border-line bg-surface px-3 text-sm text-ink transition-colors hover:bg-accent-weak"
                  >
                    跳转
                  </button>
                  <button
                    type="button"
                    onClick={() => setQaRecordPage((page) => Math.max(0, page - 1))}
                    disabled={qaRecordPage === 0}
                    className="h-9 border border-line rounded-control px-4 text-xs text-ink disabled:opacity-40"
                  >
                    上一页
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      setQaRecordPage((page) => Math.min(qaPageCount - 1, page + 1))
                    }
                    disabled={qaRecordPage >= qaPageCount - 1}
                    className="h-9 border border-line rounded-control px-4 text-xs text-ink disabled:opacity-40"
                  >
                    下一页
                  </button>
                </div>
              </div>
              </>
            )}
          </section>

          <section className="mt-8">
            <div className="flex flex-wrap items-end gap-4 border border-line rounded-card shadow-card bg-surface px-5 py-4">
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                关键词
                <input
                  value={draft.q}
                  onChange={(event) => setDraft({ ...draft, q: event.target.value })}
                  placeholder="空格或顿号分隔多个词"
                  className="h-11 w-[260px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                条文号
                <input
                  value={draft.article}
                  onChange={(event) => setDraft({ ...draft, article: event.target.value })}
                  placeholder="如 第四十五条"
                  className="h-11 w-[160px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                法规
                <select
                  value={draft.law}
                  onChange={(event) => setDraft({ ...draft, law: event.target.value })}
                  className="h-11 min-w-[200px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  <option value="">全部法规</option>
                  {laws.map((item) => (
                    <option key={item.law_code} value={item.law_code}>
                      {item.law_name}
                    </option>
                  ))}
                </select>
              </label>
              <div className="flex items-center gap-3 pb-0.5">
                <button
                  type="button"
                  onClick={applyFilters}
                  className="primary-action h-11 px-5"
                >
                  检索
                </button>
                <button
                  type="button"
                  onClick={resetFilters}
                  className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                >
                  重置
                </button>
              </div>
            </div>

            {searchError ? (
              <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
                {searchError}
              </p>
            ) : null}

            {selected ? (
              <article className="mt-6 border border-line rounded-card shadow-card bg-surface px-5 py-5">
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <p className="font-mono text-xs text-ink-muted">
                      {selected.law_name} · {selected.corpus_version || "未标注语料版本"}
                    </p>
                    <h2 className="mt-1 font-serif text-xl text-ink">{selected.article_no}</h2>
                    <p className="mt-1 text-xs text-ink-muted">{selected.topic || "未标注要点"}</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelected(null)}
                    className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                  >
                    关闭
                  </button>
                </div>
                <p className="mt-4 whitespace-pre-line text-sm leading-7 text-ink">
                  {selected.content}
                </p>
                <div className="mt-4 flex flex-wrap items-center gap-4 border-t border-line pt-3 font-mono text-xs text-ink-muted">
                  <span>施行日期 {selected.effective_date || "—"}</span>
                  {selected.source_url ? (
                    <a
                      href={selected.source_url}
                      target="_blank"
                      rel="noreferrer"
                      className="underline underline-offset-4 hover:text-ink"
                    >
                      官方发布文本
                    </a>
                  ) : null}
                </div>
              </article>
            ) : null}

            <div className="mt-6 flex items-center justify-between border-b border-line pb-2">
              <h2 className="font-serif text-lg text-ink">条文</h2>
              <span className="font-mono text-xs text-ink-muted">共 {total} 条</span>
            </div>

            {loading ? (
              <p className="py-10 text-xs text-ink-muted">正在加载…</p>
            ) : items.length === 0 ? (
              <div className="py-14 text-center">
                <p className="text-sm text-ink">没有匹配的条文</p>
                <p className="mt-2 text-xs text-ink-muted">
                  尝试拆分关键词、只填条文号，或清空法规过滤后重试。
                </p>
              </div>
            ) : (
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="border-b border-line text-xs text-ink-muted">
                    <th className="py-2 pr-4 font-normal">法规</th>
                    <th className="py-2 pr-4 font-normal">条文号</th>
                    <th className="hidden py-2 pr-4 font-normal md:table-cell">要点</th>
                    <th className="py-2 font-normal">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((item) => (
                    <tr key={item.id} className="border-b border-line align-top">
                      <td className="py-3 pr-4 font-mono text-xs text-ink-muted">
                        {item.law_code}
                      </td>
                      <td className="py-3 pr-4 font-mono text-xs text-ink">{item.article_no}</td>
                      <td className="hidden py-3 pr-4 text-xs text-ink-muted md:table-cell">
                        {item.topic || "—"}
                      </td>
                      <td className="py-3">
                        <button
                          type="button"
                          onClick={() => setSelected(item)}
                          className="text-xs text-ink underline underline-offset-4 hover:text-accent"
                        >
                          查看
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}

            {items.length > 0 ? (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-xs text-ink-muted">
                <span className="font-mono">
                  共 {total} 条 · 每页 {PAGE_SIZE} 条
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
                  <span className="flex items-center gap-2 font-mono">
                    第 {pageIndex + 1} / {pageCount} 页
                    <span className="flex items-center gap-1 font-sans">
                      跳至
                      <input
                        value={searchJumpDraft}
                        onChange={(event) => setSearchJumpDraft(event.target.value)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter") jumpSearchPage();
                        }}
                        inputMode="numeric"
                        placeholder={String(pageIndex + 1)}
                        aria-label="跳转条文页码"
                        className="h-8 w-12 border border-line rounded-control bg-surface px-1 text-center font-mono text-xs text-ink outline-none focus:border-ink"
                      />
                      <button
                        type="button"
                        onClick={jumpSearchPage}
                        className="text-ink underline underline-offset-4"
                      >
                        跳转
                      </button>
                    </span>
                  </span>
                  <button
                    type="button"
                    onClick={() => setPageIndex((index) => index + 1)}
                    disabled={(pageIndex + 1) * PAGE_SIZE >= total}
                    className="text-ink underline underline-offset-4 disabled:text-ink-muted/40 disabled:no-underline"
                  >
                    下一页
                  </button>
                </div>
              </div>
            ) : null}
          </section>

          {canWrite ? (
            <>
            <section className="mt-8 border border-line rounded-card shadow-card bg-surface px-5 py-5">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2">
                <h2 className="font-serif text-lg text-ink">语料更新</h2>
                <span className="text-xs text-ink-muted">
                  提交 → 差异比对 → 影响规则提示 → 人工确认后应用
                </span>
              </div>
              <p className="mt-3 text-xs leading-5 text-ink-muted">
                粘贴整份法规语料 YAML（含 law_code、corpus_version 与 articles）。提交只生成待审更新单，
                不改动条文库；应用时按条文号增改删并重建检索索引，变更会写审计。
              </p>

              <div className="mt-4 flex flex-col gap-3">
                <textarea
                  value={updateYaml}
                  onChange={(event) => setUpdateYaml(event.target.value)}
                  rows={6}
                  placeholder={"law_code: PIPL\nlaw_name: 中华人民共和国个人信息保护法\ncorpus_version: 2026.12.2\narticles:\n  - article_no: 第四十五条\n    topic: 查阅、复制与可携带权\n    text: ……"}
                  className="w-full resize-y border border-line rounded-control bg-surface px-3 py-2 font-mono text-xs leading-5 text-ink outline-none focus:border-ink"
                />
                <div className="flex flex-wrap items-end gap-3">
                  <label className="flex flex-col gap-1 text-xs text-ink-muted">
                    备注
                    <input
                      value={updateNote}
                      onChange={(event) => setUpdateNote(event.target.value)}
                      maxLength={500}
                      placeholder="如：2026 年修订，来源全国人大官网"
                      className="h-11 w-[320px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                    />
                  </label>
                  {approvalGroups.length > 0 ? (
                    <label className="flex flex-col gap-1 text-xs text-ink-muted">
                      审批组
                      <select
                        value=""
                        onChange={(event) => {
                          const group = approvalGroups.find(
                            (item) => item.name === event.target.value,
                          );
                          if (group) setUpdateApprovers(group.members.join(", "));
                        }}
                        className="h-11 w-40 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                      >
                        <option value="">从审批组填入…</option>
                        {approvalGroups.map((group) => (
                          <option key={group.name} value={group.name}>
                            {group.name}（{group.members.length} 人）
                          </option>
                        ))}
                      </select>
                    </label>
                  ) : null}
                  <label className="flex flex-col gap-1 text-xs text-ink-muted">
                    会签人邮箱（可选；留空按租户配置带出）
                    <input
                      value={updateApprovers}
                      onChange={(event) => setUpdateApprovers(event.target.value)}
                      placeholder="approver1@example.com, approver2@example.com"
                      className="h-11 w-[320px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                    />
                  </label>
                  <label className="flex flex-col gap-1 text-xs text-ink-muted">
                    通过人数
                    <input
                      type="number"
                      min={1}
                      max={10}
                      value={updateThreshold}
                      onChange={(event) => setUpdateThreshold(event.target.value)}
                      placeholder="留空为全部通过"
                      className="h-11 w-28 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                    />
                  </label>
                  <button
                    type="button"
                    onClick={() => void submitCorpusUpdate()}
                    disabled={submitting}
                    className="primary-action h-11 px-6 disabled:opacity-40"
                  >
                    {submitting ? "正在比对…" : "提交更新单"}
                  </button>
                </div>
              </div>

              {updateError ? (
                <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
                  {updateError}
                </p>
              ) : null}
              {updateMessage ? (
                <p className="mt-4 border-l-2 border-ok pl-3 text-xs leading-5 text-ink">
                  {updateMessage}
                </p>
              ) : null}

              <div className="mt-6 border-t border-line pt-4">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs text-ink-muted">最近更新单</h3>
                  <span className="font-mono text-xs text-ink-muted">{updates.length} 条</span>
                </div>
                <p className="mt-1.5 max-w-[78ch] text-xs leading-5 text-ink-muted">
                  “影响规则”来自规则库的条文引用映射（按新增、变化、删除条文核对）；历史审查与整改的受影响情况、复查提示在对应更新单的“受影响历史工作”中按审查时引用快照匹配。两者口径不同、数量不一一对应。
                </p>
                {updates.length === 0 ? (
                  <p className="py-6 text-xs text-ink-muted">暂无更新单。</p>
                ) : (
                  <ul className="mt-3 flex flex-col gap-3">
                    {updates.map((item) => {
                      const qaCheck = qaChecks[item.id];
                      return (
                      <li key={item.id} className="border-l-2 border-line pl-3">
                        <div className="flex flex-wrap items-baseline gap-3">
                          <span className="font-mono text-xs text-ink">{item.law_code}</span>
                          <span className="font-mono text-xs text-ink-muted">
                            {item.previous_version || "未入库"} → {item.corpus_version}
                          </span>
                          <span
                            className={`text-xs ${
                              item.status === "pending"
                                ? "text-warn"
                                : item.status === "applied"
                                  ? "text-ok"
                                  : item.status === "rolled_back"
                                    ? "text-danger"
                                    : "text-ink-muted"
                            }`}
                          >
                            {UPDATE_STATUS_LABELS[item.status] ?? item.status}
                          </span>
                          <span className="font-mono text-xs text-ink-muted">
                            新增 {item.diff.added.length} · 变化 {item.diff.updated.length} · 删除{" "}
                            {item.diff.removed.length} · 未变 {item.diff.unchanged}
                          </span>
                        </div>
                        {item.affected_rules.length > 0 ? (
                          <p className="mt-1 text-xs leading-5 text-ink-muted">
                            影响规则：
                            {item.affected_rules
                              .map((rule) => `${rule.rule_id} ${rule.name}`)
                              .join("；")}
                          </p>
                        ) : item.diff.affected_rules_status === "unmapped" ? (
                          <p className="mt-1 text-xs leading-5 text-warn">
                            影响规则：暂未建立该法规的规则映射，不能视为零影响。
                          </p>
                        ) : item.diff.affected_rules_status === "no_match" ? (
                          <p className="mt-1 text-xs leading-5 text-ink-muted">
                            影响规则：已核对，无关联规则
                          </p>
                        ) : (
                          <p className="mt-1 text-xs leading-5 text-ink-muted">
                            影响规则：无（历史记录未记录核对状态）
                          </p>
                        )}
                        {item.diff.removed_references.length > 0 ? (
                          <p className="mt-1 text-xs leading-5 text-danger">
                            删除条文仍被规则引用：
                            {item.diff.removed_references
                              .map(
                                (rule) =>
                                  `${rule.rule_id} ${rule.name}（${rule.changed_articles.join("、")}）`,
                              )
                              .join("；")}
                          </p>
                        ) : item.diff.removed.length > 0 &&
                          item.diff.removed_references_status === "unmapped" ? (
                          <p className="mt-1 text-xs leading-5 text-warn">
                            删除条文规则引用：暂未建立该法规的规则映射，无法确认是否影响规则。
                          </p>
                        ) : null}
                        {item.diff.removed.length > 0 ? (
                          <div className="mt-1 flex flex-wrap items-center gap-3">
                            <button
                              type="button"
                              onClick={() => void checkQaReferences(item.id)}
                              disabled={qaCheckBusy === item.id}
                              className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                            >
                              {qaCheckBusy === item.id ? "检查中…" : "问答引用检查"}
                            </button>
                            {qaCheck ? (
                              qaCheck.qa_records > 0 ? (
                                <span className="text-xs text-warn">
                                  {`本租户 ${qaCheck.qa_records} 条问答仍引用：${qaCheck.article_nos.join("、")}`}
                                  {qaCheck.truncated ? "（仅扫描最近 5000 条）" : ""}
                                </span>
                              ) : (
                                <span className="text-xs text-ink-muted">
                                  {`本租户最近 ${qaCheck.scanned} 条问答未引用删除条文`}
                                </span>
                              )
                            ) : null}
                          </div>
                        ) : null}
                        {item.diff.updated.length > 0 || item.diff.removed.length > 0 ? (
                          <LawUpdateImpactPanel updateId={item.id} canWrite={canWrite} />
                        ) : null}
                        {item.note ? (
                          <p className="mt-1 text-xs leading-5 text-ink-muted">
                            备注：{item.note}
                          </p>
                        ) : null}
                        {item.approvers.length > 0 ? (
                          <p className="mt-1 text-xs leading-5 text-ink-muted">
                            {`会签 ${approvedCount(item)}/${item.approval_threshold}：`}
                            {item.approvals
                              .map(
                                (row) =>
                                  `${row.approver_email}（${DECISION_LABEL[row.decision] ?? row.decision}）`,
                              )
                              .join("；")}
                          </p>
                        ) : null}
                        {item.diff.updated.some(
                          (entry) =>
                            (entry.structured_diff?.changes?.length ?? 0) > 0 ||
                            (entry.content_diff && entry.content_diff.length > 0),
                        ) ? (
                          <details className="mt-2 text-xs text-ink-muted">
                            <summary className="cursor-pointer select-none">
                              正文差异预览（
                              {
                                item.diff.updated.filter(
                                  (entry) =>
                                    (entry.structured_diff?.changes?.length ?? 0) > 0 ||
                                    (entry.content_diff && entry.content_diff.length > 0),
                                ).length
                              }
                              {" 条）"}
                            </summary>
                            {item.diff.updated
                              .filter(
                                (entry) =>
                                  (entry.structured_diff?.changes?.length ?? 0) > 0 ||
                                  (entry.content_diff && entry.content_diff.length > 0),
                              )
                              .map((entry) => (
                                <div
                                  key={entry.article_no}
                                  className="mt-2 border-l border-line pl-2"
                                >
                                  <p className="font-mono text-ink">第 {entry.article_no} 条</p>
                                  {entry.structured_diff?.changes?.length ? (
                                    <LawStructuredDiffView diff={entry.structured_diff} />
                                  ) : (
                                    <pre className="mt-1 overflow-x-auto whitespace-pre-wrap font-mono leading-5">
                                      {(entry.content_diff ?? []).map((line, index) => (
                                        <span
                                          key={index}
                                          className={
                                            line.startsWith("+") && !line.startsWith("+++")
                                              ? "text-ok"
                                              : line.startsWith("-") && !line.startsWith("---")
                                                ? "text-danger"
                                                : "text-ink-muted"
                                          }
                                        >
                                          {line}
                                          {"\n"}
                                        </span>
                                      ))}
                                    </pre>
                                  )}
                                </div>
                              ))}
                          </details>
                        ) : null}
                        {item.status === "pending" ? (
                          <div className="mt-2 flex flex-wrap items-center gap-4">
                            {item.approvers.length > 0 &&
                            item.approvals.some(
                              (row) =>
                                row.approver_email === userEmail.toLowerCase() &&
                                row.decision === "pending",
                            ) ? (
                              <>
                                <button
                                  type="button"
                                  onClick={() => void decideCorpusUpdate(item, "approve")}
                                  disabled={updateBusy === item.id}
                                  className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                                >
                                  通过会签
                                </button>
                                <button
                                  type="button"
                                  onClick={() => void decideCorpusUpdate(item, "reject")}
                                  disabled={updateBusy === item.id}
                                  className="text-xs text-danger underline underline-offset-4 hover:text-ink disabled:opacity-40"
                                >
                                  驳回
                                </button>
                              </>
                            ) : null}
                            <button
                              type="button"
                              onClick={() => void applyCorpusUpdate(item)}
                              disabled={updateBusy === item.id || !canApply(item)}
                              className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                            >
                              应用
                            </button>
                            {!canApply(item) ? (
                              <span className="text-xs text-warn">会签未满</span>
                            ) : null}
                            <button
                              type="button"
                              onClick={() => void discardCorpusUpdate(item)}
                              disabled={updateBusy === item.id}
                              className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
                            >
                              弃用
                            </button>
                          </div>
                        ) : null}
                        {item.status === "applied" ? (
                          item.rollback_requested_at ? (
                            <div className="mt-2 flex flex-col gap-2">
                              <p className="text-xs leading-5 text-warn">
                                {`回滚会签 ${approvedRollbackCount(item)}/${item.approval_threshold}：`}
                                {item.rollback_approvals
                                  .map(
                                    (row) =>
                                      `${row.approver_email}（${DECISION_LABEL[row.decision] ?? row.decision}）`,
                                  )
                                  .join("；")}
                                {item.rollback_requested_by
                                  ? ` · 申请人 ${item.rollback_requested_by} · ${formatTime(item.rollback_requested_at)}`
                                  : ""}
                              </p>
                              <div className="flex flex-wrap items-center gap-4">
                                {item.rollback_approvals.some(
                                  (row) =>
                                    row.approver_email === userEmail.toLowerCase() &&
                                    row.decision === "pending",
                                ) ? (
                                  <>
                                    <button
                                      type="button"
                                      onClick={() => void decideRollback(item, "approve")}
                                      disabled={updateBusy === item.id}
                                      className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                                    >
                                      通过回滚会签
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => void decideRollback(item, "reject")}
                                      disabled={updateBusy === item.id}
                                      className="text-xs text-danger underline underline-offset-4 hover:text-ink disabled:opacity-40"
                                    >
                                      驳回回滚
                                    </button>
                                  </>
                                ) : null}
                                <button
                                  type="button"
                                  onClick={() => void cancelRollback(item)}
                                  disabled={updateBusy === item.id}
                                  className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
                                >
                                  撤回申请
                                </button>
                              </div>
                            </div>
                          ) : (
                            <div className="mt-2 flex items-center gap-4">
                              <button
                                type="button"
                                onClick={() => void rollbackCorpusUpdate(item)}
                                disabled={updateBusy === item.id}
                                className="text-xs text-danger underline underline-offset-4 hover:text-ink disabled:opacity-40"
                              >
                                {item.approvers.length > 0 ? "申请回滚（需会签）" : "回滚到此单应用前"}
                              </button>
                            </div>
                          )
                        ) : null}
                      </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </section>
            <section className="mt-8 border border-line rounded-card shadow-card bg-surface px-5 py-5">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2">
                <h2 className="font-serif text-lg text-ink">来源监听</h2>
                <span className="text-xs text-ink-muted">
                  定时抓取来源页 · 指纹变化后提醒人工确认
                </span>
              </div>
              <p className="mt-3 text-xs leading-5 text-ink-muted">
                登记官方发布页与检查间隔，后台按间隔抓取正文并比对指纹；只提示「是否变化」，
                不改动条文库。发现变化后请下载官方文本，走上方「语料更新」流程确认后生效。
              </p>

              <div className="mt-4 flex flex-wrap items-end gap-3">
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  法规代号
                  <input
                    value={sourceForm.law_code}
                    onChange={(event) =>
                      setSourceForm({ ...sourceForm, law_code: event.target.value })
                    }
                    className="h-11 w-[120px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                  />
                </label>
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  法规名称
                  <input
                    value={sourceForm.law_name}
                    onChange={(event) =>
                      setSourceForm({ ...sourceForm, law_name: event.target.value })
                    }
                    placeholder="选填"
                    className="h-11 w-[180px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                  />
                </label>
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  来源地址
                  <input
                    value={sourceForm.url}
                    onChange={(event) =>
                      setSourceForm({ ...sourceForm, url: event.target.value })
                    }
                    placeholder="https://www.gov.cn/…"
                    className="h-11 w-[320px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                  />
                </label>
                <label className="flex flex-col gap-1 text-xs text-ink-muted">
                  间隔（分钟）
                  <input
                    value={sourceForm.interval}
                    onChange={(event) =>
                      setSourceForm({ ...sourceForm, interval: event.target.value })
                    }
                    inputMode="numeric"
                    className="h-11 w-[120px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                  />
                </label>
                <button
                  type="button"
                  onClick={() => void addSource()}
                  disabled={sourceBusy === "create"}
                  className="primary-action h-11 px-6 disabled:opacity-40"
                >
                  {sourceBusy === "create" ? "正在登记…" : "登记来源"}
                </button>
              </div>

              {sourceError ? (
                <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
                  {sourceError}
                </p>
              ) : null}
              {sourceMessage ? (
                <p className="mt-4 border-l-2 border-ok pl-3 text-xs leading-5 text-ink">
                  {sourceMessage}
                </p>
              ) : null}

              <div className="mt-6 border-t border-line pt-4">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs text-ink-muted">已登记来源</h3>
                  <span className="font-mono text-xs text-ink-muted">{sources.length} 个</span>
                </div>
                {sources.length === 0 ? (
                  <p className="py-6 text-xs text-ink-muted">暂无监听来源。</p>
                ) : (
                  <ul className="mt-3 flex flex-col gap-3">
                    {sources.map((item) => {
                      const activeFilter = changeFilters[item.id] ?? "all";
                      const listedChanges = sourceChanges[item.id] ?? [];
                      const selectedIds = changeSelected[item.id] ?? [];
                      const pendingVisible = listedChanges.filter(
                        (change) => !change.acknowledged_at,
                      );
                      const allPendingSelected =
                        pendingVisible.length > 0 &&
                        pendingVisible.every((change) => selectedIds.includes(change.id));
                      // 分页派生值：页码按筛选后的总数夹在有效范围内
                      const changePage = changePages[item.id] ?? 0;
                      const changeTotal = changeTotals[item.id] ?? 0;
                      const changePageCount = Math.max(
                        1,
                        Math.ceil(changeTotal / CHANGE_PAGE_SIZE),
                      );
                      return (
                      <li key={item.id} className="border-l-2 border-line pl-3">
                        <div className="flex flex-wrap items-baseline gap-3">
                          <span className="font-mono text-xs text-ink">{item.law_code}</span>
                          <span className="text-xs text-ink">{item.law_name || "未命名来源"}</span>
                          <span
                            className={`text-xs ${
                              !item.enabled
                                ? "text-ink-muted"
                                : item.status === "changed"
                                  ? "text-warn"
                                  : item.status === "error"
                                    ? "text-danger"
                                    : "text-ok"
                            }`}
                          >
                            {item.enabled
                              ? (SOURCE_STATUS_LABELS[item.status] ?? item.status)
                              : "已停用"}
                          </span>
                          <span className="font-mono text-xs text-ink-muted">
                            间隔 {item.check_interval_minutes} 分钟
                          </span>
                          <span className="font-mono text-xs text-ink-muted">
                            最近检查 {formatTime(item.last_checked_at)}
                          </span>
                          {item.next_attempt_at ? (
                            <span className="font-mono text-xs text-ink-muted">
                              下次检查 {formatTime(item.next_attempt_at)}
                            </span>
                          ) : null}
                          {item.changed_sections.length > 0 ? (
                            <span className="text-xs text-warn">
                              受影响 {item.changed_sections.slice(0, 5).join("、")}
                              {item.changed_sections.length > 5
                                ? ` 等 ${item.changed_sections.length} 条`
                                : ""}
                            </span>
                          ) : item.status === "changed" && item.segment_count === 0 ? (
                            <span className="text-xs text-warn">
                              整页变化（未识别条文标题）
                            </span>
                          ) : null}
                          {item.consecutive_failures > 0 ? (
                            <span className="text-xs text-danger">
                              连续失败 {item.consecutive_failures} 次
                            </span>
                          ) : null}
                          {item.draft_update_id ? (
                            <span className="text-xs text-accent">
                              已自动生成待审更新单
                            </span>
                          ) : null}
                        </div>
                        <p className="mt-1 break-all font-mono text-xs text-ink-muted">
                          <a
                            href={item.url}
                            target="_blank"
                            rel="noreferrer"
                            className="underline underline-offset-4 hover:text-ink"
                          >
                            {item.url}
                          </a>
                        </p>
                        {item.error ? (
                          <p className="mt-1 text-xs leading-5 text-danger">
                            最近错误：{item.error}
                          </p>
                        ) : null}
                        <div className="mt-2 flex flex-wrap items-center gap-4">
                          <button
                            type="button"
                            onClick={() => void runSourceCheck(item)}
                            disabled={sourceBusy === item.id}
                            className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                          >
                            立即检查
                          </button>
                          {item.status === "changed" ? (
                            <button
                              type="button"
                              onClick={() => void ackSource(item)}
                              disabled={sourceBusy === item.id}
                              className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                            >
                              确认已阅
                            </button>
                          ) : null}
                          <button
                            type="button"
                            onClick={() => void toggleSource(item)}
                            disabled={sourceBusy === item.id}
                            className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
                          >
                            {item.enabled ? "停用" : "启用"}
                          </button>
                          <button
                            type="button"
                            onClick={() => void toggleSourceChanges(item)}
                            className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                          >
                            {sourceChanges[item.id] ? "收起变化历史" : "变化历史"}
                          </button>
                        </div>
                        {sourceChanges[item.id] ? (
                          <div className="mt-2 border-t border-line pt-2">
                            <div className="flex flex-wrap items-center gap-3 text-xs">
                              {CHANGE_FILTERS.map((option) => (
                                <button
                                  key={option.key}
                                  type="button"
                                  onClick={() => switchSourceChangeFilter(item, option.key)}
                                  className={
                                    activeFilter === option.key
                                      ? "text-ink underline underline-offset-4"
                                      : "text-ink-muted underline underline-offset-4 hover:text-ink"
                                  }
                                >
                                  {option.label}
                                </button>
                              ))}
                              <span className="text-ink-muted">
                                待确认 {changePending[item.id] ?? 0} 条
                              </span>
                              <span className="text-ink-muted">
                                筛选结果 {changeTotal} 条
                              </span>
                            </div>
                            <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-ink-muted">
                              <label className="flex items-center gap-1">
                                起始
                                <input
                                  type="date"
                                  value={changeSince[item.id] ?? ""}
                                  onChange={(event) =>
                                    applyChangeWindow(item, "since", event.target.value)
                                  }
                                  className="h-8 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                                />
                              </label>
                              <label className="flex items-center gap-1">
                                截止
                                <input
                                  type="date"
                                  value={changeUntil[item.id] ?? ""}
                                  onChange={(event) =>
                                    applyChangeWindow(item, "until", event.target.value)
                                  }
                                  className="h-8 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                                />
                              </label>
                              {changeSince[item.id] || changeUntil[item.id] ? (
                                <button
                                  type="button"
                                  onClick={() => applyChangeWindow(item, "clear")}
                                  className="underline underline-offset-4 hover:text-ink"
                                >
                                  清空时间
                                </button>
                              ) : null}
                              {(changePending[item.id] ?? 0) > 0 ? (
                                <button
                                  type="button"
                                  onClick={() => void ackAllChanges(item)}
                                  disabled={sourceBusy === item.id}
                                  className="text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                                >
                                  {sourceBusy === item.id
                                    ? "正在确认…"
                                    : `确认全部待确认（${changePending[item.id]}）`}
                                </button>
                              ) : null}
                              {pendingVisible.length > 0 ? (
                                <>
                                  <label className="flex items-center gap-1">
                                    <input
                                      type="checkbox"
                                      checked={allPendingSelected}
                                      onChange={() => toggleSelectAllPending(item, listedChanges)}
                                      className="h-3 w-3 accent-ink"
                                    />
                                    全选本页待确认
                                  </label>
                                  <button
                                    type="button"
                                    onClick={() => void ackSelectedChanges(item)}
                                    disabled={selectedIds.length === 0 || sourceBusy === item.id}
                                    className="text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                                  >
                                    {sourceBusy === item.id
                                      ? "正在确认…"
                                      : `确认所选（${selectedIds.length}）`}
                                  </button>
                                </>
                              ) : null}
                            </div>
                            {listedChanges.length === 0 ? (
                              <p className="mt-2 text-xs text-ink-muted">
                                {CHANGE_EMPTY_TEXT[activeFilter]}
                              </p>
                            ) : (
                              <ul className="mt-2 flex flex-col gap-2">
                              {listedChanges.map((change) => (
                                <li
                                  key={change.id}
                                  className="flex flex-col gap-1 text-xs text-ink-muted"
                                >
                                <div className="flex flex-wrap items-baseline gap-2">
                                  {change.acknowledged_at ? (
                                    <span aria-hidden className="inline-block h-3 w-3" />
                                  ) : (
                                    <input
                                      type="checkbox"
                                      checked={selectedIds.includes(change.id)}
                                      onChange={() => toggleChangeSelected(item, change.id)}
                                      aria-label="选择该条变化"
                                      className="h-3 w-3 accent-ink"
                                    />
                                  )}
                                  <span className="font-mono">
                                    {formatTime(change.detected_at)}
                                  </span>
                                  <span className={change.acknowledged_at ? "text-ok" : "text-warn"}>
                                    {change.acknowledged_at ? "已确认" : "待确认"}
                                  </span>
                                  <span>
                                    {change.changed_sections.length > 0
                                      ? `受影响 ${change.changed_sections.slice(0, 5).join("、")}${
                                          change.changed_sections.length > 5
                                            ? ` 等 ${change.changed_sections.length} 条`
                                            : ""
                                        }`
                                      : "整页变化（未识别条文标题）"}
                                  </span>
                                  <span className="font-mono">
                                    {change.trigger === "manual" ? "人工触发" : "定时巡检"}
                                  </span>
                                  {change.acknowledged_by ? (
                                    <span>确认人 {change.acknowledged_by}</span>
                                  ) : null}
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setChangeDiffOpen((prev) => ({
                                        ...prev,
                                        [change.id]: !prev[change.id],
                                      }))
                                    }
                                    className="underline underline-offset-4 hover:text-ink"
                                  >
                                    {changeDiffOpen[change.id] ? "收起差异" : "查看差异"}
                                  </button>
                                </div>
                                {changeDiffOpen[change.id] ? (
                                  <LawSourceDiffView diff={change.diff} />
                                ) : null}
                                </li>
                              ))}
                              </ul>
                            )}
                            {changePageCount > 1 ? (
                              <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-ink-muted">
                                <button
                                  type="button"
                                  disabled={changePage <= 0}
                                  onClick={() =>
                                    void loadSourceChanges(
                                      item,
                                      activeFilter,
                                      undefined,
                                      undefined,
                                      changePage - 1,
                                    )
                                  }
                                  className="underline underline-offset-4 hover:text-ink disabled:opacity-40"
                                >
                                  上一页
                                </button>
                                <span className="flex items-center gap-2 font-mono">
                                  第 {changePage + 1} / {changePageCount} 页 · 共 {changeTotal} 条
                                  <span className="flex items-center gap-1 font-sans">
                                    跳至
                                    <input
                                      value={changeJumps[item.id] ?? ""}
                                      onChange={(event) =>
                                        setChangeJumps((prev) => ({
                                          ...prev,
                                          [item.id]: event.target.value,
                                        }))
                                      }
                                      onKeyDown={(event) => {
                                        if (event.key === "Enter") {
                                          jumpChangePage(item, activeFilter, changePageCount);
                                        }
                                      }}
                                      inputMode="numeric"
                                      placeholder={String(changePage + 1)}
                                      aria-label="跳转变化历史页码"
                                      className="h-7 w-12 border border-line rounded-control bg-surface px-1 text-center font-mono text-xs text-ink outline-none focus:border-ink"
                                    />
                                    <button
                                      type="button"
                                      onClick={() =>
                                        jumpChangePage(item, activeFilter, changePageCount)
                                      }
                                      className="underline underline-offset-4 hover:text-ink"
                                    >
                                      跳转
                                    </button>
                                  </span>
                                </span>
                                <button
                                  type="button"
                                  disabled={changePage + 1 >= changePageCount}
                                  onClick={() =>
                                    void loadSourceChanges(
                                      item,
                                      activeFilter,
                                      undefined,
                                      undefined,
                                      changePage + 1,
                                    )
                                  }
                                  className="underline underline-offset-4 hover:text-ink disabled:opacity-40"
                                >
                                  下一页
                                </button>
                              </div>
                            ) : null}
                          </div>
                        ) : null}
                      </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            </section>
            </>
          ) : null}
        </>
      )}
    </AppShell>
  );
}
