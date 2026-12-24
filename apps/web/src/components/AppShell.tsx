"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";

// SSR 环境退回 useEffect；浏览器端在首帧绘制前应用本地侧栏/偏好状态，避免开机晃动。
const useIsomorphicLayoutEffect =
  typeof window !== "undefined" ? useLayoutEffect : useEffect;

import AccountSettings from "@/components/AccountSettings";
import {
  NEW_PROJECT_EVENT,
  PROJECT_REGISTERED_EVENT,
  requestNewChat,
  requestOpenSession,
  requestSelectProject,
} from "@/lib/chatLifecycle";
import type { RegisteredProjectDetail } from "@/lib/chatLifecycle";
import { OPEN_MODEL_SETTINGS_EVENT } from "@/lib/settingsLifecycle";
import TopBar from "@/components/TopBar";
import {
  ApiError,
  clearSession,
  deleteAssistantSession,
  ensureAssistantProjectFolder,
  fetchMe,
  getMyQuota,
  getUiPreferences,
  getUser,
  listAssistantSessions,
  logout as signOut,
  renameAssistantProjectFolder,
} from "@/lib/api";
import {
  applyCachedUiPreferences,
  applyUiPreferences,
} from "@/lib/uiPreferences";
import { requestHideToTray, requestProgramClose } from "@/lib/programLifecycle";
import type { AccountQuota, User } from "@/lib/types";
import type { AssistantSessionSummary } from "@/lib/api";

// Codex 式侧边栏（CR-332）：顶部「对话」+「新建任务」，下部「项目」模块与「历史对话」，账号固定在左下角。
const MODULES = [
  { key: "workbench", label: "文档审查", href: "/workbench", icon: "file" },
  { key: "law", label: "法规检索", href: "/law", icon: "book" },
  { key: "dpia", label: "影响评估", href: "/dpia", icon: "clipboard" },
  { key: "product-review", label: "产品审查", href: "/product-review", icon: "globe" },
  { key: "cross-border", label: "数据出境", href: "/cross-border", icon: "send" },
  { key: "incidents", label: "安全事件", href: "/incidents", icon: "alert" },
  { key: "remediation", label: "整改闭环", href: "/remediation", icon: "check" },
  { key: "deliveries", label: "通知投递", href: "/deliveries", icon: "inbox" },
  { key: "assets", label: "数据资产", href: "/assets", icon: "db" },
  { key: "audit", label: "审计日志", href: "/audit", icon: "list" },
] as const;

const WORKFLOW_KEYS = [
  "dpia",
  "product-review",
  "cross-border",
  "incidents",
  "remediation",
  "deliveries",
];

const ASSET_ROLES = ["platform_admin", "tenant_admin", "steward", "auditor"];
const WORKFLOW_ROLES = ["platform_admin", "tenant_admin", "reviewer", "auditor", "submitter"];
const LAW_ROLES = ["platform_admin", "tenant_admin", "reviewer", "auditor"];

const PROJECT_STORAGE_KEY = "idca.projects.v1";
const HIDDEN_PROJECTS_STORAGE_KEY = "idca.projectsHidden.v1";
const SIDEBAR_WIDTH_STORAGE_KEY = "idca.sidebarWidth";
const SIDEBAR_DEFAULT_WIDTH = 248;
const SIDEBAR_MIN_WIDTH = 200;
const SIDEBAR_MAX_WIDTH = 420;
const SIDEBAR_COLLAPSE_THRESHOLD = 36;
const PROJECT_ORDER_KEY = "idca.projectOrder.v1";
const PROJECT_PINS_KEY = "idca.projectPins.v1";
const SESSION_ORDER_KEY = "idca.sessionOrder.v1";
const SESSION_PINS_KEY = "idca.sessionPins.v1";
const WORKBENCH_ORDER_KEY = "idca.workbenchOrder.v1";
const WORKBENCH_PINS_KEY = "idca.workbenchPins.v1";
const WORKBENCH_HIDDEN_KEY = "idca.workbenchHidden.v1";
const PROJECT_RENAMES_KEY = "idca.projectRenames.v1";
const SESSION_TITLES_KEY = "idca.sessionTitles.v1";
const SESSION_UNREAD_KEY = "idca.sessionUnread.v1";
const PROJECT_UNREAD_KEY = "idca.projectUnread.v1";
const SESSION_ARCHIVED_KEY = "idca.sessionArchived.v1";
const PROJECT_ARCHIVED_KEY = "idca.projectArchived.v1";
const COLLAPSED_PROJECTS_KEY = "idca.collapsedProjects.v1";

function readStringList(key: string): string[] {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is string => typeof item === "string" && item.trim().length > 0,
    );
  } catch {
    return [];
  }
}

function persistStringList(key: string, values: string[]): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(values));
  } catch {
    // 本机存储不可用时仅当前页面生效
  }
}

function readStringRecord(key: string): Record<string, string> {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return {};
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    const record: Record<string, string> = {};
    for (const [name, value] of Object.entries(parsed)) {
      if (typeof value === "string") record[name] = value;
    }
    return record;
  } catch {
    return {};
  }
}

function persistStringRecord(key: string, values: Record<string, string>): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(values));
  } catch {
    // 本机存储不可用时仅当前页面生效
  }
}

function readStoredProjects(): string[] {
  try {
    const raw = window.localStorage.getItem(PROJECT_STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is string => typeof item === "string" && item.trim().length > 0,
    );
  } catch {
    return [];
  }
}

function persistStoredProjects(names: string[]): void {
  try {
    window.localStorage.setItem(PROJECT_STORAGE_KEY, JSON.stringify(names));
  } catch {
    // 本机存储不可用时仅当前页面生效
  }
}

function readHiddenProjects(): string[] {
  try {
    const raw = window.localStorage.getItem(HIDDEN_PROJECTS_STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is string => typeof item === "string" && item.trim().length > 0)
      .map((item) => item.trim().toLocaleLowerCase());
  } catch {
    return [];
  }
}

function persistHiddenProjects(names: string[]): void {
  try {
    window.localStorage.setItem(HIDDEN_PROJECTS_STORAGE_KEY, JSON.stringify(names));
  } catch {
    // 本机存储不可用时仅当前页面生效
  }
}

// CR-398：AppShell 目前由各页面独立挂载，路由切换会重建整个侧栏。
// 用一个模块级快照保留跨页面的侧栏数据/宽度/滚动位置，避免重建时模块项、最近对话
// 逐个补回造成的闪现与跳动；登录/退出时按 user.id 隔离，换账号不会复用旧数据。
type SidebarMemory = {
  userId: string | null;
  user: User | null;
  quota: AccountQuota | null;
  recentSessions: AssistantSessionSummary[];
  storedProjects: string[];
  hiddenProjects: string[];
  sidebarCollapsed: boolean | null;
  sidebarWidth: number | null;
  recentOpen: boolean | null;
  workbenchOpen: boolean | null;
  activeProject: string | null;
  scrollTop: number;
};

const sidebarMemory: SidebarMemory = {
  userId: null,
  user: null,
  quota: null,
  recentSessions: [],
  storedProjects: [],
  hiddenProjects: [],
  sidebarCollapsed: null,
  sidebarWidth: null,
  recentOpen: null,
  workbenchOpen: null,
  activeProject: null,
  scrollTop: 0,
};

function sidebarMemoryUser(): User | null {
  try {
    const current = getUser();
    // 正常登录会把 user 写入 localStorage；若页面由测试/嵌入环境直接调登录接口，
    // 同一 SPA 会话内仍可用内存快照（logout 会清空，换账号时 id 不一致则不复用）。
    if (
      sidebarMemory.userId &&
      (!current || current.id === sidebarMemory.userId)
    ) {
      return sidebarMemory.user ?? current;
    }
  } catch {
    // localStorage 不可用时视作无缓存
  }
  return null;
}

function cachedForSidebarUser<T>(value: T, fallback: T): T {
  return sidebarMemoryUser() ? value : fallback;
}

function resetSidebarMemory(): void {
  sidebarMemory.userId = null;
  sidebarMemory.user = null;
  sidebarMemory.quota = null;
  sidebarMemory.recentSessions = [];
  sidebarMemory.storedProjects = [];
  sidebarMemory.hiddenProjects = [];
  sidebarMemory.recentOpen = null;
  sidebarMemory.workbenchOpen = null;
  sidebarMemory.activeProject = null;
  sidebarMemory.scrollTop = 0;
}

function orderWithPins<T>(
  items: T[],
  getId: (item: T) => string,
  order: string[],
  pins: string[],
): T[] {
  const orderIndex = new Map(order.map((id, index) => [id, index]));
  const pinIndex = new Map(pins.map((id, index) => [id, index]));
  const originalIndex = new Map(items.map((item, index) => [getId(item), index]));
  return [...items].sort((a, b) => {
    const aid = getId(a);
    const bid = getId(b);
    const ap = pinIndex.get(aid);
    const bp = pinIndex.get(bid);
    if (ap !== undefined || bp !== undefined) {
      if (ap === undefined) return 1;
      if (bp === undefined) return -1;
      if (ap !== bp) return ap - bp;
    }
    const ao = orderIndex.get(aid);
    const bo = orderIndex.get(bid);
    if (ao !== undefined || bo !== undefined) {
      if (ao === undefined) return 1;
      if (bo === undefined) return -1;
      if (ao !== bo) return ao - bo;
    }
    return (originalIndex.get(aid) ?? 0) - (originalIndex.get(bid) ?? 0);
  });
}

function PinIcon({ filled = false }: { filled?: boolean }) {
  return (
    <svg
      viewBox="0 0 16 16"
      fill={filled ? "currentColor" : "none"}
      stroke="currentColor"
      strokeWidth="1.3"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="h-3 w-3"
      aria-hidden="true"
    >
      <path d="M9.7 2.2l4.1 4.1-1.8.4-2.7 2.7.4 2.4-1 1-3-3-2.3 2.3-.7-.7 2.3-2.3-3-3 1-1 2.4.4 2.7-2.7z" />
    </svg>
  );
}

function formatRelativeTime(value: string | null | undefined): string {
  if (!value) return "";
  const timestamp = Date.parse(value);
  if (!Number.isFinite(timestamp)) return "";
  const diff = Math.max(0, Date.now() - timestamp);
  const minutes = Math.floor(diff / 60_000);
  if (minutes < 1) return "刚刚";
  if (minutes < 60) return `${minutes}分钟`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}小时`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}天`;
  const months = Math.floor(days / 30);
  if (months < 12) return `${months}个月`;
  return `${Math.floor(months / 12)}年`;
}

function moveId(list: string[], source: string, target: string): string[] {
  if (source === target) return list;
  const from = list.indexOf(source);
  if (from < 0) return list;
  const next = [...list];
  next.splice(from, 1);
  const to = next.indexOf(target);
  if (to < 0) return list;
  next.splice(to, 0, source);
  return next;
}

function Icon({
  name,
  className = "h-4 w-4",
  strokeWidth = 1.4,
}: {
  name: string;
  className?: string;
  strokeWidth?: number;
}) {
  const body: Record<string, React.ReactNode> = {
    chat: <path d="M3 4.5h10v7H8l-3.5 2.5v-2.5H3z" />,
    workbench: (
      <>
        <rect x="2.5" y="2.5" width="4.5" height="4.5" rx="1" />
        <rect x="9" y="2.5" width="4.5" height="4.5" rx="1" />
        <rect x="2.5" y="9" width="4.5" height="4.5" rx="1" />
        <rect x="9" y="9" width="4.5" height="4.5" rx="1" />
      </>
    ),
    library: (
      <>
        <path d="M2.5 4.3a1 1 0 0 1 1-1h2.3l1.3 1.3h5.4a1 1 0 0 1 1 1v6.1a1 1 0 0 1-1 1h-9a1 1 0 0 1-1-1z" />
        <path d="M5.6 7.4h4.8M5.6 9.8h3.2" />
      </>
    ),
    knowledge: (
      <>
        <rect x="3" y="2.8" width="10" height="10.4" rx="1.7" />
        <path d="M6 2.8v10.4M8.3 6h2.7M8.3 8.4h2.7M8.3 10.8h1.6" />
      </>
    ),
    plugins: (
      <>
        <path d="M6.2 3.2a1.4 1.4 0 0 1 2.8 0v.8h2.1a1 1 0 0 1 1 1v2.1h.7a1.4 1.4 0 0 1 0 2.8h-.7v2.1a1 1 0 0 1-1 1H8.9v-.8a1.4 1.4 0 0 0-2.8 0v.8H4.2a1 1 0 0 1-1-1V9.9h.8a1.4 1.4 0 0 0 0-2.8h-.8V5a1 1 0 0 1 1-1h2z" />
      </>
    ),
    palette: (
      <>
        <circle cx="8" cy="8" r="5.5" />
        <circle cx="6" cy="6.6" r="0.8" fill="currentColor" stroke="none" />
        <circle cx="9.8" cy="6.4" r="0.8" fill="currentColor" stroke="none" />
        <circle cx="6.4" cy="9.6" r="0.8" fill="currentColor" stroke="none" />
      </>
    ),
    file: (
      <>
        <path d="M4 2.5h5.5L12.5 5.5v8H4z" />
        <path d="M9.5 2.5v3h3M6 8.5h4.5M6 11h3" />
      </>
    ),
    compose: (
      <>
        <path d="M8.5 3.5h-4a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1v-4" />
        <path d="M11.8 2.4l1.8 1.8-5.3 5.3H6.5V7.7z" />
      </>
    ),
    book: (
      <>
        <path d="M3.5 3.5h4a2 2 0 0 1 2 2v7a2 2 0 0 0-2-2h-4z" />
        <path d="M12.5 3.5h-1a2 2 0 0 0-2 2v7a2 2 0 0 1 2-2h1z" />
      </>
    ),
    clipboard: (
      <>
        <rect x="3.5" y="4" width="9" height="9.5" rx="1.5" />
        <path d="M6 4V3h4v1M5.5 7.5h5M5.5 10h3.5" />
      </>
    ),
    globe: (
      <>
        <circle cx="8" cy="8" r="5.5" />
        <path d="M2.5 8h11M8 2.5c-3 3-3 8 0 11M8 2.5c3 3 3 8 0 11" />
      </>
    ),
    send: <path d="M2.5 8l11-5-3.5 10-2-3.8z" />,
    alert: (
      <>
        <path d="M8 2.8l5.6 10H2.4z" />
        <path d="M8 6.5v2.5M8 10.8v.4" />
      </>
    ),
    check: (
      <>
        <rect x="3" y="3" width="10" height="10" rx="2" />
        <path d="M5.5 8l2 2 3.5-4" />
      </>
    ),
    inbox: (
      <>
        <path d="M2.5 9.5h3l1 1.5h3l1-1.5h3" />
        <path d="M3.5 9.5L5 3.5h6l1.5 6v3H3.5z" />
      </>
    ),
    db: (
      <>
        <ellipse cx="8" cy="4" rx="4.5" ry="1.8" />
        <path d="M3.5 4v8c0 1 2 1.8 4.5 1.8s4.5-.8 4.5-1.8V4M3.5 8c0 1 2 1.8 4.5 1.8s4.5-.8 4.5-1.8" />
      </>
    ),
    list: <path d="M5.5 4.5h8M5.5 8h8M5.5 11.5h8M2.7 4.5h.1M2.7 8h.1M2.7 11.5h.1" />,
    user: (
      <>
        <circle cx="8" cy="5.5" r="2.5" />
        <path d="M3 13.5c0-2.5 2.2-4 5-4s5 1.5 5 4" />
      </>
    ),
    users: (
      <>
        <circle cx="6" cy="5.5" r="2" />
        <path d="M2.5 13c0-2 1.6-3.5 3.5-3.5S9.5 11 9.5 13" />
        <circle cx="11" cy="5.5" r="1.5" />
        <path d="M10.5 9.6c1.5.2 3 1.2 3 3.4" />
      </>
    ),
    settings: (
      <>
        <circle cx="8" cy="8" r="2.2" />
        <path d="M8 1.8v1.6M8 12.6v1.6M1.8 8h1.6M12.6 8h1.6M3.6 3.6l1.1 1.1M11.3 11.3l1.1 1.1M12.4 3.6l-1.1 1.1M4.7 11.3l-1.1 1.1" />
      </>
    ),
    key: (
      <>
        <circle cx="5.5" cy="9.5" r="2.5" />
        <path d="M7.3 7.7L12.5 2.5M10.5 4.5l1.8 1.8" />
      </>
    ),
    dots: (
      <>
        <circle cx="3.5" cy="8" r="0.8" fill="currentColor" stroke="none" />
        <circle cx="8" cy="8" r="0.8" fill="currentColor" stroke="none" />
        <circle cx="12.5" cy="8" r="0.8" fill="currentColor" stroke="none" />
      </>
    ),
  };
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
    >
      {body[name] ?? <circle cx="8" cy="8" r="4" />}
    </svg>
  );
}

function SideRow({
  href,
  label,
  icon,
  active,
  muted = false,
  disableHover = false,
  onClick,
}: {
  href: string;
  label: string;
  icon: string;
  active: boolean;
  muted?: boolean;
  disableHover?: boolean;
  onClick?: () => void;
}) {
  return (
    <Link
      href={href}
      onClick={onClick}
      className={`flex items-center gap-2 rounded-control px-2.5 py-1 font-serif text-[13px] transition-colors duration-150 ${
        active
          ? "bg-side-active font-bold text-ink"
          : muted
            ? "text-side-muted hover:bg-side-hover hover:text-side-ink"
            : disableHover
              ? "text-side-ink"
              : "text-side-ink hover:bg-side-hover"
      }`}
    >
      <Icon name={icon} className="relative -top-px h-4 w-4 shrink-0" strokeWidth={1.05} />
      <span className="truncate">{label}</span>
    </Link>
  );
}

function AccountAvatar({
  user,
  displayName,
  className,
}: {
  user: User | null;
  displayName: string;
  className: string;
}) {
  if (user?.avatar) {
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={user.avatar} alt="" className={`${className} shrink-0 rounded-full object-cover`} />;
  }
  return (
    <span
      className={`${className} flex shrink-0 items-center justify-center rounded-full bg-ink/10 text-xs font-medium text-ink`}
    >
      {displayName.trim().slice(0, 1).toUpperCase()}
    </span>
  );
}

// 余额（CR-372）：莫比乌斯环缩回账号行原「额度环」的位置与量级（约 32×18），
// 中心数字是真实的今日剩余优化次数；金色双回环与右下蓝色上下文圆环区分。
function QuotaBalance({ quota }: { quota: AccountQuota | null }) {
  if (!quota || quota.optimize_daily_quota <= 0) return null;
  const limit = quota.optimize_daily_quota;
  const remaining = Math.max(0, quota.optimize_remaining);
  const usedRatio = Math.min(1, Math.max(0, quota.optimize_used_today / limit));
  const remainingRatio = Math.min(1, Math.max(0, remaining / limit));
  const color =
    usedRatio >= 0.9 ? "#ef4444" : usedRatio >= 2 / 3 ? "#f59e0b" : "#3b82f6";
  const status =
    usedRatio >= 0.9 ? "即将用完" : usedRatio >= 2 / 3 ? "额度已过三分之二" : "额度充足";
  const duration = Math.max(0.55, 2.8 - usedRatio * 2.2);
  const lightLength = Math.max(5, Math.round(remainingRatio * 70));
  const infinityPath =
    "M12 12C10 9.33 8 8 6 8a4 4 0 1 0 0 8c2 0 4-1.33 6-4 2 2.67 4 4 6 4a4 4 0 0 0 0-8c-2 0-4 1.33-6 4Z";
  return (
    <span
      className="group relative inline-flex h-6 shrink-0 items-center gap-1 px-1 text-side-ink"
      aria-label={`今日剩余优化额度 ${remaining}/${limit}（${status}）`}
    >
      <svg viewBox="0 0 24 24" className="h-5 w-8 shrink-0 overflow-visible" aria-hidden="true">
        <path
          d={infinityPath}
          fill="none"
          stroke="currentColor"
          strokeOpacity="0.18"
          strokeWidth="2.2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path
          d={infinityPath}
          fill="none"
          stroke={color}
          strokeWidth="2.5"
          strokeLinecap="round"
          strokeLinejoin="round"
          pathLength={100}
          strokeDasharray={`${lightLength} ${100 - lightLength}`}
          className="quota-flow-light"
          style={{ animationDuration: `${duration.toFixed(2)}s`, color }}
        />
      </svg>
      <span className="pointer-events-none absolute right-0 bottom-full z-50 mb-1.5 inline-flex h-5 items-center justify-center whitespace-nowrap rounded-full bg-[#1f1f1f] px-2 text-center text-[10px] leading-none text-white opacity-0 shadow-card transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100">
        今日剩余优化额度 · {status}
      </span>
    </span>
  );
}

function AccountMenu({
  onLogout,
  onOpenAccountSettings,
  onOpenModelUsage,
  className,
}: {
  onLogout: () => void;
  onOpenAccountSettings: () => void;
  onOpenModelUsage: () => void;
  className: string;
}) {
  const item =
    "flex w-full items-center gap-1.5 rounded-control px-2 py-0.5 text-left text-[12px] text-ink transition-colors duration-150 hover:bg-[#f1f0ed]";
  return (
    <div
      role="menu"
      className={`z-40 w-40 rounded-card border border-line bg-surface p-1 shadow-card ${className}`}
    >
      <button type="button" role="menuitem" onClick={onOpenAccountSettings} className={item}>
        <Icon name="user" className="h-3 w-3 text-ink-muted" />
        账号设置
      </button>
      <button type="button" role="menuitem" onClick={onOpenModelUsage} className={item}>
        <Icon name="workbench" className="h-3 w-3 text-ink-muted" />
        模型与用量
      </button>
      <div className="my-1 border-t border-line" />
      <button
        type="button"
        role="menuitem"
        onClick={onLogout}
        className="flex w-full items-center gap-1.5 rounded-control px-2 py-0.5 text-left text-[12px] text-danger transition-colors duration-150 hover:bg-[#f1f0ed]"
      >
        <svg
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.4"
          strokeLinecap="round"
          strokeLinejoin="round"
          className="h-3 w-3 text-ink-muted"
          aria-hidden="true"
        >
          <path d="M6 3.5H3.5v9H6M9 5l2.5 3L9 11M11.5 8H6" />
        </svg>
        退出登录
      </button>
    </div>
  );
}

export default function AppShell({
  active,
  children,
  isNewChat = false,
  bottomTight = false,
  wide = false,
}: {
  active: string;
  children: React.ReactNode;
  isNewChat?: boolean;
  /** 对话页：减少内容区底部留白，让输入栏更贴近窗口底部。 */
  bottomTight?: boolean;
  /** 法律法规库：去掉内层左右 max-width 限制与右侧大留白，让右侧内容延展到近屏幕最右侧。 */
  wide?: boolean;
}) {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(() => sidebarMemoryUser());
  // 侧边栏「项目 / 最近」：会话里的 project 字段 + 本机新建的项目名
  const [recentSessions, setRecentSessions] = useState<AssistantSessionSummary[]>(() =>
    cachedForSidebarUser<AssistantSessionSummary[]>(sidebarMemory.recentSessions, []),
  );
  const ensuredProjectsRef = useRef<Set<string>>(new Set());
  const [projectFolders, setProjectFolders] = useState<Record<string, string>>({});
  const [storedProjects, setStoredProjects] = useState<string[]>(() =>
    cachedForSidebarUser<string[]>(sidebarMemory.storedProjects, []),
  );
  const [hiddenProjects, setHiddenProjects] = useState<string[]>(() =>
    cachedForSidebarUser<string[]>(sidebarMemory.hiddenProjects, []),
  );
  const [recentOpen, setRecentOpen] = useState(() =>
    sidebarMemoryUser() ? (sidebarMemory.recentOpen ?? true) : true,
  );
  const [workbenchOpen, setWorkbenchOpen] = useState(() =>
    sidebarMemoryUser() ? (sidebarMemory.workbenchOpen ?? false) : false,
  );
  const [collapsedProjects, setCollapsedProjects] = useState<string[]>([]);
  const [activeProject, setActiveProject] = useState<string | null>(() =>
    cachedForSidebarUser<string | null>(sidebarMemory.activeProject, null),
  );
  const [newProjectOpen, setNewProjectOpen] = useState(false);
  const [newProjectName, setNewProjectName] = useState("");
  const [newProjectError, setNewProjectError] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<{
    kind: "project" | "session" | "module";
    id: string;
    label: string;
  } | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [projectOrder, setProjectOrder] = useState<string[]>([]);
  const [projectPins, setProjectPins] = useState<string[]>([]);
  const [sessionOrder, setSessionOrder] = useState<string[]>([]);
  const [sessionPins, setSessionPins] = useState<string[]>([]);
  const [moduleOrder, setModuleOrder] = useState<string[]>([]);
  const [modulePins, setModulePins] = useState<string[]>([]);
  const [hiddenModules, setHiddenModules] = useState<string[]>([]);
  const [contextMenu, setContextMenu] = useState<{
    kind: "project" | "session" | "module";
    id: string;
    label: string;
    x: number;
    y: number;
  } | null>(null);
  const [projectRenames, setProjectRenames] = useState<Record<string, string>>({});
  const [sessionTitles, setSessionTitles] = useState<Record<string, string>>({});
  const [sessionUnread, setSessionUnread] = useState<string[]>([]);
  const [projectUnread, setProjectUnread] = useState<string[]>([]);
  const [sessionArchived, setSessionArchived] = useState<string[]>([]);
  const [projectArchived, setProjectArchived] = useState<string[]>([]);
  const [archiveOpen, setArchiveOpen] = useState(false);
  const [renameTarget, setRenameTarget] = useState<{
    kind: "project" | "session";
    id: string;
    label: string;
  } | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [renameError, setRenameError] = useState("");
  const [sidebarNotice, setSidebarNotice] = useState("");
  const sidebarNoticeTimer = useRef<number | null>(null);
  // 账号区（CR-357）：下拉菜单、账号设置弹窗、剩余额度环
  const [accountOpen, setAccountOpen] = useState(false);
  const accountMenuRef = useRef<HTMLDivElement | null>(null);
  const [accountModalOpen, setAccountModalOpen] = useState(false);
  const [accountInitialTab, setAccountInitialTab] = useState<
    "profile" | "personalize" | "models"
  >("profile");
  const [quota, setQuota] = useState<AccountQuota | null>(() =>
    cachedForSidebarUser<AccountQuota | null>(sidebarMemory.quota, null),
  );
  // 侧边栏收起（CR-361）：左上角按钮切换，状态存本机 localStorage
  const [sidebarCollapsed, setSidebarCollapsed] = useState(
    () => sidebarMemory.sidebarCollapsed ?? false,
  );
  // 收起后鼠标靠近窗口最左侧时，侧边栏以浮层方式自动弹出；移出后自动收起。
  const [sidebarPeek, setSidebarPeek] = useState(false);
  const sidebarPeekTimerRef = useRef<number | null>(null);
  const [sidebarLayoutReady, setSidebarLayoutReady] = useState(false);
  // 侧边栏宽度（CR-395）：拖拽右缘调整，宽度存本机 localStorage
  const [sidebarWidth, setSidebarWidth] = useState(
    () => sidebarMemory.sidebarWidth ?? SIDEBAR_DEFAULT_WIDTH,
  );
  const [resizingSidebar, setResizingSidebar] = useState(false);
  const sidebarScrollRef = useRef<HTMLDivElement | null>(null);
  // 用稳定回调在重建的提交阶段恢复滚动位置（早于浏览器绘制，避免先回顶再跳回）。
  const restoreSidebarScroll = useCallback((node: HTMLDivElement | null) => {
    sidebarScrollRef.current = node;
    if (node) node.scrollTop = sidebarMemory.scrollTop;
  }, []);

  // 个人设置中心（CR-384）：主题 / 字号 / 链接方式全站应用；localStorage 只做首屏缓存
  // 在首帧绘制前应用缓存偏好，避免字号/主题在开机后二次变化导致内容晃动。
  useIsomorphicLayoutEffect(() => {
    applyCachedUiPreferences();
    let cancelled = false;
    void getUiPreferences()
      .then((prefs) => {
        if (!cancelled) applyUiPreferences(prefs);
      })
      .catch(() => undefined);
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const onSystemThemeChange = () => applyCachedUiPreferences();
    media.addEventListener?.("change", onSystemThemeChange);
    return () => {
      cancelled = true;
      media.removeEventListener?.("change", onSystemThemeChange);
    };
  }, []);

  useIsomorphicLayoutEffect(() => {
    try {
      const storedCollapsed =
        window.localStorage.getItem("idca.sidebarCollapsed") === "1";
      sidebarMemory.sidebarCollapsed = storedCollapsed;
      setSidebarCollapsed((previous) =>
        previous === storedCollapsed ? previous : storedCollapsed,
      );
      const storedWidth = Number(
        window.localStorage.getItem(SIDEBAR_WIDTH_STORAGE_KEY),
      );
      if (Number.isFinite(storedWidth) && storedWidth > 0) {
        const nextWidth = Math.min(
          SIDEBAR_MAX_WIDTH,
          Math.max(SIDEBAR_MIN_WIDTH, Math.round(storedWidth)),
        );
        sidebarMemory.sidebarWidth = nextWidth;
        setSidebarWidth((previous) => (previous === nextWidth ? previous : nextWidth));
      } else {
        sidebarMemory.sidebarWidth = SIDEBAR_DEFAULT_WIDTH;
      }
    } catch {
      // 本机存储不可用时忽略
    } finally {
      setSidebarLayoutReady(true);
    }
  }, []);

  // 跨页面保留侧栏快照：路由切换导致 AppShell 重建时，首帧即可渲染上一页的
  // 模块列表 / 最近对话 / 宽度 / 滚动位置，不再先空后满。
  useEffect(() => {
    if (!user) return;
    sidebarMemory.user = user;
    sidebarMemory.userId = user.id;
  }, [user]);

  useEffect(() => {
    if (!user) return;
    sidebarMemory.quota = quota;
  }, [quota, user]);

  useEffect(() => {
    if (!user) return;
    sidebarMemory.recentSessions = recentSessions;
  }, [recentSessions, user]);

  useEffect(() => {
    if (!user) return;
    sidebarMemory.storedProjects = storedProjects;
    sidebarMemory.hiddenProjects = hiddenProjects;
  }, [hiddenProjects, storedProjects, user]);

  useEffect(() => {
    if (!user) return;
    sidebarMemory.recentOpen = recentOpen;
    sidebarMemory.workbenchOpen = workbenchOpen;
    sidebarMemory.activeProject = activeProject;
  }, [activeProject, recentOpen, user, workbenchOpen]);

  function toggleSidebar() {
    setSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem("idca.sidebarCollapsed", next ? "1" : "0");
      } catch {
        // 本机存储不可用时忽略
      }
      sidebarMemory.sidebarCollapsed = next;
      return next;
    });
  }

  // CR-447：侧栏收起时不再保留左侧槽位——主内容左移并放大到整窗居中；
  // 展开时恢复侧栏宽度对应的左侧槽位。启动首帧由 layout 内联脚本按缓存状态直接给出，无二次跳动。
  useIsomorphicLayoutEffect(() => {
    document.documentElement.style.setProperty(
      "--sidebar-gutter",
      `${sidebarCollapsed ? 0 : sidebarWidth}px`,
    );
    document.documentElement.dataset.sidebarCollapsed = sidebarCollapsed ? "true" : "false";
  }, [sidebarWidth, sidebarCollapsed]);

  useIsomorphicLayoutEffect(() => {
    document.documentElement.dataset.sidebarResizing = resizingSidebar ? "true" : "false";
  }, [resizingSidebar]);

  useIsomorphicLayoutEffect(() => {
    if (!sidebarLayoutReady) return;
    // 等缓存中的收起状态/宽度真正落到首帧后再启用过渡：两帧后再标记 ready，
    // 避免开机首帧从默认展开态过渡到缓存收起态（页面/输入框先平移再回弹）。
    let firstFrame = 0;
    let secondFrame = 0;
    firstFrame = window.requestAnimationFrame(() => {
      secondFrame = window.requestAnimationFrame(() => {
        document.documentElement.dataset.sidebarReady = "true";
      });
    });
    return () => {
      window.cancelAnimationFrame(firstFrame);
      window.cancelAnimationFrame(secondFrame);
      delete document.documentElement.dataset.sidebarReady;
    };
  }, [sidebarLayoutReady]);

  useEffect(() => {
    if (!sidebarCollapsed) setSidebarPeek(false);
  }, [sidebarCollapsed]);

  useEffect(
    () => () => {
      if (sidebarPeekTimerRef.current) {
        window.clearTimeout(sidebarPeekTimerRef.current);
      }
    },
    [],
  );

  function openSidebarPeek() {
    if (!sidebarCollapsed) return;
    if (sidebarPeekTimerRef.current) {
      window.clearTimeout(sidebarPeekTimerRef.current);
      sidebarPeekTimerRef.current = null;
    }
    setSidebarPeek(true);
  }

  function closeSidebarPeekSoon() {
    if (!sidebarCollapsed) return;
    if (sidebarPeekTimerRef.current) {
      window.clearTimeout(sidebarPeekTimerRef.current);
    }
    sidebarPeekTimerRef.current = window.setTimeout(() => {
      sidebarPeekTimerRef.current = null;
      setSidebarPeek(false);
    }, 180);
  }

  function clampSidebarWidth(value: number): number {
    return Math.min(SIDEBAR_MAX_WIDTH, Math.max(SIDEBAR_MIN_WIDTH, Math.round(value)));
  }

  function persistSidebarWidth(value: number) {
    try {
      window.localStorage.setItem(SIDEBAR_WIDTH_STORAGE_KEY, String(value));
    } catch {
      // 本机存储不可用时忽略
    }
  }

  function applySidebarWidth(value: number) {
    const next = clampSidebarWidth(value);
    sidebarMemory.sidebarWidth = next;
    setSidebarWidth(next);
    persistSidebarWidth(next);
  }

  function startSidebarResize(event: React.PointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = sidebarWidth;
    setResizingSidebar(true);
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    const onMove = (moveEvent: PointerEvent) => {
      const rawWidth = startWidth + (moveEvent.clientX - startX);
      if (rawWidth <= SIDEBAR_COLLAPSE_THRESHOLD) {
        finish();
        setSidebarCollapsed(true);
        sidebarMemory.sidebarCollapsed = true;
        try {
          window.localStorage.setItem("idca.sidebarCollapsed", "1");
        } catch {
          // 本机存储不可用时忽略
        }
        return;
      }
      applySidebarWidth(rawWidth);
    };
    const finish = () => {
      setResizingSidebar(false);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", finish);
      window.removeEventListener("pointercancel", finish);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", finish);
    window.addEventListener("pointercancel", finish);
  }

  function handleSidebarResizeKey(event: React.KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    applySidebarWidth(
      sidebarWidth + (event.key === "ArrowRight" ? 16 : -16),
    );
  }

  // 剩余额度：挂载取一次；优化提示词成功后由对话页派发 idca:quota-updated 刷新
  useEffect(() => {
    let cancelled = false;
    const load = () => {
      void getMyQuota()
        .then((value) => {
          if (!cancelled) setQuota(value);
        })
        .catch(() => undefined);
    };
    load();
    window.addEventListener("idca:quota-updated", load);
    return () => {
      cancelled = true;
      window.removeEventListener("idca:quota-updated", load);
    };
  }, []);

  // 账号设置弹窗：Esc 关闭（头像裁剪弹窗在捕获阶段拦截，不会触发本监听）
  useEffect(() => {
    if (!accountModalOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setAccountModalOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [accountModalOpen]);

  useEffect(() => {
    if (!accountOpen) return;
    const onPointerDown = (event: PointerEvent) => {
      if (
        accountMenuRef.current &&
        !accountMenuRef.current.contains(event.target as Node)
      ) {
        setAccountOpen(false);
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setAccountOpen(false);
    };
    document.addEventListener("pointerdown", onPointerDown, true);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown, true);
      document.removeEventListener("keydown", onKey);
    };
  }, [accountOpen]);

  useEffect(() => {
    const onOpenModelSettings = () => {
      setAccountOpen(false);
      setAccountInitialTab("models");
      setAccountModalOpen(true);
    };
    window.addEventListener(OPEN_MODEL_SETTINGS_EVENT, onOpenModelSettings);
    return () =>
      window.removeEventListener(OPEN_MODEL_SETTINGS_EVENT, onOpenModelSettings);
  }, []);

  useEffect(() => {
    const onNewProject = () => {
      setNewProjectError("");
      setNewProjectName("");
      setNewProjectOpen(true);
    };
    const onProjectRegistered = (event: Event) => {
      const detail = (event as CustomEvent<RegisteredProjectDetail>).detail;
      const name = String(detail?.name || "").trim();
      if (!name) return;
      const key = name.toLocaleLowerCase();
      setActiveProject(name);
      setStoredProjects((previous) => {
        if (previous.some((item) => item.toLocaleLowerCase() === key)) {
          return previous;
        }
        const next = [...previous, name].slice(-30);
        persistStoredProjects(next);
        return next;
      });
      setHiddenProjects((previous) => {
        if (!previous.includes(key)) return previous;
        const next = previous.filter((item) => item !== key);
        persistHiddenProjects(next);
        return next;
      });
      if (detail?.folderPath) {
        setProjectFolders((previous) => ({
          ...previous,
          [`${user?.id ?? ""}:${key}`]: detail.folderPath as string,
        }));
      }
    };
    window.addEventListener(NEW_PROJECT_EVENT, onNewProject);
    window.addEventListener(PROJECT_REGISTERED_EVENT, onProjectRegistered);
    return () => {
      window.removeEventListener(NEW_PROJECT_EVENT, onNewProject);
      window.removeEventListener(PROJECT_REGISTERED_EVENT, onProjectRegistered);
    };
  }, [user?.id]);

  useEffect(() => {
    const cached = getUser();
    const memoryUser = sidebarMemoryUser();
    const knownUser = cached ?? memoryUser;
    if (knownUser) {
      setUser((previous) => (previous?.id === knownUser.id ? previous : knownUser));
    }
    // 本地缓存缺失但 Cookie 仍有效时补一次，避免导航与用户名显示为空
    if (!cached) {
      void fetchMe()
        .then((next) => {
          setUser(next);
          sidebarMemory.user = next;
          sidebarMemory.userId = next.id;
        })
        .catch(() => undefined);
    }
    // 账号设置页保存显示名后，侧栏即时刷新
    const onUserUpdated = () => {
      const next = getUser();
      if (next) {
        setUser(next);
      } else {
        setUser(null);
        resetSidebarMemory();
      }
    };
    window.addEventListener("idca:user-updated", onUserUpdated);
    return () => window.removeEventListener("idca:user-updated", onUserUpdated);
  }, []);

  // 「项目 / 最近」：项目名来自本机新建项目 + 服务端会话的 project 字段；最近 = 最近助手会话
  useEffect(() => {
    setStoredProjects(readStoredProjects());
    setHiddenProjects(readHiddenProjects());
    setProjectOrder(readStringList(PROJECT_ORDER_KEY));
    setProjectPins(readStringList(PROJECT_PINS_KEY));
    setSessionOrder(readStringList(SESSION_ORDER_KEY));
    setSessionPins(readStringList(SESSION_PINS_KEY));
    setModuleOrder(readStringList(WORKBENCH_ORDER_KEY));
    setModulePins(readStringList(WORKBENCH_PINS_KEY));
    setHiddenModules(readStringList(WORKBENCH_HIDDEN_KEY));
    setProjectRenames(readStringRecord(PROJECT_RENAMES_KEY));
    setSessionTitles(readStringRecord(SESSION_TITLES_KEY));
    setSessionUnread(readStringList(SESSION_UNREAD_KEY));
    setProjectUnread(readStringList(PROJECT_UNREAD_KEY));
    setSessionArchived(readStringList(SESSION_ARCHIVED_KEY));
    setProjectArchived(readStringList(PROJECT_ARCHIVED_KEY));
    setCollapsedProjects(readStringList(COLLAPSED_PROJECTS_KEY));
  }, []);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    const load = () => {
      void listAssistantSessions(30, 0)
        .then((page) => {
          if (!cancelled) setRecentSessions(page.items ?? []);
        })
        .catch(() => undefined);
    };
    load();
    window.addEventListener("idca:sessions-updated", load);
    return () => {
      cancelled = true;
      window.removeEventListener("idca:sessions-updated", load);
    };
  }, [user]);

  useEffect(() => {
    if (!newProjectOpen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setNewProjectOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [newProjectOpen]);

  useEffect(() => {
    if (!deleteTarget) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !deleteBusy) {
        setDeleteTarget(null);
        setDeleteError("");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [deleteBusy, deleteTarget]);

  useEffect(() => {
    if (!contextMenu) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setContextMenu(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [contextMenu]);

  useEffect(() => {
    if (!renameTarget) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setRenameTarget(null);
        setRenameError("");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [renameTarget]);

  useEffect(
    () => () => {
      if (sidebarNoticeTimer.current !== null) {
        window.clearTimeout(sidebarNoticeTimer.current);
      }
    },
    [],
  );

  const roles = user?.roles ?? [];
  const canReadAssets =
    Boolean(user?.is_superuser) ||
    roles.some((role) => ASSET_ROLES.includes(role));
  const canAskLaw =
    Boolean(user?.is_superuser) || roles.some((role) => LAW_ROLES.includes(role));
  const canUseWorkflow =
    Boolean(user?.is_superuser) ||
    roles.some((role) => WORKFLOW_ROLES.includes(role));

  const modules = MODULES.filter((item) => {
    if (item.key === "assets") return canReadAssets;
    if (item.key === "law") return canAskLaw;
    if ((WORKFLOW_KEYS as readonly string[]).includes(item.key)) return canUseWorkflow;
    return true;
  });

  const projectDisplay = (rawName: string) => {
    const cleaned = rawName.trim();
    if (!cleaned) return "";
    const renamed = projectRenames[cleaned.toLocaleLowerCase()];
    return (renamed ?? cleaned).trim();
  };
  const sessionProjectKey = (session: AssistantSessionSummary) =>
    projectDisplay(session.project || "").toLocaleLowerCase();
  const sessionDisplayTitle = (session: AssistantSessionSummary) =>
    sessionTitles[session.id]?.trim() || session.title?.trim() || "未命名对话";

  // 默认：项目按本机名册插入顺序（旧→新）+ 会话 project 最早 created_at；
  // 最近按会话 updated_at / created_at 降序（最新活跃在前）。
  const projectNames = useMemo(() => {
    const seen = new Map<string, { name: string; sort: number }>();
    const hidden = new Set(hiddenProjects);
    const displayName = (raw: string) => {
      const cleaned = raw.trim();
      if (!cleaned) return "";
      return (projectRenames[cleaned.toLocaleLowerCase()] ?? cleaned).trim();
    };
    storedProjects.forEach((rawName, index) => {
      const name = displayName(rawName);
      if (name && !hidden.has(name.toLocaleLowerCase())) {
        seen.set(name.toLocaleLowerCase(), { name, sort: index });
      }
    });
    const sessionCreated = new Map<string, number>();
    for (const session of recentSessions) {
      const name = displayName(session.project || "");
      if (!name) continue;
      const key = name.toLocaleLowerCase();
      const created = session.created_at ? Date.parse(session.created_at) : NaN;
      const previous = sessionCreated.get(key);
      if (Number.isFinite(created) && (previous === undefined || created < previous)) {
        sessionCreated.set(key, created);
      }
      if (!hidden.has(key) && !seen.has(key)) {
        seen.set(key, { name, sort: Number.MAX_SAFE_INTEGER });
      }
    }
    return [...seen.entries()]
      .map(([key, entry]) => ({
        name: entry.name,
        sort:
          entry.sort === Number.MAX_SAFE_INTEGER
            ? sessionCreated.get(key) ?? Number.MAX_SAFE_INTEGER
            : entry.sort,
      }))
      .sort((a, b) => a.sort - b.sort || a.name.localeCompare(b.name, "zh-CN"))
      .map((entry) => entry.name);
  }, [hiddenProjects, projectRenames, storedProjects, recentSessions]);

  const orderedProjects = orderWithPins(
    projectNames.filter((name) => !projectArchived.includes(name.toLocaleLowerCase())),
    (name) => name,
    projectOrder,
    projectPins,
  );
  const visibleProjects = orderedProjects;
  const orderedSessions = orderWithPins(
    [...recentSessions]
      .filter(
        (session) =>
          !sessionArchived.includes(session.id) &&
          !projectArchived.includes(sessionProjectKey(session)),
      )
      .sort((a, b) => {
      const aTime = Date.parse(a.updated_at || a.created_at || "");
      const bTime = Date.parse(b.updated_at || b.created_at || "");
      const aValue = Number.isFinite(aTime) ? aTime : Number.MIN_SAFE_INTEGER;
      const bValue = Number.isFinite(bTime) ? bTime : Number.MIN_SAFE_INTEGER;
      return bValue - aValue || a.id.localeCompare(b.id);
    }),
    (session) => session.id,
    sessionOrder,
    sessionPins,
  );
  // 项目下的会话归入各自项目文件夹；「最近」只展示未归属项目的单纯聊天。
  const activeProjectSet = new Set(
    orderedProjects.map((name) => name.toLocaleLowerCase()),
  );
  const visibleRecentSessions = orderedSessions
    .filter((session) => {
      const key = sessionProjectKey(session);
      return !key || !activeProjectSet.has(key);
    })
    .slice(0, 5);
  const projectSessionGroups = new Map<string, AssistantSessionSummary[]>();
  for (const session of orderedSessions) {
    const key = sessionProjectKey(session);
    if (!key) continue;
    const group = projectSessionGroups.get(key);
    if (group) group.push(session);
    else projectSessionGroups.set(key, [session]);
  }
  const archivedProjectNames = projectNames.filter((name) =>
    projectArchived.includes(name.toLocaleLowerCase()),
  );
  const archivedSessionItems = recentSessions.filter(
    (session) =>
      sessionArchived.includes(session.id) &&
      !projectArchived.includes(sessionProjectKey(session)),
  );
  const orderedModules = orderWithPins(
    modules.filter((item) => !hiddenModules.includes(item.key)),
    (item) => item.key,
    moduleOrder,
    modulePins,
  );

  // 已有项目（旧版本或本机重建）也确保有对应的本地文件夹，后端按项目名幂等复用。
  const projectEnsureKey = orderedProjects.join("\u0000");
  useEffect(() => {
    if (!user) return;
    for (const name of orderedProjects) {
      const key = `${user.id}:${name.toLocaleLowerCase()}`;
      if (ensuredProjectsRef.current.has(key)) continue;
      ensuredProjectsRef.current.add(key);
      void ensureAssistantProjectFolder(name)
        .then((folder) => {
          setProjectFolders((previous) => ({
            ...previous,
            [key]:
              folder.kind === "local" && folder.path
                ? folder.path
                : folder.folder_name,
          }));
        })
        .catch(() => {
          ensuredProjectsRef.current.delete(key);
        });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id, projectEnsureKey]);

  const displayName = user?.display_name || user?.email || "账号";

  async function logout() {
    await signOut();
    clearSession();
    resetSidebarMemory();
    router.replace("/login");
  }

  async function createProject() {
    const name = newProjectName.trim().replace(/\s+/g, " ");
    if (!name) {
      setNewProjectError("请输入项目名称");
      return;
    }
    if (name.length > 40) {
      setNewProjectError("项目名称最多 40 个字符");
      return;
    }
    const exists = projectNames.some(
      (item) => item.toLocaleLowerCase() === name.toLocaleLowerCase(),
    );
    if (!exists) {
      try {
        await ensureAssistantProjectFolder(name);
      } catch (error) {
        setNewProjectError(
          error instanceof ApiError ? error.message : "创建本地项目文件夹失败",
        );
        return;
      }
      const next = [...storedProjects, name].slice(-30);
      setStoredProjects(next);
      persistStoredProjects(next);
    }
    const hiddenKey = name.toLocaleLowerCase();
    if (hiddenProjects.includes(hiddenKey)) {
      const nextHidden = hiddenProjects.filter((item) => item !== hiddenKey);
      setHiddenProjects(nextHidden);
      persistHiddenProjects(nextHidden);
    }
    setNewProjectOpen(false);
    setNewProjectName("");
    setNewProjectError("");
    setActiveProject(null);
    window.location.assign(`/?project=${encodeURIComponent(name)}`);
  }

  function selectProject(name: string) {
    setActiveProject(name);
    if (window.location.pathname !== "/") {
      window.location.assign(`/?project=${encodeURIComponent(name)}`);
      return;
    }
    requestNewChat();
    requestSelectProject(name);
    window.history.replaceState(null, "", `/?project=${encodeURIComponent(name)}`);
    void ensureAssistantProjectFolder(name).catch(() => undefined);
  }

  function requestDelete(
    kind: "project" | "session" | "module",
    id: string,
    label: string,
  ) {
    setDeleteError("");
    setDeleteTarget({ kind, id, label });
  }

  async function confirmDelete() {
    if (!deleteTarget || deleteBusy) return;
    setDeleteBusy(true);
    setDeleteError("");
    const target = deleteTarget;
    try {
      if (target.kind === "session") {
        await deleteAssistantSession(target.id);
        setRecentSessions((previous) =>
          previous.filter((session) => session.id !== target.id),
        );
        const nextOrder = sessionOrder.filter((id) => id !== target.id);
        const nextPins = sessionPins.filter((id) => id !== target.id);
        setSessionOrder(nextOrder);
        persistStringList(SESSION_ORDER_KEY, nextOrder);
        setSessionPins(nextPins);
        persistStringList(SESSION_PINS_KEY, nextPins);
        const nextUnread = sessionUnread.filter((id) => id !== target.id);
        const nextArchived = sessionArchived.filter((id) => id !== target.id);
        setSessionUnread(nextUnread);
        persistStringList(SESSION_UNREAD_KEY, nextUnread);
        setSessionArchived(nextArchived);
        persistStringList(SESSION_ARCHIVED_KEY, nextArchived);
        const nextTitles = { ...sessionTitles };
        delete nextTitles[target.id];
        setSessionTitles(nextTitles);
        persistStringRecord(SESSION_TITLES_KEY, nextTitles);
        setDeleteTarget(null);
        if (
          typeof window !== "undefined" &&
          new URLSearchParams(window.location.search).get("session") === target.id
        ) {
          window.location.assign("/");
        }
      } else if (target.kind === "module") {
        const nextHidden = [...new Set([...hiddenModules, target.id])];
        setHiddenModules(nextHidden);
        persistStringList(WORKBENCH_HIDDEN_KEY, nextHidden);
        const nextPins = modulePins.filter((key) => key !== target.id);
        setModulePins(nextPins);
        persistStringList(WORKBENCH_PINS_KEY, nextPins);
        setDeleteTarget(null);
      } else {
        const key = target.id.trim().toLocaleLowerCase();
        const nextStored = storedProjects.filter(
          (name) =>
            (projectRenames[name.trim().toLocaleLowerCase()] ?? name.trim()).toLocaleLowerCase() !==
            key,
        );
        setStoredProjects(nextStored);
        persistStoredProjects(nextStored);
        const nextHidden = [...new Set([...hiddenProjects, key])];
        setHiddenProjects(nextHidden);
        persistHiddenProjects(nextHidden);
        const nextProjectOrder = projectOrder.filter(
          (name) => name.trim().toLocaleLowerCase() !== key,
        );
        const nextProjectPins = projectPins.filter(
          (name) => name.trim().toLocaleLowerCase() !== key,
        );
        setProjectOrder(nextProjectOrder);
        persistStringList(PROJECT_ORDER_KEY, nextProjectOrder);
        setProjectPins(nextProjectPins);
        persistStringList(PROJECT_PINS_KEY, nextProjectPins);
        const nextProjectUnread = projectUnread.filter(
          (name) => name.trim().toLocaleLowerCase() !== key,
        );
        const nextProjectArchived = projectArchived.filter(
          (name) => name.trim().toLocaleLowerCase() !== key,
        );
        setProjectUnread(nextProjectUnread);
        persistStringList(PROJECT_UNREAD_KEY, nextProjectUnread);
        setProjectArchived(nextProjectArchived);
        persistStringList(PROJECT_ARCHIVED_KEY, nextProjectArchived);
        if (activeProject && activeProject.trim().toLocaleLowerCase() === key) {
          setActiveProject(null);
        }
        setDeleteTarget(null);
      }
    } catch (error) {
      setDeleteError(error instanceof ApiError ? error.message : "删除失败，请稍后重试");
    } finally {
      setDeleteBusy(false);
    }
  }

  function togglePinned(kind: "project" | "session" | "module", id: string) {
    if (kind === "project") {
      const next = projectPins.includes(id)
        ? projectPins.filter((item) => item !== id)
        : [id, ...projectPins];
      setProjectPins(next);
      persistStringList(PROJECT_PINS_KEY, next);
    } else if (kind === "session") {
      const next = sessionPins.includes(id)
        ? sessionPins.filter((item) => item !== id)
        : [id, ...sessionPins];
      setSessionPins(next);
      persistStringList(SESSION_PINS_KEY, next);
    } else {
      const next = modulePins.includes(id)
        ? modulePins.filter((item) => item !== id)
        : [id, ...modulePins];
      setModulePins(next);
      persistStringList(WORKBENCH_PINS_KEY, next);
    }
    setContextMenu(null);
  }

  function toggleProjectCollapsed(name: string) {
    const key = name.trim().toLocaleLowerCase();
    setCollapsedProjects((previous) => {
      const next = previous.includes(key)
        ? previous.filter((item) => item !== key)
        : [...previous, key];
      persistStringList(COLLAPSED_PROJECTS_KEY, next);
      return next;
    });
  }

  function reorderItem(
    kind: "project" | "session" | "module",
    source: string,
    target: string,
  ) {
    if (!source || source === target) return;
    if (kind === "project") {
      const next = moveId(orderedProjects, source, target);
      setProjectOrder(next);
      persistStringList(PROJECT_ORDER_KEY, next);
    } else if (kind === "session") {
      const next = moveId(
        orderedSessions.map((session) => session.id),
        source,
        target,
      );
      setSessionOrder(next);
      persistStringList(SESSION_ORDER_KEY, next);
    } else {
      const next = moveId(
        orderedModules.map((item) => item.key),
        source,
        target,
      );
      setModuleOrder(next);
      persistStringList(WORKBENCH_ORDER_KEY, next);
    }
    setContextMenu(null);
  }

  function startSidebarItemDrag(
    kind: "project" | "session" | "module",
    id: string,
  ) {
    return (event: React.DragEvent<HTMLElement>) => {
      event.dataTransfer.setData(
        "application/x-idca-sidebar-item",
        JSON.stringify({ kind, id }),
      );
      event.dataTransfer.effectAllowed = "move";
      setContextMenu(null);
    };
  }

  function allowSidebarItemDrop(event: React.DragEvent<HTMLElement>) {
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
  }

  function dropSidebarItem(
    kind: "project" | "session" | "module",
    target: string,
  ) {
    return (event: React.DragEvent<HTMLElement>) => {
      event.preventDefault();
      try {
        const raw = event.dataTransfer.getData("application/x-idca-sidebar-item");
        const parsed = JSON.parse(raw) as { kind?: string; id?: string };
        if (parsed.kind === kind && typeof parsed.id === "string") {
          reorderItem(kind, parsed.id, target);
        }
      } catch {
        // 忽略非本列表的内部拖拽
      }
    };
  }

  function openSidebarContextMenu(
    event: React.MouseEvent<HTMLElement>,
    kind: "project" | "session" | "module",
    id: string,
    label: string,
  ) {
    event.preventDefault();
    event.stopPropagation();
    setContextMenu({
      kind,
      id,
      label,
      x: Math.min(event.clientX, Math.max(8, window.innerWidth - 176)),
      y: Math.min(event.clientY, Math.max(8, window.innerHeight - 268)),
    });
  }

  function notifySidebar(message: string) {
    setSidebarNotice(message);
    if (sidebarNoticeTimer.current !== null) {
      window.clearTimeout(sidebarNoticeTimer.current);
    }
    sidebarNoticeTimer.current = window.setTimeout(() => {
      setSidebarNotice("");
      sidebarNoticeTimer.current = null;
    }, 2200);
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

  function sidebarItemLink(kind: "project" | "session", id: string): string {
    if (typeof window === "undefined") return "";
    const path =
      kind === "session"
        ? `/?session=${encodeURIComponent(id)}`
        : `/?project=${encodeURIComponent(id)}`;
    return `${window.location.origin}${path}`;
  }

  async function copySidebarItem(
    kind: "project" | "session",
    id: string,
  ) {
    setContextMenu(null);
    const ok = await writeClipboard(sidebarItemLink(kind, id));
    notifySidebar(ok ? "链接已复制" : "复制失败，请检查剪贴板权限");
  }

  async function shareSidebarItem(
    kind: "project" | "session",
    id: string,
    label: string,
  ) {
    setContextMenu(null);
    const url = sidebarItemLink(kind, id);
    const text = `【海晏${kind === "project" ? "项目" : "对话"}】${label}\n${url}`;
    const share = (
      navigator as Navigator & {
        share?: (data: { title?: string; text?: string; url?: string }) => Promise<void>;
      }
    ).share;
    if (share) {
      try {
        await share.call(navigator, { title: label, text, url });
        return;
      } catch (error) {
        if (error instanceof DOMException && error.name === "AbortError") return;
      }
    }
    const ok = await writeClipboard(text);
    notifySidebar(ok ? "分享内容已复制到剪贴板" : "分享失败，请检查剪贴板权限");
  }

  function toggleUnread(kind: "project" | "session", id: string) {
    setContextMenu(null);
    if (kind === "session") {
      const next = sessionUnread.includes(id)
        ? sessionUnread.filter((item) => item !== id)
        : [...sessionUnread, id];
      setSessionUnread(next);
      persistStringList(SESSION_UNREAD_KEY, next);
    } else {
      const key = id.trim().toLocaleLowerCase();
      const next = projectUnread.includes(key)
        ? projectUnread.filter((item) => item !== key)
        : [...projectUnread, key];
      setProjectUnread(next);
      persistStringList(PROJECT_UNREAD_KEY, next);
    }
  }

  function markSessionRead(id: string) {
    if (!sessionUnread.includes(id)) return;
    const next = sessionUnread.filter((item) => item !== id);
    setSessionUnread(next);
    persistStringList(SESSION_UNREAD_KEY, next);
  }

  function toggleArchived(kind: "project" | "session", id: string) {
    setContextMenu(null);
    if (kind === "session") {
      const next = sessionArchived.includes(id)
        ? sessionArchived.filter((item) => item !== id)
        : [...sessionArchived, id];
      setSessionArchived(next);
      persistStringList(SESSION_ARCHIVED_KEY, next);
    } else {
      const key = id.trim().toLocaleLowerCase();
      const next = projectArchived.includes(key)
        ? projectArchived.filter((item) => item !== key)
        : [...projectArchived, key];
      setProjectArchived(next);
      persistStringList(PROJECT_ARCHIVED_KEY, next);
      if (next.includes(key) && activeProject?.trim().toLocaleLowerCase() === key) {
        setActiveProject(null);
      }
    }
  }

  function startRename(kind: "project" | "session", id: string, label: string) {
    setContextMenu(null);
    setRenameTarget({ kind, id, label });
    setRenameValue(label);
    setRenameError("");
  }

  async function finishRename() {
    if (!renameTarget) return;
    const name = renameValue.trim().replace(/\s+/g, " ");
    if (!name) {
      setRenameError("名称不能为空");
      return;
    }
    if (name.length > 80) {
      setRenameError("名称最多 80 个字符");
      return;
    }
    if (renameTarget.kind === "session") {
      const next = { ...sessionTitles, [renameTarget.id]: name };
      setSessionTitles(next);
      persistStringRecord(SESSION_TITLES_KEY, next);
      setRenameTarget(null);
      notifySidebar("已重命名");
      return;
    }
    const oldKey = renameTarget.id.trim().toLocaleLowerCase();
    const newKey = name.toLocaleLowerCase();
    if (
      newKey !== oldKey &&
      [...projectNames, ...projectArchived].some(
        (item) => item.trim().toLocaleLowerCase() === newKey,
      )
    ) {
      setRenameError("已有同名项目");
      return;
    }
    try {
      const folder = await renameAssistantProjectFolder(renameTarget.id.trim(), name);
      const folderKey = (value: string) =>
        `${user?.id ?? ""}:${value.toLocaleLowerCase()}`;
      setProjectFolders((previous) => {
        const next = { ...previous };
        delete next[folderKey(oldKey)];
        next[folderKey(newKey)] =
          folder.kind === "local" && folder.path
            ? folder.path
            : folder.folder_name;
        return next;
      });
    } catch (error) {
      setRenameError(
        error instanceof ApiError ? error.message : "重命名本地项目文件夹失败",
      );
      return;
    }
    const nextRenames: Record<string, string> = { ...projectRenames };
    for (const [key, value] of Object.entries(nextRenames)) {
      if (value.trim().toLocaleLowerCase() === oldKey) nextRenames[key] = name;
    }
    nextRenames[oldKey] = name;
    setProjectRenames(nextRenames);
    persistStringRecord(PROJECT_RENAMES_KEY, nextRenames);
    const nextStored = storedProjects.map((raw) =>
      (projectRenames[raw.trim().toLocaleLowerCase()] ?? raw.trim()).toLocaleLowerCase() ===
      oldKey
        ? name
        : raw,
    );
    setStoredProjects(nextStored);
    persistStoredProjects(nextStored);
    const renameList = (list: string[], lower = false) =>
      list.map((item) =>
        item.trim().toLocaleLowerCase() === oldKey ? (lower ? newKey : name) : item,
      );
    const nextOrder = renameList(projectOrder);
    const nextPins = renameList(projectPins);
    const nextUnread = renameList(projectUnread, true);
    const nextArchived = renameList(projectArchived, true);
    setProjectOrder(nextOrder);
    persistStringList(PROJECT_ORDER_KEY, nextOrder);
    setProjectPins(nextPins);
    persistStringList(PROJECT_PINS_KEY, nextPins);
    setProjectUnread(nextUnread);
    persistStringList(PROJECT_UNREAD_KEY, nextUnread);
    setProjectArchived(nextArchived);
    persistStringList(PROJECT_ARCHIVED_KEY, nextArchived);
    if (activeProject && activeProject.trim().toLocaleLowerCase() === oldKey) {
      setActiveProject(name);
    }
    setRenameTarget(null);
    notifySidebar("项目已重命名");
  }

  const contextKey = contextMenu?.id.trim().toLocaleLowerCase() ?? "";
  const contextPinned = contextMenu
    ? contextMenu.kind === "project"
      ? projectPins.includes(contextMenu.id)
      : contextMenu.kind === "session"
        ? sessionPins.includes(contextMenu.id)
        : modulePins.includes(contextMenu.id)
    : false;
  const contextUnread = contextMenu
    ? contextMenu.kind === "project"
      ? projectUnread.includes(contextKey)
      : contextMenu.kind === "session"
        ? sessionUnread.includes(contextMenu.id)
        : false
    : false;
  const contextArchived = contextMenu
    ? contextMenu.kind === "project"
      ? projectArchived.includes(contextKey)
      : contextMenu.kind === "session"
        ? sessionArchived.includes(contextMenu.id)
        : false
    : false;

  function renderSessionRow(session: AssistantSessionSummary) {
    const title = sessionDisplayTitle(session);
    const unread = sessionUnread.includes(session.id);
    const pinned = sessionPins.includes(session.id);
    const timeLabel = formatRelativeTime(session.updated_at || session.created_at);
    return (
      <div
        key={session.id}
        draggable
        onDragStart={startSidebarItemDrag("session", session.id)}
        onDragOver={allowSidebarItemDrop}
        onDrop={dropSidebarItem("session", session.id)}
        onContextMenu={(event) =>
          openSidebarContextMenu(event, "session", session.id, title)
        }
        className="group flex cursor-grab items-center rounded-control pr-0.5 transition-colors duration-150 hover:bg-side-hover active:cursor-grabbing"
      >
        <Link
          href={`/?session=${encodeURIComponent(session.id)}`}
          title={title}
          onClick={() => {
            markSessionRead(session.id);
            requestOpenSession(session.id);
          }}
          className={`flex min-w-0 flex-1 items-center gap-1.5 px-2.5 py-[3px] text-[12px] transition-colors duration-150 hover:text-ink ${
            unread ? "font-medium text-ink" : "text-side-ink/85"
          }`}
        >
          <span className="truncate">{title}</span>
          <span className="ml-auto flex shrink-0 items-center gap-1 pl-1">
            {timeLabel ? (
              <span className="text-[10px] text-side-muted/70">{timeLabel}</span>
            ) : null}
            {unread ? (
              <span
                className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#3b82f6]"
                title="未读"
                aria-label="未读"
              />
            ) : null}
          </span>
        </Link>
        <button
          type="button"
          onClick={(event) => {
            event.preventDefault();
            event.stopPropagation();
            togglePinned("session", session.id);
          }}
          aria-label={pinned ? `取消置顶 ${title}` : `置顶 ${title}`}
          title={pinned ? "取消置顶" : "置顶"}
          aria-pressed={pinned}
          className={`mr-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-control text-side-muted transition-all duration-150 hover:bg-side-hover hover:text-side-ink ${
            pinned
              ? "opacity-100"
              : "opacity-0 group-hover:opacity-100 group-focus-within:opacity-100"
          }`}
        >
          <PinIcon filled={pinned} />
        </button>
      </div>
    );
  }

  const sidebarVisible = !sidebarCollapsed || sidebarPeek;
  const sidebarOverlay = sidebarCollapsed && sidebarPeek;
  const mainWidthClass = wide
    ? "max-w-none"
    : sidebarCollapsed
      ? "max-w-[1680px]"
      : "max-w-[1440px]";
  const mainPaddingClass = wide
    ? "pl-3 pr-2 pb-3 pt-3 sm:pl-4 sm:pr-3 lg:pl-4 lg:pr-4 lg:pb-3 lg:pt-3 xl:pl-5 xl:pr-4"
    : bottomTight
      ? "px-4 pb-2 pt-6 sm:px-6 lg:px-8 lg:pb-2 lg:pt-7 xl:px-12"
      : "px-4 py-6 sm:px-6 lg:px-8 lg:py-7 xl:px-12";

  return (
    <div className="flex h-screen flex-col overflow-hidden">
      <TopBar
        sidebarCollapsed={sidebarCollapsed}
        onToggleSidebar={toggleSidebar}
        onOpenAccount={() => {
          setAccountInitialTab("profile");
          setAccountModalOpen(true);
        }}
        onLogout={() => void logout()}
        onCloseProgram={requestProgramClose}
        onHideToTray={requestHideToTray}
      />
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden min-[880px]:flex-row">
      {/* 移动端顶栏（<1024 隐藏侧栏，改为菜单） */}
      <header className="flex items-center justify-between bg-surface px-4 py-2 min-[880px]:hidden">
        <Link href="/" className="flex min-w-0 items-center gap-2">
          <img src="/logo.svg" alt="" className="brand-logo h-4 w-auto shrink-0" />
          <span className="text-[15px] font-medium tracking-[0.08em] text-ink">海晏</span>
        </Link>
        <details className="relative">
          <summary className="cursor-pointer list-none rounded-control border border-line px-3 py-1.5 text-xs text-ink">
            菜单
          </summary>
          <div className="absolute right-0 z-40 mt-2 w-56 rounded-card border border-line bg-surface p-1.5 shadow-card">
            <Link
              href="/"
              onClick={requestNewChat}
              className="block rounded-control px-2 py-1.5 text-xs text-ink hover:bg-accent-weak"
            >
              新对话
            </Link>
            <Link href="/new" className="block rounded-control px-2 py-1.5 text-xs text-ink hover:bg-accent-weak">
              工作台
            </Link>
            <Link
              href="/library"
              className="block rounded-control px-2 py-1.5 text-xs text-ink hover:bg-accent-weak"
            >
              文档夹
            </Link>
            <Link
              href="/knowledge"
              className={`block rounded-control px-2 py-1.5 text-xs hover:bg-accent-weak ${
                active === "knowledge" ? "font-medium text-accent" : "text-ink"
              }`}
            >
              知识库
            </Link>
            <Link
              href="/plugins"
              className="block rounded-control px-2 py-1.5 text-xs text-ink hover:bg-accent-weak"
            >
              拓展坞
            </Link>
            <div className="my-1 border-t border-line" />
            <Link href="/account" className="block rounded-control px-2 py-1.5 text-xs text-ink hover:bg-accent-weak">
              账号设置
            </Link>
            <button
              type="button"
              onClick={() => void logout()}
              className="block w-full rounded-control px-2 py-1.5 text-left text-xs text-danger hover:bg-accent-weak"
            >
              退出登录
            </button>
            <div className="my-1 border-t border-line" />
            <button
              type="button"
              onClick={requestHideToTray}
              className="block w-full rounded-control px-2 py-1.5 text-left text-xs text-ink hover:bg-accent-weak"
            >
              隐藏到托盘
            </button>
          </div>
        </details>
      </header>

      {/* Codex 式侧栏（CR-361：左上角可收起；CR-386：收起/展开滑动 + 渐变） */}
      {/* 收起状态：鼠标靠近窗口最左侧时自动以浮层弹出侧边栏，移出后自动收起。 */}
      {sidebarCollapsed ? (
        <div
          aria-hidden="true"
          data-sidebar-peek-trigger="true"
          onMouseEnter={openSidebarPeek}
          className="fixed bottom-0 left-0 top-8 z-40 hidden w-2.5 min-[880px]:block"
        />
      ) : null}
      <aside
        aria-hidden={!sidebarVisible}
        data-app-sidebar="true"
        data-sidebar-peek={sidebarOverlay ? "true" : undefined}
        onMouseEnter={() => {
          if (sidebarPeekTimerRef.current) {
            window.clearTimeout(sidebarPeekTimerRef.current);
            sidebarPeekTimerRef.current = null;
          }
        }}
        onMouseLeave={() => {
          if (sidebarCollapsed) closeSidebarPeekSoon();
        }}
        style={{
          width: sidebarCollapsed ? (sidebarPeek ? sidebarWidth : 0) : sidebarWidth,
        }}
        className={`fixed bottom-0 left-0 top-8 ${
          sidebarOverlay ? "z-50 shadow-card" : "z-30"
        } hidden overflow-hidden bg-side text-side-ink min-[880px]:flex ${
          resizingSidebar || sidebarOverlay || !sidebarLayoutReady
            ? ""
            : "transition-[width,opacity] duration-300 ease-out motion-reduce:transition-none"
        } ${sidebarVisible ? "opacity-100" : "pointer-events-none opacity-0"}`}
      >
        <div
          style={{ width: sidebarWidth }}
          className={`flex h-full shrink-0 flex-col ${
            sidebarLayoutReady
              ? "transition-[opacity,transform] duration-200 ease-out motion-reduce:transition-none"
              : ""
          } ${
            sidebarVisible ? "translate-x-0 opacity-100" : "-translate-x-4 opacity-0"
          }`}
        >
        <div className="flex items-center gap-2 px-3 pb-1.5 pt-3">
          <Link href="/" className="flex min-w-0 items-center gap-2">
            <img src="/logo.svg" alt="" className="brand-logo h-4 w-auto shrink-0" />
            <span className="text-[16px] font-medium tracking-[0.08em] text-ink">海晏</span>
          </Link>
        </div>

        <div className="space-y-0.5 px-2.5">
          <SideRow
            href="/"
            label="新对话"
            icon="chat"
            active={false}
            disableHover={isNewChat}
            onClick={requestNewChat}
          />
          {/* CR-343：仅对话页例外——「对话」项不加重背景 */}
          <SideRow href="/new" label="工作台" icon="workbench" active={active === "new"} />
          {/* 文档库（CR-364）：独立页面，树状浏览历史对话与项目产出文档 */}
          <SideRow href="/library" label="文档夹" icon="library" active={active === "library"} />
          {/* 知识库（CR-383）：在文档库下新增；云端随账号 / 本地文件夹两种模式 */}
          <SideRow href="/knowledge" label="知识库" icon="knowledge" active={active === "knowledge"} />
          <SideRow href="/plugins" label="拓展坞" icon="plugins" active={active === "plugins"} />
        </div>

        <div
          ref={restoreSidebarScroll}
          onScroll={(event) => {
            sidebarMemory.scrollTop = event.currentTarget.scrollTop;
            if (contextMenu) setContextMenu(null);
          }}
          className="sidebar-scroll mt-2 min-w-0 flex-1 overflow-x-hidden overflow-y-auto px-2.5 pb-2"
        >
          <div className="flex items-center justify-between px-1.5">
            <div className="flex items-center gap-1.5 py-0.5 text-[13px] text-side-muted">
              <span>项目</span>
            </div>
            <div className="flex items-center gap-0.5">
              <button
                type="button"
                onClick={() => {
                  setNewProjectError("");
                  setNewProjectName("");
                  setNewProjectOpen(true);
                }}
                aria-label="新建项目"
                className="group relative flex h-6 w-6 items-center justify-center rounded-control text-side-muted transition-colors hover:bg-side-hover hover:text-side-ink"
              >
                <span className="pointer-events-none absolute right-0 top-full z-50 mt-2 inline-flex h-6 items-center whitespace-nowrap rounded-full bg-[#1f1f1f] px-2 text-[11px] leading-none text-white opacity-0 shadow-card transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100">
                  新建项目
                </span>
                <svg
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  className="h-3.5 w-3.5"
                  aria-hidden="true"
                >
                  <path d="M8 3v10M3 8h10" />
                </svg>
              </button>
            </div>
          </div>

          <div id="sidebar-projects" className="mt-1">
            {visibleProjects.length > 0 ? (
              <div className="space-y-0.5">
                {visibleProjects.map((name) => {
                  const selected = activeProject === name;
                  const folderName =
                    projectFolders[`${user?.id ?? ""}:${name.toLocaleLowerCase()}`];
                  const children =
                    projectSessionGroups.get(name.toLocaleLowerCase()) ?? [];
                  const collapsed = collapsedProjects.includes(
                    name.toLocaleLowerCase(),
                  );
                  const pinned = projectPins.includes(name);
                  return (
                    <div key={name}>
                      <div
                        draggable
                        onDragStart={startSidebarItemDrag("project", name)}
                        onDragOver={allowSidebarItemDrop}
                        onDrop={dropSidebarItem("project", name)}
                        onContextMenu={(event) =>
                          openSidebarContextMenu(event, "project", name, name)
                        }
                        className={`group flex cursor-grab items-center rounded-control pr-0.5 transition-colors duration-150 active:cursor-grabbing ${
                          selected ? "bg-side-active" : "hover:bg-side-hover"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => toggleProjectCollapsed(name)}
                          aria-expanded={!collapsed}
                          aria-label={
                            collapsed
                              ? `展开项目「${name}」的对话`
                              : `收起项目「${name}」的对话`
                          }
                          title={collapsed ? "展开项目对话" : "收起项目对话"}
                          className="flex h-6 w-5 shrink-0 items-center justify-center rounded-control text-side-muted transition-colors duration-150 hover:bg-side-hover hover:text-side-ink"
                        >
                          <svg
                            viewBox="0 0 16 16"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="1.5"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            className={`h-3 w-3 transition-transform duration-150 ${
                              collapsed ? "-rotate-90" : ""
                            }`}
                            aria-hidden="true"
                          >
                            <path d="M4 6l4 4 4-4" />
                          </svg>
                        </button>
                        <button
                          type="button"
                          onClick={() => selectProject(name)}
                          aria-pressed={selected}
                          title={
                            folderName
                              ? `本地文件夹：${folderName}`
                              : `使用项目「${name}」（一个项目对应一个本地文件夹）`
                          }
                          className={`flex min-w-0 flex-1 items-center gap-1.5 py-[3px] pr-1 text-left text-[12px] transition-colors duration-150 ${
                            selected
                              ? "text-side-ink"
                              : "text-side-ink/85 hover:text-side-ink"
                          }`}
                        >
                          <span className="truncate">{name}</span>
                          {projectUnread.includes(name.toLocaleLowerCase()) ? (
                            <span
                              className="ml-auto h-1.5 w-1.5 shrink-0 rounded-full bg-[#3b82f6]"
                              title="未读"
                              aria-label="未读"
                            />
                          ) : null}
                        </button>
                        <button
                          type="button"
                          onClick={(event) => {
                            event.preventDefault();
                            event.stopPropagation();
                            togglePinned("project", name);
                          }}
                          aria-label={pinned ? `取消置顶项目 ${name}` : `置顶项目 ${name}`}
                          title={pinned ? "取消置顶" : "置顶"}
                          aria-pressed={pinned}
                          className={`flex h-6 w-5 shrink-0 items-center justify-center rounded-control text-side-muted transition-all duration-150 hover:bg-side-hover hover:text-side-ink ${
                            pinned
                              ? "opacity-100"
                              : "opacity-0 group-hover:opacity-100 group-focus-within:opacity-100"
                          }`}
                        >
                          <PinIcon filled={pinned} />
                        </button>
                      </div>
                      {!collapsed && children.length > 0 ? (
                        <div className="ml-4 mt-0.5 space-y-0.5 border-l border-side-line pl-1.5">
                          {children.map((session) => renderSessionRow(session))}
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            ) : (
              <p className="px-2.5 py-1 text-[12px] text-side-muted/80">
                没有项目
              </p>
            )}
          </div>
          <div className="mt-3 flex items-center justify-between px-1.5">
            <button
              type="button"
              onClick={() => setRecentOpen((value) => !value)}
              aria-expanded={recentOpen}
              aria-controls="sidebar-recent"
              className="flex items-center gap-1.5 rounded-control py-0.5 text-[13px] text-side-muted transition-colors hover:text-side-ink"
            >
              <span>最近</span>
              <svg
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.5"
                strokeLinecap="round"
                strokeLinejoin="round"
                className={`h-3 w-3 transition-transform duration-150 ${
                  recentOpen ? "" : "-rotate-90"
                }`}
                aria-hidden="true"
              >
                <path d="M4 6l4 4 4-4" />
              </svg>
            </button>
          </div>
          {recentOpen ? (
            <>
              {visibleRecentSessions.length > 0 ? (
                <div id="sidebar-recent" className="space-y-0.5">
                  {visibleRecentSessions.map((session) => renderSessionRow(session))}
                </div>
              ) : (
                <p id="sidebar-recent-empty" className="px-2.5 py-1 text-[12px] text-side-muted/80">
                  无聊天
                </p>
              )}
            </>
          ) : null}

          {archivedProjectNames.length > 0 || archivedSessionItems.length > 0 ? (
            <div className="mt-3">
              <button
                type="button"
                onClick={() => setArchiveOpen((value) => !value)}
                aria-expanded={archiveOpen}
                className="flex w-full items-center gap-1.5 rounded-control px-1.5 py-0.5 text-[13px] text-side-muted transition-colors hover:text-side-ink"
              >
                <span>归档</span>
                <span className="font-mono text-[10px]">
                  {archivedProjectNames.length + archivedSessionItems.length}
                </span>
                <svg
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  className={`ml-auto h-3 w-3 transition-transform duration-150 ${
                    archiveOpen ? "" : "-rotate-90"
                  }`}
                  aria-hidden="true"
                >
                  <path d="M4 6l4 4 4-4" />
                </svg>
              </button>
              {archiveOpen ? (
                <div className="mt-1 space-y-0.5">
                  {archivedProjectNames.map((name) => (
                    <button
                      key={`archived-project-${name}`}
                      type="button"
                      onClick={() => {
                        toggleArchived("project", name);
                        setActiveProject(name);
                      }}
                      onContextMenu={(event) =>
                        openSidebarContextMenu(event, "project", name, name)
                      }
                      title="点击取消归档"
                      className="flex w-full items-center gap-2 rounded-control px-2.5 py-[3px] text-left text-[12px] text-side-ink/70 transition-colors hover:bg-side-hover hover:text-side-ink"
                    >
                      <span className="truncate">{name}</span>
                      <span className="ml-auto text-[10px] text-side-muted">项目</span>
                    </button>
                  ))}
                  {archivedSessionItems.map((session) => {
                    const title = sessionDisplayTitle(session);
                    return (
                      <Link
                        key={`archived-session-${session.id}`}
                        href={`/?session=${encodeURIComponent(session.id)}`}
                        title={title}
                        onClick={() => {
                          toggleArchived("session", session.id);
                          requestOpenSession(session.id);
                        }}
                        onContextMenu={(event) =>
                          openSidebarContextMenu(event, "session", session.id, title)
                        }
                        className="flex items-center rounded-control px-2.5 py-[3px] text-[12px] text-side-ink/70 transition-colors hover:bg-side-hover hover:text-side-ink"
                      >
                        <span className="truncate">{title}</span>
                        <span className="ml-auto text-[10px] text-side-muted">对话</span>
                      </Link>
                    );
                  })}
                </div>
              ) : null}
            </div>
          ) : null}

        </div>

        {/* 账号：固定在侧栏左下角——头像 + 账号名称 + 莫比乌斯额度；悬停加深（CR-362/372） */}
        <div className="flex items-center gap-1 p-1.5">
          <div ref={accountMenuRef} className="relative min-w-0 flex-1">
            <button
              type="button"
              onClick={() => setAccountOpen((value) => !value)}
              aria-haspopup="menu"
              aria-expanded={accountOpen}
              title={user?.email || ""}
              className={`flex w-full items-center gap-2 rounded-control px-2 py-0.5 text-left transition-colors duration-150 hover:bg-side-hover ${
                accountOpen ? "bg-side-active" : ""
              }`}
            >
              <AccountAvatar user={user} displayName={displayName} className="h-5 w-5" />
              <span className="min-w-0 flex-1 truncate text-[12px] text-side-ink">
                {displayName}
              </span>
            </button>
            {accountOpen ? (
              <AccountMenu
                onLogout={() => {
                  setAccountOpen(false);
                  void logout();
                }}
                onOpenAccountSettings={() => {
                  setAccountOpen(false);
                  setAccountInitialTab("profile");
                  setAccountModalOpen(true);
                }}
                  onOpenModelUsage={() => {
                    setAccountOpen(false);
                    setAccountInitialTab("models");
                    setAccountModalOpen(true);
                  }}
                className="absolute bottom-full left-0 mb-1.5"
              />
            ) : null}
          </div>
          <QuotaBalance quota={quota} />
        </div>
        </div>
        {!sidebarCollapsed ? (
          <div
            role="separator"
            aria-orientation="vertical"
            aria-label="调整侧边栏宽度"
            aria-valuemin={SIDEBAR_MIN_WIDTH}
            aria-valuemax={SIDEBAR_MAX_WIDTH}
            aria-valuenow={sidebarWidth}
            tabIndex={0}
            onPointerDown={startSidebarResize}
            onKeyDown={handleSidebarResizeKey}
            onDoubleClick={() => applySidebarWidth(SIDEBAR_DEFAULT_WIDTH)}
            className={`group absolute inset-y-0 right-0 z-30 w-1 cursor-col-resize touch-none select-none transition-colors hover:bg-side-muted/30 focus-visible:bg-side-muted/40 ${
              resizingSidebar ? "bg-side-muted/40" : ""
            }`}
          >
            <span
              data-resize-tooltip="true"
              className="pointer-events-none absolute right-2 top-2 z-50 inline-flex h-7 items-center whitespace-nowrap rounded-full bg-[#1f1f1f] px-2.5 text-xs leading-none text-white opacity-0 shadow-card transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100"
            >
              拖动调整宽度 · 双击恢复默认
            </span>
          </div>
        ) : null}
      </aside>

      <main className="app-main min-w-0 flex-1 overflow-y-auto [scrollbar-gutter:stable]">
        <div
          className={`mx-auto w-full ${mainWidthClass} transition-[max-width] duration-300 ease-out motion-reduce:transition-none ${mainPaddingClass}`}
        >
          {children}
        </div>
      </main>
      </div>

      {renameTarget ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 px-4"
          role="dialog"
          aria-modal="true"
          aria-label={renameTarget.kind === "session" ? "重命名对话" : "重命名项目"}
          onClick={() => {
            setRenameTarget(null);
            setRenameError("");
          }}
        >
          <div
            className="w-full max-w-xs rounded-card border border-line bg-surface p-5 shadow-card"
            onClick={(event) => event.stopPropagation()}
          >
            <h2 className="font-serif text-base text-ink">
              重命名{renameTarget.kind === "session" ? "对话" : "项目"}
            </h2>
            <p className="mt-1 text-xs leading-relaxed text-ink-muted">
              {renameTarget.kind === "session"
                ? "只修改当前账号侧边栏显示的对话标题。"
                : "只修改当前账号侧边栏显示的项目名称，不改会话内容。"}
            </p>
            <form
              onSubmit={(event) => {
                event.preventDefault();
                void finishRename();
              }}
            >
              <input
                autoFocus
                value={renameValue}
                onChange={(event) => {
                  setRenameValue(event.target.value);
                  if (renameError) setRenameError("");
                }}
                maxLength={80}
                aria-label="新名称"
                placeholder="输入新名称"
                className="mt-3 h-10 w-full rounded-control border border-line bg-paper px-3 text-sm text-ink outline-none placeholder:text-ink-muted focus:border-ink"
              />
              {renameError ? (
                <p role="alert" className="mt-1.5 text-xs text-danger">
                  {renameError}
                </p>
              ) : null}
              <div className="mt-4 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setRenameTarget(null);
                    setRenameError("");
                  }}
                  className="h-8 rounded-control border border-line px-3 text-xs text-ink hover:border-ink"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="h-8 rounded-control bg-ink px-3 text-xs text-paper hover:bg-ink/90"
                >
                  保存
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}

      {contextMenu ? (
        <>
          <div
            className="fixed inset-0 z-[70]"
            aria-hidden="true"
            onClick={() => setContextMenu(null)}
            onContextMenu={(event) => {
              event.preventDefault();
              setContextMenu(null);
            }}
          />
          <div
            role="menu"
            aria-label={`${contextMenu.label} 的选项`}
            style={{ left: contextMenu.x, top: contextMenu.y }}
            className="fixed z-[71] min-w-[156px] rounded-card border border-line bg-surface p-1 shadow-card"
          >
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                if (contextMenu.kind !== "module") {
                  startRename(contextMenu.kind, contextMenu.id, contextMenu.label);
                }
              }}
              className="flex w-full items-center rounded-[6px] px-2 py-0.5 text-left text-[12px] text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
            >
              重命名
            </button>
            <button
              type="button"
              role="menuitem"
              onClick={() => togglePinned(contextMenu.kind, contextMenu.id)}
              className="flex w-full items-center rounded-[6px] px-2 py-0.5 text-left text-[12px] text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
            >
              {contextPinned ? "取消置顶" : "置顶"}
            </button>
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                if (contextMenu.kind !== "module") {
                  toggleUnread(contextMenu.kind, contextMenu.id);
                }
              }}
              className="flex w-full items-center rounded-[6px] px-2 py-0.5 text-left text-[12px] text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
            >
              {contextUnread ? "标记为已读" : "标记为未读"}
            </button>
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                if (contextMenu.kind !== "module") {
                  void shareSidebarItem(contextMenu.kind, contextMenu.id, contextMenu.label);
                }
              }}
              className="flex w-full items-center rounded-[6px] px-2 py-0.5 text-left text-[12px] text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
            >
              分享
            </button>
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                if (contextMenu.kind !== "module") {
                  void copySidebarItem(contextMenu.kind, contextMenu.id);
                }
              }}
              className="flex w-full items-center rounded-[6px] px-2 py-0.5 text-left text-[12px] text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
            >
              复制
            </button>
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                if (contextMenu.kind !== "module") {
                  toggleArchived(contextMenu.kind, contextMenu.id);
                }
              }}
              className="flex w-full items-center rounded-[6px] px-2 py-0.5 text-left text-[12px] text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
            >
              {contextArchived ? "取消归档" : "Archive"}
            </button>
            <div className="my-1 h-px bg-line" />
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                const target = contextMenu;
                setContextMenu(null);
                requestDelete(target.kind, target.id, target.label);
              }}
              className="flex w-full items-center rounded-[6px] px-2 py-0.5 text-left text-[12px] text-danger transition-colors duration-150 hover:bg-[#f1f0ed]"
            >
              永久删除
            </button>
          </div>
        </>
      ) : null}

      {sidebarNotice ? (
        <div
          role="status"
          aria-live="polite"
          className="fixed bottom-4 left-1/2 z-[80] -translate-x-1/2 rounded-full bg-[#1f1f1f] px-3 py-1.5 text-xs text-white shadow-card"
        >
          {sidebarNotice}
        </div>
      ) : null}

      {newProjectOpen ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 px-4"
          role="dialog"
          aria-modal="true"
          aria-label="新建项目"
          onClick={() => setNewProjectOpen(false)}
        >
          <div
            className="w-full max-w-xs rounded-card border border-line bg-surface p-5 shadow-card"
            onClick={(event) => event.stopPropagation()}
          >
            <h2 className="font-serif text-base text-ink">新建项目</h2>
            <p className="mt-1 text-xs leading-relaxed text-ink-muted">
              给项目起个名字，将带着该项目上下文开始新对话。不选择本地文件夹时，会在 Agent 程序托管目录创建「创建时间-项目名」文件夹；文件、日志、README 与记忆都保存在其中。
            </p>
            <form
              onSubmit={(event) => {
                event.preventDefault();
                void createProject();
              }}
            >
              <input
                autoFocus
                value={newProjectName}
                onChange={(event) => {
                  setNewProjectName(event.target.value);
                  if (newProjectError) setNewProjectError("");
                }}
                maxLength={40}
                placeholder="项目名称"
                aria-label="项目名称"
                className="mt-3 h-10 w-full rounded-control border border-line bg-paper px-3 text-sm text-ink outline-none placeholder:text-ink-muted focus:border-ink"
              />
              {newProjectError ? (
                <p role="alert" className="mt-1.5 text-xs text-danger">
                  {newProjectError}
                </p>
              ) : null}
              <div className="mt-4 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setNewProjectOpen(false)}
                  className="h-8 rounded-control border border-line px-3 text-xs text-ink hover:border-ink"
                >
                  取消
                </button>
                <button
                  type="submit"
                  className="h-8 rounded-control bg-ink px-3 text-xs text-paper hover:bg-ink/90"
                >
                  创建并开始对话
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}

      {deleteTarget ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 px-4"
          role="dialog"
          aria-modal="true"
          aria-label={
            deleteTarget.kind === "session"
              ? "删除对话"
              : deleteTarget.kind === "module"
                ? "隐藏工作台入口"
                : "删除项目"
          }
          onClick={() => {
            if (!deleteBusy) {
              setDeleteTarget(null);
              setDeleteError("");
            }
          }}
        >
          <div
            className="w-full max-w-xs rounded-card border border-line bg-surface p-5 shadow-card"
            onClick={(event) => event.stopPropagation()}
          >
            <h2 className="font-serif text-base text-ink">
              {deleteTarget.kind === "session"
                ? "删除对话"
                : deleteTarget.kind === "module"
                  ? "隐藏工作台入口"
                  : "删除项目"}
            </h2>
            <p className="mt-1 text-xs leading-relaxed text-ink-muted">
              {deleteTarget.kind === "session"
                ? "删除后该对话将从最近列表中移除，且不可恢复。"
                : deleteTarget.kind === "module"
                  ? "隐藏后该入口将从侧边栏工作台中移除，可在工作台底部「恢复隐藏项」找回。"
                  : "项目内对话仍保留在最近中，仅移除项目归类。"}
            </p>
            <p
              className="mt-3 truncate rounded-control border border-line bg-paper px-3 py-2 text-xs text-ink"
              title={deleteTarget.label}
            >
              {deleteTarget.label}
            </p>
            {deleteError ? (
              <p role="alert" className="mt-2 text-xs text-danger">
                {deleteError}
              </p>
            ) : null}
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                disabled={deleteBusy}
                onClick={() => {
                  setDeleteTarget(null);
                  setDeleteError("");
                }}
                className="h-8 rounded-control border border-line px-3 text-xs text-ink hover:border-ink disabled:opacity-40"
              >
                取消
              </button>
              <button
                type="button"
                disabled={deleteBusy}
                onClick={() => void confirmDelete()}
                className="h-8 rounded-control bg-danger px-3 text-xs text-white hover:opacity-90 disabled:opacity-40"
              >
                {deleteBusy ? "删除中…" : "永久删除"}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {/* 账号设置弹窗（CR-357）：居中于屏幕的独立弹窗，内容与 /account 页共用 AccountSettings */}
      {accountModalOpen ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 px-4"
          role="dialog"
          aria-modal="true"
          aria-label="账号设置"
          onClick={() => setAccountModalOpen(false)}
        >
          <div
            data-account-settings="true"
            className="flex h-[760px] max-h-[92vh] w-full max-w-[1040px] flex-col overflow-hidden rounded-card border border-line bg-surface shadow-card"
            onClick={(event) => event.stopPropagation()}
          >
          <div className="flex shrink-0 items-center justify-end px-4 pt-3">
            <button
                type="button"
                onClick={() => setAccountModalOpen(false)}
                aria-label="关闭账号设置"
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-ink-muted transition-colors duration-150 hover:bg-[#eceae6] hover:text-ink"
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-4 w-4" aria-hidden="true">
                  <path d="M4 4l8 8M12 4l-8 8" />
                </svg>
              </button>
            </div>
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden px-4 pb-3">
              <AccountSettings
                variant="modal"
                initialTab={accountInitialTab}
                onNavigate={() => setAccountModalOpen(false)}
              />
            </div>
          </div>
        </div>
      ) : null}

    </div>
  );
}
