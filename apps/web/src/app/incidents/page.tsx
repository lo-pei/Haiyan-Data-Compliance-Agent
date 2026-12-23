"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  createIncident,
  createRemediationTask,
  downloadIncidentReport,
  getIncident,
  getIncidentStats,
  getAlertDelivery,
  getUser,
  listAlertDeliveries,
  listIncidents,
  listRemediationTasks,
  notifyIncident,
  retryAlertDelivery,
  updateIncident,
} from "@/lib/api";
import type {
  AlertDelivery,
  AlertDeliveryDetail,
  Incident,
  IncidentStats,
  RemediationTask,
} from "@/lib/types";

const PAGE_SIZE = 10;
const PAGE_SIZES = [10, 20, 50];
const WORKFLOW_ROLES = ["platform_admin", "tenant_admin", "reviewer", "auditor", "submitter"];
const CATEGORIES = [
  "账号信息",
  "联系方式",
  "身份信息",
  "医疗健康",
  "金融账户",
  "行踪轨迹",
  "生物识别",
  "不满十四周岁未成年人",
  "其他",
];
const SEVERITY_LABEL: Record<string, string> = { high: "高", medium: "中", low: "低" };
const SEVERITY_COLOR: Record<string, string> = {
  high: "text-danger",
  medium: "text-warn",
  low: "text-ink-muted",
};
const STATUS_LABEL: Record<string, string> = {
  reported: "已登记",
  assessing: "评估中",
  notifying: "通知中",
  closed: "已关闭",
};
const REMEDIATION_STATUS_LABEL: Record<string, string> = {
  open: "待处理",
  in_progress: "整改中",
  pending_review: "待复验",
  verified: "已复验",
  closed: "已关闭",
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

/** 从地址栏读取状态/类别/趋势窗口/详情、页码与页大小；非法值回落默认，刷新与分享可还原。 */
function readIncidentListState(): {
  status: string;
  category: string;
  pageIndex: number;
  pageSize: number;
  days: number;
  incidentId: string;
} {
  if (typeof window === "undefined") {
    return {
      status: "",
      category: "",
      pageIndex: 0,
      pageSize: PAGE_SIZE,
      days: 7,
      incidentId: "",
    };
  }
  const params = new URLSearchParams(window.location.search);
  const status = params.get("status") ?? "";
  const rawPage = Number.parseInt(params.get("page") ?? "1", 10);
  const page = Number.isInteger(rawPage) && rawPage >= 1 ? rawPage - 1 : 0;
  const rawDays = Number.parseInt(params.get("days") ?? "7", 10);
  const rawSize = Number.parseInt(params.get("size") ?? String(PAGE_SIZE), 10);
  return {
    status: status in STATUS_LABEL ? status : "",
    category: (params.get("category") ?? "").trim().slice(0, 100),
    pageIndex: page,
    pageSize: PAGE_SIZES.includes(rawSize) ? rawSize : PAGE_SIZE,
    days: [7, 30, 90].includes(rawDays) ? rawDays : 7,
    incidentId: (params.get("incident") ?? "").trim().slice(0, 64),
  };
}

function slaText(item: Incident): string {
  const hours = Math.round(item.sla.hours_left);
  if (item.sla.regulator_notified) return "已上报";
  if (item.sla.overdue) return `逾期 ${Math.abs(hours)} 小时`;
  return `剩余 ${hours} 小时`;
}

export default function IncidentsPage() {
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [items, setItems] = useState<Incident[]>([]);
  const [stats, setStats] = useState<IncidentStats | null>(null);
  const [total, setTotal] = useState(0);
  const [pageIndex, setPageIndex] = useState(0);
  const [pageSize, setPageSize] = useState(PAGE_SIZE);
  // 页码跳转输入草稿：跳转后清空，占位符显示当前页
  const [pageJumpDraft, setPageJumpDraft] = useState("");
  const [status, setStatus] = useState("");
  // 类别下钻：点击看板类别后筛选列表，空串表示全部
  const [category, setCategory] = useState("");
  // 类别分布默认只展示前 5 类，可展开全部
  const [showAllCategories, setShowAllCategories] = useState(false);
  const [statsDays, setStatsDays] = useState(7);
  // 地址栏恢复完成前不发请求，避免先拉默认列表再纠正
  const [listRestored, setListRestored] = useState(false);
  // 地址栏详情恢复期间暂停回写，避免参数在详情返回前被清掉
  const [restoredIncidentId, setRestoredIncidentId] = useState("");
  const [detailRestoring, setDetailRestoring] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [title, setTitle] = useState("");
  const [discoveredAt, setDiscoveredAt] = useState(toLocalInput(new Date()));
  const [categories, setCategories] = useState<string[]>([]);
  const [affectedCount, setAffectedCount] = useState(0);
  const [severity, setSeverity] = useState<"high" | "medium" | "low">("medium");
  const [description, setDescription] = useState("");
  const [measures, setMeasures] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const [selected, setSelected] = useState<Incident | null>(null);
  const [statusDraft, setStatusDraft] = useState("reported");
  const [measuresDraft, setMeasuresDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [reporting, setReporting] = useState(false);
  const [notifying, setNotifying] = useState(false);
  // 转整改任务：以当前事件为来源创建任务，避免重复点击
  const [remediating, setRemediating] = useState(false);
  // 通知通道结果：成功时展示各通道送达情况，失败走 error
  const [notice, setNotice] = useState("");
  // 当前事件的最近通知投递记录：发送后自动刷新
  const [deliveries, setDeliveries] = useState<AlertDelivery[]>([]);
  // 当前事件关联的整改任务：转整改后自动刷新
  const [linkedTasks, setLinkedTasks] = useState<RemediationTask[]>([]);
  // 失败通知记录的重投忙状态
  const [retryingDelivery, setRetryingDelivery] = useState("");
  // 展开的投递详情（载荷与目标），同一时间只展开一条
  const [deliveryDetail, setDeliveryDetail] = useState<AlertDeliveryDetail | null>(null);
  const [deliveryDetailBusy, setDeliveryDetailBusy] = useState("");

  useEffect(() => {
    const user = getUser();
    setAllowed(
      Boolean(
        user &&
          (user.is_superuser || user.roles.some((role) => WORKFLOW_ROLES.includes(role))),
      ),
    );
  }, []);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const page = await listIncidents({
        status: status || undefined,
        category: category || undefined,
        limit: pageSize,
        offset: pageIndex * pageSize,
      });
      setItems(page.items);
      setTotal(page.total);
      setError("");
      // 地址栏带来的页码可能越界：钳制到最后一页（无记录回第 1 页）
      const lastPage = Math.max(0, Math.ceil(page.total / pageSize) - 1);
      if (pageIndex > lastPage) setPageIndex(lastPage);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载事件列表失败");
    } finally {
      setLoading(false);
    }
  }, [status, category, pageIndex, pageSize]);

  // 看板是辅助信息：加载失败静默，不影响列表；窗口切换只重查看板
  const loadStats = useCallback(() => {
    void getIncidentStats(statsDays).then(setStats).catch(() => undefined);
  }, [statsDays]);

  useEffect(() => {
    const state = readIncidentListState();
    setStatus(state.status);
    setCategory(state.category);
    setPageIndex(state.pageIndex);
    setPageSize(state.pageSize);
    setStatsDays(state.days);
    if (state.incidentId) {
      setRestoredIncidentId(state.incidentId);
      setDetailRestoring(true);
    }
    setListRestored(true);
  }, []);

  // 恢复地址栏详情：事件不存在、已删除或无权限时静默放弃，不阻塞列表
  useEffect(() => {
    if (allowed === false) {
      setRestoredIncidentId("");
      setDetailRestoring(false);
      return;
    }
    if (!allowed || !restoredIncidentId) return;
    const incidentId = restoredIncidentId;
    setRestoredIncidentId("");
    void (async () => {
      try {
        const detail = await getIncident(incidentId);
        setSelected(detail);
        setStatusDraft(detail.status);
        setMeasuresDraft(detail.measures);
      } catch {
        // 地址栏指向的事件不可读：忽略该参数
      } finally {
        setDetailRestoring(false);
      }
    })();
  }, [allowed, restoredIncidentId]);

  // 当前事件的通知投递记录：详情切换或发送通知后刷新
  const loadDeliveries = useCallback(async (incidentId: string) => {
    try {
      const page = await listAlertDeliveries({
        event: "incident_notification",
        related_id: incidentId,
        limit: 5,
      });
      setDeliveries(page.items);
    } catch {
      setDeliveries([]);
    }
  }, []);

  // 当前事件关联的整改任务：按 source + source_id 精确过滤
  const loadLinkedTasks = useCallback(async (incidentId: string) => {
    try {
      const page = await listRemediationTasks({
        source: "incident",
        sourceId: incidentId,
        limit: 5,
      });
      setLinkedTasks(page.items);
    } catch {
      setLinkedTasks([]);
    }
  }, []);

  useEffect(() => {
    if (!selected) {
      setDeliveries([]);
      setLinkedTasks([]);
      setDeliveryDetail(null);
      return;
    }
    setDeliveryDetail(null);
    void loadDeliveries(selected.id);
    void loadLinkedTasks(selected.id);
  }, [selected, loadDeliveries, loadLinkedTasks]);

  useEffect(() => {
    if (!listRestored || detailRestoring) return;
    const params = new URLSearchParams();
    if (status) params.set("status", status);
    if (category) params.set("category", category);
    if (statsDays !== 7) params.set("days", String(statsDays));
    if (selected?.id) params.set("incident", selected.id);
    if (pageSize !== PAGE_SIZE) params.set("size", String(pageSize));
    if (pageIndex > 0) params.set("page", String(pageIndex + 1));
    const query = params.toString();
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}${query ? `?${query}` : ""}`,
    );
  }, [listRestored, detailRestoring, status, category, pageIndex, statsDays, selected, pageSize]);

  useEffect(() => {
    if (allowed && listRestored) void refresh();
  }, [allowed, listRestored, refresh]);

  useEffect(() => {
    if (allowed) loadStats();
  }, [allowed, loadStats]);

  function toggleCategory(value: string) {
    setCategories((prev) =>
      prev.includes(value) ? prev.filter((item) => item !== value) : [...prev, value],
    );
  }

  async function submit() {
    if (title.trim().length === 0) {
      setError("请先填写事件标题。");
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      const created = await createIncident({
        title: title.trim(),
        discovered_at: new Date(discoveredAt).toISOString(),
        categories,
        affected_count: Number(affectedCount) || 0,
        severity,
        description: description.trim(),
        measures: measures.trim(),
      });
      setSelected(created);
      setStatusDraft(created.status);
      setMeasuresDraft(created.measures);
      setTitle("");
      setCategories([]);
      setAffectedCount(0);
      setDescription("");
      setMeasures("");
      setPageIndex(0);
      await refresh();
      loadStats();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "登记事件失败，请稍后重试");
    } finally {
      setSubmitting(false);
    }
  }

  async function openDetail(incidentId: string) {
    try {
      const detail = await getIncident(incidentId);
      setSelected(detail);
      setStatusDraft(detail.status);
      setMeasuresDraft(detail.measures);
      setNotice("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "加载事件详情失败");
    }
  }

  async function patch(payload: {
    status?: string;
    measures?: string;
    notified_regulator?: boolean;
    notified_individuals?: boolean;
  }) {
    if (!selected) return;
    setSaving(true);
    setError("");
    try {
      const updated = await updateIncident(selected.id, payload);
      setSelected(updated);
      setStatusDraft(updated.status);
      await refresh();
      loadStats();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "更新事件失败");
    } finally {
      setSaving(false);
    }
  }

  async function exportReport(item: Incident) {
    setReporting(true);
    try {
      await downloadIncidentReport(item.id, item.title);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "导出报告失败");
    } finally {
      setReporting(false);
    }
  }

  /** 发送事件通知：逐通道展示送达结果，未配置通道由后端返回 422 并展示原因。 */
  async function notifySelected() {
    if (!selected) return;
    setNotifying(true);
    setNotice("");
    setError("");
    try {
      const result = await notifyIncident(selected.id);
      const text = result.channels
        .map((channel) => {
          const name = channel.channel === "webhook" ? "Webhook" : "邮件";
          if (channel.delivered) return `${name}已送达`;
          return `${name}未送达${channel.error ? `（${channel.error}）` : ""}`;
        })
        .join("；");
      setNotice(text);
      void loadDeliveries(selected.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "发送通知失败");
    } finally {
      setNotifying(false);
    }
  }

  /** 重投失败的通知记录：成功后刷新最近通知列表。 */
  async function retryDelivery(deliveryId: string) {
    if (!selected) return;
    setRetryingDelivery(deliveryId);
    setError("");
    try {
      await retryAlertDelivery(deliveryId);
      await loadDeliveries(selected.id);
      setNotice("已重新投递，结果已刷新。");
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

  /** 转整改任务：以当前事件为来源建任务，责任人为当前用户，来源 ID 供整改详情回链。 */
  async function createRemediationFromIncident() {
    if (!selected) return;
    const user = getUser();
    setRemediating(true);
    setNotice("");
    setError("");
    const lines = [
      `来源安全事件：${selected.title}`,
      `严重程度：${SEVERITY_LABEL[selected.severity]}危`,
      `影响人数：${selected.affected_count}`,
      `数据类别：${selected.categories.join("、") || "—"}`,
      `发现时间：${formatTime(selected.discovered_at)}`,
    ];
    if (selected.description) lines.push(`事件描述：${selected.description}`);
    if (selected.measures) lines.push(`已采取措施：${selected.measures}`);
    try {
      const task = await createRemediationTask({
        title: `事件整改：${selected.title}`.slice(0, 200),
        source: "incident",
        source_id: selected.id,
        severity: selected.severity,
        owner_email: user?.email ?? "",
        due_at: null,
        description: lines.join("\n").slice(0, 4000),
      });
      setNotice(`已创建整改任务：${task.title}`);
      void loadLinkedTasks(selected.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "创建整改任务失败");
    } finally {
      setRemediating(false);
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

  return (
    <AppShell active="incidents">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-2xl text-ink">个人信息安全事件</h1>
        </div>
        <div className="font-mono text-xs text-ink-muted">共 {total} 起事件</div>
      </div>

      {allowed === false ? (
        <div className="mt-10 border border-line rounded-card shadow-card bg-surface px-6 py-12 text-center">
          <p className="text-sm text-ink">当前角色无权使用事件响应</p>
          <p className="mt-2 text-xs text-ink-muted">
            事件登记与处置对合规专员、业务提交人与管理员开放，请联系管理员调整角色。
          </p>
        </div>
      ) : (
        <div className="mt-8 grid gap-8 lg:grid-cols-[1.1fr_0.9fr]">
          <section className="border border-line rounded-card shadow-card bg-surface px-5 py-5">
            <div className="flex items-center justify-between border-b border-line pb-2">
              <h2 className="font-serif text-lg text-ink">登记事件</h2>
              <span className="text-xs text-ink-muted">发现时间决定 72 小时截止</span>
            </div>

            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <label className="flex flex-col gap-1 text-xs text-ink-muted sm:col-span-2">
                事件标题（必填）
                <input
                  value={title}
                  onChange={(event) => setTitle(event.target.value)}
                  maxLength={200}
                  placeholder="例如：合作方接口未鉴权导致账号信息泄露"
                  className="h-11 w-full border border-line rounded-control bg-surface px-3 text-sm text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                发现时间（必填）
                <input
                  type="datetime-local"
                  value={discoveredAt}
                  onChange={(event) => setDiscoveredAt(event.target.value)}
                  className="h-11 w-full border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                影响人数
                <input
                  type="number"
                  min={0}
                  value={affectedCount}
                  onChange={(event) => setAffectedCount(Number(event.target.value))}
                  className="h-11 w-full border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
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
              <div className="flex flex-col gap-1 text-xs text-ink-muted sm:col-span-2">
                涉及类别
                <div className="flex flex-wrap gap-2">
                  {CATEGORIES.map((item) => {
                    const checked = categories.includes(item);
                    return (
                      <label
                        key={item}
                        className={`flex cursor-pointer items-center gap-2 border px-3 py-2 text-xs ${
                          checked ? "border-ink text-ink" : "border-line text-ink-muted"
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleCategory(item)}
                        />
                        {item}
                      </label>
                    );
                  })}
                </div>
              </div>
              <label className="flex flex-col gap-1 text-xs text-ink-muted sm:col-span-2">
                事件描述
                <textarea
                  value={description}
                  onChange={(event) => setDescription(event.target.value)}
                  rows={3}
                  maxLength={4000}
                  placeholder="说明数据流向、暴露范围与发现过程"
                  className="w-full resize-y border border-line rounded-control bg-surface px-3 py-2 text-sm leading-6 text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted sm:col-span-2">
                已采取措施
                <textarea
                  value={measures}
                  onChange={(event) => setMeasures(event.target.value)}
                  rows={2}
                  maxLength={4000}
                  placeholder="例如：已冻结接口、轮换密钥、阻断异常调用"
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
                className="h-11 border border-ink px-6 text-xs text-ink transition-colors duration-150 hover:bg-ink hover:text-paper disabled:opacity-40"
              >
                {submitting ? "正在登记…" : "登记事件"}
              </button>
            </div>
          </section>

          <section>
            {selected ? (
              <article className="border border-line rounded-card shadow-card bg-surface px-5 py-5">
                <div className="flex items-start justify-between gap-4">
                  <div>
                    <p className="font-mono text-xs text-ink-muted">
                      发现于 {formatTime(selected.discovered_at)} · {STATUS_LABEL[selected.status]}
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
                  <span
                    className={`font-mono ${
                      selected.sla.overdue ? "text-danger" : "text-ink-muted"
                    }`}
                  >
                    {slaText(selected)}
                  </span>
                  <span className="font-mono text-ink-muted">
                    截止 {formatTime(selected.sla.deadline)}
                  </span>
                  <span className="font-mono text-ink-muted">
                    影响 {selected.affected_count} 人
                  </span>
                </div>

                <dl className="mt-4 grid gap-3 border-t border-line pt-4 sm:grid-cols-2">
                  <div>
                    <dt className="text-xs text-ink-muted">通知监管</dt>
                    <dd className="mt-1 text-sm text-ink">
                      {selected.notify_regulator ? "应当通知" : "未触发阈值"}
                      <span className="ml-2 font-mono text-xs text-ink-muted">
                        {formatTime(selected.notified_regulator_at)}
                      </span>
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-ink-muted">通知个人</dt>
                    <dd className="mt-1 text-sm text-ink">
                      {selected.notify_individuals ? "应当通知" : "未触发阈值"}
                      <span className="ml-2 font-mono text-xs text-ink-muted">
                        {formatTime(selected.notified_individuals_at)}
                      </span>
                    </dd>
                  </div>
                </dl>

                <div className="mt-4 flex flex-col gap-3 border-t border-line pt-4">
                  <label className="flex flex-col gap-1 text-xs text-ink-muted">
                    处置状态
                    <select
                      value={statusDraft}
                      onChange={(event) => setStatusDraft(event.target.value)}
                      className="h-11 w-full border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                    >
                      {Object.entries(STATUS_LABEL).map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="flex flex-col gap-1 text-xs text-ink-muted">
                    已采取措施
                    <textarea
                      value={measuresDraft}
                      onChange={(event) => setMeasuresDraft(event.target.value)}
                      rows={2}
                      className="w-full resize-y border border-line rounded-control bg-surface px-3 py-2 text-sm leading-6 text-ink outline-none focus:border-ink"
                    />
                  </label>
                  <div className="flex flex-wrap items-center gap-4">
                    <button
                      type="button"
                      onClick={() =>
                        void patch({ status: statusDraft, measures: measuresDraft })
                      }
                      disabled={saving}
                      className="h-11 border border-ink px-4 text-xs text-ink transition-colors duration-150 hover:bg-ink hover:text-paper disabled:opacity-40"
                    >
                      保存进展
                    </button>
                    <button
                      type="button"
                      onClick={() => void patch({ notified_regulator: true })}
                      disabled={saving || Boolean(selected.notified_regulator_at)}
                      className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:text-ink-muted/40 disabled:no-underline"
                    >
                      标记已上报监管
                    </button>
                    <button
                      type="button"
                      onClick={() => void patch({ notified_individuals: true })}
                      disabled={saving || Boolean(selected.notified_individuals_at)}
                      className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:text-ink-muted/40 disabled:no-underline"
                    >
                      标记已通知个人
                    </button>
                    <button
                      type="button"
                      onClick={() => void exportReport(selected)}
                      disabled={reporting}
                      className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                    >
                      {reporting ? "正在导出…" : "导出报送草稿"}
                    </button>
                    <button
                      type="button"
                      onClick={() => void notifySelected()}
                      disabled={notifying}
                      className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                    >
                      {notifying ? "正在发送…" : "发送通知"}
                    </button>
                    <button
                      type="button"
                      onClick={() => void createRemediationFromIncident()}
                      disabled={remediating}
                      className="text-xs text-ink underline underline-offset-4 hover:text-accent disabled:opacity-40"
                    >
                      {remediating ? "正在创建…" : "转整改任务"}
                    </button>
                  </div>
                  {notice ? (
                    <p role="status" className="text-xs text-ink-muted">
                      {notice}
                    </p>
                  ) : null}
                  <div className="border-t border-line pt-3">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs text-ink-muted">最近通知记录</p>
                      <Link
                        href={`/deliveries?related=${selected.id}`}
                        className="text-xs text-ink-muted underline underline-offset-4 hover:text-accent"
                      >
                        查看全部
                      </Link>
                    </div>
                    {deliveries.length === 0 ? (
                      <p className="mt-1 text-xs text-ink-muted">
                        尚未发送通知，或通知记录不可读。
                      </p>
                    ) : (
                      <ul className="mt-1 space-y-1 text-xs text-ink-muted">
                        {deliveries.map((item) => (
                          <li key={item.id} className="flex flex-wrap gap-x-3">
                            <span className="font-mono">{formatTime(item.created_at)}</span>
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
                  <div className="border-t border-line pt-3">
                    <div className="flex items-center justify-between">
                      <p className="text-xs text-ink-muted">关联整改任务</p>
                      <Link
                        href="/remediation"
                        className="text-xs text-accent underline underline-offset-4"
                      >
                        整改工作台
                      </Link>
                    </div>
                    {linkedTasks.length === 0 ? (
                      <p className="mt-1 text-xs text-ink-muted">
                        尚未创建整改任务。
                      </p>
                    ) : (
                      <ul className="mt-1 space-y-1 text-xs text-ink-muted">
                        {linkedTasks.map((task) => (
                          <li key={task.id} className="flex flex-wrap gap-x-3">
                            <span className="text-ink">{task.title}</span>
                            <span>
                              {REMEDIATION_STATUS_LABEL[task.status] ?? task.status}
                            </span>
                            <span className="font-mono">
                              责任人 {task.owner_email || "未指定"}
                            </span>
                            <span className={task.overdue ? "text-danger" : "font-mono"}>
                              {task.due_at ? `截止 ${formatTime(task.due_at)}` : "无期限"}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              </article>
            ) : null}

            {stats ? (
              <div className={`${selected ? "mt-6" : ""} rounded-card border border-line bg-surface px-5 py-4 shadow-card`}>
                <div className="flex flex-wrap items-end gap-x-8 gap-y-3">
                  <div>
                    <p className="text-xs text-ink-muted">事件总数</p>
                    <p className="mt-1 font-mono text-lg text-ink">{stats.total}</p>
                  </div>
                  <div>
                    <p className="text-xs text-ink-muted">高严重度</p>
                    <p
                      className={`mt-1 font-mono text-lg ${
                        stats.by_severity.high > 0 ? "text-danger" : "text-ink"
                      }`}
                    >
                      {stats.by_severity.high}
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-ink-muted">待上报逾期</p>
                    <p
                      className={`mt-1 font-mono text-lg ${
                        stats.overdue_regulator > 0 ? "text-danger" : "text-ink"
                      }`}
                    >
                      {stats.overdue_regulator}
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-ink-muted">应通知 / 已上报监管</p>
                    <p className="mt-1 font-mono text-lg text-ink">
                      {stats.notify_required} / {stats.notified_regulator}
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-ink-muted">整改覆盖 / 关联任务</p>
                    <p className="mt-1 font-mono text-lg text-ink">
                      {stats.incidents_with_remediation} / {stats.remediation_tasks}
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-ink-muted">状态分布</p>
                    <p className="mt-1 font-mono text-xs text-ink-muted">
                      {STATUS_LABEL.reported} {stats.by_status.reported ?? 0} ·{" "}
                      {STATUS_LABEL.assessing} {stats.by_status.assessing ?? 0} ·{" "}
                      {STATUS_LABEL.notifying} {stats.by_status.notifying ?? 0} ·{" "}
                      {STATUS_LABEL.closed} {stats.by_status.closed ?? 0}
                    </p>
                  </div>
                  <div>
                    <p className="text-xs text-ink-muted">类别分布</p>
                    <p className="mt-1 flex max-w-[28ch] flex-wrap items-center gap-x-2 gap-y-1 font-mono text-xs text-ink-muted">
                      {Object.keys(stats.by_category).length > 0 ? (
                        <>
                          {Object.entries(stats.by_category)
                            .slice(0, showAllCategories ? undefined : 5)
                            .map(([name, count]) => (
                              <button
                                key={name}
                                type="button"
                                onClick={() => {
                                  setCategory(category === name ? "" : name);
                                  setPageIndex(0);
                                }}
                                className={`underline-offset-4 hover:text-ink ${
                                  category === name
                                    ? "text-ink underline"
                                    : "hover:underline"
                                }`}
                              >
                                {name} {count}
                              </button>
                            ))}
                          {Object.keys(stats.by_category).length > 5 ? (
                            <button
                              type="button"
                              onClick={() => setShowAllCategories((value) => !value)}
                              className="text-ink-muted underline underline-offset-4 hover:text-ink"
                            >
                              {showAllCategories
                                ? "收起"
                                : `展开全部（${Object.keys(stats.by_category).length}）`}
                            </button>
                          ) : null}
                        </>
                      ) : (
                        <span>—</span>
                      )}
                    </p>
                  </div>
                  <div className="ml-auto">
                    <div className="flex items-center justify-end gap-3">
                      <p className="text-xs text-ink-muted">近 {statsDays} 天登记</p>
                      <div className="flex items-center gap-2 text-xs">
                        {[7, 30, 90].map((option) => (
                          <button
                            key={option}
                            type="button"
                            onClick={() => setStatsDays(option)}
                            className={`font-mono underline underline-offset-4 ${
                              statsDays === option
                                ? "text-ink"
                                : "text-ink-muted hover:text-ink"
                            }`}
                          >
                            {option}
                          </button>
                        ))}
                      </div>
                    </div>
                    <div
                      className={`mt-1 flex h-8 max-w-full items-end overflow-x-auto ${
                        statsDays <= 7 ? "gap-1" : "gap-[2px]"
                      }`}
                    >
                      {stats.trend.map((point) => (
                        <span
                          key={point.date}
                          title={`${point.date} · ${point.count} 条`}
                          className={`${
                            statsDays <= 7 ? "w-2.5" : statsDays <= 30 ? "w-1.5" : "w-1"
                          } ${point.count > 0 ? "bg-ink" : "bg-line"}`}
                          style={{
                            height: `${Math.max(
                              3,
                              Math.round(
                                (point.count /
                                  Math.max(1, ...stats.trend.map((row) => row.count))) *
                                  32,
                              ),
                            )}px`,
                          }}
                        />
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            ) : null}

            <div className={`${selected ? "mt-6" : ""} ${stats ? "mt-6" : ""} flex flex-wrap items-center justify-between gap-3 border-b border-line pb-2`}>
              <h2 className="font-serif text-lg text-ink">事件列表</h2>
              {category ? (
                <button
                  type="button"
                  onClick={() => {
                    setCategory("");
                    setPageIndex(0);
                  }}
                  className="h-9 border border-line rounded-control px-3 text-xs text-ink"
                >
                  类别：{category} ×
                </button>
              ) : null}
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
            </div>

            {loading ? (
              <p className="py-8 text-xs text-ink-muted">正在加载…</p>
            ) : items.length === 0 ? (
              <div className="py-12 text-center">
                <p className="text-sm text-ink">没有符合条件的事件</p>
                <p className="mt-2 text-xs text-ink-muted">
                  调整状态或类别筛选，或在左侧登记一起新事件。
                </p>
              </div>
            ) : (
              <ul className="mt-2">
                {items.map((item) => (
                  <li key={item.id} className="border-b border-line">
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
                        <span
                          className={`font-mono text-xs ${
                            item.sla.overdue ? "text-danger" : "text-ink-muted"
                          }`}
                        >
                          {slaText(item)}
                        </span>
                        <span className="font-mono text-xs text-ink-muted">
                          {STATUS_LABEL[item.status]}
                        </span>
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
    </AppShell>
  );
}
