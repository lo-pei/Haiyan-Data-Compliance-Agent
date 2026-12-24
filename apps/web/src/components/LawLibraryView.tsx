"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import LawBody, { extractLawOutline, type LawOutlineItem } from "@/components/LawBody";
import TooltipHint from "@/components/TooltipHint";
import type { KnowledgeNoteDetail, KnowledgeNoteSummary } from "@/lib/knowledge";
import {
  exportWorkspaceNoteDocx,
  getWorkspaceNote,
  getWorkspaceNoteOriginalInfo,
  listWorkspaceBases,
  listWorkspaceNotes,
  searchWorkspaceNotes,
  type LawOriginalInfo,
  type LocalBaseRead,
} from "@/lib/knowledgeWorkspaceApi";
import {
  LAW_REGIONS,
  isLawLibraryBaseName,
  lawRegionOfFolder,
  simplifyLawName,
  type LawRegion,
} from "@/lib/knowledgeModules";

const STATUS_ORDER = [
  "现行",
  "即将实施",
  "待生效",
  "征求意见稿",
  "草案/审议中",
  "已废止",
  "未通过",
  "已结束",
];
const STATUS_SET = new Set(STATUS_ORDER);
const META_TAGS = new Set(["法条查询", "数据合规", "全文", "目录", "使用说明", "法规目录", "法律原件"]);
const LEVEL_ORDER = [
  "法律",
  "行政法规",
  "部门规章",
  "规范性文件",
  "地方性法规",
  "地方政府规章",
  "司法解释",
  "欧盟条例",
  "欧盟指令",
  "欧盟决定",
  "联邦法律",
  "联邦行政法规",
  "总统行政令",
  "州法律",
  "州行政法规",
  "总统令",
  "国家标准",
  "行业标准",
  "团体标准",
  "国际标准",
  "国际条约",
  "国际软法",
  "行业规则",
  "政策文件",
  "监管问答",
  "监管指南",
  "备案与申报",
  "技术文件",
  "跨境规则",
];
const FEATURED_LAW_ORDER: Record<string, number> = {
  中华人民共和国个人信息保护法: 0,
  中华人民共和国数据安全法: 1,
  中华人民共和国网络安全法: 2,
};
const JUR_PRIORITY = ["中国", "中国香港", "中国澳门", "中国台湾", "欧盟", "美国", "韩国"];
const FILTER_LABEL = "mb-2 block text-[13px] font-semibold leading-5 text-ink";

// 正文（含公布/修正说明括注）字体栈：数字/字母 Times New Roman，中文仿宋。
const FANGSONG_FONT =
  '"Times New Roman", Times, "仿宋_GB2312", "FangSong_GB2312", "仿宋", "FangSong", "STFangsong", serif';

/** CR-450：界面展示「现行有效」；数据标签仍保留「现行」以兼容全部已导入笔记。 */
function statusLabel(status: string): string {
  return status === "现行" ? "现行有效" : status;
}

type LawDoc = {
  id: string;
  kbId: string;
  kbName: string;
  title: string;
  folder: string;
  rawJur: string;
  /** 法域筛选项：只保留国家/地区；非国家值（国际组织/国际标准/层级/状态）为空，不进入法域列表。 */
  jurKey: string;
  level: string;
  region: LawRegion;
  status: string;
  topics: string[];
  hasFull: boolean;
  excerpt: string;
  order: number;
  score?: number;
};

type PanelPosition = {
  left: number;
  width: number;
  top?: number;
  bottom?: number;
  maxHeight: number;
};

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "加载失败，请稍后重试";
}

function levelRank(level: string): number {
  const index = LEVEL_ORDER.indexOf(level);
  return index === -1 ? LEVEL_ORDER.length : index;
}

function toLawDoc(note: KnowledgeNoteSummary, base: LocalBaseRead, order: number): LawDoc {
  const parts = (note.folder || "").split("/");
  const rawJur = parts[0] || "";
  const level = parts.slice(1).join("/") || "";
  // 法域只允许国家/地区：国际组织/国际标准/任何效力层级值/时效状态值都不混入法域筛选。
  const jurKey =
    !rawJur ||
    rawJur === "国际组织" ||
    rawJur === "国际标准" ||
    LEVEL_ORDER.includes(rawJur) ||
    STATUS_SET.has(rawJur) ||
    META_TAGS.has(rawJur) ||
    rawJur === "使用说明"
      ? ""
      : rawJur;
  const status = STATUS_ORDER.find((item) => note.tags.includes(item)) || "";
  const topics = note.tags.filter(
    (tag) =>
      !META_TAGS.has(tag) &&
      tag !== rawJur &&
      tag !== level &&
      !STATUS_SET.has(tag),
  );
  return {
    id: note.id,
    kbId: base.id,
    kbName: base.name,
    title: note.title,
    folder: note.folder,
    rawJur,
    jurKey,
    level,
    region: lawRegionOfFolder(note.folder),
    status,
    topics,
    hasFull: note.tags.includes("全文"),
    excerpt: note.excerpt || "",
    order,
  };
}

/**
 * 从笔记中仅取「法规信息表」字段与 `## 条文全文` 之后的正文；
 * 不展示「要点 / 要旨」「缺失 / 待核」「条文全文」等标题及说明。
 */
function parseLawNoteContent(content: string): {
  meta: Record<string, string>;
  body: string;
} {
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
    const raw = lines[index].trim();
    const cells = raw.split("|").slice(1, -1).map((cell) => cell.trim());
    if (cells.length >= 2) {
      const key = cells[0];
      const value = cells.slice(1).join("｜");
      if (key && key !== "字段" && !/^:?-{3,}/.test(key)) meta[key] = value;
    }
    index += 1;
  }

  let bodyStart = -1;
  for (let cursor = index; cursor < lines.length; cursor += 1) {
    if (/^##\s*条文全文/.test(lines[cursor].trim())) {
      bodyStart = cursor + 1;
      break;
    }
  }
  if (bodyStart === -1) return { meta, body: "" };
  return { meta, body: lines.slice(bodyStart).join("\n").trim() };
}

type LawHistoryEntry = { date: string; label: string; text: string };
type LawVersionItem = {
  date: string;
  label: string;
  detail: string;
  current: boolean;
  target: LawDoc | null;
  unlisted: boolean;
};

/** 按法律内容自动识别历史沿革：版本说明（来源库要点）+ 公布/施行日期 + 时效状态。 */
function buildLawHistory(
  meta: Record<string, string>,
  title: string,
  content: string,
): LawHistoryEntry[] {
  const dateParts = (meta["公布 / 施行"] || "").split(" / ");
  const clean = (value: string | undefined) => {
    const text = (value || "").trim();
    return !text || text === "未知" ? "" : text;
  };
  const publishDate = clean(meta["公布日期"] || dateParts[0]);
  const effectiveDate = clean(meta["施行日期"] || dateParts[1]);
  const issuer = clean(meta["发布机关"]);
  const status = clean(meta["时效状态"]);

  const versions: string[] = [];
  for (const match of content.matchAll(/版本说明[：:]\s*([^｜|\n>]+)/g)) {
    const value = match[1].trim();
    if (value && value !== "未知" && !versions.includes(value)) versions.push(value);
  }
  const titleVersion = title.match(/（([^（）]*(?:修正|修订|废止|试行|草案)[^（）]*)）/);
  if (titleVersion && !versions.includes(titleVersion[1])) versions.push(titleVersion[1]);

  const entries: LawHistoryEntry[] = [];
  for (const version of versions) {
    entries.push({ date: "", label: "版本", text: version });
  }
  if (publishDate) {
    entries.push({
      date: publishDate,
      label: "公布",
      text: issuer ? `${issuer}公布` : "公布",
    });
  }
  if (effectiveDate) {
    entries.push({ date: effectiveDate, label: "施行", text: "" });
  }
  if (status) {
    entries.push({ date: "", label: "时效", text: statusLabel(status) });
  }
  return entries;
}

function titleBigrams(title: string): Set<string> {
  const cleaned = title
    .replace(/^中华人民共和国/, "")
    .replace(/[（）()《》〈〉\s·、，,。；;：:]/g, "")
    .replace(/(?:关于|的|若干规定|规定|办法|决定|解释|条例|法)$/g, "");
  const grams = new Set<string>();
  for (let index = 0; index < cleaned.length - 1; index += 1) {
    const gram = cleaned.slice(index, index + 2);
    if (!["中华", "华人", "人民", "民共", "共和", "和国"].includes(gram)) grams.add(gram);
  }
  return grams;
}

/** 相关法规：主题重合优先，其次标题二元词重合、同法域/同层级；不足时用同法域同层级补齐。 */
function relatedLawDocs(active: LawDoc, docs: LawDoc[]): LawDoc[] {
  const activeGrams = titleBigrams(active.title);
  const activeTopics = new Set(active.topics);
  const scored: { doc: LawDoc; score: number }[] = [];
  for (const doc of docs) {
    if (doc.id === active.id) continue;
    const sharedTopics = doc.topics.reduce(
      (count, item) => count + (activeTopics.has(item) ? 1 : 0),
      0,
    );
    let titleOverlap = 0;
    for (const gram of titleBigrams(doc.title)) {
      if (activeGrams.has(gram)) titleOverlap += 1;
    }
    const sameJur = doc.jurKey && doc.jurKey === active.jurKey ? 1 : 0;
    const sameLevel = doc.level === active.level ? 0.4 : 0;
    const score = sharedTopics * 3 + titleOverlap * 0.9 + sameJur * 0.6 + sameLevel;
    if (score > 0) scored.push({ doc, score });
  }
  scored.sort((a, b) => b.score - a.score || a.doc.order - b.doc.order);
  const picked = scored.slice(0, 6).map((item) => item.doc);
  if (picked.length < 6) {
    for (const doc of docs) {
      if (picked.length >= 6) break;
      if (doc.id === active.id || picked.some((item) => item.id === doc.id)) continue;
      if (doc.jurKey === active.jurKey && doc.level === active.level) picked.push(doc);
    }
  }
  return picked;
}

function SearchIcon() {
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" className="h-3.5 w-3.5" aria-hidden="true">
      <circle cx="7" cy="7" r="4.2" />
      <path d="M10.2 10.2L14 14" />
    </svg>
  );
}

function BackIcon() {
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="relative -top-px h-3.5 w-3.5" aria-hidden="true">
      <path d="M9.5 3.5L5 8l4.5 4.5" />
    </svg>
  );
}

function ChevronIcon() {
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="pointer-events-none h-3 w-3" aria-hidden="true">
      <path d="M4 6l4 4 4-4" />
    </svg>
  );
}

function ArrowUpIcon() {
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
      <path d="M8 12.5V3.5M4 7.5l4-4 4 4" />
    </svg>
  );
}

function DownloadIcon() {
  return (
    <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
      <path d="M8 2.5v8M4.8 7.5L8 10.7l3.2-3.2M2.8 13.2h10.4" />
    </svg>
  );
}

function SuccessCheckIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="none" className="h-[18px] w-[18px] shrink-0" aria-hidden="true">
      <circle cx="10" cy="10" r="8.2" fill="currentColor" opacity="0.14" />
      <circle cx="10" cy="10" r="8.2" stroke="currentColor" strokeWidth="1.5" />
      <path d="M6.3 10.3l2.5 2.5 4.9-5.2" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || "");
      const comma = result.indexOf(",");
      resolve(comma >= 0 ? result.slice(comma + 1) : result);
    };
    reader.onerror = () => reject(reader.error || new Error("读取导出文件失败"));
    reader.readAsDataURL(blob);
  });
}

function safeDocxName(title: string): string {
  const cleaned = (title || "")
    .replace(/[\\/:*?"<>|\r\n]+/g, "_")
    .trim()
    .replace(/[ .]+$/g, "")
    .slice(0, 90);
  return `${cleaned || "法律法规"}.docx`;
}

type DesktopBridge = {
  saveFileToDesktop?: (
    fileName: string,
    base64: string,
  ) => Promise<{ ok: boolean; path?: string; error?: string }>;
};

function choiceClass(active: boolean): string {
  return `text-xs leading-5 transition-colors duration-150 ${
    active
      ? "font-medium text-ink underline decoration-ink decoration-1 underline-offset-4"
      : "text-ink-muted hover:text-ink"
  }`;
}

/**
 * 自定义下拉（CR-446）：不使用系统 select/蓝色高亮；与项目一致的中性色浮层、细线触发区，
 * 浮层 fixed 定位（不被侧栏滚动容器裁切），点击外部 / Esc / 滚动页面自动关闭。
 */
function LineSelect({
  label,
  value,
  options,
  allLabel,
  formatLabel,
  onChange,
}: {
  label: string;
  value: string;
  options: string[];
  allLabel: string;
  formatLabel?: (value: string) => string;
  onChange: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState<PanelPosition | null>(null);
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const display = (item: string) => (formatLabel ? formatLabel(item) : item);
  const items = [{ value: "all", label: allLabel }, ...options.map((item) => ({ value: item, label: display(item) }))];
  const currentLabel = value === "all" ? allLabel : display(value);

  function close() {
    setOpen(false);
    setPosition(null);
  }

  function toggle() {
    if (open) {
      close();
      return;
    }
    const rect = buttonRef.current?.getBoundingClientRect();
    if (!rect) return;
    const gap = 6;
    const margin = 12;
    const spaceBelow = window.innerHeight - rect.bottom - gap - margin;
    const spaceAbove = rect.top - gap - margin;
    const openUp = spaceBelow < 200 && spaceAbove > spaceBelow;
    const maxHeight = Math.max(120, Math.min(300, openUp ? spaceAbove : spaceBelow));
    setPosition({
      left: rect.left,
      width: Math.max(rect.width, 210),
      maxHeight,
      ...(openUp
        ? { bottom: window.innerHeight - rect.top + gap }
        : { top: rect.bottom + gap }),
    });
    setOpen(true);
  }

  useEffect(() => {
    if (!open) return;
    const onPointer = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (target && (buttonRef.current?.contains(target) || panelRef.current?.contains(target))) {
        return;
      }
      setOpen(false);
      setPosition(null);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        setPosition(null);
      }
    };
    const onScroll = (event: Event) => {
      const target = event.target as Node | null;
      if (target && panelRef.current?.contains(target)) return;
      setOpen(false);
      setPosition(null);
    };
    const onResize = () => {
      setOpen(false);
      setPosition(null);
    };
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("keydown", onKey);
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onResize);
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", onResize);
    };
  }, [open]);

  return (
    <div>
      <div className={FILTER_LABEL}>{label}</div>
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={label}
        onClick={toggle}
        className="flex h-8 w-full items-center justify-between gap-2 border-b border-line bg-transparent px-0 text-left text-xs text-ink outline-none transition-colors duration-150 hover:border-ink/40 focus-visible:border-ink"
      >
        <span className="truncate">{currentLabel}</span>
        <span className={`shrink-0 text-ink-muted transition-transform duration-150 ${open ? "rotate-180" : ""}`}>
          <ChevronIcon />
        </span>
      </button>
      {open && position ? (
        <div
          ref={panelRef}
          role="listbox"
          aria-label={label}
          data-law-dropdown={label}
          className="law-scroll-thin fixed z-[80] flex flex-col gap-1.5 overflow-y-auto overscroll-contain rounded-[10px] bg-surface p-1.5 shadow-[0_12px_32px_rgba(20,27,36,0.14)]"
          style={{
            left: position.left,
            width: position.width,
            maxHeight: position.maxHeight,
            ...(position.top !== undefined ? { top: position.top } : { bottom: position.bottom }),
          }}
        >
          {items.map((item) => {
            const selected = item.value === value;
            return (
              <button
                key={item.value}
                type="button"
                role="option"
                aria-selected={selected}
                onClick={() => {
                  onChange(item.value);
                  close();
                }}
                className={`flex w-full items-center justify-between gap-2 rounded-[6px] px-2.5 py-1.5 text-left text-xs leading-5 transition-colors duration-150 ${
                  selected
                    ? "bg-[#f1f0ed] font-medium text-ink"
                    : "text-ink-muted hover:bg-[#f6f4f1] hover:text-ink"
                }`}
              >
                <span className="truncate">{item.label}</span>
                {selected ? (
                  <span className="shrink-0 text-[10px] text-ink" aria-hidden="true">
                    ✓
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

type LawLibraryData = {
  bases: LocalBaseRead[];
  docs: LawDoc[];
  loadedAt: number;
};

const LAW_LIBRARY_CACHE_TTL_MS = 60_000;
let lawLibraryCache: LawLibraryData | null = null;
let lawLibraryInFlight: Promise<LawLibraryData> | null = null;

async function fetchLawLibraryData(): Promise<LawLibraryData> {
  const workspace = await listWorkspaceBases();
  const lawBases = workspace.items.filter((item) => isLawLibraryBaseName(item.name));
  const results = await Promise.all(
    lawBases.map(async (base) => ({
      base,
      notes: (await listWorkspaceNotes(base.id)).items,
    })),
  );
  const nextDocs: LawDoc[] = [];
  let order = 0;
  for (const { base, notes } of results) {
    for (const note of notes) {
      // 「使用说明」保留在各分库中供知识库工作区阅读，不混入法规列表
      if (note.folder.trim() === "使用说明" || note.title.startsWith("使用说明 · ")) {
        continue;
      }
      nextDocs.push(toLawDoc(note, base, order));
      order += 1;
    }
  }
  // 目录顺序：法域 → 效力层级（法律/行政法规/…优先）→ 核心法（个保法、数安法、网安法）→ 含全文优先 → 名称
  nextDocs.sort((a, b) => {
    const regionDiff = LAW_REGIONS.indexOf(a.region) - LAW_REGIONS.indexOf(b.region);
    if (regionDiff !== 0) return regionDiff;
    const levelDiff = levelRank(a.level) - levelRank(b.level);
    if (levelDiff !== 0) return levelDiff;
    const featuredA = FEATURED_LAW_ORDER[a.title] ?? 99;
    const featuredB = FEATURED_LAW_ORDER[b.title] ?? 99;
    if (featuredA !== featuredB) return featuredA - featuredB;
    const fullDiff = Number(b.hasFull) - Number(a.hasFull);
    if (fullDiff !== 0) return fullDiff;
    return a.title.localeCompare(b.title, "zh-CN") || a.order - b.order;
  });
  const data: LawLibraryData = { bases: lawBases, docs: nextDocs, loadedAt: Date.now() };
  lawLibraryCache = data;
  return data;
}

function getLawLibraryData(force = false): Promise<LawLibraryData> {
  if (force) {
    lawLibraryCache = null;
    lawLibraryInFlight = null;
  }
  if (!force && lawLibraryCache && Date.now() - lawLibraryCache.loadedAt < LAW_LIBRARY_CACHE_TTL_MS) {
    return Promise.resolve(lawLibraryCache);
  }
  if (lawLibraryInFlight) return lawLibraryInFlight;
  const promise = fetchLawLibraryData().finally(() => {
    if (lawLibraryInFlight === promise) lawLibraryInFlight = null;
  });
  lawLibraryInFlight = promise;
  return promise;
}

/** 首页加载后预取法规列表/摘要，点击「法律法规库」时可直接显示；失败不影响页面，进入模块会重试。 */
export async function prefetchLawLibraryData(): Promise<void> {
  try {
    await getLawLibraryData();
  } catch {
    // 预取失败时由模块内加载流程正常重试并展示错误
  }
}

function LawDocSidebar({
  loading,
  outline,
  timeline,
  amendmentCount,
  hasOrigin,
  related,
  activeOutline,
  onSelectOutline,
  onOpenVersion,
  onOpenRelated,
  onBackToSearch,
}: {
  loading: boolean;
  outline: LawOutlineItem[];
  timeline: LawVersionItem[];
  amendmentCount: number;
  hasOrigin: boolean;
  related: LawDoc[];
  activeOutline: number;
  onSelectOutline: (item: LawOutlineItem) => void;
  onOpenVersion: (doc: LawDoc) => void;
  onOpenRelated: (doc: LawDoc) => void;
  onBackToSearch: () => void;
}) {
  const SECTION_LABEL = "block text-[13px] font-semibold leading-5 text-ink";
  return (
    <div className="flex min-h-0 flex-1 flex-col" data-law-doc-sidebar="true">
      <div className="flex h-7 shrink-0 items-center">
        <button
          type="button"
          onClick={onBackToSearch}
          aria-label="返回检索"
          title="返回检索"
          className="inline-flex h-7 items-center gap-1 text-xs text-ink-muted transition-colors hover:text-ink"
        >
          <BackIcon />
          返回
        </button>
      </div>
      <div className="law-scroll-none mt-3 min-h-0 flex-1 overflow-y-auto overscroll-contain border-t border-line pb-8 pr-3 pt-4">
        <section data-law-sidebar-section="toc">
          <div className={SECTION_LABEL}>目录</div>
          {loading ? (
            <p className="py-2 text-xs leading-5 text-ink-muted">加载中…</p>
          ) : outline.length > 0 ? (
            <div className="mt-1 flex flex-col">
              {outline.map((item) => {
                const indent =
                  item.level === "zhang" || item.level === "heading" || item.level === "article"
                    ? 10
                    : item.level === "jie"
                      ? 20
                      : 0;
                const active = activeOutline === item.index;
                return (
                  <button
                    key={`${item.index}-${item.text}`}
                    type="button"
                    data-law-toc-index={item.index}
                    data-law-toc-level={item.level}
                    onClick={() => onSelectOutline(item)}
                    title={item.text}
                    style={{ paddingLeft: indent + 2 }}
                    className={`flex w-full items-center justify-between gap-2 border-b border-line/60 py-1.5 pr-1 text-left text-xs leading-5 transition-colors duration-150 ${
                      active ? "font-medium text-ink" : "text-ink-muted hover:text-ink"
                    }`}
                  >
                    <span className="truncate">{item.text}</span>
                    {active ? (
                      <span className="h-1 w-1 shrink-0 rounded-full bg-ink" aria-hidden="true" />
                    ) : null}
                  </button>
                );
              })}
            </div>
          ) : (
            <p className="py-2 text-xs leading-5 text-ink-muted">暂无可识别目录</p>
          )}
        </section>

        <section className="mt-5 border-t border-line pt-4" data-law-sidebar-section="history">
          <div className="flex items-baseline justify-between gap-2">
            <span className={SECTION_LABEL}>历史沿革</span>
            {hasOrigin ? (
              <span className="text-[11px] leading-5 text-ink-muted" data-law-history-count="true">
                {amendmentCount > 0 ? `共 ${amendmentCount} 次修改` : "未修改"}
              </span>
            ) : null}
          </div>
          {loading ? (
            <p className="py-2 text-xs leading-5 text-ink-muted">加载中…</p>
          ) : timeline.length > 0 ? (
            <div className="relative ml-[3px] mt-2 flex flex-col gap-3.5 border-l border-line pl-3">
              {timeline.map((event, index) => {
                const targetDoc = event.target;
                const body = (
                  <>
                    <span className="block text-[11px] leading-5 text-ink-muted">
                      {event.date || "—"}
                    </span>
                    <span className="block text-xs leading-5">
                      <span
                        className={`font-medium ${
                          targetDoc
                            ? "text-ink underline decoration-line underline-offset-4 group-hover:decoration-ink"
                            : event.current || event.unlisted
                              ? "text-ink"
                              : "text-ink-muted"
                        }`}
                      >
                        {event.label}
                      </span>
                      {event.current ? (
                        <span className="ml-1.5 rounded-[4px] bg-[#f0eee9] px-1.5 py-0.5 text-[10px] text-ink-muted">
                          当前版本
                        </span>
                      ) : targetDoc ? (
                        <span className="ml-1.5 text-[11px] text-ink-muted">查看该版本 →</span>
                      ) : event.unlisted ? (
                        <span className="ml-1.5 text-[11px] text-ink-muted">（未列入）</span>
                      ) : null}
                    </span>
                    {event.detail ? (
                      <span
                        className="mt-0.5 line-clamp-2 block text-[11px] leading-4 text-ink-muted"
                        title={event.detail}
                      >
                        {event.detail}
                      </span>
                    ) : null}
                  </>
                );
                return (
                  <div key={`${event.date}-${event.label}-${index}`} className="relative">
                    <span
                      className="absolute -left-[15px] top-[7px] h-[5px] w-[5px] rounded-full bg-ink"
                      aria-hidden="true"
                    />
                    {targetDoc ? (
                      <button
                        type="button"
                        data-law-history-date={event.date}
                        data-law-history-state="version"
                        onClick={() => onOpenVersion(targetDoc)}
                        className="group block w-full text-left"
                      >
                        {body}
                      </button>
                    ) : (
                      <div
                        data-law-history-date={event.date}
                        data-law-history-state={
                          event.current ? "current" : event.unlisted ? "unlisted" : "event"
                        }
                      >
                        {body}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ) : (
            <p className="py-2 text-xs leading-5 text-ink-muted">暂无历史沿革信息</p>
          )}
        </section>

        <section className="mt-5 border-t border-line pt-4" data-law-sidebar-section="related">
          <div className={SECTION_LABEL}>相关法规</div>
          {related.length > 0 ? (
            <div className="mt-1 flex flex-col">
              {related.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  data-law-related-id={item.id}
                  onClick={() => onOpenRelated(item)}
                  title={item.title}
                  className="group flex w-full flex-col gap-0.5 border-b border-line/60 py-2 text-left"
                >
                  <span className="block w-full truncate text-xs leading-5 text-ink underline-offset-4 group-hover:underline">
                    {simplifyLawName(item.title)}
                  </span>
                  <span className="block w-full truncate text-[11px] leading-4 text-ink-muted">
                    {item.jurKey || item.rawJur}
                    {item.level ? ` · ${item.level}` : ""}
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <p className="py-2 text-xs leading-5 text-ink-muted">暂无相关法规</p>
          )}
        </section>
      </div>
    </div>
  );
}

export default function LawLibraryView({ onBack }: { onBack: () => void }) {
  const [bases, setBases] = useState<LocalBaseRead[]>(() => lawLibraryCache?.bases ?? []);
  const [docs, setDocs] = useState<LawDoc[]>(() => lawLibraryCache?.docs ?? []);
  const [loading, setLoading] = useState(() => !lawLibraryCache);
  const [error, setError] = useState("");
  const [reloadKey, setReloadKey] = useState(0);

  const [query, setQuery] = useState("");
  const [jurisdiction, setJurisdiction] = useState("all");
  const [level, setLevel] = useState("all");
  const [status, setStatus] = useState("all");

  const [searchHits, setSearchHits] = useState<LawDoc[] | null>(null);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState("");

  const [openedIds, setOpenedIds] = useState<string[]>([]);
  const [activeTab, setActiveTab] = useState<string>("search");

  const [detail, setDetail] = useState<KnowledgeNoteDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [detailReloadKey, setDetailReloadKey] = useState(0);
  const detailCacheRef = useRef<Map<string, KnowledgeNoteDetail>>(new Map());
  const contentRef = useRef<HTMLDivElement | null>(null);
  const [docxBusy, setDocxBusy] = useState(false);
  const [docxNotice, setDocxNotice] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const docxNoticeTimerRef = useRef<number | null>(null);
  const [activeOutline, setActiveOutline] = useState(-1);
  const [originInfo, setOriginInfo] = useState<LawOriginalInfo | null>(null);
  const [sourcePromulgation, setSourcePromulgation] = useState("");
  const [originResolved, setOriginResolved] = useState(false);

  const trimmedQuery = query.trim();

  // 加载 7 个法域分库及全部法规笔记摘要（带模块级缓存；从首页预取后进入可直接显示）
  useEffect(() => {
    let cancelled = false;
    const cached = lawLibraryCache;
    if (cached && reloadKey === 0 && Date.now() - cached.loadedAt < LAW_LIBRARY_CACHE_TTL_MS) {
      setBases(cached.bases);
      setDocs(cached.docs);
      setLoading(false);
      setError("");
      return;
    }
    setLoading(true);
    setError("");
    void getLawLibraryData(reloadKey > 0)
      .then((data) => {
        if (cancelled) return;
        setBases(data.bases);
        setDocs(data.docs);
      })
      .catch((err) => {
        if (!cancelled) setError(errorText(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  const jurOptions = useMemo(() => {
    const counts = new Map<string, number>();
    for (const doc of docs) {
      if (doc.jurKey) counts.set(doc.jurKey, (counts.get(doc.jurKey) || 0) + 1);
    }
    // 法域按 A-Z（中文按拼音）排列，不再按数量/优先级打乱。
    const collator = new Intl.Collator("zh-CN", { usage: "sort", collation: "pinyin", sensitivity: "base" });
    return [...counts.keys()].sort((a, b) => collator.compare(a, b));
  }, [docs]);

  // 级联筛选：选定法域后，效力层级只呈现该法域实际存在的层级（如中国不出现州法律/欧盟指令）；
  // 再选定层级后，时效状态也只呈现当前法域+层级下实际存在的状态。
  const jurisdictionScopeDocs = useMemo(
    () => (jurisdiction === "all" ? docs : docs.filter((doc) => doc.jurKey === jurisdiction)),
    [docs, jurisdiction],
  );

  const levelOptions = useMemo(() => {
    const counts = new Map<string, number>();
    for (const doc of jurisdictionScopeDocs) {
      if (doc.level) counts.set(doc.level, (counts.get(doc.level) || 0) + 1);
    }
    return [...counts.entries()]
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "zh-CN"))
      .map(([value]) => value);
  }, [jurisdictionScopeDocs]);

  const statusScopeDocs = useMemo(
    () =>
      level === "all"
        ? jurisdictionScopeDocs
        : jurisdictionScopeDocs.filter((doc) => doc.level === level),
    [jurisdictionScopeDocs, level],
  );

  const statusOptions = useMemo(
    () => STATUS_ORDER.filter((item) => statusScopeDocs.some((doc) => doc.status === item)),
    [statusScopeDocs],
  );

  useEffect(() => {
    if (level !== "all" && !levelOptions.includes(level)) setLevel("all");
  }, [levelOptions, level]);

  useEffect(() => {
    if (status !== "all" && !statusOptions.includes(status)) setStatus("all");
  }, [statusOptions, status]);

  // 关键词全文检索：跨 7 个分库检索后按当前筛选条件收窄（输入防抖 260ms）
  useEffect(() => {
    if (!trimmedQuery) {
      setSearchHits(null);
      setSearchLoading(false);
      setSearchError("");
      return;
    }
    let cancelled = false;
    setSearchHits(null);
    setSearchLoading(true);
    setSearchError("");
    const timer = window.setTimeout(() => {
      void (async () => {
        try {
          const results = await Promise.all(
            bases.map((base) => searchWorkspaceNotes(base.id, trimmedQuery, 30)),
          );
          if (cancelled) return;
          const byId = new Map(docs.map((doc) => [doc.id, doc]));
          const ordered: LawDoc[] = [];
          const seen = new Set<string>();
          for (const result of results) {
            for (const hit of result.items) {
              if (seen.has(hit.note_id)) continue;
              seen.add(hit.note_id);
              const doc = byId.get(hit.note_id);
              if (!doc) continue;
              ordered.push({
                ...doc,
                excerpt: hit.snippet || doc.excerpt,
                score: hit.score,
              });
            }
          }
          setSearchHits(ordered);
        } catch (err) {
          if (!cancelled) setSearchError(errorText(err));
        } finally {
          if (!cancelled) setSearchLoading(false);
        }
      })();
    }, 260);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [trimmedQuery, bases, docs]);

  const visibleDocs = useMemo(() => {
    const source = trimmedQuery ? (searchHits ?? []) : docs;
    return source.filter((doc) => {
      if (jurisdiction !== "all" && doc.jurKey !== jurisdiction) return false;
      if (level !== "all" && doc.level !== level) return false;
      if (status !== "all" && doc.status !== status) return false;
      return true;
    });
  }, [trimmedQuery, searchHits, docs, jurisdiction, level, status]);

  const openedDocs = useMemo(
    () =>
      openedIds
        .map((id) => docs.find((doc) => doc.id === id))
        .filter((doc): doc is LawDoc => Boolean(doc)),
    [openedIds, docs],
  );

  const activeDoc = useMemo(
    () => (activeTab === "search" ? null : openedDocs.find((doc) => doc.id === activeTab) ?? null),
    [activeTab, openedDocs],
  );
  const showingSearch = activeTab === "search" || !activeDoc;

  function openLaw(doc: LawDoc) {
    setOpenedIds((previous) => (previous.includes(doc.id) ? previous : [...previous, doc.id]));
    setActiveTab(doc.id);
  }

  function closeTab(id: string) {
    setOpenedIds((previous) => previous.filter((item) => item !== id));
    if (activeTab === id) setActiveTab("search");
  }

  useEffect(() => {
    if (!activeDoc) {
      setDetail(null);
      setDetailError("");
      setDetailLoading(false);
      return;
    }
    const cachedDetail =
      detailReloadKey === 0 ? detailCacheRef.current.get(activeDoc.id) : undefined;
    if (cachedDetail) {
      setDetail(cachedDetail);
      setDetailError("");
      setDetailLoading(false);
      return;
    }
    let cancelled = false;
    setDetailLoading(true);
    setDetailError("");
    setDetail(null);
    void getWorkspaceNote(activeDoc.kbId, activeDoc.id)
      .then((result) => {
        if (cancelled) return;
        detailCacheRef.current.set(activeDoc.id, result);
        setDetail(result);
      })
      .catch((err) => {
        if (!cancelled) {
          setDetail(null);
          setDetailError(errorText(err));
        }
      })
      .finally(() => {
        if (!cancelled) setDetailLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeDoc, detailReloadKey]);

  useEffect(() => {
    contentRef.current?.scrollTo({ top: 0 });
  }, [activeTab, trimmedQuery, jurisdiction, level, status]);

  useEffect(
    () => () => {
      if (docxNoticeTimerRef.current) window.clearTimeout(docxNoticeTimerRef.current);
    },
    [],
  );

  useEffect(() => {
    setActiveOutline(-1);
  }, [activeDoc?.id]);

  useEffect(() => {
    let cancelled = false;
    setOriginInfo(null);
    setSourcePromulgation("");
    setOriginResolved(false);
    if (!activeDoc) {
      setOriginResolved(true);
      return;
    }
    void getWorkspaceNoteOriginalInfo(activeDoc.kbId, activeDoc.id)
      .then((result) => {
        if (cancelled) return;
        setOriginInfo(result.original);
        setSourcePromulgation(result.source_promulgation || "");
      })
      .catch(() => {
        if (!cancelled) {
          setOriginInfo(null);
          setSourcePromulgation("");
        }
      })
      .finally(() => {
        if (!cancelled) setOriginResolved(true);
      });
    return () => {
      cancelled = true;
    };
  }, [activeDoc]);

  const parsed = useMemo(
    () => (detail ? parseLawNoteContent(detail.content || "") : null),
    [detail],
  );

  const lawOutline = useMemo<LawOutlineItem[]>(
    () => (parsed?.body ? extractLawOutline(parsed.body) : []),
    [parsed],
  );
  const lawHistory = useMemo<LawHistoryEntry[]>(
    () =>
      activeDoc && parsed
        ? buildLawHistory(parsed.meta, activeDoc.title, detail?.content || "")
        : [],
    [activeDoc, parsed, detail],
  );
  const relatedDocs = useMemo<LawDoc[]>(
    () => (activeDoc ? relatedLawDocs(activeDoc, docs) : []),
    [activeDoc, docs],
  );

  // 历史沿革 = 修改版本时间线：有原件时用后端解析出的「制定/第一次修正/…」；
  // 同法其他版本若已入库则点击跳转，未入库的标注（未列入）；无原件的法条回退到旧版公布/施行/时效。
  const versionTimeline = useMemo<LawVersionItem[]>(() => {
    if (!activeDoc || !originResolved) return [];
    if (originInfo && originInfo.history.length > 0) {
      return originInfo.history.map((event) => {
        const version = originInfo.versions.find((item) => item.date === event.date) ?? null;
        const targetDoc = version ? docs.find((doc) => doc.id === version.note_id) ?? null : null;
        const current = version
          ? version.note_id === activeDoc.id
          : event.date === originInfo.doc_date;
        return {
          date: event.date,
          label: event.label,
          detail: event.detail,
          current,
          target: current ? null : targetDoc,
          unlisted: !current && !targetDoc,
        };
      });
    }
    return lawHistory.map((entry) => ({
      date: entry.date,
      label: entry.label,
      detail: entry.text,
      current: false,
      target: null,
      unlisted: false,
    }));
  }, [activeDoc, originResolved, originInfo, docs, lawHistory]);

  const amendmentCount = useMemo(
    () =>
      versionTimeline.filter((event) => /(?:修正|修订|修改)/.test(event.label)).length,
    [versionTimeline],
  );

  function selectOutline(item: LawOutlineItem) {
    setActiveOutline(item.index);
    const target = document.getElementById(`law-unit-${item.index}`);
    target?.scrollIntoView({ block: "start", behavior: "smooth" });
  }

  const metaRows = useMemo<[string, string][]>(() => {
    const raw = parsed?.meta || {};
    const dateParts = (raw["公布 / 施行"] || "").split(" / ");
    const clean = (value: string | undefined) => {
      const text = (value || "").trim();
      return !text || text === "未知" ? "—" : text;
    };
    const fallbackRegion = activeDoc
      ? activeDoc.region === "其他国际"
        ? activeDoc.rawJur
        : activeDoc.region
      : "";
    return [
      ["法域", clean(raw["法域"] || fallbackRegion)],
      ["效力层级", clean(raw["效力层级"] || activeDoc?.level)],
      ["公布日期", clean(raw["公布日期"] || dateParts[0])],
      ["施行日期", clean(raw["施行日期"] || dateParts[1])],
      ["发布机关", clean(raw["发布机关"])],
      ["时效状态", statusLabel(clean(raw["时效状态"] || activeDoc?.status))],
    ];
  }, [parsed, activeDoc]);

  // 标题下的公布/修正说明括注：优先原件原文；2025 修正版等无直接原件的按法律名匹配；
  // 其余未录入原件的用公布/施行/发布机关生成，完全没有资料的诚实标注暂未收录。
  const promulgationDisplay = useMemo(() => {
    if (!activeDoc) return "";
    const exact =
      (originInfo?.promulgation || "").trim() ||
      (sourcePromulgation || "").trim();
    if (exact) return exact;
    if (!originResolved) return "";
    const raw = parsed?.meta || {};
    const dateParts = (raw["公布 / 施行"] || "").split(" / ");
    const toCnDate = (value: string | undefined) => {
      const match = /(\d{4})-(\d{1,2})-(\d{1,2})/.exec(value || "");
      return match
        ? `${Number(match[1])}年${Number(match[2])}月${Number(match[3])}日`
        : "";
    };
    const published = toCnDate(raw["公布日期"] || dateParts[0]);
    const effective = toCnDate(raw["施行日期"] || dateParts[1]);
    const issuer = (raw["发布机关"] || "").trim();
    const parts: string[] = [];
    if (published) parts.push(`${published}公布`);
    if (issuer && issuer !== "未知") parts.push(issuer);
    if (effective) parts.push(`${effective}施行`);
    return parts.length > 0
      ? `（${parts.join("　")}）`
      : "（公布及修订沿革暂未收录）";
  }, [activeDoc, originResolved, originInfo, sourcePromulgation, parsed]);

  const hasFilters =
    Boolean(trimmedQuery) ||
    jurisdiction !== "all" ||
    level !== "all" ||
    status !== "all";

  function resetFilters() {
    setQuery("");
    setJurisdiction("all");
    setLevel("all");
    setStatus("all");
    setActiveTab("search");
  }

  /** 法条页左上「返回」：回到检索页面，并关闭当前法条标签页。 */
  function backToSearchFromDoc() {
    if (activeDoc) closeTab(activeDoc.id);
    else setActiveTab("search");
  }

  function showDocxNotice(kind: "ok" | "error", text: string, duration = 2600) {
    setDocxNotice({ kind, text });
    if (docxNoticeTimerRef.current) window.clearTimeout(docxNoticeTimerRef.current);
    docxNoticeTimerRef.current = window.setTimeout(() => setDocxNotice(null), duration);
  }

  function scrollToTop() {
    contentRef.current?.scrollTo({ top: 0 });
  }

  async function handleDownloadDocx() {
    if (!activeDoc || docxBusy) return;
    setDocxBusy(true);
    setDocxNotice(null);
    try {
      const { blob, filename } = await exportWorkspaceNoteDocx(activeDoc.kbId, activeDoc.id);
      const fileName = filename || safeDocxName(activeDoc.title);
      const desktop = (window as unknown as { idcaDesktop?: DesktopBridge }).idcaDesktop;
      if (desktop?.saveFileToDesktop) {
        const base64 = await blobToBase64(blob);
        const result = await desktop.saveFileToDesktop(fileName, base64);
        if (!result.ok) throw new Error(result.error || "保存到桌面失败");
        showDocxNotice("ok", "下载成功，已保存到桌面");
      } else {
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = fileName;
        document.body.appendChild(link);
        link.click();
        link.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 1200);
        showDocxNotice("ok", "下载成功");
      }
    } catch (err) {
      showDocxNotice(
        "error",
        err instanceof Error ? err.message : "下载失败，请稍后重试",
        5000,
      );
    } finally {
      setDocxBusy(false);
    }
  }

  if (loading) {
    return (
      <div className="flex h-[calc(100dvh-80px)] min-h-[520px] items-center justify-center min-[880px]:h-[calc(100dvh-56px)]">
        <span className="text-xs text-ink-muted">加载中…</span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex h-[calc(100dvh-80px)] min-h-[520px] flex-col items-center justify-center gap-3 min-[880px]:h-[calc(100dvh-56px)]">
        <p className="text-sm text-ink">法律法规库加载失败</p>
        <p className="max-w-md text-center text-xs leading-6 text-ink-muted">{error}</p>
        <div className="flex items-center gap-4 text-xs">
          <button
            type="button"
            onClick={() => setReloadKey((value) => value + 1)}
            className="text-ink underline decoration-line underline-offset-4 hover:decoration-ink"
          >
            重新加载
          </button>
          <button type="button" onClick={onBack} className="text-ink-muted hover:text-ink">
            返回知识库
          </button>
        </div>
      </div>
    );
  }

  if (bases.length === 0 || docs.length === 0) {
    return (
      <div className="flex h-[calc(100dvh-80px)] min-h-[520px] flex-col items-center justify-center gap-3 min-[880px]:h-[calc(100dvh-56px)]">
        <p className="text-sm text-ink">暂无法律法规库</p>
        <button type="button" onClick={onBack} className="text-xs text-ink-muted hover:text-ink">
          返回知识库
        </button>
      </div>
    );
  }

  return (
    <div className="flex min-h-[560px] flex-col min-[880px]:h-[calc(100dvh-56px)] min-[880px]:min-h-[520px] min-[880px]:flex-row">
      {/* 左侧：仅筛选条件（无结果列表；窄栏 + 3px 细滚动条贴近右侧分割线） */}
      {!activeDoc ? (
      <aside className="flex max-h-[74vh] min-h-0 w-full shrink-0 flex-col overflow-hidden border-b border-line pb-2 min-[880px]:h-full min-[880px]:max-h-none min-[880px]:w-[196px] min-[880px]:border-b-0 min-[880px]:pb-0 min-[880px]:pr-1">
        <div className="law-scroll-none min-h-0 flex-1 overflow-y-auto overscroll-contain pr-3">
          <div className="flex h-7 items-center">
            <button
              type="button"
              onClick={onBack}
              className="inline-flex h-7 items-center gap-1 text-xs text-ink-muted transition-colors hover:text-ink"
            >
              <BackIcon />
              返回知识库
            </button>
          </div>

          <div className="mt-3 space-y-4 border-t border-line pb-2 pt-4">
            <div>
              <div className={FILTER_LABEL}>法域</div>
              <div className="flex flex-wrap gap-x-3 gap-y-1.5" data-law-jurisdictions="true">
                <button
                  type="button"
                  onClick={() => {
                    setJurisdiction("all");
                    setActiveTab("search");
                  }}
                  aria-pressed={jurisdiction === "all"}
                  className={choiceClass(jurisdiction === "all")}
                >
                  全部
                </button>
                {jurOptions.map((item) => (
                  <button
                    key={item}
                    type="button"
                    onClick={() => {
                      setJurisdiction(item);
                      setActiveTab("search");
                    }}
                    aria-pressed={jurisdiction === item}
                    className={choiceClass(jurisdiction === item)}
                  >
                    {item}
                  </button>
                ))}
              </div>
            </div>

            <LineSelect
              label="效力层级"
              value={level}
              options={levelOptions}
              allLabel="全部"
              onChange={(value) => {
                setLevel(value);
                setActiveTab("search");
              }}
            />
            <LineSelect
              label="时效状态"
              value={status}
              options={statusOptions}
              allLabel="全部"
              formatLabel={statusLabel}
              onChange={(value) => {
                setStatus(value);
                setActiveTab("search");
              }}
            />

            {hasFilters ? (
              <button
                type="button"
                onClick={resetFilters}
                className="text-[11px] text-ink-muted underline decoration-line underline-offset-2 transition-colors hover:text-ink"
              >
                重置
              </button>
            ) : null}
          </div>
        </div>
      </aside>
      ) : (
        <aside className="flex max-h-[74vh] min-h-0 w-full shrink-0 flex-col overflow-hidden border-b border-line pb-2 min-[880px]:h-full min-[880px]:max-h-none min-[880px]:w-[196px] min-[880px]:border-b-0 min-[880px]:pb-0 min-[880px]:pr-1">
          <LawDocSidebar
            loading={detailLoading && !parsed}
            outline={lawOutline}
            timeline={versionTimeline}
            amendmentCount={amendmentCount}
            hasOrigin={Boolean(originInfo?.history?.length)}
            related={relatedDocs}
            activeOutline={activeOutline}
            onSelectOutline={selectOutline}
            onOpenVersion={openLaw}
            onOpenRelated={openLaw}
            onBackToSearch={backToSearchFromDoc}
          />
        </aside>
      )}

      {/* 右侧：顶部页面标签 + 检索/条文内容（无卡片边框，仅线条） */}
      <section className="relative flex min-h-[480px] min-w-0 flex-1 flex-col min-[880px]:h-full min-[880px]:min-h-0 min-[880px]:border-l min-[880px]:border-line min-[880px]:pl-4">
        <nav
          aria-label="法规页面"
          className="law-scroll-thin mb-3 flex shrink-0 items-center gap-1.5 overflow-x-auto border-b border-line pb-3"
        >
          <button
            type="button"
            data-law-tab="search"
            onClick={() => setActiveTab("search")}
            aria-current={showingSearch ? "page" : undefined}
            className={`shrink-0 rounded-[7px] px-3 py-1 text-xs leading-5 transition-colors duration-150 ${
              showingSearch
                ? "bg-ink font-medium text-paper"
                : "bg-[#f0eee9] text-ink-muted hover:bg-[#e8e5df] hover:text-ink"
            }`}
          >
            检索
          </button>
          {openedDocs.map((doc) => {
            const active = activeTab === doc.id;
            return (
              <span
                key={doc.id}
                className={`inline-flex shrink-0 items-center rounded-[7px] transition-colors duration-150 ${
                  active
                    ? "bg-ink text-paper"
                    : "bg-[#f0eee9] text-ink-muted hover:bg-[#e8e5df] hover:text-ink"
                }`}
                data-law-opened-tab={doc.id}
              >
                <button
                  type="button"
                  data-law-tab={doc.id}
                  onClick={() => setActiveTab(doc.id)}
                  aria-current={active ? "page" : undefined}
                  title={doc.title}
                  className={`max-w-[210px] truncate py-1 pl-3 pr-1 text-xs leading-5 transition-colors duration-150 ${
                    active ? "font-medium text-paper" : ""
                  }`}
                >
                  {simplifyLawName(doc.title)}
                </button>
                <button
                  type="button"
                  data-law-close-tab={doc.id}
                  onClick={() => closeTab(doc.id)}
                  aria-label={`关闭 ${doc.title}`}
                  className={`mr-1 flex h-4 w-4 items-center justify-center rounded-[4px] text-xs leading-none transition-colors duration-150 ${
                    active
                      ? "text-paper/70 hover:bg-white/15 hover:text-paper"
                      : "text-ink-muted hover:bg-black/5 hover:text-ink"
                  }`}
                >
                  ×
                </button>
              </span>
            );
          })}
        </nav>
        {showingSearch ? (
          <div className="law-search-box mb-3 flex h-10 w-full shrink-0 items-center gap-2.5 rounded-[10px] bg-surface px-3 text-ink shadow-[0_1px_2px_rgba(20,27,36,0.06),0_8px_22px_rgba(20,27,36,0.06)] transition-shadow duration-150 focus-within:shadow-[0_1px_2px_rgba(20,27,36,0.08),0_10px_26px_rgba(20,27,36,0.10)]">
            <span className="text-ink-muted">
              <SearchIcon />
            </span>
            <input
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setActiveTab("search");
              }}
              aria-label="搜索法规"
              placeholder="搜索法规"
              autoComplete="off"
              style={{ outline: "none", boxShadow: "none", appearance: "none" }}
              className="h-full min-w-0 flex-1 appearance-none border-0 bg-transparent p-0 text-[13px] text-ink outline-none ring-0 placeholder:text-ink-muted focus:outline-none focus:ring-0 focus-visible:outline-none"
            />
            {query ? (
              <button
                type="button"
                onClick={() => {
                  setQuery("");
                  setActiveTab("search");
                }}
                aria-label="清空搜索"
                className="px-1 text-sm leading-none text-ink-muted transition-colors hover:text-ink"
              >
                ×
              </button>
            ) : null}
          </div>
        ) : null}

        <div
          ref={contentRef}
          className="law-scroll-thin min-h-0 flex-1 overflow-y-auto overscroll-contain pb-12"
        >
          {showingSearch ? (
            <div className="w-full pr-6 min-[880px]:pr-8" data-law-results="true">
              <div className="flex items-baseline justify-between gap-3 border-b border-line pb-2 text-[11px] leading-5 text-ink-muted">
                <span className="truncate">
                  {trimmedQuery ? `“${trimmedQuery}”` : "检索"}
                </span>
                <span className="shrink-0 font-mono">
                  {searchLoading ? "…" : `${visibleDocs.length} 条`}
                </span>
              </div>
              {searchError ? (
                <p className="py-3 text-xs leading-5 text-danger">检索失败，请重试</p>
              ) : null}
              {visibleDocs.length === 0 ? (
                <div className="py-8 text-xs leading-6 text-ink-muted">
                  {searchLoading ? (
                    "检索中…"
                  ) : (
                    <>
                      无结果
                      {hasFilters ? (
                        <button
                          type="button"
                          onClick={resetFilters}
                          className="ml-2 underline decoration-line underline-offset-2 hover:text-ink hover:decoration-ink"
                        >
                          清除筛选
                        </button>
                      ) : null}
                    </>
                  )}
                </div>
              ) : (
                <div role="list" aria-label="法规列表">
                  {visibleDocs.map((doc) => (
                    <button
                      key={doc.id}
                      type="button"
                      role="listitem"
                      data-law-result-id={doc.id}
                      title={doc.title}
                      onClick={() => openLaw(doc)}
                      className="group flex w-full items-center justify-between gap-4 border-b border-line/70 py-2 text-left"
                    >
                      <span className="min-w-0 flex-1 truncate text-[13px] leading-5 text-ink decoration-line underline-offset-4 group-hover:underline">
                        {doc.title}
                      </span>
                      <span className="shrink-0 whitespace-nowrap text-[11px] leading-4 text-ink-muted">
                        {doc.jurKey || doc.rawJur}
                        {doc.level ? ` · ${doc.level}` : ""}
                        {doc.status ? ` · ${statusLabel(doc.status)}` : ""}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          ) : activeDoc ? (
            <div className="w-full pr-14" data-law-content="true">
              <header className="border-b border-line pb-2">
                <h2 className="break-words font-serif text-[27px] leading-[1.4] tracking-[-0.01em] text-ink">
                  {activeDoc.title}
                </h2>
                <table
                  className="mt-4 w-full max-w-[800px] table-fixed border-collapse text-xs"
                  data-law-meta-table="true"
                >
                  <tbody>
                    {[0, 1].map((rowIndex) => (
                      <tr
                        key={rowIndex}
                        className={rowIndex === 0 ? "border-b border-line/60" : ""}
                      >
                        {metaRows.slice(rowIndex * 3, rowIndex * 3 + 3).map(([label, value]) => (
                          <td
                            key={label}
                            data-law-meta-cell={label}
                            className="w-1/3 py-2 pr-6 align-top text-left leading-5"
                          >
                            <span className="mr-3 inline-block w-[4em] shrink-0 align-top text-ink-muted">
                              {label === "法域" ? "法　　域" : label}
                            </span>
                            <span className="align-top text-ink">{value}</span>
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </header>

              <div className="pt-8">
                {detailLoading ? (
                  <p className="text-xs text-ink-muted">加载中…</p>
                ) : detailError ? (
                  <div className="flex items-center gap-3 text-xs">
                    <span className="text-danger">读取失败</span>
                    <button
                      type="button"
                      onClick={() => setDetailReloadKey((value) => value + 1)}
                      className="text-ink underline decoration-line underline-offset-4 hover:decoration-ink"
                    >
                      重试
                    </button>
                  </div>
                ) : parsed?.body ? (
                  <>
                    {promulgationDisplay ? (
                      <p
                        className="law-promulgation mb-5 break-words text-[16px] leading-[2] text-ink"
                        data-law-promulgation="true"
                        style={{ fontFamily: FANGSONG_FONT, textIndent: "2em", textAlign: "justify" }}
                      >
                        {promulgationDisplay}
                      </p>
                    ) : null}
                    <LawBody content={parsed.body} />
                  </>
                ) : (
                  <p className="text-xs text-ink-muted">暂无全文</p>
                )}
              </div>
            </div>
          ) : null}
        </div>

        {activeDoc ? (
          <div className="pointer-events-none absolute bottom-1.5 right-1.5 z-40 flex flex-col items-end">
            <button
              type="button"
              onClick={scrollToTop}
              aria-label="回到最上面"
              className="group pointer-events-auto relative flex h-9 w-9 items-center justify-center rounded-full bg-ink text-paper shadow-[0_6px_18px_rgba(20,27,36,0.22)] transition-transform duration-150 hover:-translate-y-0.5"
            >
              <ArrowUpIcon />
              <TooltipHint label="回到最上面" />
            </button>
            <button
              type="button"
              onClick={() => void handleDownloadDocx()}
              disabled={docxBusy}
              aria-label="下载文件"
              className="group pointer-events-auto relative mt-2 flex h-9 w-9 items-center justify-center rounded-full bg-ink text-paper shadow-[0_6px_18px_rgba(20,27,36,0.22)] transition-transform duration-150 hover:-translate-y-0.5 disabled:opacity-50"
            >
              {docxBusy ? (
                <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-paper/35 border-t-paper" aria-hidden="true" />
              ) : (
                <DownloadIcon />
              )}
              <TooltipHint label="下载文件" />
            </button>
          </div>
        ) : null}
      </section>

      {docxNotice ? (
        <div
          role="status"
          data-law-download-toast={docxNotice.kind}
          className={`pointer-events-none fixed left-1/2 top-[45%] z-[140] flex -translate-x-1/2 -translate-y-1/2 items-center gap-2 whitespace-nowrap rounded-full px-3.5 py-2 text-xs leading-5 shadow-[0_10px_30px_rgba(20,27,36,0.16)] ${
            docxNotice.kind === "ok"
              ? "bg-[#e9f6ed] text-[#1f7a3d]"
              : "bg-[#fdeceb] text-danger"
          }`}
        >
          {docxNotice.kind === "ok" ? <SuccessCheckIcon /> : <span className="font-medium">!</span>}
          <span>{docxNotice.text}</span>
        </div>
      ) : null}
    </div>
  );
}
