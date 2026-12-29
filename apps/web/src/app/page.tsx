"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";

import AppShell from "@/components/AppShell";
import KnowledgeMarkdown from "@/components/knowledge/KnowledgeMarkdown";
import { TooltipHint } from "@/components/TooltipHint";
import { DEFAULT_DOC_COLORS, docKindByFilename } from "@/lib/docLibrary";
import {
  ApiError,
  assistantArtifactFileUrl,
  compressAssistantSession,
  createReview,
  ensureAssistantProjectFolder,
  getAssistantOptions,
  getAssistantPreferences,
  getAssistantSession,
  getUiPreferences,
  listAssistantSkills,
  optimizePrompt,
  streamAssistantRun,
  updateAssistantArtifactFile,
  updateAssistantPreferences,
  updateAssistantSkill,
  uploadDocument,
  type AssistantArtifact,
  type AssistantMcpConnectorOption,
  type AssistantModelOption,
  type AssistantOptions,
  type AssistantSkill,
  type AssistantStreamEvent,
  type AssistantStreamBlock,
  type AssistantToolResult,
  type AssistantUsage,
  type UiPreferences,
} from "@/lib/api";
import {
  NEW_CHAT_EVENT,
  SELECT_PROJECT_EVENT,
  SESSION_SELECTED_EVENT,
  notifyProjectRegistered,
  requestNewProject,
} from "@/lib/chatLifecycle";
import { requestOpenModelSettings } from "@/lib/settingsLifecycle";
import type { DocumentItem, PromptOptimizeContext } from "@/lib/types";

// Codex 式「对话」开始窗口（CR-334/336）：极简——一句标题 + 一个输入框；描述任务 → 意图识别 → 带到对应流程入口
type Action = { label: string; href: string };
type Reply = { title: string; body: string; actions: Action[] };
type TraceStep = {
  id: string;
  kind: "thinking" | "tool";
  text?: string;
  name?: string;
  title?: string;
  input?: string;
  status?: "running" | "done" | "error";
  summary?: string;
};
type Message = {
  id: number;
  role: "user" | "assistant";
  text: string;
  reply?: Reply;
  trace?: TraceStep[];
  streaming?: boolean;
  error?: string;
  usage?: AssistantUsage | null;
  durationMs?: number;
  createdAt?: string | null;
  estimate?: { tokens: number; seconds: number };
  artifacts?: AssistantArtifact[];
};

function explainToolInput(input?: Record<string, unknown>): string {
  if (!input || Object.keys(input).length === 0) return "";
  const text = JSON.stringify(input);
  return text.length > 180 ? `${text.slice(0, 180)}…` : text;
}

// 优化提示词（CR-354）：只上送当前会话最近 6 条 / 2000 字（与后端默认一致，服务端再截断兜底）
const OPTIMIZE_CONTEXT_TURNS = 6;
const OPTIMIZE_CONTEXT_CHARS = 2000;

// 快捷操作 · 默认 Skill 列表（CR-355）：选中后把起始提示词填入输入框，可继续编辑再发送
const SKILLS = [
  {
    name: "文档审查",
    example: "审查隐私政策",
    prompt:
      "请以合规专员的视角审查一份隐私政策文档，列出高风险条款并逐条说明法律依据和整改建议。",
  },
  {
    name: "法规检索与问答",
    example: "查找法条依据",
    prompt: "请依据《个人信息保护法》及相关条文回答问题，并注明法条依据与适用条件：",
  },
  {
    name: "影响评估（DPIA）",
    example: "梳理评估要点",
    prompt: "请梳理一次个人信息保护影响评估（DPIA）需要评估的要点与风险项：",
  },
  {
    name: "数据出境评估",
    prompt: "请评估以下数据出境场景应走的合规路径（安全评估 / 标准合同备案或认证 / 豁免）：",
  },
  {
    name: "产品合规审查",
    prompt: "请审查以下产品的隐私合规要点（隐私政策、权限索取、第三方共享）：",
  },
];

// CR-391：对话页快捷 Skill 菜单与插件页技能状态共用服务端 /assistant/skills。
// 本机技能（插件页未上传云端）只存在 localStorage，同样可在菜单中启停；读取失败时用静态 SKILLS 兜底。
const LOCAL_SKILL_STORAGE_KEY = "idca.localSkills.v1";

type MenuSkill = {
  id: string;
  name: string;
  prompt: string;
  enabled: boolean;
  local?: boolean;
  fallback?: boolean;
};

function readLocalSkillRows(): AssistantSkill[] {
  try {
    const raw = window.localStorage.getItem(LOCAL_SKILL_STORAGE_KEY);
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
      }));
  } catch {
    return [];
  }
}

// 底栏圆钮统一样式（CR-359）：尺寸回调到 30px；默认无背景，悬停加深；选中 / 展开再加深一档
const TOOL_BTN =
  "group relative flex h-8 w-8 items-center justify-center rounded-full transition-colors duration-150";
const TOOL_BTN_IDLE = "bg-transparent text-ink-muted hover:bg-paper hover:text-ink";
const TOOL_BTN_ACTIVE = "bg-accent-weak text-ink";

// 运行配置（CR-369）：权限档位 / 模型 / MCP 连接器列表都由服务端
// GET /assistant/options 返回，选择结果 PUT /assistant/preferences 持久化。
// 下面只是服务端选项到达前的展示兜底——不参与任何权限决策，也不会写回本机。
const DEFAULT_MODEL_OPTIONS: AssistantModelOption[] = [
  {
    id: "auto",
    name: "自动（服务端默认）",
    provider: "server",
    available: true,
    description: "由服务端决定使用模型规划器还是本地确定性规划器。",
    reason: "",
  },
];

// 用户指定的七家厂商模型目录（CR-371）：只展示模型名、不带 logo。
// 其中未在服务端配置的条目仍列出（available=false，明确标注“未配置”），
// 不会伪装可用；可选性仍以 GET /assistant/options 的真实目录为准。
const VENDOR_MODEL_CATALOG: {
  id: string;
  name: string;
  family: string;
  description: string;
  badge?: string;
}[] = [
  {
    id: "deepseek-flash",
    name: "DeepSeek-V4.1-Flash",
    family: "DeepSeek",
    description: "快速响应，适合日常任务与多步工具调用",
    badge: "1214",
  },
  {
    id: "deepseek-v4-pro",
    name: "DeepSeek-V4-Pro",
    family: "DeepSeek",
    description: "复杂任务与专业工作兼备",
  },
  { id: "glm-5.4", name: "GLM-5.4", family: "GLM", description: "新一代旗舰，复杂推理与长上下文兼顾" },
  { id: "glm-5.3", name: "GLM-5.3", family: "GLM", description: "通用任务与知识问答" },
  { id: "glm-5.3-flash", name: "GLM-5.3-Flash", family: "GLM", description: "快速响应，适合日常任务" },
  { id: "k3.1-pro", name: "K3.1 Pro", family: "K3", description: "复杂任务与专业工作兼备" },
  { id: "k3.2-flash", name: "K3.2 Flash", family: "K3", description: "处理日常任务，轻松够用" },
  { id: "minimax-m4", name: "MiniMax-M4", family: "MiniMax", description: "通用多模态与长上下文" },
  { id: "qwen4-max", name: "Qwen4-Max", family: "Qwen", description: "复杂推理与长上下文旗舰" },
  { id: "minimax-m4-highspeed", name: "MiniMax-M4-Highspeed", family: "MiniMax", description: "高速响应版本" },
  { id: "kimi-k3", name: "Kimi-K3", family: "Kimi", description: "长文本阅读与推理" },
];

function withVendorModelCatalog(server: AssistantModelOption[]): AssistantModelOption[] {
  const serverById = new Map(server.map((item) => [item.id, item]));
  const ordered = VENDOR_MODEL_CATALOG.map((catalogItem) => {
    const serverItem = serverById.get(catalogItem.id);
    if (serverItem) {
      return {
        ...serverItem,
        name: catalogItem.name,
        provider: catalogItem.family,
        description: serverItem.description || catalogItem.description,
        badge: catalogItem.badge,
      };
    }
    return {
      id: catalogItem.id,
      name: catalogItem.name,
      provider: catalogItem.family,
      available: false,
      description: catalogItem.description,
      reason: "未配置 · 可在「配置自定义模型」中接入",
      badge: catalogItem.badge,
    };
  });
  const catalogIds = new Set(VENDOR_MODEL_CATALOG.map((item) => item.id));
  const extras = server.filter(
    (item) =>
      !catalogIds.has(item.id) && item.id !== "auto" && item.id !== "local",
  );
  const autoLocal = server.filter(
    (item) => item.id === "auto" || item.id === "local",
  );
  return [...ordered, ...extras, ...autoLocal];
}

// 底部权限（CR-369）：四档以服务端 /assistant/options 为准；下面是加载前的兜底展示。
type ApprovalOption = {
  id: "view" | "workspace" | "full" | "auto_review";
  label: string;
  desc: string;
  effect?: string;
  icon: "view" | "workspace" | "full" | "auto_review";
  warn?: boolean;
  exp?: boolean;
};
const APPROVAL_OPTIONS: ApprovalOption[] = [
  { id: "view", label: "仅可查看", desc: "只能读取与分析内容，不做任何修改", icon: "view" },
  { id: "workspace", label: "工作区内修改", desc: "预留写入项目工作区的工具（暂未提供）", icon: "workspace" },
  {
    id: "full",
    label: "完全权限",
    desc: "当前无写工具，不会解锁额外能力",
    icon: "full",
    warn: true,
  },
  {
    id: "auto_review",
    label: "自动审查",
    desc: "读工具自动放行；写工具需人工批准",
    icon: "auto_review",
    exp: true,
  },
];

// MCP 连接器：名称/logo 仅作展示；是否已配置、能否开启只由服务端决定（CR-369）。
// logo（CR-363）本地打包在 apps/web/public/mcp-logos/（不依赖外链）。
const MCP_CONNECTOR_PRESENTATION = [
  { id: "pkulaw", name: "北大法宝 · 法律智能检索", logo: "/mcp-logos/pkulaw.png" },
  { id: "qcc", name: "企查查", logo: "/mcp-logos/qcc.png" },
  { id: "huayu", name: "华宇元典法律数据", logo: "/mcp-logos/huayu.png" },
  { id: "ima", name: "ima 知识库", logo: "/mcp-logos/ima.svg" },
  { id: "tencent-docs", name: "腾讯文档", logo: "/mcp-logos/tencent-docs.png" },
  { id: "tencent-meeting", name: "腾讯会议", logo: "/mcp-logos/tencent-meeting.png" },
  { id: "github", name: "GitHub", logo: "/mcp-logos/github.png" },
  { id: "tdx", name: "通达信", logo: "/mcp-logos/tdx.png" },
];
const DEFAULT_MCP_OPTIONS: AssistantMcpConnectorOption[] =
  MCP_CONNECTOR_PRESENTATION.map((item) => ({
    ...item,
    configured: false,
    available: false,
    read_only: false,
    server_id: "",
    reason: "正在读取服务端配置",
  }));

// 级联菜单安全三角（CR-361）：判断点 (px,py) 是否在三角形 (A,B,C) 内
function pointInTriangle(
  px: number,
  py: number,
  ax: number,
  ay: number,
  bx: number,
  by: number,
  cx: number,
  cy: number,
): boolean {
  const s1 = (px - cx) * (ay - cy) - (ax - cx) * (py - cy);
  const s2 = (px - ax) * (by - ay) - (bx - ax) * (py - ay);
  const s3 = (px - bx) * (cy - by) - (cx - bx) * (py - by);
  const hasNeg = s1 < 0 || s2 < 0 || s3 < 0;
  const hasPos = s1 > 0 || s2 > 0 || s3 > 0;
  return !(hasNeg && hasPos);
}

function ApprovalIcon({ name, className }: { name: ApprovalOption["icon"]; className: string }) {
  const props = {
    viewBox: "0 0 16 16",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.3,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    className,
    "aria-hidden": true,
  };
  const shield = <path d="M8 2.2l4.6 2.6v6.4L8 13.8l-4.6-2.6V4.8z" />;
  if (name === "view") {
    return (
      <svg {...props}>
        {shield}
        <path d="M5.9 8.1l1.5 1.5 2.8-3" />
      </svg>
    );
  }
  if (name === "workspace") {
    return (
      <svg {...props}>
        {shield}
        <path d="M5.6 6.8h4.8M5.6 9.2h2.6M10.6 9.2h.4" />
      </svg>
    );
  }
  if (name === "full") {
    return (
      <svg {...props}>
        {shield}
        <path d="M8 5.6v3.2M8 10.9v.2" />
      </svg>
    );
  }
  return (
    <svg {...props}>
      {shield}
      <path d="M6.2 10.4L8 6l1.8 4.4M6.9 9.1h2.2" />
    </svg>
  );
}

const DECORATIVE_EMOJI_RE =
  /(?:[\u{1F000}-\u{1FAFF}\u{1F1E6}-\u{1F1FF}\u{2600}-\u{27BF}\u{2B00}-\u{2BFF}\u{231A}-\u{23FF}\u{FE00}-\u{FE0F}\u{200D}\u{20E3}]+[ \t]?)/gu;

function stripDecorativeEmoji(text: string): string {
  return (text || "")
    .replace(DECORATIVE_EMOJI_RE, "")
    .replace(/[\u200b\u200c\u200e\u200f\u2060\ufeff]/g, "");
}

function formatRunTokens(value: number | undefined): string {
  const tokens = Math.max(0, Number(value || 0));
  if (tokens >= 1_000_000) return `${(tokens / 1_000_000).toFixed(1)}M`;
  if (tokens >= 1000) return `${(tokens / 1000).toFixed(1)}K`;
  return `${Math.round(tokens)}`;
}

function formatRunDuration(ms: number | undefined): string {
  if (!ms || ms <= 0) return "";
  if (ms < 1000) return "<1s";
  const seconds = ms / 1000;
  if (seconds < 60) {
    return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)}s`;
  }
  const minutes = seconds / 60;
  if (minutes < 60) {
    return `${minutes < 10 ? minutes.toFixed(1) : Math.round(minutes)}m`;
  }
  const hours = minutes / 60;
  return `${hours < 10 ? hours.toFixed(1) : Math.round(hours)}h`;
}

function formatRunTime(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString("zh-CN", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function estimateRunMetrics(
  text: string,
  previousMessages: Message[],
): { tokens: number; seconds: number } {
  const historyChars = previousMessages.reduce((sum, message) => {
    const content =
      message.role === "user" ? message.text : message.reply?.body ?? message.text;
    return sum + (content || "").length;
  }, 0);
  const chars = text.length + Math.min(historyChars, 1_000_000) + 900;
  const tokens = Math.max(500, Math.ceil(chars * 0.78));
  const seconds = Math.max(3, Math.min(90, Math.round(2 + tokens / 160)));
  return { tokens, seconds };
}

async function writeClipboard(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    try {
      const area = document.createElement("textarea");
      area.value = text;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      const ok = document.execCommand("copy");
      area.remove();
      return ok;
    } catch {
      return false;
    }
  }
}

// P0-2b：首页「添加文件」真实上传并解析（uploadDocument(file, "auto")），不再把文件名标记拼进输入框。
// 旧版 [文件：...] 标记仅作兜底剔除，避免历史标记混入「转到文档审查」带过去的问题草稿。
const HOMEPAGE_DRAFT_MAX_CHARS = 2000;

function stripFileMarkers(text: string): string {
  return text
    .replace(/[ \t]*\[文件：[^\]\r\n]*\]/g, "")
    .replace(/[ \t]+$/gm, "")
    .trim();
}

// 逐文件附件状态：只有后端返回 status === "parsed" 且确有可抽取正文（char_count > 0）时，
// 才允许作为问答上下文或发起完整审查；空文件/扫描件按失败处理。
type HomeAttachmentStatus = "uploading" | "parsed" | "failed";

type HomeAttachment = {
  id: number;
  /** 保留原始 File 对象，失败重试时重新上传同一份文件。 */
  file: File;
  name: string;
  status: HomeAttachmentStatus;
  document: DocumentItem | null;
  error: string;
  reviewBusy: boolean;
  reviewError: string;
};

function parsedDocumentSummary(document: DocumentItem): string {
  const parts: string[] = [];
  if (document.page_count > 0) parts.push(`${document.page_count} 页`);
  if (document.char_count > 0) {
    parts.push(`${document.char_count.toLocaleString("zh-CN")} 字`);
  }
  return parts.length > 0 ? `解析结果：${parts.join(" · ")}` : "解析完成（未返回页数/字数）";
}

/** 可作为问答上下文 / 完整审查依据的附件：解析成功且后端确实抽取到正文。 */
function isUsableParsedAttachment(item: HomeAttachment): boolean {
  return (
    item.status === "parsed" &&
    item.document !== null &&
    Number.isFinite(item.document.char_count) &&
    item.document.char_count > 0
  );
}

/** 版本指纹：sha256 前 8 位，用于区分同名异文文件。 */
function documentFingerprint(document: DocumentItem): string {
  const sha256 = typeof document.sha256 === "string" ? document.sha256.trim() : "";
  return sha256 ? sha256.slice(0, 8).toLowerCase() : "";
}

// 发送按钮在附件未就绪时的可见禁用原因，按钮通过 aria-describedby 关联。
const ATTACHMENT_SEND_BLOCK_ID = "home-attachment-send-block";
// 后端单次问答最多接收 10 个 document_ids；超过时前端直接禁用发送并提示移除，
// 不做静默截断（否则与状态条“已解析 N 份”的文案不一致）。
const HOME_QA_MAX_DOCUMENTS = 10;

type ProcessAction = {
  id: string;
  label: "思考" | "读取" | "编辑" | "写入" | "调用工具" | "技能";
  text: string;
  running?: boolean;
  error?: boolean;
};

function normalizeActionText(text: string): string {
  return stripDecorativeEmoji(text || "")
    .replace(/\s+/g, " ")
    .trim();
}

function isCommandLikeStep(step: TraceStep): boolean {
  if (step.kind === "tool") {
    const name = (step.name || "").toLowerCase();
    const title = step.title || "";
    if (
      /^(run[_-]?command|run[_-]?shell|run[_-]?terminal|command|shell|bash|exec|terminal|powershell|cmd)$/i.test(
        name,
      )
    ) {
      return true;
    }
    return /运行命令|命令行|终端命令|执行命令|终端操作/.test(title);
  }
  return /^(运行命令|命令行|终端命令|执行命令|终端操作)/.test(
    (step.text || "").trim(),
  );
}

function classifyToolLabel(
  step: TraceStep,
): "读取" | "编辑" | "写入" | "调用工具" {
  const name = (step.name || "").toLowerCase();
  const title = step.title || "";
  if (
    /(^|[_-])(write|save|append|insert|export|output)/.test(name) ||
    /写入|保存|追加|插入|导出|输出/.test(title)
  ) {
    return "写入";
  }
  if (
    /(^|[_-])(edit|update|create|delete|rename|modify|replace|artifact|generate)/.test(
      name,
    ) ||
    /编辑|修改|创建|删除|更新|重命名|替换|生成|产出/.test(title)
  ) {
    return "编辑";
  }
  if (
    /(^|[_-])(read|search|get|list|query|load|inspect|overview|find|fetch|view|delegate|researcher|research|analyst|analysis)/.test(
      name,
    ) ||
    /读取|检索|查看|查询|搜索|概览|浏览|分析|知识库|法规|派遣/.test(title)
  ) {
    return "读取";
  }
  return "调用工具";
}

function extractSkillName(text: string): string {
  const match = /「(.+?)」/.exec(text);
  if (match) return match[1];
  return text
    .replace(/^已根据任务自动选择技能[：: ]?/, "")
    .replace(/[。.]$/, "")
    .trim();
}

function AssistantProcess({
  steps,
  streaming = false,
  answerStarted = false,
}: {
  steps: TraceStep[];
  streaming?: boolean;
  /** 最终回答已开始输出；用于在思考结束时自动折叠过程。 */
  answerStarted?: boolean;
}) {
  const actions: ProcessAction[] = [];
  for (const step of steps) {
    if (isCommandLikeStep(step)) continue;
    if (step.kind === "tool") {
      actions.push({
        id: step.id,
        label: classifyToolLabel(step),
        text: normalizeActionText(step.title || "执行操作"),
        running: step.status === "running",
        error: step.status === "error",
      });
      continue;
    }
    const raw = step.text || "";
    // 旧版本只记录了“正在让模型规划第 N 步…”这样的占位内容，没有具体思考；
    // 这类占位不再展示，避免思考过程为空壳。
    if (/^正在让模型规划第\s*\d+\s*步…?$/.test(raw.trim())) continue;
    if (raw.startsWith("已根据任务自动选择技能")) {
      const skillName = normalizeActionText(extractSkillName(raw));
      actions.push({
        id: step.id,
        label: "技能",
        text: skillName || "已选择技能",
      });
      continue;
    }
    const text = normalizeActionText(raw);
    if (text) {
      actions.push({ id: step.id, label: "思考", text });
    }
  }

  const thinkingActive = streaming && !answerStarted;
  const [collapsed, setCollapsed] = useState(!streaming || answerStarted);
  const previousStreamingRef = useRef(streaming);
  const previousAnswerStartedRef = useRef(answerStarted);
  const listRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    // 思考结束（开始输出结果，或流结束）时自动折叠；用户之后仍可手动展开。
    if (
      (!previousAnswerStartedRef.current && answerStarted) ||
      (previousStreamingRef.current &&
        !streaming &&
        !previousAnswerStartedRef.current &&
        !answerStarted)
    ) {
      setCollapsed(true);
    }
    previousStreamingRef.current = streaming;
    previousAnswerStartedRef.current = answerStarted;
  }, [streaming, answerStarted]);

  useEffect(() => {
    if (streaming && !collapsed && listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight;
    }
  }, [actions.length, streaming, collapsed]);

  const waiting = thinkingActive && actions.length === 0;
  if (actions.length === 0 && !waiting) return null;

  const headerLabel = thinkingActive
    ? collapsed || actions.length === 0
      ? "正在思考中"
      : "思考过程"
    : `思考过程 · ${actions.length} 步`;

  return (
    <div
      data-process-collapsed={collapsed ? "true" : "false"}
      className="mt-2 rounded-control border border-line bg-paper/40 px-3 py-1.5"
    >
      <button
        type="button"
        onClick={() => setCollapsed((value) => !value)}
        aria-expanded={!collapsed}
        className="flex w-full items-center gap-1.5 text-left text-[11px] text-ink-muted transition-colors duration-150 hover:text-ink"
      >
        <svg
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
          className={`h-3 w-3 shrink-0 transition-transform duration-150 ${
            collapsed ? "" : "rotate-90"
          }`}
          aria-hidden="true"
        >
          <path d="M5.5 3.5L10 8l-4.5 4.5" />
        </svg>
        {thinkingActive ? (
          <span
            className="inline-block h-1.5 w-1.5 shrink-0 animate-pulse rounded-full bg-ink"
            aria-hidden="true"
          />
        ) : null}
        <span className="truncate">{headerLabel}</span>
      </button>
      {!collapsed && actions.length > 0 ? (
        <div
          ref={listRef}
          className="mt-1.5 max-h-64 space-y-1 overflow-y-auto border-t border-line/70 pt-1.5"
        >
          {actions.map((action, index) => {
            const isLast = index === actions.length - 1;
            const dotClass = action.error
              ? "bg-danger"
              : action.running ||
                  (isLast && thinkingActive && action.label === "思考")
                ? "animate-pulse bg-ink"
                : "bg-[#a8a29e]";
            return (
              <div
                key={action.id}
                className="flex h-5 min-w-0 items-center gap-2 text-xs"
              >
                <span
                  className={`h-1.5 w-1.5 shrink-0 rounded-full ${dotClass}`}
                  aria-hidden="true"
                />
                <span className="shrink-0 text-[11px] text-ink-muted">
                  {action.label}
                </span>
                <span className="min-w-0 flex-1 truncate text-ink-muted">
                  {action.text}
                </span>
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

const HIDDEN_REPLY_TITLES = new Set([
  "海晏答复",
  "合规助手答复",
  "海晏",
  "IDCA 合规助手",
]);

function visibleReplyTitle(title?: string | null): string {
  const clean = (title || "").trim();
  if (!clean || HIDDEN_REPLY_TITLES.has(clean)) return "";
  return clean;
}

function artifactAccentColor(artifact: AssistantArtifact): string {
  const kind = docKindByFilename(artifact.path || artifact.name || "");
  if (kind === "word") return DEFAULT_DOC_COLORS.word;
  if (kind === "pdf") return DEFAULT_DOC_COLORS.pdf;
  if (kind === "sheet") return DEFAULT_DOC_COLORS.sheet;
  if (kind === "md") return DEFAULT_DOC_COLORS.md;
  return "#8f8f8f";
}

type ArtifactPreviewKind =
  | "markdown"
  | "html"
  | "pdf"
  | "image"
  | "office"
  | "text"
  | "other";

function artifactExtension(artifact: AssistantArtifact): string {
  const source = (artifact.name || artifact.path || "").trim();
  const file = source.split(/[\\/]/).pop() || "";
  const match = /\.([a-z0-9]+)$/i.exec(file);
  return match ? match[1].toLowerCase() : "";
}

function artifactPreviewKind(artifact: AssistantArtifact): ArtifactPreviewKind {
  const ext = artifactExtension(artifact);
  if (["md", "markdown", "mdx"].includes(ext)) return "markdown";
  if (["html", "htm"].includes(ext)) return "html";
  if (ext === "pdf") return "pdf";
  if (["png", "jpg", "jpeg", "webp", "gif", "svg", "bmp"].includes(ext)) return "image";
  if (["doc", "docx", "xls", "xlsx", "ppt", "pptx", "rtf", "odt", "ods", "odp"].includes(ext)) {
    return "office";
  }
  if (["txt", "csv", "json", "log", "xml", "yaml", "yml"].includes(ext)) return "text";
  return "other";
}

function MarkdownArtifactView({ artifact }: { artifact: AssistantArtifact }) {
  const [content, setContent] = useState(artifact.content || "");
  const [error, setError] = useState("");

  useEffect(() => {
    if (artifact.content) {
      setContent(artifact.content);
      setError("");
      return;
    }
    if (!artifact.path) {
      setContent("");
      return;
    }
    let cancelled = false;
    fetch(assistantArtifactFileUrl(artifact.path), { credentials: "include" })
      .then(async (response) => {
        if (!response.ok) throw new Error("load failed");
        return response.text();
      })
      .then((text) => {
        if (!cancelled) {
          setContent(text);
          setError("");
        }
      })
      .catch(() => {
        if (!cancelled) setError("无法读取该 Markdown 文件。");
      });
    return () => {
      cancelled = true;
    };
  }, [artifact.content, artifact.path]);

  if (error) {
    return (
      <p role="alert" className="text-xs leading-6 text-danger">
        {error}
      </p>
    );
  }
  if (!content.trim()) {
    return <p className="text-xs text-ink-muted">正在读取 Markdown 文件…</p>;
  }
  return (
    <div className="assistant-markdown min-w-0 break-words px-4 pb-5 pt-12 text-ink">
      <KnowledgeMarkdown
        content={stripDecorativeEmoji(content)}
        headingBase={2}
        idPrefix="artifact-preview"
      />
    </div>
  );
}

function LocalReaderArtifact({
  artifact,
  onOpenDefault,
}: {
  artifact: AssistantArtifact;
  onOpenDefault?: (artifact: AssistantArtifact) => void | Promise<void>;
}) {
  const ext = artifactExtension(artifact).toUpperCase();
  const label = ext ? `${ext} 文档` : "本地文件";
  return (
    <div className="flex min-h-[280px] flex-col items-center justify-center px-4 pb-8 pt-14 text-center">
      <div className="flex h-12 w-12 items-center justify-center rounded-card border border-line bg-surface text-ink-muted">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5" aria-hidden="true">
          <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
          <path d="M14 3v5h5M9 13h6M9 17h4" />
        </svg>
      </div>
      <div className="mt-3 text-sm text-ink">{label}</div>
      <p className="mt-1 max-w-[260px] text-xs leading-6 text-ink-muted">
        此类文件由本机默认阅读器打开，不在页面内嵌预览。
      </p>
      {artifact.path && onOpenDefault ? (
        <button
          type="button"
          onClick={() => void onOpenDefault(artifact)}
          className="mt-4 inline-flex h-9 items-center gap-1.5 rounded-control bg-ink px-3.5 text-xs text-paper transition-colors duration-150 hover:bg-accent"
        >
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
            <path d="M6 3H3v10h10v-3M9 3h4v4M13 3L7 9" />
          </svg>
          用本机阅读器打开
        </button>
      ) : (
        <p className="mt-3 text-xs text-ink-muted">未找到本地文件路径。</p>
      )}
      {artifact.path ? (
        <div className="mt-2 max-w-full truncate text-xs text-ink-muted" title={artifact.path}>
          {artifact.path}
        </div>
      ) : null}
    </div>
  );
}

function ArtifactPreviewBody({
  artifact,
  onOpenDefault,
}: {
  artifact: AssistantArtifact;
  onOpenDefault?: (artifact: AssistantArtifact) => void | Promise<void>;
}) {
  const kind = artifactPreviewKind(artifact);
  const fileUrl = artifact.path ? assistantArtifactFileUrl(artifact.path) : "";

  if (kind === "markdown") {
    return <MarkdownArtifactView artifact={artifact} />;
  }
  if (kind === "html") {
    if (artifact.content) {
      return (
        <iframe
          title={artifact.title || artifact.name || "HTML 预览"}
          srcDoc={artifact.content}
          sandbox="allow-scripts allow-forms allow-modals allow-popups allow-downloads"
          className="h-full min-h-[420px] w-full border-0 bg-white"
        />
      );
    }
    if (fileUrl) {
      return (
        <iframe
          title={artifact.title || artifact.name || "HTML 预览"}
          src={fileUrl}
          sandbox="allow-scripts allow-forms allow-modals allow-popups allow-downloads"
          className="h-full min-h-[420px] w-full border-0 bg-white"
        />
      );
    }
    return <p className="text-xs text-ink-muted">该 HTML 产出没有可预览的内容。</p>;
  }
  if (kind === "pdf") {
    if (fileUrl) {
      return (
        <iframe
          title={artifact.title || artifact.name || "PDF 预览"}
          src={fileUrl}
          className="h-full min-h-[480px] w-full border-0 bg-white"
        />
      );
    }
    return <p className="text-xs text-ink-muted">该 PDF 产出没有本地文件路径。</p>;
  }
  if (kind === "image") {
    if (fileUrl) {
      return (
        <div className="flex min-h-[240px] items-center justify-center p-2 pt-12">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={fileUrl}
            alt={artifact.title || artifact.name || "图片预览"}
            className="max-h-[65vh] max-w-full object-contain"
          />
        </div>
      );
    }
    return <p className="text-xs text-ink-muted">该图片产出没有本地文件路径。</p>;
  }
  if (kind === "office") {
    return <LocalReaderArtifact artifact={artifact} onOpenDefault={onOpenDefault} />;
  }
  if (artifact.content) {
    return (
      <pre className="chat-message-text whitespace-pre-wrap break-words px-4 pb-4 pt-12 font-sans leading-relaxed text-ink">
        {stripDecorativeEmoji(artifact.content)}
      </pre>
    );
  }
  if (kind === "text" || kind === "other") {
    return <LocalReaderArtifact artifact={artifact} onOpenDefault={onOpenDefault} />;
  }
  return (
    <p className="text-sm text-ink-muted">
      该产出暂时不支持内嵌预览，请使用「用本机阅读器打开」。
    </p>
  );
}

function UserMessageBubble({ message }: { message: Message }) {
  // 不提供额外复制按钮：直接拖选发送内容（可选择任意部分）后 Ctrl+C 复制。
  return (
    <div
      data-message-id={message.id}
      data-message-role="user"
      className="flex justify-end"
    >
      <div className="chat-message-text max-w-[560px] cursor-text select-text whitespace-pre-wrap break-words rounded-card bg-accent-weak px-4 py-2 text-sm text-ink">
        {message.text}
      </div>
    </div>
  );
}

function AssistantMessageFooter({
  message,
  onPreviewArtifact,
}: {
  message: Message;
  onPreviewArtifact: (artifact: AssistantArtifact) => void;
}) {
  const [copied, setCopied] = useState(false);
  const [notice, setNotice] = useState("");
  const content = message.reply?.body ?? message.text ?? "";
  const plainContent = stripDecorativeEmoji(content);
  const totalTokens = Number(
    message.usage?.total_tokens ??
      Number(message.usage?.prompt_tokens ?? 0) +
        Number(message.usage?.completion_tokens ?? 0),
  );
  const duration = formatRunDuration(message.durationMs);
  const time = formatRunTime(message.createdAt);
  const artifacts = message.artifacts ?? [];
  const flashNotice = (text: string) => {
    setNotice(text);
    window.setTimeout(() => setNotice(""), 1800);
  };

  async function handleCopy() {
    const ok = await writeClipboard(plainContent);
    if (!ok) {
      flashNotice("复制失败");
      return;
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  }

  async function handleShare() {
    const url = window.location.href;
    try {
      if (typeof navigator.share === "function") {
        await navigator.share({
          title: message.reply?.title || "海晏",
          text: plainContent.slice(0, 400),
          url,
        });
        flashNotice("已分享");
        return;
      }
      const ok = await writeClipboard(url);
      flashNotice(ok ? "链接已复制" : "分享失败");
    } catch (error) {
      if ((error as { name?: string })?.name !== "AbortError") {
        flashNotice("分享失败");
      }
    }
  }

  async function openWithDefault(artifact: AssistantArtifact) {
    if (!artifact.path) {
      flashNotice("该产出没有本地文件路径");
      return;
    }
    const bridge = window.idcaDesktop;
    if (!bridge?.openPath) {
      flashNotice("当前环境不支持用本机阅读器打开");
      return;
    }
    try {
      const result = await bridge.openPath(artifact.path);
      flashNotice(result || "已用本机阅读器打开");
    } catch {
      flashNotice("打开文件失败");
    }
  }

  return (
    <>
      {artifacts.length > 0 ? (
        <div className="mt-3">
          <div className="text-[11px] text-ink-muted">本次产出</div>
          <div className="mt-1.5 flex flex-wrap gap-1.5">
            {artifacts.map((artifact, index) => {
              const accent = artifactAccentColor(artifact);
              return (
                <div
                  key={artifact.path || artifact.name || index}
                  className="flex max-w-full items-center overflow-hidden rounded-control border border-line bg-white"
                  style={{ borderColor: `${accent}55` }}
                >
                  <button
                    type="button"
                    onClick={() => onPreviewArtifact(artifact)}
                    title="在右侧预览"
                    className="flex min-w-0 items-center gap-1.5 px-2 py-1.5 text-xs text-ink transition-colors duration-150 hover:bg-[#f7f6f4]"
                  >
                    <span
                      className="flex h-4 w-4 shrink-0 items-center justify-center rounded-[4px]"
                      style={{ backgroundColor: accent }}
                      aria-hidden="true"
                    >
                      <svg viewBox="0 0 16 16" fill="none" stroke="#ffffff" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" className="h-2.5 w-2.5" aria-hidden="true">
                        <path d="M4 2.5h5l3 3v8H4z" />
                        <path d="M9 2.5v3h3" />
                      </svg>
                    </span>
                    <span className="max-w-[200px] truncate">
                      {artifact.title || artifact.name}
                    </span>
                  </button>
                  {artifact.path ? (
                    <button
                      type="button"
                      onClick={() => void openWithDefault(artifact)}
                      title="用本机阅读器打开"
                      aria-label="用本机阅读器打开"
                      className="flex h-7 w-7 shrink-0 items-center justify-center text-ink-muted transition-colors duration-150 hover:bg-[#f7f6f4] hover:text-ink"
                    >
                      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3" aria-hidden="true">
                        <path d="M6 3h7v7M13 3L5 11" />
                      </svg>
                    </button>
                  ) : null}
                </div>
              );
            })}
          </div>
        </div>
      ) : null}
      <div className="mb-2 mt-4 flex flex-wrap items-center gap-x-3 gap-y-2 text-ink-muted">
        <button
          type="button"
          onClick={() => void handleCopy()}
          aria-label={copied ? "已复制" : "复制回答"}
          title={copied ? "已复制" : "复制回答"}
          className="flex h-6 w-6 items-center justify-center rounded-md transition-colors duration-150 hover:bg-[#f1f0ed] hover:text-ink"
        >
          {copied ? (
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
              <path d="M3.2 8.4l3.1 3.1 6.5-7" />
            </svg>
          ) : (
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
              <rect x="5.5" y="5.5" width="7" height="8" rx="1.2" />
              <path d="M3.5 10.5v-5A1.5 1.5 0 0 1 5 4h4.5" />
            </svg>
          )}
        </button>
        <button
          type="button"
          onClick={() => void handleShare()}
          aria-label="分享"
          title="分享"
          className="flex h-6 w-6 items-center justify-center rounded-md transition-colors duration-150 hover:bg-[#f1f0ed] hover:text-ink"
        >
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
            <circle cx="12" cy="3.5" r="1.5" />
            <circle cx="4" cy="8" r="1.5" />
            <circle cx="12" cy="12.5" r="1.5" />
            <path d="M5.2 7.2l5.5-2.8M5.2 8.8l5.5 2.8" />
          </svg>
        </button>
        {totalTokens > 0 ? (
          <span
            title={`输入 ${formatRunTokens(Number(message.usage?.prompt_tokens ?? 0))} token · 输出 ${formatRunTokens(Number(message.usage?.completion_tokens ?? 0))} token`}
            className="inline-flex items-center gap-1 whitespace-nowrap text-[11px] leading-none text-ink-muted"
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
              <ellipse cx="8" cy="4" rx="4.5" ry="2" />
              <path d="M3.5 4v4c0 1.1 2 2 4.5 2s4.5-.9 4.5-2V4M3.5 8v4c0 1.1 2 2 4.5 2s4.5-.9 4.5-2V8" />
            </svg>
            用量 {formatRunTokens(totalTokens)} token
          </span>
        ) : null}
        {duration ? (
          <span className="text-[11px] text-ink-muted">思考 {duration}</span>
        ) : null}
        {time ? <span className="text-[11px] text-ink-muted">{time}</span> : null}
        {notice ? (
          <span role="status" className="text-[11px] text-ink-muted">
            {notice}
          </span>
        ) : null}
      </div>
    </>
  );
}

export default function ChatPage() {
  const router = useRouter();
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const seq = useRef(1);
  const started = messages.length > 0;
  const streaming = messages.some(
    (message) => message.role === "assistant" && message.streaming,
  );
  const abortRef = useRef<AbortController | null>(null);

  // 对话历史由服务端会话提供（CR-369）：文档库点击「历史对话」经 ?session=<id> 恢复
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const project = params.get("project");
    if (project) setProjectName(project.slice(0, 120));
    let cancelled = false;

    const restoreSession = async (sid: string) => {
      try {
        const detail = await getAssistantSession(sid);
        if (cancelled) return;
        const restored = detail.messages as unknown as Message[];
        seq.current = Math.max(1, ...restored.map((message) => message.id || 0)) + 1;
        liveRunIdRef.current = null;
        anchoredRunIdRef.current = null;
        setSessionId(detail.id);
        setMessages(restored);
        setProjectName(detail.project || "");
        setArtifactPreview(null);
        setArtifactPanelCollapsed(false);
        setArtifactGlobalPreview(false);
        setModelOpen(false);
        setApprovalOpen(false);
        setProjectMenuOpen(false);
        setOptimizeToggle(null);
        setOptimizeError("");
      } catch {
        // 会话不存在 / 已删除 / 无权访问：保持当前状态
      }
    };

    const sid = params.get("session");
    if (sid) void restoreSession(sid);
    const onSessionSelected = (event: Event) => {
      const id = (event as CustomEvent<string>).detail;
      if (typeof id !== "string" || !id.trim()) return;
      abortRef.current?.abort();
      void restoreSession(id.trim());
    };
    window.addEventListener(SESSION_SELECTED_EVENT, onSessionSelected);
    return () => {
      cancelled = true;
      window.removeEventListener(SESSION_SELECTED_EVENT, onSessionSelected);
    };
  }, []);
  useEffect(() => () => abortRef.current?.abort(), []);
  // Codex 式「选择项目文件夹」：只记录所选文件夹名作为项目上下文，不上传文件
  const [projectName, setProjectName] = useState("");
  const [projectMenuOpen, setProjectMenuOpen] = useState(false);
  const [projectError, setProjectError] = useState("");
  const [artifactPreview, setArtifactPreview] = useState<AssistantArtifact | null>(
    null,
  );
  const [artifactPanelCollapsed, setArtifactPanelCollapsed] = useState(false);
  const [artifactGlobalPreview, setArtifactGlobalPreview] = useState(false);
  const [artifactReloadNonce, setArtifactReloadNonce] = useState(0);
  const [artifactEditing, setArtifactEditing] = useState(false);
  const [artifactEditText, setArtifactEditText] = useState("");
  const [artifactEditBusy, setArtifactEditBusy] = useState(false);
  const [artifactEditError, setArtifactEditError] = useState("");
  const dirInputRef = useRef<HTMLInputElement | null>(null);

  function openArtifactPreview(artifact: AssistantArtifact) {
    setArtifactPreview(artifact);
    setArtifactPanelCollapsed(false);
    setArtifactGlobalPreview(false);
    setArtifactReloadNonce(0);
    setArtifactEditing(false);
    setArtifactEditText("");
    setArtifactEditError("");
    setArtifactEditBusy(false);
  }

  function closeArtifactPreview() {
    setArtifactPreview(null);
    setArtifactPanelCollapsed(false);
    setArtifactGlobalPreview(false);
    setArtifactEditing(false);
    setArtifactEditText("");
    setArtifactEditError("");
    setArtifactEditBusy(false);
  }
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  // P0-2b：首页附件独立于输入框，逐文件真实上传并解析；文件对象保留用于失败重试。
  const [pickedFiles, setPickedFiles] = useState<HomeAttachment[]>([]);
  const pickedFileSeq = useRef(1);
  // 同步 ref 兜底防重复触发（state 更新前的连续点击也能拦住）。
  const uploadInFlightRef = useRef<Set<number>>(new Set());
  const reviewInFlightRef = useRef<Set<number>>(new Set());

  function patchPickedFile(id: number, patch: Partial<HomeAttachment>) {
    setPickedFiles((previous) =>
      previous.map((item) => (item.id === id ? { ...item, ...patch } : item)),
    );
  }

  /**
   * 上传并解析一个文件；只有 status === "parsed" 且 char_count > 0 才算成功。
   * 空文件/扫描件即使后端状态为 parsed，也没有可摘录正文，按失败处理并允许重试/移除。
   */
  async function uploadPickedFile(id: number, file: File) {
    if (uploadInFlightRef.current.has(id)) return;
    uploadInFlightRef.current.add(id);
    patchPickedFile(id, {
      status: "uploading",
      document: null,
      error: "",
      reviewBusy: false,
      reviewError: "",
    });
    try {
      const document = await uploadDocument(file, "auto");
      if (document.status === "parsed" && document.char_count > 0) {
        patchPickedFile(id, { status: "parsed", document, error: "" });
      } else if (document.status === "parsed") {
        patchPickedFile(id, {
          status: "failed",
          document: null,
          error: "未解析到可用文本（可能为空文件或扫描件），请重试或移除",
        });
      } else if (document.status === "failed") {
        patchPickedFile(id, {
          status: "failed",
          document: null,
          error: document.error?.trim() || "文档解析失败，请检查文件格式后重试",
        });
      } else {
        // 后端也可能返回 uploaded 等未就绪状态：不能当作已解析，允许重试或移除。
        patchPickedFile(id, {
          status: "failed",
          document: null,
          error: `文档尚未解析完成（状态：${document.status || "未知"}），请重试`,
        });
      }
    } catch (error) {
      patchPickedFile(id, {
        status: "failed",
        document: null,
        error:
          error instanceof ApiError
            ? error.message
            : "上传或解析失败，请检查网络或文件格式后重试",
      });
    } finally {
      uploadInFlightRef.current.delete(id);
    }
  }

  function onFilesPicked(event: React.ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    event.target.value = "";
    if (files.length === 0) return;
    const nextFiles: HomeAttachment[] = files.map((file) => ({
      id: pickedFileSeq.current++,
      file,
      name: file.name,
      status: "uploading",
      document: null,
      error: "",
      reviewBusy: false,
      reviewError: "",
    }));
    // 不改写输入框：用户已输入的问题原样保留。每个文件独立入列、各自上传，互不拖累。
    setPickedFiles((previous) => [...previous, ...nextFiles]);
    for (const item of nextFiles) void uploadPickedFile(item.id, item.file);
  }

  /** 失败/空文件用保留的原始 File 对象重新上传解析；正在上传中不会重复触发。 */
  function retryPickedFile(item: HomeAttachment) {
    if (item.status === "uploading" || isUsableParsedAttachment(item)) return;
    void uploadPickedFile(item.id, item.file);
  }

  /** 移除只清理该附件；仍在途的上传结果因按 id 匹配不会再写回界面。 */
  function removePickedFile(id: number) {
    setPickedFiles((previous) => previous.filter((item) => item.id !== id));
  }

  /** 对指定已解析文件发起完整审查；busy 状态 + 同步 ref 双重防重复提交。 */
  async function launchFullReview(item: HomeAttachment) {
    if (!isUsableParsedAttachment(item) || !item.document) return;
    if (reviewInFlightRef.current.has(item.id)) return;
    reviewInFlightRef.current.add(item.id);
    patchPickedFile(item.id, { reviewBusy: true, reviewError: "" });
    try {
      const review = await createReview(item.document.id);
      // 成功后保持 busy 直到路由切换，避免同一文件被重复发起审查。
      router.push(`/reviews/${review.id}`);
    } catch (error) {
      reviewInFlightRef.current.delete(item.id);
      patchPickedFile(item.id, {
        reviewBusy: false,
        reviewError:
          error instanceof ApiError ? error.message : "发起审查失败，请稍后重试",
      });
    }
  }

  // 优化提示词（CR-354）：点击就地改写；再次点击还原优化前原稿（往返切换，不重复调用模型）
  const [optimizeToggle, setOptimizeToggle] = useState<{
    original: string;
    optimized: string;
  } | null>(null);
  const [optimizeStatus, setOptimizeStatus] = useState<"idle" | "loading">("idle");
  const [optimizeError, setOptimizeError] = useState("");
  // 快捷操作（CR-359）：加号旁的快捷入口；默认 Skill / MCP / 压缩上下文，Skill 与 MCP 悬停右侧展开
  const [quickOpen, setQuickOpen] = useState(false);
  const [flyout, setFlyout] = useState<"skill" | "mcp" | null>(null);
  const [connectorNote, setConnectorNote] = useState("");
  const [connectors, setConnectors] = useState<Record<string, boolean>>({});
  const [contextOpen, setContextOpen] = useState(false);
  const [fullConfirmOpen, setFullConfirmOpen] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const liveRunIdRef = useRef<number | null>(null);
  const anchoredRunIdRef = useRef<number | null>(null);
  const messagesListRef = useRef<HTMLDivElement | null>(null);
  const [activeMessageId, setActiveMessageId] = useState<number | null>(null);
  const [quickJumpTip, setQuickJumpTip] = useState<{
    id: number;
    text: string;
    left: number;
    top: number;
  } | null>(null);
  const [chatScrollUi, setChatScrollUi] = useState({
    scrollable: false,
    top: 0,
    height: 0,
    percent: 0,
  });
  const [chatScrollVisible, setChatScrollVisible] = useState(false);
  const [chatScrollDragging, setChatScrollDragging] = useState(false);
  const chatScrollHideTimerRef = useRef<number | null>(null);
  const chatScrollTrackRef = useRef<HTMLDivElement | null>(null);
  const chatScrollHoverRef = useRef(false);
  const chatScrollDraggingRef = useRef(false);
  const chatScrollDragRef = useRef({
    startY: 0,
    startTop: 0,
    trackHeight: 0,
    thumbHeight: 0,
    scrollRange: 1,
  });
  const previewScrollRef = useRef<HTMLDivElement | null>(null);
  const [previewScrollUi, setPreviewScrollUi] = useState({
    scrollable: false,
    top: 0,
    height: 0,
  });
  const [previewScrollVisible, setPreviewScrollVisible] = useState(false);
  const previewScrollHideTimerRef = useRef<number | null>(null);
  // 级联菜单安全三角（CR-361）：飞层面板引用与延迟关闭状态
  const skillFlyRef = useRef<HTMLDivElement | null>(null);
  const mcpFlyRef = useRef<HTMLDivElement | null>(null);
  const safeLeaveRef = useRef<{ timer: number | null; cleanup: (() => void) | null } | null>(null);
  const compressable = Math.max(0, messages.length - 2);
  const optimizeSeq = useRef(0);
  const inputRef = useRef(input);
  useEffect(() => {
    inputRef.current = input;
    // 手动编辑（文本既非原稿也非优化稿）→ 清空往返缓存，新文本即新原稿
    if (
      optimizeToggle &&
      input !== optimizeToggle.optimized &&
      input !== optimizeToggle.original
    ) {
      setOptimizeToggle(null);
    }
  }, [input, optimizeToggle]);

  // 输入框随字数自动增高；无放大按钮。超过上限后输入框内部滚动。
  const resizeComposer = useCallback(() => {
    const el = textareaRef.current;
    if (!el) return;
    const maxHeight = 168;
    el.style.height = "auto";
    const nextHeight = Math.min(maxHeight, Math.max(64, el.scrollHeight));
    el.style.height = `${nextHeight}px`;
    el.style.overflowY = el.scrollHeight > maxHeight ? "auto" : "hidden";
  }, []);

  useEffect(() => {
    resizeComposer();
  }, [input, resizeComposer]);

  useEffect(() => {
    const el = textareaRef.current;
    const form = el?.closest("form");
    let lastWidth = form?.clientWidth ?? 0;
    const observer =
      typeof ResizeObserver !== "undefined" && form
        ? new ResizeObserver(() => {
            if (!form) return;
            if (Math.abs(form.clientWidth - lastWidth) < 2) return;
            lastWidth = form.clientWidth;
            resizeComposer();
          })
        : null;
    if (observer && form) observer.observe(form);
    window.addEventListener("resize", resizeComposer);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", resizeComposer);
    };
  }, [resizeComposer]);

  // 产出结果后的滚动：思考阶段跟随最新行动；开始输出结果时停在折叠的思考过程 / 回答开头，
  // 不再继续追到底部。
  useEffect(() => {
    const el = messagesListRef.current;
    if (!el || messages.length === 0) return;
    const last = messages[messages.length - 1];
    const liveAssistant =
      last.role === "assistant" && liveRunIdRef.current === last.id;
    if (!liveAssistant) {
      el.scrollTop = el.scrollHeight;
      return;
    }
    const hasRunningTool = (last.trace ?? []).some(
      (step) => step.kind === "tool" && step.status === "running",
    );
    const answerStarted =
      Boolean((last.text ?? "").trim()) && !hasRunningTool;
    if (last.streaming && !answerStarted) {
      el.scrollTop = el.scrollHeight;
      return;
    }
    if (anchoredRunIdRef.current === last.id) return;
    const target = el.querySelector<HTMLElement>(
      `[data-message-id="${last.id}"]`,
    );
    if (!target) return;
    const top =
      target.getBoundingClientRect().top -
      el.getBoundingClientRect().top +
      el.scrollTop -
      12;
    // 内容还不够长时先保持原位；等回答增长到足以把折叠后的思考过程顶到视口上方，
    // 再对齐到该位置，避免过早锚定在中间或追到底部。
    const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight);
    if (top > maxScroll + 2) return;
    anchoredRunIdRef.current = last.id;
    el.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
  }, [messages]);

  // CR-386：右侧对话导航——随消息区滚动更新当前所在提问，并支持点击快速跳转。
  useEffect(() => {
    const el = messagesListRef.current;
    if (!el) {
      setActiveMessageId(null);
      return;
    }
    let frame = 0;
    const compute = () => {
      const nodes = Array.from(el.querySelectorAll<HTMLElement>("[data-message-role='user']"));
      if (nodes.length === 0) {
        setActiveMessageId(null);
        return;
      }
      const anchor = el.getBoundingClientRect().top + Math.min(180, el.clientHeight * 0.35);
      let current = nodes[0];
      for (const node of nodes) {
        if (node.getBoundingClientRect().top <= anchor) current = node;
        else break;
      }
      // 滚到最底部时高亮最后一条提问，避免长回答把高亮留在上方。
      if (el.scrollTop + el.clientHeight >= el.scrollHeight - 12) {
        current = nodes[nodes.length - 1];
      }
      const next = Number(current.dataset.messageId);
      setActiveMessageId(Number.isFinite(next) ? next : null);
    };
    const onScroll = () => {
      if (frame) return;
      frame = window.requestAnimationFrame(() => {
        frame = 0;
        compute();
      });
    };
    compute();
    el.addEventListener("scroll", onScroll, { passive: true });
    const observer =
      typeof ResizeObserver !== "undefined" ? new ResizeObserver(onScroll) : null;
    observer?.observe(el);
    return () => {
      el.removeEventListener("scroll", onScroll);
      observer?.disconnect();
      if (frame) window.cancelAnimationFrame(frame);
    };
  }, [messages.length]);

  function clearChatScrollHideTimer() {
    if (chatScrollHideTimerRef.current !== null) {
      window.clearTimeout(chatScrollHideTimerRef.current);
      chatScrollHideTimerRef.current = null;
    }
  }

  function scheduleChatScrollHide(delay = 700) {
    clearChatScrollHideTimer();
    chatScrollHideTimerRef.current = window.setTimeout(() => {
      chatScrollHideTimerRef.current = null;
      if (!chatScrollHoverRef.current && !chatScrollDraggingRef.current) {
        setChatScrollVisible(false);
      }
    }, delay);
  }

  // 对话页滚动条：默认隐藏，滚动时淡入；鼠标靠近时保持可见，可点击轨道/拖动滑块。
  useEffect(() => {
    const el = messagesListRef.current;
    if (!el) return;
    let frame = 0;
    const compute = () => {
      const scrollable = el.scrollHeight > el.clientHeight + 2;
      const trackHeight = Math.max(1, el.clientHeight - 16);
      const height = scrollable
        ? Math.max(24, Math.min(trackHeight, (el.clientHeight / el.scrollHeight) * trackHeight))
        : 0;
      const maxTop = Math.max(1, trackHeight - height);
      const ratio =
        scrollable && el.scrollHeight > el.clientHeight
          ? el.scrollTop / (el.scrollHeight - el.clientHeight)
          : 0;
      setChatScrollUi({
        scrollable,
        top: Math.round(Math.min(maxTop, Math.max(0, ratio * maxTop))),
        height: Math.round(height),
        percent: Math.round(Math.min(1, Math.max(0, ratio)) * 100),
      });
    };
    const onScroll = () => {
      setChatScrollVisible(true);
      scheduleChatScrollHide(700);
      if (frame) return;
      frame = window.requestAnimationFrame(() => {
        frame = 0;
        compute();
      });
    };
    setChatScrollVisible(false);
    compute();
    const observer =
      typeof ResizeObserver !== "undefined" ? new ResizeObserver(compute) : null;
    observer?.observe(el);
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      observer?.disconnect();
      el.removeEventListener("scroll", onScroll);
      if (frame) window.cancelAnimationFrame(frame);
      if (chatScrollHideTimerRef.current !== null) {
        window.clearTimeout(chatScrollHideTimerRef.current);
        chatScrollHideTimerRef.current = null;
      }
    };
  }, [messages.length]);

  // 预览栏滚动条：同样默认隐藏，滚动时淡入、停止滚动后淡出。
  useEffect(() => {
    const el = previewScrollRef.current;
    if (!el || artifactEditing) {
      setPreviewScrollVisible(false);
      return;
    }
    let frame = 0;
    const compute = () => {
      const scrollable = el.scrollHeight > el.clientHeight + 2;
      const trackHeight = Math.max(1, el.clientHeight - 16);
      const height = scrollable
        ? Math.max(24, Math.min(trackHeight, (el.clientHeight / el.scrollHeight) * trackHeight))
        : 0;
      const maxTop = Math.max(1, trackHeight - height);
      const ratio =
        scrollable && el.scrollHeight > el.clientHeight
          ? el.scrollTop / (el.scrollHeight - el.clientHeight)
          : 0;
      setPreviewScrollUi({
        scrollable,
        top: Math.round(Math.min(maxTop, Math.max(0, ratio * maxTop))),
        height: Math.round(height),
      });
    };
    const onScroll = () => {
      setPreviewScrollVisible(true);
      if (previewScrollHideTimerRef.current !== null) {
        window.clearTimeout(previewScrollHideTimerRef.current);
      }
      previewScrollHideTimerRef.current = window.setTimeout(() => {
        setPreviewScrollVisible(false);
        previewScrollHideTimerRef.current = null;
      }, 700);
      if (frame) return;
      frame = window.requestAnimationFrame(() => {
        frame = 0;
        compute();
      });
    };
    setPreviewScrollVisible(false);
    compute();
    const resizeObserver =
      typeof ResizeObserver !== "undefined" ? new ResizeObserver(compute) : null;
    resizeObserver?.observe(el);
    if (resizeObserver && el.firstElementChild) {
      resizeObserver.observe(el.firstElementChild);
    }
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      resizeObserver?.disconnect();
      el.removeEventListener("scroll", onScroll);
      if (frame) window.cancelAnimationFrame(frame);
      if (previewScrollHideTimerRef.current !== null) {
        window.clearTimeout(previewScrollHideTimerRef.current);
        previewScrollHideTimerRef.current = null;
      }
    };
  }, [artifactPreview?.path, artifactPreview?.name, artifactEditing, artifactReloadNonce, artifactPreview?.content]);

  function handleChatScrollPointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    const el = messagesListRef.current;
    const track = chatScrollTrackRef.current;
    if (!el || !track) return;
    event.preventDefault();
    const rect = track.getBoundingClientRect();
    const trackHeight = rect.height;
    const scrollRange = Math.max(1, el.scrollHeight - el.clientHeight);
    const thumbHeight = Math.max(
      24,
      Math.min(trackHeight, (el.clientHeight / Math.max(1, el.scrollHeight)) * trackHeight),
    );
    const maxTop = Math.max(1, trackHeight - thumbHeight);
    const pointerY = event.clientY - rect.top;
    const currentTop = Math.min(maxTop, Math.max(0, chatScrollUi.top));
    const onThumb = pointerY >= currentTop && pointerY <= currentTop + thumbHeight;
    const grabOffset = onThumb ? pointerY - currentTop : thumbHeight / 2;
    const startTop = Math.min(maxTop, Math.max(0, pointerY - grabOffset));
    chatScrollDragRef.current = {
      startY: event.clientY,
      startTop,
      trackHeight,
      thumbHeight,
      scrollRange,
    };
    chatScrollHoverRef.current = true;
    chatScrollDraggingRef.current = true;
    setChatScrollDragging(true);
    setChatScrollVisible(true);
    clearChatScrollHideTimer();
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      // 指针捕获不可用时仍可拖动（事件仅在轨道内生效）
    }
    el.scrollTop = (startTop / maxTop) * scrollRange;
  }

  function handleChatScrollPointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    if (!chatScrollDraggingRef.current) return;
    const el = messagesListRef.current;
    if (!el) return;
    event.preventDefault();
    const drag = chatScrollDragRef.current;
    const maxTop = Math.max(1, drag.trackHeight - drag.thumbHeight);
    const nextTop = Math.min(
      maxTop,
      Math.max(0, drag.startTop + (event.clientY - drag.startY)),
    );
    el.scrollTop = (nextTop / maxTop) * drag.scrollRange;
  }

  function endChatScrollDrag(event: ReactPointerEvent<HTMLDivElement>) {
    if (!chatScrollDraggingRef.current) return;
    chatScrollDraggingRef.current = false;
    setChatScrollDragging(false);
    try {
      if (event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
    } catch {
      // 忽略释放失败
    }
    if (!chatScrollHoverRef.current) scheduleChatScrollHide(700);
  }

  function jumpToMessage(messageId: number) {
    const el = messagesListRef.current;
    const target = el?.querySelector<HTMLElement>(`[data-message-id="${messageId}"]`);
    if (!el || !target) return;
    const top =
      target.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop - 12;
    el.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
    setActiveMessageId(messageId);
  }

  function showQuickJumpTip(
    messageId: number,
    question: string,
    pointerX: number,
    pointerY: number,
  ) {
    // 提示跟随鼠标位置（偏移 14px），并在靠近窗口边缘时翻到另一侧，避免出界。
    const maxWidth = 280;
    const maxHeight = 180;
    const margin = 10;
    let left = pointerX + 14;
    if (left + maxWidth > window.innerWidth - margin) {
      left = Math.max(margin, pointerX - maxWidth - 14);
    }
    let top = pointerY + 14;
    if (top + maxHeight > window.innerHeight - margin) {
      top = Math.max(margin, pointerY - maxHeight - 14);
    }
    setQuickJumpTip({ id: messageId, text: question, left, top });
  }

  // 受限上下文：只取当前会话的 messages 摘录与所选项目名（不送历史审查记录/其它数据）
  function buildOptimizeContext(): PromptOptimizeContext {
    const turns: { role: "user" | "assistant"; text: string }[] = [];
    for (const message of messages) {
      const text =
        message.role === "user"
          ? message.text
          : message.reply
            ? `${message.reply.title}\n${message.reply.body}`
            : message.text;
      const trimmed = text.trim();
      if (trimmed) turns.push({ role: message.role, text: trimmed });
    }
    const picked: { role: "user" | "assistant"; text: string }[] = [];
    let used = 0;
    for (
      let index = turns.length - 1;
      index >= 0 && picked.length < OPTIMIZE_CONTEXT_TURNS;
      index -= 1
    ) {
      const turn = turns[index];
      const room = OPTIMIZE_CONTEXT_CHARS - used;
      if (room <= 1) break;
      let text = turn.text;
      let truncated = false;
      if (text.length > room) {
        text = `${text.slice(0, room - 1)}…`;
        truncated = true;
      }
      picked.unshift({ role: turn.role, text });
      used += text.length;
      if (truncated) break;
    }
    return { project: projectName, conversation: picked };
  }

  // 快捷操作 · Skill：把起始提示词填入输入框并聚焦（可编辑后发送）
  function applySkill(prompt: string) {
    setOptimizeError("");
    setInput(prompt);
    cancelSafeLeave();
    setQuickOpen(false);
    setFlyout(null);
    setConnectorNote("");
    window.setTimeout(() => textareaRef.current?.focus(), 0);
  }

  // CR-391：快捷菜单里的滑动开关与插件页 / AI 自动匹配共用同一份 enabled 状态。
  async function toggleSkillSwitch(skill: MenuSkill) {
    if (skill.fallback || skillBusyId) return;
    setSkillBusyId(skill.id);
    setPreferenceError("");
    try {
      if (skill.local) {
        const next = localSkillRows.map((item) =>
          item.id === skill.id ? { ...item, enabled: !skill.enabled } : item,
        );
        setLocalSkillRows(next);
        try {
          window.localStorage.setItem(LOCAL_SKILL_STORAGE_KEY, JSON.stringify(next));
        } catch {
          // 本机存储不可用时仍在当前页面 state 生效。
        }
      } else {
        const saved = await updateAssistantSkill(skill.id, { enabled: !skill.enabled });
        setAssistantSkills((prev) =>
          prev.map((item) => (item.id === skill.id ? saved : item)),
        );
      }
    } catch (error) {
      setPreferenceError(
        error instanceof ApiError ? error.message : "更新技能开关失败，请稍后重试",
      );
    } finally {
      setSkillBusyId("");
    }
  }

  // 级联菜单安全三角（CR-361）：从菜单项斜向移向右侧飞层时，指针只要还在
  // 「离开点 → 飞层左侧上下两角」三角形内就不关闭；越出三角或超时才收起
  function cancelSafeLeave() {
    const state = safeLeaveRef.current;
    if (!state) return;
    if (state.timer !== null) window.clearTimeout(state.timer);
    if (state.cleanup) state.cleanup();
    safeLeaveRef.current = null;
  }

  function handleFlyoutLeave(kind: "skill" | "mcp", event: React.MouseEvent) {
    const holder = kind === "skill" ? skillFlyRef.current : mcpFlyRef.current;
    const panel = holder ? (holder.firstElementChild as HTMLElement | null) : null;
    if (!panel) {
      setFlyout(null);
      return;
    }
    const rect = panel.getBoundingClientRect();
    const ox = event.clientX;
    const oy = event.clientY;
    // 从飞层自身移出：直接关闭（移回菜单项会由 mouseenter 重新打开）
    if (ox >= rect.left && ox <= rect.right && oy >= rect.top && oy <= rect.bottom) {
      cancelSafeLeave();
      setFlyout(null);
      return;
    }
    // 窄屏内联飞层没有右侧可去，直接关闭
    if (window.innerWidth < 640) {
      cancelSafeLeave();
      setFlyout(null);
      return;
    }
    cancelSafeLeave();
    const onMove = (moveEvent: MouseEvent) => {
      const inside = pointInTriangle(
        moveEvent.clientX,
        moveEvent.clientY,
        ox,
        oy,
        rect.left,
        rect.top,
        rect.left,
        rect.bottom,
      );
      if (!inside) {
        cancelSafeLeave();
        setFlyout(null);
      }
    };
    document.addEventListener("mousemove", onMove);
    const timer = window.setTimeout(() => {
      cancelSafeLeave();
      setFlyout(null);
    }, 800);
    safeLeaveRef.current = {
      timer,
      cleanup: () => document.removeEventListener("mousemove", onMove),
    };
  }

  useEffect(() => () => cancelSafeLeave(), []);

  async function persistPreferences(partial: {
    permission_mode?: string;
    model_id?: string;
    mcp_connectors?: string[];
  }): Promise<boolean> {
    const enabledConnectors =
      partial.mcp_connectors ??
      activeConnectorOptions
        .filter((item) => item.available && connectors[item.id])
        .map((item) => item.id);
    try {
      const saved = await updateAssistantPreferences({
        permission_mode: partial.permission_mode ?? permissionMode,
        model_id: partial.model_id ?? modelId,
        mcp_connectors: enabledConnectors,
      });
      setPermissionMode(saved.permission_mode);
      setModelId(saved.model_id);
      const next: Record<string, boolean> = {};
      for (const option of activeConnectorOptions) {
        next[option.id] = saved.mcp_connectors.includes(option.id);
      }
      setConnectors(next);
      setPreferenceError("");
      return true;
    } catch (error) {
      setPreferenceError(
        error instanceof ApiError ? error.message : "保存运行配置失败，请稍后重试",
      );
      return false;
    }
  }

  async function toggleConnector(id: string) {
    const option = activeConnectorOptions.find((item) => item.id === id);
    if (!option?.available) return;
    const next = activeConnectorOptions
      .filter((item) => item.available)
      .map((item) => item.id)
      .filter((itemId) => (itemId === id ? !connectors[id] : connectors[itemId]));
    await persistPreferences({ mcp_connectors: next });
  }

  // 选择权限（CR-369）：完全权限需二次确认；选择结果写服务端运行配置。
  async function chooseApproval(option: ApprovalOption) {
    setApprovalOpen(false);
    if (option.id === "full") {
      setFullConfirmOpen(true);
      return;
    }
    await persistPreferences({ permission_mode: option.id });
  }

  async function confirmFullPermission() {
    setFullConfirmOpen(false);
    await persistPreferences({ permission_mode: "full" });
  }

  // 快捷操作 · 压缩上下文（CR-373）：调用服务端把较早轮次折叠为摘要并标记
  // compacted，返回压缩后的会话详情（含「上下文已压缩」摘要消息）。
  async function compressContext() {
    if (streaming || !sessionId) return;
    try {
      const result = await compressAssistantSession(sessionId, 6);
      const restored = result.session.messages as unknown as Message[];
      liveRunIdRef.current = null;
      anchoredRunIdRef.current = null;
      setMessages(restored);
      seq.current = Math.max(1, ...restored.map((message) => message.id || 0)) + 1;
      setOptimizeError(
        result.compressed ? "" : "当前对话轮次不足，无需压缩",
      );
    } catch (error) {
      setOptimizeError(
        error instanceof ApiError ? error.message : "压缩上下文失败，请稍后重试",
      );
    }
    cancelSafeLeave();
    setQuickOpen(false);
    setFlyout(null);
    setConnectorNote("");
  }

  async function handleOptimizeClick() {
    if (optimizeStatus === "loading") return;
    // 状态 B：当前是优化稿 → 再次点击还原优化前原稿（不调模型）
    if (optimizeToggle && input === optimizeToggle.optimized) {
      setInput(optimizeToggle.original);
      return;
    }
    // 状态 A′：原稿未变且已有缓存 → 切回缓存的优化稿（不重复调用）
    if (optimizeToggle && input === optimizeToggle.original) {
      setInput(optimizeToggle.optimized);
      return;
    }
    const current = input.trim();
    if (!current) {
      setInput("请审查一份隐私政策文档，列出高风险条款并逐条说明法律依据和整改建议。");
      return;
    }
    const snapshot = input;
    const seqNo = optimizeSeq.current + 1;
    optimizeSeq.current = seqNo;
    setOptimizeStatus("loading");
    setOptimizeError("");
    try {
      const result = await optimizePrompt(current, buildOptimizeContext());
      if (optimizeSeq.current !== seqNo) return;
      if (inputRef.current !== snapshot) {
        // 等待期间用户已改动输入：丢弃结果，不覆盖用户输入
        setOptimizeStatus("idle");
        return;
      }
      if (result.optimized === snapshot) {
        // 无需改动（如模板兜底遇到已扩写前缀）：文本不变，不进入往返状态
        setOptimizeStatus("idle");
        return;
      }
      setOptimizeToggle({ original: snapshot, optimized: result.optimized });
      setInput(result.optimized);
      setOptimizeStatus("idle");
      // 通知侧栏刷新剩余额度环（CR-357）
      window.dispatchEvent(new CustomEvent("idca:quota-updated"));
    } catch (error) {
      if (optimizeSeq.current !== seqNo) return;
      setOptimizeStatus("idle");
      setOptimizeError(error instanceof ApiError ? error.message : "优化失败，请重试");
    }
  }

  // 全局快捷键：Ctrl+Shift+D 听写（与提示一致）
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setModelOpen(false);
        setApprovalOpen(false);
        setQuickOpen(false);
        cancelSafeLeave();
        setFlyout(null);
        setConnectorNote("");
        setContextOpen(false);
        setFullConfirmOpen(false);
        return;
      }
      if (event.ctrlKey && event.shiftKey && event.key.toLowerCase() === "d") {
        event.preventDefault();
        startVoice();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function registerProjectFolder(name: string, folderPath?: string) {
    try {
      const folder = await ensureAssistantProjectFolder(name, folderPath);
      setProjectName(name);
      setProjectError(
        folderPath
          ? ""
          : "浏览器环境无法读取本地文件夹路径，已使用程序托管目录",
      );
      notifyProjectRegistered({
        name,
        folderPath: folder.path || folderPath,
      });
      return true;
    } catch (error) {
      setProjectError(
        error instanceof ApiError ? error.message : "无法登记项目文件夹",
      );
      setProjectMenuOpen(true);
      return false;
    }
  }

  async function pickFolder() {
    setProjectError("");
    const bridge = window.idcaDesktop;
    if (bridge?.chooseFolder) {
      let folderPath: string | null = null;
      try {
        folderPath = await bridge.chooseFolder();
      } catch {
        setProjectError("打开文件夹选择器失败");
        setProjectMenuOpen(true);
        return;
      }
      if (!folderPath) return;
      const folderName =
        folderPath.split(/[\\/]/).filter(Boolean).pop() || "本地项目";
      await registerProjectFolder(folderName, folderPath);
      return;
    }
    // 浏览器回退：无法取得绝对路径，只能登记名称并放在程序托管目录。
    const picker = (
      window as unknown as {
        showDirectoryPicker?: (options?: { mode?: string }) => Promise<{ name: string }>;
      }
    ).showDirectoryPicker;
    if (picker) {
      try {
        const handle = await picker.call(window, { mode: "read" });
        await registerProjectFolder(handle.name);
      } catch {
        // 用户取消选择
      }
      return;
    }
    const el = dirInputRef.current;
    if (el) {
      el.setAttribute("webkitdirectory", "");
      el.setAttribute("directory", "");
      el.click();
    }
  }

  function onDirPicked(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    const name = file?.webkitRelativePath?.split("/")[0] || "";
    if (name) void registerProjectFolder(name);
    event.target.value = "";
  }

  // 运行配置（CR-369）：全部读写服务端，不再使用 localStorage。
  const [assistantOptions, setAssistantOptions] = useState<AssistantOptions | null>(null);
  const [permissionModes, setPermissionModes] = useState<ApprovalOption[]>(APPROVAL_OPTIONS);
  const [permissionMode, setPermissionMode] = useState("view");
  const [modelOptions, setModelOptions] =
    useState<AssistantModelOption[]>(DEFAULT_MODEL_OPTIONS);
  const [modelId, setModelId] = useState("auto");
  const [preferenceError, setPreferenceError] = useState("");
  const [approvalOpen, setApprovalOpen] = useState(false);
  const [modelOpen, setModelOpen] = useState(false);
  const [modelScroll, setModelScroll] = useState({
    top: 0,
    client: 1,
    height: 1,
  });
  const modelListRef = useRef<HTMLDivElement | null>(null);
  const [uiPrefs, setUiPrefs] = useState<UiPreferences | null>(null);
  const [assistantSkills, setAssistantSkills] = useState<AssistantSkill[]>([]);
  const [localSkillRows, setLocalSkillRows] = useState<AssistantSkill[]>([]);
  const [skillBusyId, setSkillBusyId] = useState("");
  const activeConnectorOptions =
    assistantOptions?.mcp_connectors ?? DEFAULT_MCP_OPTIONS;

  // 侧栏「新对话」/ TopBar 新建对话（Ctrl+N）：在已打开的对话页就地清空，
  // 避免 Next 同路由导航复用组件状态导致旧消息残留在新会话里。
  useEffect(() => {
    const onNewChat = () => {
      abortRef.current?.abort();
      liveRunIdRef.current = null;
      anchoredRunIdRef.current = null;
      setMessages([]);
      setSessionId(null);
      seq.current = 1;
      setInput("");
      setPickedFiles([]);
      setProjectName("");
      setProjectMenuOpen(false);
      setProjectError("");
      setOptimizeToggle(null);
      setOptimizeStatus("idle");
      setOptimizeError("");
      setQuickOpen(false);
      setFlyout(null);
      setConnectorNote("");
      setContextOpen(false);
      setFullConfirmOpen(false);
      setActiveMessageId(null);
      setApprovalOpen(false);
      setModelOpen(false);
      setArtifactPreview(null);
      setArtifactPanelCollapsed(false);
      setArtifactGlobalPreview(false);
      setPreferenceError("");
      if (window.location.search) {
        window.history.replaceState(null, "", "/");
      }
    };
    const onSelectProject = (event: Event) => {
      const detail = (event as CustomEvent<string>).detail;
      if (typeof detail === "string" && detail.trim()) {
        setProjectName(detail.trim().slice(0, 120));
      }
    };
    window.addEventListener(NEW_CHAT_EVENT, onNewChat);
    window.addEventListener(SELECT_PROJECT_EVENT, onSelectProject);
    return () => {
      window.removeEventListener(NEW_CHAT_EVENT, onNewChat);
      window.removeEventListener(SELECT_PROJECT_EVENT, onSelectProject);
    };
  }, []);

  // 模型菜单：滚轮单次最多滚动一个选项高度（29px），避免一次跳过 3-4 项。
  // 触控板的细小 delta 按原值滚动；到达顶部/底部时交还页面滚动。
  useEffect(() => {
    if (!modelOpen) return;
    const list = modelListRef.current;
    if (!list) return;
    const onWheel = (event: WheelEvent) => {
      if (!event.deltaY) return;
      let delta = event.deltaY;
      if (event.deltaMode === 1) delta *= 16;
      else if (event.deltaMode === 2) delta *= list.clientHeight;
      const atTop = list.scrollTop <= 0;
      const atBottom =
        list.scrollTop + list.clientHeight >= list.scrollHeight - 1;
      if ((delta < 0 && atTop) || (delta > 0 && atBottom)) return;
      event.preventDefault();
      const row = list.querySelector<HTMLElement>('[role="option"]');
      const step = row?.getBoundingClientRect().height || 32;
      list.scrollTop += Math.sign(delta) * Math.min(Math.abs(delta), step);
    };
    list.addEventListener("wheel", onWheel, { passive: false });
    return () => list.removeEventListener("wheel", onWheel);
  }, [modelOpen]);

  // 模型菜单自定义滚动条：记录滚动位置/可视高度，渲染更粗更短的滑块。
  useEffect(() => {
    if (!modelOpen) return;
    const list = modelListRef.current;
    if (!list) return;
    const sync = () =>
      setModelScroll({
        top: list.scrollTop,
        client: list.clientHeight,
        height: list.scrollHeight,
      });
    sync();
    list.addEventListener("scroll", sync, { passive: true });
    const observer = new ResizeObserver(sync);
    observer.observe(list);
    return () => {
      list.removeEventListener("scroll", sync);
      observer.disconnect();
    };
  }, [modelOpen, modelOptions.length]);

  useEffect(() => {
    let cancelled = false;
    void getUiPreferences()
      .then((prefs) => {
        if (!cancelled) setUiPrefs(prefs);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  // CR-391：快捷 Skill 菜单读取用户已启用 / 全部云端与内置技能，并合并本机技能。
  useEffect(() => {
    let cancelled = false;
    setLocalSkillRows(readLocalSkillRows());
    void listAssistantSkills()
      .then((rows) => {
        if (!cancelled) setAssistantSkills(rows);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const [options, prefs] = await Promise.all([
          getAssistantOptions(),
          getAssistantPreferences(),
        ]);
        if (cancelled) return;
        setAssistantOptions(options);
        setPermissionModes(
          options.permission_modes.map((item) => ({
            id: item.id,
            label: item.label,
            desc: item.description,
            effect: item.effect,
            icon: item.id,
            warn: item.warning,
            exp: item.experimental,
          })),
        );
        setModelOptions(withVendorModelCatalog(options.models));
        setPermissionMode(prefs.permission_mode);
        // 管理员可能在之后关闭模型：失效的已存选择回落到服务端默认 auto，
        // 否则下一次保存偏好会被服务端 422 拒绝。
        setModelId(
          options.models.some(
            (item) => item.id === prefs.model_id && item.available,
          )
            ? prefs.model_id
            : "auto",
        );
        const next: Record<string, boolean> = {};
        for (const connector of options.mcp_connectors) {
          next[connector.id] = prefs.mcp_connectors.includes(connector.id);
        }
        setConnectors(next);
      } catch (error) {
        if (!cancelled) {
          setPreferenceError(
            error instanceof ApiError ? error.message : "读取服务端运行配置失败",
          );
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  async function chooseModel(id: string) {
    const option = modelOptions.find((item) => item.id === id);
    if (!option?.available) return;
    await persistPreferences({ model_id: id });
  }

  function startVoice() {
    const w = window as unknown as {
      SpeechRecognition?: new () => {
        lang: string;
        onresult: (event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
        start: () => void;
      };
    };
    const SR = w.SpeechRecognition;
    if (!SR) return;
    try {
      const recognizer = new SR();
      recognizer.lang = "zh-CN";
      recognizer.onresult = (event) => {
        const said = event.results?.[0]?.[0]?.transcript || "";
        if (said) setInput((prev) => (prev ? `${prev}${said}` : said));
      };
      recognizer.start();
    } catch {
      // 浏览器不支持或未授权时静默
    }
  }

  async function send(raw: string) {
    const text = raw.trim();
    if (!text || abortRef.current) return;
    // P0-2b：发送门槛与按钮禁用保持一致，Enter / 表单提交也不能绕过。
    // 上传中一律不发送；有附件但没有任何「已解析且非空」的文件时也不发送普通文本问题；
    // 可用已解析文件超过后端单次问答上限（10 份）时也不发送（不静默截断）。
    const usableAttachments = pickedFiles.filter(isUsableParsedAttachment);
    if (
      pickedFiles.some((item) => item.status === "uploading") ||
      (pickedFiles.length > 0 && usableAttachments.length === 0) ||
      usableAttachments.length > HOME_QA_MAX_DOCUMENTS
    ) {
      return;
    }
    // 当次发送的已解析文件快照：仅带 status === "parsed" 且 char_count > 0 的 document.id；
    // 失败/上传中文件绝不上送。发送后附件保留供后续提问，移除/重试只影响之后的问题。
    const documentIds = usableAttachments
      .map((item) => item.document?.id)
      .filter((id): id is string => typeof id === "string" && id.length > 0);
    const userMessage: Message = { id: seq.current++, role: "user", text };
    const assistantId = seq.current++;
    const newSessionId =
      sessionId ?? `s${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    if (!sessionId) {
      setSessionId(newSessionId);
      window.history.replaceState(null, "", `/?session=${encodeURIComponent(newSessionId)}`);
    }
    const placeholder: Message = {
      id: assistantId,
      role: "assistant",
      text: "",
      trace: [],
      streaming: true,
      createdAt: new Date().toISOString(),
      estimate: estimateRunMetrics(text, messages),
    };
    liveRunIdRef.current = assistantId;
    anchoredRunIdRef.current = null;
    setMessages([...messages, userMessage, placeholder]);
    setInput("");
    // P0-2b：附件已独立上传/解析，不属于对话正文；发送只清空输入框，保留附件状态供后续提问，
    // 用户仍可继续对已解析文件发起完整审查。新建对话时统一清空附件。
    setOptimizeError("");

    const controller = new AbortController();
    abortRef.current = controller;
    let accumulated = "";
    let stepSeq = 0;
    const updateAssistant = (updater: (message: Message) => Message) => {
      setMessages((previous) =>
        previous.map((message) => (message.id === assistantId ? updater(message) : message)),
      );
    };

    try {
      // 服务端以持久化会话历史 + 本条 text 组装上下文（CR-369），不再上送整段历史
      await streamAssistantRun(text, {
        sessionId: newSessionId,
        project: projectName,
        documentIds,
        signal: controller.signal,
        onEvent: (event: AssistantStreamEvent) => {
          if (event.type === "system") {
            if (event.session_id && event.session_id !== newSessionId) {
              setSessionId(event.session_id);
              window.history.replaceState(
                null,
                "",
                `/?session=${encodeURIComponent(event.session_id)}`,
              );
            }
            for (const server of event.mcp_servers ?? []) {
              if (server.connected) continue;
              updateAssistant((message) => ({
                ...message,
                trace: [
                  ...(message.trace ?? []),
                  {
                    id: `mcp-${assistantId}-${stepSeq++}`,
                    kind: "thinking",
                    text: `MCP 连接器 ${server.connector || server.id} 未连接：${server.error || "连接失败"}`,
                  },
                ],
              }));
            }
          } else if (event.type === "assistant") {
            for (const rawBlock of event.message?.content ?? []) {
              const block = rawBlock as AssistantStreamBlock;
              if (block.type === "thinking" && block.thinking) {
                updateAssistant((message) => ({
                  ...message,
                  trace: [
                    ...(message.trace ?? []),
                    {
                      id: `think-${assistantId}-${stepSeq++}`,
                      kind: "thinking",
                      text: block.thinking,
                    },
                  ],
                }));
              } else if (block.type === "tool_use" && block.name) {
                const toolId = block.id || `tool-${assistantId}-${stepSeq++}`;
                // 真流式时工具调用前的临时正文属于过程说明：进入工具步骤时清空，
                // 前言已作为上一条 thinking 保留在 trace（CR-371）。
                accumulated = "";
                updateAssistant((message) => ({
                  ...message,
                  text: "",
                  trace: [
                    ...(message.trace ?? []),
                    {
                      id: toolId,
                      kind: "tool",
                      name: block.name,
                      title: block.title || block.name,
                      input: explainToolInput(block.input),
                      status: "running",
                    },
                  ],
                }));
              } else if (block.type === "text" && block.text && !accumulated) {
                // 非流式 planner 可能只给 assistant text 块；流式时已累计 delta，不覆盖。
                accumulated = block.text;
                updateAssistant((message) => ({ ...message, text: accumulated }));
              }
            }
          } else if (event.type === "user") {
            for (const rawBlock of event.message?.content ?? []) {
              if (rawBlock.type !== "tool_result") continue;
              const block = rawBlock as AssistantToolResult;
              const status: TraceStep["status"] = block.is_error ? "error" : "done";
              updateAssistant((message) => ({
                ...message,
                trace: (message.trace ?? []).map((step) =>
                  step.id === block.tool_use_id
                    ? { ...step, status, summary: block.content }
                    : step,
                ),
              }));
            }
          } else if (event.type === "stream_event") {
            const delta = event.event?.delta;
            if (delta?.type === "text_delta" && typeof delta.text === "string") {
              accumulated += delta.text;
              updateAssistant((message) => ({ ...message, text: accumulated }));
            }
          } else if (event.type === "result") {
            if (event.is_error) {
              const errorMessage = event.errors?.[0] || "助手服务暂时不可用，请稍后重试";
              updateAssistant((message) => ({
                ...message,
                streaming: false,
                error: errorMessage,
                usage: event.usage ?? message.usage,
                durationMs: event.duration_ms ?? message.durationMs,
                createdAt: new Date().toISOString(),
                artifacts: event.artifacts ?? message.artifacts,
              }));
            } else if (event.reply) {
              const reply = event.reply;
              updateAssistant((message) => {
                const finalArtifacts =
                  event.artifacts ?? reply.artifacts ?? message.artifacts ?? [];
                const existingIds = new Set(
                  (message.trace ?? []).map((step) => step.id),
                );
                // 交付物动作进入行动时间线：编辑（生成内容）+ 写入（保存文件）。
                const artifactSteps: TraceStep[] = finalArtifacts
                  .flatMap((artifact, index) => {
                    const fileName = artifact.name || artifact.path || "文件";
                    return [
                      {
                        id: `artifact-edit-${assistantId}-${index}`,
                        kind: "tool" as const,
                        name: "compose_artifact",
                        title: `生成交付物：${fileName}`,
                        status: "done" as const,
                      },
                      {
                        id: `artifact-write-${assistantId}-${index}`,
                        kind: "tool" as const,
                        name: "write_artifact",
                        title: `保存交付物：${fileName}`,
                        status: "done" as const,
                      },
                    ];
                  })
                  .filter((step) => !existingIds.has(step.id));
                return {
                  ...message,
                  streaming: false,
                  text: "",
                  reply,
                  error: undefined,
                  usage: event.usage ?? message.usage,
                  durationMs: event.duration_ms ?? message.durationMs,
                  createdAt: new Date().toISOString(),
                  artifacts: finalArtifacts,
                  trace: [...(message.trace ?? []), ...artifactSteps],
                };
              });
            } else {
              updateAssistant((message) => ({
                ...message,
                streaming: false,
                durationMs: event.duration_ms ?? message.durationMs,
                createdAt: new Date().toISOString(),
                artifacts: event.artifacts ?? message.artifacts,
              }));
            }
          }
        },
      });
      updateAssistant((message) =>
        message.streaming
          ? {
              ...message,
              streaming: false,
              error: message.reply ? undefined : "助手没有返回结果，请稍后重试",
            }
          : message,
      );
    } catch (error) {
      if ((error as { name?: string })?.name === "AbortError") {
        updateAssistant((message) => ({
          ...message,
          streaming: false,
          error: "已停止生成",
        }));
        return;
      }
      updateAssistant((message) => ({
        ...message,
        streaming: false,
        error: error instanceof ApiError ? error.message : "无法连接助手服务，请稍后重试",
      }));
    } finally {
      if (abortRef.current === controller) abortRef.current = null;
      window.dispatchEvent(new Event("idca:sessions-updated"));
    }
  }

  async function openArtifactWithDefault(artifact: AssistantArtifact) {
    if (!artifact.path) return;
    const bridge = window.idcaDesktop;
    if (!bridge?.openPath) {
      window.alert("当前环境不支持用本机阅读器打开本地文件");
      return;
    }
    const result = await bridge.openPath(artifact.path);
    if (result) window.alert(result);
  }

  async function startArtifactEditing() {
    if (!artifactPreview?.path) return;
    const kind = artifactPreviewKind(artifactPreview);
    if (!["markdown", "html", "text"].includes(kind)) return;
    setArtifactEditError("");
    try {
      let content = artifactPreview.content;
      if (typeof content !== "string") {
        const response = await fetch(
          assistantArtifactFileUrl(artifactPreview.path),
          { credentials: "include" },
        );
        if (!response.ok) throw new Error("read failed");
        content = await response.text();
      }
      setArtifactEditText(content);
      setArtifactEditing(true);
    } catch {
      setArtifactEditError("读取文档失败，请稍后重试。");
    }
  }

  function cancelArtifactEditing() {
    if (artifactEditBusy) return;
    setArtifactEditing(false);
    setArtifactEditText("");
    setArtifactEditError("");
  }

  async function saveArtifactEditing() {
    if (!artifactPreview?.path || artifactEditBusy) return;
    const path = artifactPreview.path;
    const content = artifactEditText;
    setArtifactEditBusy(true);
    setArtifactEditError("");
    try {
      await updateAssistantArtifactFile(path, content);
      setArtifactPreview((previous) =>
        previous && previous.path === path ? { ...previous, content } : previous,
      );
      setMessages((previous) =>
        previous.map((message) => {
          if (!message.artifacts?.some((item) => item.path === path)) return message;
          return {
            ...message,
            artifacts: message.artifacts.map((item) =>
              item.path === path ? { ...item, content } : item,
            ),
          };
        }),
      );
      setArtifactEditing(false);
    } catch (error) {
      setArtifactEditError(
        error instanceof ApiError ? error.message : "保存文档失败，请稍后重试。",
      );
    } finally {
      setArtifactEditBusy(false);
    }
  }

  // Codex 式输入框（CR-341）：白卡在上（输入区 + 底栏 + / 模型选择 / 麦克风 / ↑），灰条在下（选择项目 / 默认权限）
  function composer() {
    const currentModel =
      modelOptions.find((item) => item.id === modelId) ?? modelOptions[0];
    const namedModelOptions = modelOptions.filter(
      (item) => item.id !== "auto" && item.id !== "local",
    );
    const showFallbackModels =
      modelId === "auto" ||
      modelId === "local" ||
      !namedModelOptions.some((item) => item.available);
    const pickerModelOptions = showFallbackModels ? modelOptions : namedModelOptions;
    const selectedPickerModelId = pickerModelOptions.some(
      (item) => item.id === modelId,
    )
      ? modelId
      : pickerModelOptions.find((item) => item.available)?.id ?? modelId;
    const modelScrollable = modelScroll.height > modelScroll.client + 1;
    const modelTrackHeight = Math.max(1, modelScroll.client - 8);
    const modelThumbHeight = Math.max(
      26,
      Math.min(
        38,
        Math.round(
          (modelScroll.client / Math.max(1, modelScroll.height)) * modelTrackHeight,
        ),
      ),
    );
    const modelThumbTop = modelScrollable
      ? Math.round(
          (modelScroll.top /
            Math.max(1, modelScroll.height - modelScroll.client)) *
            Math.max(0, modelTrackHeight - modelThumbHeight),
        )
      : 0;
    const modelScrollPercent = modelScrollable
      ? Math.round(
          (modelScroll.top /
            Math.max(1, modelScroll.height - modelScroll.client)) *
            100,
        )
      : 0;
    const optimizeActive = Boolean(optimizeToggle && input === optimizeToggle.optimized);
    const optimizeLoading = optimizeStatus === "loading";
    const hasInput = input.trim().length > 0;
    // P0-2b：转到文档审查只携带用户问题草稿，不再携带文件名（文件已真实上传解析，不自动提交）。
    const carriedQuestion = stripFileMarkers(input).slice(0, HOMEPAGE_DRAFT_MAX_CHARS);
    const workbenchParams = new URLSearchParams();
    if (carriedQuestion) workbenchParams.set("draft", carriedQuestion);
    const workbenchQuery = workbenchParams.toString();
    const workbenchHref = `/workbench${workbenchQuery ? `?${workbenchQuery}` : ""}`;
    const pickedUploadingCount = pickedFiles.filter(
      (file) => file.status === "uploading",
    ).length;
    // 仅「已解析且确有可抽取正文」的文件进入问答上下文；空文件/扫描件不算可用。
    const pickedUsableCount = pickedFiles.filter(isUsableParsedAttachment).length;
    // 其余非上传中的文件均按失败/不可用计数（含防御性的 parsed 但无正文状态）。
    const pickedFailedCount =
      pickedFiles.length - pickedUploadingCount - pickedUsableCount;
    const attachmentSummaryState =
      pickedFiles.length === 0
        ? "empty"
        : pickedUploadingCount > 0
          ? "uploading"
          : pickedFailedCount > 0
            ? pickedUsableCount > 0
              ? "partial"
              : "failed"
            : "parsed";
    const pickedOverQaLimit = pickedUsableCount > HOME_QA_MAX_DOCUMENTS;
    // 发送门槛（按钮禁用与 send() 内部校验共用）：上传中一律不可发送；
    // 有附件但没有任何可用已解析文本时不可发送；可用已解析文件超过单次问答上限（10 份）
    // 时也不可发送，并提示移除多余文件（不静默截断，保证与“已解析 N 份”文案一致）。
    const attachmentSendBlockedReasons: string[] = [];
    if (pickedUploadingCount > 0) {
      attachmentSendBlockedReasons.push(
        "附件正在上传解析，完成前暂不可发送问题；上传中的文件不会进入问答。",
      );
    }
    if (pickedOverQaLimit) {
      attachmentSendBlockedReasons.push(
        `单次问答最多使用 ${HOME_QA_MAX_DOCUMENTS} 份已解析文件，请移除多余文件后再发送。`,
      );
    }
    if (
      pickedUploadingCount === 0 &&
      pickedFiles.length > 0 &&
      pickedUsableCount === 0
    ) {
      attachmentSendBlockedReasons.push(
        "附件中没有可用的已解析文本（可能为空文件或扫描件），请重试或移除后再发送。",
      );
    }
    const attachmentSendBlockedReason = attachmentSendBlockedReasons.join("");
    const attachmentSendBlocked = attachmentSendBlockedReason.length > 0;
    const attachmentTitle =
      pickedUploadingCount > 0
        ? pickedUsableCount > 0
          ? `还有 ${pickedUploadingCount} 份文件正在上传解析，完成前暂不可发送问题`
          : "文件正在上传解析，完成前暂不可发送问题"
        : pickedOverQaLimit
          ? `已解析 ${pickedUsableCount} 份文件，超过单次问答上限（${HOME_QA_MAX_DOCUMENTS} 份）`
          : pickedUsableCount > 0 && pickedFailedCount > 0
            ? `已解析 ${pickedUsableCount} 份文件，另有 ${pickedFailedCount} 份失败`
            : pickedUsableCount > 0
              ? `已解析 ${pickedUsableCount} 份文件，可用于本次问答`
              : "附件均未解析出可用文本，暂不能用于问答";
    const attachmentHintParts: string[] = [];
    if (pickedUploadingCount > 0) {
      attachmentHintParts.push(
        "上传中的文件不会进入问答，完成前暂不可发送问题，也暂不能发起完整审查。",
      );
      if (pickedUsableCount > 0) {
        if (pickedOverQaLimit) {
          attachmentHintParts.push(
            `即使上传完成，已解析的 ${pickedUsableCount} 份文件也超过单次问答上限（${HOME_QA_MAX_DOCUMENTS} 份）：单次问答最多使用 ${HOME_QA_MAX_DOCUMENTS} 份已解析文件，请移除多余文件后再发送；移除到 ${HOME_QA_MAX_DOCUMENTS} 份及以内后，发送问题将基于已解析文件做本地原文摘录问答（不调用生成模型），回答会标出文件名、版本、段落序号与原文摘录。`,
          );
        } else {
          attachmentHintParts.push(
            `上传完成后，发送问题将基于已解析的 ${pickedUsableCount} 份文件做本地原文摘录问答（不调用生成模型），回答会标出文件名、版本、段落序号与原文摘录；已解析文件现在也可单独发起完整审查。`,
          );
        }
      } else if (pickedFailedCount === 0) {
        attachmentHintParts.push(
          "上传完成后，发送问题将基于已解析文件做本地原文摘录问答（不调用生成模型），回答会标出文件名、版本、段落序号与原文摘录；这是本地摘录，不是生成式法律结论。",
        );
      }
      if (pickedFailedCount > 0) {
        attachmentHintParts.push(
          `${pickedFailedCount} 份文件解析失败，不会进入问答上下文，可重试或移除。`,
        );
      }
      if (pickedOverQaLimit) {
        attachmentHintParts.push("已解析文件仍可在下方单独点击「发起完整审查」。");
      }
    } else if (pickedOverQaLimit) {
      attachmentHintParts.push(
        `已解析 ${pickedUsableCount} 份文件，超过单次问答上限（${HOME_QA_MAX_DOCUMENTS} 份）：单次问答最多使用 ${HOME_QA_MAX_DOCUMENTS} 份已解析文件，请移除多余文件后再发送。`,
        `移除到 ${HOME_QA_MAX_DOCUMENTS} 份及以内后，发送问题将基于已解析文件做本地原文摘录问答（不调用生成模型），回答会标出文件名、版本、段落序号与原文摘录；这是本地摘录，不是生成式法律结论。`,
      );
      if (pickedFailedCount > 0) {
        attachmentHintParts.push(
          `失败的 ${pickedFailedCount} 份文件不会进入问答上下文，可重试或移除。`,
        );
      }
      attachmentHintParts.push("也可在下方对单个已解析文件点击「发起完整审查」。");
    } else if (pickedUsableCount > 0 && pickedFailedCount > 0) {
      attachmentHintParts.push(
        `发送问题时仅使用已解析的 ${pickedUsableCount} 份文件做本地原文摘录问答（不调用生成模型），回答会标出文件名、版本、段落序号与原文摘录；这是本地摘录，不是生成式法律结论。`,
        `失败的 ${pickedFailedCount} 份文件不会进入问答上下文，可重试或移除；也可在下方对单个已解析文件点击「发起完整审查」。`,
      );
    } else if (pickedUsableCount > 0) {
      attachmentHintParts.push(
        `发送问题将基于已解析的 ${pickedUsableCount} 份文件做本地原文摘录问答（不调用生成模型），回答会标出文件名、版本、段落序号与原文摘录；这是本地摘录，不是生成式法律结论。也可在下方对单个文件点击「发起完整审查」。`,
      );
    } else if (pickedFailedCount > 0) {
      attachmentHintParts.push(
        "失败的文件不会被问答或完整审查使用，请重试或移除后再发送问题。",
      );
    }
    const attachmentHint = attachmentHintParts.join(" ");
    const sendActive = hasInput && !attachmentSendBlocked;
    const sendBlockHint = pickedOverQaLimit
      ? `单次问答最多使用 ${HOME_QA_MAX_DOCUMENTS} 份已解析文件`
      : "附件未就绪，暂不可发送";
    const currentApproval =
      permissionModes.find((option) => option.id === permissionMode) ?? permissionModes[0];
    // 上下文用量（CR-371）：优先用服务端 usage（最近一次模型调用）；本地规划器
    // 或旧会话没有 usage 时退回字符估算（CR-359）。
    const enabledConnectors = activeConnectorOptions.filter(
      (item) => item.available && connectors[item.id] === true,
    ).length;
    const availableConnectorCount = activeConnectorOptions.filter(
      (item) => item.available,
    ).length;
    const messageChars = messages.reduce(
      (sum, message) =>
        sum +
        (message.text?.length || 0) +
        (message.reply ? message.reply.title.length + message.reply.body.length : 0),
      0,
    );
    const estimatedRows = [
      { key: "messages", label: "对话消息", color: "#3b82f6", tokens: Math.round(messageChars * 0.7) },
      { key: "mcp", label: "MCP 工具", color: "#f97316", tokens: enabledConnectors * 380 },
      { key: "tools", label: "工具定义", color: "#10b981", tokens: 9800 },
      { key: "system", label: "系统提示词", color: "#6b7280", tokens: 1900 },
      { key: "skills", label: "技能", color: "#8b5cf6", tokens: 3600 },
    ];
    const contextWindow =
      assistantOptions?.context_window_tokens && assistantOptions.context_window_tokens > 0
        ? assistantOptions.context_window_tokens
        : 1_000_000;
    // 始终使用「对话消息 / MCP 工具 / 工具定义 / 系统提示词 / 技能」的估算构成，
    // 不再切换为“最近一次输入/输出 usage”视图。
    const contextRows = estimatedRows;
    const contextUsed = estimatedRows.reduce((sum, row) => sum + row.tokens, 0);
    const contextPct = Math.min(
      100,
      (contextUsed / Math.max(1, contextWindow)) * 100,
    );
    const contextPctLabel =
      contextPct <= 0
        ? "0"
        : contextPct < 0.1
          ? "<0.1"
          : contextPct < 1
            ? contextPct.toFixed(1)
            : `${Math.round(contextPct)}`;
    const fmtTokens = (value: number) =>
      value >= 1_000_000
        ? `${(value / 1_000_000).toFixed(1)}M`
        : value >= 1000
          ? `${(value / 1000).toFixed(1)}K`
          : `${value}`;
    return (
      <div className="chat-composer w-full">
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void send(input);
          }}
          className="relative z-10 rounded-2xl border border-ink/15 bg-surface shadow-card transition-colors duration-150 focus-within:border-accent"
        >
          <textarea
            ref={textareaRef}
            value={input}
            onChange={(event) => {
              setInput(event.target.value);
              setOptimizeError("");
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) {
                event.preventDefault();
                void send(input);
              }
            }}
            rows={1}
            aria-label="合规问题或审查任务"
            placeholder={started ? "继续提问" : "描述合规问题，或添加文件提问、发起审查"}
            style={{ outline: "none" }}
            className="block min-h-[64px] w-full resize-none overflow-y-hidden bg-transparent px-4 pb-2 pt-4 text-base leading-6 text-ink outline-none placeholder:text-ink-muted"
          />
          {optimizeError ? (
            <p role="alert" className="px-4 pb-1 text-xs leading-5 text-danger">
              {optimizeError}
            </p>
          ) : null}
          {pickedFiles.length > 0 ? (
            <section
              aria-label="首页附件"
              data-attachment-state={attachmentSummaryState}
              data-usable-count={pickedUsableCount}
              data-qa-limit={HOME_QA_MAX_DOCUMENTS}
              data-send-blocked={attachmentSendBlocked ? "true" : "false"}
              className="mx-3 mb-2 rounded-control border border-line bg-paper/50 px-3 py-2 text-xs"
            >
              <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1.5">
                <div className="flex min-w-0 flex-1 items-start gap-2">
                  <span
                    className={`mt-[5px] h-1.5 w-1.5 shrink-0 rounded-full ${
                      pickedUploadingCount > 0
                        ? "animate-pulse bg-warn"
                        : pickedFailedCount > 0
                          ? "bg-danger"
                          : "bg-ok"
                    }`}
                    aria-hidden="true"
                  />
                  <div className="min-w-0">
                    <p role="status" className="font-medium text-ink">
                      {attachmentTitle}
                    </p>
                    <p className="mt-0.5 text-[11px] leading-relaxed text-ink-muted">
                      {attachmentHint}
                    </p>
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <Link
                    href={workbenchHref}
                    prefetch={false}
                    title="带着当前问题进入文档审查页（不会自动提交，也不会重复上传）"
                    className="inline-flex h-7 items-center rounded-control border border-line bg-surface px-2.5 text-xs text-ink transition-colors duration-150 hover:border-ink"
                  >
                    转到文档审查
                  </Link>
                </div>
              </div>
              <ul
                aria-label="首页附件列表"
                className="mt-2 flex max-h-60 flex-col gap-1.5 overflow-y-auto"
              >
                {pickedFiles.map((file) => {
                  // 展示状态与发送门槛一致：parsed 但没有可用正文的防御性状态按失败展示。
                  const displayStatus: HomeAttachmentStatus =
                    file.status === "uploading"
                      ? "uploading"
                      : isUsableParsedAttachment(file)
                        ? "parsed"
                        : "failed";
                  const usable = displayStatus === "parsed" && file.document !== null;
                  const statusLabel =
                    displayStatus === "uploading"
                      ? "上传/解析中"
                      : displayStatus === "parsed"
                        ? "已解析"
                        : "失败";
                  const statusTone =
                    displayStatus === "uploading"
                      ? "bg-warn/10 text-warn"
                      : displayStatus === "parsed"
                        ? "bg-ok/10 text-ok"
                        : "bg-danger/10 text-danger";
                  const canReview = usable;
                  const fingerprint =
                    usable && file.document ? documentFingerprint(file.document) : "";
                  return (
                    <li
                      key={file.id}
                      data-attachment-id={file.id}
                      data-attachment-status={file.status}
                      data-attachment-usable={usable ? "true" : "false"}
                      data-document-id={usable ? file.document?.id : undefined}
                      data-sha256-prefix={fingerprint || undefined}
                      aria-busy={file.status === "uploading"}
                      className="rounded-control border border-line bg-surface px-2.5 py-2"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1.5">
                        <div className="flex min-w-0 flex-1 items-start gap-2">
                          <span
                            className={`mt-[5px] h-1.5 w-1.5 shrink-0 rounded-full ${
                              displayStatus === "uploading"
                                ? "animate-pulse bg-warn"
                                : displayStatus === "parsed"
                                  ? "bg-ok"
                                  : "bg-danger"
                            }`}
                            aria-hidden="true"
                          />
                          <div className="min-w-0">
                            <p className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
                              <span
                                className="max-w-[260px] truncate font-medium text-ink"
                                title={file.name}
                              >
                                {file.name}
                              </span>
                              <span
                                className={`shrink-0 rounded-[4px] px-1.5 py-0.5 text-[10px] ${statusTone}`}
                              >
                                {statusLabel}
                              </span>
                            </p>
                            {displayStatus === "uploading" ? (
                              <p className="mt-0.5 text-[11px] leading-relaxed text-ink-muted">
                                正在上传并解析，完成前暂不能发起完整审查或发送问题…
                              </p>
                            ) : null}
                            {usable && file.document ? (
                              <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] leading-relaxed text-ink-muted">
                                <span>{parsedDocumentSummary(file.document)}</span>
                                {fingerprint ? (
                                  <span
                                    className="rounded-[4px] border border-line px-1.5 py-px text-[10px] leading-4"
                                    title={
                                      file.document.sha256
                                        ? `SHA-256：${file.document.sha256}`
                                        : "未返回 SHA-256"
                                    }
                                  >
                                    版本 {fingerprint}
                                  </span>
                                ) : null}
                              </p>
                            ) : null}
                            {displayStatus === "failed" ? (
                              <p
                                role="alert"
                                className="mt-0.5 break-words text-[11px] leading-relaxed text-danger"
                              >
                                {file.error ||
                                  (file.status === "parsed"
                                    ? "未解析到可用文本（可能为空文件或扫描件），请重试或移除"
                                    : "上传或解析失败，请重试")}
                              </p>
                            ) : null}
                            {file.reviewError ? (
                              <p
                                role="alert"
                                className="mt-0.5 break-words text-[11px] leading-relaxed text-danger"
                              >
                                {file.reviewError}
                              </p>
                            ) : null}
                          </div>
                        </div>
                        <div className="flex shrink-0 flex-wrap items-center justify-end gap-1.5">
                          <button
                            type="button"
                            onClick={() => void launchFullReview(file)}
                            disabled={!canReview || file.reviewBusy}
                            aria-label={
                              file.reviewBusy
                                ? `正在为 ${file.name} 发起完整审查`
                                : `为 ${file.name} 发起完整审查`
                            }
                            title={
                              canReview
                                ? undefined
                                : displayStatus === "uploading"
                                  ? "文件上传解析完成后才能发起完整审查"
                                  : "文件未解析出可用文本，无法发起完整审查"
                            }
                            className={`inline-flex h-7 items-center rounded-control px-2.5 text-[11px] transition-colors duration-150 ${
                              canReview
                                ? "bg-ink text-paper hover:bg-accent disabled:cursor-wait disabled:opacity-60"
                                : "cursor-not-allowed border border-line text-ink-muted opacity-50"
                            }`}
                          >
                            {file.reviewBusy ? "正在发起审查…" : "发起完整审查"}
                          </button>
                          {displayStatus === "failed" ? (
                            <button
                              type="button"
                              onClick={() => retryPickedFile(file)}
                              aria-label={`重试上传解析 ${file.name}`}
                              className="inline-flex h-7 items-center rounded-control border border-line bg-surface px-2.5 text-[11px] text-ink transition-colors duration-150 hover:border-ink"
                            >
                              重试
                            </button>
                          ) : null}
                          <button
                            type="button"
                            onClick={() => removePickedFile(file.id)}
                            disabled={file.reviewBusy}
                            aria-label={`移除附件 ${file.name}`}
                            className="inline-flex h-7 items-center rounded-control px-1.5 text-[11px] text-ink-muted underline underline-offset-4 transition-colors duration-150 hover:text-danger disabled:cursor-not-allowed disabled:opacity-40 disabled:no-underline"
                          >
                            移除
                          </button>
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>
          ) : null}
          {attachmentSendBlocked ? (
            <p
              id={ATTACHMENT_SEND_BLOCK_ID}
              role="status"
              className="px-4 pb-1 text-[11px] leading-5 text-ink-muted"
            >
              {attachmentSendBlockedReason}
            </p>
          ) : null}
          <div className="flex items-center justify-between gap-1 px-2 pb-3 sm:px-3">
            <div className="relative flex items-center gap-1">
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                aria-label="添加文件"
                className={`${TOOL_BTN} ${TOOL_BTN_IDLE}`}
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
                  <path d="M8 3v10M3 8h10" />
                </svg>
                <TooltipHint label="添加文件" />
              </button>
              {/* 快捷操作（CR-359）：菜单展开时不显示悬停提示；Skill / MCP 悬停右侧展开，压缩上下文点击执行 */}
              <button
                type="button"
                onClick={() => {
                  cancelSafeLeave();
                  setQuickOpen((value) => !value);
                  setFlyout(null);
                  setConnectorNote("");
                  setModelOpen(false);
                  setApprovalOpen(false);
                }}
                aria-label="快捷操作"
                aria-haspopup="menu"
                aria-expanded={quickOpen}
                className={`${TOOL_BTN} ${quickOpen ? TOOL_BTN_ACTIVE : TOOL_BTN_IDLE}`}
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
                  <path d="M2 5h3m3 0h6M2 11h6m3 0h3" /><circle cx="6.5" cy="5" r="1.5" /><circle cx="9.5" cy="11" r="1.5" />
                </svg>
                {quickOpen ? null : <TooltipHint label="快捷操作" />}
              </button>
              {quickOpen ? (
                <>
                  <div
                    className="fixed inset-0 z-20"
                    onClick={() => {
                      cancelSafeLeave();
                      setQuickOpen(false);
                      setFlyout(null);
                      setConnectorNote("");
                    }}
                    aria-hidden="true"
                  />
                  <div
                    role="menu"
                    aria-label="快捷操作"
                    className="absolute bottom-full left-0 z-30 mb-1.5 w-56 rounded-card border border-line bg-surface p-1.5 shadow-card"
                  >
                    <div className="px-2 pb-1 pt-0.5 text-xs text-ink-muted">
                      快捷操作
                    </div>
                    <div
                      className="relative"
                      onMouseEnter={() => {
                        cancelSafeLeave();
                        setFlyout("skill");
                      }}
                      onMouseLeave={(event) => handleFlyoutLeave("skill", event)}
                    >
                      <button
                        type="button"
                        role="menuitem"
                        aria-haspopup="menu"
                        aria-expanded={flyout === "skill"}
                        onClick={() => setFlyout("skill")}
                        className="flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left text-xs text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
                      >
                        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true">
                          <path d="M8 2l1.3 3.2L12.5 6.5 9.3 7.8 8 11 6.7 7.8 3.5 6.5 6.7 5.2z" />
                        </svg>
                        <span className="flex-1">Skill · 技能</span>
                        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3 text-ink-muted" aria-hidden="true">
                          <path d="M6 4l4 4-4 4" />
                        </svg>
                      </button>
                      {flyout === "skill" ? (
                        <div
                          ref={skillFlyRef}
                          className="absolute bottom-0 left-full z-40 pl-1.5 max-sm:static max-sm:pl-0 max-sm:pt-1"
                        >
                          <div className="w-56 rounded-card border border-line bg-surface p-1 shadow-card">
                            <div className="max-h-64 overflow-y-auto">
                              {skillMenuItems.map((skill) => (
                                <div
                                  key={skill.id}
                                  className="flex items-center gap-1 rounded-control pr-1 transition-colors duration-150 hover:bg-[#f1f0ed]"
                                >
                                  <button
                                    type="button"
                                    role="menuitem"
                                    onClick={() => applySkill(skill.prompt)}
                                    className="min-w-0 flex-1 rounded-control px-2 py-1.5 text-left text-xs text-ink"
                                  >
                                    <span className="block truncate">{skill.name}</span>
                                  </button>
                                  <button
                                    type="button"
                                    role="switch"
                                    aria-checked={skill.enabled}
                                    aria-label={`${skill.enabled ? "停用" : "启用"}技能 ${skill.name}`}
                                    disabled={skill.fallback || skillBusyId === skill.id}
                                    onClick={() => void toggleSkillSwitch(skill)}
                                    className={`relative h-4 w-7 shrink-0 rounded-full transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-40 ${
                                      skill.enabled ? "bg-accent" : "bg-ink-muted/40"
                                    }`}
                                  >
                                    <span
                                      className={`absolute top-0.5 h-3 w-3 rounded-full bg-white shadow-sm left-0.5 transition-transform duration-150 ${
                                        skill.enabled ? "translate-x-3" : "translate-x-0"
                                      }`}
                                    />
                                  </button>
                                </div>
                              ))}
                            </div>
                          </div>
                        </div>
                      ) : null}
                    </div>
                    <div
                      className="relative"
                      onMouseEnter={() => {
                        cancelSafeLeave();
                        setFlyout("mcp");
                      }}
                      onMouseLeave={(event) => handleFlyoutLeave("mcp", event)}
                    >
                      <button
                        type="button"
                        role="menuitem"
                        aria-haspopup="menu"
                        aria-expanded={flyout === "mcp"}
                        onClick={() => setFlyout("mcp")}
                        className="flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left text-xs text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
                      >
                        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true">
                          <path d="M6.2 9.8l3.6-3.6M5.4 6.8L3.6 8.6a2 2 0 0 0 2.8 2.8l1.8-1.8M9.6 3.6a2 2 0 0 0-2.8 2.8l1.8 1.8" />
                        </svg>
                        <span className="flex-1">MCP · 连接器</span>
                        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3 text-ink-muted" aria-hidden="true">
                          <path d="M6 4l4 4-4 4" />
                        </svg>
                      </button>
                      {flyout === "mcp" ? (
                        <div
                          ref={mcpFlyRef}
                          className="absolute bottom-0 left-full z-40 pl-1.5 max-sm:static max-sm:pl-0 max-sm:pt-1"
                        >
                          <div className="w-64 rounded-card border border-line bg-surface p-1.5 shadow-card">
                            <div className="max-h-64 overflow-y-auto">
                              {activeConnectorOptions.map((item) => {
                                const on = item.available && connectors[item.id] === true;
                                return (
                                  <div
                                    key={item.id}
                                    title={item.reason || undefined}
                                    className="flex items-center gap-2 rounded-control px-2 py-1.5"
                                  >
                                    {/* eslint-disable-next-line @next/next/no-img-element */}
                                    <img
                                      src={item.logo}
                                      alt=""
                                      draggable={false}
                                      className="h-5 w-5 shrink-0 rounded-[5px] object-contain"
                                    />
                                    <span className="min-w-0 flex-1 truncate text-xs text-ink">{item.name}</span>
                                    {!item.available ? (
                                      <span className="shrink-0 text-xs text-ink-muted">未配置</span>
                                    ) : null}
                                    <button
                                      type="button"
                                      role="switch"
                                      aria-checked={on}
                                      aria-label={`${item.name} 连接器`}
                                      disabled={!item.available}
                                      onClick={() => toggleConnector(item.id)}
                                      className={`relative h-4 w-7 shrink-0 rounded-full transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-40 ${on ? "bg-accent" : "bg-ink-muted/40"}`}
                                    >
                                      <span
                                        className={`absolute top-0.5 h-3 w-3 rounded-full bg-white shadow-sm left-0.5 transition-transform duration-150 ${on ? "translate-x-3" : "translate-x-0"}`}
                                      />
                                    </button>
                                  </div>
                                );
                              })}
                            </div>
                            <div className="my-1 border-t border-line" />
                            <button
                              type="button"
                              onClick={() =>
                                setConnectorNote(
                                  availableConnectorCount > 0
                                    ? "连接器由服务端 IDCA_ASSISTANT_MCP_SERVERS 配置；开关状态保存在服务端运行配置。"
                                    : "服务端尚未配置 MCP 连接器（由管理员通过 IDCA_ASSISTANT_MCP_SERVERS 配置）。",
                                )
                              }
                              className="flex w-full items-center gap-1.5 rounded-control px-2 py-1 text-left text-xs text-ink-muted transition-colors duration-150 hover:bg-[#f1f0ed] hover:text-ink"
                            >
                              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3" aria-hidden="true">
                                <path d="M5 11L11 5M6.5 5H11v4.5" />
                              </svg>
                              管理连接器
                            </button>
                            {connectorNote ? (
                              <p className="px-2 pb-1 pt-0.5 text-xs text-ink-muted">{connectorNote}</p>
                            ) : null}
                            {preferenceError ? (
                              <p role="alert" className="px-2 pb-1 pt-0.5 text-xs text-danger">
                                {preferenceError}
                              </p>
                            ) : null}
                          </div>
                        </div>
                      ) : null}
                    </div>
                    <button
                      type="button"
                      role="menuitem"
                      disabled={compressable === 0}
                      onClick={compressContext}
                      className="flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left text-xs text-ink transition-colors duration-150 hover:bg-[#f1f0ed] disabled:opacity-40 disabled:hover:bg-transparent"
                    >
                      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true">
                        <path d="M3 5.5h10M3 10.5h10M6 2.8l2 2 2-2M6 13.2l2-2 2 2" />
                      </svg>
                      <span className="flex-1">压缩上下文</span>
                      {compressable > 0 ? (
                        <span className="font-mono text-xs text-ink-muted">{compressable} 条</span>
                      ) : null}
                    </button>
                  </div>
                </>
              ) : null}
            </div>
            <div className="flex min-w-0 items-center gap-0.5 sm:gap-1">
              {/* 模型选择器（CR-370）：只显示模型名称，不再显示厂商 logo */}
              <div className="relative min-w-0">
                <button
                  type="button"
                  onClick={() => {
                    setModelOpen((value) => !value);
                    setApprovalOpen(false);
                    setQuickOpen(false);
                  }}
                  aria-label={`选择模型（当前 ${currentModel.name}）`}
                  aria-haspopup="listbox"
                  aria-expanded={modelOpen}
                  className={`group relative flex h-8 max-w-full items-center gap-1 rounded-control px-2 transition-colors duration-150 ${
                    modelOpen ? TOOL_BTN_ACTIVE : TOOL_BTN_IDLE
                  }`}
                >
                  <span className="max-w-48 truncate text-sm text-ink">
                    {currentModel.name === "自动（服务端默认）" ? "自动选择" : currentModel.name}
                  </span>
                  <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" className="h-4 w-4 shrink-0" aria-hidden="true"><path d="m4 6 4 4 4-4" /></svg>
                  {modelOpen ? null : <TooltipHint label="选择模型" />}
                </button>
                {modelOpen ? (
                  <>
                    <div
                      className="fixed inset-0 z-20"
                      onClick={() => setModelOpen(false)}
                      aria-hidden="true"
                    />
                    <div
                      role="listbox"
                      aria-label="选择模型"
                      className="absolute bottom-full right-0 z-30 mb-1.5 w-60 max-w-[calc(100vw-1rem)] rounded-card border border-line bg-surface p-1.5 shadow-card"
                    >
                      <div className="relative">
                        <div
                          ref={modelListRef}
                          className="model-menu-scroll max-h-[168px] space-y-[2px] overflow-y-auto pr-2.5"
                        >
                        {pickerModelOptions.map((item) => {
                          const selected = item.id === selectedPickerModelId;
                          return (
                            <button
                              key={item.id}
                              type="button"
                              role="option"
                              aria-selected={selected}
                              aria-disabled={!item.available}
                              title={item.name}
                              onClick={() => {
                                if (!item.available) {
                                  setModelOpen(false);
                                  requestOpenModelSettings();
                                  return;
                                }
                                void chooseModel(item.id);
                                setModelOpen(false);
                              }}
                              className={`flex h-8 w-full items-center gap-2 rounded-control px-2.5 text-left text-xs transition-colors duration-150 hover:bg-[#f1f0ed] ${
                                selected ? "bg-[#f1f0ed]" : ""
                              }`}
                            >
                              <span className="min-w-0 flex-1">
                                <span className="flex items-center gap-1.5">
                                  <span className="truncate text-[13px] text-ink">
                                    {item.name}
                                  </span>
                                  {item.badge ? (
                                    <span className="rounded bg-accent-weak px-1.5 py-0.5 text-xs leading-none text-accent">
                                      {item.badge}
                                    </span>
                                  ) : null}
                                </span>
                              </span>
                              {selected ? (
                                <span className="text-xs text-ink">✓</span>
                              ) : (
                                <span className="w-3 shrink-0" />
                              )}
                            </button>
                          );
                        })}
                        </div>
                        {modelScrollable ? (
                          <div
                            role="scrollbar"
                            aria-orientation="vertical"
                            aria-valuemin={0}
                            aria-valuemax={100}
                            aria-valuenow={modelScrollPercent}
                            onPointerDown={(event) => {
                              const list = modelListRef.current;
                              if (!list) return;
                              event.preventDefault();
                              const track = event.currentTarget;
                              const rect = track.getBoundingClientRect();
                              const moveTo = (clientY: number) => {
                                const ratio = Math.min(
                                  1,
                                  Math.max(
                                    0,
                                    (clientY - rect.top - modelThumbHeight / 2) /
                                      Math.max(1, rect.height - modelThumbHeight),
                                  ),
                                );
                                list.scrollTop =
                                  ratio *
                                  Math.max(0, list.scrollHeight - list.clientHeight);
                              };
                              track.setPointerCapture(event.pointerId);
                              moveTo(event.clientY);
                              const onMove = (moveEvent: PointerEvent) =>
                                moveTo(moveEvent.clientY);
                              const onUp = () => {
                                track.removeEventListener("pointermove", onMove);
                                track.removeEventListener("pointerup", onUp);
                              };
                              track.addEventListener("pointermove", onMove);
                              track.addEventListener("pointerup", onUp);
                            }}
                            className="absolute bottom-1 right-0 top-1 w-2 cursor-pointer touch-none select-none rounded-full bg-[#f1f0ed]"
                          >
                            <div
                              className="absolute left-0 top-0 w-2 rounded-full bg-[#a9a59e] transition-colors duration-150 hover:bg-[#7f7b74]"
                              style={{
                                height: `${modelThumbHeight}px`,
                                transform: `translateY(${modelThumbTop}px)`,
                              }}
                            />
                          </div>
                        ) : null}
                      </div>
                      <div className="mt-1 border-t border-line pt-1">
                        <button
                          type="button"
                          aria-label="配置自定义模型"
                          onClick={() => {
                            setModelOpen(false);
                            requestOpenModelSettings();
                          }}
                          className="flex w-full items-center gap-2 rounded-control px-2.5 py-1.5 text-left text-xs text-ink-muted transition-colors duration-150 hover:bg-[#f1f0ed] hover:text-ink"
                        >
                          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
                            <path d="M10.8 2.8l2.4 2.4-7.2 7.2H3.6V10z" />
                          </svg>
                          配置自定义模型
                        </button>
                      </div>
                      {preferenceError ? (
                        <p role="alert" className="px-2 pb-1 pt-1 text-xs text-danger">
                          {preferenceError}
                        </p>
                      ) : null}
                    </div>
                  </>
                ) : null}
              </div>
              <button
                type="button"
                onClick={() => void handleOptimizeClick()}
                disabled={optimizeLoading}
                aria-label={optimizeActive ? "还原" : "优化提示词"}
                aria-pressed={optimizeActive}
                className={`${TOOL_BTN} ${optimizeActive ? TOOL_BTN_ACTIVE : TOOL_BTN_IDLE} ${
                  optimizeLoading ? "cursor-default opacity-60" : ""
                }`}
              >
                {optimizeLoading ? (
                  <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-4 w-4 animate-spin" aria-hidden="true">
                    <path d="M8 2.2a5.8 5.8 0 1 0 5.8 5.8" />
                  </svg>
                ) : (
                  <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
                    <path d="M3 10 10.5 2.5a2 2 0 0 1 3 3L6 13l-4 1 1-4Zm6-6 3 3M9 14h5" />
                  </svg>
                )}
                <TooltipHint
                  label={optimizeLoading ? "优化中…" : optimizeActive ? "还原" : "优化提示词"}
                />
              </button>
              <button
                type="button"
                onClick={startVoice}
                aria-label="听写"
                className={`${TOOL_BTN} ${TOOL_BTN_IDLE}`}
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
                  <rect x="6" y="2" width="4" height="7" rx="2" />
                  <path d="M3.5 8a4.5 4.5 0 0 0 9 0M8 12.5V14.5" />
                </svg>
                <TooltipHint alignEnd label="听写" shortcut="Ctrl+Shift+D" />
              </button>
              {/* 发送 / 停止（CR-355/359/366/369）：流式中点击方形按钮断开 SSE，服务端把运行收尾为 cancelled */}
              {streaming ? (
                <button
                  type="button"
                  onClick={() => abortRef.current?.abort()}
                  aria-label="停止生成"
                  className="group relative flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-ink text-paper transition-colors duration-150 hover:bg-ink/90"
                >
                  <svg viewBox="0 0 16 16" className="h-4 w-4" aria-hidden="true">
                    <rect x="5" y="5" width="6" height="6" rx="1" fill="currentColor" />
                  </svg>
                  <TooltipHint alignEnd label="停止生成" />
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!sendActive}
                  aria-label="发送"
                  aria-describedby={
                    attachmentSendBlocked ? ATTACHMENT_SEND_BLOCK_ID : undefined
                  }
                  title={attachmentSendBlocked ? attachmentSendBlockedReason : undefined}
                  className={`group relative flex h-8 w-8 shrink-0 items-center justify-center rounded-control transition-colors duration-150 ${
                    sendActive
                      ? "bg-accent text-on-accent hover:opacity-90"
                      : "bg-accent-weak text-ink-muted"
                  }`}
                >
                  <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
                    <path d="M8 13V3.5M4 7.2l4-3.8 4 3.8" />
                  </svg>
                  <TooltipHint
                    alignEnd
                    label={attachmentSendBlocked ? sendBlockHint : "发送"}
                    shortcut={attachmentSendBlocked ? undefined : "Enter"}
                  />
                </button>
              )}
            </div>
          </div>
        </form>

        {/* 输入区下方：选择项目 / 默认权限。不设 z-index/层叠上下文，弹层才能盖过白卡 */}
        <div className="relative mx-auto flex w-full items-center gap-3 px-2 py-3 sm:gap-4 sm:px-4">
          <div className="relative max-w-[55%]">
            <button
              type="button"
              onClick={() => {
                setProjectMenuOpen((value) => !value);
                setApprovalOpen(false);
                setModelOpen(false);
                setQuickOpen(false);
                setContextOpen(false);
              }}
              aria-haspopup="menu"
              aria-expanded={projectMenuOpen}
              className={`group relative flex max-w-full select-none items-center gap-1.5 text-xs transition-colors duration-150 ${
                projectMenuOpen ? "text-ink" : "text-ink-muted hover:text-ink"
              }`}
            >
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5 shrink-0" aria-hidden="true">
                <path d="M2 4.5a1 1 0 0 1 1-1h3L7.5 5H13a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1z" />
              </svg>
              <span className="truncate">{projectName || "选择项目"}</span>
            </button>
            {projectMenuOpen ? (
              <>
                <div
                  className="fixed inset-0 z-20"
                  onClick={() => setProjectMenuOpen(false)}
                  aria-hidden="true"
                />
                <div
                  role="menu"
                  aria-label="选择项目"
                  className="absolute bottom-full left-0 z-30 mb-2 w-72 max-w-[calc(100vw-2rem)] rounded-card border border-line bg-surface p-1.5 shadow-card"
                >
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setProjectMenuOpen(false);
                      void pickFolder();
                    }}
                    className="flex w-full items-start gap-2 rounded-control px-2 py-1.5 text-left text-[12px] text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
                  >
                    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true">
                      <path d="M2 4.5a1 1 0 0 1 1-1h3L7.5 5H13a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1z" />
                    </svg>
                    <span className="min-w-0 flex-1">
                      <span className="block">选择本地文件夹作为项目…</span>
                      <span className="mt-0.5 block whitespace-nowrap text-[11px] leading-[1.5] text-ink-muted">
                        直接使用该文件夹，不移动位置
                      </span>
                    </span>
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setProjectMenuOpen(false);
                      requestNewProject();
                    }}
                    className="flex w-full items-start gap-2 rounded-control px-2 py-1.5 text-left text-[12px] text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
                  >
                    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true">
                      <path d="M8 3v10M3 8h10" />
                    </svg>
                    <span className="min-w-0 flex-1">
                      <span className="block">新建项目（不选择文件夹）</span>
                      <span className="mt-0.5 block whitespace-nowrap text-[11px] leading-[1.5] text-ink-muted">
                        保存在 Agent 程序的项目目录
                      </span>
                    </span>
                  </button>
                  {projectError ? (
                    <p role="alert" className="px-2 pb-1 pt-1 text-[11px] leading-relaxed text-danger">
                      {projectError}
                    </p>
                  ) : null}
                </div>
              </>
            ) : null}
          </div>
          {/* 底部权限（CR-359）：四档菜单；选择后底栏文字同步为所选名称；完全权限需二次确认 */}
          <div className="relative">
            <button
              type="button"
              onClick={() => {
                setApprovalOpen((value) => !value);
                setModelOpen(false);
                setQuickOpen(false);
                setContextOpen(false);
              }}
              aria-haspopup="listbox"
              aria-expanded={approvalOpen}
              className={`flex select-none items-center gap-1.5 text-xs transition-colors duration-150 hover:text-ink ${
                approvalOpen ? "text-ink" : "text-ink-muted"
              }`}
            >
              <ApprovalIcon name={currentApproval.icon} className="h-3.5 w-3.5 shrink-0" />
              <span>{currentApproval.label}</span>
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3" aria-hidden="true">
                <path d="M4 6l4 4 4-4" />
              </svg>
            </button>
            {approvalOpen ? (
              <>
                <div
                  className="fixed inset-0 z-20"
                  onClick={() => setApprovalOpen(false)}
                  aria-hidden="true"
                />
                <div
                  role="listbox"
                  aria-label="权限"
                  className="absolute bottom-full left-0 z-30 mb-2 w-72 max-w-[calc(100vw-2rem)] rounded-card border border-line bg-surface p-1.5 shadow-card"
                >
                  {permissionModes.map((option) => {
                    const selected = option.id === permissionMode;
                    return (
                      <button
                        key={option.id}
                        type="button"
                        role="option"
                        aria-selected={selected}
                        title={option.effect || option.desc}
                        onClick={() => void chooseApproval(option)}
                        className="flex w-full items-start gap-2 rounded-control px-2 py-1 text-left text-[12px] leading-[1.45] text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
                      >
                        <ApprovalIcon
                          name={option.icon}
                          className={`mt-0.5 h-[13px] w-[13px] shrink-0 ${option.warn ? "text-[#b45309]" : "text-ink"}`}
                        />
                        <span className="min-w-0 flex-1">
                          <span className="block">{option.label}</span>
                          <span className="mt-0.5 block text-[11px] leading-[1.5] text-ink-muted">
                            {option.desc}
                          </span>
                        </span>
                        {option.exp ? (
                          <span className="rounded-[4px] bg-[#eceae6] px-1 py-0.5 text-xs leading-none text-ink-muted">
                            EXP
                          </span>
                        ) : null}
                        {selected ? (
                          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3 shrink-0 text-ink" aria-hidden="true">
                            <path d="M3.2 8.4l3.1 3.1 6.5-7" />
                          </svg>
                        ) : (
                          <span className="w-3" />
                        )}
                      </button>
                    );
                  })}
                  {preferenceError ? (
                    <p role="alert" className="px-2 pb-1 pt-0.5 text-xs text-danger">
                      {preferenceError}
                    </p>
                  ) : null}
                </div>
              </>
            ) : null}
          </div>
          {preferenceError ? (
            <span
              role="alert"
              title={preferenceError}
              className="min-w-0 truncate text-xs text-danger"
            >
              {preferenceError}
            </span>
          ) : null}
          {/* 上下文使用情况（CR-359）：输入区右下方的小环 + 百分比，点击看明细 */}
          <div className="relative ml-auto">
            <button
              type="button"
              onClick={() => {
                setContextOpen((value) => !value);
                setApprovalOpen(false);
                setModelOpen(false);
                setQuickOpen(false);
              }}
              aria-label={`上下文使用情况（已用 ${contextPctLabel}%）`}
              aria-expanded={contextOpen}
              className={`flex select-none items-center gap-1.5 text-xs transition-colors duration-150 hover:text-ink ${
                contextOpen ? "text-ink" : "text-ink-muted"
              }`}
            >
              <svg viewBox="0 0 16 16" className="h-[18px] w-[18px] -rotate-90" aria-hidden="true">
                <circle cx="8" cy="8" r="5.5" fill="none" stroke="#ddd9d2" strokeWidth="2" />
                <circle
                  cx="8"
                  cy="8"
                  r="5.5"
                  fill="none"
                  stroke="#3b82f6"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeDasharray={`${(2 * Math.PI * 5.5 * contextPct) / 100} ${2 * Math.PI * 5.5}`}
                />
              </svg>
              <span className="font-mono">{contextPctLabel}%</span>
            </button>
            {contextOpen ? (
              <>
                <div
                  className="fixed inset-0 z-20"
                  onClick={() => setContextOpen(false)}
                  aria-hidden="true"
                />
                <div
                  role="dialog"
                  aria-label="上下文使用情况"
                  className="absolute bottom-full right-0 z-30 mb-2 w-[340px] max-w-[calc(100vw-2rem)] rounded-card border border-line bg-surface p-4 shadow-card"
                >
                  <div className="flex items-baseline justify-between gap-4">
                    <span className="text-sm text-ink">预计已用上下文</span>
                    <span className="font-mono text-[28px] leading-none text-ink">
                      {contextPctLabel}%
                    </span>
                  </div>
                  <div className="mt-2.5 flex items-baseline justify-between gap-4">
                    <span className="text-xs text-ink-muted">已用 / 上下文窗口</span>
                    <span className="font-mono text-sm text-ink">
                      ~{fmtTokens(contextUsed)}
                      <span className="text-ink-muted"> / {fmtTokens(contextWindow)}</span>
                    </span>
                  </div>
                  <p className="mt-1.5 text-xs text-ink-muted">
                    估算值（未获得服务端 usage）
                  </p>
                  <div className="mt-3 flex h-2 w-full overflow-hidden rounded-full bg-[#eceae6]">
                    {contextRows.map((row) => (
                      <span
                        key={row.key}
                        style={{
                          width: `${(row.tokens / contextWindow) * 100}%`,
                          backgroundColor: row.color,
                        }}
                      />
                    ))}
                  </div>
                  <div className="mt-4 space-y-2">
                    {contextRows.map((row) => (
                      <div key={row.key} className="flex items-center gap-2.5 text-xs text-ink-muted">
                        <span
                          className="h-2.5 w-2.5 shrink-0 rounded-[4px]"
                          style={{ backgroundColor: row.color }}
                        />
                        <span className="flex-1 leading-relaxed">{row.label}</span>
                        <span className="shrink-0 font-mono text-xs text-ink-muted">
                          ~{fmtTokens(row.tokens)}
                        </span>
                      </div>
                    ))}
                    <div className="flex items-center gap-2.5 border-t border-line pt-2 text-xs text-ink-muted">
                      <span className="h-2.5 w-2.5 shrink-0 rounded-[4px] bg-[#eceae6]" />
                      <span className="flex-1">剩余空间</span>
                      <span className="shrink-0 font-mono text-xs">
                        ~{fmtTokens(Math.max(0, contextWindow - contextUsed))}
                      </span>
                    </div>
                  </div>
                </div>
              </>
            ) : null}
          </div>
        </div>

        {/* 完全权限确认弹窗（CR-359；CR-369 起改为说明服务端实际能力边界） */}
        {fullConfirmOpen ? (
          <div
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 px-4"
            onClick={() => setFullConfirmOpen(false)}
          >
            <div
              role="dialog"
              aria-modal="true"
              aria-label="启用完全权限"
              className="w-full max-w-lg rounded-card border border-line bg-surface p-5 shadow-card"
              onClick={(event) => event.stopPropagation()}
            >
              <h2 className="font-serif text-base text-ink">启用「完全权限」档位？</h2>
              <p className="mt-2 text-xs leading-relaxed text-ink-muted">
                当前版本尚未提供文件、shell 或联网写工具。选择「完全权限」不会解锁任何额外能力：已注册工具仍全部是只读的，并继续通过服务端权限码校验。
              </p>
              <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-ink-muted">
                <li className="whitespace-nowrap">这个档位会保存为你的服务端运行配置，后续接入写工具时才会生效。</li>
                <li className="whitespace-nowrap">可随时在底部权限菜单改回「仅可查看」或「工作区内修改」。</li>
              </ul>
              <div className="mt-4 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setFullConfirmOpen(false)}
                  className="h-9 rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
                >
                  取消
                </button>
                <button
                  type="button"
                  onClick={confirmFullPermission}
                  className="h-9 rounded-control bg-[#b45309] px-4 text-xs text-white transition-colors duration-150 hover:bg-[#9a4708]"
                >
                  我已知晓，仍要启用
                </button>
              </div>
            </div>
          </div>
        ) : null}

        {artifactGlobalPreview && artifactPreview ? (
          <div
            className="fixed inset-0 z-[80] flex items-center justify-center bg-black/35 p-4"
            onClick={closeArtifactPreview}
          >
            <div
              role="dialog"
              aria-modal="true"
              aria-label="全局预览产出文件"
              className="flex h-[92dvh] w-full max-w-6xl flex-col overflow-hidden rounded-card border border-line bg-white shadow-card"
              onClick={(event) => event.stopPropagation()}
            >
              <div className="flex items-start justify-between gap-4 border-b border-line px-5 py-3.5">
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5 text-sm text-ink">
                    <span
                      className="h-2.5 w-2.5 shrink-0 rounded-[3px]"
                      style={{ backgroundColor: artifactAccentColor(artifactPreview) }}
                      aria-hidden="true"
                    />
                    <span className="truncate">{artifactPreview.title || artifactPreview.name}</span>
                  </div>
                  {artifactPreview.path ? (
                    <div className="mt-0.5 break-all text-[11px] text-ink-muted">
                      {artifactPreview.path}
                    </div>
                  ) : null}
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  {artifactPreview.path ? (
                    <button
                      type="button"
                      onClick={() => void openArtifactWithDefault(artifactPreview)}
                      className="h-8 rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
                    >
                      用本机阅读器打开
                    </button>
                  ) : null}
                  <button
                    type="button"
                    onClick={() => setArtifactGlobalPreview(false)}
                    title="返回右侧预览"
                    className="h-8 rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
                  >
                    收起全局预览
                  </button>
                  <button
                    type="button"
                    onClick={closeArtifactPreview}
                    aria-label="关闭产出预览"
                    className="flex h-8 w-8 items-center justify-center rounded-control text-ink-muted transition-colors duration-150 hover:bg-[#f1f0ed] hover:text-ink"
                  >
                    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-4 w-4" aria-hidden="true">
                      <path d="M4 4l8 8M12 4l-8 8" />
                    </svg>
                  </button>
                </div>
              </div>
              <div className="min-h-0 flex-1 overflow-auto bg-paper p-5">
                <ArtifactPreviewBody artifact={artifactPreview} onOpenDefault={openArtifactWithDefault} />
              </div>
            </div>
          </div>
        ) : null}

        <input ref={dirInputRef} type="file" className="hidden" onChange={onDirPicked} />
        <input ref={fileInputRef} type="file" multiple className="hidden" onChange={onFilesPicked} />
      </div>
    );
  }

  const skillMenuItems: MenuSkill[] = [
    ...(assistantSkills.length > 0
      ? assistantSkills.map((skill) => ({
          id: skill.id,
          name: skill.name,
          prompt: skill.prompt,
          enabled: skill.enabled,
        }))
      : SKILLS.map((skill) => ({
          id: `fallback-${skill.name}`,
          name: skill.name,
          prompt: skill.prompt,
          enabled: false,
          fallback: true,
        }))),
    ...localSkillRows.map((skill) => ({
      id: skill.id,
      name: skill.name,
      prompt: skill.prompt,
      enabled: skill.enabled,
      local: true,
    })),
  ];

  const userMessages = messages.filter(
    (message) => message.role === "user" && message.text.trim().length > 0,
  );

  const previewOpen = Boolean(artifactPreview && !artifactPanelCollapsed);
  const previewArtifactKind = artifactPreview
    ? artifactPreviewKind(artifactPreview)
    : "";
  const canEditPreview = Boolean(
    artifactPreview?.path &&
      ["markdown", "html", "text"].includes(previewArtifactKind),
  );
  const canReloadPreview = Boolean(
    previewArtifactKind && ["html", "pdf", "image"].includes(previewArtifactKind),
  );
  const previewOpenLabel =
    previewArtifactKind === "html" ? "在浏览器中打开" : "用本机应用打开";

  return (
    <AppShell active="chat" isNewChat={!started} bottomTight>
      <div className={`mx-auto flex h-[calc(100dvh-96px)] min-h-0 w-full min-[880px]:h-[calc(100dvh-64px)] ${previewOpen ? "max-w-none lg:gap-4" : "chat-shell"} lg:h-[calc(100dvh-68px)]`}>
        <div className={"flex min-h-0 min-w-0 flex-1 flex-col" + (started ? "" : " chat-start")}>
        {!started ? (
          <header className="mb-6 flex items-center justify-center gap-3">
            <img src="/logo.svg" className="brand-logo h-7 w-auto" alt="" />
            <h1 className="text-2xl leading-tight text-ink">海晏合规助手</h1>
          </header>
        ) : (
          <div className="relative flex min-h-0 flex-1">
            <div ref={messagesListRef} className="chat-scroll-hidden min-h-0 flex-1 space-y-3 overflow-y-auto pb-4 pl-4 pr-4 pt-1 md:pl-12 md:pr-6">
            {messages.map((message) =>
              message.role === "user" ? (
                <UserMessageBubble key={message.id} message={message} />
              ) : (
                <div
                  key={message.id}
                  data-message-id={message.id}
                  data-message-role="assistant"
                  className="max-w-[620px]"
                  aria-live="polite"
                >
                  {message.streaming ? (
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-muted">
                      <span className="inline-flex items-center gap-1 text-accent">
                        <span className="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-current" />
                        正在执行
                      </span>
                      {message.estimate ? (
                        <span className="text-[11px] text-ink-muted">
                          预计约 {formatRunTokens(message.estimate.tokens)} tokens · 约 {formatRunDuration((message.estimate.seconds || 0) * 1000) || "<1s"}
                        </span>
                      ) : null}
                    </div>
                  ) : null}
                  {message.streaming ||
                  (message.trace && message.trace.length > 0) ? (
                    <AssistantProcess
                      steps={message.trace ?? []}
                      streaming={message.streaming}
                      answerStarted={
                        Boolean((message.text ?? "").trim()) &&
                        !(message.trace ?? []).some(
                          (step) =>
                            step.kind === "tool" && step.status === "running",
                        )
                      }
                    />
                  ) : null}
                  {visibleReplyTitle(message.reply?.title) ? (
                    <div className="mt-3 font-serif text-base text-ink">
                      {visibleReplyTitle(message.reply?.title)}
                    </div>
                  ) : null}
                  {(message.reply?.body ?? message.text) ? (
                    <div className="assistant-markdown mt-1 break-words text-ink">
                      <KnowledgeMarkdown
                        content={stripDecorativeEmoji(
                          message.reply?.body ?? message.text ?? "",
                        )}
                        headingBase={2}
                        idPrefix={`assistant-${message.id}`}
                        linkOpenMode={uiPrefs?.link_open_mode ?? "new_tab"}
                      />
                    </div>
                  ) : message.streaming ? (
                    <p className="mt-2 text-xs text-ink-muted">正在等待助手响应…</p>
                  ) : null}
                  {message.error ? (
                    <p role="alert" className="mt-2 text-xs text-danger">
                      {message.error}
                    </p>
                  ) : null}
                  {message.reply?.actions?.length ? (
                    <div className="mt-3 flex flex-wrap gap-2">
                      {message.reply.actions.map((action, index) => (
                        <Link
                          key={action.href}
                          href={action.href}
                          target={uiPrefs?.link_open_mode === "new_tab" ? "_blank" : undefined}
                          rel={uiPrefs?.link_open_mode === "new_tab" ? "noreferrer" : undefined}
                          className={
                            index === 0
                              ? "inline-block h-8 rounded-control bg-ink px-3 text-xs leading-8 text-paper transition-colors duration-150 hover:bg-ink/90"
                              : "inline-block h-8 rounded-control border border-line px-3 text-xs leading-8 text-ink transition-colors duration-150 hover:border-ink"
                          }
                        >
                          {action.label} →
                        </Link>
                      ))}
                    </div>
                  ) : null}
                  {!message.streaming && !message.error && (message.reply || message.text) ? (
                    <AssistantMessageFooter
                      message={message}
                      onPreviewArtifact={openArtifactPreview}
                    />
                  ) : null}
                </div>
              ),
            )}
            </div>
            {chatScrollUi.scrollable ? (
              <div
                ref={chatScrollTrackRef}
                role="scrollbar"
                aria-orientation="vertical"
                aria-label="对话滚动条"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={chatScrollUi.percent}
                data-chat-scrollbar="true"
                className={`absolute bottom-2 right-0 top-2 z-20 w-4 touch-none select-none ${
                  chatScrollDragging ? "cursor-grabbing" : "cursor-pointer"
                }`}
                onPointerDown={handleChatScrollPointerDown}
                onPointerMove={handleChatScrollPointerMove}
                onPointerUp={endChatScrollDrag}
                onPointerCancel={endChatScrollDrag}
                onMouseEnter={() => {
                  chatScrollHoverRef.current = true;
                  setChatScrollVisible(true);
                  clearChatScrollHideTimer();
                }}
                onMouseLeave={() => {
                  chatScrollHoverRef.current = false;
                  if (!chatScrollDraggingRef.current) scheduleChatScrollHide(700);
                }}
              >
                <div
                  data-chat-scrollbar-thumb="true"
                  className={`pointer-events-none absolute right-1 w-[5px] rounded-full transition-opacity duration-300 ${
                    chatScrollDragging ? "bg-[#a39d94]" : "bg-[#c7c2ba]/80"
                  } ${chatScrollVisible ? "opacity-100" : "opacity-0"}`}
                  style={{
                    height: `${chatScrollUi.height}px`,
                    transform: `translateY(${chatScrollUi.top}px)`,
                  }}
                />
              </div>
            ) : null}
            {userMessages.length > 0 ? (
              <div className="absolute left-2 top-1/2 z-20 hidden -translate-y-1/2 md:block">
                <div
                  role="navigation"
                  aria-label="对话位置导航"
                  className="flex flex-col items-start gap-1.5 py-2"
                >
                  {userMessages.map((message, index) => {
                    const active = activeMessageId === message.id;
                    const label = `跳转到第 ${index + 1} 条提问`;
                    const question = message.text.trim();
                    return (
                      <div key={message.id} className="group/jump relative flex justify-start">
                        <button
                          type="button"
                          onClick={(event) => {
                            jumpToMessage(message.id);
                            if (event.detail > 0) event.currentTarget.blur();
                          }}
                          onMouseEnter={(event) => {
                            showQuickJumpTip(
                              message.id,
                              question,
                              event.clientX,
                              event.clientY,
                            );
                          }}
                          onMouseLeave={() => {
                            setQuickJumpTip((current) =>
                              current?.id === message.id ? null : current,
                            );
                          }}
                          onFocus={(event) => {
                            if (event.currentTarget.matches(":focus-visible")) {
                              const rect = event.currentTarget.getBoundingClientRect();
                              showQuickJumpTip(
                                message.id,
                                question,
                                rect.right + 8,
                                rect.top + rect.height / 2,
                              );
                            }
                          }}
                          onBlur={() => {
                            setQuickJumpTip((current) =>
                              current?.id === message.id ? null : current,
                            );
                          }}
                          aria-label={label}
                          aria-current={active ? "true" : undefined}
                          data-quick-jump-rail="true"
                          className="flex h-3.5 w-7 items-center justify-start rounded-full px-1"
                        >
                          <span
                            className={`block h-[2px] rounded-full transition-colors duration-200 ${
                              active
                                ? "w-5 bg-ink"
                                : "w-2.5 bg-[#d5d1ca] group-hover/jump:bg-[#b6b1a9]"
                            }`}
                          />
                        </button>
                      </div>
                    );
                  })}
                </div>
              </div>
            ) : null}
            {quickJumpTip ? (
              <div
                role="tooltip"
                data-quick-jump-tooltip="true"
                style={{ left: quickJumpTip.left, top: quickJumpTip.top }}
                className="pointer-events-none fixed z-[80] max-h-[180px] w-max max-w-[280px] overflow-y-auto rounded-card border border-line bg-white px-3 py-2 text-left text-xs leading-6 text-ink shadow-card"
              >
                <span className="block whitespace-pre-wrap break-words">
                  {quickJumpTip.text}
                </span>
              </div>
            ) : null}
          </div>
        )}
          <div className="shrink-0 pb-1">{composer()}</div>
          {!started && (
            <div className="chat-examples mt-4 flex flex-wrap justify-center gap-1 sm:gap-3" role="group" aria-label="填入任务示例">
              {SKILLS.filter((skill) => skill.example).map((skill) => (
                <button
                  key={skill.name}
                  type="button"
                  disabled={Boolean(input)}
                  onClick={() => applySkill(skill.prompt)}
                  className="inline-flex min-h-9 items-center gap-2 rounded-control px-2 text-sm text-ink-muted transition-colors hover:bg-accent-weak hover:text-accent sm:px-3"
                >
                  {skill.example}
                  <svg aria-hidden="true" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" className="h-4 w-4">
                    <path d="M4 12 12 4M4 4h8v8" />
                  </svg>
                </button>
              ))}
            </div>
          )}
        </div>
        {artifactPreview ? (
          artifactPanelCollapsed ? (
            <div className="fixed right-3 top-1/3 z-40 flex -translate-y-1/2 flex-col gap-1 rounded-full border border-line bg-white p-1 shadow-card">
              <button
                type="button"
                onClick={() => setArtifactPanelCollapsed(false)}
                aria-label="展开预览"
                title="展开预览"
                className="flex h-8 w-8 items-center justify-center rounded-full text-ink-muted transition-colors duration-150 hover:bg-[#f1f0ed] hover:text-ink"
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
                  <path d="M6 3H3v10h3M9 5l3 3-3 3M12 8H6" />
                </svg>
              </button>
              <button
                type="button"
                onClick={() => setArtifactGlobalPreview(true)}
                aria-label="全局预览"
                title="全局预览"
                className="flex h-8 w-8 items-center justify-center rounded-full text-ink-muted transition-colors duration-150 hover:bg-[#f1f0ed] hover:text-ink"
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
                  <path d="M6 3H3v3M10 3h3v3M6 13H3v-3M10 13h3v-3" />
                </svg>
              </button>
              <button
                type="button"
                onClick={closeArtifactPreview}
                aria-label="关闭预览"
                title="关闭预览"
                className="flex h-8 w-8 items-center justify-center rounded-full text-ink-muted transition-colors duration-150 hover:bg-[#f1f0ed] hover:text-ink"
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-4 w-4" aria-hidden="true">
                  <path d="M4 4l8 8M12 4l-8 8" />
                </svg>
              </button>
            </div>
          ) : (
            <aside
              aria-label="产出预览"
              className="group fixed bottom-4 right-4 top-20 z-40 flex w-[min(420px,calc(100vw-2rem))] min-h-0 flex-col overflow-hidden rounded-card border border-line bg-white shadow-card lg:relative lg:inset-auto lg:z-auto lg:w-[340px] lg:shrink-0 lg:rounded-none lg:border-y-0 lg:border-r-0 lg:border-l lg:border-line lg:bg-transparent lg:shadow-none xl:w-[420px]"
            >
              <div className="absolute right-2 top-2 z-30 flex items-center gap-0.5 rounded-full border border-line bg-surface/95 p-0.5 shadow-sm backdrop-blur">
                {artifactEditing ? (
                  <>
                    <button
                      type="button"
                      onClick={() => void saveArtifactEditing()}
                      disabled={artifactEditBusy}
                      aria-label="保存文档"
                      title="保存（Ctrl+S）"
                      className="flex h-7 w-7 items-center justify-center rounded-full text-ink-muted transition-colors duration-150 hover:bg-paper hover:text-ink disabled:opacity-40"
                    >
                      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
                        <path d="M3.2 8.4l3.1 3.1 6.5-7" />
                      </svg>
                    </button>
                    <button
                      type="button"
                      onClick={cancelArtifactEditing}
                      disabled={artifactEditBusy}
                      aria-label="取消编辑"
                      title="取消编辑"
                      className="flex h-7 w-7 items-center justify-center rounded-full text-ink-muted transition-colors duration-150 hover:bg-paper hover:text-ink disabled:opacity-40"
                    >
                      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
                        <path d="M4 4l8 8M12 4l-8 8" />
                      </svg>
                    </button>
                  </>
                ) : (
                  <>
                    {canEditPreview ? (
                      <button
                        type="button"
                        onClick={() => void startArtifactEditing()}
                        aria-label="编辑文档"
                        title="编辑文档"
                        className="flex h-7 w-7 items-center justify-center rounded-full text-ink-muted transition-colors duration-150 hover:bg-paper hover:text-ink"
                      >
                        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
                          <path d="M10.8 2.8l2.4 2.4-7.2 7.2H3.6V10z" />
                        </svg>
                      </button>
                    ) : null}
                    {canReloadPreview ? (
                      <button
                        type="button"
                        onClick={() => setArtifactReloadNonce((value) => value + 1)}
                        aria-label="刷新预览"
                        title="刷新预览"
                        className="flex h-7 w-7 items-center justify-center rounded-full text-ink-muted transition-colors duration-150 hover:bg-paper hover:text-ink"
                      >
                        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
                          <path d="M13 8a5 5 0 1 1-1.5-3.6M13 2.8v3.4h-3.4" />
                        </svg>
                      </button>
                    ) : null}
                    {artifactPreview.path ? (
                      <button
                        type="button"
                        onClick={() => void openArtifactWithDefault(artifactPreview)}
                        aria-label={previewOpenLabel}
                        title={previewOpenLabel}
                        className="flex h-7 w-7 items-center justify-center rounded-full text-ink-muted transition-colors duration-150 hover:bg-paper hover:text-ink"
                      >
                        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
                          <path d="M6 3H3v10h10v-3M9 3h4v4M13 3L7 9" />
                        </svg>
                      </button>
                    ) : null}
                    <button
                      type="button"
                      onClick={() => setArtifactGlobalPreview(true)}
                      aria-label="全局预览"
                      title="全局预览"
                      className="flex h-7 w-7 items-center justify-center rounded-full text-ink-muted transition-colors duration-150 hover:bg-paper hover:text-ink"
                    >
                      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
                        <path d="M6 3H3v3M10 3h3v3M6 13H3v-3M10 13h3v-3" />
                      </svg>
                    </button>
                    <button
                      type="button"
                      onClick={closeArtifactPreview}
                      aria-label="关闭预览"
                      title="关闭预览"
                      className="flex h-7 w-7 items-center justify-center rounded-full text-ink-muted transition-colors duration-150 hover:bg-paper hover:text-ink"
                    >
                      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
                        <path d="M4 4l8 8M12 4l-8 8" />
                      </svg>
                    </button>
                    <button
                      type="button"
                      onClick={() => setArtifactPanelCollapsed(true)}
                      aria-label="收起预览"
                      title="收起预览"
                      className="ml-0.5 flex h-7 w-7 items-center justify-center rounded-full border-l border-line text-ink-muted transition-colors duration-150 hover:bg-paper hover:text-ink"
                    >
                      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
                        <path d="M5 3l5 5-5 5" />
                      </svg>
                    </button>
                  </>
                )}
              </div>
              {artifactEditing ? (
                <div className="flex min-h-0 flex-1 flex-col">
                  {artifactEditError ? (
                    <p
                      role="alert"
                      className="mx-4 mt-12 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger"
                    >
                      {artifactEditError}
                    </p>
                  ) : null}
                  <textarea
                    autoFocus
                    value={artifactEditText}
                    onChange={(event) => setArtifactEditText(event.target.value)}
                    onKeyDown={(event) => {
                      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
                        event.preventDefault();
                        void saveArtifactEditing();
                      }
                    }}
                    spellCheck={false}
                    aria-label="编辑文档内容"
                    className="min-h-0 w-full flex-1 resize-none bg-transparent px-4 pb-4 pt-12 font-mono text-[13px] leading-6 text-ink outline-none"
                  />
                </div>
              ) : (
                <>
                  <div
                    ref={previewScrollRef}
                    className="chat-scroll-hidden min-h-0 flex-1 overflow-auto bg-transparent"
                  >
                    <ArtifactPreviewBody
                      key={`${artifactPreview.path || artifactPreview.name || "artifact"}-${artifactReloadNonce}`}
                      artifact={artifactPreview}
                      onOpenDefault={openArtifactWithDefault}
                    />
                  </div>
                  {previewScrollUi.scrollable ? (
                    <div
                      aria-hidden="true"
                      className={`pointer-events-none absolute bottom-2 right-1 top-2 z-10 w-[5px] transition-opacity duration-300 ${
                        previewScrollVisible ? "opacity-100" : "opacity-0"
                      }`}
                    >
                      <div
                        className="absolute left-0 w-[5px] rounded-full bg-[#c7c2ba]/80"
                        style={{
                          height: `${previewScrollUi.height}px`,
                          transform: `translateY(${previewScrollUi.top}px)`,
                        }}
                      />
                    </div>
                  ) : null}
                </>
              )}
            </aside>
          )
        ) : null}
      </div>
    </AppShell>
  );
}
