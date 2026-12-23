"use client";

import { Fragment, useCallback, useEffect, useRef, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  createApiKey,
  exportOpenApiRequestLogs,
  getApiKeyUsageHistory,
  getOpenApiMeta,
  getUser,
  listApiKeys,
  listOpenApiRequestLogs,
  revokeApiKey,
  updateApiKeyLimits,
} from "@/lib/api";
import type {
  ApiKeyCreated,
  ApiKeyItem,
  ApiKeyListItem,
  ApiKeyUsagePoint,
  OpenApiMeta,
  OpenApiRequestLogItem,
} from "@/lib/types";

const PAGE_SIZE = 20;
const PAGE_SIZES = [20, 50, 100];
// 与后端流水导出上限保持一致：超出部分会被截断
const EXPORT_LIMIT = 5000;
const AUTO_REFRESH_MS = 15_000;
const OPEN_API_ROLES = ["platform_admin", "tenant_admin", "auditor"];
const MANAGE_ROLES = ["platform_admin", "tenant_admin"];
// 与后端 OPEN_API_SCOPES 保持一致：Key 只读权限范围
const PERMISSION_OPTIONS = [
  { value: "review:read", label: "读取审查结果" },
  { value: "report:read", label: "读取报告与统计" },
];
const STATUS_OPTIONS = [
  { value: "", label: "全部状态码" },
  { value: "200", label: "200 成功" },
  { value: "401", label: "401 未认证" },
  { value: "403", label: "403 权限不足" },
  { value: "404", label: "404 不存在" },
  { value: "429", label: "429 限流" },
  { value: "500", label: "500 服务错误" },
];
// 地址栏只接受下拉里的固定状态码，避免把任意数字透传给接口
const STATUS_VALUES = STATUS_OPTIONS.map((option) => option.value).filter(Boolean);
const DATE_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

type LogFilters = {
  keyId: string;
  statusCode: string;
  since: string;
  until: string;
};

const EMPTY_LOG_FILTERS: LogFilters = {
  keyId: "",
  statusCode: "",
  since: "",
  until: "",
};

type LimitDraft = { qps: string; quota: string };

function formatTime(value: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", { hour12: false });
}

function statusTone(code: number): string {
  if (code >= 500) return "text-danger";
  if (code === 401 || code === 403) return "text-danger";
  if (code >= 400) return "text-warn";
  return "text-ok";
}

function keyState(item: ApiKeyItem): { label: string; tone: string } {
  if (item.revoked_at) return { label: "已吊销", tone: "text-danger" };
  if (item.expires_at && new Date(item.expires_at).getTime() <= Date.now()) {
    return { label: "已过期", tone: "text-warn" };
  }
  return { label: "有效", tone: "text-ok" };
}

function parseLimit(
  raw: string,
  max: number,
): { value: number | null; error: string } {
  const text = raw.trim();
  if (text === "") return { value: null, error: "" };
  const parsed = Number(text);
  if (!Number.isInteger(parsed) || parsed < 0 || parsed > max) {
    return { value: null, error: `需为 0–${max} 的整数，留空表示跟随全局` };
  }
  return { value: parsed, error: "" };
}

/** 日期输入控件的值：按本地时区格式化为 YYYY-MM-DD。 */
function dateInputValue(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

/** 从地址栏读取请求流水筛选、页码与页大小；非法值回落默认，保证分享/刷新后视图可还原。 */
function readLogListState(): LogFilters & { page: number; pageSize: number } {
  if (typeof window === "undefined") {
    return { ...EMPTY_LOG_FILTERS, page: 0, pageSize: PAGE_SIZE };
  }
  const params = new URLSearchParams(window.location.search);
  const rawPage = Number.parseInt(params.get("page") ?? "1", 10);
  const page = Number.isInteger(rawPage) && rawPage >= 1 ? rawPage - 1 : 0;
  const rawSize = Number.parseInt(params.get("size") ?? String(PAGE_SIZE), 10);
  const rawStatus = params.get("status") ?? "";
  const date = (value: string | null): string => {
    const text = (value ?? "").trim();
    if (!DATE_PATTERN.test(text)) return "";
    const parsed = new Date(`${text}T00:00:00`);
    // 回写比对可挡住 2026-02-31 这类被 Date 自动进位的假日期
    if (Number.isNaN(parsed.getTime())) return "";
    return dateInputValue(parsed) === text ? text : "";
  };
  return {
    page,
    pageSize: PAGE_SIZES.includes(rawSize) ? rawSize : PAGE_SIZE,
    keyId: (params.get("key") ?? "").trim().slice(0, 64),
    statusCode: STATUS_VALUES.includes(rawStatus) ? rawStatus : "",
    since: date(params.get("since")),
    until: date(params.get("until")),
  };
}

export default function OpenApiPage() {
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [canManage, setCanManage] = useState(false);

  const [meta, setMeta] = useState<OpenApiMeta | null>(null);
  const [metaError, setMetaError] = useState("");

  const [keys, setKeys] = useState<ApiKeyListItem[]>([]);
  const [keysDenied, setKeysDenied] = useState(false);
  const [keysError, setKeysError] = useState("");
  const [keysLoading, setKeysLoading] = useState(false);
  const [created, setCreated] = useState<ApiKeyCreated | null>(null);
  const [copied, setCopied] = useState(false);
  const [limits, setLimits] = useState<Record<string, LimitDraft>>({});
  const [savingKeyId, setSavingKeyId] = useState("");
  const [revokingKeyId, setRevokingKeyId] = useState("");
  const [usageTrendKeyId, setUsageTrendKeyId] = useState("");
  const [usageTrendDays, setUsageTrendDays] = useState(30);
  const [usageTrendPoints, setUsageTrendPoints] = useState<ApiKeyUsagePoint[]>([]);
  const [usageTrendLoading, setUsageTrendLoading] = useState(false);
  const [usageTrendError, setUsageTrendError] = useState("");
  // 快速切换 Key/窗口时丢弃过期响应
  const usageTrendSeq = useRef(0);

  const [form, setForm] = useState({
    name: "",
    permissions: ["review:read", "report:read"],
    expiresAt: "",
    qps: "",
    quota: "",
  });
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState("");

  const [items, setItems] = useState<OpenApiRequestLogItem[]>([]);
  const [total, setTotal] = useState(0);
  const [pageIndex, setPageIndex] = useState(0);
  const [pageSize, setPageSize] = useState(PAGE_SIZE);
  // 页码跳转输入草稿：跳转后清空，占位符显示当前页
  const [pageJumpDraft, setPageJumpDraft] = useState("");
  const [logDraft, setLogDraft] = useState<LogFilters>(EMPTY_LOG_FILTERS);
  const [logFilters, setLogFilters] = useState<LogFilters>(EMPTY_LOG_FILTERS);
  const [logsLoading, setLogsLoading] = useState(true);
  const [logsError, setLogsError] = useState("");
  const [logsNotice, setLogsNotice] = useState("");
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [exporting, setExporting] = useState(false);
  // 地址栏恢复完成前不发请求，避免先拉默认视图再纠正
  const [logRestored, setLogRestored] = useState(false);

  useEffect(() => {
    const user = getUser();
    const roles = user?.roles ?? [];
    setAllowed(
      Boolean(
        user && (user.is_superuser || roles.some((role) => OPEN_API_ROLES.includes(role))),
      ),
    );
    setCanManage(
      Boolean(
        user && (user.is_superuser || roles.some((role) => MANAGE_ROLES.includes(role))),
      ),
    );
  }, []);

  useEffect(() => {
    if (!allowed) return;
    void getOpenApiMeta()
      .then((data) => {
        setMeta(data);
        setMetaError("");
      })
      .catch((err) => {
        setMetaError(err instanceof ApiError ? err.message : "加载开放接口元信息失败");
      });
  }, [allowed]);

  const refreshKeys = useCallback(async () => {
    if (!canManage) return;
    setKeysLoading(true);
    try {
      const list = await listApiKeys();
      setKeys(list);
      setLimits(
        Object.fromEntries(
          list.map((item) => [
            item.id,
            {
              qps: item.rate_limit_qps === null ? "" : String(item.rate_limit_qps),
              quota: item.daily_quota === null ? "" : String(item.daily_quota),
            },
          ]),
        ),
      );
      setKeysError("");
      setKeysDenied(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setKeysDenied(true);
      } else {
        setKeysError(err instanceof ApiError ? err.message : "加载 API Key 列表失败");
      }
    } finally {
      setKeysLoading(false);
    }
  }, [canManage]);

  useEffect(() => {
    if (allowed && canManage) void refreshKeys();
  }, [allowed, canManage, refreshKeys]);

  const refreshLogs = useCallback(
    async (silent = false) => {
      if (!silent) setLogsLoading(true);
      try {
        const page = await listOpenApiRequestLogs({
          apiKeyId: logFilters.keyId.trim() || undefined,
          statusCode: logFilters.statusCode ? Number(logFilters.statusCode) : undefined,
          since: logFilters.since ? `${logFilters.since}T00:00:00` : undefined,
          until: logFilters.until ? `${logFilters.until}T23:59:59` : undefined,
          limit: pageSize,
          offset: pageIndex * pageSize,
        });
        setItems(page.items);
        setTotal(page.total);
        setLogsError("");
        // 地址栏带来的页码可能越界：钳制到最后一页（无记录时回第 1 页）
        const lastPage = Math.max(0, Math.ceil(page.total / pageSize) - 1);
        if (pageIndex > lastPage) setPageIndex(lastPage);
      } catch (err) {
        if (err instanceof ApiError && err.status === 403) {
          setAllowed(false);
        } else {
          setLogsError(err instanceof ApiError ? err.message : "加载请求流水失败");
        }
      } finally {
        if (!silent) setLogsLoading(false);
      }
    },
    [logFilters, pageIndex, pageSize],
  );

  useEffect(() => {
    const state = readLogListState();
    const filters: LogFilters = {
      keyId: state.keyId,
      statusCode: state.statusCode,
      since: state.since,
      until: state.until,
    };
    // 草稿与已应用筛选一起还原，避免刷新后输入框与结果不一致
    setLogDraft(filters);
    setLogFilters(filters);
    setPageIndex(state.page);
    setPageSize(state.pageSize);
    setLogRestored(true);
  }, []);

  useEffect(() => {
    if (!logRestored) return;
    const params = new URLSearchParams();
    if (logFilters.keyId.trim()) params.set("key", logFilters.keyId.trim());
    if (logFilters.statusCode) params.set("status", logFilters.statusCode);
    if (logFilters.since) params.set("since", logFilters.since);
    if (logFilters.until) params.set("until", logFilters.until);
    if (pageSize !== PAGE_SIZE) params.set("size", String(pageSize));
    if (pageIndex > 0) params.set("page", String(pageIndex + 1));
    const query = params.toString();
    window.history.replaceState(
      null,
      "",
      `${window.location.pathname}${query ? `?${query}` : ""}`,
    );
  }, [logRestored, logFilters, pageIndex, pageSize]);

  useEffect(() => {
    if (allowed && logRestored) void refreshLogs();
  }, [allowed, logRestored, refreshLogs]);

  // 自动刷新走静默模式：不置加载态，避免表格每 15 秒闪成「正在加载…」
  useEffect(() => {
    if (!allowed || !autoRefresh) return;
    const timer = window.setInterval(() => void refreshLogs(true), AUTO_REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [allowed, autoRefresh, refreshLogs]);

  const loadUsageTrend = useCallback(async (keyId: string, days: number) => {
    const seq = ++usageTrendSeq.current;
    setUsageTrendKeyId(keyId);
    setUsageTrendPoints([]);
    setUsageTrendError("");
    setUsageTrendLoading(true);
    try {
      const points = await getApiKeyUsageHistory(keyId, days);
      if (usageTrendSeq.current !== seq) return;
      setUsageTrendPoints(points);
    } catch (err) {
      if (usageTrendSeq.current !== seq) return;
      setUsageTrendError(
        err instanceof ApiError ? err.message : "加载用量趋势失败，请稍后重试",
      );
    } finally {
      if (usageTrendSeq.current === seq) setUsageTrendLoading(false);
    }
  }, []);

  function toggleUsageTrend(keyId: string) {
    if (usageTrendKeyId === keyId) {
      usageTrendSeq.current += 1;
      setUsageTrendKeyId("");
      setUsageTrendPoints([]);
      setUsageTrendError("");
      setUsageTrendLoading(false);
      return;
    }
    void loadUsageTrend(keyId, usageTrendDays);
  }

  function changeUsageTrendDays(days: number) {
    setUsageTrendDays(days);
    if (usageTrendKeyId) void loadUsageTrend(usageTrendKeyId, days);
  }

  async function exportLogs() {
    setExporting(true);
    setLogsNotice("");
    try {
      await exportOpenApiRequestLogs({
        apiKeyId: logFilters.keyId.trim() || undefined,
        statusCode: logFilters.statusCode ? Number(logFilters.statusCode) : undefined,
        since: logFilters.since ? `${logFilters.since}T00:00:00` : undefined,
        until: logFilters.until ? `${logFilters.until}T23:59:59` : undefined,
      });
      setLogsError("");
      if (total > EXPORT_LIMIT) {
        setLogsNotice(
          `当前筛选共 ${total} 条，CSV 仅包含最近 ${EXPORT_LIMIT} 条；请缩小时间范围后分批导出。`,
        );
      }
    } catch (err) {
      setLogsError(err instanceof ApiError ? err.message : "导出请求流水失败");
    } finally {
      setExporting(false);
    }
  }

  function togglePermission(value: string) {
    setForm((current) => ({
      ...current,
      permissions: current.permissions.includes(value)
        ? current.permissions.filter((permission) => permission !== value)
        : [...current.permissions, value],
    }));
  }

  async function submitCreate() {
    if (form.permissions.length === 0) {
      setFormError("至少选择一个权限范围");
      return;
    }
    const qps = parseLimit(form.qps, 1000);
    if (qps.error) {
      setFormError(`QPS 覆盖${qps.error}`);
      return;
    }
    const quota = parseLimit(form.quota, 1_000_000);
    if (quota.error) {
      setFormError(`每日额度覆盖${quota.error}`);
      return;
    }
    setCreating(true);
    setFormError("");
    setCreated(null);
    setCopied(false);
    try {
      const result = await createApiKey({
        name: form.name.trim(),
        permissions: form.permissions,
        expires_at: form.expiresAt ? `${form.expiresAt}T23:59:59` : null,
        rate_limit_qps: qps.value,
        daily_quota: quota.value,
      });
      setCreated(result);
      setForm({
        name: "",
        permissions: ["review:read", "report:read"],
        expiresAt: "",
        qps: "",
        quota: "",
      });
      await refreshKeys();
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "签发 API Key 失败");
    } finally {
      setCreating(false);
    }
  }

  async function saveLimits(item: ApiKeyListItem) {
    const draft = limits[item.id] ?? { qps: "", quota: "" };
    const qps = parseLimit(draft.qps, 1000);
    if (qps.error) {
      setKeysError(`QPS 覆盖${qps.error}`);
      return;
    }
    const quota = parseLimit(draft.quota, 1_000_000);
    if (quota.error) {
      setKeysError(`每日额度覆盖${quota.error}`);
      return;
    }
    setSavingKeyId(item.id);
    setKeysError("");
    try {
      await updateApiKeyLimits(item.id, {
        rate_limit_qps: qps.value,
        daily_quota: quota.value,
      });
      // 生效每日配额由服务端按「覆盖回落全局」计算，改后重拉列表以刷新显示
      await refreshKeys();
    } catch (err) {
      setKeysError(err instanceof ApiError ? err.message : "保存限流覆盖失败");
    } finally {
      setSavingKeyId("");
    }
  }

  async function revokeKey(item: ApiKeyListItem) {
    const label = item.name || item.key_prefix;
    if (!window.confirm(`确定吊销 Key「${label}」？吊销后立即失效，且不可恢复。`)) return;
    setRevokingKeyId(item.id);
    setKeysError("");
    try {
      await revokeApiKey(item.id);
      await refreshKeys();
    } catch (err) {
      setKeysError(err instanceof ApiError ? err.message : "吊销 API Key 失败");
    } finally {
      setRevokingKeyId("");
    }
  }

  async function copyKey(value: string) {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  function setLimitField(keyId: string, field: keyof LimitDraft, value: string) {
    setLimits((current) => ({
      ...current,
      [keyId]: { ...(current[keyId] ?? { qps: "", quota: "" }), [field]: value },
    }));
  }

  function applyFilters() {
    setLogsNotice("");
    setPageIndex(0);
    setLogFilters(logDraft);
  }

  function resetFilters() {
    setLogsNotice("");
    setLogDraft(EMPTY_LOG_FILTERS);
    setPageIndex(0);
    setLogFilters(EMPTY_LOG_FILTERS);
  }

  const pageCount = Math.max(1, Math.ceil(total / pageSize));

  /** 页码跳转：按 1 起解析，空/非数字不动作，越界钳到首/末页，跳转后清空输入。 */
  function jumpToPage() {
    const target = Number.parseInt(pageJumpDraft, 10);
    if (Number.isNaN(target)) return;
    setPageIndex(Math.min(Math.max(target, 1), pageCount) - 1);
    setPageJumpDraft("");
  }

  const subsetUrl = meta ? meta.docs.replace(/\/docs$/, "/open/v1/openapi.json") : "#";

  return (
    <AppShell active="open-api">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-serif text-2xl text-ink">开放接口</h1>
        </div>
        <div className="font-mono text-xs text-ink-muted">共 {total} 条请求流水</div>
      </div>

      {allowed === false ? (
        <div className="mt-10 border border-line rounded-card shadow-card bg-surface px-6 py-12 text-center">
          <p className="text-sm text-ink">当前角色无权查看开放接口管理</p>
          <p className="mt-2 text-xs text-ink-muted">
            开放接口管理仅对平台管理员、租户管理员与只读审计员开放，请联系管理员调整角色。
          </p>
        </div>
      ) : (
        <>
          <section className="mt-8 border border-line rounded-card shadow-card bg-surface px-5 py-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm text-ink">接入信息</h2>
              <span className="font-mono text-xs text-ink-muted">公开端点 · 无需 API Key</span>
            </div>
            {metaError ? (
              <p role="alert" className="mt-3 border-l-2 border-danger pl-3 text-xs text-danger">
                {metaError}
              </p>
            ) : meta ? (
              <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-3 text-xs sm:grid-cols-4">
                <div>
                  <dt className="text-ink-muted">接口版本</dt>
                  <dd className="mt-0.5 font-mono text-ink">{meta.version}</dd>
                </div>
                <div>
                  <dt className="text-ink-muted">应用版本</dt>
                  <dd className="mt-0.5 font-mono text-ink">{meta.app_version}</dd>
                </div>
                <div>
                  <dt className="text-ink-muted">弃用状态</dt>
                  <dd className={`mt-0.5 ${meta.deprecated ? "text-warn" : "text-ok"}`}>
                    {meta.deprecated
                      ? `已宣布弃用${meta.sunset_at ? ` · ${meta.sunset_at} 停用` : ""}`
                      : "正常服务"}
                  </dd>
                </div>
                <div>
                  <dt className="text-ink-muted">文档入口</dt>
                  <dd className="mt-0.5">
                    <a
                      href={meta.docs}
                      target="_blank"
                      rel="noreferrer"
                      className="text-ink underline underline-offset-4 hover:text-accent"
                    >
                      Swagger UI
                    </a>
                    <span className="px-1 text-line">/</span>
                    <a
                      href={subsetUrl}
                      target="_blank"
                      rel="noreferrer"
                      className="text-ink underline underline-offset-4 hover:text-accent"
                    >
                      OpenAPI 子集
                    </a>
                  </dd>
                </div>
              </dl>
            ) : (
              <p className="mt-3 text-xs text-ink-muted">正在加载…</p>
            )}
          </section>

          <section className="mt-8">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2">
              <h2 className="text-sm text-ink">API Key 管理</h2>
              <span className="text-xs text-ink-muted">
                明文只在签发时显示一次 · 单租户最多 20 个有效 Key
              </span>
            </div>

            {!canManage ? (
              <p className="mt-4 text-xs text-ink-muted">
                当前角色无权管理 API Key：签发、吊销与限流配置仅对平台管理员与租户管理员开放，你仍可查看下方的请求流水。
              </p>
            ) : keysDenied ? (
              <div className="mt-4 border border-line rounded-card shadow-card bg-surface px-5 py-6 text-center">
                <p className="text-sm text-ink">当前账号缺少 Key 管理权限</p>
                <p className="mt-2 text-xs text-ink-muted">
                  管理 API Key 需要 apikey:manage 权限，请联系平台管理员调整角色。
                </p>
              </div>
            ) : (
              <>
                <div className="mt-4 border border-line rounded-card shadow-card bg-surface px-5 py-4">
                  <p className="text-xs text-ink">签发新 Key</p>
                  <div className="mt-3 flex flex-wrap items-end gap-4">
                    <label className="flex flex-col gap-1 text-xs text-ink-muted">
                      名称
                      <input
                        type="text"
                        value={form.name}
                        onChange={(event) => setForm({ ...form, name: event.target.value })}
                        maxLength={100}
                        placeholder="如：CRM 集成"
                        className="h-9 w-[200px] border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                      />
                    </label>
                    <div className="flex flex-col gap-1 text-xs text-ink-muted">
                      权限范围
                      <div className="flex h-9 items-center gap-4">
                        {PERMISSION_OPTIONS.map((option) => (
                          <label
                            key={option.value}
                            className="flex items-center gap-1.5 text-xs text-ink"
                          >
                            <input
                              type="checkbox"
                              checked={form.permissions.includes(option.value)}
                              onChange={() => togglePermission(option.value)}
                              className="accent-ink"
                            />
                            {option.label}
                          </label>
                        ))}
                      </div>
                    </div>
                    <label className="flex flex-col gap-1 text-xs text-ink-muted">
                      到期日期
                      <input
                        type="date"
                        value={form.expiresAt}
                        onChange={(event) => setForm({ ...form, expiresAt: event.target.value })}
                        className="h-9 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                      />
                    </label>
                    <label className="flex flex-col gap-1 text-xs text-ink-muted">
                      QPS 覆盖
                      <input
                        type="number"
                        min={0}
                        max={1000}
                        value={form.qps}
                        onChange={(event) => setForm({ ...form, qps: event.target.value })}
                        placeholder="跟随全局"
                        className="h-9 w-[110px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                      />
                    </label>
                    <label className="flex flex-col gap-1 text-xs text-ink-muted">
                      每日额度覆盖
                      <input
                        type="number"
                        min={0}
                        max={1000000}
                        value={form.quota}
                        onChange={(event) => setForm({ ...form, quota: event.target.value })}
                        placeholder="跟随全局"
                        className="h-9 w-[130px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                      />
                    </label>
                    <button
                      type="button"
                      onClick={() => void submitCreate()}
                      disabled={creating}
                      className="h-9 border border-ink px-4 text-xs text-ink transition-colors duration-150 hover:bg-ink hover:text-paper disabled:opacity-40"
                    >
                      {creating ? "正在签发…" : "签发 Key"}
                    </button>
                  </div>
                  {formError ? (
                    <p
                      role="alert"
                      className="mt-3 border-l-2 border-danger pl-3 text-xs text-danger"
                    >
                      {formError}
                    </p>
                  ) : null}
                </div>

                {created ? (
                  <div className="mt-4 border-l-2 border-accent bg-surface px-5 py-4">
                    <p className="text-xs text-ink">
                      Key「{created.name || created.key_prefix}」已签发 —— 请立即复制保存，明文只显示这一次。
                    </p>
                    <div className="mt-2 flex flex-wrap items-center gap-3">
                      <code className="break-all font-mono text-xs text-accent">{created.key}</code>
                      <button
                        type="button"
                        onClick={() => void copyKey(created.key)}
                        className="h-8 border border-ink px-3 text-xs text-ink transition-colors duration-150 hover:bg-ink hover:text-paper"
                      >
                        {copied ? "已复制" : "复制"}
                      </button>
                    </div>
                    <button
                      type="button"
                      onClick={() => setCreated(null)}
                      className="mt-2 text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                    >
                      我已保存，隐藏明文
                    </button>
                  </div>
                ) : null}

                {keysError ? (
                  <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
                    {keysError}
                  </p>
                ) : null}

                <div className="mt-6">
                  {keysLoading ? (
                    <p className="py-10 text-xs text-ink-muted">正在加载…</p>
                  ) : keys.length === 0 ? (
                    <div className="py-14 text-center">
                      <p className="text-sm text-ink">尚未签发任何 API Key</p>
                      <p className="mt-2 text-xs text-ink-muted">
                        使用上方表单签发第一把 Key；明文只在创建响应中出现一次，落库仅存哈希。
                      </p>
                    </div>
                  ) : (
                    <table className="w-full border-collapse text-left">
                      <thead>
                        <tr className="border-b border-line text-xs uppercase tracking-wider text-ink-muted">
                          <th className="py-2 pr-4 font-normal">名称</th>
                          <th className="hidden py-2 pr-4 font-normal xl:table-cell">权限</th>
                          <th className="py-2 pr-4 font-normal">限流覆盖</th>
                          <th className="hidden py-2 pr-4 font-normal lg:table-cell">今日用量</th>
                          <th className="hidden py-2 pr-4 font-normal lg:table-cell">最近使用</th>
                          <th className="py-2 pr-4 font-normal">状态</th>
                          <th className="py-2 font-normal">操作</th>
                        </tr>
                      </thead>
                      <tbody>
                        {keys.map((item) => {
                          const state = keyState(item);
                          const draft = limits[item.id] ?? { qps: "", quota: "" };
                          const revoked = Boolean(item.revoked_at);
                          const usageExhausted =
                            item.daily_limit > 0 && item.usage_today >= item.daily_limit;
                          const trendOpen = usageTrendKeyId === item.id;
                          const trendPoints = trendOpen ? usageTrendPoints : [];
                          const trendMax = Math.max(1, ...trendPoints.map((point) => point.count));
                          const trendTotal = trendPoints.reduce(
                            (sum, point) => sum + point.count,
                            0,
                          );
                          const trendPeak = trendPoints.reduce<ApiKeyUsagePoint | null>(
                            (best, point) => (best === null || point.count > best.count ? point : best),
                            null,
                          );
                          return (
                            <Fragment key={item.id}>
                            <tr className="border-b border-line align-top">
                              <td className="py-3 pr-4 text-xs">
                                <span className="block text-ink">{item.name || "未命名 Key"}</span>
                                <span className="mt-0.5 block font-mono text-xs text-ink-muted">
                                  {item.key_prefix}…
                                </span>
                                {item.created_by_email ? (
                                  <span className="block font-mono text-xs text-ink-muted">
                                    {item.created_by_email}
                                  </span>
                                ) : null}
                              </td>
                              <td className="hidden py-3 pr-4 font-mono text-xs text-ink-muted xl:table-cell">
                                {item.permissions.join(" · ") || "—"}
                              </td>
                              <td className="py-3 pr-4">
                                <div className="flex flex-wrap items-center gap-2">
                                  <label className="flex items-center gap-1 text-xs text-ink-muted">
                                    QPS
                                    <input
                                      type="number"
                                      min={0}
                                      max={1000}
                                      value={draft.qps}
                                      onChange={(event) =>
                                        setLimitField(item.id, "qps", event.target.value)
                                      }
                                      disabled={revoked}
                                      placeholder="全局"
                                      className="h-8 w-[72px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink disabled:opacity-40"
                                    />
                                  </label>
                                  <label className="flex items-center gap-1 text-xs text-ink-muted">
                                    日额度
                                    <input
                                      type="number"
                                      min={0}
                                      max={1000000}
                                      value={draft.quota}
                                      onChange={(event) =>
                                        setLimitField(item.id, "quota", event.target.value)
                                      }
                                      disabled={revoked}
                                      placeholder="全局"
                                      className="h-8 w-[88px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink disabled:opacity-40"
                                    />
                                  </label>
                                  <button
                                    type="button"
                                    onClick={() => void saveLimits(item)}
                                    disabled={revoked || savingKeyId === item.id}
                                    className="text-xs text-ink-muted underline underline-offset-4 hover:text-ink disabled:opacity-40 disabled:no-underline"
                                  >
                                    {savingKeyId === item.id ? "保存中…" : "保存"}
                                  </button>
                                </div>
                              </td>
                              <td className="hidden py-3 pr-4 font-mono text-xs lg:table-cell">
                                <span className={usageExhausted ? "text-danger" : "text-ink"}>
                                  {item.usage_today}
                                </span>
                                <span className="text-ink-muted">
                                  {" / "}
                                  {item.daily_limit > 0 ? item.daily_limit : "不限"}
                                </span>
                                <button
                                  type="button"
                                  onClick={() => toggleUsageTrend(item.id)}
                                  className="mt-1 block font-sans text-xs text-ink-muted underline underline-offset-4 hover:text-ink"
                                >
                                  {trendOpen ? "收起趋势" : "趋势"}
                                </button>
                              </td>
                              <td className="hidden py-3 pr-4 font-mono text-xs text-ink-muted lg:table-cell">
                                {formatTime(item.last_used_at)}
                              </td>
                              <td className="py-3 pr-4 text-xs">
                                <span className={state.tone}>{state.label}</span>
                                {item.expires_at ? (
                                  <span className="mt-0.5 block font-mono text-xs text-ink-muted">
                                    {formatTime(item.expires_at)} 到期
                                  </span>
                                ) : null}
                                <span className="mt-0.5 block font-mono text-xs text-ink-muted lg:hidden">
                                  今日用量 {item.usage_today} /{" "}
                                  {item.daily_limit > 0 ? item.daily_limit : "不限"}
                                </span>
                                <span className="mt-0.5 block font-mono text-xs text-ink-muted lg:hidden">
                                  最近使用 {formatTime(item.last_used_at)}
                                </span>
                                <button
                                  type="button"
                                  onClick={() => toggleUsageTrend(item.id)}
                                  className="mt-1 block text-xs text-ink-muted underline underline-offset-4 hover:text-ink lg:hidden"
                                >
                                  {trendOpen ? "收起趋势" : "用量趋势"}
                                </button>
                              </td>
                              <td className="py-3 text-xs">
                                {revoked ? (
                                  <span className="font-mono text-xs text-ink-muted">
                                    {formatTime(item.revoked_at)} 吊销
                                  </span>
                                ) : (
                                  <button
                                    type="button"
                                    onClick={() => void revokeKey(item)}
                                    disabled={revokingKeyId === item.id}
                                    className="text-ink-muted underline underline-offset-4 hover:text-danger disabled:opacity-40"
                                  >
                                    {revokingKeyId === item.id ? "吊销中…" : "吊销"}
                                  </button>
                                )}
                              </td>
                            </tr>
                            {trendOpen ? (
                              <tr className="border-b border-line align-top">
                                <td colSpan={7} className="pb-4 pt-2">
                                  <div className="border-l-2 border-accent bg-surface px-4 py-3">
                                    <div className="flex flex-wrap items-center justify-between gap-2">
                                      <p className="text-xs text-ink-muted">
                                        按日用量趋势（UTC 日界，缺日计 0）
                                      </p>
                                      <select
                                        value={usageTrendDays}
                                        onChange={(event) =>
                                          changeUsageTrendDays(Number(event.target.value))
                                        }
                                        className="h-7 border border-line rounded-control bg-surface px-1 font-mono text-xs text-ink outline-none focus:border-ink"
                                      >
                                        {[7, 30, 90].map((value) => (
                                          <option key={value} value={value}>
                                            近 {value} 天
                                          </option>
                                        ))}
                                      </select>
                                    </div>
                                    {usageTrendError ? (
                                      <p role="alert" className="mt-2 text-xs text-danger">
                                        {usageTrendError}
                                      </p>
                                    ) : usageTrendLoading ? (
                                      <p className="mt-2 text-xs text-ink-muted">正在加载趋势…</p>
                                    ) : (
                                      <>
                                        <div className="mt-3 flex h-14 items-end gap-px overflow-x-auto">
                                          {trendPoints.map((point) => (
                                            <div
                                              key={point.day}
                                              title={`${point.day} · ${point.count} 次`}
                                              style={{
                                                height: `${Math.max(2, Math.round((point.count / trendMax) * 56))}px`,
                                              }}
                                              className={`max-w-2 min-w-[4px] flex-1 ${
                                                point.count > 0 ? "bg-ink" : "bg-line"
                                              }`}
                                            />
                                          ))}
                                        </div>
                                        <p className="mt-2 font-mono text-xs text-ink-muted">
                                          {trendTotal === 0
                                            ? `近 ${usageTrendDays} 天暂无调用记录`
                                            : `近 ${usageTrendDays} 天合计 ${trendTotal} 次 · 单日峰值 ${trendPeak?.count ?? 0} 次（${trendPeak?.day ?? "—"}）`}
                                        </p>
                                      </>
                                    )}
                                  </div>
                                </td>
                              </tr>
                            ) : null}
                            </Fragment>
                          );
                        })}
                      </tbody>
                    </table>
                  )}
                </div>
              </>
            )}
          </section>

          <section className="mt-10">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-2">
              <h2 className="text-sm text-ink">请求流水</h2>
              <div className="flex flex-wrap items-center gap-4 text-xs text-ink-muted">
                <span>按请求时间倒序 · 含 401/429 等失败请求</span>
                <label className="flex cursor-pointer select-none items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={autoRefresh}
                    onChange={(event) => setAutoRefresh(event.target.checked)}
                    className="accent-ink"
                  />
                  自动刷新（15 秒）
                </label>
                <button
                  type="button"
                  onClick={() => void exportLogs()}
                  disabled={exporting || logsLoading}
                  className="text-ink underline underline-offset-4 hover:text-ink-muted disabled:text-ink-muted/40 disabled:no-underline"
                >
                  {exporting ? "导出中…" : "导出 CSV"}
                </button>
              </div>
            </div>

            <div className="mt-4 flex flex-wrap items-end gap-4 border border-line rounded-card shadow-card bg-surface px-5 py-4">
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                Key
                {keys.length > 0 ? (
                  // 能列出 Key 时用下拉下钻：显示名称与前缀，值仍是 Key ID
                  <select
                    value={logDraft.keyId}
                    onChange={(event) =>
                      setLogDraft({ ...logDraft, keyId: event.target.value })
                    }
                    className="h-9 w-[230px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                  >
                    <option value="">全部 Key</option>
                    {keys.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.name || item.key_prefix || item.id}
                      </option>
                    ))}
                  </select>
                ) : (
                  // 审计员等无 Key 管理权限时退回手填 Key ID
                  <input
                    type="text"
                    value={logDraft.keyId}
                    onChange={(event) =>
                      setLogDraft({ ...logDraft, keyId: event.target.value })
                    }
                    placeholder="可选，Key 的 ID"
                    className="h-9 w-[230px] border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                  />
                )}
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                状态码
                <select
                  value={logDraft.statusCode}
                  onChange={(event) =>
                    setLogDraft({ ...logDraft, statusCode: event.target.value })
                  }
                  className="h-9 border border-line rounded-control bg-surface px-2 text-xs text-ink outline-none focus:border-ink"
                >
                  {STATUS_OPTIONS.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                起始日期
                <input
                  type="date"
                  value={logDraft.since}
                  onChange={(event) => setLogDraft({ ...logDraft, since: event.target.value })}
                  className="h-9 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs text-ink-muted">
                截止日期
                <input
                  type="date"
                  value={logDraft.until}
                  onChange={(event) => setLogDraft({ ...logDraft, until: event.target.value })}
                  className="h-9 border border-line rounded-control bg-surface px-2 font-mono text-xs text-ink outline-none focus:border-ink"
                />
              </label>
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
              </div>
            </div>

            {logsError ? (
              <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
                {logsError}
              </p>
            ) : null}
            {logsNotice ? (
              <p role="status" className="mt-2 border-l-2 border-warn pl-3 text-xs text-warn">
                {logsNotice}
              </p>
            ) : null}

            <div className="mt-6">
              {logsLoading ? (
                <p className="py-10 text-xs text-ink-muted">正在加载…</p>
              ) : items.length === 0 ? (
                <div className="py-14 text-center">
                  <p className="text-sm text-ink">没有匹配的请求流水</p>
                  <p className="mt-2 text-xs text-ink-muted">
                    调整 Key、状态码或时间范围后重试；流水由 /open/v1 调用自动产生。
                  </p>
                </div>
              ) : (
                <table className="w-full border-collapse text-left">
                  <thead>
                    <tr className="border-b border-line text-xs uppercase tracking-wider text-ink-muted">
                      <th className="hidden py-2 pr-4 font-normal lg:table-cell">时间</th>
                      <th className="py-2 pr-4 font-normal">请求</th>
                      <th className="py-2 pr-4 font-normal">状态</th>
                      <th className="hidden py-2 pr-4 font-normal sm:table-cell">耗时</th>
                      <th className="hidden py-2 pr-4 font-normal xl:table-cell">Key ID</th>
                      <th className="hidden py-2 pr-4 font-normal xl:table-cell">IP</th>
                      <th className="hidden py-2 font-normal 2xl:table-cell">追踪 ID</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((item) => (
                      <tr key={item.id} className="border-b border-line align-top">
                        <td className="hidden py-3 pr-4 font-mono text-xs text-ink-muted lg:table-cell">
                          {formatTime(item.created_at)}
                        </td>
                        <td className="py-3 pr-4 text-xs">
                          <span className="font-mono text-xs text-ink">
                            {item.method} {item.path}
                          </span>
                          <span className="mt-0.5 block font-mono text-xs text-ink-muted lg:hidden">
                            {formatTime(item.created_at)}
                          </span>
                        </td>
                        <td className={`py-3 pr-4 font-mono text-xs ${statusTone(item.status_code)}`}>
                          {item.status_code}
                        </td>
                        <td className="hidden py-3 pr-4 font-mono text-xs text-ink-muted sm:table-cell">
                          {item.duration_ms} ms
                        </td>
                        <td className="hidden py-3 pr-4 font-mono text-xs text-ink-muted xl:table-cell">
                          <span className="block max-w-[18ch] truncate" title={item.key_id}>
                            {item.key_id}
                          </span>
                        </td>
                        <td className="hidden py-3 pr-4 font-mono text-xs text-ink-muted xl:table-cell">
                          {item.ip || "—"}
                        </td>
                        <td className="hidden py-3 font-mono text-xs text-ink-muted 2xl:table-cell">
                          <span className="block max-w-[20ch] truncate" title={item.trace_id}>
                            {item.trace_id || "—"}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}

              {items.length > 0 ? (
                <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-xs text-ink-muted">
                  <span className="flex flex-wrap items-center gap-2 font-mono">
                    共 {total} 条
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
                      第 {pageIndex + 1} / {pageCount} 页
                    </span>
                    <span className="flex items-center gap-1">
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
                    <button
                      type="button"
                      onClick={() => setPageIndex((index) => index + 1)}
                      disabled={(pageIndex + 1) * pageSize >= total}
                      className="text-ink underline underline-offset-4 disabled:text-ink-muted/40 disabled:no-underline"
                    >
                      下一页
                    </button>
                  </div>
                </div>
              ) : null}
            </div>
          </section>
        </>
      )}
    </AppShell>
  );
}