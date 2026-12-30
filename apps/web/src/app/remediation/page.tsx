"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import AppShell from "@/components/AppShell";
import RevisionCheckPanel from "@/components/RevisionCheckPanel";
import {
  ApiError,
  approveRemediationReopenRequest,
  batchTransferRemediationTasks,
  createRemediationTask,
  deleteRemediationAttachment,
  downloadRemediationAttachment,
  exportRemediationTasks,
  remediationAttachmentPreviewUrl,
  getAlertDelivery,
  getApprovalGroups,
  getRemediationStats,
  getRemediationTask,
  getUser,
  listAlertDeliveries,
  listRemediationTasks,
  rejectRemediationReopenRequest,
  retryAlertDelivery,
  transitionRemediationTask,
  updateRemediationTask,
  uploadRemediationAttachment,
} from "@/lib/api";
import type {
  AlertDelivery,
  AlertDeliveryDetail,
  ApprovalGroup,
  RemediationStats,
  RemediationTask,
} from "@/lib/types";

const PAGE_SIZE = 10;
const PAGE_SIZES = [10, 20, 50];
const WORKFLOW_ROLES = ["platform_admin", "tenant_admin", "reviewer", "auditor", "submitter"];
const STATUS_LABEL: Record<string, string> = {
  open: "待处理",
  in_progress: "整改中",
  pending_review: "待复验",
  verified: "已复验",
  closed: "已关闭",
};
const STATUS_COLOR: Record<string, string> = {
  open: "text-warn",
  in_progress: "text-ink",
  pending_review: "text-accent",
  verified: "text-ok",
  closed: "text-ink-muted",
};
const STATUS_VALUES = ["open", "in_progress", "pending_review", "verified", "closed"];
const SEVERITY_LABEL: Record<string, string> = { high: "高", medium: "中", low: "低" };
const SEVERITY_COLOR: Record<string, string> = {
  high: "text-danger",
  medium: "text-warn",
  low: "text-ink-muted",
};
const DELIVERY_EVENT_LABEL: Record<string, string> = {
  remediation_task_reminded: "到期提醒",
  remediation_task_escalated: "逾期升级",
  remediation_task_transferred: "转派通知",
};
const ACTION_LABEL: Record<string, string> = {
  create: "创建任务",
  update: "转派/调整",
  start: "开始处理",
  submit: "提交复验",
  approve: "复验通过",
  countersign: "会签通过",
  reject: "驳回整改",
  close: "关闭任务",
  reopen: "重开任务",
  reopen_request: "申请重开",
  reopen_rejected: "驳回重开申请",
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

function pad(value: number): string {
  return String(value).padStart(2, "0");
}

function toLocalInput(date: Date): string {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}

function formatTime(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

// 在线预览白名单：与服务端 inline 白名单保持一致
const PREVIEWABLE_EXTENSIONS = new Set(["png", "jpg", "jpeg", "pdf", "txt", "md"]);

function previewKind(filename: string): "image" | "frame" | null {
  const ext = filename.toLowerCase().split(".").pop() ?? "";
  if (!PREVIEWABLE_EXTENSIONS.has(ext)) return null;
  return ["png", "jpg", "jpeg"].includes(ext) ? "image" : "frame";
}

function isoToLocalInput(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(
    date.getHours(),
  )}:${pad(date.getMinutes())}`;
}

/** 从地址栏读取筛选、页码、页大小与任务深链；非法值回落默认，保证分享/刷新后列表可还原。 */
function readRemediationListState(): {
  status: string;
  overdueOnly: boolean;
  reopenPendingOnly: boolean;
  pageIndex: number;
  pageSize: number;
  taskId: string;
} {
  if (typeof window === "undefined") {
    return {
      status: "",
      overdueOnly: false,
      reopenPendingOnly: false,
      pageIndex: 0,
      pageSize: PAGE_SIZE,
      taskId: "",
    };
  }
  const params = new URLSearchParams(window.location.search);
  const status = params.get("status") ?? "";
  const rawPage = Number.parseInt(params.get("page") ?? "1", 10);
  const page = Number.isInteger(rawPage) && rawPage >= 1 ? rawPage - 1 : 0;
  const rawSize = Number.parseInt(params.get("size") ?? String(PAGE_SIZE), 10);
  return {
    status: STATUS_VALUES.includes(status) ? status : "",
    overdueOnly: params.get("overdue") === "1",
    reopenPendingOnly: params.get("reopen") === "1",
    pageIndex: page,
    pageSize: PAGE_SIZES.includes(rawSize) ? rawSize : PAGE_SIZE,
    taskId: (params.get("task") ?? "").trim().slice(0, 128),
  };
}

export default function RemediationPage() {
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [items, setItems] = useState<RemediationTask[]>([]);
  const [total, setTotal] = useState(0);
  const [pageIndex, setPageIndex] = useState(0);
  const [pageSize, setPageSize] = useState(PAGE_SIZE);
  // 页码跳转输入草稿：跳转后清空，占位符显示当前页
  const [pageJumpDraft, setPageJumpDraft] = useState("");
  const [status, setStatus] = useState("");
  const [overdueOnly, setOverdueOnly] = useState(false);
  const [reopenPendingOnly, setReopenPendingOnly] = useState(false);
  const [selfEmail, setSelfEmail] = useState("");
  const [stats, setStats] = useState<RemediationStats | null>(null);
  const [loading, setLoading] = useState(true);
  // 地址栏恢复完成前不发列表请求，避免先按默认条件查一次
  const [listRestored, setListRestored] = useState(false);
  // 首次列表请求结束（无论成败）后才处理 ?task= 深链，避免列表刷新清掉深链失败提示
  const [listSettled, setListSettled] = useState(false);
  const [error, setError] = useState("");
  const [exporting, setExporting] = useState<"" | "csv" | "xlsx">("");

  const [title, setTitle] = useState("");
  const [source, setSource] = useState<"manual" | "review" | "dpia" | "incident">("manual");
  const [severity, setSeverity] = useState<"high" | "medium" | "low">("medium");
  const [ownerEmail, setOwnerEmail] = useState("");
  const [dueAt, setDueAt] = useState(toLocalInput(new Date(Date.now() + 7 * 86400000)));
  const [description, setDescription] = useState("");
  const [approverInput, setApproverInput] = useState("");
  const [thresholdInput, setThresholdInput] = useState("");
  const [approvalGroups, setApprovalGroups] = useState<ApprovalGroup[]>([]);
  const [submitting, setSubmitting] = useState(false);

  const [selected, setSelected] = useState<RemediationTask | null>(null);
  // 地址栏 ?task= 待打开的深链 id；打开成功或失败后清空，由 selected 接管地址栏同步
  const [deepLinkTaskId, setDeepLinkTaskId] = useState("");
  const deepLinkAttemptRef = useRef("");
  const detailRequestRef = useRef(0);
  const [note, setNote] = useState("");
  const [working, setWorking] = useState(false);
  const [attachmentFile, setAttachmentFile] = useState<File | null>(null);
  const [fileInputKey, setFileInputKey] = useState(0);
  const [attachmentError, setAttachmentError] = useState("");
  // 在线预览：白名单类型（PDF/图片/纯文本）在弹窗内打开
  const [previewAttachment, setPreviewAttachment] = useState<{
    id: string;
    filename: string;
  } | null>(null);
  const [ownerDraft, setOwnerDraft] = useState("");
  const [dueDraft, setDueDraft] = useState("");
  const [batchSelected, setBatchSelected] = useState<string[]>([]);
  const [batchOwner, setBatchOwner] = useState("");
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchNotice, setBatchNotice] = useState("");
  // 当前任务的通知投递记录：提醒/升级/转派，最近 5 条
  const [deliveries, setDeliveries] = useState<AlertDelivery[]>([]);
  // 失败通知记录的重投忙状态
  const [retryingDelivery, setRetryingDelivery] = useState("");
  // 展开的投递详情（载荷与目标），同一时间只展开一条
  const [deliveryDetail, setDeliveryDetail] = useState<AlertDeliveryDetail | null>(null);
  const [deliveryDetailBusy, setDeliveryDetailBusy] = useState("");

  useEffect(() => {
    if (!selected) {
      setDeliveries([]);
      setDeliveryDetail(null);
      return;
    }
    setDeliveryDetail(null);
    let active = true;
    void listAlertDeliveries({ related_id: selected.id, limit: 5 })
      .then((page) => {
        if (active) setDeliveries(page.items);
      })
      .catch(() => {
        if (active) setDeliveries([]);
      });
    return () => {
      active = false;
    };
  }, [selected]);

  useEffect(() => {
    const user = getUser();
    setSelfEmail(user?.email ?? "");
    setAllowed(
      Boolean(
        user &&
          (user.is_superuser || user.roles.some((role) => WORKFLOW_ROLES.includes(role))),
      ),
    );
  }, []);

  // 审批组只是填写辅助：读取失败（无权或未配置）时静默隐藏下拉
  useEffect(() => {
    getApprovalGroups()
      .then((data) => setApprovalGroups(data.effective_groups))
      .catch(() => setApprovalGroups([]));
  }, []);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const [page, summary] = await Promise.all([
        listRemediationTasks({
          status: status || undefined,
          overdue: overdueOnly,
          reopenPending: reopenPendingOnly,
          limit: pageSize,
          offset: pageIndex * pageSize,
        }),
        getRemediationStats(),
      ]);
      setItems(page.items);
      setTotal(page.total);
      setStats(summary);
      setError("");
      // 地址栏页码越界时钳到最后一页（无记录回第 1 页）
      const lastPage = Math.max(0, Math.ceil(page.total / pageSize) - 1);
      if (pageIndex > lastPage) {
        setPageIndex(lastPage);
        return;
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载整改任务失败");
    } finally {
      setLoading(false);
      setListSettled(true);
    }
  }, [status, overdueOnly, reopenPendingOnly, pageIndex, pageSize]);

  // 挂载后先恢复地址栏筛选与页码，再发第一次列表请求
  useEffect(() => {
    const state = readRemediationListState();
    setStatus(state.status);
    setOverdueOnly(state.overdueOnly);
    setReopenPendingOnly(state.reopenPendingOnly);
    setPageIndex(state.pageIndex);
    setPageSize(state.pageSize);
    setDeepLinkTaskId(state.taskId);
    setListRestored(true);
  }, []);

  useEffect(() => {
    if (allowed && listRestored) void refresh();
  }, [allowed, listRestored, refresh]);

  // ?task= 深链：权限与首次列表请求就绪后自动打开一次详情；
  // 打开成功/失败后都清空待打开 id（失败走现有错误提示，地址栏同步移除无效 task）。
  useEffect(() => {
    if (!allowed || !listRestored || !listSettled || !deepLinkTaskId) return;
    if (selected) {
      // 用户已主动打开或新建任务：放弃待打开深链，并作废可能仍在途的深链响应
      setDeepLinkTaskId("");
      detailRequestRef.current += 1;
      return;
    }
    if (deepLinkAttemptRef.current === deepLinkTaskId) return;
    deepLinkAttemptRef.current = deepLinkTaskId;
    void openDetail(deepLinkTaskId, true);
  }, [allowed, listRestored, listSettled, deepLinkTaskId, selected]);

  // 筛选与页码非默认才写入地址栏，replaceState 不产生历史栈
  useEffect(() => {
    if (!listRestored) return;
    const params = new URLSearchParams();
    if (status) params.set("status", status);
    if (overdueOnly) params.set("overdue", "1");
    if (reopenPendingOnly) params.set("reopen", "1");
    if (pageSize !== PAGE_SIZE) params.set("size", String(pageSize));
    if (pageIndex > 0) params.set("page", String(pageIndex + 1));
    // 任务深链与当前详情同步：已打开任务优先，其次是待打开的深链；关闭详情后自动移除
    const activeTaskId = selected?.id || deepLinkTaskId;
    if (activeTaskId) params.set("task", activeTaskId);
    const query = params.toString();
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}${query ? `?${query}` : ""}`,
    );
  }, [
    listRestored,
    status,
    overdueOnly,
    reopenPendingOnly,
    pageIndex,
    pageSize,
    selected,
    deepLinkTaskId,
  ]);

  // 翻页或切换筛选后，本页勾选不再对应可见任务，直接清空
  useEffect(() => {
    setBatchSelected([]);
    setBatchNotice("");
  }, [status, overdueOnly, reopenPendingOnly, pageIndex, pageSize]);

  async function submit() {
    if (title.trim().length === 0) {
      setError("请先填写整改任务标题。");
      return;
    }
    const approvers = approverInput
      .split(/[,，\s]+/)
      .map((item) => item.trim())
      .filter(Boolean);
    const threshold = thresholdInput.trim() ? Number(thresholdInput) : null;
    if (approvers.length > 0 && threshold !== null && !Number.isInteger(threshold)) {
      setError("通过人数必须是整数。");
      return;
    }
    if (approvers.length > 0 && threshold !== null && (threshold < 1 || threshold > approvers.length)) {
      setError(`通过人数需在 1~${approvers.length} 之间。`);
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      const created = await createRemediationTask({
        title: title.trim(),
        source,
        severity,
        owner_email: ownerEmail.trim(),
        due_at: dueAt ? new Date(dueAt).toISOString() : null,
        description: description.trim(),
        approvers,
        approval_threshold: threshold,
      });
      setSelected(created);
      setOwnerDraft(created.owner_email ?? "");
      setDueDraft(isoToLocalInput(created.due_at));
      setAttachmentFile(null);
      setAttachmentError("");
      setTitle("");
      setDescription("");
      setApproverInput("");
      setThresholdInput("");
      setPageIndex(0);
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "创建任务失败，请稍后重试");
    } finally {
      setSubmitting(false);
    }
  }

  /**
   * 打开任务详情。来自 ?task= 深链时（fromDeepLink）等权限与列表就绪后自动调用一次；
   * 用户主动打开其他任务时放弃尚未完成的深链。较新的打开请求会忽略较旧的响应。
   */
  async function openDetail(taskId: string, fromDeepLink = false) {
    const requestId = ++detailRequestRef.current;
    if (!fromDeepLink) {
      deepLinkAttemptRef.current = "";
      setDeepLinkTaskId("");
    }
    try {
      const item = await getRemediationTask(taskId);
      if (requestId !== detailRequestRef.current) return;
      setSelected(item);
      setNote("");
      setAttachmentFile(null);
      setAttachmentError("");
      setOwnerDraft(item.owner_email ?? "");
      setDueDraft(isoToLocalInput(item.due_at));
      setDeepLinkTaskId((current) => (current === taskId ? "" : current));
    } catch (err) {
      if (requestId !== detailRequestRef.current) return;
      setError(err instanceof ApiError ? err.message : "加载任务详情失败");
      // 无效深链不保留在地址栏，也不自动重试；错误沿用现有提示区域
      setDeepLinkTaskId((current) => (current === taskId ? "" : current));
      if (fromDeepLink) deepLinkAttemptRef.current = "";
    }
  }

  async function act(
    action: "start" | "submit" | "approve" | "reject" | "close" | "reopen",
  ) {
    if (!selected) return;
    if (action === "reopen" && !note.trim()) {
      setError("重开必须填写理由。");
      return;
    }
    setWorking(true);
    setError("");
    try {
      const updated = await transitionRemediationTask(selected.id, action, note);
      setSelected(updated);
      setNote("");
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "流转失败");
    } finally {
      setWorking(false);
    }
  }

  async function decide(action: "approve" | "reject") {
    if (!selected?.pending_reopen_request) return;
    if (action === "reject" && !note.trim()) {
      setError("驳回重开申请必须填写理由。");
      return;
    }
    setWorking(true);
    setError("");
    try {
      const requestId = selected.pending_reopen_request.id;
      const updated =
        action === "approve"
          ? await approveRemediationReopenRequest(requestId, note)
          : await rejectRemediationReopenRequest(requestId, note);
      setSelected(updated);
      setNote("");
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "处理重开申请失败");
    } finally {
      setWorking(false);
    }
  }

  async function saveAdjustment() {
    if (!selected) return;
    setWorking(true);
    setError("");
    try {
      const updated = await updateRemediationTask(selected.id, {
        owner_email: ownerDraft.trim(),
        due_at: dueDraft ? new Date(dueDraft).toISOString() : null,
      });
      setSelected(updated);
      setOwnerDraft(updated.owner_email ?? "");
      setDueDraft(isoToLocalInput(updated.due_at));
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "调整失败");
    } finally {
      setWorking(false);
    }
  }

  async function transferBatch() {
    const owner = batchOwner.trim();
    if (batchSelected.length === 0) {
      setError("请先勾选要转派的任务。");
      return;
    }
    if (!owner) {
      setError("请填写接收人邮箱。");
      return;
    }
    setBatchBusy(true);
    setError("");
    setBatchNotice("");
    try {
      const result = await batchTransferRemediationTasks({
        task_ids: batchSelected,
        owner_email: owner,
        note: "批量转派",
      });
      const reasons = Array.from(
        new Set(
          result.items
            .filter((item) => item.result === "skipped")
            .map((item) => item.reason),
        ),
      );
      setBatchNotice(
        reasons.length > 0
          ? `已转派 ${result.updated} 个任务，跳过 ${result.skipped} 个（${reasons.join("；")}）。`
          : `已转派 ${result.updated} 个任务给 ${owner}。`,
      );
      setBatchSelected([]);
      setBatchOwner("");
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "批量转派失败，请稍后重试");
    } finally {
      setBatchBusy(false);
    }
  }

  async function uploadAttachment() {
    if (!selected || !attachmentFile) {
      setAttachmentError("请先选择要上传的附件。");
      return;
    }
    setWorking(true);
    setAttachmentError("");
    try {
      await uploadRemediationAttachment(selected.id, attachmentFile);
      setAttachmentFile(null);
      setFileInputKey((key) => key + 1);
      setSelected(await getRemediationTask(selected.id));
    } catch (err) {
      setAttachmentError(err instanceof ApiError ? err.message : "上传附件失败");
    } finally {
      setWorking(false);
    }
  }

  async function removeAttachment(attachmentId: string) {
    if (!selected) return;
    setWorking(true);
    setAttachmentError("");
    try {
      await deleteRemediationAttachment(selected.id, attachmentId);
      setSelected(await getRemediationTask(selected.id));
    } catch (err) {
      setAttachmentError(err instanceof ApiError ? err.message : "删除附件失败");
    } finally {
      setWorking(false);
    }
  }

  async function downloadAttachment(attachmentId: string, filename: string) {
    if (!selected) return;
    setAttachmentError("");
    try {
      await downloadRemediationAttachment(selected.id, attachmentId, filename);
    } catch (err) {
      setAttachmentError(err instanceof ApiError ? err.message : "下载附件失败");
    }
  }

  async function exportTasks(format: "csv" | "xlsx") {
    setExporting(format);
    setError("");
    try {
      await exportRemediationTasks({
        status: status || undefined,
        overdue: overdueOnly || undefined,
        reopenPending: reopenPendingOnly || undefined,
        format,
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导出整改任务失败");
    } finally {
      setExporting("");
    }
  }

  /** 重投失败的通知记录：重新拉取任务详情，触发通知记录刷新。 */
  async function retryDelivery(deliveryId: string) {
    if (!selected) return;
    setRetryingDelivery(deliveryId);
    setError("");
    try {
      await retryAlertDelivery(deliveryId);
      setSelected(await getRemediationTask(selected.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "重投失败");
    } finally {
      setRetryingDelivery("");
    }
  }

  /** 展开/收起单条投递详情：同一时间只保留一条，再次点击收起。 */
  async function toggleDeliveryDetail(deliveryId: string) {
    if (deliveryDetail?.id === deliveryId) {
      setDeliveryDetail(null);
      return;
    }
    setDeliveryDetailBusy(deliveryId);
    setError("");
    try {
      setDeliveryDetail(await getAlertDelivery(deliveryId));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载投递详情失败");
    } finally {
      setDeliveryDetailBusy("");
    }
  }

  const pageCount = Math.max(1, Math.ceil(total / pageSize));

  /** 页码跳转：按 1 起解析，空/非数字不动作，越界钳到首/末页，跳转后清空输入。 */
  function jumpToPage() {
    const target = Number.parseInt(pageJumpDraft, 10);
    if (Number.isNaN(target)) return;
    setPageIndex(Math.min(Math.max(target, 1), pageCount) - 1);
    setPageJumpDraft("");
  }
  // 已复验/已关闭的任务不可转派，不参与本页勾选
  const selectableIds = items
    .filter((item) => item.status !== "verified" && item.status !== "closed")
    .map((item) => item.id);
  const allSelected =
    selectableIds.length > 0 && selectableIds.every((id) => batchSelected.includes(id));

  return (
    <AppShell active="remediation">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-2xl text-ink">整改闭环</h1>
        </div>
        {stats ? (
          <div className="flex flex-wrap items-center gap-4 font-mono text-xs text-ink-muted">
            <span>待处理 {stats.open}</span>
            <span>整改中 {stats.in_progress}</span>
            <span>待复验 {stats.pending_review}</span>
            <span>已复验 {stats.verified}</span>
            <span className={stats.due_soon > 0 ? "text-warn" : ""}>临近到期 {stats.due_soon}</span>
            <span className={stats.overdue > 0 ? "text-danger" : ""}>逾期 {stats.overdue}</span>
            <span className={stats.escalated > 0 ? "text-danger" : ""}>已升级 {stats.escalated}</span>
            <span className={stats.reopened > 0 ? "text-warn" : ""}>已重开 {stats.reopened}</span>
            <span className={stats.reopen_pending > 0 ? "text-warn" : ""}>
              重开待审 {stats.reopen_pending}
            </span>
            <span>事件来源 {stats.by_source.incident ?? 0}</span>
          </div>
        ) : null}
      </div>

      {allowed === false ? (
        <div className="mt-10 border border-line rounded-card shadow-card bg-surface px-6 py-12 text-center">
          <p className="text-sm text-ink">当前角色无权使用整改闭环</p>
          <p className="mt-2 text-xs text-ink-muted">
            整改闭环对合规专员、业务提交人与管理员开放，请联系管理员调整角色。
          </p>
        </div>
      ) : (
        <div className="mt-8 grid gap-8 lg:grid-cols-[1.05fr_0.95fr]">
          <section className="border border-line rounded-card shadow-card bg-surface px-5 py-5">
            <div className="flex items-center justify-between border-b border-line pb-2">
              <h2 className="font-serif text-lg text-ink">新建整改任务</h2>
              <span className="text-xs text-ink-muted">初始状态为待处理</span>
            </div>

            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <label className="flex flex-col gap-1 text-xs text-ink-muted sm:col-span-2">
                任务标题（必填）
                <input
                  value={title}
                  onChange={(event) => setTitle(event.target.value)}
                  maxLength={200}
                  placeholder="例如：补充第三方共享的单独同意与告知"
                  className="h-11 w-full border border-line rounded-control bg-surface px-3 text-sm text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                来源
                <select
                  value={source}
                  onChange={(event) =>
                    setSource(event.target.value as "manual" | "review" | "dpia" | "incident")
                  }
                  className="h-11 w-full border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  <option value="manual">手工登记</option>
                  <option value="review">合规审查</option>
                  <option value="dpia">影响评估</option>
                  <option value="incident">安全事件</option>
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                严重程度
                <select
                  value={severity}
                  onChange={(event) =>
                    setSeverity(event.target.value as "high" | "medium" | "low")
                  }
                  className="h-11 w-full border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  <option value="high">高</option>
                  <option value="medium">中</option>
                  <option value="low">低</option>
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                责任人邮箱
                <input
                  type="email"
                  value={ownerEmail}
                  onChange={(event) => setOwnerEmail(event.target.value)}
                  placeholder="owner@example.com"
                  className="h-11 w-full border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                整改期限
                <input
                  type="datetime-local"
                  value={dueAt}
                  onChange={(event) => setDueAt(event.target.value)}
                  className="h-11 w-full border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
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
                      if (group) setApproverInput(group.members.join(", "));
                    }}
                    className="h-11 w-full border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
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
              <label className="flex flex-col gap-1 text-xs text-ink-muted sm:col-span-2">
                会签人邮箱（可选，逗号分隔）
                <input
                  value={approverInput}
                  onChange={(event) => setApproverInput(event.target.value)}
                  placeholder="approver1@example.com, approver2@example.com"
                  className="h-11 w-full border border-line rounded-control bg-surface px-3 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                通过人数
                <input
                  type="number"
                  min={1}
                  max={10}
                  value={thresholdInput}
                  onChange={(event) => setThresholdInput(event.target.value)}
                  placeholder="留空为全部通过"
                  className="h-11 w-full border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <p className="self-end text-xs leading-5 text-ink-muted">
                留空会签人时按严重程度自动带出（服务端未配置则单人复验）；填写后需达到通过人数才置为已复验。
              </p>
              <label className="flex flex-col gap-1 text-xs text-ink-muted sm:col-span-2">
                整改要求
                <textarea
                  value={description}
                  onChange={(event) => setDescription(event.target.value)}
                  rows={3}
                  maxLength={4000}
                  placeholder="写明需要补齐的措施、涉及条款与验收口径"
                  className="w-full resize-y border border-line rounded-control bg-surface px-3 py-2 text-sm leading-6 text-ink outline-none focus:border-ink"
                />
              </label>
            </div>

            {error ? (
              <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
                {error}
              </p>
            ) : null}

            <div className="mt-5">
              <button
                type="button"
                onClick={() => void submit()}
                disabled={submitting}
                className="primary-action h-11 px-6 disabled:opacity-40"
              >
                {submitting ? "正在创建…" : "创建任务"}
              </button>
            </div>
          </section>

          <section>
            {selected ? (
              <article className="border border-line rounded-card shadow-card bg-surface px-5 py-5">
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <p className="font-mono text-xs text-ink-muted">
                      {STATUS_LABEL[selected.status]} · 截止 {formatTime(selected.due_at)}
                      {selected.overdue ? " · 已逾期" : ""}
                    </p>
                    <h2 className="mt-1 font-serif text-lg text-ink">{selected.title}</h2>
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelected(null)}
                    className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                  >
                    关闭
                  </button>
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-4 text-xs">
                  <span className={SEVERITY_COLOR[selected.severity]}>
                    {SEVERITY_LABEL[selected.severity]}危
                  </span>
                  <span className="font-mono text-ink-muted">
                    责任人 {selected.owner_email || "未指定"}
                  </span>
                  {selected.source === "incident" && selected.source_id ? (
                    <Link
                      href={`/incidents?incident=${encodeURIComponent(selected.source_id)}`}
                      className="font-mono text-accent underline underline-offset-4"
                    >
                      来源事件 {selected.source_id.slice(0, 8)}
                    </Link>
                  ) : (
                    <span className="font-mono text-ink-muted">来源 {selected.source}</span>
                  )}
                  {selected.approvers.length > 0 ? (
                    <span className="font-mono text-ink-muted">
                      {`会签 ${
                        selected.approvals.filter((item) => item.decision === "approved").length
                      }/${selected.approval_threshold}`}
                    </span>
                  ) : null}
                  {selected.reminder_sent_at ? (
                    <span className="text-warn">已提醒</span>
                  ) : null}
                  {selected.escalated_at ? <span className="text-danger">已升级</span> : null}
                  {selected.reopen_count > 0 ? (
                    <span className="text-warn">{`已重开 ${selected.reopen_count} 次`}</span>
                  ) : null}
                </div>

                {selected.approvers.length > 0 ? (
                  <div className="mt-3 border-t border-line pt-3">
                    <h3 className="text-xs text-ink-muted">会签进度</h3>
                    <ul className="mt-2 flex flex-col gap-1">
                      {selected.approvals.map((approval) => (
                        <li
                          key={approval.id}
                          className="flex flex-wrap items-baseline justify-between gap-2 text-xs"
                        >
                          <span className="font-mono text-ink">{approval.approver_email}</span>
                          <span className="flex items-center gap-3">
                            {approval.note ? (
                              <span className="text-ink-muted">{approval.note}</span>
                            ) : null}
                            <span className={DECISION_COLOR[approval.decision]}>
                              {DECISION_LABEL[approval.decision] ?? approval.decision}
                            </span>
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                {selected.description ? (
                  <p className="mt-3 whitespace-pre-line border-t border-line pt-3 text-sm leading-6 text-ink">
                    {selected.description}
                  </p>
                ) : null}

                {selected.pending_reopen_request ? (
                  <div className="mt-3 border-l-2 border-warn pl-3">
                    <h3 className="text-xs text-warn">重开申请（待审批）</h3>
                    <p className="mt-1 text-xs text-ink">
                      <span className="font-mono">
                        {selected.pending_reopen_request.requested_by}
                      </span>{" "}
                      申请重开：{selected.pending_reopen_request.reason}
                    </p>
                    <p className="mt-1 font-mono text-xs text-ink-muted">
                      申请时间 {formatTime(selected.pending_reopen_request.created_at)}
                      {selected.pending_reopen_request.requested_by === selfEmail
                        ? " · 申请人不能审批自己的申请，请由其他成员处理"
                        : ""}
                    </p>
                  </div>
                ) : null}

                <div className="mt-4 grid gap-3 border-t border-line pt-4 sm:grid-cols-[1.2fr_1fr_auto] sm:items-end">
                  <label className="flex flex-col gap-1 text-xs text-ink-muted">
                    责任人邮箱
                    <input
                      value={ownerDraft}
                      onChange={(event) => setOwnerDraft(event.target.value)}
                      placeholder="owner@example.com，留空表示未指定"
                      className="h-9 w-full border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                    />
                  </label>
                  <label className="flex flex-col gap-1 text-xs text-ink-muted">
                    期限
                    <input
                      type="datetime-local"
                      value={dueDraft}
                      onChange={(event) => setDueDraft(event.target.value)}
                      className="h-9 w-full border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                    />
                  </label>
                  <button
                    type="button"
                    onClick={() => void saveAdjustment()}
                    disabled={working}
                    className="h-9 border border-line rounded-control px-4 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
                  >
                    保存调整
                  </button>
                </div>

                <div className="mt-4 border-t border-line pt-4">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <h3 className="text-xs text-ink-muted">附件</h3>
                    <span className="text-xs text-ink-muted">
                      支持 pdf / doc / docx / txt / md / png / jpg / xlsx / zip
                    </span>
                  </div>
                  <ul className="mt-2 flex flex-col gap-2">
                    {selected.attachments.length === 0 ? (
                      <li className="text-xs text-ink-muted">暂无附件</li>
                    ) : (
                      selected.attachments.map((attachment) => (
                        <li
                          key={attachment.id}
                          className="flex flex-wrap items-baseline justify-between gap-2 text-xs"
                        >
                          <span className="break-all text-ink">{attachment.filename}</span>
                          <span className="flex flex-wrap items-center gap-3 font-mono text-xs text-ink-muted">
                            <span>{formatSize(attachment.size_bytes)}</span>
                            <span>{attachment.uploaded_by}</span>
                            <span>{formatTime(attachment.created_at)}</span>
                            {previewKind(attachment.filename) ? (
                              <button
                                type="button"
                                onClick={() =>
                                  setPreviewAttachment({
                                    id: attachment.id,
                                    filename: attachment.filename,
                                  })
                                }
                                className="text-accent underline underline-offset-4"
                              >
                                预览
                              </button>
                            ) : null}
                            <button
                              type="button"
                              onClick={() =>
                                void downloadAttachment(attachment.id, attachment.filename)
                              }
                              className="text-ink underline underline-offset-4"
                            >
                              下载
                            </button>
                            <button
                              type="button"
                              onClick={() => void removeAttachment(attachment.id)}
                              disabled={working}
                              className="text-danger underline underline-offset-4 disabled:opacity-40"
                            >
                              删除
                            </button>
                          </span>
                        </li>
                      ))
                    )}
                  </ul>
                  <div className="mt-3 flex flex-wrap items-center gap-3">
                    <input
                      key={fileInputKey}
                      type="file"
                      onChange={(event) =>
                        setAttachmentFile(event.target.files?.[0] ?? null)
                      }
                      className="text-xs text-ink-muted file:mr-3 file:border file:border-line file:bg-surface file:px-3 file:py-1.5 file:text-xs file:text-ink"
                    />
                    <button
                      type="button"
                      onClick={() => void uploadAttachment()}
                      disabled={!attachmentFile || working}
                      className="h-9 rounded-control border border-line bg-surface px-4 text-sm text-ink transition-colors hover:bg-accent-weak disabled:opacity-40"
                    >
                      {working ? "处理中…" : "上传附件"}
                    </button>
                  </div>
                  {attachmentError ? (
                    <p role="alert" className="mt-2 text-xs text-danger">
                      {attachmentError}
                    </p>
                  ) : null}
                </div>

                <div className="mt-4 flex flex-col gap-2 border-t border-line pt-4">
                  {["open", "in_progress", "pending_review", "verified", "closed"].includes(
                    selected.status,
                  ) ? (
                    <textarea
                      value={note}
                      onChange={(event) => setNote(event.target.value)}
                      rows={2}
                      maxLength={2000}
                      placeholder={
                        selected.pending_reopen
                          ? "审批意见（驳回重开申请必填）"
                          : "会签意见 / 复验意见 / 驳回理由（驳回必填） / 重开理由（重开必填）"
                      }
                      className="w-full resize-y border border-line rounded-control bg-surface px-3 py-2 text-sm leading-6 text-ink outline-none focus:border-ink"
                    />
                  ) : null}
                  <div className="flex flex-wrap items-center gap-4">
                    {selected.status === "open" ? (
                      <button
                        type="button"
                        onClick={() => void act("start")}
                        disabled={working}
                        className="primary-action h-11 px-4 disabled:opacity-40"
                      >
                        开始处理
                      </button>
                    ) : null}
                    {selected.status === "in_progress" ? (
                      <button
                        type="button"
                        onClick={() => void act("submit")}
                        disabled={working}
                        className="primary-action h-11 px-4 disabled:opacity-40"
                      >
                        提交复验
                      </button>
                    ) : null}
                    {selected.status === "pending_review" ? (
                      <>
                        <button
                          type="button"
                          onClick={() => void act("approve")}
                          disabled={working}
                          className="primary-action h-11 px-4 disabled:opacity-40"
                        >
                          {selected.approvers.length > 0 ? "通过会签" : "复验通过"}
                        </button>
                        <button
                          type="button"
                          onClick={() => void act("reject")}
                          disabled={working}
                          className="text-xs text-danger underline underline-offset-4 disabled:opacity-40"
                        >
                          驳回整改
                        </button>
                      </>
                    ) : null}
                    {selected.status === "verified" ? (
                      <button
                        type="button"
                        onClick={() => void act("close")}
                        disabled={working}
                        className="primary-action h-11 px-4 disabled:opacity-40"
                      >
                        关闭任务
                      </button>
                    ) : null}
                    {selected.status === "closed" && !selected.pending_reopen ? (
                      <button
                        type="button"
                        onClick={() => void act("reopen")}
                        disabled={working}
                        className="primary-action h-11 px-4 disabled:opacity-40"
                      >
                        重开任务
                      </button>
                    ) : null}
                    {selected.status === "closed" && selected.pending_reopen ? (
                      <>
                        <button
                          type="button"
                          onClick={() => void decide("approve")}
                          disabled={
                            working ||
                            selected.pending_reopen_request?.requested_by === selfEmail
                          }
                          className="primary-action h-11 px-4 disabled:opacity-40"
                        >
                          通过重开
                        </button>
                        <button
                          type="button"
                          onClick={() => void decide("reject")}
                          disabled={
                            working ||
                            selected.pending_reopen_request?.requested_by === selfEmail
                          }
                          className="text-xs text-danger underline underline-offset-4 disabled:opacity-40"
                        >
                          驳回重开申请
                        </button>
                      </>
                    ) : null}
                  </div>
                </div>

                <RevisionCheckPanel
                  key={selected.id}
                  taskId={selected.id}
                  source={selected.source}
                  sourceId={selected.source_id ?? ""}
                />

                <div className="mt-4 border-t border-line pt-4">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-xs text-ink-muted">通知记录</h3>
                    <Link
                      href={`/deliveries?related=${selected.id}`}
                      className="text-xs text-ink-muted underline underline-offset-4 hover:text-accent"
                    >
                      查看全部
                    </Link>
                  </div>
                  {deliveries.length === 0 ? (
                    <p className="mt-2 text-xs text-ink-muted">
                      暂无提醒/升级/转派通知记录，或记录不可读。
                    </p>
                  ) : (
                    <ul className="mt-2 space-y-1 text-xs text-ink-muted">
                      {deliveries.map((item) => (
                        <li key={item.id} className="flex flex-wrap gap-x-3">
                          <span className="font-mono">{formatTime(item.created_at)}</span>
                          <span>
                            {DELIVERY_EVENT_LABEL[item.event] ?? item.event}
                          </span>
                          <span>{item.channel === "email" ? "邮件" : "Webhook"}</span>
                          <span
                            className={item.status === "sent" ? "text-ok" : "text-danger"}
                          >
                            {item.status === "sent" ? "已送达" : "失败"}
                          </span>
                          {item.status === "failed" && item.last_error ? (
                            <span className="text-danger">
                              {item.last_error.slice(0, 60)}
                            </span>
                          ) : null}
                          {item.status === "failed" ? (
                            <button
                              type="button"
                              onClick={() => void retryDelivery(item.id)}
                              disabled={retryingDelivery === item.id}
                              className="text-accent underline underline-offset-4 disabled:opacity-40"
                            >
                              {retryingDelivery === item.id ? "重投中…" : "重投"}
                            </button>
                          ) : null}
                          <button
                            type="button"
                            onClick={() => void toggleDeliveryDetail(item.id)}
                            disabled={deliveryDetailBusy === item.id}
                            className="text-ink-muted underline underline-offset-4 disabled:opacity-40"
                          >
                            {deliveryDetail?.id === item.id ? "收起" : "详情"}
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                  {deliveryDetail ? (
                    <div className="mt-2 border border-line rounded-control bg-paper px-3 py-2 text-xs text-ink-muted">
                      <p className="flex flex-wrap gap-x-3">
                        <span className="font-mono">目标 {deliveryDetail.target}</span>
                        <span className="font-mono">尝试 {deliveryDetail.attempts}</span>
                        <span className="font-mono">
                          摘要 {deliveryDetail.payload_digest.slice(0, 16)}
                        </span>
                      </p>
                      <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-all font-mono text-xs leading-4 text-ink">
                        {JSON.stringify(deliveryDetail.payload, null, 2)}
                      </pre>
                    </div>
                  ) : null}
                </div>

                <div className="mt-4 border-t border-line pt-4">
                  <h3 className="text-xs text-ink-muted">流转记录</h3>
                  <ul className="mt-2 flex flex-col gap-2">
                    {selected.events.map((event) => (
                      <li key={event.id} className="flex flex-wrap items-baseline gap-2 text-xs">
                        <span className="font-mono text-xs text-ink-muted">
                          {formatTime(event.created_at)}
                        </span>
                        <span className="text-ink">{ACTION_LABEL[event.action] ?? event.action}</span>
                        <span className="font-mono text-xs text-ink-muted">
                          {STATUS_LABEL[event.from_status] ?? "—"} →{" "}
                          {STATUS_LABEL[event.to_status] ?? "—"}
                        </span>
                        <span className="font-mono text-xs text-ink-muted">
                          {event.actor_email}
                        </span>
                        {event.note ? (
                          <span className="w-full text-ink-muted">{event.note}</span>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </div>
              </article>
            ) : null}

            <div
              className={`${selected ? "mt-6" : ""} flex flex-wrap items-center justify-between gap-3 border-b border-line pb-2`}
            >
              <h2 className="font-serif text-lg text-ink">任务列表</h2>
              <div className="flex items-center gap-3">
                <label className="flex items-center gap-2 text-xs text-ink-muted">
                  <input
                    type="checkbox"
                    checked={overdueOnly}
                    onChange={(event) => {
                      setOverdueOnly(event.target.checked);
                      setPageIndex(0);
                    }}
                  />
                  仅看逾期
                </label>
                <label className="flex items-center gap-2 text-xs text-ink-muted">
                  <input
                    type="checkbox"
                    checked={reopenPendingOnly}
                    onChange={(event) => {
                      setReopenPendingOnly(event.target.checked);
                      setPageIndex(0);
                    }}
                  />
                  仅看待审重开
                </label>
                <label className="flex items-center gap-2 text-xs text-ink-muted">
                  状态
                  <select
                    value={status}
                    onChange={(event) => {
                      setStatus(event.target.value);
                      setPageIndex(0);
                    }}
                    className="h-9 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                  >
                    <option value="">全部</option>
                    {Object.entries(STATUS_LABEL).map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  type="button"
                  onClick={() => void exportTasks("csv")}
                  disabled={exporting !== ""}
                  className="h-9 border border-line rounded-control px-4 text-xs text-ink disabled:opacity-40"
                >
                  {exporting === "csv" ? "导出中…" : "导出 CSV"}
                </button>
                <button
                  type="button"
                  onClick={() => void exportTasks("xlsx")}
                  disabled={exporting !== ""}
                  className="h-9 border border-line rounded-control px-4 text-xs text-ink disabled:opacity-40"
                >
                  {exporting === "xlsx" ? "导出中…" : "导出 Excel"}
                </button>
              </div>
            </div>

            {selectableIds.length > 0 ? (
              <div className="mt-3 flex flex-wrap items-center gap-3 border border-line rounded-control bg-surface px-3 py-2">
                <span className="text-xs text-ink-muted">已选 {batchSelected.length} 项</span>
                <button
                  type="button"
                  onClick={() => setBatchSelected(allSelected ? [] : selectableIds)}
                  className="text-xs text-ink underline underline-offset-4"
                >
                  {allSelected ? "取消全选" : "全选本页"}
                </button>
                <input
                  value={batchOwner}
                  onChange={(event) => setBatchOwner(event.target.value)}
                  placeholder="接收人邮箱"
                  aria-label="批量转派接收人邮箱"
                  className="h-9 w-56 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                />
                <button
                  type="button"
                  onClick={() => void transferBatch()}
                  disabled={batchBusy || batchSelected.length === 0}
                  className="h-9 rounded-control border border-line bg-surface px-4 text-sm text-ink transition-colors hover:bg-accent-weak disabled:opacity-40"
                >
                  {batchBusy ? "转派中…" : "批量转派"}
                </button>
                {batchNotice ? <span className="text-xs text-ok">{batchNotice}</span> : null}
              </div>
            ) : null}

            {loading ? (
              <p className="py-8 text-xs text-ink-muted">正在加载…</p>
            ) : items.length === 0 ? (
              <div className="py-12 text-center">
                <p className="text-sm text-ink">没有符合条件的整改任务</p>
                <p className="mt-2 text-xs text-ink-muted">
                  调整筛选条件，或在左侧新建一条整改任务。
                </p>
              </div>
            ) : (
              <ul className="mt-2">
                {items.map((item) => (
                  <li key={item.id} className="flex items-center gap-2 border-b border-line">
                    <input
                      type="checkbox"
                      aria-label={`选择 ${item.title}`}
                      checked={batchSelected.includes(item.id)}
                      disabled={item.status === "verified" || item.status === "closed"}
                      onChange={(event) => {
                        setBatchSelected((current) =>
                          event.target.checked
                            ? [...current, item.id]
                            : current.filter((id) => id !== item.id),
                        );
                      }}
                      className="accent-ink"
                    />
                    <button
                      type="button"
                      onClick={() => void openDetail(item.id)}
                      className="flex w-full flex-wrap items-baseline justify-between gap-2 py-3 text-left"
                    >
                      <span className="text-sm text-ink">{item.title}</span>
                      <span className="flex items-center gap-3">
                        <span className={`text-xs ${SEVERITY_COLOR[item.severity]}`}>
                          {SEVERITY_LABEL[item.severity]}危
                        </span>
                        <span className={`text-xs ${STATUS_COLOR[item.status]}`}>
                          {STATUS_LABEL[item.status]}
                        </span>
                        <span
                          className={`font-mono text-xs ${
                            item.overdue ? "text-danger" : "text-ink-muted"
                          }`}
                        >
                          {item.overdue ? "已逾期" : formatTime(item.due_at)}
                        </span>
                        {item.escalated_at ? (
                          <span className="text-xs text-danger">已升级</span>
                        ) : item.reminder_sent_at ? (
                          <span className="text-xs text-warn">已提醒</span>
                        ) : null}
                        {item.pending_reopen ? (
                          <span className="text-xs text-warn">重开待审</span>
                        ) : null}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}

            {items.length > 0 ? (
              <div className="mt-3 flex items-center justify-between text-xs text-ink-muted">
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
                  <label className="flex items-center gap-1 font-sans">
                    每页
                    <select
                      value={pageSize}
                      onChange={(event) => {
                        setPageSize(Number(event.target.value));
                        setPageIndex(0);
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
                  disabled={(pageIndex + 1) * pageSize >= total}
                  className="text-ink underline underline-offset-4 disabled:text-ink-muted/40 disabled:no-underline"
                >
                  下一页
                </button>
              </div>
            ) : null}
          </section>
        </div>
      )}

      {previewAttachment && selected ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`预览 ${previewAttachment.filename}`}
          className="fixed inset-0 z-50 flex items-center justify-center bg-ink/40 p-4"
        >
          <div className="flex max-h-[85vh] w-full max-w-4xl flex-col border border-line rounded-card shadow-card bg-paper">
            <div className="flex items-center justify-between gap-3 border-b border-line px-4 py-2">
              <p className="truncate text-sm text-ink">{previewAttachment.filename}</p>
              <button
                type="button"
                onClick={() => setPreviewAttachment(null)}
                className="shrink-0 text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
              >
                关闭预览
              </button>
            </div>
            <div className="flex flex-1 items-center justify-center overflow-auto p-2">
              {previewKind(previewAttachment.filename) === "image" ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  src={remediationAttachmentPreviewUrl(selected.id, previewAttachment.id)}
                  alt={previewAttachment.filename}
                  className="max-h-[72vh] max-w-full"
                />
              ) : (
                <iframe
                  src={remediationAttachmentPreviewUrl(selected.id, previewAttachment.id)}
                  title={previewAttachment.filename}
                  className="h-[72vh] w-full border-0"
                />
              )}
            </div>
          </div>
        </div>
      ) : null}
    </AppShell>
  );
}
