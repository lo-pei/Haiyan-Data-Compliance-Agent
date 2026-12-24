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
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-6 w-6" aria-hidden="true">
      <path d="M4 5.5c2.8-1 5.6-1 8 .2 2.4-1.2 5.2-1.2 8-.2v12.8c-2.8-1-5.6-1-8 .2-2.4-1.2-5.2-1.2-8-.2V5.5Z" />
      <path d="M12 5.7v12.8M7 9h2.2M7 12h2.2M14.8 9H17M14.8 12H17" />
    </svg>
  );
}

function NoteIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-6 w-6" aria-hidden="true">
      <path d="M6 3.8h8.2L19 8.6v11.6H6V3.8Z" />
      <path d="M14 3.8v5h5M9 12h7M9 15.5h7M9 19h4" />
    </svg>
  );
}

function GridIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-6 w-6" aria-hidden="true">
      <rect x="4" y="4" width="6.5" height="6.5" rx="1.5" />
      <rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5" />
      <rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5" />
      <rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5" />
    </svg>
  );
}

function CaseIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-6 w-6" aria-hidden="true">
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
      <p className="text-sm font-medium text-danger">知识库加载失败</p>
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
    <div className="mt-8 grid animate-pulse gap-5 lg:grid-cols-12" aria-hidden="true">
      <div className="min-h-[380px] rounded-[22px] bg-[#e9e6e0] lg:col-span-7" />
      <div className="flex flex-col gap-5 lg:col-span-5">
        <div className="min-h-[180px] flex-1 rounded-[22px] bg-[#eeece7]" />
        <div className="min-h-[180px] flex-1 rounded-[22px] bg-[#eeece7]" />
      </div>
    </div>
  );
}

export default function KnowledgeExperience() {
  const [view, setView] = useState<KnowledgeView>("home");
  const [bases, setBases] = useState<LocalBaseRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    const syncFromHash = () => {
      const hash = window.location.hash.replace("#", "");
      setView(
        hash === "law" || hash === "case" || hash === "custom" || hash === "all"
          ? hash
          : "home",
      );
    };
    syncFromHash();
    window.addEventListener("hashchange", syncFromHash);
    return () => window.removeEventListener("hashchange", syncFromHash);
  }, []);

  useEffect(() => {
    if (view !== "home") return;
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
  }, [view, refreshKey]);

  function navigate(next: KnowledgeView) {
    setView(next);
    try {
      window.history.replaceState(
        null,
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
              <h1 className="font-serif text-[32px] leading-tight tracking-[-0.02em] text-ink">
                知识库
              </h1>
            </div>
            {bases.length > 0 ? (
              <div className="flex items-center gap-2 pb-1 text-xs text-ink-muted">
                <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-surface px-3 py-1.5">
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

              <div className="mt-8 grid gap-5 lg:grid-cols-12">
                {/* 法律法规库 */}
                <button
                  type="button"
                  onClick={() => navigate("law")}
                  data-knowledge-module="law"
                  className="group relative flex min-h-[300px] flex-col justify-between overflow-hidden rounded-[22px] bg-ink p-7 text-left text-paper shadow-card transition-[transform,box-shadow] duration-200 hover:-translate-y-0.5 hover:shadow-[0_16px_40px_rgba(20,27,36,0.22)] sm:p-8 lg:col-span-7"
                >
                  <div className="pointer-events-none absolute -right-16 -top-20 h-[300px] w-[300px] rounded-full border border-white/10" aria-hidden="true" />
                  <div className="pointer-events-none absolute -right-6 -top-10 h-[190px] w-[190px] rounded-full border border-white/10" aria-hidden="true" />
                  <div className="pointer-events-none absolute bottom-[-70px] right-4 select-none font-serif text-[190px] leading-none text-white/[0.045]" aria-hidden="true">
                    法
                  </div>
                  <div className="relative">
                    <div className="flex items-start justify-between gap-4">
                      <span className="flex h-11 w-11 items-center justify-center rounded-[14px] border border-white/10 bg-white/[0.07] text-paper">
                        <LawBookIcon />
                      </span>
                      <span className="flex h-9 w-9 items-center justify-center rounded-full border border-white/15 text-paper/70 transition-all duration-200 group-hover:border-white/40 group-hover:bg-white/10 group-hover:text-paper">
                        <ArrowIcon />
                      </span>
                    </div>
                    <h2 className="mt-8 font-serif text-[34px] leading-tight tracking-[-0.01em] sm:text-[38px]">
                      法律法规库
                    </h2>
                    <p className="mt-3 max-w-[460px] text-sm leading-7 text-paper/65">
                      按法域、效力层级与时效检索法规原文。
                    </p>
                  </div>
                  {lawBases.length > 0 || lawNotes > 0 ? (
                    <div className="relative mt-8 flex flex-wrap items-center gap-x-5 gap-y-1 border-t border-white/10 pt-4 text-xs text-paper/55">
                      {lawBases.length > 0 ? (
                        <span>
                          <b className="mr-1 font-mono text-lg font-medium text-paper">{lawBases.length}</b>
                          个法域分库
                        </span>
                      ) : null}
                      {lawNotes > 0 ? (
                        <span>
                          <b className="mr-1 font-mono text-lg font-medium text-paper">{lawNotes}</b>
                          篇法规笔记
                        </span>
                      ) : null}
                    </div>
                  ) : null}
                </button>

                {/* 自定义知识库 / 全部知识库 */}
                <div className="flex flex-col gap-5 lg:col-span-5">
                  <button
                    type="button"
                    onClick={() => navigate("custom")}
                    data-knowledge-module="custom"
                    className="group flex min-h-[140px] flex-1 flex-col justify-between rounded-[22px] border border-line bg-surface p-6 text-left shadow-card transition-[transform,border-color,box-shadow] duration-200 hover:-translate-y-0.5 hover:border-ink/25 hover:shadow-[0_12px_30px_rgba(20,27,36,0.08)]"
                  >
                    <div className="flex items-start justify-between gap-4">
                      <span className="flex h-10 w-10 items-center justify-center rounded-[13px] bg-[#f1f0ed] text-ink">
                        <NoteIcon />
                      </span>
                      <span className="flex h-8 w-8 items-center justify-center rounded-full border border-line text-ink-muted transition-all duration-200 group-hover:border-ink/30 group-hover:bg-ink group-hover:text-paper">
                        <ArrowIcon />
                      </span>
                    </div>
                    <div className="mt-5">
                      <h2 className="font-serif text-[25px] leading-tight text-ink">自定义知识库</h2>
                      <p className="mt-2 text-xs leading-6 text-ink-muted">
                        你的笔记与个人资料库，可检索、问答与查看图谱。
                      </p>
                    </div>
                    {customBases.length > 0 || customNotes > 0 ? (
                      <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line pt-3 text-[11px] text-ink-muted">
                        {customBases.length > 0 ? (
                          <span>
                            <b className="mr-1 font-mono text-sm font-medium text-ink">{customBases.length}</b>
                            个知识库
                          </span>
                        ) : null}
                        {customNotes > 0 ? (
                          <span>
                            <b className="mr-1 font-mono text-sm font-medium text-ink">{customNotes}</b>
                            篇笔记
                          </span>
                        ) : null}
                      </div>
                    ) : null}
                  </button>

                  <button
                    type="button"
                    onClick={() => navigate("all")}
                    data-knowledge-module="all"
                    className="group flex min-h-[140px] flex-1 flex-col justify-between rounded-[22px] border border-line bg-[#f3f1ec] p-6 text-left shadow-card transition-[transform,border-color,box-shadow] duration-200 hover:-translate-y-0.5 hover:border-ink/25 hover:shadow-[0_12px_30px_rgba(20,27,36,0.08)]"
                  >
                    <div className="flex items-start justify-between gap-4">
                      <span className="flex h-10 w-10 items-center justify-center rounded-[13px] bg-surface text-ink shadow-[0_1px_2px_rgba(16,24,40,0.05)]">
                        <GridIcon />
                      </span>
                      <span className="flex h-8 w-8 items-center justify-center rounded-full border border-line text-ink-muted transition-all duration-200 group-hover:border-ink/30 group-hover:bg-ink group-hover:text-paper">
                        <ArrowIcon />
                      </span>
                    </div>
                    <div className="mt-5">
                      <h2 className="font-serif text-[25px] leading-tight text-ink">全部知识库</h2>
                      <p className="mt-2 text-xs leading-6 text-ink-muted">
                        统一查看与管理全部知识库。
                      </p>
                    </div>
                    {bases.length > 0 || totalNotes > 0 ? (
                      <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line pt-3 text-[11px] text-ink-muted">
                        {bases.length > 0 ? (
                          <span>
                            <b className="mr-1 font-mono text-sm font-medium text-ink">{bases.length}</b>
                            个知识库
                          </span>
                        ) : null}
                        {totalNotes > 0 ? (
                          <span>
                            <b className="mr-1 font-mono text-sm font-medium text-ink">{totalNotes}</b>
                            篇笔记
                          </span>
                        ) : null}
                      </div>
                    ) : null}
                  </button>
                </div>
              </div>

              <button
                type="button"
                onClick={() => navigate("case")}
                data-knowledge-module="case"
                className="group mt-5 flex w-full flex-col justify-between gap-5 rounded-[22px] bg-ink p-6 text-left text-paper shadow-card transition-[transform,box-shadow] duration-200 hover:-translate-y-0.5 hover:shadow-[0_16px_40px_rgba(20,27,36,0.22)] sm:p-7"
              >
                <div className="flex items-start justify-between gap-4">
                  <span className="flex h-11 w-11 items-center justify-center rounded-[14px] border border-white/10 bg-white/[0.07] text-paper">
                    <CaseIcon />
                  </span>
                  <span className="flex h-9 w-9 items-center justify-center rounded-full border border-white/15 text-paper/70 transition-all duration-200 group-hover:border-white/40 group-hover:bg-white/10 group-hover:text-paper">
                    <ArrowIcon />
                  </span>
                </div>
                <div>
                  <h2 className="font-serif text-[25px] leading-tight">案例数据库</h2>
                  <p className="mt-2 max-w-[620px] text-xs leading-6 text-paper/60">
                    按案由、法院、年份检索裁判与教学案例。
                  </p>
                </div>
                {caseNotes > 0 || caseBases.length > 0 ? (
                  <div className="flex flex-wrap items-center gap-x-5 gap-y-1 border-t border-white/10 pt-4 text-xs text-paper/55">
                    {caseNotes > 0 ? (
                      <span>
                        <b className="mr-1 font-mono text-sm font-medium text-paper">{caseNotes}</b>
                        篇案例
                      </span>
                    ) : null}
                    {caseBases.length > 0 ? (
                      <span>
                        <b className="mr-1 font-mono text-sm font-medium text-paper">{caseBases.length}</b>
                        个案例库
                      </span>
                    ) : null}
                  </div>
                ) : null}
              </button>
            </>
          )}
        </div>
      )}
    </AppShell>
  );
}
