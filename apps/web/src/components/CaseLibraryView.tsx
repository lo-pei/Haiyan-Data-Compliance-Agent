"use client";

import { useEffect, useMemo, useState } from "react";

import { isCaseLibraryBaseName } from "@/lib/knowledgeModules";
import {
  getWorkspaceNote,
  listWorkspaceBases,
  listWorkspaceNotes,
} from "@/lib/knowledgeWorkspaceApi";

type CaseItem = {
  id: string;
  kbId: string;
  title: string;
  folder: string;
  meta: Record<string, string>;
  body: string;
  order: number;
};

const CASE_META_LABELS = ["法域", "案由", "审理法院", "案号 / 引注", "裁判日期", "案件类型", "来源"];

function parseCaseNote(content: string): { meta: Record<string, string>; body: string } {
  const lines = (content || "").replace(/\r\n?/g, "\n").split("\n");
  let index = 0;
  while (index < lines.length) {
    const line = lines[index].trim();
    if (!line || line.startsWith(">")) index += 1;
    else break;
  }
  if (index < lines.length && /^#\s+/.test(lines[index])) index += 1;
  while (index < lines.length && !lines[index].trim()) index += 1;
  const meta: Record<string, string> = {};
  while (index < lines.length && lines[index].trim().startsWith("|")) {
    const cells = lines[index]
      .trim()
      .split("|")
      .slice(1, -1)
      .map((cell) => cell.trim());
    if (cells.length >= 2) {
      const key = cells[0];
      if (key && key !== "字段" && !/^:?-{3,}/.test(key)) meta[key] = cells.slice(1).join("｜");
    }
    index += 1;
  }
  let bodyStart = -1;
  for (let cursor = index; cursor < lines.length; cursor += 1) {
    if (/^##\s*案件全文/.test(lines[cursor].trim())) {
      bodyStart = cursor + 1;
      break;
    }
  }
  return { meta, body: bodyStart === -1 ? "" : lines.slice(bodyStart).join("\n").trim() };
}

function SearchIcon() {
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" className="h-3.5 w-3.5" aria-hidden="true">
      <circle cx="7" cy="7" r="4.2" />
      <path d="M10.2 10.2L13.5 13.5" />
    </svg>
  );
}

function BackIcon() {
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="relative -top-px h-3 w-3" aria-hidden="true">
      <path d="M9.5 3.5L5 8l4.5 4.5" />
    </svg>
  );
}

function CaseSearch({ value, onChange, ariaLabel = "搜索案例" }: { value: string; onChange: (value: string) => void; ariaLabel?: string }) {
  return (
    <div className="flex h-10 w-full items-center gap-2.5 rounded-[10px] bg-surface px-3 text-ink shadow-[0_1px_2px_rgba(20,27,36,0.06),0_8px_22px_rgba(20,27,36,0.06)]">
      <span className="text-ink-muted"><SearchIcon /></span>
      <input
        value={value}
        onChange={(event) => onChange(event.target.value)}
        aria-label={ariaLabel}
        placeholder="搜索案件名称、案由、法院或正文"
        autoComplete="off"
        style={{ outline: "none", boxShadow: "none", appearance: "none" }}
        className="h-full min-w-0 flex-1 appearance-none border-0 bg-transparent p-0 text-[13px] text-ink outline-none ring-0 placeholder:text-ink-muted focus:outline-none focus:ring-0 focus-visible:outline-none"
      />
      {value ? (
        <button type="button" onClick={() => onChange("")} aria-label="清空搜索" className="px-1 text-sm leading-none text-ink-muted hover:text-ink">×</button>
      ) : null}
    </div>
  );
}

export default function CaseLibraryView({ onBack }: { onBack: () => void }) {
  const [cases, setCases] = useState<CaseItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [jurisdiction, setJurisdiction] = useState("all");
  const [activeId, setActiveId] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    void (async () => {
      try {
        const workspace = await listWorkspaceBases();
        const caseBases = workspace.items.filter((base) => isCaseLibraryBaseName(base.name));
        const groups = await Promise.all(
          caseBases.map(async (base) => ({ base, notes: (await listWorkspaceNotes(base.id)).items })),
        );
        const next: CaseItem[] = [];
        let order = 0;
        for (const { base, notes } of groups) {
          for (const note of notes) {
            if (note.folder.trim() === "使用说明" || note.title.startsWith("使用说明 · ")) continue;
            const detail = await getWorkspaceNote(base.id, note.id);
            const parsed = parseCaseNote(detail.content || "");
            next.push({
              id: note.id,
              kbId: base.id,
              title: note.title,
              folder: note.folder,
              meta: parsed.meta,
              body: parsed.body,
              order: order++,
            });
          }
        }
        if (!cancelled) setCases(next);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "案例库加载失败");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  const jurisdictions = useMemo(() => {
    const seen = new Set<string>();
    for (const item of cases) {
      const value = item.meta["法域"]?.trim();
      if (value && value !== "—" && value !== "未知") seen.add(value);
    }
    return [...seen];
  }, [cases]);

  const visible = useMemo(() => {
    const keyword = query.trim().toLowerCase();
    return cases.filter((item) => {
      const jur = item.meta["法域"] || "";
      if (jurisdiction !== "all" && jur !== jurisdiction) return false;
      if (!keyword) return true;
      return `${item.title} ${Object.values(item.meta).join(" ")} ${item.body}`.toLowerCase().includes(keyword);
    });
  }, [cases, query, jurisdiction]);

  const active = activeId ? cases.find((item) => item.id === activeId) ?? null : null;

  return (
    <div className="flex min-h-[600px] flex-col lg:h-[calc(100dvh-56px)] lg:min-h-[520px]" data-case-library="true">
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-line pb-3">
          <button
            type="button"
            onClick={() => (active ? setActiveId(null) : onBack())}
            className="inline-flex items-center gap-1 text-xs text-ink-muted transition-colors hover:text-ink"
          >
            <BackIcon />
            {active ? "返回案例列表" : "返回知识库"}
          </button>
          <span className="text-[11px] text-ink-muted">案例数据库 · {cases.length} 篇案例</span>
        </div>

        {active ? (
          <div className="law-scroll-none mt-4 min-h-0 flex-1 overflow-y-auto overscroll-contain pb-10 pr-3" data-case-detail="true">
            <h1 className="font-serif text-[26px] leading-snug tracking-[-0.01em] text-ink">{active.title}</h1>
            <table className="mt-4 w-full max-w-[820px] border-collapse text-xs">
              <tbody>
                {CASE_META_LABELS.filter((label) => active.meta[label]).map((label, index, list) => (
                  <tr key={label} className={index < list.length - 1 ? "border-b border-line/60" : ""}>
                    <th className="w-[92px] py-2 pr-4 text-left align-top font-normal leading-5 text-ink-muted">{label}</th>
                    <td className="py-2 align-top leading-5 text-ink">{active.meta[label]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="mt-6 max-w-[860px] whitespace-pre-wrap break-words text-[13px] leading-7 text-ink" data-case-body="true">
              {active.body || "暂无正文"}
            </div>
          </div>
        ) : (
          <>
            <div className="mt-4 shrink-0">
              <h1 className="font-serif text-[26px] leading-snug tracking-[-0.01em] text-ink">案例数据库</h1>
              <p className="mt-1 text-xs leading-5 text-ink-muted">按案由、法院、年份检索案例；查看案情、争议焦点与裁判要旨。</p>
              <div className="mt-3"><CaseSearch value={query} onChange={setQuery} /></div>
              <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs" data-case-jurisdictions="true">
                <button type="button" onClick={() => setJurisdiction("all")} aria-pressed={jurisdiction === "all"} className={jurisdiction === "all" ? "text-ink underline decoration-ink decoration-1 underline-offset-4" : "text-ink-muted hover:text-ink"}>全部</button>
                {jurisdictions.map((item) => (
                  <button key={item} type="button" onClick={() => setJurisdiction(item)} aria-pressed={jurisdiction === item} className={jurisdiction === item ? "text-ink underline decoration-ink decoration-1 underline-offset-4" : "text-ink-muted hover:text-ink"}>{item}</button>
                ))}
                <span className="ml-auto font-mono text-[11px] text-ink-muted">{loading ? "加载中…" : `${visible.length} 条`}</span>
              </div>
            </div>

            {error ? (
              <p className="mt-6 text-xs text-danger">{error}</p>
            ) : loading ? (
              <p className="mt-8 text-xs text-ink-muted">加载中…</p>
            ) : visible.length === 0 ? (
              <div className="mt-8 text-xs leading-6 text-ink-muted">
                暂无案例
                {query || jurisdiction !== "all" ? (
                  <button type="button" onClick={() => { setQuery(""); setJurisdiction("all"); }} className="ml-2 underline decoration-line underline-offset-2 hover:text-ink">清除筛选</button>
                ) : null}
              </div>
            ) : (
              <div className="law-scroll-none mt-3 min-h-0 flex-1 overflow-y-auto overscroll-contain pb-10" role="list" aria-label="案例列表">
                {visible.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    role="listitem"
                    data-case-result-id={item.id}
                    title={item.title}
                    onClick={() => setActiveId(item.id)}
                    className="group flex w-full items-center justify-between gap-4 border-b border-line/70 py-2.5 pr-3 text-left"
                  >
                    <span className="min-w-0 flex-1 truncate text-[13px] leading-5 text-ink decoration-line underline-offset-4 group-hover:underline">{item.title}</span>
                    <span className="shrink-0 whitespace-nowrap text-[11px] leading-4 text-ink-muted">
                      {[item.meta["法域"], item.meta["案由"], item.meta["裁判日期"]].filter(Boolean).join(" · ")}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
