"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent, UIEvent as ReactUIEvent } from "react";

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
import { abbreviateLawTitle, normalizeForeignLawTitle, shortLawDate } from "@/lib/lawNaming";
import {
  LAW_REGIONS,
  isLawLibraryBaseName,
  lawRegionOfFolder,
  simplifyLawName,
  type LawRegion,
} from "@/lib/knowledgeModules";

const STATUS_ORDER = [
  "现行",
  "已修改",
  "尚未生效",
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
const FILTER_LABEL = "mb-2 block text-[13px] leading-5 text-ink-muted";

// 正文（含公布/修正说明括注）字体栈：数字/字母 Times New Roman，中文仿宋。
const FANGSONG_FONT =
  '"Times New Roman", Times, "仿宋_GB2312", "FangSong_GB2312", "仿宋", "FangSong", "STFangsong", serif';

/** CR-450：界面展示「现行有效」；历史版本被后续修正/修订覆盖后标「已修改」。 */
function statusLabel(status: string): string {
  if (status === "现行") return "现行有效";
  return status;
}

/** 检索结果状态色标：现行绿、已修改灰、已废止红；其余保持中性。 */
function statusTone(status: string): string {
  if (status === "现行") return "bg-ok/10 text-ok";
  if (status === "已修改") return "bg-accent-weak text-accent";
  if (status === "已废止") return "bg-danger/10 text-danger";
  if (status === "尚未生效" || status === "即将实施" || status === "待生效")
    return "bg-warn/10 text-warn";
  return "bg-side text-ink-muted";
}

const LAW_COLLATOR = new Intl.Collator("zh-CN", {
  usage: "sort",
  collation: "pinyin",
  sensitivity: "base",
  numeric: true,
});
const VERSION_SUFFIX_RE = /（\d{4}年(?:制定|修订|修正|第[0-9一二三四五六七八九十]+次(?:修正|修订))）$/;

function lawBaseTitle(title: string): string {
  return (title || "").replace(VERSION_SUFFIX_RE, "").trim();
}

function isOriginalVersion(doc: Pick<LawDoc, "kbName">): boolean {
  return doc.kbName.includes("法律原件");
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
  publishDate: string;
  effectiveDate: string;
  order: number;
  score?: number;
  matchType?: string;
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
  const displayTitle = normalizeForeignLawTitle(note.title, rawJur);
  return {
    id: note.id,
    kbId: base.id,
    kbName: base.name,
    title: displayTitle,
    folder: note.folder,
    rawJur,
    jurKey,
    level,
    region: lawRegionOfFolder(note.folder),
    status,
    topics,
    hasFull: note.tags.includes("全文"),
    excerpt: note.excerpt || "",
    publishDate: note.publish_date || "",
    effectiveDate: note.effective_date || "",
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
  title: string;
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
      ? "text-ink underline decoration-ink decoration-1 underline-offset-4"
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
                    ? "bg-[#f1f0ed] text-ink"
                    : "text-ink-muted hover:bg-paper hover:text-ink"
                }`}
              >
                <span className="truncate">{item.label}</span>
                {selected ? (
                  <span className="shrink-0 text-xs text-ink" aria-hidden="true">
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

type LawBaseFailure = {
  baseId: string;
  baseName: string;
  message: string;
};

type LawLibraryData = {
  bases: LocalBaseRead[];
  docs: LawDoc[];
  /** 加载失败的法规分库；仅部分成功时非空（该结果不写入模块级缓存，便于重试）。 */
  failures: LawBaseFailure[];
  loadedAt: number;
};

const LAW_LIBRARY_CACHE_TTL_MS = 60_000;
let lawLibraryCache: LawLibraryData | null = null;
let lawLibraryInFlight: Promise<LawLibraryData> | null = null;

async function fetchLawLibraryData(): Promise<LawLibraryData> {
  const workspace = await listWorkspaceBases();
  const lawBases = workspace.items.filter((item) => isLawLibraryBaseName(item.name));
  if (lawBases.length === 0) {
    // 没有任何法规分库可读：按加载异常处理，展示整页错误并允许重新加载。
    throw new Error("未找到法律法规分库，请检查知识库配置后重试");
  }
  // 单分库失败不拖垮整页：逐库收集，成功的分库保留其笔记，失败的分库记录用于非阻塞警告。
  const settled = await Promise.allSettled(
    lawBases.map((base) => listWorkspaceNotes(base.id)),
  );
  const failures: LawBaseFailure[] = [];
  const results: { base: LocalBaseRead; notes: KnowledgeNoteSummary[] }[] = [];
  settled.forEach((outcome, index) => {
    const base = lawBases[index];
    if (outcome.status === "fulfilled") {
      results.push({ base, notes: outcome.value.items });
    } else {
      failures.push({
        baseId: base.id,
        baseName: base.name,
        message: errorText(outcome.reason),
      });
    }
  });
  if (results.length === 0) {
    // 全部法规分库均失败：按整页错误处理（沿用既有错误页面与「重新加载」）。
    throw new Error(
      failures.length > 1
        ? `全部 ${failures.length} 个法规分库加载失败（${failures
            .map((item) => item.baseName)
            .join("、")}）：${failures[0].message}`
        : failures[0].message,
    );
  }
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
  // 同名法规以原件版本为主：若原件库已有同一法律的版本，且最新原件日期 >= 同步主笔记公布日期，
  // 则隐藏同步主笔记，避免「主笔记 + 各版本原件」重复；原件较旧（源已更新）或没有原件时保留主笔记。
  const latestOriginalByBase = new Map<string, string>();
  for (const doc of nextDocs) {
    if (!isOriginalVersion(doc)) continue;
    const base = lawBaseTitle(doc.title);
    const prev = latestOriginalByBase.get(base) || "";
    if ((doc.publishDate || "") > prev) latestOriginalByBase.set(base, doc.publishDate || "");
  }
  const filteredDocs = nextDocs.filter((doc) => {
    if (isOriginalVersion(doc)) return true;
    const latest = latestOriginalByBase.get(doc.title);
    if (!latest) return true;
    // 同步主笔记没有公布日期（源库多为「未知」）时，以已有原件为准，避免主笔记 + 原件重复。
    if (!doc.publishDate) return false;
    return latest < doc.publishDate;
  });
  // 目录顺序：法域 → 效力层级（法律/行政法规/…优先）→ 核心法（个保法、数安法、网安法）→ 含全文优先 → 名称
  filteredDocs.sort((a, b) => {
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
  const data: LawLibraryData = {
    bases: lawBases,
    docs: filteredDocs,
    failures,
    loadedAt: Date.now(),
  };
  // 仅全部分库成功才写入模块级缓存；部分失败不缓存（并清掉任何旧缓存），
  // 保证后续进入/重试会真正重新请求失败分库。
  if (failures.length === 0) {
    lawLibraryCache = data;
  } else {
    lawLibraryCache = null;
  }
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
  related: LawDoc[];
  activeOutline: number;
  onSelectOutline: (item: LawOutlineItem) => void;
  onOpenVersion: (doc: LawDoc) => void;
  onOpenRelated: (doc: LawDoc) => void;
  onBackToSearch: () => void;
}) {
  const SECTION_LABEL = "block text-[13px] leading-5 text-ink-muted";
  // CR-20261229-010：主版本列表只展示已收录原件的版本（与官网可读版本口径一致）；
  // 未收录原件的早期立法事件仍保留在数据与待补清单中，不在这里当作版本条目展示。
  const visibleTimeline = timeline.filter((event) => !event.unlisted || event.current);
  const pendingCount = timeline.length - visibleTimeline.length;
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
                      active ? "text-ink" : "text-ink-muted hover:text-ink"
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
          <div className={SECTION_LABEL}>历史沿革</div>
          {loading ? (
            <p className="py-2 text-xs leading-5 text-ink-muted">加载中…</p>
          ) : visibleTimeline.length > 0 ? (
            <>
              <div className="relative ml-[3px] mt-2 flex flex-col gap-2.5 border-l border-line pl-3">
              {visibleTimeline.map((event, index) => {
                const targetDoc = event.target;
                const clickable = Boolean(targetDoc) && !event.current;
                const body = (
                  <>
                    <span className="block text-[11px] leading-5 text-ink-muted">
                      {event.date || "公布日期待补"}
                    </span>
                    <span
                      className={`block text-xs leading-5 ${
                        clickable
                          ? "text-ink underline decoration-line underline-offset-4 group-hover:decoration-ink"
                          : event.unlisted
                            ? "text-ink-muted"
                            : "text-ink"
                      }`}
                    >
                      {abbreviateLawTitle(event.title)}
                    </span>
                    {event.unlisted ? (
                      <span className="mt-0.5 block text-xs leading-4 text-ink-muted">待补原件</span>
                    ) : null}
                  </>
                );
                return (
                  <div key={`${event.date}-${event.label}-${index}`} className="relative">
                    <span
                      className="absolute -left-[15px] top-[7px] h-[5px] w-[5px] rounded-full bg-ink"
                      aria-hidden="true"
                    />
                    {clickable && targetDoc ? (
                      <button
                        type="button"
                        data-law-history-date={event.date}
                        data-law-history-state="version"
                        data-law-history-title={abbreviateLawTitle(event.title)}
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
                        data-law-history-title={abbreviateLawTitle(event.title)}
                      >
                        {body}
                      </div>
                    )}
                  </div>
                );
              })}
              </div>
              {pendingCount > 0 ? (
                <p
                  className="mt-2 text-xs leading-4 text-ink-muted"
                  data-law-history-pending-count={pendingCount}
                >
                  另有 {pendingCount} 条更早的版本记录尚无原件，已列入待补清单。
                </p>
              ) : null}
            </>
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
                  title={abbreviateLawTitle(item.title)}
                  className="group flex w-full flex-col gap-0.5 border-b border-line/60 py-2 text-left"
                >
                  <span className="block w-full truncate text-xs leading-5 text-ink underline-offset-4 group-hover:underline">
                    {simplifyLawName(abbreviateLawTitle(item.title))}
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
  const [failures, setFailures] = useState<LawBaseFailure[]>(
    () => lawLibraryCache?.failures ?? [],
  );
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
  const [searchFailures, setSearchFailures] = useState<LawBaseFailure[]>([]);
  const [searchRetryKey, setSearchRetryKey] = useState(0);

  const [openedIds, setOpenedIds] = useState<string[]>([]);
  const [activeTab, setActiveTab] = useState<string>("search");

  const [detail, setDetail] = useState<KnowledgeNoteDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [detailReloadKey, setDetailReloadKey] = useState(0);
  const detailCacheRef = useRef<Map<string, KnowledgeNoteDetail>>(new Map());
  const searchInputRef = useRef<HTMLInputElement>(null);
  const contentRef = useRef<HTMLDivElement | null>(null);
  const [docxBusy, setDocxBusy] = useState(false);
  const [docxNotice, setDocxNotice] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const docxNoticeTimerRef = useRef<number | null>(null);
  const [activeOutline, setActiveOutline] = useState(-1);
  const [originInfo, setOriginInfo] = useState<LawOriginalInfo | null>(null);
  const [originResolved, setOriginResolved] = useState(false);
  const [showBackTop, setShowBackTop] = useState(false);
  const scrollPosRef = useRef(0);
  const scrollByViewRef = useRef<Record<string, number>>({});
  const pendingScrollRef = useRef<number | null>(null);
  const restoredNavRef = useRef(false);
  const navPersistTimerRef = useRef<number | null>(null);
  const LAW_NAV_STORAGE_KEY = "idca.lawView.v1";

  const trimmedQuery = query.trim();

  // 加载 7 个法域分库及全部法规笔记摘要（带模块级缓存；从首页预取后进入可直接显示）
  useEffect(() => {
    let cancelled = false;
    const cached = lawLibraryCache;
    if (cached && reloadKey === 0 && Date.now() - cached.loadedAt < LAW_LIBRARY_CACHE_TTL_MS) {
      setBases(cached.bases);
      setDocs(cached.docs);
      // 只有全部分库成功的完整结果才会进入缓存，命中缓存时不存在失败分库。
      setFailures([]);
      setLoading(false);
      setError("");
      return;
    }
    setLoading(true);
    setError("");
    setFailures([]);
    void getLawLibraryData(reloadKey > 0)
      .then((data) => {
        if (cancelled) return;
        setBases(data.bases);
        setDocs(data.docs);
        setFailures(data.failures);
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
      setSearchFailures([]);
      return;
    }
    let cancelled = false;
    setSearchHits(null);
    setSearchLoading(true);
    setSearchError("");
    setSearchFailures([]);
    const timer = window.setTimeout(() => {
      void (async () => {
        try {
          // 逐库检索：部分分库失败时合并其余分库结果，并记录失败分库用于非阻塞警告。
          const settled = await Promise.allSettled(
            bases.map((base) => searchWorkspaceNotes(base.id, trimmedQuery, 30, "phrase")),
          );
          if (cancelled) return;
          const byId = new Map(docs.map((doc) => [doc.id, doc]));
          const ordered: LawDoc[] = [];
          const seen = new Set<string>();
          const failedBases: LawBaseFailure[] = [];
          settled.forEach((outcome, index) => {
            const base = bases[index];
            if (outcome.status === "rejected") {
              failedBases.push({
                baseId: base.id,
                baseName: base.name,
                message: errorText(outcome.reason),
              });
              return;
            }
            for (const hit of outcome.value.items) {
              if (seen.has(hit.note_id)) continue;
              seen.add(hit.note_id);
              const doc = byId.get(hit.note_id);
              if (!doc) continue;
              ordered.push({
                ...doc,
                excerpt: hit.snippet || doc.excerpt,
                score: hit.score,
                matchType: hit.match_type || undefined,
              });
            }
          });
          setSearchFailures(failedBases);
          if (bases.length > 0 && failedBases.length === bases.length) {
            // 全部参与检索的分库都失败：沿用既有「检索失败，请重试」错误提示。
            if (!cancelled) setSearchError(failedBases[0].message);
            return;
          }
          setSearchHits(ordered);
        } catch (err) {
          if (!cancelled) {
            setSearchFailures([]);
            setSearchError(errorText(err));
          }
        } finally {
          if (!cancelled) setSearchLoading(false);
        }
      })();
    }, 260);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [trimmedQuery, bases, docs, searchRetryKey]);

  const visibleDocs = useMemo(() => {
    const source = trimmedQuery ? (searchHits ?? []) : docs;
    const filtered = source.filter((doc) => {
      if (jurisdiction !== "all" && doc.jurKey !== jurisdiction) return false;
      if (level !== "all" && doc.level !== level) return false;
      if (status !== "all" && doc.status !== status) return false;
      return true;
    });
    // 检索结果 A–Z（中文按拼音）；名称命中优先于正文提及；同法的版本相邻，现行/主笔记在前、版本日期新→旧。
    const compareLaw = (a: LawDoc, b: LawDoc): number => {
      const baseDiff = LAW_COLLATOR.compare(lawBaseTitle(a.title), lawBaseTitle(b.title));
      if (baseDiff !== 0) return baseDiff;
      const aMain = a.title === lawBaseTitle(a.title) ? 0 : 1;
      const bMain = b.title === lawBaseTitle(b.title) ? 0 : 1;
      if (aMain !== bMain) return aMain - bMain;
      const dateDiff = (b.publishDate || "").localeCompare(a.publishDate || "");
      if (dateDiff !== 0) return dateDiff;
      return LAW_COLLATOR.compare(a.title, b.title) || a.order - b.order;
    };
    return [...filtered].sort((a, b) => {
      if (trimmedQuery) {
        const aBody = a.matchType === "body" ? 1 : 0;
        const bBody = b.matchType === "body" ? 1 : 0;
        if (aBody !== bBody) return aBody - bBody;
      }
      return compareLaw(a, b);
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

  // ---- 浏览器历史 / 上一步下一步 / 返回保留检索进度（CR-20261229-004） ----
  type LawNavSnapshot = {
    activeTab: string;
    openedIds: string[];
    query: string;
    jurisdiction: string;
    level: string;
    status: string;
    scrollTop: number;
  };

  function snapshotNav(overrides: Partial<LawNavSnapshot> = {}): LawNavSnapshot {
    return {
      activeTab,
      openedIds,
      query,
      jurisdiction,
      level,
      status,
      scrollTop: scrollPosRef.current,
      ...overrides,
    };
  }

  function writeCurrentNavState() {
    try {
      window.history.replaceState({ ...(window.history.state || {}), idcaLaw: snapshotNav() }, "");
    } catch {
      // 地址栏不可写不影响模块内运行
    }
  }

  function rememberLawNav(state: LawNavSnapshot) {
    try {
      window.localStorage.setItem(LAW_NAV_STORAGE_KEY, JSON.stringify(state));
    } catch {
      // localStorage 不可用/已满时忽略（history.state 仍可维持本窗口内返回）
    }
  }

  function readSavedLawNav(): LawNavSnapshot | null {
    try {
      const raw = window.localStorage.getItem(LAW_NAV_STORAGE_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw) as Partial<LawNavSnapshot> | null;
      if (!parsed || typeof parsed !== "object") return null;
      return {
        activeTab: typeof parsed.activeTab === "string" ? parsed.activeTab : "search",
        openedIds: Array.isArray(parsed.openedIds) ? parsed.openedIds.filter((item) => typeof item === "string") : [],
        query: typeof parsed.query === "string" ? parsed.query : "",
        jurisdiction: typeof parsed.jurisdiction === "string" ? parsed.jurisdiction : "all",
        level: typeof parsed.level === "string" ? parsed.level : "all",
        status: typeof parsed.status === "string" ? parsed.status : "all",
        scrollTop: typeof parsed.scrollTop === "number" ? parsed.scrollTop : 0,
      };
    } catch {
      return null;
    }
  }

  function rememberLawNavSoon() {
    if (navPersistTimerRef.current !== null) return;
    navPersistTimerRef.current = window.setTimeout(() => {
      navPersistTimerRef.current = null;
      rememberLawNav(snapshotNav());
    }, 160);
  }

  /** 把一次点击（打开法规 / 切换标签 / 关闭标签 / 查看版本 / 筛选）压入浏览器历史。
   * 记录离开视图的滚动位置；上一步/下一步时 popstate 还原原视图与滚动进度。 */
  function pushLawNav(overrides: Partial<LawNavSnapshot>, scrollTop?: number) {
    const currentView = showingSearch ? "search" : activeTab;
    if (typeof scrollPosRef.current === "number") {
      scrollByViewRef.current[currentView] = scrollPosRef.current;
    }
    writeCurrentNavState();
    const next = snapshotNav(overrides);
    const targetTab = next.activeTab;
    const targetView = targetTab === "search" ? "search" : targetTab;
    const targetScroll = scrollTop ?? scrollByViewRef.current[targetView] ?? 0;
    next.scrollTop = targetScroll;
    try {
      window.history.pushState({ ...(window.history.state || {}), idcaLaw: next }, "");
    } catch {
      // 忽略历史写入失败，仍完成页面内跳转
    }
    rememberLawNav(next);
    setOpenedIds(next.openedIds);
    setActiveTab(next.activeTab);
    if (next.query !== query) setQuery(next.query);
    if (next.jurisdiction !== jurisdiction) setJurisdiction(next.jurisdiction);
    if (next.level !== level) setLevel(next.level);
    if (next.status !== status) setStatus(next.status);
    pendingScrollRef.current = targetScroll;
    if (targetScroll <= 0) setShowBackTop(false);
  }

  /** 搜索框输入不产生历史条目：更新当前条目，滚回检索顶部。 */
  function replaceSearchState(overrides: Partial<LawNavSnapshot>) {
    scrollPosRef.current = 0;
    scrollByViewRef.current["search"] = 0;
    const next = snapshotNav({ activeTab: "search", scrollTop: 0, ...overrides });
    try {
      window.history.replaceState({ ...(window.history.state || {}), idcaLaw: next }, "");
    } catch {
      // ignore
    }
    rememberLawNav(next);
    setActiveTab("search");
    if (overrides.query !== undefined) setQuery(overrides.query);
    if (overrides.jurisdiction !== undefined) setJurisdiction(overrides.jurisdiction);
    if (overrides.level !== undefined) setLevel(overrides.level);
    if (overrides.status !== undefined) setStatus(overrides.status);
    contentRef.current?.scrollTo({ top: 0 });
    setShowBackTop(false);
  }

  function handleContentScroll(event: ReactUIEvent<HTMLDivElement>) {
    const top = event.currentTarget.scrollTop;
    scrollPosRef.current = top;
    scrollByViewRef.current[showingSearch ? "search" : activeTab] = top;
    setShowBackTop(top > 220);
    rememberLawNavSoon();
  }

  // 挂载时恢复历史状态（从知识库首页 Back 回到法规库 / 刷新页面）。
  useEffect(() => {
    if (restoredNavRef.current) return;
    restoredNavRef.current = true;
    const historySaved = (window.history.state || {}).idcaLaw as LawNavSnapshot | undefined;
    const saved = historySaved && typeof historySaved === "object" ? historySaved : readSavedLawNav();
    if (saved && typeof saved === "object") {
      setOpenedIds(Array.isArray(saved.openedIds) ? saved.openedIds : []);
      setActiveTab(typeof saved.activeTab === "string" ? saved.activeTab : "search");
      setQuery(typeof saved.query === "string" ? saved.query : "");
      setJurisdiction(typeof saved.jurisdiction === "string" ? saved.jurisdiction : "all");
      setLevel(typeof saved.level === "string" ? saved.level : "all");
      setStatus(typeof saved.status === "string" ? saved.status : "all");
      pendingScrollRef.current = typeof saved.scrollTop === "number" ? saved.scrollTop : 0;
      rememberLawNav(saved);
      if (!historySaved) {
        try {
          window.history.replaceState({ ...(window.history.state || {}), idcaLaw: saved }, "");
        } catch {
          // ignore
        }
      }
    } else {
      try {
        window.history.replaceState(
          {
            ...(window.history.state || {}),
            idcaLaw: {
              activeTab: "search",
              openedIds: [],
              query: "",
              jurisdiction: "all",
              level: "all",
              status: "all",
              scrollTop: 0,
            },
          },
          "",
        );
      } catch {
        // ignore
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 鼠标宏 / 浏览器「上一步 / 下一步」：还原上一个点击操作的完整视图状态。
  useEffect(() => {
    const onPopState = (event: PopStateEvent) => {
      const state = (event.state || {}).idcaLaw as LawNavSnapshot | undefined;
      if (!state || typeof state !== "object") return;
      setOpenedIds(Array.isArray(state.openedIds) ? state.openedIds : []);
      setActiveTab(typeof state.activeTab === "string" ? state.activeTab : "search");
      setQuery(typeof state.query === "string" ? state.query : "");
      setJurisdiction(typeof state.jurisdiction === "string" ? state.jurisdiction : "all");
      setLevel(typeof state.level === "string" ? state.level : "all");
      setStatus(typeof state.status === "string" ? state.status : "all");
      pendingScrollRef.current = typeof state.scrollTop === "number" ? state.scrollTop : 0;
      rememberLawNav(state);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  useEffect(
    () => () => {
      if (navPersistTimerRef.current !== null) {
        window.clearTimeout(navPersistTimerRef.current);
        navPersistTimerRef.current = null;
      }
    },
    [],
  );

  function openLaw(doc: LawDoc) {
    const nextOpened = openedIds.includes(doc.id) ? openedIds : [...openedIds, doc.id];
    pushLawNav({ openedIds: nextOpened, activeTab: doc.id });
  }

  function switchTab(id: string) {
    if (id === activeTab) return;
    pushLawNav({ activeTab: id });
  }

  function closeTab(id: string) {
    const nextOpened = openedIds.filter((item) => item !== id);
    const nextActive = activeTab === id ? "search" : activeTab;
    pushLawNav({ openedIds: nextOpened, activeTab: nextActive });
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

  const parsed = useMemo(
    () => (detail ? parseLawNoteContent(detail.content || "") : null),
    [detail],
  );

  // 视图切换/Back/Forward 后，等对应正文或检索列表就绪再还原滚动位置。
  useEffect(() => {
    if (pendingScrollRef.current === null) return;
    if (showingSearch) {
      // 列表（或检索命中）尚未就绪时先保留待恢复值，避免空列表把 scrollTop 夹成 0 并提前清空。
      if (loading) return;
      if (trimmedQuery && (searchLoading || searchHits === null)) return;
    } else if (
      loading ||
      !activeDoc ||
      detailLoading ||
      !detail ||
      detail.id !== activeDoc.id ||
      !parsed?.body
    ) {
      return;
    }
    const top = pendingScrollRef.current;
    const frame = window.requestAnimationFrame(() => {
      const el = contentRef.current;
      if (!el) return;
      el.scrollTo({ top });
      scrollPosRef.current = top;
      const viewKey = showingSearch ? "search" : activeTab;
      scrollByViewRef.current[viewKey] = top;
      setShowBackTop(top > 220);
      pendingScrollRef.current = null;
    });
    return () => window.cancelAnimationFrame(frame);
  }, [
    loading,
    activeTab,
    showingSearch,
    trimmedQuery,
    searchLoading,
    searchHits,
    detailLoading,
    detail,
    parsed?.body,
    visibleDocs.length,
    activeDoc,
  ]);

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
    setOriginResolved(false);
    if (!activeDoc) {
      setOriginResolved(true);
      return;
    }
    void getWorkspaceNoteOriginalInfo(activeDoc.kbId, activeDoc.id)
      .then((result) => {
        if (cancelled) return;
        setOriginInfo(result.original);
      })
      .catch(() => {
        if (!cancelled) {
          setOriginInfo(null);
        }
      })
      .finally(() => {
        if (!cancelled) setOriginResolved(true);
      });
    return () => {
      cancelled = true;
    };
  }, [activeDoc]);

  const lawOutline = useMemo<LawOutlineItem[]>(
    () => (parsed?.body ? extractLawOutline(parsed.body) : []),
    [parsed],
  );
  const relatedDocs = useMemo<LawDoc[]>(
    () => (activeDoc ? relatedLawDocs(activeDoc, docs) : []),
    [activeDoc, docs],
  );

  // 历史沿革：保留全部立法事件用于版本互跳；左侧主列表仅展示已收录原件的版本
  // （CR-20261229-010），未收录原件的早期事件只在待补清单中体现。
  const versionTimeline = useMemo<LawVersionItem[]>(() => {
    if (!activeDoc || !originResolved) return [];
    if (originInfo && originInfo.history.length > 0) {
      const baseTitle = originInfo.base_title || lawBaseTitle(activeDoc.title);
      return originInfo.history.map((event) => {
        const version = originInfo.versions.find((item) => item.date === event.date) ?? null;
        const targetDoc = version ? docs.find((doc) => doc.id === version.note_id) ?? null : null;
        const current = version
          ? version.note_id === activeDoc.id
          : event.date === originInfo.doc_date;
        return {
          date: event.date || "",
          label: event.label || "",
          detail: "",
          title: `${baseTitle}（${(event.date || "").slice(0, 4)}年${event.label || ""}）`,
          current,
          target: targetDoc,
          unlisted: !version,
        };
      });
    }
    // 无原件的历史沿革：仅当前法律 + 公布日期（不展示施行/时效等额外行）
    const rawDate = parsed?.meta?.["公布日期"] || (parsed?.meta?.["公布 / 施行"] || "").split(" / ")[0] || "";
    const publishDate = rawDate && rawDate !== "未知" ? rawDate : "";
    return [
      {
        date: publishDate,
        label: "制定",
        detail: "",
        title: activeDoc.title,
        current: true,
        target: null,
        unlisted: false,
      },
    ];
  }, [activeDoc, originResolved, originInfo, docs, parsed]);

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

  const hasFilters =
    Boolean(trimmedQuery) ||
    jurisdiction !== "all" ||
    level !== "all" ||
    status !== "all";

  function resetFilters() {
    pushLawNav(
      { query: "", jurisdiction: "all", level: "all", status: "all", activeTab: "search" },
      0,
    );
  }

  /** 法条页左上「返回」：回到检索页面并关闭当前法条标签；保留检索滚动进度，且可被上一步/下一步还原。 */
  function backToSearchFromDoc() {
    if (activeDoc) closeTab(activeDoc.id);
    else switchTab("search");
  }

  /** 返回知识库首页：先写入当前滚动进度，浏览器 Back 回到法规库时仍能恢复。 */
  function leaveLawLibrary() {
    writeCurrentNavState();
    if (navPersistTimerRef.current !== null) {
      window.clearTimeout(navPersistTimerRef.current);
      navPersistTimerRef.current = null;
    }
    try {
      window.localStorage.removeItem(LAW_NAV_STORAGE_KEY);
    } catch {
      // ignore
    }
    onBack();
  }

  function showDocxNotice(kind: "ok" | "error", text: string, duration = 2600) {
    setDocxNotice({ kind, text });
    if (docxNoticeTimerRef.current) window.clearTimeout(docxNoticeTimerRef.current);
    docxNoticeTimerRef.current = window.setTimeout(() => setDocxNotice(null), duration);
  }

  function scrollToTop() {
    contentRef.current?.scrollTo({ top: 0, behavior: "smooth" });
    setShowBackTop(false);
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
          <button type="button" onClick={leaveLawLibrary} className="text-ink-muted hover:text-ink">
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
        {failures.length > 0 ? (
          <p
            role="status"
            data-law-load-warning="true"
            data-law-load-failure-count={failures.length}
            data-law-load-failure-bases={failures.map((item) => item.baseName).join("、")}
            className="max-w-md text-center text-xs leading-6 text-warn"
          >
            {failures.length} 个法规分库加载失败（
            {failures.map((item) => `${item.baseName}：${item.message}`).join("；")}
            ），其余已成功加载的分库暂无可显示的法规。
          </p>
        ) : null}
        <div className="flex items-center gap-4 text-xs">
          {failures.length > 0 ? (
            <button
              type="button"
              data-law-load-retry="true"
              onClick={() => setReloadKey((value) => value + 1)}
              className="text-ink underline decoration-line underline-offset-4 hover:decoration-ink"
            >
              重试
            </button>
          ) : null}
          <button type="button" onClick={leaveLawLibrary} className="text-ink-muted hover:text-ink">
            返回知识库
          </button>
        </div>
      </div>
    );
  }

  const nameMatches = trimmedQuery
    ? visibleDocs.filter((doc) => doc.matchType !== "body")
    : visibleDocs;
  const bodyMatches = trimmedQuery
    ? visibleDocs.filter((doc) => doc.matchType === "body")
    : [];

  function navigateResults(event: ReactKeyboardEvent<HTMLInputElement | HTMLButtonElement>) {
    if (event.nativeEvent.isComposing || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const fromSearch = event.currentTarget === searchInputRef.current;
    if (fromSearch && event.key !== "ArrowDown") return;
    if (event.key === "Escape") {
      event.preventDefault();
      searchInputRef.current?.focus();
      return;
    }
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    const rows = contentRef.current?.querySelectorAll<HTMLButtonElement>("[data-law-result-id]");
    if (!rows?.length) return;
    const index = fromSearch ? -1 : Array.prototype.indexOf.call(rows, event.currentTarget);
    const next = index + (event.key === "ArrowDown" ? 1 : -1);
    event.preventDefault();
    if (next < 0) searchInputRef.current?.focus();
    else rows[next]?.focus();
  }

  function renderLawResult(doc: LawDoc) {
    const shownTitle = abbreviateLawTitle(doc.title);
    const region = [doc.jurKey || doc.rawJur, doc.level].filter(Boolean).join("\u00a0· ");
    return (
      <button
        key={doc.id}
        type="button"
        onKeyDown={navigateResults}
        data-law-result-id={doc.id}
        data-law-result-status={doc.status}
        title={`${shownTitle} ｜ 公布日期：${doc.publishDate || "—"} ｜ 施行日期：${doc.effectiveDate || "待补"} ｜ ${region}${doc.status ? ` · ${statusLabel(doc.status)}` : ""}`}
        onClick={() => openLaw(doc)}
        className="law-result group grid w-full items-center gap-x-2 rounded-none border-b border-line/70 py-2 text-left transition-colors duration-100 hover:bg-accent-weak/60 focus-visible:bg-accent-weak focus-visible:-outline-offset-2"
      >
        <span className="law-result-title min-w-0 truncate text-[13px] leading-5 text-ink decoration-line underline-offset-4 group-hover:underline">
          {shownTitle}
        </span>
        <span
          data-law-result-date="publish"
          className="whitespace-nowrap text-[11px] leading-4 text-ink-muted"
        >
          公布日期：{shortLawDate(doc.publishDate)}
        </span>
        <span
          data-law-result-date="effective"
          title={doc.effectiveDate || "待补"}
          className="truncate whitespace-nowrap text-[11px] leading-4 text-ink-muted"
        >
          施行日期：{shortLawDate(doc.effectiveDate, "待补")}
        </span>
        <span className="law-result-status flex items-center whitespace-nowrap">
          {doc.status ? (
            <span
              data-law-status-badge={doc.status}
              className={`inline-flex shrink-0 items-center rounded-[4px] px-1.5 py-0.5 text-xs font-normal leading-4 ${statusTone(doc.status)}`}
            >
              {statusLabel(doc.status)}
            </span>
          ) : null}
        </span>
        <span className="law-result-region min-w-0 text-xs leading-4 text-ink-muted">{region}</span>
      </button>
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
              onClick={leaveLawLibrary}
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
                  onClick={() =>
                    pushLawNav({ jurisdiction: "all", activeTab: "search" }, 0)
                  }
                  aria-pressed={jurisdiction === "all"}
                  className={choiceClass(jurisdiction === "all")}
                >
                  全部
                </button>
                {jurOptions.map((item) => (
                  <button
                    key={item}
                    type="button"
                    onClick={() =>
                      pushLawNav({ jurisdiction: item, activeTab: "search" }, 0)
                    }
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
              onChange={(value) =>
                pushLawNav({ level: value, activeTab: "search" }, 0)
              }
            />
            <LineSelect
              label="时效状态"
              value={status}
              options={statusOptions}
              allLabel="全部"
              formatLabel={statusLabel}
              onChange={(value) =>
                pushLawNav({ status: value, activeTab: "search" }, 0)
              }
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
            onClick={() => switchTab("search")}
            aria-current={showingSearch ? "page" : undefined}
            className={`shrink-0 rounded-[7px] px-3 py-1 text-xs leading-5 transition-colors duration-150 ${
              showingSearch
                ? "bg-ink text-paper"
                : "bg-side text-ink-muted hover:bg-side-active hover:text-ink"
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
                    : "bg-side text-ink-muted hover:bg-side-active hover:text-ink"
                }`}
                data-law-opened-tab={doc.id}
              >
                <button
                  type="button"
                  data-law-tab={doc.id}
                  onClick={() => switchTab(doc.id)}
                  aria-current={active ? "page" : undefined}
                  title={abbreviateLawTitle(doc.title)}
                  className={`max-w-[210px] truncate py-1 pl-3 pr-1 text-xs leading-5 transition-colors duration-150 ${
                    active ? "text-paper" : ""
                  }`}
                >
                  {simplifyLawName(abbreviateLawTitle(doc.title))}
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
        {failures.length > 0 ? (
          <div
            role="status"
            data-law-load-warning="true"
            data-law-load-failure-count={failures.length}
            data-law-load-failure-bases={failures.map((item) => item.baseName).join("、")}
            className="mb-3 flex shrink-0 flex-wrap items-start justify-between gap-x-3 gap-y-1 rounded-control border border-warn/25 bg-warn/5 px-3 py-2 text-xs leading-5 text-warn"
          >
            <span className="min-w-0 break-words">
              {failures.length} 个法规分库加载失败（
              {failures.map((item) => `${item.baseName}：${item.message}`).join("；")}
              ），当前仅显示其余分库的法规。
            </span>
            <button
              type="button"
              data-law-load-retry="true"
              onClick={() => setReloadKey((value) => value + 1)}
              className="shrink-0 text-ink underline decoration-line underline-offset-4 hover:decoration-ink"
            >
              重试
            </button>
          </div>
        ) : null}
        {showingSearch ? (
          <div className="law-search-box mb-3 flex h-10 w-full shrink-0 items-center gap-2 rounded-control border border-line bg-surface px-3 text-ink shadow-card">
            <span className="text-ink-muted">
              <SearchIcon />
            </span>
            <input
              ref={searchInputRef}
              onKeyDown={navigateResults}
              value={query}
              onChange={(event) => replaceSearchState({ query: event.target.value })}
              aria-label="搜索法规"
              placeholder="搜索法规"
              autoComplete="off"
              style={{ outline: "none", boxShadow: "none", appearance: "none" }}
              className="h-full min-w-0 flex-1 appearance-none border-0 bg-transparent p-0 text-[13px] text-ink outline-none ring-0 placeholder:text-ink-muted focus:outline-none focus:ring-0 focus-visible:outline-none"
            />
            {query ? (
              <button
                type="button"
                onClick={() => replaceSearchState({ query: "" })}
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
          onScroll={handleContentScroll}
          className="law-scroll-thin min-h-0 flex-1 overflow-y-auto overscroll-contain pb-12"
        >
          {showingSearch ? (
            <div className="w-full" data-law-results="true">
              <div className="flex items-baseline justify-between gap-3 border-b border-line pb-2 text-[11px] leading-5 text-ink-muted">
                <span className="truncate">
                  {trimmedQuery ? `“${trimmedQuery}”` : "检索"}
                </span>
                <span className="shrink-0 font-mono">
                  {searchLoading ? "…" : `${visibleDocs.length} 条`}
                </span>
              </div>
              {searchError ? (
                <div className="flex items-center gap-3 py-3 text-xs leading-5" data-law-search-error="true">
                  <span className="text-danger">检索失败，请重试</span>
                  <button
                    type="button"
                    data-law-search-retry="true"
                    onClick={() => setSearchRetryKey((value) => value + 1)}
                    className="text-ink underline decoration-line underline-offset-4 hover:decoration-ink"
                  >
                    重试
                  </button>
                </div>
              ) : null}
              {searchFailures.length > 0 && !searchError ? (
                <div
                  role="status"
                  data-law-search-warning="true"
                  data-law-search-failure-count={searchFailures.length}
                  data-law-search-failure-bases={searchFailures.map((item) => item.baseName).join("、")}
                  className="mt-2 flex flex-wrap items-start justify-between gap-x-3 gap-y-1 rounded-control border border-warn/25 bg-warn/5 px-3 py-2 text-xs leading-5 text-warn"
                >
                  <span className="min-w-0 break-words">
                    {searchFailures.length} 个法规分库检索失败（
                    {searchFailures.map((item) => `${item.baseName}：${item.message}`).join("；")}
                    ），结果可能不完整。
                  </span>
                  <button
                    type="button"
                    data-law-search-retry="true"
                    onClick={() => setSearchRetryKey((value) => value + 1)}
                    className="shrink-0 text-ink underline decoration-line underline-offset-4 hover:decoration-ink"
                  >
                    重试
                  </button>
                </div>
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
                <div role="group" aria-label="法规列表">
                  {nameMatches.length > 0 ? (
                    <>
                      {trimmedQuery && bodyMatches.length > 0 ? (
                        <div
                          className="flex items-baseline justify-between gap-3 border-b border-line/60 pb-1.5 pt-4"
                          data-law-result-group="name"
                        >
                          <span className="text-[15px] leading-6 text-ink">名称匹配</span>
                          <span className="font-mono text-[11px] leading-4 text-ink-muted">{nameMatches.length} 条</span>
                        </div>
                      ) : null}
                      {nameMatches.map(renderLawResult)}
                    </>
                  ) : null}
                  {bodyMatches.length > 0 ? (
                    <>
                      <div
                        className="flex items-baseline justify-between gap-3 border-b border-line/60 pb-1.5 pt-4"
                        data-law-result-group="body"
                      >
                        <span className="text-[15px] leading-6 text-ink">正文提及</span>
                        <span className="font-mono text-[11px] leading-4 text-ink-muted">{bodyMatches.length} 条</span>
                      </div>
                      {bodyMatches.map(renderLawResult)}
                    </>
                  ) : null}
                </div>
              )}
            </div>
          ) : activeDoc ? (
            <div className="w-full pr-14" data-law-content="true">
              <header className="border-b border-line pb-2">
                <h2 className="break-words font-serif text-[27px] leading-[1.4] tracking-[-0.01em] text-ink">
                  {abbreviateLawTitle(activeDoc.title)}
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
                  <LawBody content={parsed.body} />
                ) : (
                  <p className="text-xs text-ink-muted">暂无全文</p>
                )}
              </div>
            </div>
          ) : null}
        </div>

        {activeDoc ? (
          <div className="pointer-events-none absolute bottom-14 right-2.5 z-40 flex flex-col items-end">
            <button
              type="button"
              onClick={scrollToTop}
              aria-label="回到最上面"
              aria-hidden={!showBackTop}
              tabIndex={showBackTop ? 0 : -1}
              data-law-backtop="true"
              data-law-backtop-visible={showBackTop ? "true" : "false"}
              className={`group pointer-events-auto relative flex h-9 w-9 items-center justify-center rounded-full bg-ink text-paper shadow-card transition-colors hover:bg-accent ${
                showBackTop
                  ? "translate-y-0 opacity-100"
                  : "pointer-events-none translate-y-2 opacity-0"
              }`}
            >
              <ArrowUpIcon />
              <TooltipHint label="回到最上面" />
            </button>
            <button
              type="button"
              onClick={() => void handleDownloadDocx()}
              disabled={docxBusy}
              aria-label="下载文件"
              className="group pointer-events-auto relative mt-2 flex h-9 w-9 items-center justify-center rounded-full bg-ink text-paper shadow-card transition-colors hover:bg-accent disabled:opacity-50"
            >
              {docxBusy ? (
                <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-paper/35 border-t-paper" aria-hidden="true" />
              ) : (
                <DownloadIcon />
              )}
              <TooltipHint label="下载文件" placement="bottom" />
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
              ? "bg-surface text-ok"
              : "bg-surface text-danger"
          }`}
        >
          {docxNotice.kind === "ok" ? <SuccessCheckIcon /> : <span className="font-normal">!</span>}
          <span>{docxNotice.text}</span>
        </div>
      ) : null}
    </div>
  );
}
