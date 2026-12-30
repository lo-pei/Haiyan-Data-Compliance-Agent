"use client";

import { useEffect, useState } from "react";

import AppShell from "@/components/AppShell";
import CaseLibraryView from "@/components/CaseLibraryView";
import KnowledgeHub from "@/components/KnowledgeHub";
import LawLibraryView, { prefetchLawLibraryData } from "@/components/LawLibraryView";
import { isCaseLibraryBaseName, isLawLibraryBaseName } from "@/lib/knowledgeModules";
import {
  listWorkspaceBases,
  type LocalBaseRead,
} from "@/lib/knowledgeWorkspaceApi";

type KnowledgeView = "home" | "law" | "case" | "custom" | "all";

function ArrowIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
      <path d="M5 15L15 5M7 5h8v8" />
    </svg>
  );
}

function LawBookIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-[18px] w-[18px]" aria-hidden="true">
      <path d="M4 5.5c2.8-1 5.6-1 8 .2 2.4-1.2 5.2-1.2 8-.2v12.8c-2.8-1-5.6-1-8 .2-2.4-1.2-5.2-1.2-8-.2V5.5Z" />
      <path d="M12 5.7v12.8M7 9h2.2M7 12h2.2M14.8 9H17M14.8 12H17" />
    </svg>
  );
}

function NoteIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-[18px] w-[18px]" aria-hidden="true">
      <path d="M6 3.8h8.2L19 8.6v11.6H6V3.8Z" />
      <path d="M14 3.8v5h5M9 12h7M9 15.5h7M9 19h4" />
    </svg>
  );
}

function GridIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-[18px] w-[18px]" aria-hidden="true">
      <rect x="4" y="4" width="6.5" height="6.5" rx="1.5" />
      <rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5" />
      <rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5" />
      <rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5" />
    </svg>
  );
}

function CaseIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-[18px] w-[18px]" aria-hidden="true">
      <path d="M5 8.2h14v11.3H5V8.2Z" />
      <path d="M9.2 8.2V6.4c0-.9.7-1.6 1.6-1.6h2.4c.9 0 1.6.7 1.6 1.6v1.8M9.5 12h5M9.5 15.2h3.4" />
    </svg>
  );
}

function CloudIcon() {
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
      <path d="M4.4 12.2h7.3a2.6 2.6 0 0 0 .5-5.15A4 4 0 0 0 4.7 5.8a3.2 3.2 0 0 0-.3 6.4Z" />
      <path d="M6.4 9.9l1.2 1.2 2.2-2.4" />
    </svg>
  );
}

function HomeError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="mt-8 rounded-card border border-danger/25 bg-danger/5 p-6">
      <p className="text-sm text-danger">知识库加载失败</p>
      <p className="mt-1 text-xs leading-6 text-danger">{message}</p>
      <button
        type="button"
        onClick={onRetry}
        className="mt-4 h-9 rounded-control border border-danger/30 px-3 text-xs text-danger transition-colors hover:bg-danger hover:text-paper"
      >
        重新加载
      </button>
    </div>
  );
}

function HomeSkeleton() {
  return (
    <div className="mt-6 grid gap-4 sm:grid-cols-2" role="status">
      <span className="sr-only">正在加载知识库</span>
      {[0, 1, 2, 3].map((id) => (
        <div key={id} className="h-48 rounded-card border border-line bg-surface" />
      ))}
    </div>
  );
}

const KNOWLEDGE_VIEW_STORAGE_KEY = "idca.knowledge.lastView";
const KNOWLEDGE_VIEWS: KnowledgeView[] = ["home", "law", "case", "custom", "all"];

function isKnowledgeView(value: unknown): value is KnowledgeView {
  return typeof value === "string" && (KNOWLEDGE_VIEWS as string[]).includes(value);
}

function readSavedKnowledgeView(): KnowledgeView {
  try {
    const saved = window.localStorage.getItem(KNOWLEDGE_VIEW_STORAGE_KEY);
    if (isKnowledgeView(saved)) return saved;
  } catch {
    // localStorage 不可用时退回 home
  }
  return "home";
}

function rememberKnowledgeView(view: KnowledgeView): void {
  try {
    window.localStorage.setItem(KNOWLEDGE_VIEW_STORAGE_KEY, view);
  } catch {
    // ignore
  }
}

export default function KnowledgeExperience() {
  // 首屏先渲染 home 以匹配服务端输出；挂载后立即按 hash / 上次离开的子页恢复，避免 hydration 不一致。
  const [view, setView] = useState<KnowledgeView>("home");
  // hash / 上次视图恢复完成前不启动 home 的 bases 加载与法规预取，避免直达 /knowledge#law 时
  // 与 LawLibraryView 各自请求一次 /bases。
  const [viewRestored, setViewRestored] = useState(false);
  const [bases, setBases] = useState<LocalBaseRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    const syncFromHash = () => {
      // 无 hash 时恢复上次离开的知识库子页（如法律法规库），而不是每次回首页重进。
      const hash = window.location.hash.replace("#", "");
      const next = isKnowledgeView(hash) ? hash : readSavedKnowledgeView();
      setView(next);
      rememberKnowledgeView(next);
    };
    const onPopState = (event: PopStateEvent) => {
      const stateView = (event.state || {}).idcaKnowledgeView;
      const hash = window.location.hash.replace("#", "");
      const next = isKnowledgeView(stateView)
        ? stateView
        : isKnowledgeView(hash)
          ? hash
          : "home";
      setView(next);
      rememberKnowledgeView(next);
    };
    syncFromHash();
    setViewRestored(true);
    window.addEventListener("hashchange", syncFromHash);
    window.addEventListener("popstate", onPopState);
    return () => {
      window.removeEventListener("hashchange", syncFromHash);
      window.removeEventListener("popstate", onPopState);
    };
  }, []);

  useEffect(() => {
    // 等 hash / 保存视图恢复完成后再加载首页数据；恢复结果为 law 等子页时由子视图自行加载。
    if (!viewRestored || view !== "home") return;
    let cancelled = false;
    setLoading(true);
    setError("");
    void listWorkspaceBases()
      .then((data) => {
        if (cancelled) return;
        setBases(data.items);
        // 后台预取法规列表与摘要：用户点击「法律法规库」时可直接显示筛选条件与文本
        if (data.items.some((item) => isLawLibraryBaseName(item.name))) {
          void prefetchLawLibraryData();
        }
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "知识库加载失败");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [view, refreshKey, viewRestored]);

  function navigate(next: KnowledgeView) {
    setView(next);
    rememberKnowledgeView(next);
    try {
      // pushState：让鼠标宏/浏览器「上一步/下一步」能回到上一个点击（模块间也可返回）。
      window.history.pushState(
        { idcaKnowledgeView: next },
        "",
        next === "home"
          ? window.location.pathname
          : `${window.location.pathname}#${next}`,
      );
    } catch {
      // 地址栏不可写时不影响模块切换
    }
    if (next === "home") setRefreshKey((value) => value + 1);
  }

  const lawBases = bases.filter((item) => isLawLibraryBaseName(item.name));
  const caseBases = bases.filter((item) => isCaseLibraryBaseName(item.name));
  const customBases = bases.filter(
    (item) => !isLawLibraryBaseName(item.name) && !isCaseLibraryBaseName(item.name),
  );
  const lawNotes = lawBases.reduce((sum, item) => sum + (item.note_count || 0), 0);
  const caseNotes = caseBases.reduce((sum, item) => sum + (item.note_count || 0), 0);
  const customNotes = customBases.reduce((sum, item) => sum + (item.note_count || 0), 0);
  const totalNotes = lawNotes + caseNotes + customNotes;
  const syncedCount = bases.filter((item) => item.sync_enabled).length;

  const modules = [
    {
      id: "law", title: "法律法规库", Icon: LawBookIcon,
      description: "按法域、效力层级与时效检索法规原文。",
      counts: [[lawBases.length, "个法域分库"], [lawNotes, "篇法规笔记"]],
    },
    {
      id: "custom", title: "自定义知识库", Icon: NoteIcon,
      description: "检索个人资料和笔记，提问或查看知识图谱。",
      counts: [[customBases.length, "个知识库"], [customNotes, "篇笔记"]],
    },
    {
      id: "all", title: "全部知识库", Icon: GridIcon,
      description: "统一查看与管理全部知识库。",
      counts: [[bases.length, "个知识库"], [totalNotes, "篇笔记"]],
    },
    {
      id: "case", title: "案例数据库", Icon: CaseIcon,
      description: "按案由、法院和年份检索裁判与教学案例。",
      counts: [[caseNotes, "篇案例"], [caseBases.length, "个案例库"]],
    },
  ] as const;

  return (
    <AppShell active="knowledge" wide={view === "law" || view === "case"}>
      {view === "law" ? (
        <LawLibraryView onBack={() => navigate("home")} />
      ) : view === "case" ? (
        <CaseLibraryView onBack={() => navigate("home")} />
      ) : view === "custom" ? (
        <KnowledgeHub scope="custom" onBack={() => navigate("home")} />
      ) : view === "all" ? (
        <KnowledgeHub scope="all" onBack={() => navigate("home")} />
      ) : (
        <div className="mx-auto w-full max-w-[1180px]">
          <header className="flex flex-wrap items-end justify-between gap-4">
            <div className="min-w-0">
              <h1 className="font-serif text-2xl text-ink">
                知识库
              </h1>
            </div>
            {bases.length > 0 ? (
              <div className="flex items-center gap-2 pb-1 text-xs text-ink-muted">
                <span className="inline-flex items-center gap-2">
                  <CloudIcon />
                  {syncedCount} 个知识库已同步云端
                </span>
              </div>
            ) : null}
          </header>

          {loading && bases.length === 0 ? (
            <HomeSkeleton />
          ) : error && bases.length === 0 ? (
            <HomeError message={error} onRetry={() => setRefreshKey((value) => value + 1)} />
          ) : (
            <>
              {error ? (
                <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs text-danger">
                  <span>知识库列表刷新失败：{error}</span>
                  <button
                    type="button"
                    onClick={() => setRefreshKey((value) => value + 1)}
                    className="h-7 rounded-control border border-danger/30 px-2.5 text-xs text-danger hover:bg-danger hover:text-paper"
                  >
                    重试
                  </button>
                </div>
              ) : null}

              <div className="mt-6 grid gap-4 sm:grid-cols-2">
                {modules.map(({ id, title, description, Icon, counts }) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => navigate(id)}
                    data-knowledge-module={id}
                    data-feature={id === "law" ? "" : undefined}
                    className={"group flex flex-col gap-4 rounded-card border p-5 text-left transition-colors hover:border-accent sm:p-6 " + (
                      id === "law" ? "index-tab border-accent/20 bg-accent-weak" : "border-line bg-surface"
                    )}
                  >
                    <span className="flex w-full items-center gap-2 text-accent">
                      <Icon />
                      <span className="flex-1 text-lg">{title}</span>
                      <ArrowIcon />
                    </span>
                    <span className="flex-1 text-base leading-relaxed text-ink-muted">{description}</span>
                    <span className="flex w-full flex-wrap gap-x-5 gap-y-1 border-t border-ink/10 pt-3 text-sm text-ink-muted">
                      {counts.filter(([value]) => value > 0).map(([value, label]) => (
                        <span key={label}>
                          <span className="mr-1 font-mono text-lg text-ink">{value.toLocaleString("zh-CN")}</span>
                          {label}
                        </span>
                      ))}
                      {counts.every(([value]) => value === 0) && <span>打开{title}</span>}
                    </span>
                  </button>
                ))}
              </div>
            </>
          )}
        </div>
      )}
    </AppShell>
  );
}
