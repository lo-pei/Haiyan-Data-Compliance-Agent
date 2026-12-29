"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";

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

type PluginsTab = "connectors" | "skills" | "plugins";

type BuiltinPlugin = {
  key: string;
  name: string;
  description: string;
  href: string;
  category: string;
};

type PluginEntry = BuiltinPlugin & { custom?: boolean };

const CUSTOM_PLUGINS_STORAGE_KEY = "idca.customPlugins.v1";

function readCustomPlugins(): PluginEntry[] {
  try {
    const raw = window.localStorage.getItem(CUSTOM_PLUGINS_STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (item): item is PluginEntry =>
          Boolean(item) &&
          typeof item === "object" &&
          typeof (item as PluginEntry).key === "string" &&
          typeof (item as PluginEntry).name === "string" &&
          typeof (item as PluginEntry).href === "string",
      )
      .map((item) => ({
        key: item.key,
        name: item.name,
        description: item.description || "",
        href: item.href,
        category: item.category || "自定义插件",
        custom: true,
      }));
  } catch {
    return [];
  }
}

function persistCustomPlugins(items: PluginEntry[]): void {
  try {
    window.localStorage.setItem(CUSTOM_PLUGINS_STORAGE_KEY, JSON.stringify(items));
  } catch {
    // 本机存储不可用时仅当前页面生效
  }
}

function isExternalPluginHref(href: string): boolean {
  return /^https?:\/\//i.test(href);
}

const BUILTIN_PLUGINS: BuiltinPlugin[] = [
  {
    key: "review",
    name: "文档合规审查",
    description: "上传隐私政策或数据协议，执行内置规则集，输出可举证的风险清单。",
    href: "/workbench",
    category: "合规审查",
  },
  {
    key: "law",
    name: "法规检索与问答",
    description: "检索三部法律 210 条条文，支持多轮法规问答并留存会话。",
    href: "/law",
    category: "法规检索",
  },
  {
    key: "product",
    name: "产品 / 平台合规审查",
    description: "抓取产品页面并审查隐私合规要点与风险。",
    href: "/product-review",
    category: "合规审查",
  },
  {
    key: "cross-border",
    name: "数据出境评估",
    description: "按场景判定出境路径、义务清单与缺项。",
    href: "/cross-border",
    category: "合规评估",
  },
  {
    key: "dpia",
    name: "影响评估（DPIA）",
    description: "按场景问卷评估风险等级并生成结论。",
    href: "/dpia",
    category: "合规评估",
  },
  {
    key: "incidents",
    name: "安全事件",
    description: "登记、分级与处置数据安全事件。",
    href: "/incidents",
    category: "运营处置",
  },
  {
    key: "remediation",
    name: "整改任务",
    description: "登记或推进整改任务、会签与提醒。",
    href: "/remediation",
    category: "运营处置",
  },
  {
    key: "deliveries",
    name: "通知投递",
    description: "查看邮件与站内通知的投递记录。",
    href: "/deliveries",
    category: "运营处置",
  },
  {
    key: "assets",
    name: "数据资产",
    description: "维护数据源、数据资产与字段分类分级。",
    href: "/assets",
    category: "数据治理",
  },
  {
    key: "knowledge",
    name: "知识库",
    description: "本地 Markdown 知识库、双链与关系图谱。",
    href: "/knowledge",
    category: "知识与文档",
  },
  {
    key: "library",
    name: "文档夹",
    description: "浏览历史对话与项目产出文档。",
    href: "/library",
    category: "知识与文档",
  },
  {
    key: "audit",
    name: "审计日志",
    description: "查看登录、配置变更、审查与助手调用等审计事件。",
    href: "/audit",
    category: "安全审计",
  },
];

const SKILL_CATEGORY_ORDER = [
  "办公文件处理类",
  "专业技术类",
  "内容生成类",
  "自定义技能",
];

const SKILL_CATEGORY_BY_ID: Record<string, string> = {
  "builtin-doc-review": "办公文件处理类",
  "builtin-dpia": "办公文件处理类",
  "builtin-cross-border": "办公文件处理类",
  "builtin-product-review": "办公文件处理类",
  "builtin-law-qa": "专业技术类",
  "builtin-skill-installer": "专业技术类",
  "builtin-create-statusline": "专业技术类",
  "builtin-match-settings": "专业技术类",
  "builtin-openai-docs": "专业技术类",
  "builtin-review-agent": "专业技术类",
  "builtin-skill-creator": "专业技术类",
  "builtin-imagegen": "内容生成类",
};

function skillCategoryOf(item: AssistantSkill): string {
  if (!item.builtin) return "自定义技能";
  return SKILL_CATEGORY_BY_ID[item.id] ?? "专业技术类";
}

const PLUGIN_DESCRIPTIONS: Record<string, string> = {
  pkulaw: "法律法规、案例与裁判文书智能检索",
  qcc: "企业工商信息、股权与关联关系查询",
  huayu: "法律法规与司法数据检索",
  ima: "ima 知识库内容问答与检索",
  "tencent-docs": "腾讯文档内容检索与读取",
  "tencent-meeting": "腾讯会议会议记录与纪要读取",
  github: "代码仓库、Issue 与 Pull Request 检索",
  tdx: "行情与证券数据检索",
  feishu: "飞书消息、文档、日程与多维表格数据检索",
  obsidian: "本地 Obsidian 笔记库与知识图谱内容检索",
  notion: "Notion 页面、数据库与知识库内容检索",
  wecom: "企业微信消息、文档、日程与通讯录查询",
  dingtalk: "钉钉消息、文档、日程与审批数据查询",
  yuque: "语雀知识库与文档内容检索",
  wps: "WPS 云文档与表格内容检索",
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
  feishu: "workflow:read",
  obsidian: "document:read",
  notion: "document:read",
  wecom: "workflow:read",
  dingtalk: "workflow:read",
  yuque: "document:read",
  wps: "document:read",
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

function stripYamlValue(value: string): string {
  const text = value.trim();
  if (
    (text.startsWith('"') && text.endsWith('"')) ||
    (text.startsWith("'") && text.endsWith("'"))
  ) {
    return text.slice(1, -1).trim();
  }
  return text;
}

function parseSkillMarkdown(raw: string, fileName: string): {
  name: string;
  description: string;
  prompt: string;
  triggers: string[];
} {
  const cleaned = raw.replace(/^\ufeff/, "");
  let frontmatter = "";
  let body = cleaned;
  const match = cleaned.match(/^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/);
  if (match) {
    frontmatter = match[1];
    body = cleaned.slice(match[0].length);
  }
  const lines = frontmatter.split(/\r?\n/);
  let name = "";
  let description = "";
  const triggers: string[] = [];
  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index];
    const nameMatch = line.match(/^\s*name\s*:\s*(.*)$/i);
    if (nameMatch) {
      name = stripYamlValue(nameMatch[1]);
      continue;
    }
    const descMatch = line.match(/^\s*description\s*:\s*(.*)$/i);
    if (descMatch) {
      const first = descMatch[1].trim();
      if (!first || first === ">" || first === "|" || first === "|-" || first === ">-") {
        const collected: string[] = [];
        for (let next = index + 1; next < lines.length; next += 1) {
          if (/^\s+\S/.test(lines[next])) collected.push(lines[next].trim());
          else break;
        }
        description = collected.join(" ").trim();
      } else {
        description = stripYamlValue(first);
      }
      continue;
    }
    const triggerMatch = line.match(/^\s*triggers\s*:\s*(.*)$/i);
    if (triggerMatch) {
      const inline = triggerMatch[1].trim();
      if (inline) {
        const values = inline.startsWith("[") && inline.endsWith("]")
          ? inline.slice(1, -1).split(",")
          : inline.split(/[,，、]/);
        triggers.push(...values.map((item) => stripYamlValue(item)).filter(Boolean));
      } else {
        for (let next = index + 1; next < lines.length; next += 1) {
          const itemMatch = lines[next].match(/^\s*-\s+(.*)$/);
          if (itemMatch) triggers.push(stripYamlValue(itemMatch[1]));
          else if (lines[next].trim()) break;
        }
      }
    }
  }
  const fallbackName = fileName.replace(/\.(md|markdown|txt)$/i, "").trim();
  const fallbackDesc = body
    .split(/\r?\n/)
    .map((line) => line.replace(/^#+\s*/, "").trim())
    .find(Boolean) ?? "";
  return {
    name: name || fallbackName || "未命名技能",
    description: (description || fallbackDesc).slice(0, 500),
    prompt: body.trim(),
    triggers: [...new Set(triggers)].slice(0, 24),
  };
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

function SlidingSwitch({
  checked,
  onChange,
  disabled,
  label,
}: {
  checked: boolean;
  onChange: () => void;
  disabled?: boolean;
  label: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={onChange}
      className={`relative h-4 w-7 shrink-0 rounded-full transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-40 ${
        checked ? "bg-accent" : "bg-ink-muted/40"
      }`}
    >
      <span
        className={`absolute top-0.5 h-3 w-3 rounded-full bg-white shadow-sm left-0.5 transition-transform duration-150 ${
          checked ? "translate-x-3" : "translate-x-0"
        }`}
      />
    </button>
  );
}

export default function PluginsPage() {
  const [tab, setTab] = useState<PluginsTab>("connectors");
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
  const [bulkSkillBusy, setBulkSkillBusy] = useState(false);
  const [deletingMcpId, setDeletingMcpId] = useState("");

  const [mcpDialogOpen, setMcpDialogOpen] = useState(false);
  const [mcpForm, setMcpForm] = useState<McpFormState>({ ...EMPTY_MCP_FORM });
  const [mcpBusy, setMcpBusy] = useState(false);
  const [mcpError, setMcpError] = useState("");

  const [skillDialogOpen, setSkillDialogOpen] = useState(false);
  const [skillForm, setSkillForm] = useState<SkillFormState>({ ...EMPTY_SKILL_FORM });
  const [skillBusy, setSkillBusy] = useState(false);
  const [skillError, setSkillError] = useState("");
  const [skillFileName, setSkillFileName] = useState("");
  const [skillReading, setSkillReading] = useState(false);
  const skillFileInputRef = useRef<HTMLInputElement | null>(null);

  const [customPlugins, setCustomPlugins] = useState<PluginEntry[]>([]);
  const [pluginDialogOpen, setPluginDialogOpen] = useState(false);
  const [pluginForm, setPluginForm] = useState({
    name: "",
    href: "",
    category: "",
    description: "",
  });
  const [pluginError, setPluginError] = useState("");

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
        setCustomPlugins(readCustomPlugins());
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
        return `${item.name} ${item.key} ${item.description} ${item.triggers.join(" ")}`
          .toLowerCase()
          .includes(keyword);
      }),
    [allSkills, keyword],
  );
  const groupedSkills = useMemo(() => {
    const groups = new Map<string, AssistantSkill[]>();
    for (const item of filteredSkills) {
      const category = skillCategoryOf(item);
      const bucket = groups.get(category);
      if (bucket) bucket.push(item);
      else groups.set(category, [item]);
    }
    const ordered = SKILL_CATEGORY_ORDER.filter((category) =>
      groups.has(category),
    ).map((category) => ({ category, items: groups.get(category) ?? [] }));
    for (const [category, items] of groups) {
      if (!SKILL_CATEGORY_ORDER.includes(category)) {
        ordered.push({ category, items });
      }
    }
    return ordered;
  }, [filteredSkills]);
  const allPlugins = useMemo<PluginEntry[]>(
    () => [...BUILTIN_PLUGINS, ...customPlugins],
    [customPlugins],
  );
  const filteredPlugins = useMemo(
    () =>
      allPlugins.filter((item) => {
        if (!keyword) return true;
        return `${item.name} ${item.description} ${item.category}`
          .toLowerCase()
          .includes(keyword);
      }),
    [allPlugins, keyword],
  );
  const pluginSearchPlaceholder =
    tab === "connectors" ? "搜索连接器" : tab === "skills" ? "搜索技能" : "搜索插件";
  const allSkillsEnabled = allSkills.length > 0 && allSkills.every((item) => item.enabled);
  const mcpServersByConnector = useMemo(
    () => new Map(mcpServers.map((item) => [item.connector, item])),
    [mcpServers],
  );

  function switchTab(next: PluginsTab) {
    setTab(next);
    setPageNotice("");
    setQuery("");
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
    setSkillFileName("");
    setSkillReading(false);
  }

  async function setAllSkillsEnabled(enabled: boolean) {
    if (bulkSkillBusy || skillBusyId || allSkills.length === 0) return;
    setBulkSkillBusy(true);
    setError("");
    setPageNotice("");
    let failed = 0;
    try {
      for (const item of allSkills) {
        if (item.enabled === enabled || !(item.builtin || item.cloud)) continue;
        try {
          const saved = await updateAssistantSkill(item.id, { enabled });
          setSkills((previous) =>
            previous.map((skill) => (skill.id === item.id ? saved : skill)),
          );
        } catch {
          failed += 1;
        }
      }
      const nextLocal = localSkills.map((item) => ({ ...item, enabled }));
      setLocalSkills(nextLocal);
      writeLocalSkills(nextLocal);
      if (failed > 0) {
        setError(`部分技能更新失败（${failed} 个），请稍后重试`);
      }
    } finally {
      setBulkSkillBusy(false);
    }
  }

  function closePluginDialog() {
    setPluginDialogOpen(false);
    setPluginError("");
  }

  function saveCustomPlugin(event: React.FormEvent) {
    event.preventDefault();
    const name = pluginForm.name.trim();
    let href = pluginForm.href.trim();
    if (!name || !href) {
      setPluginError("请填写插件名称与入口链接");
      return;
    }
    if (name.length > 40) {
      setPluginError("插件名称不能超过 40 个字");
      return;
    }
    if (!href.startsWith("/") && !isExternalPluginHref(href)) {
      href = `https://${href}`;
    }
    if (!href.startsWith("/") && !isExternalPluginHref(href)) {
      setPluginError("入口链接需以 http(s):// 开头，或以 / 开头的站内路径");
      return;
    }
    const next: PluginEntry[] = [
      ...customPlugins,
      {
        key: `custom-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`,
        name,
        description: pluginForm.description.trim().slice(0, 160),
        href,
        category: pluginForm.category.trim().slice(0, 24) || "自定义插件",
        custom: true,
      },
    ];
    setCustomPlugins(next);
    persistCustomPlugins(next);
    setPluginDialogOpen(false);
    setPluginError("");
    setPageNotice(`已添加插件「${name}」。自定义插件保存在本机浏览器。`);
  }

  function removeCustomPlugin(item: PluginEntry) {
    if (!window.confirm(`移除自定义插件「${item.name}」？`)) return;
    const next = customPlugins.filter((plugin) => plugin.key !== item.key);
    setCustomPlugins(next);
    persistCustomPlugins(next);
    setPageNotice(`已移除自定义插件「${item.name}」。`);
  }

  function openAddDialog() {
    if (tab === "plugins") {
      setPluginError("");
      setPluginForm({ name: "", href: "", category: "", description: "" });
      setPluginDialogOpen(true);
      return;
    }
    if (tab === "skills") {
      setSkillError("");
      setSkillForm({ ...EMPTY_SKILL_FORM });
      setSkillFileName("");
      setSkillReading(false);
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
    if (skillBusyId || bulkSkillBusy) return;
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

  async function onSkillFilePicked(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setSkillError("");
    if (!/\.(md|markdown|txt)$/i.test(file.name)) {
      setSkillError("请上传 .md / .markdown / .txt 的技能文件（支持带 YAML frontmatter 的 SKILL.md）");
      return;
    }
    if (file.size > 512 * 1024) {
      setSkillError("技能文件不能超过 512KB");
      return;
    }
    setSkillReading(true);
    try {
      const text = await file.text();
      const parsed = parseSkillMarkdown(text, file.name);
      if (!parsed.prompt.trim()) {
        setSkillError("技能文件正文为空，请检查文件内容");
        setSkillFileName("");
        return;
      }
      setSkillForm({
        name: parsed.name.slice(0, 120),
        description: parsed.description.slice(0, 500),
        prompt: parsed.prompt,
        triggers: parsed.triggers.join("、"),
        cloud: true,
        enabled: true,
      });
      setSkillFileName(file.name);
      if (parsed.prompt.length > 50000) {
        setSkillError("技能正文超过 50000 字符上限，请精简后再上传");
      }
    } catch {
      setSkillError("读取技能文件失败，请确认文件为 UTF-8 文本");
      setSkillFileName("");
    } finally {
      setSkillReading(false);
    }
  }

  async function submitSkill(event: React.FormEvent) {
    event.preventDefault();
    setSkillError("");
    const name = skillForm.name.trim();
    const prompt = skillForm.prompt.trim();
    if (!name || !prompt) {
      setSkillError("请先上传技能文件并确认技能名称与提示词");
      return;
    }
    if (prompt.length > 50000) {
      setSkillError("技能正文超过 50000 字符上限，请精简后再上传");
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
            <h1 className="font-serif text-2xl text-ink">拓展坞</h1>
          </div>
          <div className="relative flex items-center gap-2">
            <button
              type="button"
              onClick={openAddDialog}
              aria-haspopup="dialog"
              className="inline-flex h-10 w-[108px] shrink-0 items-center justify-center rounded-control bg-accent px-4 text-sm leading-none text-on-accent transition-opacity duration-150 hover:opacity-90"
            >
              {tab === "connectors" ? "添加连接器" : tab === "skills" ? "添加技能" : "添加插件"}
            </button>
            <label className="relative flex h-10 w-full min-w-[180px] items-center sm:w-64">
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" className="pointer-events-none absolute left-3 h-4 w-4 text-ink-muted" aria-hidden="true">
                <circle cx="7" cy="7" r="4.2" />
                <path d="M10.2 10.2L14 14" />
              </svg>
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                aria-label={pluginSearchPlaceholder}
                placeholder={pluginSearchPlaceholder}
                className="h-10 w-full rounded-control border border-line bg-surface pl-9 pr-8 text-sm text-ink outline-none placeholder:text-ink-muted focus:border-ink/40"
              />
              {query ? (
                <button
                  type="button"
                  onClick={() => setQuery("")}
                  aria-label={`清空${tab === "connectors" ? "连接器" : tab === "skills" ? "技能" : "插件"}搜索`}
                  className="absolute right-3 text-sm text-ink-muted hover:text-ink"
                >
                  ×
                </button>
              ) : null}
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
          <div role="tablist" aria-label="拓展坞内容" className="inline-flex w-full max-w-sm gap-1 rounded-xl border border-line bg-side p-1">
            {(
              [
                ["connectors", `连接器 ${connectors.length}`],
                ["skills", `技能 ${allSkills.length}`],
                ["plugins", `插件 ${allPlugins.length}`],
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
                  className={`inline-flex h-8 flex-1 items-center justify-center rounded-control px-1 text-center text-sm transition-colors duration-150 ${
                    active ? "bg-surface text-ink shadow-card" : "text-ink-muted hover:text-ink"
                  }`}
                >
                  {label}
                </button>
              );
            })}
          </div>
        </div>

        {error ? (
          <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
            {error}
          </p>
        ) : null}

        {tab === "connectors" ? (
          loading ? (
            <p className="mt-10 text-sm text-ink-muted">正在加载连接器…</p>
          ) : filteredConnectors.length === 0 ? (
            <p className="mt-10 rounded-card border border-dashed border-line px-4 py-8 text-center text-sm text-ink-muted">
              {keyword ? "没有匹配的连接器" : "暂无可用连接器"}
            </p>
          ) : (
            <div className="mt-6">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-normal text-ink">连接器</h2>
              </div>
              <div className="mt-3 grid gap-2.5 md:grid-cols-3">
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
                      className="flex items-center gap-2.5 rounded-card border border-line bg-surface px-3 py-3 shadow-card"
                    >
                      {item.logo ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img
                          src={item.logo}
                          alt=""
                          width={36}
                          height={36}
                          className="h-8 w-8 shrink-0 rounded-[9px] object-contain"
                        />
                      ) : (
                        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[9px] bg-accent-weak text-sm font-normal text-accent">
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
                        <SlidingSwitch
                          checked={enabled}
                          onChange={() => void toggleConnector(item)}
                          disabled={!available || !prefs || busyId === item.id}
                          label={`${!available ? "未配置 " : ""}${item.name} 连接器`}
                        />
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
        ) : tab === "skills" ? (
          <div className="mt-6">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-normal text-ink">技能</h2>
              <button
                type="button"
                onClick={() => void setAllSkillsEnabled(!allSkillsEnabled)}
                disabled={bulkSkillBusy || Boolean(skillBusyId) || allSkills.length === 0}
                className="h-8 rounded-control border border-line bg-surface px-3 text-xs text-ink transition-colors hover:border-ink disabled:opacity-40"
              >
                {bulkSkillBusy ? "处理中…" : allSkillsEnabled ? "全部停用" : "全部启用"}
              </button>
            </div>
            {groupedSkills.length === 0 ? (
              <p className="mt-3 rounded-card border border-dashed border-line px-4 py-8 text-center text-sm text-ink-muted">
                {keyword ? "没有匹配的技能" : "还没有技能，点击「添加技能」上传技能文件"}
              </p>
            ) : (
              <div className="mt-4 space-y-5">
                {groupedSkills.map((group) => (
                  <section key={group.category}>
                    <div className="flex items-center justify-between">
                      <h3 className="text-sm font-normal text-ink">{group.category}</h3>
                      <span className="text-xs text-ink-muted">{group.items.length} 项</span>
                    </div>
                    <div className="mt-2 grid gap-3 md:grid-cols-2">
                      {group.items.map((item) => (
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
                                <span className="rounded-full bg-accent-weak px-2 py-0.5 text-xs text-accent">
                                  {item.builtin ? "内置" : item.cloud ? "云端" : "仅本机"}
                                </span>
                                {item.enabled ? (
                                  <span className="text-xs text-accent">AI 可自动选择</span>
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
                              <SlidingSwitch
                                checked={item.enabled}
                                onChange={() => void toggleSkill(item)}
                                disabled={skillBusyId === item.id || bulkSkillBusy}
                                label={`${item.enabled ? "停用" : "启用"}技能 ${item.name}`}
                              />
                              {!item.builtin ? (
                                <div className="flex items-center gap-2 text-xs">
                                  {!item.cloud ? (
                                    <button
                                      type="button"
                                      disabled={skillBusyId === item.id}
                                      onClick={() => void uploadLocalSkill(item)}
                                      className="text-accent hover:underline disabled:opacity-40"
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
                      ))}
                    </div>
                  </section>
                ))}
              </div>
            )}
          </div>
        ) : (
          <div className="mt-6">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-normal text-ink">插件</h2>
              <span className="text-xs text-ink-muted">
                {filteredPlugins.length} 个插件
                {customPlugins.length > 0
                  ? `（其中 ${customPlugins.length} 个自定义）`
                  : ""}
              </span>
            </div>
            {filteredPlugins.length === 0 ? (
              <p className="mt-3 rounded-card border border-dashed border-line px-4 py-8 text-center text-sm text-ink-muted">
                没有匹配的插件
              </p>
            ) : (
              <div className="mt-3 grid gap-3 md:grid-cols-2">
                {filteredPlugins.map((item) => {
                  const external = isExternalPluginHref(item.href);
                  const cardInner = (
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <div className="text-sm text-ink">{item.name}</div>
                          <span
                            className={`rounded-full px-2 py-0.5 text-xs ${
                              item.custom
                                ? "bg-[#f1f0ed] text-ink-muted"
                                : "bg-accent-weak text-accent"
                            }`}
                          >
                            {item.custom ? "自定义插件" : "内置插件"}
                          </span>
                        </div>
                        <div className="mt-1 text-xs leading-relaxed text-ink-muted">
                          {item.description || "自定义插件入口"}
                        </div>
                        <div className="mt-2 text-xs text-ink-muted">{item.category}</div>
                      </div>
                      <span className="shrink-0 text-xs text-ink-muted transition-colors group-hover:text-ink">
                        打开 →
                      </span>
                    </div>
                  );
                  if (item.custom) {
                    return (
                      <div
                        key={item.key}
                        className="group rounded-card border border-line bg-surface px-4 py-3.5 shadow-card transition-colors duration-150 hover:border-ink/30"
                      >
                        {external ? (
                          <a
                            href={item.href}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="block"
                          >
                            {cardInner}
                          </a>
                        ) : (
                          <Link href={item.href} className="block">
                            {cardInner}
                          </Link>
                        )}
                        <div className="mt-2 flex justify-end border-t border-line/70 pt-2">
                          <button
                            type="button"
                            onClick={() => removeCustomPlugin(item)}
                            className="text-xs text-ink-muted transition-colors duration-150 hover:text-danger"
                          >
                            移除插件
                          </button>
                        </div>
                      </div>
                    );
                  }
                  return (
                    <Link
                      key={item.key}
                      href={item.href}
                      className="group rounded-card border border-line bg-surface px-4 py-3.5 shadow-card transition-colors duration-150 hover:border-ink/30"
                    >
                      {cardInner}
                    </Link>
                  );
                })}
              </div>
            )}
          </div>

        )}

      </div>

      {mcpDialogOpen ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="添加 MCP 服务器"
          className="fixed inset-0 z-[70] flex items-center justify-center overflow-y-auto bg-black/30 p-4"
          onClick={(event) => {
            if (event.target === event.currentTarget) closeMcpDialog();
          }}
        >
          <div className="max-h-[calc(100dvh-2rem)] w-full max-w-2xl overflow-y-auto rounded-card border border-line bg-surface p-5 shadow-card">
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
              <summary className="cursor-pointer text-sm font-normal text-ink">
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
          className="fixed inset-0 z-[70] flex items-center justify-center overflow-y-auto bg-black/30 p-4"
          onClick={(event) => {
            if (event.target === event.currentTarget) closeSkillDialog();
          }}
        >
          <div className="max-h-[calc(100dvh-2rem)] w-full max-w-2xl overflow-y-auto rounded-card border border-line bg-surface p-5 shadow-card">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="font-serif text-lg text-ink">添加技能</h2>
                <p className="mt-1 text-xs leading-relaxed text-ink-muted">
                  上传一个技能文件，系统会读取其中的名称、描述、触发词与正文。支持带 YAML frontmatter 的 SKILL.md / Markdown 文本。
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
            <label className="mt-4 flex cursor-pointer flex-col items-center justify-center rounded-control border border-dashed border-line bg-paper px-4 py-6 text-center transition-colors hover:border-ink/50">
              <input
                ref={skillFileInputRef}
                type="file"
                accept=".md,.markdown,.txt,text/markdown,text/plain"
                onChange={(event) => void onSkillFilePicked(event)}
                className="sr-only"
              />
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-7 w-7 text-ink-muted" aria-hidden="true">
                <path d="M12 16V4m0 0L7.5 8.5M12 4l4.5 4.5M4 16.5v2a1.5 1.5 0 001.5 1.5h13a1.5 1.5 0 001.5-1.5v-2" />
              </svg>
              <span className="mt-2 text-sm text-ink">
                {skillReading
                  ? "正在读取技能文件…"
                  : skillFileName
                    ? `已读取：${skillFileName}（点击可更换文件）`
                    : "点击上传技能文件"}
              </span>
              <span className="mt-1 text-xs leading-relaxed text-ink-muted">
                SKILL.md / .markdown / .txt，不超过 512KB；可包含 name、description、triggers 的 YAML frontmatter
              </span>
            </label>
            {skillError ? (
              <p role="alert" className="mt-3 border-l-2 border-danger pl-3 text-xs text-danger">{skillError}</p>
            ) : null}
            {skillFileName ? (
              <form onSubmit={submitSkill} className="mt-4 space-y-3">
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label htmlFor="skill-name" className="text-xs text-ink-muted">技能名称 *</label>
                    <input
                      id="skill-name"
                      value={skillForm.name}
                      onChange={(event) => setSkillForm((value) => ({ ...value, name: event.target.value }))}
                      placeholder="例如 跨境合同审查"
                      className={FIELD}
                      maxLength={120}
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
                  </div>
                </div>
                <div>
                  <label htmlFor="skill-description" className="text-xs text-ink-muted">一句话描述</label>
                  <input
                    id="skill-description"
                    value={skillForm.description}
                    onChange={(event) => setSkillForm((value) => ({ ...value, description: event.target.value }))}
                    placeholder="说明这个技能帮你做什么"
                    className={FIELD}
                    maxLength={500}
                  />
                </div>
                <div>
                  <label htmlFor="skill-prompt" className="text-xs text-ink-muted">技能正文（读取自上传文件，可继续编辑）</label>
                  <textarea
                    id="skill-prompt"
                    value={skillForm.prompt}
                    onChange={(event) => setSkillForm((value) => ({ ...value, prompt: event.target.value }))}
                    rows={9}
                    placeholder="上传文件后此处显示技能正文"
                    className={TEXTAREA}
                    required
                  />
                  <p className="mt-1 text-[11px] text-ink-muted">
                    {skillForm.prompt.length} / 50000 字符 · 正文将作为匹配到技能后的工作方式指令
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
                    disabled={skillBusy || skillReading}
                    className="h-9 rounded-control bg-ink px-4 text-xs text-paper hover:bg-ink/90 disabled:opacity-40"
                  >
                    {skillBusy ? "保存中…" : skillForm.cloud ? "保存并上传云端" : "仅保存到本机"}
                  </button>
                </div>
              </form>
            ) : (
              <div className="mt-4 flex justify-end">
                <button
                  type="button"
                  onClick={closeSkillDialog}
                  className="h-9 rounded-control border border-line px-3 text-xs text-ink hover:border-ink"
                >
                  取消
                </button>
              </div>
            )}
          </div>
        </div>
      ) : null}

      {pluginDialogOpen ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="添加插件"
          className="fixed inset-0 z-[70] flex items-center justify-center overflow-y-auto bg-black/30 p-4"
          onClick={(event) => {
            if (event.target === event.currentTarget) closePluginDialog();
          }}
        >
          <div
            className="max-h-[calc(100dvh-2rem)] w-full max-w-lg overflow-y-auto rounded-card border border-line bg-surface p-5 shadow-card"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="font-serif text-lg text-ink">添加插件</h2>
                <p className="mt-1 text-xs leading-relaxed text-ink-muted">
                  添加一个自定义插件入口（保存在本机浏览器）；打开卡片可跳转到对应站内页面或外部链接。
                </p>
              </div>
              <button
                type="button"
                onClick={closePluginDialog}
                aria-label="关闭添加插件"
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-ink-muted hover:bg-[#eceae6] hover:text-ink"
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-4 w-4" aria-hidden="true">
                  <path d="M4 4l8 8M12 4l-8 8" />
                </svg>
              </button>
            </div>
            <form onSubmit={saveCustomPlugin} className="mt-4 space-y-3">
              <div>
                <label htmlFor="plugin-name" className="text-xs text-ink-muted">
                  插件名称 *
                </label>
                <input
                  id="plugin-name"
                  value={pluginForm.name}
                  onChange={(event) =>
                    setPluginForm((value) => ({ ...value, name: event.target.value }))
                  }
                  placeholder="例如：我的合规工具"
                  maxLength={40}
                  className={FIELD}
                  required
                />
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="plugin-category" className="text-xs text-ink-muted">
                    分类
                  </label>
                  <input
                    id="plugin-category"
                    value={pluginForm.category}
                    onChange={(event) =>
                      setPluginForm((value) => ({ ...value, category: event.target.value }))
                    }
                    placeholder="例如：合规审查"
                    maxLength={24}
                    className={FIELD}
                  />
                </div>
                <div>
                  <label htmlFor="plugin-href" className="text-xs text-ink-muted">
                    入口链接 *
                  </label>
                  <input
                    id="plugin-href"
                    value={pluginForm.href}
                    onChange={(event) =>
                      setPluginForm((value) => ({ ...value, href: event.target.value }))
                    }
                    placeholder="https://... 或 /workbench"
                    maxLength={500}
                    className={FIELD}
                    required
                  />
                </div>
              </div>
              <div>
                <label htmlFor="plugin-description" className="text-xs text-ink-muted">
                  描述
                </label>
                <textarea
                  id="plugin-description"
                  rows={2}
                  value={pluginForm.description}
                  onChange={(event) =>
                    setPluginForm((value) => ({ ...value, description: event.target.value }))
                  }
                  placeholder="一句话说明这个插件做什么（选填）"
                  maxLength={160}
                  className={FIELD}
                />
              </div>
              {pluginError ? (
                <p role="alert" className="border-l-2 border-danger pl-3 text-xs text-danger">
                  {pluginError}
                </p>
              ) : null}
              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={closePluginDialog}
                  className="h-9 rounded-control border border-line px-3 text-xs text-ink hover:border-ink"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="h-9 rounded-control bg-ink px-4 text-xs text-paper hover:bg-ink/90"
                >
                  添加插件
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}
    </AppShell>
  );
}
