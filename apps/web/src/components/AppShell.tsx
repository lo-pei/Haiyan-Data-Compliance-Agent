"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import AccountSettings from "@/components/AccountSettings";
import { TooltipHint } from "@/components/TooltipHint";
import TopBar from "@/components/TopBar";
import {
  ApiError,
  clearSession,
  deleteAssistantSession,
  fetchMe,
  getMyQuota,
  getUiPreferences,
  getUser,
  listAssistantSessions,
  logout as signOut,
} from "@/lib/api";
import {
  applyCachedUiPreferences,
  applyUiPreferences,
} from "@/lib/uiPreferences";
import { requestProgramClose } from "@/lib/programLifecycle";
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
  projectOpen: boolean | null;
  recentOpen: boolean | null;
  workbenchOpen: boolean | null;
  projectQuery: string;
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
  projectOpen: null,
  recentOpen: null,
  workbenchOpen: null,
  projectQuery: "",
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
  sidebarMemory.projectOpen = null;
  sidebarMemory.recentOpen = null;
  sidebarMemory.workbenchOpen = null;
  sidebarMemory.projectQuery = "";
  sidebarMemory.activeProject = null;
  sidebarMemory.scrollTop = 0;
}

function Icon({
  name,
  className = "h-4 w-4",
}: {
  name: string;
  className?: string;
}) {
  const body: Record<string, React.ReactNode> = {
    chat: <path d="M3 4.5h10v7H8l-3.5 2.5v-2.5H3z" />,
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
        <path d="M5.5 7.2V5a2.5 2.5 0 0 1 5 0v2.2" />
        <rect x="3.5" y="7.2" width="9" height="6.3" rx="1.6" />
        <path d="M8 9.3v2.1" />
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
      strokeWidth="1.4"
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
}: {
  href: string;
  label: string;
  icon: string;
  active: boolean;
  muted?: boolean;
}) {
  return (
    <Link
      href={href}
      className={`flex items-center gap-2 rounded-control px-2.5 py-[5px] text-[13px] transition-colors duration-150 ${
        active
          ? "bg-side-active font-medium text-ink"
          : muted
            ? "text-side-muted hover:bg-side-hover hover:text-side-ink"
            : "text-side-ink hover:bg-side-hover"
      }`}
    >
      <Icon name={icon} className="h-4 w-4 shrink-0" />
      <span className="truncate">{label}</span>
    </Link>
  );
}

function TrashIcon({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
    >
      <path d="M2.8 4.5h10.4M6 4.5V3.3h4v1.2M4 4.5l.6 8.2h6.8l.6-8.2M6.6 7v3.5M9.4 7v3.5" />
    </svg>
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
  const stroke = usedRatio >= 0.75 ? "#b14a28" : "#a8823f";
  return (
    <span
      className="group relative inline-flex h-[18px] w-8 shrink-0 items-center justify-center"
      aria-label={`今日剩余优化额度 ${remaining}/${limit}`}
    >
      <svg
        viewBox="0 0 44 22"
        className="pointer-events-none absolute inset-0 h-full w-full overflow-visible"
        aria-hidden="true"
      >
        <path
          d="M2 12C7 3 14 3 22 11s15 8 20-1"
          fill="none"
          stroke={stroke}
          strokeOpacity="0.55"
          strokeWidth="1.4"
          strokeLinecap="round"
        />
        <path
          d="M2 10c5 9 12 9 20 1s15-9 20 1"
          fill="none"
          stroke={stroke}
          strokeOpacity="0.9"
          strokeWidth="1.4"
          strokeLinecap="round"
        />
      </svg>
      <span className="relative z-10 min-w-[16px] rounded-full bg-side px-0.5 text-center font-mono text-[11px] leading-none text-side-ink">
        {remaining}
      </span>
      <TooltipHint label={`今日剩余优化额度 ${remaining}/${limit}`} />
    </span>
  );
}

function AccountMenu({
  onLogout,
  onOpenAccountSettings,
  className,
}: {
  onLogout: () => void;
  onOpenAccountSettings: () => void;
  className: string;
}) {
  const item =
    "flex w-full items-center gap-1.5 rounded-control px-2 py-1 text-left text-[12px] text-ink transition-colors duration-150 hover:bg-[#f1f0ed]";
  return (
    <div
      role="menu"
      className={`z-40 w-40 rounded-card border border-line bg-surface p-1 shadow-card ${className}`}
    >
      <button type="button" role="menuitem" onClick={onOpenAccountSettings} className={item}>
        <Icon name="user" className="h-3 w-3 text-ink-muted" />
        账号设置
      </button>
      <div className="my-1 border-t border-line" />
      <button
        type="button"
        role="menuitem"
        onClick={onLogout}
        className="block w-full rounded-control px-2 py-1 text-left text-xs text-danger transition-colors duration-150 hover:bg-[#f1f0ed]"
      >
        退出登录
      </button>
    </div>
  );
}

export default function AppShell({
  active,
  children,
}: {
  active: string;
  children: React.ReactNode;
}) {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(() => sidebarMemoryUser());
  // 侧边栏「项目 / 最近」：会话里的 project 字段 + 本机新建的项目名
  const [recentSessions, setRecentSessions] = useState<AssistantSessionSummary[]>(() =>
    cachedForSidebarUser<AssistantSessionSummary[]>(sidebarMemory.recentSessions, []),
  );
  const [storedProjects, setStoredProjects] = useState<string[]>(() =>
    cachedForSidebarUser<string[]>(sidebarMemory.storedProjects, []),
  );
  const [hiddenProjects, setHiddenProjects] = useState<string[]>(() =>
    cachedForSidebarUser<string[]>(sidebarMemory.hiddenProjects, []),
  );
  const [projectOpen, setProjectOpen] = useState(() =>
    sidebarMemoryUser() ? (sidebarMemory.projectOpen ?? true) : true,
  );
  const [recentOpen, setRecentOpen] = useState(() =>
    sidebarMemoryUser() ? (sidebarMemory.recentOpen ?? true) : true,
  );
  const [workbenchOpen, setWorkbenchOpen] = useState(() =>
    sidebarMemoryUser() ? (sidebarMemory.workbenchOpen ?? false) : false,
  );
  const [projectFilterOpen, setProjectFilterOpen] = useState(false);
  const [projectQuery, setProjectQuery] = useState(() =>
    cachedForSidebarUser(sidebarMemory.projectQuery, ""),
  );
  const [activeProject, setActiveProject] = useState<string | null>(() =>
    cachedForSidebarUser<string | null>(sidebarMemory.activeProject, null),
  );
  const [newProjectOpen, setNewProjectOpen] = useState(false);
  const [newProjectName, setNewProjectName] = useState("");
  const [newProjectError, setNewProjectError] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<{
    kind: "project" | "session";
    id: string;
    label: string;
  } | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  // 账号区（CR-357）：下拉菜单、账号设置弹窗、剩余额度环
  const [accountOpen, setAccountOpen] = useState(false);
  const [accountModalOpen, setAccountModalOpen] = useState(false);
  const [quota, setQuota] = useState<AccountQuota | null>(() =>
    cachedForSidebarUser<AccountQuota | null>(sidebarMemory.quota, null),
  );
  // 侧边栏收起（CR-361）：左上角按钮切换，状态存本机 localStorage
  const [sidebarCollapsed, setSidebarCollapsed] = useState(
    () => sidebarMemory.sidebarCollapsed ?? false,
  );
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
  useEffect(() => {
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

  useEffect(() => {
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
    sidebarMemory.projectOpen = projectOpen;
    sidebarMemory.recentOpen = recentOpen;
    sidebarMemory.workbenchOpen = workbenchOpen;
    sidebarMemory.projectQuery = projectQuery;
    sidebarMemory.activeProject = activeProject;
  }, [
    activeProject,
    projectOpen,
    projectQuery,
    recentOpen,
    user,
    workbenchOpen,
  ]);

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
      applySidebarWidth(startWidth + (moveEvent.clientX - startX));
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

  const projectNames = useMemo(() => {
    const seen = new Map<string, string>();
    const hidden = new Set(hiddenProjects);
    for (const name of storedProjects) {
      const cleaned = name.trim();
      if (cleaned && !hidden.has(cleaned.toLocaleLowerCase())) {
        seen.set(cleaned.toLocaleLowerCase(), cleaned);
      }
    }
    for (const session of recentSessions) {
      const name = (session.project || "").trim();
      if (name && !hidden.has(name.toLocaleLowerCase())) {
        seen.set(name.toLocaleLowerCase(), name);
      }
    }
    return [...seen.values()].sort((a, b) => a.localeCompare(b, "zh-CN"));
  }, [hiddenProjects, storedProjects, recentSessions]);

  const visibleProjects = projectNames.filter((name) => {
    const term = projectQuery.trim().toLocaleLowerCase();
    return !term || name.toLocaleLowerCase().includes(term);
  });
  const visibleRecentSessions = (
    activeProject
      ? recentSessions.filter(
          (session) =>
            (session.project || "").trim().toLocaleLowerCase() ===
            activeProject.trim().toLocaleLowerCase(),
        )
      : recentSessions
  ).slice(0, 5);

  const displayName = user?.display_name || user?.email || "账号";

  async function logout() {
    await signOut();
    clearSession();
    resetSidebarMemory();
    router.replace("/login");
  }

  function createProject() {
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

  function requestDelete(kind: "project" | "session", id: string, label: string) {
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
        setDeleteTarget(null);
        if (
          typeof window !== "undefined" &&
          new URLSearchParams(window.location.search).get("session") === target.id
        ) {
          window.location.assign("/");
        }
      } else {
        const key = target.id.trim().toLocaleLowerCase();
        const nextStored = storedProjects.filter(
          (name) => name.trim().toLocaleLowerCase() !== key,
        );
        setStoredProjects(nextStored);
        persistStoredProjects(nextStored);
        const nextHidden = [...new Set([...hiddenProjects, key])];
        setHiddenProjects(nextHidden);
        persistHiddenProjects(nextHidden);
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

  return (
    <div className="flex h-screen flex-col overflow-hidden">
      <TopBar
        sidebarCollapsed={sidebarCollapsed}
        onToggleSidebar={toggleSidebar}
        onOpenAccount={() => setAccountModalOpen(true)}
        onLogout={() => void logout()}
        onCloseProgram={requestProgramClose}
      />
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden lg:flex-row">
      {/* 移动端顶栏（<1024 隐藏侧栏，改为菜单） */}
      <header className="flex items-center justify-between border-b border-line bg-surface px-4 py-2.5 lg:hidden">
        <Link href="/" className="flex min-w-0 items-center gap-2">
          <img src="/logo.svg" alt="" className="brand-logo h-5 w-auto shrink-0" />
          <span className="text-[15px] font-medium tracking-[0.08em] text-ink">海晏</span>
        </Link>
        <details className="relative">
          <summary className="cursor-pointer list-none rounded-control border border-line px-3 py-1.5 text-xs text-ink">
            菜单
          </summary>
          <div className="absolute right-0 z-40 mt-2 w-56 rounded-card border border-line bg-surface p-1.5 shadow-card">
            <Link href="/" className="block rounded-control px-2 py-1.5 text-xs text-ink hover:bg-accent-weak">
              对话
            </Link>
            <Link href="/new" className="block rounded-control px-2 py-1.5 text-xs text-ink hover:bg-accent-weak">
              新建任务
            </Link>
            <Link
              href="/library"
              className="block rounded-control px-2 py-1.5 text-xs text-ink hover:bg-accent-weak"
            >
              文档库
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
              插件
            </Link>
            <div className="my-1 border-t border-line" />
            <div className="px-2 pb-1 pt-0.5 text-xs text-ink-muted">项目</div>
            {modules.map((item) => (
              <Link
                key={item.key}
                href={item.href}
                className={`block rounded-control px-2 py-1.5 text-xs hover:bg-accent-weak ${
                  item.key === active ? "text-accent" : "text-ink"
                }`}
              >
                {item.label}
              </Link>
            ))}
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
              onClick={requestProgramClose}
              className="block w-full rounded-control px-2 py-1.5 text-left text-xs text-ink hover:bg-accent-weak"
            >
              关闭程序
            </button>
          </div>
        </details>
      </header>

      {/* Codex 式侧栏（CR-361：左上角可收起；CR-386：收起/展开滑动 + 渐变） */}
      <aside
        aria-hidden={sidebarCollapsed}
        style={{ width: sidebarCollapsed ? 0 : sidebarWidth }}
        className={`relative hidden shrink-0 overflow-hidden border-side-line bg-side text-side-ink lg:flex ${
          resizingSidebar
            ? ""
            : "transition-[width,opacity] duration-300 ease-out motion-reduce:transition-none"
        } ${
          sidebarCollapsed
            ? "pointer-events-none border-r-0 opacity-0"
            : "border-r opacity-100"
        }`}
      >
        <div
          style={{ width: sidebarWidth }}
          className={`flex h-full shrink-0 flex-col transition-[opacity,transform] duration-200 ease-out motion-reduce:transition-none ${
            sidebarCollapsed ? "-translate-x-4 opacity-0" : "translate-x-0 opacity-100"
          }`}
        >
        <div className="flex items-center gap-2 px-3 pb-2 pt-4">
          <Link href="/" className="flex min-w-0 items-center gap-2">
            <img src="/logo.svg" alt="" className="brand-logo h-6 w-auto shrink-0" />
            <span className="text-[16px] font-medium tracking-[0.08em] text-ink">海晏</span>
          </Link>
        </div>

        <div className="space-y-0.5 px-2.5">
          <SideRow href="/" label="对话" icon="chat" active={false} />
          {/* CR-343：仅对话页例外——「对话」项不加重背景 */}
          <SideRow href="/new" label="新建任务" icon="compose" active={active === "new"} />
          {/* 文档库（CR-364）：独立页面，树状浏览历史对话与项目产出文档 */}
          <SideRow href="/library" label="文档库" icon="library" active={active === "library"} />
          {/* 知识库（CR-383）：在文档库下新增；云端随账号 / 本地文件夹两种模式 */}
          <SideRow href="/knowledge" label="知识库" icon="knowledge" active={active === "knowledge"} />
          <SideRow href="/plugins" label="插件" icon="plugins" active={active === "plugins"} />
        </div>

        <div
          ref={restoreSidebarScroll}
          onScroll={(event) => {
            sidebarMemory.scrollTop = event.currentTarget.scrollTop;
          }}
          className="mt-3 min-w-0 flex-1 overflow-x-hidden overflow-y-auto px-2.5 pb-3"
        >
          <div className="flex items-center justify-between px-1.5">
            <button
              type="button"
              onClick={() => setProjectOpen((value) => !value)}
              aria-expanded={projectOpen}
              aria-controls="sidebar-projects"
              className="flex items-center gap-1.5 rounded-control py-0.5 text-[13px] text-side-muted transition-colors hover:text-side-ink"
            >
              <span>项目</span>
              <svg
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.5"
                strokeLinecap="round"
                strokeLinejoin="round"
                className={`h-3 w-3 transition-transform duration-150 ${
                  projectOpen ? "" : "-rotate-90"
                }`}
                aria-hidden="true"
              >
                <path d="M4 6l4 4 4-4" />
              </svg>
            </button>
            <div className="flex items-center gap-0.5">
              <button
                type="button"
                onClick={() => setProjectFilterOpen((value) => !value)}
                aria-label="筛选项目"
                aria-pressed={projectFilterOpen}
                className="group relative flex h-6 w-6 items-center justify-center rounded-control text-side-muted transition-colors hover:bg-side-hover hover:text-side-ink"
              >
                <span className="pointer-events-none absolute right-0 top-full z-50 mt-2 inline-flex h-6 items-center whitespace-nowrap rounded-full bg-[#1f1f1f] px-2 text-[11px] leading-none text-white opacity-0 shadow-card transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100">
                  筛选项目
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
                  <path d="M3 5h10M3 8h10M3 11h10" />
                  <circle cx="6" cy="5" r="1.2" fill="currentColor" stroke="none" />
                  <circle cx="10" cy="8" r="1.2" fill="currentColor" stroke="none" />
                  <circle cx="6.5" cy="11" r="1.2" fill="currentColor" stroke="none" />
                </svg>
              </button>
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

          {projectOpen ? (
            <div id="sidebar-projects" className="mt-1">
              {projectFilterOpen ? (
                <input
                  autoFocus
                  value={projectQuery}
                  onChange={(event) => setProjectQuery(event.target.value)}
                  placeholder="筛选项目"
                  aria-label="筛选项目"
                  className="mb-1 h-7 w-full rounded-control border border-side-line bg-transparent px-2.5 text-[12px] text-side-ink outline-none placeholder:text-side-muted focus:border-side-muted"
                />
              ) : null}
              {visibleProjects.length > 0 ? (
                <div className="space-y-0.5">
                  {visibleProjects.map((name) => (
                    <div
                      key={name}
                      className={`group flex items-center rounded-control pr-1 transition-colors duration-150 ${
                        activeProject === name ? "bg-side-active" : "hover:bg-side-hover"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() =>
                          setActiveProject((previous) => (previous === name ? null : name))
                        }
                        aria-pressed={activeProject === name}
                        title={`只查看「${name}」的最近对话`}
                        className={`flex min-w-0 flex-1 items-center gap-2 px-2.5 py-1 text-left text-[12px] transition-colors duration-150 ${
                          activeProject === name
                            ? "text-side-ink"
                            : "text-side-ink/85 hover:text-side-ink"
                        }`}
                      >
                        <span
                          className="h-1.5 w-1.5 shrink-0 rounded-full bg-side-muted"
                          aria-hidden="true"
                        />
                        <span className="truncate">{name}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => requestDelete("project", name, name)}
                        aria-label={`删除项目 ${name}`}
                        title="删除项目"
                        className="flex h-5 w-5 shrink-0 items-center justify-center rounded-control text-side-muted opacity-0 transition-opacity duration-150 hover:bg-side-active hover:text-danger focus-visible:opacity-100 group-hover:opacity-100 group-focus-within:opacity-100"
                      >
                        <TrashIcon />
                      </button>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="px-2.5 py-1 text-[12px] text-side-muted/80">
                  {projectQuery.trim() ? "没有匹配的项目" : "没有项目"}
                </p>
              )}
            </div>
          ) : null}

          <div className="mt-4 flex items-center justify-between px-1.5">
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
            {activeProject ? (
              <button
                type="button"
                onClick={() => setActiveProject(null)}
                className="rounded-control px-1.5 py-0.5 text-[11px] text-side-muted transition-colors hover:text-side-ink"
              >
                全部
              </button>
            ) : null}
          </div>
          {recentOpen ? (
            <>
              {visibleRecentSessions.length > 0 ? (
                <div id="sidebar-recent" className="space-y-0.5">
                  {visibleRecentSessions.map((session) => {
                    const title = session.title?.trim() || "未命名对话";
                    return (
                      <div
                        key={session.id}
                        className="group flex items-center rounded-control pr-1 transition-colors duration-150 hover:bg-side-hover"
                      >
                        <Link
                          href={`/?session=${encodeURIComponent(session.id)}`}
                          title={title}
                          className="flex min-w-0 flex-1 items-center gap-2 px-2.5 py-[5px] text-[12px] text-side-ink/85 transition-colors duration-150 hover:text-ink"
                        >
                          <span
                            className="h-1.5 w-1.5 shrink-0 rounded-full bg-side-muted"
                            aria-hidden="true"
                          />
                          <span className="truncate">{title}</span>
                        </Link>
                        <button
                          type="button"
                          onClick={() => requestDelete("session", session.id, title)}
                          aria-label={`删除对话 ${title}`}
                          title="删除对话"
                          className="flex h-5 w-5 shrink-0 items-center justify-center rounded-control text-side-muted opacity-0 transition-opacity duration-150 hover:bg-side-active hover:text-danger focus-visible:opacity-100 group-hover:opacity-100 group-focus-within:opacity-100"
                        >
                          <TrashIcon />
                        </button>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <p id="sidebar-recent-empty" className="px-2.5 py-1 text-[12px] text-side-muted/80">
                  无聊天
                </p>
              )}
            </>
          ) : null}

          {modules.length > 0 ? (
            <>
              <div className="mt-4 flex items-center justify-between px-1.5">
                <button
                  type="button"
                  onClick={() => setWorkbenchOpen((value) => !value)}
                  aria-expanded={workbenchOpen}
                  aria-controls="sidebar-workbench"
                  className="flex items-center gap-1.5 rounded-control py-0.5 text-[13px] text-side-muted transition-colors hover:text-side-ink"
                >
                  <span>工作台</span>
                  <svg
                    viewBox="0 0 16 16"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.5"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    className={`h-3 w-3 transition-transform duration-150 ${
                      workbenchOpen ? "" : "-rotate-90"
                    }`}
                    aria-hidden="true"
                  >
                    <path d="M4 6l4 4 4-4" />
                  </svg>
                </button>
              </div>
              {workbenchOpen ? (
                <div id="sidebar-workbench" className="mt-1 space-y-0.5">
                  {modules.map((item) => (
                    <SideRow
                      key={item.key}
                      href={item.href}
                      label={item.label}
                      icon={item.icon}
                      active={active === item.key}
                    />
                  ))}
                </div>
              ) : null}
            </>
          ) : null}
        </div>

        {/* 账号：固定在侧栏左下角——头像 + 账号名称 + 莫比乌斯额度；悬停加深（CR-362/372） */}
        <div className="p-1.5">
          <div className="relative">
            <button
              type="button"
              onClick={() => setAccountOpen((value) => !value)}
              aria-haspopup="menu"
              aria-expanded={accountOpen}
              title={user?.email || ""}
              className={`flex w-full items-center gap-2 rounded-control px-2 py-1 text-left transition-colors duration-150 hover:bg-side-hover ${
                accountOpen ? "bg-side-active" : ""
              }`}
            >
              <AccountAvatar user={user} displayName={displayName} className="h-5 w-5" />
              <span className="min-w-0 flex-1 truncate text-[12px] text-side-ink">
                {displayName}
              </span>
              <QuotaBalance quota={quota} />
            </button>
            {accountOpen ? (
              <>
                <div
                  className="fixed inset-0 z-30"
                  onClick={() => setAccountOpen(false)}
                  aria-hidden="true"
                />
                <AccountMenu
                  onLogout={() => {
                    setAccountOpen(false);
                    void logout();
                  }}
                  onOpenAccountSettings={() => {
                    setAccountOpen(false);
                    setAccountModalOpen(true);
                  }}
                  className="absolute bottom-full left-0 mb-1.5"
                />
              </>
            ) : null}
          </div>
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
            title="拖动调整侧边栏宽度（双击恢复默认）"
            onPointerDown={startSidebarResize}
            onKeyDown={handleSidebarResizeKey}
            onDoubleClick={() => applySidebarWidth(SIDEBAR_DEFAULT_WIDTH)}
            className={`absolute inset-y-0 right-0 z-30 w-1.5 cursor-col-resize touch-none select-none transition-colors hover:bg-side-muted/30 focus-visible:bg-side-muted/40 ${
              resizingSidebar ? "bg-side-muted/40" : ""
            }`}
          />
        ) : null}
      </aside>

      <main className="min-w-0 flex-1 overflow-y-auto [scrollbar-gutter:stable]">
        <div className="mx-auto w-full max-w-[1440px] px-4 py-6 sm:px-6 lg:px-8 lg:py-7 xl:px-12">
          {children}
        </div>
      </main>
      </div>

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
              给项目起个名字，将带着该项目上下文开始新对话。项目名会保存在本机，并随会话同步。
            </p>
            <form
              onSubmit={(event) => {
                event.preventDefault();
                createProject();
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
          aria-label={deleteTarget.kind === "session" ? "删除对话" : "删除项目"}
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
              {deleteTarget.kind === "session" ? "删除对话" : "删除项目"}
            </h2>
            <p className="mt-1 text-xs leading-relaxed text-ink-muted">
              {deleteTarget.kind === "session"
                ? "删除后该对话将从最近列表中移除，且不可恢复。"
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
                {deleteBusy ? "删除中…" : "删除"}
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
            className="flex h-[680px] max-h-[86vh] w-full max-w-[880px] flex-col overflow-hidden rounded-card border border-line bg-surface shadow-card"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-5 py-4">
              <div>
                <h2 className="font-serif text-lg text-ink">账号设置</h2>
                <p className="mt-0.5 text-xs text-ink-muted">
                  管理账号名称、头像、绑定信息、登录密码与助手偏好。
                </p>
              </div>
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
            <div className="flex min-h-0 flex-1 flex-col overflow-hidden px-4 py-3">
              <AccountSettings
                variant="modal"
                onNavigate={() => setAccountModalOpen(false)}
              />
            </div>
          </div>
        </div>
      ) : null}

    </div>
  );
}
