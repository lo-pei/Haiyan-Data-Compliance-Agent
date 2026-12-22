"use client";

import { useEffect, useMemo, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  createAssistantMcpServer,
  createAssistantSkill,
  deleteAssistantMcpServer,
  deleteAssistantSkill,
  getAssistantOptions,
  getAssistantPreferences,
  listAssistantSkills,
  listAssistantMcpServers,
  updateAssistantPreferences,
  updateAssistantSkill,
} from "@/lib/api";
import type {
  AssistantMcpConnectorOption,
  AssistantMcpServer,
  AssistantOptions,
  AssistantPreferences,
  AssistantSkill,
} from "@/lib/api";

type PluginsTab = "plugins" | "skills";

const PLUGIN_DESCRIPTIONS: Record<string, string> = {
  pkulaw: "法律法规、案例与裁判文书智能检索",
  qcc: "企业工商信息、股权与关联关系查询",
  huayu: "法律法规与司法数据检索",
  ima: "ima 知识库内容问答与检索",
  "tencent-docs": "腾讯文档内容检索与读取",
  "tencent-meeting": "腾讯会议会议记录与纪要读取",
  github: "代码仓库、Issue 与 Pull Request 检索",
  tdx: "行情与证券数据检索",
};

const PRESET_PERMISSIONS: Record<string, string> = {
  pkulaw: "law:read",
  qcc: "asset:read",
  huayu: "law:read",
  ima: "workflow:read",
  "tencent-docs": "document:read",
  "tencent-meeting": "workflow:read",
  github: "workflow:read",
  tdx: "asset:read",
};

const READ_PERMISSIONS = [
  "law:read",
  "asset:read",
  "workflow:read",
  "review:read",
  "document:read",
  "report:read",
  "audit:read",
  "rules:read",
];

const MCP_STANDARD_EXAMPLE = `{
  "connector": "my-law",
  "name": "我的法规库",
  "url": "https://mcp.example.com/mcp",
  "token": "（由服务端加密保存，不会回显）",
  "permission": "law:read",
  "allowed_tools": ["search_law", "get_article"],
  "allow_private_networks": false,
  "timeout_seconds": 15
}`;

const LOCAL_SKILL_KEY = "idca.localSkills.v1";

type LocalSkill = AssistantSkill & { local: true };

type McpFormState = {
  connector: string;
  name: string;
  url: string;
  token: string;
  permission: string;
  allowedTools: string;
  allowPrivateNetworks: boolean;
  timeoutSeconds: string;
};

const EMPTY_MCP_FORM: McpFormState = {
  connector: "",
  name: "",
  url: "",
  token: "",
  permission: "law:read",
  allowedTools: "",
  allowPrivateNetworks: false,
  timeoutSeconds: "15",
};

type SkillFormState = {
  name: string;
  description: string;
  prompt: string;
  triggers: string;
  cloud: boolean;
  enabled: boolean;
};

const EMPTY_SKILL_FORM: SkillFormState = {
  name: "",
  description: "",
  prompt: "",
  triggers: "",
  cloud: true,
  enabled: true,
};

const FIELD =
  "mt-1 h-10 w-full rounded-control border border-line bg-paper px-3 text-sm text-ink outline-none placeholder:text-ink-muted focus:border-ink";
const TEXTAREA =
  "mt-1 w-full rounded-control border border-line bg-paper px-3 py-2 text-sm leading-relaxed text-ink outline-none placeholder:text-ink-muted focus:border-ink";

function splitList(value: string): string[] {
  return value
    .split(/[\n,，、]/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function readLocalSkills(): LocalSkill[] {
  try {
    const raw = window.localStorage.getItem(LOCAL_SKILL_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is Partial<AssistantSkill> => Boolean(item) && typeof item === "object")
      .filter((item) => typeof item.id === "string" && typeof item.name === "string")
      .map((item) => ({
        id: String(item.id),
        key: String(item.key || item.id),
        name: String(item.name || ""),
        description: String(item.description || ""),
        prompt: String(item.prompt || ""),
        triggers: Array.isArray(item.triggers)
          ? item.triggers.map((trigger) => String(trigger)).filter(Boolean)
          : [],
        builtin: false,
        enabled: Boolean(item.enabled),
        cloud: false,
        local: true as const,
      }));
  } catch {
    return [];
  }
}

function writeLocalSkills(items: LocalSkill[]) {
  try {
    window.localStorage.setItem(LOCAL_SKILL_KEY, JSON.stringify(items));
  } catch {
    // localStorage 不可用时（隐私模式/配额满）本次仍保留在内存 state 中。
  }
}

function errText(err: unknown, fallback: string): string {
  return err instanceof ApiError || err instanceof Error ? err.message : fallback;
}

export default function PluginsPage() {
  const [tab, setTab] = useState<PluginsTab>("plugins");
  const [query, setQuery] = useState("");
  const [options, setOptions] = useState<AssistantOptions | null>(null);
  const [prefs, setPrefs] = useState<AssistantPreferences | null>(null);
  const [skills, setSkills] = useState<AssistantSkill[]>([]);
  const [localSkills, setLocalSkills] = useState<LocalSkill[]>([]);
  const [mcpServers, setMcpServers] = useState<AssistantMcpServer[]>([]);
  const [canManageMcp, setCanManageMcp] = useState<boolean | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [pageNotice, setPageNotice] = useState("");
  const [busyId, setBusyId] = useState("");
  const [skillBusyId, setSkillBusyId] = useState("");
  const [deletingMcpId, setDeletingMcpId] = useState("");

  const [mcpDialogOpen, setMcpDialogOpen] = useState(false);
  const [mcpForm, setMcpForm] = useState<McpFormState>({ ...EMPTY_MCP_FORM });
  const [mcpBusy, setMcpBusy] = useState(false);
  const [mcpError, setMcpError] = useState("");

  const [skillDialogOpen, setSkillDialogOpen] = useState(false);
  const [skillForm, setSkillForm] = useState<SkillFormState>({ ...EMPTY_SKILL_FORM });
  const [skillBusy, setSkillBusy] = useState(false);
  const [skillError, setSkillError] = useState("");

  async function refreshData() {
    const [nextOptions, nextPrefs, nextSkills] = await Promise.all([
      getAssistantOptions(),
      getAssistantPreferences(),
      listAssistantSkills(),
    ]);
    setOptions(nextOptions);
    setPrefs(nextPrefs);
    setSkills(nextSkills);
  }

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const [nextOptions, nextPrefs, nextSkills] = await Promise.all([
          getAssistantOptions(),
          getAssistantPreferences(),
          listAssistantSkills(),
        ]);
        if (cancelled) return;
        setOptions(nextOptions);
        setPrefs(nextPrefs);
        setSkills(nextSkills);
        setLocalSkills(readLocalSkills());
        try {
          const servers = await listAssistantMcpServers();
          if (!cancelled) {
            setMcpServers(servers);
            setCanManageMcp(true);
          }
        } catch {
          if (!cancelled) setCanManageMcp(false);
        }
      } catch (err) {
        if (!cancelled) setError(errText(err, "读取插件目录失败，请稍后重试"));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const connectors: AssistantMcpConnectorOption[] = options?.mcp_connectors ?? [];
  const allSkills = useMemo(() => [...skills, ...localSkills], [skills, localSkills]);
  const keyword = query.trim().toLowerCase();
  const filteredConnectors = useMemo(
    () =>
      connectors.filter((item) => {
        if (!keyword) return true;
        const desc = PLUGIN_DESCRIPTIONS[item.id] ?? "";
        return `${item.name} ${desc} ${item.id}`.toLowerCase().includes(keyword);
      }),
    [connectors, keyword],
  );
  const filteredSkills = useMemo(
    () =>
      allSkills.filter((item) => {
        if (!keyword) return true;
        return `${item.name} ${item.description} ${item.triggers.join(" ")}`
          .toLowerCase()
          .includes(keyword);
      }),
    [allSkills, keyword],
  );
  const enabledCount = prefs?.mcp_connectors.length ?? 0;
  const enabledSkillCount = allSkills.filter((item) => item.enabled).length;
  const mcpServersByConnector = useMemo(
    () => new Map(mcpServers.map((item) => [item.connector, item])),
    [mcpServers],
  );

  function switchTab(next: PluginsTab) {
    setTab(next);
    setPageNotice("");
    window.requestAnimationFrame(() => {
      document.querySelector("main")?.scrollTo({ top: 0 });
    });
  }

  function closeMcpDialog() {
    if (mcpBusy) return;
    setMcpDialogOpen(false);
    setMcpError("");
  }

  function closeSkillDialog() {
    if (skillBusy) return;
    setSkillDialogOpen(false);
    setSkillError("");
  }

  function openAddDialog() {
    if (tab === "skills") {
      setSkillError("");
      setSkillForm({ ...EMPTY_SKILL_FORM });
      setSkillDialogOpen(true);
      return;
    }
    if (canManageMcp === false) {
      setPageNotice("当前账号没有 settings:write 权限，MCP 服务器需要由租户管理员添加。");
      return;
    }
    setMcpError("");
    setMcpForm({ ...EMPTY_MCP_FORM });
    setMcpDialogOpen(true);
  }

  function applyMcpPreset(item: AssistantMcpConnectorOption) {
    setMcpForm((value) => ({
      ...value,
      connector: item.id,
      name: item.name,
      permission: PRESET_PERMISSIONS[item.id] ?? value.permission,
    }));
  }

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
      setError(errText(err, "更新插件开关失败，请稍后重试"));
    } finally {
      setBusyId("");
    }
  }

  async function removeMcpServer(server: AssistantMcpServer) {
    if (deletingMcpId) return;
    if (!window.confirm(`移除 MCP 服务器「${server.name}」？使用该连接器的偏好也会一并失效。`)) return;
    setDeletingMcpId(server.id);
    setError("");
    try {
      await deleteAssistantMcpServer(server.id);
      await refreshData();
      setMcpServers((prev) => prev.filter((item) => item.id !== server.id));
      setPageNotice(`已移除 MCP 服务器「${server.name}」。`);
    } catch (err) {
      setError(err instanceof ApiError && err.status === 403
        ? "只有租户管理员（settings:write）可以移除 MCP 服务器"
        : errText(err, "移除 MCP 服务器失败"));
    } finally {
      setDeletingMcpId("");
    }
  }

  async function submitMcp(event: React.FormEvent) {
    event.preventDefault();
    setMcpError("");
    const connector = mcpForm.connector.trim().toLowerCase();
    const name = mcpForm.name.trim();
    const url = mcpForm.url.trim();
    const timeout = Number(mcpForm.timeoutSeconds);
    if (!connector || !name || !url) {
      setMcpError("请填写连接器标识、名称与 MCP 端点 URL");
      return;
    }
    if (!Number.isFinite(timeout) || timeout < 1 || timeout > 60) {
      setMcpError("超时时间需在 1–60 秒之间");
      return;
    }
    setMcpBusy(true);
    try {
      const saved = await createAssistantMcpServer({
        connector,
        name,
        url,
        token: mcpForm.token.trim() || undefined,
        permission: mcpForm.permission,
        read_only: true,
        enabled: true,
        allowed_tools: splitList(mcpForm.allowedTools),
        allow_private_networks: mcpForm.allowPrivateNetworks,
        timeout_seconds: timeout,
      });
      await refreshData();
      try {
        setMcpServers(await listAssistantMcpServers());
        setCanManageMcp(true);
      } catch {
        setMcpServers((prev) => [...prev, saved]);
      }
      setMcpDialogOpen(false);
      setMcpForm({ ...EMPTY_MCP_FORM });
      setPageNotice(
        `已添加 MCP 服务器「${saved.name}」。请点击下方连接器卡片右侧的「+」启用；凭据已由服务端加密保存。`,
      );
    } catch (err) {
      setMcpError(errText(err, "添加 MCP 服务器失败，请检查标准范式与字段"));
    } finally {
      setMcpBusy(false);
    }
  }

  async function toggleSkill(item: AssistantSkill) {
    if (skillBusyId) return;
    setSkillBusyId(item.id);
    setError("");
    try {
      if (item.builtin || item.cloud) {
        const saved = await updateAssistantSkill(item.id, { enabled: !item.enabled });
        setSkills((prev) => prev.map((skill) => (skill.id === item.id ? saved : skill)));
      } else {
        const next = localSkills.map((skill) =>
          skill.id === item.id ? { ...skill, enabled: !skill.enabled } : skill,
        );
        setLocalSkills(next);
        writeLocalSkills(next);
      }
    } catch (err) {
      setError(errText(err, "更新技能开关失败，请稍后重试"));
    } finally {
      setSkillBusyId("");
    }
  }

  async function removeSkill(item: AssistantSkill) {
    if (skillBusyId) return;
    if (!window.confirm(`删除技能「${item.name}」？`)) return;
    setSkillBusyId(item.id);
    setError("");
    try {
      if (item.builtin) return;
      if (item.cloud) {
        await deleteAssistantSkill(item.id);
        setSkills((prev) => prev.filter((skill) => skill.id !== item.id));
      } else {
        const next = localSkills.filter((skill) => skill.id !== item.id);
        setLocalSkills(next);
        writeLocalSkills(next);
      }
    } catch (err) {
      setError(errText(err, "删除技能失败，请稍后重试"));
    } finally {
      setSkillBusyId("");
    }
  }

  async function uploadLocalSkill(item: AssistantSkill) {
    if (skillBusyId) return;
    setSkillBusyId(item.id);
    setError("");
    try {
      const saved = await createAssistantSkill({
        name: item.name,
        description: item.description,
        prompt: item.prompt,
        triggers: item.triggers,
        enabled: item.enabled,
      });
      setSkills((prev) => [...prev, saved]);
      const next = localSkills.filter((skill) => skill.id !== item.id);
      setLocalSkills(next);
      writeLocalSkills(next);
      setPageNotice(`技能「${item.name}」已上传云端；现在会在对话中根据任务自动匹配。`);
    } catch (err) {
      setError(errText(err, "上传云端失败，技能仍保留在本机"));
    } finally {
      setSkillBusyId("");
    }
  }

  async function submitSkill(event: React.FormEvent) {
    event.preventDefault();
    setSkillError("");
    const name = skillForm.name.trim();
    const prompt = skillForm.prompt.trim();
    if (!name || !prompt) {
      setSkillError("请填写技能名称与提示词");
      return;
    }
    setSkillBusy(true);
    try {
      const triggers = splitList(skillForm.triggers);
      if (skillForm.cloud) {
        const saved = await createAssistantSkill({
          name,
          description: skillForm.description.trim(),
          prompt,
          triggers,
          enabled: skillForm.enabled,
        });
        setSkills((prev) => [...prev, saved]);
        setPageNotice(
          `技能「${saved.name}」已上传云端${saved.enabled ? "并启用" : ""}；启用后 AI 会根据任务自动匹配。`,
        );
      } else {
        const localId = `local-${globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`}`;
        const local: LocalSkill = {
          id: localId,
          key: localId,
          name,
          description: skillForm.description.trim(),
          prompt,
          triggers,
          builtin: false,
          enabled: skillForm.enabled,
          cloud: false,
          local: true,
        };
        const next = [...localSkills, local];
        setLocalSkills(next);
        writeLocalSkills(next);
        setPageNotice(
          `技能「${local.name}」已保存到本机；${local.enabled ? "启用后仅本机可用" : "当前为停用"}。上传云端后才会参与 AI 自动选择。`,
        );
      }
      setSkillDialogOpen(false);
      setSkillForm({ ...EMPTY_SKILL_FORM });
    } catch (err) {
      setSkillError(errText(err, "保存技能失败，请稍后重试"));
    } finally {
      setSkillBusy(false);
    }
  }

  return (
    <AppShell active="plugins">
      <div className="mx-auto w-full max-w-[1080px] pb-10">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="font-serif text-2xl text-ink">插件</h1>
            <p className="mt-1 text-xs text-ink-muted">
              连接外部数据源（MCP 连接器）与技能。凭据只配置在服务端，不保存在浏览器。
            </p>
          </div>
          <div className="relative flex items-center gap-2">
            <button
              type="button"
              onClick={openAddDialog}
              aria-haspopup="dialog"
              className="inline-flex h-10 items-center rounded-full bg-[#1f1f1f] px-4 text-xs text-white transition-opacity duration-150 hover:opacity-90"
            >
              {tab === "skills" ? "添加技能" : "添加 MCP"}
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
                placeholder={tab === "skills" ? "搜索技能" : "搜索插件"}
                className="h-10 w-full rounded-full border border-line bg-surface pl-9 pr-3 text-xs text-ink outline-none placeholder:text-ink-muted focus:border-ink/40"
              />
            </label>
          </div>
        </div>

        {pageNotice ? (
          <div className="mt-4 flex items-start justify-between gap-3 rounded-card border border-line bg-surface px-4 py-3 text-xs leading-relaxed text-ink-muted">
            <span>{pageNotice}</span>
            <button
              type="button"
              onClick={() => setPageNotice("")}
              aria-label="关闭提示"
              className="shrink-0 text-ink-muted hover:text-ink"
            >
              ×
            </button>
          </div>
        ) : null}

        <div className="mt-5 flex flex-wrap items-center gap-3">
          <div role="tablist" aria-label="插件与技能" className="inline-flex rounded-full border border-line bg-[#f1f0ed] p-1">
            {(
              [
                ["plugins", `插件 ${connectors.length}`],
                ["skills", `技能 ${allSkills.length}`],
              ] as [PluginsTab, string][]
            ).map(([id, label]) => {
              const active = tab === id;
              return (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => switchTab(id)}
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
              已启用 {enabledCount} 个连接器
            </span>
          ) : (
            <span className="text-xs text-ink-muted">
              已启用 {enabledSkillCount} 个技能 · 启用后 AI 会根据任务自动选择
            </span>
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
                <span className="text-xs text-ink-muted">MCP</span>
              </div>
              <div className="mt-3 grid gap-3 md:grid-cols-2">
                {filteredConnectors.map((item) => {
                  const enabled = prefs?.mcp_connectors.includes(item.id) ?? false;
                  const available = item.available && item.configured;
                  // options 中租户服务器的 server_id 是运行时 id（t-<connector>），
                  // 管理接口返回的是数据库行 id；两者通过 connector 关联。
                  const managed = item.server_id
                    ? mcpServersByConnector.get(item.id)
                    : undefined;
                  return (
                    <div
                      key={item.id}
                      className="flex items-center gap-3 rounded-card border border-line bg-surface px-4 py-3.5 shadow-card"
                    >
                      {item.logo ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={item.logo}
                          alt=""
                          width={36}
                          height={36}
                          className="h-9 w-9 shrink-0 rounded-[10px] object-contain"
                        />
                      ) : (
                        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] bg-accent-weak text-sm font-medium text-accent">
                          {(item.name || item.id).slice(0, 1)}
                        </span>
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-sm text-ink">{item.name}</div>
                        <div className="mt-0.5 line-clamp-2 text-xs leading-relaxed text-ink-muted">
                          {PLUGIN_DESCRIPTIONS[item.id] ?? (managed ? "自定义 MCP 服务器" : "外部数据连接器")}
                        </div>
                        {!available ? (
                          <div className="mt-0.5 text-xs text-ink-muted" title={item.reason}>
                            {item.configured ? item.reason || "已停用" : "未配置"}
                          </div>
                        ) : null}
                      </div>
                      <div className="flex shrink-0 flex-col items-end gap-1">
                        <button
                          type="button"
                          disabled={!available || !prefs || busyId === item.id}
                          onClick={() => void toggleConnector(item)}
                          title={!available ? item.reason : enabled ? "停用该连接器" : "启用该连接器"}
                          className={`h-8 rounded-full border px-3 text-xs transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-45 ${
                            enabled
                              ? "border-[#1b3555] bg-[#1b3555] text-white"
                              : "border-line text-ink hover:border-ink"
                          }`}
                        >
                          {busyId === item.id ? "…" : enabled ? "已启用" : "+"}
                        </button>
                        {managed ? (
                          <button
                            type="button"
                            disabled={deletingMcpId === managed.id}
                            onClick={() => void removeMcpServer(managed)}
                            className="text-xs text-ink-muted transition-colors duration-150 hover:text-danger disabled:opacity-40"
                          >
                            {deletingMcpId === managed.id ? "移除中…" : "移除"}
                          </button>
                        ) : null}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )
        ) : (
          <div className="mt-6">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-medium text-ink">技能</h2>
              <span className="text-xs text-ink-muted">支持内置与自定义技能，可在对话中自动匹配</span>
            </div>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              {filteredSkills.length === 0 ? (
                <p className="col-span-full rounded-card border border-dashed border-line px-4 py-8 text-center text-sm text-ink-muted">
                  {keyword ? "没有匹配的技能" : "还没有技能，点击「添加技能」创建"}
                </p>
              ) : (
                filteredSkills.map((item) => (
                  <div
                    key={item.id}
                    className={`rounded-card border bg-surface px-4 py-3.5 shadow-card ${
                      item.enabled ? "border-[#b9c7db]" : "border-line"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <div className="text-sm text-ink">{item.name}</div>
                          <span className="rounded-full bg-[#eef2f8] px-2 py-0.5 text-xs text-[#1b3555]">
                            {item.builtin ? "内置" : item.cloud ? "云端" : "仅本机"}
                          </span>
                          {item.enabled ? (
                            <span className="text-xs text-[#1b3555]">AI 可自动选择</span>
                          ) : null}
                        </div>
                        <div className="mt-1 text-xs leading-relaxed text-ink-muted">
                          {item.description || "（无描述）"}
                        </div>
                        {item.triggers.length > 0 ? (
                          <div className="mt-1 truncate text-xs text-ink-muted">
                            触发词：{item.triggers.join("、")}
                          </div>
                        ) : null}
                        {!item.builtin ? (
                          <div className="mt-1 line-clamp-1 text-xs text-ink-muted">
                            提示词：{item.prompt}
                          </div>
                        ) : null}
                      </div>
                      <div className="flex shrink-0 flex-col items-end gap-1.5">
                        <button
                          type="button"
                          role="switch"
                          aria-checked={item.enabled}
                          aria-label={`${item.enabled ? "停用" : "启用"}技能 ${item.name}`}
                          disabled={skillBusyId === item.id}
                          onClick={() => void toggleSkill(item)}
                          className={`h-8 rounded-full border px-3 text-xs transition-colors duration-150 disabled:opacity-40 ${
                            item.enabled
                              ? "border-[#1b3555] bg-[#1b3555] text-white"
                              : "border-line text-ink hover:border-ink"
                          }`}
                        >
                          {skillBusyId === item.id ? "…" : item.enabled ? "已启用" : "启用"}
                        </button>
                        {!item.builtin ? (
                          <div className="flex items-center gap-2 text-xs">
                            {!item.cloud ? (
                              <button
                                type="button"
                                disabled={skillBusyId === item.id}
                                onClick={() => void uploadLocalSkill(item)}
                                className="text-[#1b3555] hover:underline disabled:opacity-40"
                              >
                                上传云端
                              </button>
                            ) : null}
                            <button
                              type="button"
                              disabled={skillBusyId === item.id}
                              onClick={() => void removeSkill(item)}
                              className="text-ink-muted transition-colors duration-150 hover:text-danger disabled:opacity-40"
                            >
                              删除
                            </button>
                          </div>
                        ) : null}
                      </div>
                    </div>
                  </div>
                ))
              )}
            </div>
            <p className="mt-4 text-xs leading-relaxed text-ink-muted">
              启用后的技能会在每次对话时按任务与触发词自动匹配；没有匹配到技能时按普通助手回答。内置技能默认停用，可随时启停；自定义技能可以选择上传云端（跨设备、参与自动匹配）或只保存在本机浏览器。
            </p>
          </div>
        )}

        <p className="mt-8 text-xs leading-relaxed text-ink-muted">
          MCP 连接器仅支持服务端声明的服务器；未配置的连接器不会在网络中自动发现。插件能力与
          <a href="/settings" className="mx-1 text-ink underline underline-offset-4">
            平台设置
          </a>
          和账号中的助手偏好配合使用。
        </p>
      </div>

      {mcpDialogOpen ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="添加 MCP 服务器"
          className="fixed inset-0 z-[70] flex items-start justify-center overflow-y-auto bg-black/30 p-4 py-8"
          onClick={(event) => {
            if (event.target === event.currentTarget) closeMcpDialog();
          }}
        >
          <div className="w-full max-w-2xl rounded-card border border-line bg-surface p-5 shadow-card">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="font-serif text-lg text-ink">添加 MCP 服务器</h2>
                <p className="mt-1 text-xs leading-relaxed text-ink-muted">
                  由租户管理员登记；URL 与 Token 只保存在服务端并加密，浏览器不会回显 Token。
                </p>
              </div>
              <button
                type="button"
                onClick={closeMcpDialog}
                aria-label="关闭添加 MCP 服务器"
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-ink-muted hover:bg-[#eceae6] hover:text-ink"
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-4 w-4" aria-hidden="true">
                  <path d="M4 4l8 8M12 4l-8 8" />
                </svg>
              </button>
            </div>

            <div className="mt-4 flex flex-wrap gap-1.5">
              {connectors.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => applyMcpPreset(item)}
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs transition-colors duration-150 ${
                    mcpForm.connector === item.id
                      ? "border-ink bg-ink text-white"
                      : "border-line text-ink-muted hover:border-ink hover:text-ink"
                  }`}
                >
                  {item.logo ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={item.logo} alt="" className="h-4 w-4 rounded-[4px] object-contain" />
                  ) : null}
                  {item.name}
                </button>
              ))}
            </div>

            <details className="mt-4 rounded-card border border-line bg-paper px-4 py-3">
              <summary className="cursor-pointer text-sm font-medium text-ink">
                标准接入范式（Streamable HTTP MCP）
              </summary>
              <div className="mt-2 space-y-2 text-xs leading-relaxed text-ink-muted">
                <p>
                  ① 提供可访问的 Streamable HTTP MCP 端点（JSON-RPC 2.0：initialize → tools/list → tools/call）；
                  ② 需要鉴权时在此登记 Bearer Token，服务端加密保存且接口不回显；
                  ③ 仅暴露查询类工具（不提供写入）；④ 保存后在上方连接器卡片点击「+」启用。
                </p>
                <pre className="max-h-60 overflow-auto rounded-control bg-[#f5f5f4] p-3 font-mono text-[12px] leading-relaxed text-ink">
                  {MCP_STANDARD_EXAMPLE}
                </pre>
                <p>
                  <code className="font-mono text-ink">connector</code> 仅允许小写字母、数字、下划线、连字符，最多 24 字符；
                  <code className="mx-1 font-mono text-ink">allowed_tools</code> 留空表示允许该服务器全部可用工具。
                  <code className="mx-1 font-mono text-ink">permission</code> 选择本租户内该连接器可用的最小权限。
                </p>
              </div>
            </details>

            <form onSubmit={submitMcp} className="mt-4 space-y-3">
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="mcp-connector" className="text-xs text-ink-muted">连接器标识 *</label>
                  <input
                    id="mcp-connector"
                    value={mcpForm.connector}
                    onChange={(event) => setMcpForm((value) => ({ ...value, connector: event.target.value }))}
                    placeholder="例如 my-law"
                    className={FIELD}
                    required
                  />
                </div>
                <div>
                  <label htmlFor="mcp-name" className="text-xs text-ink-muted">显示名称 *</label>
                  <input
                    id="mcp-name"
                    value={mcpForm.name}
                    onChange={(event) => setMcpForm((value) => ({ ...value, name: event.target.value }))}
                    placeholder="例如 我的法规库"
                    className={FIELD}
                    required
                  />
                </div>
              </div>
              <div>
                <label htmlFor="mcp-url" className="text-xs text-ink-muted">MCP 端点 URL *</label>
                <input
                  id="mcp-url"
                  value={mcpForm.url}
                  onChange={(event) => setMcpForm((value) => ({ ...value, url: event.target.value }))}
                  placeholder="https://mcp.example.com/mcp"
                  className={FIELD}
                  required
                />
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="mcp-token" className="text-xs text-ink-muted">Bearer Token（可选）</label>
                  <input
                    id="mcp-token"
                    type="password"
                    autoComplete="new-password"
                    value={mcpForm.token}
                    onChange={(event) => setMcpForm((value) => ({ ...value, token: event.target.value }))}
                    placeholder="只加密保存在服务端，不回显"
                    className={FIELD}
                  />
                </div>
                <div>
                  <label htmlFor="mcp-permission" className="text-xs text-ink-muted">最小权限码</label>
                  <select
                    id="mcp-permission"
                    value={mcpForm.permission}
                    onChange={(event) => setMcpForm((value) => ({ ...value, permission: event.target.value }))}
                    className={FIELD}
                  >
                    {READ_PERMISSIONS.map((code) => (
                      <option key={code} value={code}>{code}</option>
                    ))}
                  </select>
                </div>
              </div>
              <div className="grid gap-3 sm:grid-cols-[1fr_150px]">
                <div>
                  <label htmlFor="mcp-tools" className="text-xs text-ink-muted">允许的工具（可选，逗号/换行分隔；空=全部）</label>
                  <input
                    id="mcp-tools"
                    value={mcpForm.allowedTools}
                    onChange={(event) => setMcpForm((value) => ({ ...value, allowedTools: event.target.value }))}
                    placeholder="search_law, get_article"
                    className={FIELD}
                  />
                </div>
                <div>
                  <label htmlFor="mcp-timeout" className="text-xs text-ink-muted">超时（秒）</label>
                  <input
                    id="mcp-timeout"
                    type="number"
                    min={1}
                    max={60}
                    value={mcpForm.timeoutSeconds}
                    onChange={(event) => setMcpForm((value) => ({ ...value, timeoutSeconds: event.target.value }))}
                    className={FIELD}
                  />
                </div>
              </div>
              <label className="flex items-start gap-2 text-xs leading-relaxed text-ink-muted">
                <input
                  type="checkbox"
                  checked={mcpForm.allowPrivateNetworks}
                  onChange={(event) => setMcpForm((value) => ({ ...value, allowPrivateNetworks: event.target.checked }))}
                  className="mt-0.5"
                />
                允许访问私有网络（仅内网自建 MCP 时勾选；公网端点必须使用 HTTPS）
              </label>
              {mcpError ? (
                <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">{mcpError}</p>
              ) : null}
              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={closeMcpDialog}
                  disabled={mcpBusy}
                  className="h-9 rounded-control border border-line px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={mcpBusy}
                  className="h-9 rounded-control bg-ink px-4 text-xs text-paper hover:bg-ink/90 disabled:opacity-40"
                >
                  {mcpBusy ? "保存中…" : "保存 MCP 服务器"}
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}

      {skillDialogOpen ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="添加技能"
          className="fixed inset-0 z-[70] flex items-start justify-center overflow-y-auto bg-black/30 p-4 py-8"
          onClick={(event) => {
            if (event.target === event.currentTarget) closeSkillDialog();
          }}
        >
          <div className="w-full max-w-xl rounded-card border border-line bg-surface p-5 shadow-card">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="font-serif text-lg text-ink">添加技能</h2>
                <p className="mt-1 text-xs leading-relaxed text-ink-muted">
                  自定义技能描述一类任务的提示词与触发词；启用后，AI 会按任务自动匹配。
                </p>
              </div>
              <button
                type="button"
                onClick={closeSkillDialog}
                aria-label="关闭添加技能"
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-ink-muted hover:bg-[#eceae6] hover:text-ink"
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-4 w-4" aria-hidden="true">
                  <path d="M4 4l8 8M12 4l-8 8" />
                </svg>
              </button>
            </div>
            <form onSubmit={submitSkill} className="mt-4 space-y-3">
              <div>
                <label htmlFor="skill-name" className="text-xs text-ink-muted">技能名称 *</label>
                <input
                  id="skill-name"
                  value={skillForm.name}
                  onChange={(event) => setSkillForm((value) => ({ ...value, name: event.target.value }))}
                  placeholder="例如 跨境合同审查"
                  className={FIELD}
                  required
                />
              </div>
              <div>
                <label htmlFor="skill-description" className="text-xs text-ink-muted">一句话描述</label>
                <input
                  id="skill-description"
                  value={skillForm.description}
                  onChange={(event) => setSkillForm((value) => ({ ...value, description: event.target.value }))}
                  placeholder="说明这个技能帮你做什么"
                  className={FIELD}
                />
              </div>
              <div>
                <label htmlFor="skill-prompt" className="text-xs text-ink-muted">提示词 / 工作方式 *</label>
                <textarea
                  id="skill-prompt"
                  value={skillForm.prompt}
                  onChange={(event) => setSkillForm((value) => ({ ...value, prompt: event.target.value }))}
                  rows={4}
                  placeholder="AI 匹配到该技能后应遵循的指令，例如：请按以下清单检查数据出境路径…"
                  className={TEXTAREA}
                  required
                />
              </div>
              <div>
                <label htmlFor="skill-triggers" className="text-xs text-ink-muted">触发词（可选，逗号/换行分隔）</label>
                <input
                  id="skill-triggers"
                  value={skillForm.triggers}
                  onChange={(event) => setSkillForm((value) => ({ ...value, triggers: event.target.value }))}
                  placeholder="例如：出境、标准合同、跨境"
                  className={FIELD}
                />
                <p className="mt-1 text-xs leading-relaxed text-ink-muted">
                  用于 AI 按任务自动匹配；不填则只能手动在对话技能菜单中使用，不会自动选中。
                </p>
              </div>
              <div className="space-y-2 rounded-card border border-line bg-paper px-3 py-2.5 text-xs leading-relaxed text-ink-muted">
                <label className="flex items-start gap-2">
                  <input
                    type="checkbox"
                    checked={skillForm.cloud}
                    onChange={(event) => setSkillForm((value) => ({ ...value, cloud: event.target.checked }))}
                    className="mt-0.5"
                  />
                  上传云端（保存到服务端，其他设备登录后也可使用，可参与 AI 自动匹配）
                </label>
                <label className="flex items-start gap-2">
                  <input
                    type="checkbox"
                    checked={skillForm.enabled}
                    onChange={(event) => setSkillForm((value) => ({ ...value, enabled: event.target.checked }))}
                    className="mt-0.5"
                  />
                  保存后立即启用，让 AI 在任务匹配时自动选择
                </label>
                {!skillForm.cloud ? (
                  <p className="border-l-2 border-line pl-2 text-ink-muted">
                    不上传云端：仅保存在当前浏览器 localStorage，不会参与服务端 AI 自动匹配；之后可随时在技能卡片上点击「上传云端」。
                  </p>
                ) : null}
              </div>
              {skillError ? (
                <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">{skillError}</p>
              ) : null}
              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={closeSkillDialog}
                  disabled={skillBusy}
                  className="h-9 rounded-control border border-line px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={skillBusy}
                  className="h-9 rounded-control bg-ink px-4 text-xs text-paper hover:bg-ink/90 disabled:opacity-40"
                >
                  {skillBusy ? "保存中…" : skillForm.cloud ? "保存并上传云端" : "仅保存到本机"}
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}
    </AppShell>
  );
}
