"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import AppShell from "@/components/AppShell";
import { TooltipHint } from "@/components/TooltipHint";
import {
  ApiError,
  compressAssistantSession,
  getAssistantOptions,
  getAssistantPreferences,
  getAssistantSession,
  getUiPreferences,
  listAssistantSkills,
  optimizePrompt,
  streamAssistantRun,
  updateAssistantPreferences,
  updateAssistantSkill,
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
import type { PromptOptimizeContext } from "@/lib/types";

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
    prompt:
      "请以合规专员的视角审查一份隐私政策文档，列出高风险条款并逐条说明法律依据和整改建议。",
  },
  {
    name: "法规检索与问答",
    prompt: "请依据《个人信息保护法》及相关条文回答问题，并注明法条依据与适用条件：",
  },
  {
    name: "影响评估（DPIA）",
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
  "group relative flex h-[30px] w-[30px] items-center justify-center rounded-full transition-colors duration-150";
const TOOL_BTN_IDLE = "bg-transparent text-ink-muted hover:bg-[#eceae6] hover:text-ink";
const TOOL_BTN_ACTIVE = "bg-[#e2e0db] text-ink";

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
const VENDOR_MODEL_CATALOG: { id: string; name: string; family: string }[] = [
  { id: "deepseek-v4.1", name: "DeepSeek-V4.1", family: "DeepSeek" },
  { id: "deepseek-v4.1-flash", name: "DeepSeek-V4.1-Flash", family: "DeepSeek" },
  { id: "deepseek-r2", name: "DeepSeek-R2", family: "DeepSeek" },
  { id: "doubao-seed-2.0", name: "Doubao-Seed-2.0", family: "Doubao" },
  { id: "doubao-seed-2.0-mini", name: "Doubao-Seed-2.0-mini", family: "Doubao" },
  { id: "glm-5.4", name: "GLM-5.4", family: "GLM" },
  { id: "glm-5.3", name: "GLM-5.3", family: "GLM" },
  { id: "glm-5.4-air", name: "GLM-5.4-Air", family: "GLM" },
  { id: "hy4", name: "Hy4", family: "Hy" },
  { id: "hy4-flash", name: "Hy4 flash", family: "Hy" },
  { id: "kimi-k2.5", name: "Kimi K2.5", family: "Kimi" },
  { id: "kimi-k2.5-thinking", name: "Kimi K2.5-Thinking", family: "Kimi" },
  { id: "minimax-m4", name: "MiniMax-M4", family: "MiniMax" },
  { id: "minimax-m4-fast", name: "MiniMax-M4-Highspeed", family: "MiniMax" },
  { id: "minimax-m4-pro", name: "MiniMax-M4-Pro", family: "MiniMax" },
  { id: "qwen3.5-max", name: "Qwen3.5-Max", family: "Qwen" },
  { id: "qwen3.5-plus", name: "Qwen3.5-Plus", family: "Qwen" },
  { id: "qwen3.5-flash", name: "Qwen3.5-Flash", family: "Qwen" },
  { id: "qwen3.5-coder", name: "Qwen3.5-Coder", family: "Qwen" },
];

function withVendorModelCatalog(server: AssistantModelOption[]): AssistantModelOption[] {
  const catalogById = new Map(VENDOR_MODEL_CATALOG.map((item) => [item.id, item]));
  const merged = server.map((item) => {
    const catalogItem = catalogById.get(item.id);
    return catalogItem ? { ...item, name: catalogItem.name } : item;
  });
  const known = new Set(merged.map((item) => item.id));
  for (const item of VENDOR_MODEL_CATALOG) {
    if (known.has(item.id)) continue;
    merged.push({
      id: item.id,
      name: item.name,
      provider: item.family,
      available: false,
      description: "",
      reason: "未配置 · 需管理员在服务端启用对应模型",
    });
  }
  return merged;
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
  { id: "workspace", label: "工作区内修改", desc: "预留给当前项目工作区内的写工具（当前版本尚未提供）", icon: "workspace" },
  {
    id: "full",
    label: "完全权限",
    desc: "当前版本没有文件、shell 或联网写工具，选择后不会解锁额外能力",
    icon: "full",
    warn: true,
  },
  {
    id: "auto_review",
    label: "自动审查",
    desc: "读工具自动放行；写工具需逐次人工批准（审批流尚未接入）",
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

export default function ChatPage() {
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
    const sid = params.get("session");
    if (!sid) return;
    let cancelled = false;
    void (async () => {
      try {
        const detail = await getAssistantSession(sid);
        if (cancelled) return;
        const restored = detail.messages as unknown as Message[];
        setSessionId(detail.id);
        setMessages(restored);
        if (detail.project) setProjectName(detail.project);
        seq.current = Math.max(1, ...restored.map((message) => message.id || 0)) + 1;
      } catch {
        // 会话不存在 / 已删除 / 无权访问：保持空白新建态
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);
  useEffect(() => () => abortRef.current?.abort(), []);
  // Codex 式「选择项目文件夹」：只记录所选文件夹名作为项目上下文，不上传文件
  const [projectName, setProjectName] = useState("");
  const dirInputRef = useRef<HTMLInputElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  function onFilesPicked(event: React.ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.target.files ?? []);
    if (files.length > 0) {
      const names = files.map((file) => `[文件：${file.name}]`).join(" ");
      setInput((prev) => `${prev}${prev && !prev.endsWith(" ") ? " " : ""}${names}`);
    }
    event.target.value = "";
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
  const [contextPanelOffset, setContextPanelOffset] = useState(0);
  const contextAnchorRef = useRef<HTMLDivElement | null>(null);
  const [fullConfirmOpen, setFullConfirmOpen] = useState(false);
  const [composerExpanded, setComposerExpanded] = useState(false);
  const [inputOverflow, setInputOverflow] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const messagesListRef = useRef<HTMLDivElement | null>(null);
  const [activeMessageId, setActiveMessageId] = useState<number | null>(null);
  const composerExpandedPrev = useRef(false);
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

  // 长文本才显示右上角放大按钮；全屏编辑时输入区随视口伸展
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    setInputOverflow(el.scrollHeight > el.clientHeight + 2);
  }, [input, composerExpanded]);

  useEffect(() => {
    if (composerExpandedPrev.current === composerExpanded) return;
    composerExpandedPrev.current = composerExpanded;
    const timer = window.setTimeout(() => {
      const el = textareaRef.current;
      if (!el) return;
      el.focus();
      el.setSelectionRange(el.value.length, el.value.length);
    }, 0);
    return () => window.clearTimeout(timer);
  }, [composerExpanded]);

  useEffect(() => {
    const el = messagesListRef.current;
    if (el) el.scrollTop = el.scrollHeight;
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

  function jumpToMessage(messageId: number) {
    const el = messagesListRef.current;
    const target = el?.querySelector<HTMLElement>(`[data-message-id="${messageId}"]`);
    if (!el || !target) return;
    const top =
      target.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop - 12;
    el.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
    setActiveMessageId(messageId);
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
        setComposerExpanded(false);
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

  async function pickFolder() {
    const picker = (
      window as unknown as {
        showDirectoryPicker?: (options?: { mode?: string }) => Promise<{ name: string }>;
      }
    ).showDirectoryPicker;
    if (picker) {
      try {
        const handle = await picker.call(window, { mode: "read" });
        setProjectName(handle.name);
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
    if (name) setProjectName(name);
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
  const [uiPrefs, setUiPrefs] = useState<UiPreferences | null>(null);
  const [assistantSkills, setAssistantSkills] = useState<AssistantSkill[]>([]);
  const [localSkillRows, setLocalSkillRows] = useState<AssistantSkill[]>([]);
  const [skillBusyId, setSkillBusyId] = useState("");
  const activeConnectorOptions =
    assistantOptions?.mcp_connectors ?? DEFAULT_MCP_OPTIONS;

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
    };
    setMessages([...messages, userMessage, placeholder]);
    setInput("");
    setOptimizeError("");
    setComposerExpanded(false);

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
              }));
            } else if (event.reply) {
              const reply = event.reply;
              updateAssistant((message) => ({
                ...message,
                streaming: false,
                text: "",
                reply,
                error: undefined,
                usage: event.usage ?? message.usage,
              }));
            } else {
              updateAssistant((message) => ({ ...message, streaming: false }));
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

  // Codex 式输入框（CR-341）：白卡在上（输入区 + 底栏 + / 模型选择 / 麦克风 / ↑），灰条在下（选择项目 / 默认权限）
  function composer(extraClass: string) {
    const currentModel =
      modelOptions.find((item) => item.id === modelId) ?? modelOptions[0];
    const optimizeActive = Boolean(optimizeToggle && input === optimizeToggle.optimized);
    const optimizeLoading = optimizeStatus === "loading";
    const hasInput = input.trim().length > 0;
    const showExpandToggle = composerExpanded || inputOverflow;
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
    const lastUsage = [...messages]
      .reverse()
      .find(
        (message) =>
          message.role === "assistant" &&
          Boolean(message.usage) &&
          (typeof message.usage?.total_tokens === "number" ||
            typeof message.usage?.prompt_tokens === "number"),
      )?.usage;
    const promptTokens = Number(lastUsage?.prompt_tokens ?? 0) || 0;
    const completionTokens = Number(lastUsage?.completion_tokens ?? 0) || 0;
    const measuredTokens =
      Number(lastUsage?.total_tokens ?? 0) || promptTokens + completionTokens;
    const contextWindow =
      assistantOptions?.context_window_tokens && assistantOptions.context_window_tokens > 0
        ? assistantOptions.context_window_tokens
        : 128_000;
    const contextRows = lastUsage
      ? [
          { key: "prompt", label: "最近一次输入（usage）", color: "#3b82f6", tokens: promptTokens },
          { key: "completion", label: "最近一次输出（usage）", color: "#10b981", tokens: completionTokens },
        ]
      : estimatedRows;
    const contextUsed = lastUsage
      ? measuredTokens
      : estimatedRows.reduce((sum, row) => sum + row.tokens, 0);
    const contextPct = Math.min(
      100,
      Math.round((contextUsed / Math.max(1, contextWindow)) * 100),
    );
    const fmtTokens = (value: number) =>
      value >= 1_000_000
        ? `${(value / 1_000_000).toFixed(1)}M`
        : value >= 1000
          ? `${(value / 1000).toFixed(1)}K`
          : `${value}`;
    return (
      <div className={`${extraClass} w-full`}>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void send(input);
          }}
          className={`relative z-10 rounded-[22px] border border-line bg-surface shadow-card transition-colors duration-150 focus-within:border-ink/20 ${
            composerExpanded ? "flex min-h-0 flex-1 flex-col" : ""
          }`}
        >
          {showExpandToggle ? (
            <button
              type="button"
              onClick={() => setComposerExpanded((value) => !value)}
              aria-label={composerExpanded ? "收起对话框" : "放大对话框"}
              className="group absolute right-3 top-3 z-20 flex h-7 w-7 items-center justify-center rounded-full border border-line bg-surface text-ink-muted transition-colors duration-150 hover:bg-[#f1f0ed] hover:text-ink"
            >
              {composerExpanded ? (
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
                  <path d="M6.2 9.8L2.8 13.2M2.8 13.2V9.8M2.8 13.2h3.4M9.8 6.2l3.4-3.4M13.2 2.8v3.4M13.2 2.8h-3.4" />
                </svg>
              ) : (
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
                  <path d="M6.5 2.5h-4v4M9.5 13.5h4v-4M2.5 6.5l4-4M13.5 9.5l-4 4" />
                </svg>
              )}
              <TooltipHint label={composerExpanded ? "收起" : "放大"} />
            </button>
          ) : null}
          <textarea
            ref={textareaRef}
            value={input}
            onChange={(event) => {
              setInput(event.target.value);
              setOptimizeError("");
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                void send(input);
              }
            }}
            rows={2}
            placeholder="在此输入内容…"
            style={{ outline: "none" }}
            className={`block w-full resize-none bg-transparent px-4 pb-2 pt-3 text-base leading-7 text-ink outline-none placeholder:text-ink-muted ${
              composerExpanded ? "min-h-0 flex-1" : "max-h-56"
            } ${showExpandToggle ? "pr-12" : ""}`}
          />
          {optimizeError ? (
            <p role="alert" className="px-4 pb-1 text-xs leading-5 text-danger">
              {optimizeError}
            </p>
          ) : null}
          <div className="flex items-center justify-between gap-2 px-3 pb-2.5">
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
                  <path d="M9 1.8L3.6 9H7.2L7 14.2 12.4 7H8.8z" />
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
                                      skill.enabled ? "bg-[#12a37b]" : "bg-[#d6d3cd]"
                                    }`}
                                  >
                                    <span
                                      className={`absolute top-0.5 h-3 w-3 rounded-full bg-white shadow-sm transition-all duration-150 ${
                                        skill.enabled ? "left-3.5" : "left-0.5"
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
                                      className={`relative h-4 w-7 shrink-0 rounded-full transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-40 ${on ? "bg-[#12a37b]" : "bg-[#d6d3cd]"}`}
                                    >
                                      <span
                                        className={`absolute top-0.5 h-3 w-3 rounded-full bg-white shadow-sm transition-all duration-150 ${on ? "left-3.5" : "left-0.5"}`}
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
            <div className="flex items-center gap-1.5">
              {/* 模型选择器（CR-370）：只显示模型名称，不再显示厂商 logo */}
              <div className="relative">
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
                  className={`group relative flex h-[30px] items-center gap-1.5 rounded-full px-2.5 transition-colors duration-150 ${
                    modelOpen ? TOOL_BTN_ACTIVE : TOOL_BTN_IDLE
                  }`}
                >
                  <span className="whitespace-nowrap text-xs text-ink max-sm:max-w-[112px] max-sm:truncate">
                    {currentModel.name}
                  </span>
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
                      className="absolute bottom-full right-0 z-30 mb-1.5 w-72 rounded-card border border-line bg-surface p-1.5 shadow-card"
                    >
                      <div className="max-h-72 overflow-y-auto">
                        {modelOptions.map((item) => (
                          <button
                            key={item.id}
                            type="button"
                            role="option"
                            aria-selected={item.id === modelId}
                            aria-disabled={!item.available}
                            disabled={!item.available}
                            title={item.reason || item.description}
                            onClick={() => {
                              void chooseModel(item.id);
                              setModelOpen(false);
                            }}
                            className={`flex w-full items-start gap-2 rounded-control px-2 py-1.5 text-left text-xs transition-colors duration-150 hover:bg-[#f1f0ed] disabled:cursor-not-allowed disabled:opacity-50 ${
                              item.id === modelId ? "bg-[#f1f0ed]" : ""
                            }`}
                          >
                            <span className="min-w-0 flex-1">
                              <span className="block truncate text-ink">{item.name}</span>
                              <span className="mt-0.5 block text-xs leading-relaxed text-ink-muted">
                                {item.available ? item.description : item.reason}
                              </span>
                            </span>
                            {item.id === modelId ? (
                              <span className="text-xs text-ink">✓</span>
                            ) : (
                              <span className="w-[11px]" />
                            )}
                          </button>
                        ))}
                      </div>
                      <p className="px-2 pb-1 pt-1 text-xs leading-relaxed text-ink-muted">
                        可选模型由服务端配置；自定义模型需由管理员在服务端配置
                        IDCA_LLM_*，不再在浏览器保存 API Key。
                      </p>
                      {preferenceError ? (
                        <p role="alert" className="px-2 pb-1 text-xs text-danger">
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
                    <path d="M3 13l6.6-6.6 1.6 1.6L4.6 14.6z" />
                    <path d="M11.2 2.2l.5 1.4 1.4.5-1.4.5-.5 1.4-.5-1.4-1.4-.5 1.4-.5z" />
                    <path d="M13.6 8.4l.3.9.9.3-.9.3-.3.9-.3-.9-.9-.3.9-.3z" />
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
                <TooltipHint label="听写" shortcut="Ctrl+Shift+D" />
              </button>
              {/* 发送 / 停止（CR-355/359/366/369）：流式中点击方形按钮断开 SSE，服务端把运行收尾为 cancelled */}
              {streaming ? (
                <button
                  type="button"
                  onClick={() => abortRef.current?.abort()}
                  aria-label="停止生成"
                  className="group relative flex h-[30px] w-[30px] shrink-0 items-center justify-center rounded-full bg-ink text-paper transition-colors duration-150 hover:bg-ink/90"
                >
                  <svg viewBox="0 0 16 16" className="h-4 w-4" aria-hidden="true">
                    <rect x="5" y="5" width="6" height="6" rx="1" fill="currentColor" />
                  </svg>
                  <TooltipHint label="停止生成" />
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!hasInput}
                  aria-label="发送"
                  className={`group relative flex h-[30px] w-[30px] shrink-0 items-center justify-center rounded-full text-white transition-colors duration-150 ${
                    hasInput ? "bg-[#4176e6] hover:bg-[#3567d2]" : "bg-[#9cc2ee]"
                  }`}
                >
                  <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
                    <path d="M8 13V3.5M4 7.2l4-3.8 4 3.8" />
                  </svg>
                  <TooltipHint label="发送" shortcut="Enter" />
                </button>
              )}
            </div>
          </div>
        </form>

        {/* 灰条在白卡下方（被白卡下沿叠压）：选择项目 / 默认权限。不设 z-index/层叠上下文，弹层才能盖过白卡 */}
        <div className="relative -mt-2.5 mx-auto flex w-[94%] items-center gap-4 rounded-b-[16px] bg-[#f3f2ef] px-4 pb-2.5 pt-4">
          <button
            type="button"
            onClick={() => void pickFolder()}
            className="group relative flex max-w-[55%] select-none items-center gap-1.5 text-xs text-ink-muted transition-colors duration-150 hover:text-ink"
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5 shrink-0" aria-hidden="true">
              <path d="M2 4.5a1 1 0 0 1 1-1h3L7.5 5H13a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1z" />
            </svg>
            <span className="truncate">{projectName || "选择项目"}</span>
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3" aria-hidden="true">
              <path d="M4 6l4 4 4-4" />
            </svg>
            <TooltipHint label="选择本地文件夹作为项目" />
          </button>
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
                        className="flex w-full items-start gap-2 rounded-control px-2 py-1.5 text-left text-[14px] leading-5 text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
                      >
                        <ApprovalIcon
                          name={option.icon}
                          className={`mt-0.5 h-[15px] w-[15px] shrink-0 ${option.warn ? "text-[#b45309]" : "text-ink"}`}
                        />
                        <span className="min-w-0 flex-1">
                          <span className="block">{option.label}</span>
                          <span className="mt-0.5 block text-[13px] leading-[1.55] text-ink-muted">
                            {option.desc}
                          </span>
                        </span>
                        {option.exp ? (
                          <span className="rounded-[4px] bg-[#eceae6] px-1 py-0.5 text-[11px] leading-none text-ink-muted">
                            EXP
                          </span>
                        ) : null}
                        {selected ? (
                          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5 shrink-0 text-ink" aria-hidden="true">
                            <path d="M3.2 8.4l3.1 3.1 6.5-7" />
                          </svg>
                        ) : (
                          <span className="w-3.5" />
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
          {/* 上下文使用情况（CR-359）：灰条最右侧的小环 + 百分比，点击看明细 */}
          <div ref={contextAnchorRef} className="relative ml-auto">
            <button
              type="button"
              onClick={() => {
                if (!contextOpen) {
                  const rect = contextAnchorRef.current?.getBoundingClientRect();
                  // 始终以指示器左缘为起点向右上展开；若会出右边，只向左平移最小距离。
                  // 弹窗基准宽度 340px × 0.8 等比例缩放（CR-390）；偏移按缩放后的视觉宽度计算。
                  setContextPanelOffset(
                    rect
                      ? Math.min(
                          0,
                          window.innerWidth - 16 - 340 * 0.8 - rect.left,
                        )
                      : 0,
                  );
                }
                setContextOpen((value) => !value);
                setApprovalOpen(false);
                setModelOpen(false);
                setQuickOpen(false);
              }}
              aria-label={`上下文使用情况（已用 ${contextPct}%）`}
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
              <span className="font-mono">{contextPct}%</span>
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
                  style={{ left: contextPanelOffset, zoom: 0.8 }}
                  className="absolute bottom-full z-30 mb-2 w-[340px] max-w-[calc(100vw-2rem)] rounded-card border border-line bg-surface p-4 shadow-card"
                >
                  <div className="flex items-baseline justify-between gap-4">
                    <span className="text-sm text-ink">上下文已用</span>
                    <span className="font-mono text-[28px] font-medium leading-none tracking-tight text-ink">
                      {contextPct}%
                    </span>
                  </div>
                  <div className="mt-2.5 flex items-baseline justify-between gap-4">
                    <span className="text-xs text-ink-muted">已用 / 上下文窗口</span>
                    <span className="font-mono text-sm text-ink">
                      {lastUsage ? "" : "~"}
                      {fmtTokens(contextUsed)}
                      <span className="text-ink-muted"> / {fmtTokens(contextWindow)}</span>
                    </span>
                  </div>
                  <p className="mt-1.5 text-xs text-ink-muted">
                    {lastUsage
                      ? "来自最近一次模型调用的服务端 usage"
                      : "估算值（未获得服务端 usage）"}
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
                          {lastUsage ? "" : "~"}
                          {fmtTokens(row.tokens)}
                        </span>
                      </div>
                    ))}
                    <div className="flex items-center gap-2.5 border-t border-line pt-2 text-xs text-ink-muted">
                      <span className="h-2.5 w-2.5 shrink-0 rounded-[4px] bg-[#eceae6]" />
                      <span className="flex-1">剩余空间</span>
                      <span className="shrink-0 font-mono text-xs">
                        {lastUsage ? "" : "~"}
                        {fmtTokens(Math.max(0, contextWindow - contextUsed))}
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
              className="w-full max-w-sm rounded-card border border-line bg-surface p-5 shadow-card"
              onClick={(event) => event.stopPropagation()}
            >
              <h2 className="font-serif text-base text-ink">启用「完全权限」档位？</h2>
              <p className="mt-2 text-xs leading-relaxed text-ink-muted">
                当前版本尚未提供文件、shell 或联网写工具。选择「完全权限」不会解锁任何额外能力：已注册工具仍全部是只读的，并继续通过服务端权限码校验。
              </p>
              <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-ink-muted">
                <li>这个档位会保存为你的服务端运行配置，后续接入写工具时才会生效。</li>
                <li>可随时在底部权限菜单改回「仅可查看」或「工作区内修改」。</li>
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

        <input ref={dirInputRef} type="file" className="hidden" onChange={onDirPicked} />
        <input ref={fileInputRef} type="file" multiple className="hidden" onChange={onFilesPicked} />
      </div>
    );
  }

  if (composerExpanded) {
    return (
      <div className="fixed inset-0 z-50 flex flex-col bg-paper px-4 py-4 sm:px-8 sm:py-6">
        <div className="mx-auto flex min-h-0 w-full max-w-[1100px] flex-1 flex-col">
          <div className="mb-3 flex shrink-0 items-center justify-between gap-3">
            <span className="text-sm text-ink">全屏编辑</span>
            <span className="text-xs text-ink-muted">Esc 收起</span>
          </div>
          {composer("flex min-h-0 flex-1 flex-col")}
        </div>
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

  return (
    <AppShell active="chat">
      <div className="mx-auto flex h-[calc(100dvh-96px)] min-h-0 w-full max-w-[760px] flex-col lg:h-[calc(100dvh-92px)]">
        {!started ? (
          <div className="flex min-h-0 flex-1 flex-col items-center justify-center pb-4 pt-2">
            <h1 className="select-none text-center text-[38px] font-medium leading-tight tracking-[-0.01em] text-ink">
              今天我们要创造什么？
            </h1>
          </div>
        ) : (
          <div className="relative flex min-h-0 flex-1">
            <div ref={messagesListRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto py-1 pr-8">
            {messages.map((message) =>
              message.role === "user" ? (
                <div
                  key={message.id}
                  data-message-id={message.id}
                  data-message-role="user"
                  className="flex justify-end"
                >
                  <div className="chat-message-text max-w-[560px] rounded-card bg-accent-weak px-4 py-2 text-sm text-ink">
                    {message.text}
                  </div>
                </div>
              ) : (
                <div
                  key={message.id}
                  className="max-w-[620px] rounded-card border border-line bg-surface px-4 py-3 shadow-card"
                  aria-live="polite"
                >
                  <div className="flex items-center gap-2 select-none text-xs text-ink-muted">
                    <span>IDCA 合规助手</span>
                    {message.streaming ? (
                      <span className="inline-flex items-center gap-1 text-[#3567d2]">
                        <span className="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-current" />
                        正在执行
                      </span>
                    ) : null}
                  </div>
                  {message.trace && message.trace.length > 0 ? (
                    <div className="mt-3 rounded-control border border-line bg-[#faf9f7] px-3 py-2">
                      <div className="select-none text-xs text-ink-muted">执行过程</div>
                      <ol className="mt-2 space-y-2">
                        {message.trace.map((step) =>
                          step.kind === "thinking" ? (
                            <li
                              key={step.id}
                              className="flex gap-2 text-xs leading-relaxed text-ink-muted"
                            >
                              <span className="mt-[7px] h-1.5 w-1.5 shrink-0 rounded-full bg-[#a8a29e]" />
                              <span className="min-w-0">{step.text}</span>
                            </li>
                          ) : (
                            <li key={step.id} className="flex gap-2">
                              <svg
                                viewBox="0 0 16 16"
                                fill="none"
                                stroke="currentColor"
                                strokeWidth="1.4"
                                strokeLinecap="round"
                                strokeLinejoin="round"
                                className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ink-muted"
                                aria-hidden="true"
                              >
                                <path d="M6.2 4.2L2.6 8l3.6 3.8M9.8 4.2L13.4 8l-3.6 3.8" />
                              </svg>
                              <div className="min-w-0">
                                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-ink">
                                  <span>{step.title || step.name}</span>
                                  <span className="font-mono text-ink-muted">{step.name}</span>
                                  <span
                                    className={
                                      step.status === "error"
                                        ? "text-danger"
                                        : step.status === "running"
                                          ? "text-[#3567d2]"
                                          : "text-ink-muted"
                                    }
                                  >
                                    {step.status === "running"
                                      ? "调用中…"
                                      : step.status === "error"
                                        ? "失败"
                                        : "完成"}
                                  </span>
                                </div>
                                {step.input ? (
                                  <div className="mt-0.5 break-all font-mono text-xs text-ink-muted">
                                    {step.input}
                                  </div>
                                ) : null}
                                {step.summary ? (
                                  <div className="mt-0.5 break-words text-xs leading-relaxed text-ink-muted">
                                    {step.summary}
                                  </div>
                                ) : null}
                              </div>
                            </li>
                          ),
                        )}
                      </ol>
                    </div>
                  ) : null}
                  {message.reply?.title ? (
                    <div className="mt-3 font-serif text-base text-ink">
                      {message.reply.title}
                    </div>
                  ) : null}
                  {(message.reply?.body ?? message.text) ? (
                    <p className="chat-message-text mt-1 whitespace-pre-line break-words text-sm leading-relaxed text-ink-muted">
                      {message.reply?.body ?? message.text}
                    </p>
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
                </div>
              ),
            )}
            </div>
            {userMessages.length > 0 ? (
              <div className="group absolute right-4 top-1/2 z-20 hidden -translate-y-1/2 md:block">
                <div
                  role="navigation"
                  aria-label="对话位置导航"
                  className="flex flex-col items-end gap-1.5 py-2"
                >
                  {userMessages.map((message, index) => {
                    const active = activeMessageId === message.id;
                    const label = `跳转到第 ${index + 1} 条提问`;
                    return (
                      <button
                        key={message.id}
                        type="button"
                        onClick={() => jumpToMessage(message.id)}
                        aria-label={label}
                        aria-current={active ? "true" : undefined}
                        title={label}
                        className="flex h-3.5 w-7 items-center justify-end rounded-full px-1"
                      >
                        <span
                          className={`block h-[2px] rounded-full transition-all duration-200 ${
                            active
                              ? "w-5 bg-ink"
                              : "w-2.5 bg-[#d5d1ca] group-hover:bg-[#b6b1a9]"
                          }`}
                        />
                      </button>
                    );
                  })}
                </div>
                <div className="invisible absolute right-full top-1/2 w-[360px] max-w-[calc(100vw-2rem)] -translate-y-1/2 rounded-card border border-line bg-surface p-2 opacity-0 shadow-card transition-[opacity,visibility] duration-150 group-hover:visible group-hover:opacity-100 group-focus-within:visible group-focus-within:opacity-100">
                  <div className="max-h-[340px] overflow-y-auto">
                    {userMessages.map((message, index) => {
                      const active = activeMessageId === message.id;
                      const snippet = message.text.replace(/\s+/g, " ").trim();
                      return (
                        <button
                          key={message.id}
                          type="button"
                          onClick={() => jumpToMessage(message.id)}
                          aria-label={`跳转到第 ${index + 1} 条提问：${snippet.slice(0, 50)}`}
                          aria-current={active ? "true" : undefined}
                          className={`flex w-full items-center gap-3 rounded-control px-3 py-2 text-right transition-colors duration-150 ${
                            active ? "bg-[#f1f0ed]" : "hover:bg-[#f5f5f4]"
                          }`}
                        >
                          <span
                            className={`min-w-0 flex-1 truncate text-[15px] ${
                              active ? "font-semibold text-ink" : "text-ink-muted"
                            }`}
                          >
                            {snippet}
                          </span>
                          <span
                            className={`h-[2px] shrink-0 rounded-full transition-all duration-150 ${
                              active ? "w-5 bg-ink" : "w-2.5 bg-[#d5d1ca]"
                            }`}
                          />
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
            ) : null}
          </div>
        )}
        <div className="shrink-0 pb-1">{composer("")}</div>
      </div>
    </AppShell>
  );
}
