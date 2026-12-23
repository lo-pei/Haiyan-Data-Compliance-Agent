"use client";

import { useEffect, useMemo, useState } from "react";

import {
  createAssistantCustomModel,
  deleteAssistantCustomModel,
  getApiKeyUsageHistory,
  getAssistantOptions,
  getAssistantPreferences,
  getAssistantUsage,
  getAssistantUsageHistory,
  getMyQuota,
  listApiKeys,
  listAssistantCustomModels,
  updateAssistantPreferences,
  type AssistantCustomModel,
  type AssistantOptions,
  type AssistantPreferences,
  type AssistantUsagePoint,
  type AssistantUsageSummary,
} from "@/lib/api";
import type { AccountQuota, ApiKeyListItem, ApiKeyUsagePoint } from "@/lib/types";

const PROVIDER_LABELS: Record<string, string> = {
  server: "服务端默认",
  local: "本地确定性规划器",
  llm: "服务端 LLM",
  custom: "自定义接入",
};

const PRESETS = [
  {
    id: "deepseek",
    label: "DeepSeek",
    name: "DeepSeek · deepseek-chat",
    base_url: "https://api.deepseek.com/v1",
    model: "deepseek-chat",
  },
  {
    id: "dashscope",
    label: "通义千问",
    name: "通义千问 · qwen-plus",
    base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    model: "qwen-plus",
  },
  {
    id: "moonshot",
    label: "Kimi · Moonshot",
    name: "Kimi · moonshot-v1-8k",
    base_url: "https://api.moonshot.cn/v1",
    model: "moonshot-v1-8k",
  },
  {
    id: "openai",
    label: "OpenAI",
    name: "OpenAI · gpt-4o-mini",
    base_url: "https://api.openai.com/v1",
    model: "gpt-4o-mini",
  },
  {
    id: "zhipu",
    label: "智谱 GLM",
    name: "智谱 GLM · glm-4-flash",
    base_url: "https://open.bigmodel.cn/api/paas/v4",
    model: "glm-4-flash",
  },
];

function formatTokens(value: number): string {
  if (Math.abs(value) >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (Math.abs(value) >= 1_000) return `${(value / 1_000).toFixed(1)}k`;
  return value.toLocaleString("zh-CN");
}

function shortDay(day: string): string {
  const parts = day.slice(5).split("-");
  return parts.length === 2 ? `${Number(parts[0])}/${Number(parts[1])}` : day;
}

function errorMessage(error: unknown, fallback: string): string {
  return error instanceof Error && error.message ? error.message : fallback;
}

function TokenTrend({ points }: { points: AssistantUsagePoint[] }) {
  if (points.length === 0) return null;
  const values = points.map((item) => item.total_tokens);
  const max = Math.max(1, ...values);
  const width = 640;
  const height = 168;
  const padX = 12;
  const padY = 18;
  const stepX = points.length > 1 ? (width - padX * 2) / (points.length - 1) : 0;
  const coords = points.map((item, index) => ({
    x: padX + index * stepX,
    y: padY + (height - padY * 2) * (1 - item.total_tokens / max),
    value: item.total_tokens,
    day: item.day,
  }));
  const line = coords.map((point) => `${point.x},${point.y}`).join(" ");
  const area = `${padX},${height - padY} ${line} ${padX + (points.length - 1) * stepX},${height - padY}`;
  return (
    <div>
      <svg viewBox={`0 0 ${width} ${height}`} className="h-44 w-full overflow-visible" role="img" aria-label="近 7 天助手 Token 用量折线图">
        <defs>
          <linearGradient id="usage-token-fill" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0%" stopColor="#3b82f6" stopOpacity="0.22" />
            <stop offset="100%" stopColor="#3b82f6" stopOpacity="0.02" />
          </linearGradient>
        </defs>
        {[0.25, 0.5, 0.75, 1].map((ratio) => (
          <line
            key={ratio}
            x1={padX}
            x2={width - padX}
            y1={padY + (height - padY * 2) * (1 - ratio)}
            y2={padY + (height - padY * 2) * (1 - ratio)}
            stroke="currentColor"
            strokeOpacity="0.08"
            strokeDasharray="3 5"
          />
        ))}
        <polygon points={area} fill="url(#usage-token-fill)" />
        <polyline
          points={line}
          fill="none"
          stroke="#3b82f6"
          strokeWidth="2.4"
          strokeLinejoin="round"
          strokeLinecap="round"
        />
        {coords.map((point) => (
          <g key={point.day}>
            <circle cx={point.x} cy={point.y} r="4" fill="white" stroke="#3b82f6" strokeWidth="2">
              <title>{`${point.day} · ${formatTokens(point.value)} tokens`}</title>
            </circle>
          </g>
        ))}
      </svg>
      <div className="flex justify-between px-1 text-[10px] text-ink-muted">
        {points.map((item) => (
          <span key={item.day}>{shortDay(item.day)}</span>
        ))}
      </div>
      <div className="mt-1 text-right text-[10px] text-ink-muted">峰值 {formatTokens(max)} tokens</div>
    </div>
  );
}

function ApiBarChart({ points }: { points: { day: string; count: number }[] }) {
  if (points.length === 0) {
    return (
      <div className="flex h-40 items-center justify-center rounded-control border border-dashed border-line text-xs text-ink-muted">
        暂未创建开放 API Key，暂无调用趋势
      </div>
    );
  }
  const max = Math.max(1, ...points.map((item) => item.count));
  return (
    <div>
      <div className="flex h-40 items-end gap-2 border-b border-line px-1 pt-3">
        {points.map((item) => (
          <div key={item.day} className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1.5">
            <span className="text-[10px] text-ink-muted">{item.count || ""}</span>
            <div
              className="w-full max-w-9 rounded-t-[5px] bg-[#3b82f6]/80 transition-[height]"
              style={{ height: `${Math.max(3, (item.count / max) * 100)}%` }}
              title={`${item.day} · ${item.count} 次调用`}
            />
          </div>
        ))}
      </div>
      <div className="mt-1 flex justify-between px-1 text-[10px] text-ink-muted">
        {points.map((item) => (
          <span key={item.day}>{shortDay(item.day)}</span>
        ))}
      </div>
    </div>
  );
}

export default function ModelUsageSettings() {
  const [options, setOptions] = useState<AssistantOptions | null>(null);
  const [preferences, setPreferences] = useState<AssistantPreferences | null>(null);
  const [usage, setUsage] = useState<AssistantUsageSummary | null>(null);
  const [usageHistory, setUsageHistory] = useState<AssistantUsagePoint[]>([]);
  const [optimizeQuota, setOptimizeQuota] = useState<AccountQuota | null>(null);
  const [apiKeys, setApiKeys] = useState<ApiKeyListItem[]>([]);
  const [apiHistory, setApiHistory] = useState<ApiKeyUsagePoint[]>([]);
  const [customModels, setCustomModels] = useState<AssistantCustomModel[]>([]);
  const [subTab, setSubTab] = useState<"models" | "usage">("models");
  const [loading, setLoading] = useState(true);
  const [loadErrors, setLoadErrors] = useState<string[]>([]);
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [switching, setSwitching] = useState("");
  const [presetId, setPresetId] = useState("deepseek");
  const [form, setForm] = useState({
    name: PRESETS[0].name,
    base_url: PRESETS[0].base_url,
    model: PRESETS[0].model,
    api_key: "",
  });
  const [formError, setFormError] = useState("");
  const [createBusy, setCreateBusy] = useState(false);
  const [deletingId, setDeletingId] = useState("");

  async function loadAll() {
    setLoading(true);
    setLoadErrors([]);
    const errors: string[] = [];
    const [optionsRes, prefsRes, usageRes, historyRes, quotaRes, customRes] =
      await Promise.allSettled([
        getAssistantOptions(),
        getAssistantPreferences(),
        getAssistantUsage(),
        getAssistantUsageHistory(7),
        getMyQuota(),
        listAssistantCustomModels(),
      ]);
    if (optionsRes.status === "fulfilled") setOptions(optionsRes.value);
    else errors.push("模型目录读取失败");
    if (prefsRes.status === "fulfilled") setPreferences(prefsRes.value);
    else errors.push("当前模型偏好读取失败");
    if (usageRes.status === "fulfilled") setUsage(usageRes.value);
    else errors.push("今日用量读取失败");
    if (historyRes.status === "fulfilled") setUsageHistory(historyRes.value);
    else errors.push("用量历史读取失败");
    if (quotaRes.status === "fulfilled") setOptimizeQuota(quotaRes.value);
    else errors.push("提示词优化额度读取失败");
    if (customRes.status === "fulfilled") setCustomModels(customRes.value);
    else errors.push("自定义模型连接读取失败");
    try {
      const keys = await listApiKeys();
      setApiKeys(keys);
      const activeKeys = keys.filter((key) => !key.revoked_at).slice(0, 30);
      const histories = await Promise.allSettled(
        activeKeys.map((key) => getApiKeyUsageHistory(key.id, 7)),
      );
      const counts = new Map<string, number>();
      for (const result of histories) {
        if (result.status !== "fulfilled") continue;
        for (const point of result.value) {
          counts.set(point.day, (counts.get(point.day) ?? 0) + point.count);
        }
      }
      setApiHistory(
        [...counts.entries()]
          .map(([day, count]) => ({ day, count }))
          .sort((a, b) => a.day.localeCompare(b.day)),
      );
    } catch {
      setApiKeys([]);
      setApiHistory([]);
      errors.push("开放 API 用量读取失败（可能无管理权限）");
    }
    setLoadErrors(errors);
    setLoading(false);
  }

  useEffect(() => {
    void loadAll();
  }, []);

  const currentModel = useMemo(
    () => options?.models.find((item) => item.id === preferences?.model_id) ?? null,
    [options, preferences],
  );

  function choosePreset(id: string) {
    const preset = PRESETS.find((item) => item.id === id);
    if (!preset) return;
    setPresetId(id);
    setForm({ name: preset.name, base_url: preset.base_url, model: preset.model, api_key: "" });
    setFormError("");
  }

  async function saveCustomModel(event: React.FormEvent) {
    event.preventDefault();
    if (createBusy) return;
    setFormError("");
    setNotice("");
    if (!form.name.trim() || !form.base_url.trim() || !form.model.trim()) {
      setFormError("请填写模型名称、接口地址与模型标识");
      return;
    }
    setCreateBusy(true);
    try {
      const created = await createAssistantCustomModel({
        name: form.name.trim(),
        base_url: form.base_url.trim(),
        model: form.model.trim(),
        api_key: form.api_key.trim(),
      });
      setCustomModels((previous) => [...previous, created]);
      const [nextOptions, prefs] = await Promise.all([
        getAssistantOptions(),
        getAssistantPreferences(),
      ]);
      setOptions(nextOptions);
      setPreferences(prefs);
      setNotice(`已接入「${created.name}」，可在上方设为当前模型`);
      setForm({ ...form, api_key: "" });
    } catch (error) {
      setFormError(errorMessage(error, "接入模型失败"));
    } finally {
      setCreateBusy(false);
    }
  }

  async function chooseModel(modelId: string) {
    if (!preferences || switching) return;
    setSwitching(modelId);
    setActionError("");
    setNotice("");
    try {
      const updated = await updateAssistantPreferences({
        permission_mode: preferences.permission_mode,
        model_id: modelId,
        mcp_connectors: preferences.mcp_connectors,
      });
      setPreferences(updated);
      setNotice("当前模型已切换；新对话将使用该模型");
    } catch (error) {
      setActionError(errorMessage(error, "切换模型失败"));
    } finally {
      setSwitching("");
    }
  }

  async function removeCustomModel(item: AssistantCustomModel) {
    if (deletingId) return;
    if (
      typeof window !== "undefined" &&
      !window.confirm(`删除自定义模型「${item.name}」？删除后若正被选中会回落到自动模型。`)
    ) {
      return;
    }
    setDeletingId(item.id);
    setActionError("");
    setNotice("");
    try {
      await deleteAssistantCustomModel(item.model_id);
      setCustomModels((previous) => previous.filter((row) => row.id !== item.id));
      const [nextOptions, prefs] = await Promise.all([
        getAssistantOptions(),
        getAssistantPreferences(),
      ]);
      setOptions(nextOptions);
      setPreferences(prefs);
      setNotice("已删除自定义模型连接");
    } catch (error) {
      setActionError(errorMessage(error, "删除自定义模型失败"));
    } finally {
      setDeletingId("");
    }
  }

  const activeKeys = apiKeys.filter((key) => !key.revoked_at);
  const apiCallsToday = activeKeys.reduce((sum, key) => sum + (key.usage_today || 0), 0);
  const apiDailyLimit = activeKeys.reduce(
    (sum, key) => sum + (key.daily_limit > 0 ? key.daily_limit : 0),
    0,
  );
  const quotaRemaining =
    usage && usage.quota_tokens > 0 ? Math.max(0, usage.remaining_tokens) : -1;
  const quotaPct =
    usage && usage.quota_tokens > 0
      ? Math.min(100, Math.round((quotaRemaining / usage.quota_tokens) * 100))
      : 0;
  const today = usage?.day ?? new Date().toISOString().slice(0, 10);

  return (
    <section>
      <div className="mb-5 flex gap-1 rounded-control bg-[#f4f3f0] p-1">
        <button
          type="button"
          onClick={() => setSubTab("models")}
          aria-pressed={subTab === "models"}
          className={`h-8 flex-1 rounded-[7px] px-3 text-xs transition-colors ${
            subTab === "models" ? "bg-surface font-medium text-ink shadow-sm" : "text-ink-muted hover:text-ink"
          }`}
        >
          模型
        </button>
        <button
          type="button"
          onClick={() => setSubTab("usage")}
          aria-pressed={subTab === "usage"}
          className={`h-8 flex-1 rounded-[7px] px-3 text-xs transition-colors ${
            subTab === "usage" ? "bg-surface font-medium text-ink shadow-sm" : "text-ink-muted hover:text-ink"
          }`}
        >
          用量
        </button>
      </div>

      {loading ? (
        <div className="rounded-control border border-line px-4 py-8 text-center text-xs text-ink-muted">
          正在加载模型与用量…
        </div>
      ) : null}
      {loadErrors.length > 0 ? (
        <div className="mb-4 rounded-control border border-line bg-paper px-4 py-3 text-xs text-ink-muted">
          {loadErrors.map((item) => (
            <div key={item}>{item}</div>
          ))}
        </div>
      ) : null}
      {actionError ? (
        <p role="alert" className="mb-4 border-l-2 border-danger pl-3 text-xs text-danger">
          {actionError}
        </p>
      ) : null}
      {notice ? (
        <p role="status" className="mb-4 border-l-2 border-[#3b82f6] pl-3 text-xs text-ink">
          {notice}
        </p>
      ) : null}

      {subTab === "models" ? (
        <div className="space-y-7">
          <div>
            <h2 className="text-base font-medium text-ink">当前模型</h2>
            <div className="mt-3 border-y border-line py-4">
              {currentModel ? (
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2 text-sm text-ink">
                      <span className="font-medium">{currentModel.name}</span>
                      <span className="rounded-full bg-[#eef5ff] px-2 py-0.5 text-[10px] text-[#2563eb]">
                        使用中
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] ${
                          currentModel.available
                            ? "bg-[#eaf8f0] text-[#176c4f]"
                            : "bg-[#fff4e5] text-[#9a5b00]"
                        }`}
                      >
                        {currentModel.available ? "可用" : "当前不可用"}
                      </span>
                    </div>
                    <p className="mt-1.5 text-xs leading-relaxed text-ink-muted">
                      {currentModel.description}
                    </p>
                    {!currentModel.available && currentModel.reason ? (
                      <p className="mt-1 text-xs text-[#9a5b00]">{currentModel.reason}</p>
                    ) : null}
                  </div>
                  <span className="rounded-full border border-line px-2.5 py-1 text-[11px] text-ink-muted">
                    {PROVIDER_LABELS[currentModel.provider] ?? currentModel.provider}
                  </span>
                </div>
              ) : preferences ? (
                <p className="text-xs text-ink-muted">
                  当前选择「{preferences.model_id}」不在服务端模型目录中，运行时会回落到自动 / 本地规划器。
                </p>
              ) : (
                <p className="text-xs text-ink-muted">模型偏好暂不可用</p>
              )}
            </div>
          </div>

          <div>
            <h2 className="text-base font-medium text-ink">可选模型</h2>
            <p className="mt-1 text-xs text-ink-muted">
              模型由服务端目录提供；不可用项会说明原因，不会伪装成可用。
            </p>
            <div className="mt-3 divide-y divide-line border-y border-line">
              {options?.models.map((model) => {
                const selected = preferences?.model_id === model.id;
                return (
                  <div key={model.id} className="flex items-center justify-between gap-3 py-3">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2 text-sm text-ink">
                        <span className="font-medium">{model.name}</span>
                        {selected ? (
                          <span className="text-[10px] text-[#2563eb]">当前</span>
                        ) : null}
                        {!model.available ? (
                          <span className="text-[10px] text-[#9a5b00]">不可用</span>
                        ) : null}
                      </div>
                      <p className="mt-0.5 text-xs text-ink-muted">
                        {model.description}
                        {!model.available && model.reason ? ` · ${model.reason}` : ""}
                      </p>
                    </div>
                    <button
                      type="button"
                      disabled={selected || !model.available || Boolean(switching)}
                      onClick={() => void chooseModel(model.id)}
                      className="h-8 shrink-0 rounded-control border border-line px-3 text-xs text-ink transition-colors hover:border-ink disabled:cursor-default disabled:opacity-40"
                    >
                      {selected ? "使用中" : switching === model.id ? "切换中…" : "设为当前"}
                    </button>
                  </div>
                );
              })}
            </div>
          </div>

          <div>
            <h2 className="text-base font-medium text-ink">接入其他模型</h2>
            <p className="mt-1 text-xs leading-relaxed text-ink-muted">
              支持接入任意 OpenAI 兼容接口（中继、自部署网关或其它厂商的兼容模式）。凭据加密保存，仅服务端调用时使用；接口地址需为 HTTPS 公网地址。
            </p>
            <div className="mt-4 flex flex-wrap gap-1.5">
              {PRESETS.map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  onClick={() => choosePreset(preset.id)}
                  aria-pressed={presetId === preset.id}
                  className={`h-8 rounded-control border px-3 text-xs transition-colors ${
                    presetId === preset.id
                      ? "border-ink bg-ink text-paper"
                      : "border-line bg-surface text-ink hover:border-ink"
                  }`}
                >
                  {preset.label}
                </button>
              ))}
            </div>
            <form onSubmit={saveCustomModel} className="mt-4 space-y-3 rounded-control border border-line bg-paper p-4">
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="text-xs text-ink-muted">
                  模型名称
                  <input
                    value={form.name}
                    onChange={(event) => setForm({ ...form, name: event.target.value })}
                    maxLength={80}
                    className="mt-1.5 h-9 w-full rounded-control border border-line bg-surface px-3 text-sm text-ink outline-none focus:border-ink"
                    placeholder="例如：公司网关 · DeepSeek"
                  />
                </label>
                <label className="text-xs text-ink-muted">
                  模型标识
                  <input
                    value={form.model}
                    onChange={(event) => setForm({ ...form, model: event.target.value })}
                    maxLength={160}
                    className="mt-1.5 h-9 w-full rounded-control border border-line bg-surface px-3 text-sm text-ink outline-none focus:border-ink"
                    placeholder="例如：deepseek-chat"
                  />
                </label>
              </div>
              <label className="block text-xs text-ink-muted">
                接口地址（Base URL）
                <input
                  value={form.base_url}
                  onChange={(event) => setForm({ ...form, base_url: event.target.value })}
                  maxLength={500}
                  className="mt-1.5 h-9 w-full rounded-control border border-line bg-surface px-3 text-sm text-ink outline-none focus:border-ink"
                  placeholder="https://api.example.com/v1"
                />
              </label>
              <label className="block text-xs text-ink-muted">
                API Key（可留空用于无鉴权的自建网关）
                <input
                  type="password"
                  autoComplete="off"
                  value={form.api_key}
                  onChange={(event) => setForm({ ...form, api_key: event.target.value })}
                  maxLength={500}
                  className="mt-1.5 h-9 w-full rounded-control border border-line bg-surface px-3 text-sm text-ink outline-none focus:border-ink"
                  placeholder="sk-..."
                />
              </label>
              {formError ? (
                <p role="alert" className="text-xs text-danger">
                  {formError}
                </p>
              ) : null}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-[11px] leading-relaxed text-ink-muted">
                  接入后需在模型列表点击「设为当前」才会切换；仅支持 OpenAI Chat Completions 兼容协议。
                </p>
                <button
                  type="submit"
                  disabled={createBusy}
                  className="h-8 shrink-0 rounded-control bg-ink px-3 text-xs text-paper transition-colors hover:bg-ink/90 disabled:opacity-40"
                >
                  {createBusy ? "接入中…" : "保存并接入"}
                </button>
              </div>
            </form>

            {customModels.length > 0 ? (
              <div className="mt-4">
                <h3 className="text-xs font-medium text-ink-muted">已接入的自定义模型</h3>
                <div className="mt-2 divide-y divide-line border-y border-line">
                  {customModels.map((item) => {
                    const selected = preferences?.model_id === item.model_id;
                    return (
                      <div key={item.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2 text-sm text-ink">
                            <span className="font-medium">{item.name}</span>
                            {selected ? (
                              <span className="text-[10px] text-[#2563eb]">当前</span>
                            ) : null}
                            <span className="text-[10px] text-ink-muted">
                              {item.has_key ? "Key 已加密保存" : "无 Key"}
                            </span>
                          </div>
                          <p className="mt-0.5 truncate text-xs text-ink-muted">
                            {item.model} · {item.base_url}
                          </p>
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          <button
                            type="button"
                            disabled={selected || Boolean(switching)}
                            onClick={() => void chooseModel(item.model_id)}
                            className="h-8 rounded-control border border-line px-3 text-xs text-ink transition-colors hover:border-ink disabled:cursor-default disabled:opacity-40"
                          >
                            {selected ? "使用中" : switching === item.model_id ? "切换中…" : "设为当前"}
                          </button>
                          <button
                            type="button"
                            disabled={deletingId === item.id}
                            onClick={() => void removeCustomModel(item)}
                            className="h-8 rounded-control px-2.5 text-xs text-danger transition-colors hover:bg-[#fff1ee] disabled:opacity-40"
                          >
                            {deletingId === item.id ? "删除中…" : "删除"}
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            ) : null}
          </div>
        </div>
      ) : (
        <div className="space-y-7">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            <div className="rounded-control border border-line px-4 py-4">
              <div className="text-xs text-ink-muted">订阅剩余额度</div>
              <div className="mt-2 text-2xl font-medium tracking-tight text-ink">
                {usage
                  ? usage.quota_tokens > 0
                    ? `${formatTokens(quotaRemaining)}`
                    : "不限"
                  : "—"}
              </div>
              <div className="mt-1 text-[11px] text-ink-muted">
                {usage && usage.quota_tokens > 0
                  ? `助手每日 Token 配额 ${formatTokens(usage.quota_tokens)} · 剩余 ${quotaPct}%`
                  : "助手每日 Token 配额未设置上限"}
              </div>
              {usage && usage.quota_tokens > 0 ? (
                <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-[#eceae6]">
                  <div
                    className={`h-full rounded-full ${quotaPct <= 10 ? "bg-[#ef4444]" : quotaPct <= 33 ? "bg-[#f59e0b]" : "bg-[#3b82f6]"}`}
                    style={{ width: `${quotaPct}%` }}
                  />
                </div>
              ) : null}
            </div>
            <div className="rounded-control border border-line px-4 py-4">
              <div className="text-xs text-ink-muted">今日已用</div>
              <div className="mt-2 text-2xl font-medium tracking-tight text-ink">
                {usage ? formatTokens(usage.total_tokens) : "—"}
              </div>
              <div className="mt-1 text-[11px] text-ink-muted">
                {usage
                  ? `输入 ${formatTokens(usage.prompt_tokens)} · 输出 ${formatTokens(usage.completion_tokens)} · ${usage.runs} 次运行`
                  : "今日暂无助手用量"}
              </div>
            </div>
            <div className="rounded-control border border-line px-4 py-4">
              <div className="text-xs text-ink-muted">账号余额</div>
              <div className="mt-2 text-2xl font-medium tracking-tight text-ink">未开通</div>
              <div className="mt-1 text-[11px] text-ink-muted">
                当前工作区按额度计量，未启用在线充值与余额扣费
              </div>
            </div>
            <div className="rounded-control border border-line px-4 py-4">
              <div className="text-xs text-ink-muted">提示词优化额度（今日）</div>
              <div className="mt-2 text-2xl font-medium tracking-tight text-ink">
                {optimizeQuota
                  ? `${Math.max(0, optimizeQuota.optimize_remaining)} / ${optimizeQuota.optimize_daily_quota}`
                  : "—"}
              </div>
              <div className="mt-1 text-[11px] text-ink-muted">
                今日已用 {optimizeQuota?.optimize_used_today ?? 0} 次
              </div>
            </div>
            <div className="rounded-control border border-line px-4 py-4">
              <div className="text-xs text-ink-muted">API 调用（今日）</div>
              <div className="mt-2 text-2xl font-medium tracking-tight text-ink">
                {apiCallsToday.toLocaleString("zh-CN")}
              </div>
              <div className="mt-1 text-[11px] text-ink-muted">
                {activeKeys.length} 个生效 API Key
                {apiDailyLimit > 0 ? ` · 每日总额度 ${apiDailyLimit.toLocaleString("zh-CN")} 次` : ""}
              </div>
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <div className="min-w-0 rounded-control border border-line px-4 py-4">
              <h2 className="text-sm font-medium text-ink">助手 Token 用量 · 近 7 天</h2>
              <p className="mt-0.5 text-[11px] text-ink-muted">
                每日助手运行累计 token（UTC 日）；数据来自服务端用量账本。
              </p>
              <div className="mt-3">
                <TokenTrend points={usageHistory} />
              </div>
            </div>
            <div className="min-w-0 rounded-control border border-line px-4 py-4">
              <h2 className="text-sm font-medium text-ink">开放 API 调用 · 近 7 天</h2>
              <p className="mt-0.5 text-[11px] text-ink-muted">
                汇总当前生效 API Key 的每日调用次数。
              </p>
              <div className="mt-3">
                <ApiBarChart points={apiHistory} />
              </div>
            </div>
          </div>

          <div>
            <h2 className="text-base font-medium text-ink">API Key 使用情况</h2>
            {activeKeys.length === 0 ? (
              <p className="mt-3 border-y border-line py-4 text-xs text-ink-muted">
                当前账号暂无可用的开放 API Key，或没有 API Key 管理权限。
              </p>
            ) : (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full min-w-[480px] text-left text-xs">
                  <thead className="border-b border-line text-[11px] text-ink-muted">
                    <tr>
                      <th className="py-2 font-normal">API Key</th>
                      <th className="py-2 font-normal">今日调用</th>
                      <th className="py-2 font-normal">每日额度</th>
                      <th className="py-2 font-normal">限速</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {activeKeys.map((key) => (
                      <tr key={key.id}>
                        <td className="py-2.5 text-ink">
                          {key.name}
                          <span className="ml-2 text-[10px] text-ink-muted">
                            {key.key_prefix}…
                          </span>
                        </td>
                        <td className="py-2.5 text-ink">
                          {key.usage_today.toLocaleString("zh-CN")}
                        </td>
                        <td className="py-2.5 text-ink-muted">
                          {key.daily_limit > 0 ? key.daily_limit.toLocaleString("zh-CN") : "不限"}
                        </td>
                        <td className="py-2.5 text-ink-muted">
                          {key.rate_limit_qps ? `${key.rate_limit_qps} QPS` : "默认"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <p className="mt-4 text-[11px] leading-relaxed text-ink-muted">
              额度按 UTC 日重置（{today}）。账号余额 / 付费订阅尚未接入在线计费：当前版本不产生模型费用、不提供充值；如后续开通会在此展示。
            </p>
          </div>
        </div>
      )}
    </section>
  );
}
