"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import AppShell from "@/components/AppShell";
import { TooltipHint } from "@/components/TooltipHint";
import {
  ApiError,
  optimizePrompt,
  streamAssistantRun,
  type AssistantStreamEvent,
  type AssistantStreamBlock,
  type AssistantToolResult,
} from "@/lib/api";
import { loadChatSessions, upsertChatSession } from "@/lib/docLibrary";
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
};

// 只上送最近若干条消息，单条与总量双截断（服务端还会再校验 30 条 / 16000 字）。
function agentHistory(list: Message[]): { role: "user" | "assistant"; text: string }[] {
  const picked: { role: "user" | "assistant"; text: string }[] = [];
  let total = 0;
  for (let index = list.length - 1; index >= 0 && picked.length < 16; index -= 1) {
    const message = list[index];
    const raw =
      message.role === "user" ? message.text : message.reply?.body || message.text || "";
    const text = raw.trim();
    if (!text) continue;
    const room = 15000 - total;
    if (room <= 0) break;
    const clipped = text.slice(0, Math.min(4000, room));
    picked.unshift({ role: message.role, text: clipped });
    total += clipped.length;
  }
  return picked;
}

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
    desc: "隐私政策 / 协议合规审查",
    prompt:
      "请以合规专员的视角审查一份隐私政策文档，列出高风险条款并逐条说明法律依据和整改建议。",
  },
  {
    name: "法规检索与问答",
    desc: "基于三部法律条文作答",
    prompt: "请依据《个人信息保护法》及相关条文回答问题，并注明法条依据与适用条件：",
  },
  {
    name: "影响评估（DPIA）",
    desc: "个人信息保护影响评估要点",
    prompt: "请梳理一次个人信息保护影响评估（DPIA）需要评估的要点与风险项：",
  },
  {
    name: "数据出境评估",
    desc: "出境路径与义务清单",
    prompt: "请评估以下数据出境场景应走的合规路径（安全评估 / 标准合同备案或认证 / 豁免）：",
  },
  {
    name: "产品合规审查",
    desc: "网站 / App 隐私合规",
    prompt: "请审查以下产品的隐私合规要点（隐私政策、权限索取、第三方共享）：",
  },
];

// 底栏圆钮统一样式（CR-359）：尺寸回调到 30px；默认无背景，悬停加深；选中 / 展开再加深一档
const TOOL_BTN =
  "group relative flex h-[30px] w-[30px] items-center justify-center rounded-full transition-colors duration-150";
const TOOL_BTN_IDLE = "bg-transparent text-ink-muted hover:bg-[#eceae6] hover:text-ink";
const TOOL_BTN_ACTIVE = "bg-[#e2e0db] text-ink";

// 模型选择器（CR-341/349/350）：内置模型 + 倍率，目前只展示国内模型，按首字母 A–Z 分组；「配置自定义模型」使用自己的 API（仅存本机 localStorage）
type ModelOption = { id: string; name: string; rate: string; letter: string };
const MODEL_KEY = "idca.model";
const CUSTOM_MODEL_KEY = "idca.customModel";
const DEFAULT_MODEL_ID = "deepseek-flash";
const MODELS: ModelOption[] = [
  { id: "baichuan-4", name: "Baichuan-4", rate: "0.16x", letter: "B" },
  { id: "deepseek-v4.1", name: "DeepSeek-V4.1", rate: "0.45x", letter: "D" },
  { id: "deepseek-flash", name: "DeepSeek-V4.1-Flash", rate: "0.11x", letter: "D" },
  { id: "deepseek-r2", name: "DeepSeek-R2", rate: "0.55x", letter: "D" },
  { id: "doubao-seed-2.0", name: "Doubao-Seed-2.0", rate: "0.22x", letter: "D" },
  { id: "doubao-seed-2.0-mini", name: "Doubao-Seed-2.0-mini", rate: "0.08x", letter: "D" },
  { id: "glm-5.4", name: "GLM-5.4", rate: "0.69x", letter: "G" },
  { id: "glm-5.3", name: "GLM-5.3", rate: "0.69x", letter: "G" },
  { id: "glm-5.4-air", name: "GLM-5.4-Air", rate: "0.25x", letter: "G" },
  { id: "hy4", name: "Hy4", rate: "0.29x", letter: "H" },
  { id: "hy4-flash", name: "Hy4 flash", rate: "0.00x", letter: "H" },
  { id: "kimi-k2.5", name: "Kimi K2.5", rate: "0.40x", letter: "K" },
  { id: "kimi-k2.5-thinking", name: "Kimi K2.5-Thinking", rate: "0.90x", letter: "K" },
  { id: "longcat-flash", name: "LongCat-Flash", rate: "0.10x", letter: "L" },
  { id: "minimax-m4", name: "MiniMax-M4", rate: "0.35x", letter: "M" },
  { id: "minimax-m4-fast", name: "MiniMax-M4-Highspeed", rate: "0.7x", letter: "M" },
  { id: "minimax-m4-pro", name: "MiniMax-M4-Pro", rate: "0.80x", letter: "M" },
  { id: "mimo-7b", name: "MiMo-7B", rate: "0.06x", letter: "M" },
  { id: "pangu-5", name: "Pangu-5", rate: "0.30x", letter: "P" },
  { id: "qwen3.5-max", name: "Qwen3.5-Max", rate: "0.60x", letter: "Q" },
  { id: "qwen3.5-plus", name: "Qwen3.5-Plus", rate: "0.25x", letter: "Q" },
  { id: "qwen3.5-flash", name: "Qwen3.5-Flash", rate: "0.12x", letter: "Q" },
  { id: "qwen3.5-coder", name: "Qwen3.5-Coder", rate: "0.30x", letter: "Q" },
  { id: "step-3", name: "Step-3", rate: "0.20x", letter: "S" },
  { id: "spark-5.0", name: "Spark-5.0", rate: "0.25x", letter: "S" },
  { id: "skywork-3", name: "Skywork-3", rate: "0.28x", letter: "S" },
  { id: "sensenova-v6", name: "SenseNova-V6", rate: "0.33x", letter: "S" },
  { id: "ernie-5.0", name: "文心 5.0", rate: "0.35x", letter: "W" },
  { id: "xverse-a5", name: "XVERSE-A5", rate: "0.18x", letter: "X" },
  { id: "yi-large", name: "Yi-Large", rate: "0.30x", letter: "Y" },
  { id: "yi-lightning", name: "Yi-Lightning", rate: "0.10x", letter: "Y" },
];

// 底部权限（CR-359）：四档——仅可查看 / 工作区内修改 / 完全权限（需二次确认）/ 自动审查（EXP）
type ApprovalOption = {
  id: "view" | "workspace" | "full" | "auto_review";
  label: string;
  desc: string;
  icon: "view" | "workspace" | "full" | "auto_review";
  warn?: boolean;
  exp?: boolean;
};
const APPROVAL_OPTIONS: ApprovalOption[] = [
  { id: "view", label: "仅可查看", desc: "只能读取与分析内容，不做任何修改", icon: "view" },
  { id: "workspace", label: "工作区内修改", desc: "仅可在当前项目工作区内修改文件", icon: "workspace" },
  {
    id: "full",
    label: "完全权限",
    desc: "可不受限制地访问互联网和你设备上的任何文件",
    icon: "full",
    warn: true,
  },
  {
    id: "auto_review",
    label: "自动审查",
    desc: "每次操作前自动审查，低风险自动放行、高风险请求批准",
    icon: "auto_review",
    exp: true,
  },
];
const PERMISSION_KEY = "idca.permission";

// 快捷操作 · MCP 连接器默认列表（CR-359）：开关状态存本机 localStorage（idca.mcpConnectors）
// 图标（CR-363）：改用各官网正版 favicon / logo，本地打包在 apps/web/public/mcp-logos/（不依赖外链）
const MCP_KEY = "idca.mcpConnectors";
const MCP_CONNECTORS = [
  { id: "pkulaw", name: "北大法宝 · 法律智能检索", logo: "/mcp-logos/pkulaw.png" },
  { id: "qcc", name: "企查查", logo: "/mcp-logos/qcc.png" },
  { id: "huayu", name: "华宇元典法律数据", logo: "/mcp-logos/huayu.png" },
  { id: "ima", name: "ima 知识库", logo: "/mcp-logos/ima.svg" },
  { id: "tencent-docs", name: "腾讯文档", logo: "/mcp-logos/tencent-docs.png" },
  { id: "tencent-meeting", name: "腾讯会议", logo: "/mcp-logos/tencent-meeting.png" },
  { id: "github", name: "GitHub", logo: "/mcp-logos/github.png" },
  { id: "tdx", name: "通达信", logo: "/mcp-logos/tdx.png" },
];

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

// 模型标识（CR-345）：模型选择器收起为与其他按钮同尺寸的圆形，只显示当前模型的几何标识；展开列表才显示名称
function ModelMark({ id, className = "h-4 w-4" }: { id: string; className?: string }) {
  const props = {
    viewBox: "0 0 16 16",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.5,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    className,
    "aria-hidden": true,
  };
  switch (id) {
    case "balanced": // 均衡：天平
      return (
        <svg {...props}>
          <path d="M8 2.5v11M3.5 5h9M3.5 5L1.8 8.8a2 2 0 0 0 3.4 0zM12.5 5l-1.7 3.8a2 2 0 0 0 3.4 0zM6 13.5h4" />
        </svg>
      );
    case "ultimate": // 极致：星芒
      return (
        <svg {...props}>
          <path d="M8 1.8l1.8 3.8 4.2.6-3 3 .7 4.2L8 11.5l-3.7 1.9.7-4.2-3-3 4.2-.6z" />
        </svg>
      );
    case "hy4": // Hy4：H
      return (
        <svg {...props}>
          <path d="M4.2 3v10M11.8 3v10M4.2 8h7.6" />
        </svg>
      );
    case "hy4-flash": // Hy4 flash：闪电
      return (
        <svg {...props}>
          <path d="M9.2 1.6L3.8 9h3.6L6.8 14.4 12.2 7H8.6z" />
        </svg>
      );
    case "deepseek-v4.1":
    case "deepseek-flash":
    case "deepseek-r2": // DeepSeek：浪纹 + 圆点
      return (
        <svg {...props}>
          <path d="M1.8 10.6c2.1-4.1 4.1-4.1 6.2 0s4.1 4.1 6.2 0" />
          <circle cx="11.6" cy="4.6" r="1.3" />
        </svg>
      );
    case "baichuan-4": // 百川：三条竖流
      return (
        <svg {...props}>
          <path d="M5 3.2v9.6M8 4.2v8M11 3.2v9.6" />
        </svg>
      );
    case "qwen3.5-max":
    case "qwen3.5-plus":
    case "qwen3.5-flash":
    case "qwen3.5-coder": // 通义千问：圆环 + 尾钩（Q）
      return (
        <svg {...props}>
          <circle cx="7.5" cy="7.8" r="4.6" />
          <path d="M10.9 11.2l2.7 2.6" />
        </svg>
      );
    case "kimi-k2.5":
    case "kimi-k2.5-thinking": // Kimi：K
      return (
        <svg {...props}>
          <path d="M4.2 2.8v10.4M4.4 8l6.8-5.2M4.4 8l7 5.2" />
        </svg>
      );
    case "doubao-seed-2.0":
    case "doubao-seed-2.0-mini": // 豆包：豆形椭圆
      return (
        <svg {...props}>
          <ellipse cx="8" cy="8" rx="4.9" ry="3.2" transform="rotate(-28 8 8)" />
        </svg>
      );
    case "ernie-5.0": // 文心：文
      return (
        <svg {...props}>
          <path d="M8 2.6v1.6M3.6 5.2h8.8M5.4 7.2l5.2 5.4M10.6 7.2l-5.2 5.4" />
        </svg>
      );
    case "step-3": // Step：阶梯
      return (
        <svg {...props}>
          <path d="M2.8 13h2.6V9.8h2.8V6.6h2.8V3.4h2.2" />
        </svg>
      );
    case "minimax-m4":
    case "minimax-m4-fast":
    case "minimax-m4-pro": // MiniMax：双峰 M（高速版加一条速度线）
      return (
        <svg {...props}>
          <path d="M2.5 12V4.6l2.75 3.6L8 4.6l2.75 3.6L13.5 4.6V12" />
          {id === "minimax-m4-fast" ? <path d="M3 14h10" /> : null}
        </svg>
      );
    case "glm-5.4":
    case "glm-5.3":
    case "glm-5.4-air": // GLM：Z
      return (
        <svg {...props}>
          <path d="M3.8 3.4h8.4L3.8 12.6h8.4" />
        </svg>
      );
    case "longcat-flash": // 美团 LongCat：猫头轮廓
      return (
        <svg {...props}>
          <path d="M3.6 6.4L4.4 3l3.1 2.2h1L11.6 3l.8 3.4v2.9a4.1 4.1 0 0 1-4.1 4.1h-.6A4.1 4.1 0 0 1 3.6 9.3z" />
          <path d="M6.4 8.4v.2M9.6 8.4v.2" />
        </svg>
      );
    case "mimo-7b": // 小米 MiMo：芯片
      return (
        <svg {...props}>
          <rect x="4.2" y="4.2" width="7.6" height="7.6" rx="1.6" />
          <path d="M8 2.2v2M8 11.8v2M2.2 8h2M11.8 8h2" />
        </svg>
      );
    case "pangu-5": // 华为盘古：P
      return (
        <svg {...props}>
          <path d="M5 13V3.4h3.1a2.5 2.5 0 0 1 0 5H5" />
        </svg>
      );
    case "spark-5.0": // 讯飞星火：四角星
      return (
        <svg {...props}>
          <path d="M8 2l1.4 4.6L14 8l-4.6 1.4L8 14l-1.4-4.6L2 8l4.6-1.4z" />
        </svg>
      );
    case "skywork-3": // 天工：云
      return (
        <svg {...props}>
          <path d="M3.2 11.6h8.4a2.2 2.2 0 0 0 .3-4.4 4 4 0 0 0-7.6-1A2.6 2.6 0 0 0 3.2 11.6z" />
        </svg>
      );
    case "sensenova-v6": // 商汤日日新：太阳
      return (
        <svg {...props}>
          <circle cx="8" cy="8" r="2.2" />
          <path d="M8 2.4v1.6M8 12v1.6M2.4 8h1.6M12 8h1.6M4.2 4.2l1.1 1.1M10.7 10.7l1.1 1.1M11.8 4.2l-1.1 1.1M5.3 10.7l-1.1 1.1" />
        </svg>
      );
    case "xverse-a5": // 元象 XVERSE：X
      return (
        <svg {...props}>
          <path d="M3.6 3.2l8.8 9.6M12.4 3.2l-8.8 9.6" />
        </svg>
      );
    case "yi-large":
    case "yi-lightning": // 零一万物 Yi：Y
      return (
        <svg {...props}>
          <path d="M3.6 3L8 8.2 12.4 3M8 8.2V13" />
        </svg>
      );
    default: // 自定义模型：滑杆
      return (
        <svg {...props}>
          <path d="M2.5 5.2h11M2.5 10.8h11" />
          <circle cx="6" cy="5.2" r="1.6" />
          <circle cx="10" cy="10.8" r="1.6" />
        </svg>
      );
  }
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

  // 对话历史本地持久化（CR-364）：文档库点击「历史对话」经 ?session=<id> 恢复该会话
  useEffect(() => {
    try {
      const sid = new URLSearchParams(window.location.search).get("session");
      if (!sid) return;
      const session = loadChatSessions().find((item) => item.id === sid);
      if (!session) return;
      const restored = session.messages as unknown as Message[];
      setSessionId(session.id);
      setMessages(restored);
      seq.current = Math.max(1, ...restored.map((message) => message.id || 0)) + 1;
    } catch {
      // 本机存储不可用时忽略
    }
  }, []);
  // 流式结束后统一把完整消息（含执行过程）写入本机会话；流式中的半成品不落盘。
  useEffect(() => {
    if (!sessionId || messages.length === 0) return;
    if (messages.some((message) => message.streaming)) return;
    const firstUser = messages.find((message) => message.role === "user");
    upsertChatSession({
      id: sessionId,
      title: (firstUser?.text || "新对话").slice(0, 28),
      updatedAt: Date.now(),
      messages,
    });
  }, [messages, sessionId]);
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
  const [contextAlignLeft, setContextAlignLeft] = useState(false);
  const contextAnchorRef = useRef<HTMLDivElement | null>(null);
  const [fullConfirmOpen, setFullConfirmOpen] = useState(false);
  const [composerExpanded, setComposerExpanded] = useState(false);
  const [inputOverflow, setInputOverflow] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const messagesListRef = useRef<HTMLDivElement | null>(null);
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

  function toggleConnector(id: string) {
    setConnectors((prev) => {
      const next = { ...prev, [id]: !(prev[id] !== false) };
      try {
        window.localStorage.setItem(MCP_KEY, JSON.stringify(next));
      } catch {
        // 本机存储不可用时忽略
      }
      return next;
    });
  }

  function savePermission(id: ApprovalOption["id"]) {
    try {
      window.localStorage.setItem(PERMISSION_KEY, id);
    } catch {
      // 本机存储不可用时忽略
    }
  }

  // 选择权限（CR-359）：完全权限需二次确认（弹窗解释后再次确认才生效）
  function chooseApproval(option: ApprovalOption) {
    setApprovalOpen(false);
    if (option.id === "full") {
      setFullConfirmOpen(true);
      return;
    }
    setApproval(option.id);
    savePermission(option.id);
  }

  function confirmFullPermission() {
    setApproval("full");
    savePermission("full");
    setFullConfirmOpen(false);
  }

  // 快捷操作 · 压缩上下文（CR-355）：本地把较早消息折叠为一条摘要，保留最近 2 条原样
  function compressContext() {
    if (streaming) return;
    const keep = messages.slice(-2);
    const dropped = messages.slice(0, Math.max(0, messages.length - 2));
    if (dropped.length === 0) return;
    const excerpt = dropped
      .filter((message) => message.role === "user")
      .map((message) => message.text)
      .join("；")
      .slice(0, 80);
    const summary: Message = {
      id: seq.current++,
      role: "assistant",
      text: "",
      reply: {
        title: "上下文已压缩",
        body:
          `已将前 ${dropped.length} 条消息压缩为上下文摘要` +
          (excerpt ? `：${excerpt}${excerpt.length >= 80 ? "…" : ""}` : "") +
          `；最近 ${keep.length} 条消息保持原样。`,
        actions: [],
      },
    };
    setMessages([summary, ...keep]);
    if (sessionId) {
      const firstUser = [summary, ...keep].find((message) => message.role === "user");
      upsertChatSession({
        id: sessionId,
        title: (firstUser?.text || "新对话").slice(0, 28),
        updatedAt: Date.now(),
        messages: [summary, ...keep],
      });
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
        setEditingModel(false);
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

  const [approval, setApproval] = useState<ApprovalOption["id"]>("workspace");
  const [approvalOpen, setApprovalOpen] = useState(false);

  // 模型选择 + 自定义模型（本地存储）
  const [modelId, setModelId] = useState(DEFAULT_MODEL_ID);
  const [modelOpen, setModelOpen] = useState(false);
  const [editingModel, setEditingModel] = useState(false);
  const [customModel, setCustomModel] = useState<{
    name: string;
    baseUrl: string;
    apiKey: string;
  } | null>(null);
  const [customDraft, setCustomDraft] = useState({ name: "", baseUrl: "", apiKey: "" });

  useEffect(() => {
    try {
      const savedModel = window.localStorage.getItem(MODEL_KEY);
      if (savedModel) setModelId(savedModel);
      const savedCustom = window.localStorage.getItem(CUSTOM_MODEL_KEY);
      if (savedCustom) setCustomModel(JSON.parse(savedCustom));
      const savedPermission = window.localStorage.getItem(PERMISSION_KEY);
      if (savedPermission && APPROVAL_OPTIONS.some((item) => item.id === savedPermission)) {
        setApproval(savedPermission as ApprovalOption["id"]);
      }
      const savedConnectors = window.localStorage.getItem(MCP_KEY);
      if (savedConnectors) setConnectors(JSON.parse(savedConnectors));
    } catch {
      // 本机存储不可用时忽略
    }
  }, []);

  function chooseModel(id: string) {
    setModelId(id);
    try {
      window.localStorage.setItem(MODEL_KEY, id);
    } catch {
      // 忽略
    }
  }

  function saveCustomModel() {
    const draft = {
      name: customDraft.name.trim() || "自定义模型",
      baseUrl: customDraft.baseUrl.trim(),
      apiKey: customDraft.apiKey.trim(),
    };
    setCustomModel(draft);
    setModelId("custom");
    try {
      window.localStorage.setItem(CUSTOM_MODEL_KEY, JSON.stringify(draft));
      window.localStorage.setItem(MODEL_KEY, "custom");
    } catch {
      // 忽略
    }
    setEditingModel(false);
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
    const history = agentHistory([...messages, userMessage]);
    const newSessionId =
      sessionId ?? `s${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    if (!sessionId) setSessionId(newSessionId);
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
      await streamAssistantRun(history, {
        sessionId: newSessionId,
        project: projectName,
        signal: controller.signal,
        onEvent: (event: AssistantStreamEvent) => {
          if (event.type === "assistant") {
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
                updateAssistant((message) => ({
                  ...message,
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
              }));
            } else if (event.reply) {
              const reply = event.reply;
              updateAssistant((message) => ({
                ...message,
                streaming: false,
                text: "",
                reply,
                error: undefined,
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
      if ((error as { name?: string })?.name === "AbortError") return;
      updateAssistant((message) => ({
        ...message,
        streaming: false,
        error: error instanceof ApiError ? error.message : "无法连接助手服务，请稍后重试",
      }));
    } finally {
      if (abortRef.current === controller) abortRef.current = null;
    }
  }

  // Codex 式输入框（CR-341）：白卡在上（输入区 + 底栏 + / 模型选择 / 麦克风 / ↑），灰条在下（选择项目 / 默认权限）
  function composer(extraClass: string) {
    const currentModel =
      modelId === "custom" && customModel
        ? { id: "custom", name: customModel.name || "自定义模型", rate: "自定义" }
        : MODELS.find((item) => item.id === modelId) ??
          MODELS.find((item) => item.id === DEFAULT_MODEL_ID) ??
          MODELS[0];
    const inputCls =
      "mt-1 h-9 w-full border border-line rounded-control bg-paper px-3 text-xs text-ink outline-none focus:border-ink";
    const optimizeActive = Boolean(optimizeToggle && input === optimizeToggle.optimized);
    const optimizeLoading = optimizeStatus === "loading";
    const hasInput = input.trim().length > 0;
    const showExpandToggle = composerExpanded || inputOverflow;
    const currentApproval =
      APPROVAL_OPTIONS.find((option) => option.id === approval) ?? APPROVAL_OPTIONS[1];
    // 上下文使用估算（CR-359）：窗口按 1M tokens；对话消息按字符数 ×0.7 近似
    const enabledConnectors = MCP_CONNECTORS.filter(
      (item) => connectors[item.id] !== false,
    ).length;
    const messageChars = messages.reduce(
      (sum, message) =>
        sum +
        (message.text?.length || 0) +
        (message.reply ? message.reply.title.length + message.reply.body.length : 0),
      0,
    );
    const contextRows = [
      { key: "messages", label: "对话消息", color: "#3b82f6", tokens: Math.round(messageChars * 0.7) },
      { key: "mcp", label: "MCP 工具", color: "#f97316", tokens: enabledConnectors * 380 },
      { key: "tools", label: "工具定义", color: "#10b981", tokens: 9800 },
      { key: "system", label: "系统提示词", color: "#6b7280", tokens: 1900 },
      { key: "skills", label: "技能", color: "#8b5cf6", tokens: 3600 },
    ];
    const contextWindow = 1_000_000;
    const contextUsed = contextRows.reduce((sum, row) => sum + row.tokens, 0);
    const contextPct = Math.min(100, Math.round((contextUsed / contextWindow) * 100));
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
            className={`block w-full resize-none bg-transparent px-4 pb-2 pt-3 text-sm leading-6 text-ink outline-none placeholder:text-ink-muted ${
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
                          <div className="w-56 rounded-card border border-line bg-surface p-1.5 shadow-card">
                            {SKILLS.map((skill) => (
                              <button
                                key={skill.name}
                                type="button"
                                role="menuitem"
                                onClick={() => applySkill(skill.prompt)}
                                className="flex w-full flex-col items-start rounded-control px-2 py-1.5 text-left transition-colors duration-150 hover:bg-[#f1f0ed]"
                              >
                                <span className="text-xs text-ink">{skill.name}</span>
                                <span className="text-[11px] text-ink-muted">{skill.desc}</span>
                              </button>
                            ))}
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
                              {MCP_CONNECTORS.map((item) => {
                                const on = connectors[item.id] !== false;
                                return (
                                  <div key={item.id} className="flex items-center gap-2 rounded-control px-2 py-1.5">
                                    {/* eslint-disable-next-line @next/next/no-img-element */}
                                    <img
                                      src={item.logo}
                                      alt=""
                                      draggable={false}
                                      className="h-5 w-5 shrink-0 rounded-[5px] object-contain"
                                    />
                                    <span className="min-w-0 flex-1 truncate text-xs text-ink">{item.name}</span>
                                    <button
                                      type="button"
                                      role="switch"
                                      aria-checked={on}
                                      aria-label={`${item.name} 连接器`}
                                      onClick={() => toggleConnector(item.id)}
                                      className={`relative h-4 w-7 shrink-0 rounded-full transition-colors duration-150 ${on ? "bg-[#12a37b]" : "bg-[#d6d3cd]"}`}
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
                              onClick={() => setConnectorNote("连接器管理即将开放，敬请期待")}
                              className="flex w-full items-center gap-1.5 rounded-control px-2 py-1 text-left text-[12px] text-ink-muted transition-colors duration-150 hover:bg-[#f1f0ed] hover:text-ink"
                            >
                              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3" aria-hidden="true">
                                <path d="M5 11L11 5M6.5 5H11v4.5" />
                              </svg>
                              管理连接器
                            </button>
                            {connectorNote ? (
                              <p className="px-2 pb-1 pt-0.5 text-[11px] text-ink-muted">{connectorNote}</p>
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
                        <span className="font-mono text-[11px] text-ink-muted">{compressable} 条</span>
                      ) : null}
                    </button>
                  </div>
                </>
              ) : null}
            </div>
            <div className="flex items-center gap-1.5">
              {/* 模型选择器（CR-359）：按钮显示模型 logo + 名称/版本，列表项同样带 logo */}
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
                  <ModelMark id={currentModel.id} className="h-4 w-4 shrink-0" />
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
                        {MODELS.map((item) => (
                          <button
                            key={item.id}
                            type="button"
                            role="option"
                            aria-selected={item.id === modelId}
                            onClick={() => {
                              chooseModel(item.id);
                              setModelOpen(false);
                            }}
                            className={`flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left text-xs transition-colors duration-150 hover:bg-[#f1f0ed] ${
                              item.id === modelId ? "bg-[#f1f0ed]" : ""
                            }`}
                          >
                            <ModelMark id={item.id} className="h-4 w-4 shrink-0 text-ink-muted" />
                            <span className="flex-1 whitespace-nowrap text-ink">{item.name}</span>
                            <span className="font-mono text-xs text-ink-muted">{item.rate}</span>
                            {item.id === modelId ? (
                              <span className="text-xs text-ink">✓</span>
                            ) : (
                              <span className="w-[11px]" />
                            )}
                          </button>
                        ))}
                        {customModel ? (
                          <button
                            type="button"
                            role="option"
                            aria-selected={modelId === "custom"}
                            onClick={() => {
                              chooseModel("custom");
                              setModelOpen(false);
                            }}
                            className={`flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left text-xs transition-colors duration-150 hover:bg-[#f1f0ed] ${
                              modelId === "custom" ? "bg-[#f1f0ed]" : ""
                            }`}
                          >
                            <ModelMark id="custom" className="h-4 w-4 shrink-0 text-ink-muted" />
                            <span className="flex-1 truncate text-ink">
                              {customModel.name || "自定义模型"}
                            </span>
                            <span className="font-mono text-xs text-ink-muted">自定义</span>
                            {modelId === "custom" ? (
                              <span className="text-xs text-ink">✓</span>
                            ) : (
                              <span className="w-[11px]" />
                            )}
                          </button>
                        ) : null}
                      </div>
                      <div className="my-1 border-t border-line" />
                      <button
                        type="button"
                        onClick={() => {
                          setCustomDraft({
                            name: customModel?.name || "",
                            baseUrl: customModel?.baseUrl || "",
                            apiKey: customModel?.apiKey || "",
                          });
                          setEditingModel(true);
                          setModelOpen(false);
                        }}
                        className="flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left text-xs text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
                      >
                        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true">
                          <path d="M11.3 2.5l2.2 2.2-7.6 7.6H3.7v-2.2z" />
                        </svg>
                        配置自定义模型
                      </button>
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
              {/* 发送（CR-355/359/366）：空输入淡蓝，有内容转深蓝；清空后回落淡蓝 */}
              <button
                type="submit"
                disabled={!hasInput || streaming}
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
                  className="absolute bottom-full left-0 z-30 mb-2 w-52 rounded-card border border-line bg-surface p-1.5 shadow-card"
                >
                  {APPROVAL_OPTIONS.map((option) => {
                    const selected = option.id === approval;
                    return (
                      <button
                        key={option.id}
                        type="button"
                        role="option"
                        aria-selected={selected}
                        onClick={() => chooseApproval(option)}
                        className="flex w-full items-center gap-2 rounded-control px-2 py-1.5 text-left text-[13px] text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
                      >
                        <ApprovalIcon
                          name={option.icon}
                          className={`h-4 w-4 shrink-0 ${option.warn ? "text-[#b45309]" : "text-ink"}`}
                        />
                        <span className="flex-1">{option.label}</span>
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
                </div>
              </>
            ) : null}
          </div>
          {/* 上下文使用情况（CR-359）：灰条最右侧的小环 + 百分比，点击看明细 */}
          <div ref={contextAnchorRef} className="relative ml-auto">
            <button
              type="button"
              onClick={() => {
                if (!contextOpen) {
                  const rect = contextAnchorRef.current?.getBoundingClientRect();
                  // 优先在指示器右上方展开（左缘对齐）；右侧空间不足时回落到右对齐
                  setContextAlignLeft(Boolean(rect && rect.left + 256 + 16 <= window.innerWidth));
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
                  className={`absolute bottom-full z-30 mb-2 w-64 max-w-[calc(100vw-2rem)] rounded-card border border-line bg-surface p-3 shadow-card ${
                    contextAlignLeft ? "left-0" : "right-0"
                  }`}
                >
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="text-[13px] text-ink">上下文已用 {contextPct}%</span>
                    <span className="font-mono text-[12px] text-ink-muted">
                      ~{fmtTokens(contextUsed)} / 1M
                    </span>
                  </div>
                  <div className="mt-2 flex h-1.5 w-full overflow-hidden rounded-full bg-[#eceae6]">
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
                  <div className="mt-3 space-y-1.5">
                    {contextRows.map((row) => (
                      <div key={row.key} className="flex items-center gap-2 text-xs text-ink-muted">
                        <span
                          className="h-2 w-2 shrink-0 rounded-[3px]"
                          style={{ backgroundColor: row.color }}
                        />
                        <span className="flex-1">{row.label}</span>
                        <span className="font-mono text-[12px] text-ink-muted">
                          ~{fmtTokens(row.tokens)}
                        </span>
                      </div>
                    ))}
                    <div className="flex items-center gap-2 border-t border-line pt-1.5 text-xs text-ink-muted">
                      <span className="h-2 w-2 shrink-0 rounded-[3px] bg-[#eceae6]" />
                      <span className="flex-1">剩余空间</span>
                      <span className="font-mono text-[12px]">
                        ~{fmtTokens(Math.max(0, contextWindow - contextUsed))}
                      </span>
                    </div>
                  </div>
                </div>
              </>
            ) : null}
          </div>
        </div>

        {editingModel ? (
          <div
            className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 px-4"
            onClick={() => setEditingModel(false)}
          >
            <div
              className="w-full max-w-sm rounded-card border border-line bg-surface p-5 shadow-card"
              onClick={(event) => event.stopPropagation()}
            >
              <h2 className="font-serif text-base text-ink">配置自定义模型</h2>
              <p className="mt-1 text-xs text-ink-muted">
                使用自己的 API：配置只保存在本机浏览器，不会上传服务器。
              </p>
              <div className="mt-3 space-y-2.5">
                <label className="block text-xs text-ink-muted">
                  模型名称
                  <input
                    value={customDraft.name}
                    onChange={(event) =>
                      setCustomDraft({ ...customDraft, name: event.target.value })
                    }
                    placeholder="例如 my-deepseek"
                    className={inputCls}
                  />
                </label>
                <label className="block text-xs text-ink-muted">
                  API Base URL
                  <input
                    value={customDraft.baseUrl}
                    onChange={(event) =>
                      setCustomDraft({ ...customDraft, baseUrl: event.target.value })
                    }
                    placeholder="https://…/v1"
                    className={inputCls}
                  />
                </label>
                <label className="block text-xs text-ink-muted">
                  API Key
                  <input
                    type="password"
                    value={customDraft.apiKey}
                    onChange={(event) =>
                      setCustomDraft({ ...customDraft, apiKey: event.target.value })
                    }
                    placeholder="sk-…"
                    className={inputCls}
                  />
                </label>
              </div>
              <div className="mt-4 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setEditingModel(false)}
                  className="h-9 rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
                >
                  取消
                </button>
                <button
                  type="button"
                  onClick={saveCustomModel}
                  className="h-9 rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90"
                >
                  保存
                </button>
              </div>
            </div>
          </div>
        ) : null}

        {/* 完全权限确认弹窗（CR-359）：解释该模式，需用户再次确认 */}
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
              <h2 className="font-serif text-base text-ink">启用「完全权限」？</h2>
              <p className="mt-2 text-xs leading-relaxed text-ink-muted">
                完全权限模式下，IDCA 助手可不受限制地访问互联网以及你设备上的任何文件，可能修改或删除重要文件、向外部发送数据，期间不会逐项向你请求批准。
              </p>
              <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-ink-muted">
                <li>仅在你完全信任当前任务与工作环境时启用。</li>
                <li>可随时在底部权限菜单改回「工作区内修改」或「仅可查看」。</li>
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

  return (
    <AppShell active="chat">
      <div className="mx-auto flex h-[calc(100dvh-96px)] min-h-0 w-full max-w-[760px] flex-col lg:h-[calc(100dvh-56px)]">
        {!started ? (
          <div className="flex min-h-0 flex-1 flex-col items-center justify-center pb-4 pt-2">
            <h1 className="select-none text-center text-[28px] font-medium leading-tight text-ink">
              今天我们要创造什么？
            </h1>
          </div>
        ) : (
          <div ref={messagesListRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto py-1 pr-1">
            {messages.map((message) =>
              message.role === "user" ? (
                <div key={message.id} className="flex justify-end">
                  <div className="max-w-[560px] rounded-card bg-accent-weak px-4 py-2 text-sm text-ink">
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
                    <p className="mt-1 whitespace-pre-line break-words text-sm leading-relaxed text-ink-muted">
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
        )}
        <div className="shrink-0 pb-1">{composer("")}</div>
      </div>
    </AppShell>
  );
}
