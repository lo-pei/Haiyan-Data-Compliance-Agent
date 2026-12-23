"use client";

import { useCallback, useEffect, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  exportAuditLogs,
  getUser,
  listAuditEvents,
  listAuditLogs,
} from "@/lib/api";
import type { AuditLogItem } from "@/lib/types";

const PAGE_SIZE = 20;
// 与后端 audit 导出上限保持一致：超出部分会被截断
const EXPORT_LIMIT = 5000;

const EVENT_OPTIONS = [
  { value: "", label: "全部事件" },
  { value: "login_success", label: "登录成功" },
  { value: "login_failed", label: "登录失败" },
  { value: "account_locked", label: "账号锁定" },
  { value: "account_unlocked", label: "账号解锁" },
  { value: "logout", label: "登出" },
  { value: "token_revoked", label: "令牌吊销" },
  { value: "document_uploaded", label: "文档上传" },
  { value: "document_content_viewed", label: "文档正文查看" },
  { value: "review_viewed", label: "审查详情查看" },
  { value: "review_created", label: "审查发起" },
  { value: "finding_decided", label: "复核决策" },
  { value: "findings_decided_batch", label: "批量复核" },
  { value: "reviews_batch_created", label: "批量发起审查" },
  { value: "review_retried", label: "审查重试" },
  { value: "finding_decision_restored", label: "复核历史恢复" },
  { value: "finding_decisions_restored_batch", label: "复核历史批量恢复" },
  { value: "settings_updated", label: "平台设置更新" },
  { value: "report_exported", label: "报告导出" },
  { value: "data_source_created", label: "数据源创建" },
  { value: "data_fields_imported", label: "字段导入" },
  { value: "data_field_reclassified", label: "分级确认" },
  { value: "data_source_synced", label: "数据源同步" },
  { value: "data_source_sync_failed", label: "数据源同步失败" },
  { value: "data_fields_reclassified_batch", label: "批量分级" },
  { value: "data_fields_exported", label: "分级台账导出" },
  { value: "data_map_exported", label: "数据地图导出" },
  { value: "classification_matrix_updated", label: "分级矩阵切换" },
  { value: "classification_rules_restored", label: "规则版本恢复" },
  { value: "data_source_alert_acked", label: "告警确认" },
  { value: "data_source_alert_silenced", label: "告警静默" },
  { value: "audit_logs_read", label: "审计查询" },
  { value: "audit_logs_exported", label: "审计导出" },
  { value: "reviews_purged", label: "审查留存清理" },
  { value: "review_archives_purged", label: "审查归档清理" },
  { value: "audit_logs_purged", label: "审计留存清理" },
  { value: "law_question_answered", label: "法规问答" },
  { value: "law_qa_feedback_recorded", label: "法规问答反馈" },
  { value: "law_qa_record_deleted", label: "法规问答记录删除" },
  { value: "law_qa_report_exported", label: "法规问答记录导出" },
  { value: "law_qa_records_purged", label: "法规问答留存清理" },
  { value: "dpia_created", label: "DPIA 评估" },
  { value: "dpia_report_exported", label: "DPIA 报告导出" },
  { value: "cross_border_created", label: "出境评估" },
  { value: "cross_border_report_exported", label: "出境评估报告导出" },
  { value: "incident_created", label: "安全事件登记" },
  { value: "incident_updated", label: "安全事件更新" },
  { value: "incident_notified", label: "安全事件通知" },
  { value: "incident_template_test_sent", label: "事件通知模板测试" },
  { value: "remediation_template_test_sent", label: "整改模板测试发送" },
  { value: "incident_report_exported", label: "事件报告导出" },
  { value: "remediation_task_created", label: "整改任务创建" },
  { value: "remediation_task_transitioned", label: "整改任务流转" },
  { value: "remediation_task_updated", label: "整改任务调整" },
  { value: "remediation_task_batch_transferred", label: "整改任务批量转派" },
  { value: "remediation_task_reminded", label: "整改任务提醒" },
  { value: "remediation_task_escalated", label: "整改任务超期升级" },
  { value: "remediation_task_notified", label: "整改任务通知推送" },
  { value: "remediation_task_notify_failed", label: "整改任务通知失败" },
  { value: "remediation_tasks_exported", label: "整改任务导出" },
  { value: "remediation_attachment_uploaded", label: "整改附件上传" },
  { value: "remediation_attachment_deleted", label: "整改附件删除" },
  { value: "alert_delivery_retried", label: "通知投递重试" },
  { value: "alert_deliveries_retried", label: "通知投递批量重试" },
  { value: "law_corpus_update_created", label: "语料更新提交" },
  { value: "law_corpus_update_applied", label: "语料更新应用" },
  { value: "law_corpus_update_discarded", label: "语料更新弃用" },
  { value: "law_corpus_update_approved", label: "语料更新会签通过" },
  { value: "law_corpus_update_rejected", label: "语料更新会签驳回" },
  { value: "law_corpus_update_rolled_back", label: "语料更新回滚" },
  { value: "law_corpus_update_rollback_cancelled", label: "语料回滚申请撤回" },
  { value: "law_source_created", label: "法规来源登记" },
  { value: "law_source_updated", label: "法规来源更新" },
  { value: "law_source_changed", label: "法规来源变化" },
  { value: "law_source_check_failed", label: "法规来源抓取失败" },
  { value: "law_source_acknowledged", label: "法规来源确认" },
  { value: "law_source_changes_acknowledged", label: "来源变化批量确认" },
  { value: "law_source_draft_created", label: "来源变化自动建单" },
  { value: "law_source_draft_merged", label: "来源变化草稿合并" },
  { value: "product_review_created", label: "产品审查发起" },
  { value: "product_reviewer_triggered", label: "产品复核触发" },
  { value: "product_reviewer_note_acknowledged", label: "产品复核意见已处理" },
  { value: "product_reviewer_notes_acknowledged", label: "产品复核意见批量已处理" },
  { value: "product_reviewer_notes_ignored", label: "产品复核意见批量忽略" },
  { value: "product_review_retried", label: "产品审查重试" },
  { value: "product_review_exported", label: "产品审查报告导出" },
  { value: "api_key_created", label: "开放接口 Key 签发" },
  { value: "api_key_limits_updated", label: "开放接口 Key 限额调整" },
  { value: "api_key_revoked", label: "开放接口 Key 吊销" },
  { value: "open_api_request_logs_read", label: "开放接口流水查询" },
  { value: "open_api_request_logs_exported", label: "开放接口流水导出" },
  { value: "knowledge_base_created", label: "知识库创建" },
  { value: "knowledge_base_updated", label: "知识库更新" },
  { value: "knowledge_base_deleted", label: "知识库删除" },
  { value: "knowledge_note_created", label: "知识库笔记创建" },
  { value: "knowledge_note_updated", label: "知识库笔记更新" },
  { value: "knowledge_note_deleted", label: "知识库笔记删除" },
  { value: "knowledge_note_imported", label: "知识库笔记导入" },
  { value: "knowledge_note_restored", label: "知识库历史恢复" },
  { value: "knowledge_question_answered", label: "知识库问答" },
] as const;

const EVENT_LABEL: Record<string, string> = Object.fromEntries(
  EVENT_OPTIONS.filter((option) => option.value).map((option) => [option.value, option.label]),
);

const EVENT_COLOR: Record<string, string> = {
  login_success: "text-ok",
  login_failed: "text-danger",
  account_locked: "text-danger",
  account_unlocked: "text-ok",
  logout: "text-ink-muted",
  token_revoked: "text-warn",
  document_uploaded: "text-ink",
  document_content_viewed: "text-ink-muted",
  review_viewed: "text-ink-muted",
  review_created: "text-ink",
  finding_decided: "text-accent",
  findings_decided_batch: "text-accent",
  reviews_batch_created: "text-ink",
  review_retried: "text-warn",
  finding_decision_restored: "text-accent",
  finding_decisions_restored_batch: "text-accent",
  settings_updated: "text-accent",
  report_exported: "text-accent",
  data_source_created: "text-ink",
  data_fields_imported: "text-ink",
  data_field_reclassified: "text-warn",
  data_source_synced: "text-accent",
  data_source_sync_failed: "text-danger",
  data_fields_reclassified_batch: "text-warn",
  data_fields_exported: "text-accent",
  data_map_exported: "text-accent",
  classification_matrix_updated: "text-accent",
  classification_rules_restored: "text-accent",
  data_source_alert_acked: "text-warn",
  data_source_alert_silenced: "text-ink-muted",
  audit_logs_read: "text-ink-muted",
  audit_logs_exported: "text-warn",
  reviews_purged: "text-danger",
  review_archives_purged: "text-ink-muted",
  audit_logs_purged: "text-danger",
  law_question_answered: "text-accent",
  law_qa_feedback_recorded: "text-ink-muted",
  law_qa_record_deleted: "text-warn",
  law_qa_report_exported: "text-accent",
  law_qa_records_purged: "text-ink-muted",
  dpia_created: "text-accent",
  dpia_report_exported: "text-accent",
  cross_border_created: "text-accent",
  cross_border_report_exported: "text-accent",
  incident_created: "text-danger",
  incident_updated: "text-warn",
  incident_notified: "text-accent",
  incident_template_test_sent: "text-ink-muted",
  remediation_template_test_sent: "text-ink-muted",
  incident_report_exported: "text-accent",
  remediation_task_created: "text-accent",
  remediation_task_transitioned: "text-warn",
  remediation_task_updated: "text-warn",
  remediation_task_batch_transferred: "text-warn",
  remediation_task_reminded: "text-warn",
  remediation_task_escalated: "text-danger",
  remediation_task_notified: "text-accent",
  remediation_task_notify_failed: "text-danger",
  remediation_tasks_exported: "text-ink-muted",
  remediation_attachment_uploaded: "text-ink",
  remediation_attachment_deleted: "text-warn",
  alert_delivery_retried: "text-warn",
  alert_deliveries_retried: "text-warn",
  law_corpus_update_created: "text-accent",
  law_corpus_update_applied: "text-warn",
  law_corpus_update_discarded: "text-ink-muted",
  law_corpus_update_approved: "text-ok",
  law_corpus_update_rejected: "text-danger",
  law_corpus_update_rolled_back: "text-danger",
  law_corpus_update_rollback_cancelled: "text-ink-muted",
  law_source_created: "text-ink",
  law_source_updated: "text-ink-muted",
  law_source_changed: "text-warn",
  law_source_check_failed: "text-danger",
  law_source_acknowledged: "text-ok",
  law_source_changes_acknowledged: "text-ok",
  law_source_draft_created: "text-accent",
  law_source_draft_merged: "text-ink-muted",
  product_review_created: "text-accent",
  product_reviewer_triggered: "text-accent",
  product_reviewer_note_acknowledged: "text-ok",
  product_reviewer_notes_acknowledged: "text-ok",
  product_reviewer_notes_ignored: "text-warn",
  product_review_retried: "text-warn",
  product_review_exported: "text-accent",
  api_key_created: "text-accent",
  api_key_limits_updated: "text-warn",
  api_key_revoked: "text-danger",
  open_api_request_logs_read: "text-ink-muted",
  open_api_request_logs_exported: "text-warn",
  knowledge_base_created: "text-accent",
  knowledge_base_updated: "text-accent",
  knowledge_base_deleted: "text-danger",
  knowledge_note_created: "text-ink",
  knowledge_note_updated: "text-accent",
  knowledge_note_deleted: "text-danger",
  knowledge_note_imported: "text-accent",
  knowledge_note_restored: "text-accent",
  knowledge_question_answered: "text-accent",
};

const AUDIT_ROLES = ["platform_admin", "tenant_admin", "auditor"];

type Filters = {
  event: string;
  actorEmail: string;
  ip: string;
  traceId: string;
  since: string;
  until: string;
};

const EMPTY_FILTERS: Filters = {
  event: "",
  actorEmail: "",
  ip: "",
  traceId: "",
  since: "",
  until: "",
};

function formatTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

/** 日期输入控件的值：按本地时区格式化为 YYYY-MM-DD。 */
function dateInputValue(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

/** 从地址栏读取筛选与页码；非法值回落默认，保证分享/刷新后检索条件可还原。 */
function readAuditListState(): { filters: Filters; page: number } {
  if (typeof window === "undefined") {
    return { filters: EMPTY_FILTERS, page: 0 };
  }
  const params = new URLSearchParams(window.location.search);
  const rawPage = Number.parseInt(params.get("page") ?? "1", 10);
  const page = Number.isInteger(rawPage) && rawPage >= 1 ? rawPage - 1 : 0;
  const event = (params.get("event") ?? "").trim();
  const date = (value: string | null): string => {
    const text = (value ?? "").trim();
    if (!DATE_PATTERN.test(text)) return "";
    const parsed = new Date(`${text}T00:00:00`);
    if (Number.isNaN(parsed.getTime())) return "";
    const normalized = `${parsed.getFullYear()}-${String(parsed.getMonth() + 1).padStart(
      2,
      "0",
    )}-${String(parsed.getDate()).padStart(2, "0")}`;
    return normalized === text ? text : "";
  };
  return {
    page,
    filters: {
      // 事件清单改为后端枚举后此处无法对照白名单：只校验形态，未知事件由后端按 0 条返回
      event: /^[a-z0-9_]{1,64}$/.test(event) ? event : "",
      actorEmail: (params.get("actor") ?? "").trim().slice(0, 255),
      ip: (params.get("ip") ?? "").trim().slice(0, 64),
      traceId: (params.get("trace") ?? "").trim().slice(0, 64),
      since: date(params.get("since")),
      until: date(params.get("until")),
    },
  };
}

function summarize(detail: Record<string, unknown>): string {
  const entries = Object.entries(detail ?? {});
  if (entries.length === 0) return "—";
  return entries.map(([key, value]) => `${key}=${String(value)}`).join(" · ");
}

export default function AuditPage() {
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [items, setItems] = useState<AuditLogItem[]>([]);
  const [total, setTotal] = useState(0);
  const [pageIndex, setPageIndex] = useState(0);
  // 页码跳转输入草稿：跳转后清空，占位符显示当前页
  const [pageJumpDraft, setPageJumpDraft] = useState("");
  const [draft, setDraft] = useState<Filters>(EMPTY_FILTERS);
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  // 地址栏恢复完成前不发请求，避免先拉默认视图再纠正
  const [listRestored, setListRestored] = useState(false);
  // 事件下拉：后端枚举 + 已知中文标签；加载失败时保留内置清单
  const [eventChoices, setEventChoices] = useState<{ value: string; label: string }[]>(
    () => EVENT_OPTIONS.map((option) => ({ value: option.value, label: option.label })),
  );

  useEffect(() => {
    const user = getUser();
    setAllowed(
      Boolean(
        user && (user.is_superuser || user.roles.some((role) => AUDIT_ROLES.includes(role))),
      ),
    );
  }, []);

  useEffect(() => {
    if (!allowed) return;
    void listAuditEvents()
      .then((rows) => {
        const options = rows
          .map((row) => ({
            value: row.event,
            label: EVENT_LABEL[row.event] ?? row.event,
          }))
          .sort((left, right) => left.label.localeCompare(right.label, "zh-CN"));
        setEventChoices([{ value: "", label: "全部事件" }, ...options]);
      })
      .catch(() => undefined);
  }, [allowed]);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const page = await listAuditLogs({
        event: filters.event || undefined,
        actorEmail: filters.actorEmail.trim() || undefined,
        ip: filters.ip.trim() || undefined,
        traceId: filters.traceId.trim() || undefined,
        since: filters.since ? `${filters.since}T00:00:00` : undefined,
        until: filters.until ? `${filters.until}T23:59:59` : undefined,
        limit: PAGE_SIZE,
        offset: pageIndex * PAGE_SIZE,
      });
      setItems(page.items);
      setTotal(page.total);
      setError("");
      // 地址栏带来的页码可能越界：钳制到最后一页（无记录时回第 1 页）
      const lastPage = Math.max(0, Math.ceil(page.total / PAGE_SIZE) - 1);
      if (pageIndex > lastPage) setPageIndex(lastPage);
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setAllowed(false);
      } else {
        setError(err instanceof ApiError ? err.message : "加载审计日志失败");
      }
    } finally {
      setLoading(false);
    }
  }, [filters, pageIndex]);

  useEffect(() => {
    const state = readAuditListState();
    setDraft(state.filters);
    setFilters(state.filters);
    setPageIndex(state.page);
    setListRestored(true);
  }, []);

  useEffect(() => {
    if (!listRestored) return;
    const params = new URLSearchParams();
    if (filters.event) params.set("event", filters.event);
    if (filters.actorEmail.trim()) params.set("actor", filters.actorEmail.trim());
    if (filters.ip.trim()) params.set("ip", filters.ip.trim());
    if (filters.traceId.trim()) params.set("trace", filters.traceId.trim());
    if (filters.since) params.set("since", filters.since);
    if (filters.until) params.set("until", filters.until);
    if (pageIndex > 0) params.set("page", String(pageIndex + 1));
    const query = params.toString();
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}${query ? `?${query}` : ""}`,
    );
  }, [listRestored, filters, pageIndex]);

  useEffect(() => {
    if (allowed && listRestored) void refresh();
  }, [allowed, listRestored, refresh]);

  function applyFilters() {
    setNotice("");
    setPageIndex(0);
    setFilters(draft);
  }

  function resetFilters() {
    setNotice("");
    setDraft(EMPTY_FILTERS);
    setPageIndex(0);
    setFilters(EMPTY_FILTERS);
  }

  /** 日期快捷区间：按本地自然日（含今天）填入草稿，点「查询」后生效。 */
  function applyQuickRange(days: number) {
    const today = new Date();
    const start = new Date(
      today.getFullYear(),
      today.getMonth(),
      today.getDate() - (days - 1),
    );
    setDraft((current) => ({
      ...current,
      since: dateInputValue(start),
      until: dateInputValue(today),
    }));
  }

  function clearDateRange() {
    setDraft((current) => ({ ...current, since: "", until: "" }));
  }

  async function exportCsv() {
    setExporting(true);
    setError("");
    setNotice("");
    try {
      await exportAuditLogs({
        event: filters.event || undefined,
        actorEmail: filters.actorEmail.trim() || undefined,
        ip: filters.ip.trim() || undefined,
        traceId: filters.traceId.trim() || undefined,
        since: filters.since ? `${filters.since}T00:00:00` : undefined,
        until: filters.until ? `${filters.until}T23:59:59` : undefined,
      });
      if (total > EXPORT_LIMIT) {
        setNotice(
          `当前筛选共 ${total} 条，CSV 仅包含最近 ${EXPORT_LIMIT} 条；请缩小时间范围后分批导出。`,
        );
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导出失败，请稍后重试");
    } finally {
      setExporting(false);
    }
  }

  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));

  /** 页码跳转：按 1 起解析，空/非数字不动作，越界钳到首/末页，跳转后清空输入。 */
  function jumpToPage() {
    const target = Number.parseInt(pageJumpDraft, 10);
    if (Number.isNaN(target)) return;
    setPageIndex(Math.min(Math.max(target, 1), pageCount) - 1);
    setPageJumpDraft("");
  }

  return (
    <AppShell active="audit">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-2xl text-ink">审计日志</h1>
        </div>
        <div className="font-mono text-xs text-ink-muted">共 {total} 条流水</div>
      </div>

      {allowed === false ? (
        <div className="mt-10 border border-line rounded-card shadow-card bg-surface px-6 py-12 text-center">
          <p className="text-sm text-ink">当前角色无权查看审计日志</p>
          <p className="mt-2 text-xs text-ink-muted">
            审计日志仅对租户管理员与只读审计员开放，请联系管理员调整角色。
          </p>
        </div>
      ) : (
        <>
          <section className="mt-8 flex flex-wrap items-end gap-4 border border-line rounded-card shadow-card bg-surface px-5 py-4">
            <label className="flex flex-col gap-1 text-xs text-ink-muted">
              事件
              <select
                value={draft.event}
                onChange={(event) => setDraft({ ...draft, event: event.target.value })}
                className="h-9 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
              >
                {eventChoices.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex flex-col gap-1 text-xs text-ink-muted">
              操作者邮箱
              <input
                type="email"
                value={draft.actorEmail}
                onChange={(event) => setDraft({ ...draft, actorEmail: event.target.value })}
                placeholder="完整邮箱"
                className="h-9 w-[220px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
              />
            </label>
            <label className="flex flex-col gap-1 text-xs text-ink-muted">
              IP
              <input
                type="text"
                value={draft.ip}
                onChange={(event) => setDraft({ ...draft, ip: event.target.value })}
                placeholder="完整 IP"
                className="h-9 w-[160px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
              />
            </label>
            <label className="flex flex-col gap-1 text-xs text-ink-muted">
              追踪 ID
              <input
                type="text"
                value={draft.traceId}
                onChange={(event) => setDraft({ ...draft, traceId: event.target.value })}
                placeholder="响应头 X-Trace-Id"
                className="h-9 w-[260px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
              />
            </label>
            <label className="flex flex-col gap-1 text-xs text-ink-muted">
              起始日期
              <input
                type="date"
                value={draft.since}
                onChange={(event) => setDraft({ ...draft, since: event.target.value })}
                className="h-9 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
              />
            </label>
            <label className="flex flex-col gap-1 text-xs text-ink-muted">
              截止日期
              <input
                type="date"
                value={draft.until}
                onChange={(event) => setDraft({ ...draft, until: event.target.value })}
                className="h-9 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
              />
            </label>
            <div className="flex items-center gap-3 pb-2 text-xs">
              {[
                { days: 7, label: "近 7 天" },
                { days: 30, label: "近 30 天" },
                { days: 90, label: "近 90 天" },
              ].map((option) => (
                <button
                  key={option.days}
                  type="button"
                  onClick={() => applyQuickRange(option.days)}
                  title="填入起始与截止日期草稿，点「查询」后生效"
                  className="text-ink-muted underline underline-offset-4 hover:text-ink"
                >
                  {option.label}
                </button>
              ))}
              <button
                type="button"
                onClick={clearDateRange}
                title="仅清除日期草稿，点「查询」后生效"
                className="text-ink-muted underline underline-offset-4 hover:text-ink"
              >
                清除日期
              </button>
            </div>
            <div className="flex items-center gap-3 pb-0.5">
              <button
                type="button"
                onClick={applyFilters}
                className="h-9 border border-ink px-4 text-xs text-ink transition-colors duration-150 hover:bg-ink hover:text-paper"
              >
                查询
              </button>
              <button
                type="button"
                onClick={resetFilters}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
              >
                重置
              </button>
              <button
                type="button"
                onClick={() => void exportCsv()}
                disabled={exporting}
                className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40"
              >
                {exporting ? "正在导出…" : "导出 CSV"}
              </button>
            </div>
          </section>

          {error ? (
            <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
              {error}
            </p>
          ) : null}
          {notice ? (
            <p role="status" className="mt-2 border-l-2 border-warn pl-3 text-xs text-warn">
              {notice}
            </p>
          ) : null}

          <section className="mt-8">
            <div className="flex items-center justify-between border-b border-line pb-2">
              <h2 className="text-sm text-ink">安全事件</h2>
              <span className="text-xs text-ink-muted">按发生时间倒序</span>
            </div>

            {loading ? (
              <p className="py-10 text-xs text-ink-muted">正在加载…</p>
            ) : items.length === 0 ? (
              <div className="py-14 text-center">
                <p className="text-sm text-ink">没有匹配的审计流水</p>
                <p className="mt-2 text-xs text-ink-muted">
                  调整事件或时间范围后重试；流水由登录、登出等操作自动产生。
                </p>
              </div>
            ) : (
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="border-b border-line text-xs uppercase tracking-wider text-ink-muted">
                    <th className="hidden py-2 pr-4 font-normal lg:table-cell">时间</th>
                    <th className="py-2 pr-4 font-normal">事件</th>
                    <th className="py-2 pr-4 font-normal">操作者</th>
                    <th className="hidden py-2 pr-4 font-normal sm:table-cell">IP</th>
                    <th className="hidden py-2 font-normal xl:table-cell">详情</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((item) => (
                    <tr key={item.id} className="border-b border-line align-top">
                      <td className="hidden py-3 pr-4 font-mono text-xs text-ink-muted lg:table-cell">
                        {formatTime(item.created_at)}
                      </td>
                      <td className="py-3 pr-4 text-xs">
                        <span className={EVENT_COLOR[item.event] ?? "text-ink"}>
                          {EVENT_LABEL[item.event] ?? item.event}
                        </span>
                        <span className="mt-0.5 block font-mono text-xs text-ink-muted lg:hidden">
                          {formatTime(item.created_at)}
                        </span>
                      </td>
                      <td className="py-3 pr-4">
                        <span className="block max-w-[28ch] truncate font-mono text-xs text-ink">
                          {item.actor_email || "—"}
                        </span>
                        {item.actor_id ? (
                          <span className="block max-w-[28ch] truncate font-mono text-xs text-ink-muted">
                            {item.actor_id}
                          </span>
                        ) : null}
                      </td>
                      <td className="hidden py-3 pr-4 font-mono text-xs text-ink-muted sm:table-cell">
                        {item.ip || "—"}
                      </td>
                      <td className="hidden py-3 font-mono text-xs text-ink-muted xl:table-cell">
                        <span
                          className="block max-w-[46ch] truncate"
                          title={summarize(item.detail)}
                        >
                          {summarize(item.detail)}
                        </span>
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
                        value={pageJumpDraft}
                        onChange={(event) => setPageJumpDraft(event.target.value)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter") jumpToPage();
                        }}
                        inputMode="numeric"
                        placeholder={String(pageIndex + 1)}
                        aria-label="跳转页码"
                        className="h-8 w-12 border border-line rounded-control bg-surface px-1 text-center font-mono text-xs text-ink outline-none focus:border-ink"
                      />
                      <button
                        type="button"
                        onClick={jumpToPage}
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
        </>
      )}
    </AppShell>
  );
}
