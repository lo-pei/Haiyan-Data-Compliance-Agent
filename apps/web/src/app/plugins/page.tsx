"use client";

import { useEffect, useMemo, useState } from "react";

import AppShell from "@/components/AppShell";
import { ApiError, getAssistantOptions, getAssistantPreferences, updateAssistantPreferences } from "@/lib/api";
import type {
  AssistantMcpConnectorOption,
  AssistantOptions,
  AssistantPreferences,
} from "@/lib/api";

type PluginsTab = "plugins" | "skills";

const PLUGIN_DESCRIPTIONS: Record<string, string> = {
  pkulaw: "法律法规、案例与裁判文书智能检索（只读）",
  qcc: "企业工商信息、股权与关联关系查询（只读）",
  huayu: "法律法规与司法数据检索（只读）",
  ima: "ima 知识库内容问答与检索（只读）",
  "tencent-docs": "腾讯文档内容检索与读取（只读）",
  "tencent-meeting": "腾讯会议会议记录与纪要读取（只读）",
  github: "代码仓库、Issue 与 Pull Request 检索（只读）",
  tdx: "行情与证券数据检索（只读）",
};

const SKILL_CATALOG = [
  { name: "文档审查", description: "隐私政策 / 协议合规审查，逐条给出法律依据与整改建议" },
  { name: "法规检索与问答", description: "基于三部法律 210 条条文检索、引用与问答" },
  { name: "影响评估（DPIA）", description: "个人信息保护影响评估要点与风险项" },
  { name: "数据出境评估", description: "出境路径与义务清单" },
  { name: "产品合规审查", description: "网站 / App 隐私合规要点审查" },
];

export default function PluginsPage() {
  const [tab, setTab] = useState<PluginsTab>("plugins");
  const [query, setQuery] = useState("");
  const [options, setOptions] = useState<AssistantOptions | null>(null);
  const [prefs, setPrefs] = useState<AssistantPreferences | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState(false);
  const [busyId, setBusyId] = useState("");

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const [nextOptions, nextPrefs] = await Promise.all([
          getAssistantOptions(),
          getAssistantPreferences(),
        ]);
        if (cancelled) return;
        setOptions(nextOptions);
        setPrefs(nextPrefs);
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.message : "读取插件目录失败，请稍后重试");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const connectors: AssistantMcpConnectorOption[] = options?.mcp_connectors ?? [];
  const keyword = query.trim().toLowerCase();
  const filteredConnectors = useMemo(
    () =>
      connectors.filter((item) => {
        if (!keyword) return true;
        return `${item.name} ${PLUGIN_DESCRIPTIONS[item.id] ?? ""}`.toLowerCase().includes(keyword);
      }),
    [connectors, keyword],
  );
  const filteredSkills = useMemo(
    () =>
      SKILL_CATALOG.filter((item) =>
        keyword ? `${item.name} ${item.description}`.toLowerCase().includes(keyword) : true,
      ),
    [keyword],
  );
  const enabledCount = prefs?.mcp_connectors.length ?? 0;

  async function toggleConnector(item: AssistantMcpConnectorOption) {
    if (!prefs || !item.available || busyId) return;
    const next = prefs.mcp_connectors.includes(item.id)
      ? prefs.mcp_connectors.filter((id) => id !== item.id)
      : [...prefs.mcp_connectors, item.id];
    setBusyId(item.id);
    setError("");
    try {
      const saved = await updateAssistantPreferences({
        permission_mode: prefs.permission_mode,
        model_id: prefs.model_id,
        mcp_connectors: next,
      });
      setPrefs(saved);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "更新插件开关失败，请稍后重试");
    } finally {
      setBusyId("");
    }
  }

  return (
    <AppShell active="plugins">
      <div className="mx-auto w-full max-w-[1080px] pb-10">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="font-serif text-2xl text-ink">插件</h1>
            <p className="mt-1 text-xs text-ink-muted">
              连接外部数据源（MCP 只读连接器）与内置技能。凭据只配置在服务端，不保存在浏览器。
            </p>
          </div>
          <div className="relative flex items-center gap-2">
            <button
              type="button"
              onClick={() => setNotice((value) => !value)}
              aria-expanded={notice}
              className="inline-flex h-10 items-center rounded-full bg-[#1f1f1f] px-4 text-xs text-white transition-opacity duration-150 hover:opacity-90"
            >
              添加
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" className="ml-1.5 h-3.5 w-3.5" aria-hidden="true">
                <path d="M4 6l4 4 4-4" />
              </svg>
            </button>
            <label className="relative flex h-10 w-full min-w-[180px] items-center sm:w-64">
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" className="pointer-events-none absolute left-3 h-4 w-4 text-ink-muted" aria-hidden="true">
                <circle cx="7" cy="7" r="4.2" />
                <path d="M10.2 10.2L14 14" />
              </svg>
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                aria-label="搜索插件或技能"
                placeholder="搜索插件"
                className="h-10 w-full rounded-full border border-line bg-surface pl-9 pr-3 text-xs text-ink outline-none placeholder:text-ink-muted focus:border-ink/40"
              />
            </label>
          </div>
        </div>

        {notice ? (
          <div className="mt-4 rounded-card border border-line bg-surface px-4 py-3 text-xs leading-relaxed text-ink-muted">
            添加插件由管理员在服务端配置：通过 <code className="font-mono text-ink">IDCA_ASSISTANT_MCP_SERVERS</code>{" "}
            声明只读 MCP 服务器（URL/凭据只存在部署环境），保存后在此页启用或停用。浏览器不会保存任何 URL 或 Token。
          </div>
        ) : null}

        <div className="mt-5 flex flex-wrap items-center gap-3">
          <div role="tablist" aria-label="插件与技能" className="inline-flex rounded-full border border-line bg-[#f1f0ed] p-1">
            {(
              [
                ["plugins", `插件 ${connectors.length}`],
                ["skills", `技能 ${SKILL_CATALOG.length}`],
              ] as [PluginsTab, string][]
            ).map(([id, label]) => {
              const active = tab === id;
              return (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setTab(id)}
                  className={`h-8 rounded-full px-4 text-xs transition-colors duration-150 ${
                    active ? "bg-surface text-ink shadow-card" : "text-ink-muted hover:text-ink"
                  }`}
                >
                  {label}
                </button>
              );
            })}
          </div>
          {tab === "plugins" ? (
            <span className="text-xs text-ink-muted">
              已启用 {enabledCount} 个连接器 · 只读
            </span>
          ) : (
            <span className="text-xs text-ink-muted">内置技能 · 选中后在对话输入框中填入起始提示词</span>
          )}
        </div>

        {error ? (
          <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
            {error}
          </p>
        ) : null}

        {tab === "plugins" ? (
          loading ? (
            <p className="mt-10 text-sm text-ink-muted">正在加载插件目录…</p>
          ) : filteredConnectors.length === 0 ? (
            <p className="mt-10 rounded-card border border-dashed border-line px-4 py-8 text-center text-sm text-ink-muted">
              {keyword ? "没有匹配的插件" : "暂无可用插件"}
            </p>
          ) : (
            <div className="mt-6">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-medium text-ink">连接器</h2>
                <span className="text-xs text-ink-muted">只读 · MCP</span>
              </div>
              <div className="mt-3 grid gap-3 md:grid-cols-2">
                {filteredConnectors.map((item) => {
                  const enabled = prefs?.mcp_connectors.includes(item.id) ?? false;
                  const available = item.available && item.configured;
                  return (
                    <div
                      key={item.id}
                      className="flex items-center gap-3 rounded-card border border-line bg-surface px-4 py-3.5 shadow-card"
                    >
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={item.logo}
                        alt=""
                        width={36}
                        height={36}
                        className="h-9 w-9 shrink-0 rounded-[10px] object-contain"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-sm text-ink">{item.name}</div>
                        <div className="mt-0.5 line-clamp-2 text-xs leading-relaxed text-ink-muted">
                          {PLUGIN_DESCRIPTIONS[item.id] ?? "只读外部数据连接器"}
                        </div>
                        {!available ? (
                          <div className="mt-0.5 text-xs text-ink-muted" title={item.reason}>
                            未配置
                          </div>
                        ) : null}
                      </div>
                      <button
                        type="button"
                        disabled={!available || !prefs || busyId === item.id}
                        onClick={() => void toggleConnector(item)}
                        title={!available ? item.reason : enabled ? "停用该连接器" : "启用该连接器"}
                        className={`h-8 shrink-0 rounded-full border px-3 text-xs transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-45 ${
                          enabled
                            ? "border-[#1b3555] bg-[#1b3555] text-white"
                            : "border-line text-ink hover:border-ink"
                        }`}
                      >
                        {busyId === item.id ? "…" : enabled ? "已启用" : "+"}
                      </button>
                    </div>
                  );
                })}
              </div>
            </div>
          )
        ) : (
          <div className="mt-6">
            <h2 className="text-sm font-medium text-ink">技能</h2>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              {filteredSkills.length === 0 ? (
                <p className="col-span-full rounded-card border border-dashed border-line px-4 py-8 text-center text-sm text-ink-muted">
                  没有匹配的技能
                </p>
              ) : (
                filteredSkills.map((item) => (
                  <div
                    key={item.name}
                    className="rounded-card border border-line bg-surface px-4 py-3.5 shadow-card"
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <div className="text-sm text-ink">{item.name}</div>
                        <div className="mt-1 text-xs leading-relaxed text-ink-muted">
                          {item.description}
                        </div>
                      </div>
                      <span className="shrink-0 rounded-full bg-[#eef2f8] px-2.5 py-1 text-xs text-[#1b3555]">
                        内置
                      </span>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        )}

        <p className="mt-8 text-xs leading-relaxed text-ink-muted">
          MCP 连接器仅支持服务端声明的只读服务器；未配置的连接器不会在网络中自动发现。插件能力与
          <a href="/settings" className="mx-1 text-ink underline underline-offset-4">
            平台设置
          </a>
          和账号中的助手偏好配合使用。
        </p>
      </div>
    </AppShell>
  );
}
