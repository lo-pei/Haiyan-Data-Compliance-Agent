"use client";

import Link from "next/link";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type ReactNode,
} from "react";

import KnowledgeGraphView from "@/components/knowledge/KnowledgeGraph";
import KnowledgeMarkdown from "@/components/knowledge/KnowledgeMarkdown";
import KnowledgeQaHistoryPanel from "@/components/KnowledgeQaHistoryPanel";
import KnowledgeQaSnapshotPanel from "@/components/KnowledgeQaSnapshotPanel";
import { ApiError, fetchMe, getUser } from "@/lib/api";
import { isCaseLibraryBaseName, isLawLibraryBaseName } from "@/lib/knowledgeModules";
import {
  createLocalBase,
  deleteLocalBase,
  ensureLocalPermission,
  getLocalNote,
  isFileSystemAccessSupported,
  listLocalBases,
  listLocalNotes,
  LocalKnowledgeError,
  updateLocalBase,
} from "@/lib/knowledgeLocal";
import {
  buildKnowledgeGraph,
  composeMarkdownFile,
  extractHeadings,
  MAX_ALIASES,
  MAX_ALIAS_CHARS,
  MAX_BASE_NAME_CHARS,
  MAX_NOTE_CHARS,
  MAX_TAGS,
  MAX_TAG_CHARS,
  LOCAL_ASK_ENGINE,
  LOCAL_ASK_PROMPT_VERSION,
  parseImportedFiles,
  sanitizeFilename,
  validateFolder,
  validateTitle,
  type KnowledgeAskResult,
  type KnowledgeBase,
  type KnowledgeCitation,
  type KnowledgeImportItem,
  type KnowledgeImportResult,
  type KnowledgeNoteDetail,
  type KnowledgeNoteInput,
  type KnowledgeNoteSummary,
  type KnowledgeQaRecordSummary,
  type KnowledgeSearchResult,
} from "@/lib/knowledge";
import {
  askWorkspaceBase,
  createWorkspaceBase,
  createWorkspaceNote,
  deleteWorkspaceBase,
  deleteAllWorkspaceQaRecords,
  deleteWorkspaceQaRecord,
  deleteWorkspaceNote,
  getWorkspaceNote,
  importWorkspaceNotes,
  listWorkspaceBases,
  listWorkspaceNotes,
  listWorkspaceQaRecords,
  pullWorkspaceBase,
  searchWorkspaceNotes,
  syncWorkspaceBase,
  updateWorkspaceBase,
  updateWorkspaceNote,
  type LocalBaseRead,
  type LocalWorkspaceRead,
} from "@/lib/knowledgeWorkspaceApi";

// 知识库本地优先工作区（CR-20261222-400）
// - 每个账号一个「总知识库」：安装根 <knowledge>/<租户>/<用户>/（由后端提供绝对路径）；
// - 总知识库下是若干「知识库」（子文件夹），笔记就是真实 .md 文件，默认仅保存在本机；
// - 每个知识库一个「同步云端」开关（默认关）：开启后本地为唯一写源，自动镜像到当前账号云端副本；
//   关闭会二次确认并删除云端副本（本地文件保留）；「立即同步」手动对账；「从云端恢复」显式覆盖同名本地文件；
// - 旧浏览器本地文件夹登记改为「导入旧本地文件夹」一次性导入（成功后移除旧登记、不删本地文件）；
// - 旧云端知识库由后端在首次进入时迁移为「已同步云端」的知识库（同 id、同名称）。
// 旧 KnowledgeWorkspace.tsx 保留但不再由 /knowledge 渲染；本组件只使用新的 workspace API。

type WorkspaceView = "notes" | "ask" | "graph";
type EditorMode = "create" | "edit";

type EditorState = {
  mode: EditorMode;
  noteId?: string;
  title: string;
  folder: string;
  tags: string;
  aliases: string;
  content: string;
  version?: number;
  extraFrontmatter: string;
};

type FolderNode = {
  path: string;
  name: string;
  folders: FolderNode[];
  notes: KnowledgeNoteSummary[];
};

type ConfirmState = {
  title: string;
  message: string;
  confirmLabel: string;
  tone?: "danger" | "default";
  action: () => void | Promise<void>;
};

type BaseModalState = {
  mode: "create" | "edit";
  baseId?: string;
  name: string;
  description: string;
  error: string;
  busy: boolean;
};

type ImportedFile = { name: string; webkitRelativePath?: string; text: string };

type ToastState = { id: number; text: string };

type LegacyProgress = {
  oldId: string;
  baseId: string;
  baseName: string;
  items: KnowledgeImportItem[];
  nextIndex: number;
  createdCount: number;
  skippedCount: number;
  skipped: { title: string; reason: string }[];
  total: number;
};

type LegacyResult = {
  baseName: string;
  oldName: string;
  createdCount: number;
  skippedCount: number;
  total: number;
  skipped: { title: string; reason: string }[];
  removed: boolean;
  warning: string;
};

const SELECTION_PREFIX = "idca.knowledgeHub.base.";
const NOTE_SELECTION_PREFIX = "idca.knowledgeHub.note.";
const MAX_IMPORT_FILES = 100;
const MAX_IMPORT_BYTES = 1_000_000;
const LEGACY_BATCH_SIZE = 100;

function selectionKey(userId: string): string {
  return `${SELECTION_PREFIX}${userId}`;
}

function noteSelectionKey(userId: string, baseId: string): string {
  return `${NOTE_SELECTION_PREFIX}${userId}.${baseId}`;
}

function readStored(key: string): string {
  try {
    return window.localStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}

function writeStored(key: string, value: string): void {
  try {
    if (value) window.localStorage.setItem(key, value);
    else window.localStorage.removeItem(key);
  } catch {
    // 本机存储不可用时忽略
  }
}

const GENERIC_API_MESSAGE = "请求失败，请稍后重试";

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    // 领域校验错误带后端 message（422 code 1008 / 409 / 502 code 1013）；
    // FastAPI 请求体校验失败（Pydantic）返回 {detail:[...]}，apiRequest 拿不到 message，此时用兜底文案。
    const message = error.message && error.message !== GENERIC_API_MESSAGE ? error.message : "";
    if (error.status === 422) return message || "请求参数不合法，请检查填写内容后重试。";
    if (error.status === 409) return message || "同名内容已存在，请更换名称后重试。";
    if (error.status === 502) return message || "同步失败，本地文件不受影响；请稍后重试。";
    if (error.status === 404) return message || "内容不存在，可能已被移动或删除；请刷新后重试。";
    if (error.status === 401) return message || "登录状态已失效，请重新登录。";
    return message || "请求失败，请稍后重试。";
  }
  if (error instanceof LocalKnowledgeError) return error.message;
  if (error instanceof Error && error.message) return error.message;
  return "操作失败，请稍后重试。";
}

function isCancel(error: unknown): boolean {
  if (error instanceof LocalKnowledgeError && error.code === "cancelled") return true;
  return Boolean(error && typeof error === "object" && (error as { name?: string }).name === "AbortError");
}

function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function formatShortTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function splitListInput(raw: string, stripHash = false): string[] {
  const seen = new Set<string>();
  const result: string[] = [];
  for (const piece of raw.split(/[,，\n]/)) {
    let value = piece.trim();
    if (stripHash) value = value.replace(/^#+/, "").trim();
    if (!value) continue;
    const key = value.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    result.push(value);
  }
  return result;
}

function collectFolderPaths(notes: KnowledgeNoteSummary[]): string[] {
  const set = new Set<string>();
  for (const note of notes) {
    const parts = (note.folder || "").split("/").filter(Boolean);
    let path = "";
    for (const part of parts) {
      path = path ? `${path}/${part}` : part;
      set.add(path);
    }
  }
  return Array.from(set).sort((a, b) => a.localeCompare(b, "zh-CN"));
}

function buildFolderTree(notes: KnowledgeNoteSummary[]): FolderNode {
  const root: FolderNode = { path: "", name: "", folders: [], notes: [] };
  const map = new Map<string, FolderNode>([["", root]]);
  for (const note of notes) {
    const parts = (note.folder || "").split("/").filter(Boolean);
    let current = root;
    let path = "";
    for (const part of parts) {
      path = path ? `${path}/${part}` : part;
      let next = map.get(path);
      if (!next) {
        next = { path, name: part, folders: [], notes: [] };
        map.set(path, next);
        current.folders.push(next);
      }
      current = next;
    }
    current.notes.push(note);
  }
  const sortNode = (node: FolderNode) => {
    node.notes.sort((a, b) => a.title.localeCompare(b.title, "zh-CN"));
    node.folders.sort((a, b) => a.name.localeCompare(b.name, "zh-CN"));
    node.folders.forEach(sortNode);
  };
  sortNode(root);
  return root;
}

function countNotes(node: FolderNode): number {
  return node.notes.length + node.folders.reduce((sum, child) => sum + countNotes(child), 0);
}

function noteKeyFor(title: string): string {
  return title.trim().toLowerCase();
}

function findNoteByLink(
  notes: KnowledgeNoteSummary[],
  target: string,
): KnowledgeNoteSummary | undefined {
  const wanted = noteKeyFor(target);
  if (!wanted) return undefined;
  return (
    notes.find((note) => noteKeyFor(note.title) === wanted) ??
    notes.find((note) => note.aliases.some((alias) => noteKeyFor(alias) === wanted))
  );
}

function noteFolderLabel(folder: string): string {
  return folder.trim() || "根目录";
}

function defaultLegacyName(name: string): string {
  const clean = name.trim() || "本地文件夹";
  return `旧本地-${clean}`.slice(0, MAX_BASE_NAME_CHARS);
}

function legacyPermissionLabel(permission: string | undefined): string {
  switch (permission) {
    case "granted":
      return "已授权";
    case "prompt":
      return "需重新授权";
    case "denied":
      return "权限被拒绝";
    default:
      return "权限不可用";
  }
}

function engineLabel(result: KnowledgeAskResult): string {
  if (result.engine === LOCAL_ASK_ENGINE) return "本机检索 · 原文摘录";
  if (result.engine === "llm") return "模型回答 · 引用已核验";
  return "摘录式回答 · 未调用模型";
}

function citationHeading(heading: string): string | undefined {
  const parts = heading
    .split(/\s*(?:\/|›|>)\s*/)
    .map((part) => part.trim())
    .filter(Boolean);
  return parts.length > 0 ? parts[parts.length - 1] : undefined;
}

/* -------------------------------------------------------------------------- */
/*                                   图标                                      */
/* -------------------------------------------------------------------------- */

function NoteMark() {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="h-3.5 w-3.5 shrink-0"
      aria-hidden="true"
    >
      <path d="M4 2.8h5.2L12 5.6v7.6H4z" />
      <path d="M9.2 2.8v2.8H12M6 8.2h4M6 10.6h2.8" />
    </svg>
  );
}

function CloudMark({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`${className} shrink-0`}
      aria-hidden="true"
    >
      <path d="M4.4 12.2h7.1a2.4 2.4 0 0 0 .4-4.8A4.1 4.1 0 0 0 4 6.7a2.8 2.8 0 0 0 .4 5.5z" />
    </svg>
  );
}

function LaptopMark({ className = "h-3.5 w-3.5" }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`${className} shrink-0`}
      aria-hidden="true"
    >
      <rect x="3" y="3.6" width="10" height="6.8" rx="1.2" />
      <path d="M2 12.4h12" />
    </svg>
  );
}

function SearchMark() {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted"
      aria-hidden="true"
    >
      <circle cx="7" cy="7" r="4" />
      <path d="M10 10l3.2 3.2" />
    </svg>
  );
}

function FolderMark() {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="h-3.5 w-3.5 shrink-0"
      aria-hidden="true"
    >
      <path d="M2.2 4.6a1 1 0 0 1 1-1h2.4l1.4 1.4h5.8a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1H3.2a1 1 0 0 1-1-1z" />
    </svg>
  );
}

function ChevronMark({ open }: { open: boolean }) {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`h-3 w-3 shrink-0 text-ink-muted transition-transform duration-150 ${open ? "rotate-90" : ""}`}
      aria-hidden="true"
    >
      <path d="M6 3.5L10.5 8 6 12.5" />
    </svg>
  );
}

function CloseMark() {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      className="h-4 w-4"
      aria-hidden="true"
    >
      <path d="M4 4l8 8M12 4l-8 8" />
    </svg>
  );
}

function PlusMark() {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      className="h-3.5 w-3.5 shrink-0"
      aria-hidden="true"
    >
      <path d="M8 3v10M3 8h10" />
    </svg>
  );
}

function CopyMark() {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.4"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="h-3.5 w-3.5 shrink-0"
      aria-hidden="true"
    >
      <rect x="5.4" y="5.4" width="7" height="7.8" rx="1.2" />
      <path d="M10.6 5.4V4a1.2 1.2 0 0 0-1.2-1.2H4.2A1.2 1.2 0 0 0 3 4v6.6a1.2 1.2 0 0 0 1.2 1.2h1.2" />
    </svg>
  );
}

function EditMark() {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="h-3.5 w-3.5 shrink-0"
      aria-hidden="true"
    >
      <path d="M11.5 2.8l1.7 1.7-7.8 7.8-2.3.6.6-2.3z" />
    </svg>
  );
}

/* -------------------------------------------------------------------------- */
/*                              通用弹层与工具栏                                */
/* -------------------------------------------------------------------------- */

function ModalShell({
  title,
  subtitle,
  onClose,
  children,
  wide = false,
}: {
  title: string;
  subtitle?: string;
  onClose: () => void;
  children: ReactNode;
  wide?: boolean;
}) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 px-3 py-6"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`flex max-h-[88vh] w-full flex-col overflow-hidden rounded-card border border-line bg-surface shadow-card ${
          wide ? "max-w-2xl" : "max-w-md"
        }`}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-4 py-3.5 sm:px-5">
          <div className="min-w-0">
            <h2 className="font-serif text-lg leading-snug text-ink">{title}</h2>
            {subtitle ? <p className="mt-0.5 text-xs leading-6 text-ink-muted">{subtitle}</p> : null}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label={`关闭${title}`}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-ink-muted transition-colors duration-150 hover:bg-chip-hover hover:text-ink"
          >
            <CloseMark />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4 sm:px-5">{children}</div>
      </div>
    </div>
  );
}

function ConfirmDialog({
  state,
  onClose,
}: {
  state: ConfirmState;
  onClose: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function confirm() {
    setBusy(true);
    setError("");
    try {
      await state.action();
      onClose();
    } catch (cause) {
      setError(errorText(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <ModalShell title={state.title} onClose={() => (busy ? undefined : onClose())}>
      <p className="whitespace-pre-wrap text-sm leading-7 text-ink-muted">{state.message}</p>
      {error ? (
        <p
          role="alert"
          className="mt-3 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger"
        >
          {error}
        </p>
      ) : null}
      <div className="mt-5 flex items-center justify-end gap-2">
        <button
          type="button"
          onClick={onClose}
          disabled={busy}
          className="inline-flex h-9 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
        >
          取消
        </button>
        <button
          type="button"
          data-testid="confirm-ok"
          onClick={() => void confirm()}
          disabled={busy}
          className={`inline-flex h-9 items-center rounded-control px-4 text-xs font-normal transition-colors duration-150 disabled:opacity-40 ${
            state.tone === "danger"
              ? "border border-danger bg-danger/5 text-danger hover:bg-danger hover:text-paper"
              : "bg-ink text-paper hover:bg-accent"
          }`}
        >
          {busy ? "处理中…" : state.confirmLabel}
        </button>
      </div>
    </ModalShell>
  );
}

function EditorToolbar({
  onInsert,
}: {
  onInsert: (before: string, after?: string, placeholder?: string) => void;
}) {
  const button =
    "inline-flex h-8 min-w-8 items-center justify-center rounded-control border border-line bg-surface px-2 text-xs text-ink transition-colors duration-150 hover:border-ink";
  return (
    <div className="flex flex-wrap items-center gap-1.5" aria-label="Markdown 编辑工具栏">
      <button type="button" className={button} title="加粗" onClick={() => onInsert("**", "**", "加粗文字")}>
        <span className="font-semibold">B</span>
      </button>
      <button type="button" className={button} title="斜体" onClick={() => onInsert("*", "*", "斜体文字")}>
        <span className="italic">I</span>
      </button>
      <button type="button" className={button} title="二级标题" onClick={() => onInsert("\n## ", "", "小节标题")}>
        H2
      </button>
      <button type="button" className={button} title="无序列表" onClick={() => onInsert("\n- ", "", "列表项")}>
        列表
      </button>
      <button type="button" className={button} title="引用" onClick={() => onInsert("\n> ", "", "引用内容")}>
        引用
      </button>
      <button type="button" className={button} title="行内代码" onClick={() => onInsert("`", "`", "code")}>
        代码
      </button>
      <button type="button" className={button} title="双链笔记" onClick={() => onInsert("[[", "]]", "笔记标题")}>
        双链
      </button>
      <button type="button" className={button} title="外部链接" onClick={() => onInsert("[", "](https://)", "链接文字")}>
        链接
      </button>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/*                        问答：本机检索 · 原文摘录                            */
/* -------------------------------------------------------------------------- */

function inlineWithCitations(
  text: string,
  keyPrefix: string,
  byIndex: Map<number, KnowledgeCitation>,
  onCitationClick: (index: number) => void,
): ReactNode[] {
  const parts = text.split(/(\[\d+\])/g);
  return parts.map((part, index) => {
    const match = /^\[(\d+)\]$/.exec(part);
    if (match && byIndex.has(Number(match[1]))) {
      const citationIndex = Number(match[1]);
      return (
        <button
          key={`${keyPrefix}-cite-${index}`}
          type="button"
          onClick={() => onCitationClick(citationIndex)}
          aria-label={`查看引用 ${citationIndex}`}
          title={`查看引用 ${citationIndex}`}
          className="mx-0.5 inline-flex h-[18px] min-w-[18px] translate-y-[-1px] items-center justify-center rounded-[5px] bg-accent-weak px-1 align-middle font-mono text-xs font-normal text-accent transition-colors duration-150 hover:bg-accent hover:text-paper"
        >
          {citationIndex}
        </button>
      );
    }
    return <span key={`${keyPrefix}-text-${index}`}>{part}</span>;
  });
}

function AnswerBody({
  answer,
  citations,
  onCitationClick,
}: {
  answer: string;
  citations: KnowledgeCitation[];
  onCitationClick: (index: number) => void;
}) {
  const byIndex = useMemo(() => new Map(citations.map((item) => [item.index, item])), [citations]);
  const lines = answer.replace(/\r\n?/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) {
      index += 1;
      continue;
    }
    if (/^\s*>\s?/.test(line)) {
      const quoteLines: string[] = [];
      while (index < lines.length && /^\s*>\s?/.test(lines[index])) {
        quoteLines.push(lines[index].replace(/^\s*>\s?/, ""));
        index += 1;
      }
      blocks.push(
        <blockquote
          key={`quote-${index}`}
          className="my-2 border-l-2 border-gold/70 bg-surface px-3 py-2 text-xs leading-7 text-ink-muted"
        >
          {quoteLines.map((quote, quoteIndex) => (
            <p key={`q-${quoteIndex}`} className="whitespace-pre-wrap break-words first:mt-0 last:mb-0">
              {inlineWithCitations(quote, `q${index}-${quoteIndex}`, byIndex, onCitationClick)}
            </p>
          ))}
        </blockquote>,
      );
      continue;
    }
    if (/^\s*\d+[.)]\s+/.test(line)) {
      const items: string[] = [];
      while (index < lines.length && /^\s*\d+[.)]\s+/.test(lines[index])) {
        items.push(lines[index].replace(/^\s*\d+[.)]\s+/, ""));
        index += 1;
      }
      blocks.push(
        <ol
          key={`list-${index}`}
          className="my-2 list-decimal space-y-1.5 pl-5 text-sm leading-7 text-ink marker:font-mono marker:text-ink-muted"
        >
          {items.map((item, itemIndex) => (
            <li key={`li-${itemIndex}`} className="whitespace-pre-wrap break-words pl-0.5">
              {inlineWithCitations(item, `li${index}-${itemIndex}`, byIndex, onCitationClick)}
            </li>
          ))}
        </ol>,
      );
      continue;
    }
    const paragraph: string[] = [line];
    index += 1;
    while (
      index < lines.length &&
      lines[index].trim() &&
      !/^\s*>\s?/.test(lines[index]) &&
      !/^\s*\d+[.)]\s+/.test(lines[index])
    ) {
      paragraph.push(lines[index]);
      index += 1;
    }
    blocks.push(
      <p
        key={`p-${index}`}
        className="my-2 whitespace-pre-wrap break-words text-sm leading-7 text-ink first:mt-0 last:mb-0"
      >
        {inlineWithCitations(paragraph.join("\n"), `p${index}`, byIndex, onCitationClick)}
      </p>,
    );
  }
  return <div className="text-sm leading-7 text-ink">{blocks}</div>;
}

/** 问答历史每页条数（与后端 limit 上限 50 兼容，取 20 与既有交互一致）。 */
const QA_RECORD_PAGE_SIZE = 20;

function AskPanel({
  base,
  notes,
  notesLoading,
  notesError,
  onOpenNote,
  onGoNotes,
}: {
  base: LocalBaseRead;
  notes: KnowledgeNoteSummary[];
  notesLoading: boolean;
  notesError: string;
  onOpenNote: (noteId: string, heading?: string) => void;
  onGoNotes: () => void;
}) {
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<KnowledgeAskResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  // 问答历史与引用快照（独立于上方问答表单：加载/错误/重试只影响本区域）。
  const [currentRecordId, setCurrentRecordId] = useState("");
  const [records, setRecords] = useState<KnowledgeQaRecordSummary[]>([]);
  const [recordsTotal, setRecordsTotal] = useState(0);
  const [recordsLoading, setRecordsLoading] = useState(true);
  const [recordsError, setRecordsError] = useState("");
  const [recordsVersion, setRecordsVersion] = useState(0);
  const [selectedRecordId, setSelectedRecordId] = useState("");
  const [deletedNoticeId, setDeletedNoticeId] = useState("");
  // 历史范围（当前知识库 / 全部知识库）与分页：默认只看当前知识库最近 20 条。
  const [recordScope, setRecordScope] = useState<"base" | "all">("base");
  const [recordOffset, setRecordOffset] = useState(0);
  const [deletingAll, setDeletingAll] = useState(false);
  const [deleteAllError, setDeleteAllError] = useState("");
  const [deleteAllNotice, setDeleteAllNotice] = useState("");
  const recordsSeqRef = useRef(0);
  // 本面板生命周期内已删除的记录 id：避免在途的列表响应把已删除记录重新带回。
  const deletedRecordIdsRef = useRef<Set<string>>(new Set());

  const suggestions = useMemo(() => {
    const items: string[] = [];
    if (notes[0]) items.push(`总结《${notes[0].title}》的要点`);
    const tag = notes.flatMap((note) => note.tags).find(Boolean);
    if (tag) items.push(`关于「${tag}」有哪些记录？`);
    if (notes[1]) items.push(`《${notes[1].title}》主要讲了什么？`);
    return items.slice(0, 3);
  }, [notes]);

  // 问答历史：按范围（当前知识库 / 全部知识库）分页加载，每页 QA_RECORD_PAGE_SIZE 条。
  // AskPanel 以 base.id 为 key（切换知识库会重新挂载），重新打开问答 tab 也会重新挂载，
  // 因此不会保留上一个知识库的历史 / 选择 / 详情。
  useEffect(() => {
    let cancelled = false;
    const seq = recordsSeqRef.current + 1;
    recordsSeqRef.current = seq;
    setRecordsLoading(true);
    setRecordsError("");
    void listWorkspaceQaRecords({
      baseId: recordScope === "base" ? base.id : undefined,
      limit: QA_RECORD_PAGE_SIZE,
      offset: recordOffset,
    })
      .then((data) => {
        if (cancelled || recordsSeqRef.current !== seq) return;
        const all = Array.isArray(data.items) ? data.items : [];
        const visible = all.filter((item) => item && !deletedRecordIdsRef.current.has(item.id));
        const removed = all.length - visible.length;
        const total =
          typeof data.total === "number" && Number.isFinite(data.total) ? data.total : all.length;
        const effectiveTotal = Math.max(visible.length, total - removed);
        // 删除后当前页可能变空而更早还有记录：回退到最后一页，避免停在空白页。
        if (visible.length === 0 && recordOffset > 0 && effectiveTotal > 0) {
          const lastStart = Math.floor((effectiveTotal - 1) / QA_RECORD_PAGE_SIZE) * QA_RECORD_PAGE_SIZE;
          if (lastStart !== recordOffset) {
            setRecordOffset(lastStart);
            return;
          }
        }
        setRecords(visible);
        setRecordsTotal(effectiveTotal);
        setRecordsLoading(false);
      })
      .catch((cause) => {
        if (cancelled || recordsSeqRef.current !== seq) return;
        setRecordsError(errorText(cause));
        setRecordsLoading(false);
      });
    return () => {
      cancelled = true;
      if (recordsSeqRef.current === seq) recordsSeqRef.current += 1;
    };
  }, [base.id, recordScope, recordOffset, recordsVersion]);

  async function submit() {
    const text = question.trim();
    if (!text) {
      setError("请先输入问题。");
      return;
    }
    if (text.length > 1000) {
      setError("问题不能超过 1000 字，请精简后重试。");
      return;
    }
    setLoading(true);
    setError("");
    setResult(null);
    setCurrentRecordId("");
    try {
      const data = await askWorkspaceBase(base.id, text, 5);
      setResult(data);
      // 每次成功问答都会保存为账号内问答记录：自动选中它，并刷新问答记录与快照。
      const recordId = typeof data.record_id === "string" ? data.record_id.trim() : "";
      if (recordId) {
        deletedRecordIdsRef.current.delete(recordId);
        // 先乐观插入，让新记录立即出现在问答记录中；随后由列表请求结果校准（时间 / 引用数等）。
        const optimistic: KnowledgeQaRecordSummary = {
          id: recordId,
          base_id: base.id,
          base_name: base.name,
          question:
            typeof data.question === "string" && data.question.trim() ? data.question : text,
          status: data.status,
          engine: data.engine,
          model: data.model,
          prompt_version: data.prompt_version,
          degraded_reason: data.degraded_reason,
          retrieved_count:
            typeof data.retrieved_count === "number" && Number.isFinite(data.retrieved_count)
              ? data.retrieved_count
              : 0,
          top_k: 5,
          citation_count: Array.isArray(data.citations) ? data.citations.length : 0,
          created_at: new Date().toISOString(),
        };
        setRecords((previous) => [optimistic, ...previous.filter((item) => item.id !== recordId)]);
        setRecordsTotal((previous) => previous + 1);
        setRecordsError("");
        setCurrentRecordId(recordId);
        setSelectedRecordId(recordId);
        setDeletedNoticeId("");
        setDeleteAllNotice("");
        if (recordOffset !== 0) {
          // 不在第一页时回到第一页，让新记录出现在列表最前（offset 变化会触发重新加载）。
          setRecordOffset(0);
        } else {
          setRecordsVersion((value) => value + 1);
        }
      }
    } catch (cause) {
      setError(errorText(cause));
    } finally {
      setLoading(false);
    }
  }

  function jumpToCitation(index: number) {
    if (!result) return;
    const citation = result.citations.find((item) => item.index === index);
    if (citation) onOpenNote(citation.note_id, citationHeading(citation.heading));
  }

  function selectQaRecord(recordId: string) {
    setSelectedRecordId(recordId);
    setDeletedNoticeId("");
  }

  // 删除问答记录（只删记录及其引用快照，不改原始笔记）；失败时向上抛出，由列表行 / 快照面板局部提示。
  async function removeQaRecord(recordId: string): Promise<void> {
    const wasSelected = selectedRecordId === recordId;
    const wasCurrent = currentRecordId === recordId;
    await deleteWorkspaceQaRecord(recordId);
    deletedRecordIdsRef.current.add(recordId);
    setRecords((previous) => previous.filter((item) => item.id !== recordId));
    setRecordsTotal((previous) => Math.max(0, previous - 1));
    if (wasSelected) {
      setSelectedRecordId((previous) => (previous === recordId ? "" : previous));
      setDeletedNoticeId(recordId);
    }
    if (wasCurrent) {
      setCurrentRecordId((previous) => (previous === recordId ? "" : previous));
    }
    setDeleteAllNotice("");
    // 重新加载一次：校准 total 与分页（当前页删空时自动回退到最后一页）。
    setRecordsVersion((value) => value + 1);
  }

  // 切换历史范围：回到第一页并清空选择，避免跨知识库串详情。
  function changeRecordScope(next: "base" | "all") {
    if (next === recordScope) return;
    setRecordScope(next);
    setRecordOffset(0);
    setSelectedRecordId("");
    setDeletedNoticeId("");
    setDeleteAllError("");
    setDeleteAllNotice("");
  }

  function changeRecordPage(nextOffset: number) {
    setRecordOffset(Math.max(0, nextOffset));
    setDeleteAllError("");
    setDeleteAllNotice("");
  }

  // 删除当前范围内的全部问答记录；失败由历史面板局部提示，不影响上方问答表单。
  async function removeAllQaRecords(): Promise<void> {
    if (deletingAll) return;
    setDeletingAll(true);
    setDeleteAllError("");
    setDeleteAllNotice("");
    try {
      const data = await deleteAllWorkspaceQaRecords(
        recordScope === "base" ? base.id : undefined,
      );
      const deleted = data && typeof data.deleted === "number" ? data.deleted : 0;
      setRecords([]);
      setRecordsTotal(0);
      setSelectedRecordId("");
      setCurrentRecordId("");
      setDeletedNoticeId("");
      setRecordOffset(0);
      setDeleteAllNotice(`已删除 ${deleted} 条问答记录，原始笔记未受影响。`);
      setRecordsVersion((value) => value + 1);
    } catch (cause) {
      setDeleteAllError(errorText(cause));
    } finally {
      setDeletingAll(false);
    }
  }

  const emptyBank = !notesLoading && !notesError && notes.length === 0;

  return (
    <section
      data-testid="ask-panel"
      className="rounded-card border border-line bg-surface p-4 shadow-card sm:p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="font-serif text-xl leading-snug text-ink">问答</h2>
          <p className="mt-1 max-w-2xl text-xs leading-6 text-ink-muted">
            在当前知识库中查找相关原文并回答，不调用模型。
          </p>
        </div>
        <span className="inline-flex shrink-0 items-center gap-1.5 rounded-control border border-line bg-paper px-2.5 py-1 text-xs text-ink-muted">
          <span className="h-1.5 w-1.5 rounded-full bg-ok" aria-hidden="true" />
          本机检索 · 原文摘录
        </span>
      </div>

      {notesLoading ? (
        <div className="mt-4 flex items-center gap-2 rounded-control border border-line bg-paper px-4 py-5 text-xs text-ink-muted" aria-live="polite">
          <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden="true" />
          正在加载当前知识库的笔记…
        </div>
      ) : notesError ? (
        <div role="alert" className="mt-4 rounded-control border border-danger/25 bg-danger/5 px-3 py-2.5 text-xs leading-6 text-danger">
          当前知识库的笔记加载失败，暂时无法检索：{notesError}
        </div>
      ) : emptyBank ? (
        <div className="mt-4 rounded-control border border-dashed border-line px-4 py-6 text-center">
          <p className="text-sm text-ink">这个知识库还没有可检索的笔记。</p>
          <p className="mt-1 text-xs text-ink-muted">先添加几篇笔记，再让知识库基于你自己的内容做本机检索与原文摘录。</p>
          <button
            type="button"
            onClick={onGoNotes}
            className="mt-3 inline-flex h-9 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
          >
            去添加笔记
          </button>
        </div>
      ) : (
        <>
          <form
            className="mt-4"
            onSubmit={(event) => {
              event.preventDefault();
              void submit();
            }}
          >
            <div className="flex items-center justify-between gap-2">
              <label htmlFor="knowledge-ask-question" className="text-xs font-normal text-ink">
                问题
              </label>
              <span className="font-mono text-xs text-ink-muted">{question.length}/1000</span>
            </div>
            <textarea
              id="knowledge-ask-question"
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              maxLength={1000}
              rows={3}
              placeholder="例如：个人信息保护影响评估应在什么情况下开展？"
              className="mt-1.5 w-full resize-y rounded-control border border-line bg-paper px-3 py-2.5 text-sm leading-7 text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
            />
            {suggestions.length > 0 ? (
              <div className="mt-2 flex flex-wrap items-center gap-1.5">
                <span className="text-xs text-ink-muted">试试：</span>
                {suggestions.map((item) => (
                  <button
                    key={item}
                    type="button"
                    onClick={() => setQuestion(item)}
                    className="rounded-control border border-line bg-paper px-2 py-1 text-left text-xs text-ink-muted transition-colors duration-150 hover:border-ink hover:text-ink"
                  >
                    {item}
                  </button>
                ))}
              </div>
            ) : null}
            {error ? (
              <p role="alert" className="mt-2 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger">
                {error}
              </p>
            ) : null}
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <button
                type="submit"
                disabled={loading || !question.trim()}
                className="inline-flex h-10 items-center justify-center rounded-control bg-ink px-4 text-xs font-normal text-paper transition-colors duration-150 hover:bg-accent disabled:cursor-not-allowed disabled:opacity-40"
              >
                {loading ? "正在本机检索…" : "检索并回答"}
              </button>
              {result ? (
                <button
                  type="button"
                  onClick={() => {
                    setResult(null);
                    setError("");
                    setCurrentRecordId("");
                  }}
                  className="inline-flex h-10 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
                >
                  清空回答
                </button>
              ) : null}
            </div>
          </form>

          {loading ? (
            <div className="mt-4 rounded-control border border-line bg-paper px-4 py-5" aria-live="polite">
              <div className="flex items-center gap-2 text-xs text-ink-muted">
                <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden="true" />
                正在本机检索相关段落并摘录原文…
              </div>
            </div>
          ) : null}

          {result ? (
            <div
              className="mt-4 border-t border-line pt-4"
              aria-live="polite"
              data-testid="ask-result"
              data-engine={result.engine}
              data-status={result.status}
            >
              <div className="rounded-control border border-line bg-paper px-4 py-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-normal text-ink">
                    {result.status === "insufficient" ? "未找到足够依据" : "回答"}
                  </h3>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span
                      data-testid="ask-engine-label"
                      className="rounded-control border border-line bg-surface px-2 py-0.5 text-xs text-ink-muted"
                    >
                      {engineLabel(result)}
                    </span>
                    <span
                      data-testid="ask-engine"
                      className="rounded-control border border-line bg-surface px-2 py-0.5 font-mono text-[12px] text-ink-muted"
                    >
                      {result.engine}
                    </span>
                  </div>
                </div>
                <div className="mt-2.5">
                  {result.status === "answered" ? (
                    <AnswerBody
                      answer={result.answer}
                      citations={result.citations}
                      onCitationClick={jumpToCitation}
                    />
                  ) : (
                    <p className="whitespace-pre-wrap break-words text-sm leading-7 text-ink">
                      {result.answer || "知识库中检索到的内容不足以回答该问题。"}
                    </p>
                  )}
                </div>
                {result.degraded_reason ? (
                  <p data-testid="ask-degraded" className="mt-2.5 text-xs leading-6 text-ink-muted">
                    {result.degraded_reason}
                  </p>
                ) : null}
                <p className="mt-2.5 text-xs leading-6 text-ink-muted">
                  以上回答仅由本机检索到的原文摘录组成，不调用云端模型；请点击引用回到原文核对。
                </p>
                <p className="mt-1 font-mono text-[12px] leading-6 text-ink-muted">
                  engine={result.engine} · prompt_version={result.prompt_version || LOCAL_ASK_PROMPT_VERSION}
                  {result.model ? ` · model=${result.model}` : " · model=（未调用）"}
                </p>
              </div>

              {result.citations.length > 0 ? (
                <div className="mt-3">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-xs font-normal text-ink">引用来源</h3>
                    <span className="font-mono text-xs text-ink-muted">
                      {result.citations.length} 条 · 命中 {result.retrieved_count} 段
                    </span>
                  </div>
                  <ol className="mt-2 space-y-2">
                    {result.citations.map((citation) => (
                      <li key={`${citation.note_id}-${citation.chunk_index}-${citation.index}`}>
                        <button
                          type="button"
                          data-testid="ask-citation"
                          data-note-id={citation.note_id}
                          onClick={() =>
                            onOpenNote(citation.note_id, citationHeading(citation.heading))
                          }
                          className="group block w-full rounded-control border border-line bg-surface px-3 py-2.5 text-left transition-colors duration-150 hover:border-ink"
                        >
                          <div className="flex items-start gap-2">
                            <span className="mt-0.5 inline-flex h-[18px] min-w-[18px] shrink-0 items-center justify-center rounded-[5px] bg-accent-weak px-1 font-mono text-xs font-normal text-accent">
                              {citation.index}
                            </span>
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                                <span className="text-sm font-normal text-ink group-hover:text-accent">
                                  {citation.note_title}
                                </span>
                                {citation.folder ? (
                                  <span className="text-xs text-ink-muted">{citation.folder}</span>
                                ) : null}
                                {citation.heading ? (
                                  <span className="text-xs text-ink-muted">· {citation.heading}</span>
                                ) : null}
                              </div>
                              <p className="mt-1 line-clamp-3 whitespace-pre-wrap break-words text-xs leading-6 text-ink-muted">
                                {citation.quote}
                              </p>
                            </div>
                          </div>
                        </button>
                      </li>
                    ))}
                  </ol>
                </div>
              ) : null}
            </div>
          ) : null}
        </>
      )}

      <div className="mt-5 border-t border-line pt-4" data-testid="ask-history-area">
        <KnowledgeQaHistoryPanel
          items={records}
          total={recordsTotal}
          loading={recordsLoading}
          error={recordsError}
          selectedId={selectedRecordId}
          currentId={result ? currentRecordId : ""}
          scope={recordScope}
          onScopeChange={changeRecordScope}
          pageSize={QA_RECORD_PAGE_SIZE}
          offset={recordOffset}
          onPageChange={changeRecordPage}
          deletingAll={deletingAll}
          deleteAllError={deleteAllError}
          deleteAllNotice={deleteAllNotice}
          onDeleteAll={removeAllQaRecords}
          onSelect={selectQaRecord}
          onRetry={() => setRecordsVersion((value) => value + 1)}
          onDelete={removeQaRecord}
        />

        {selectedRecordId ? (
          <KnowledgeQaSnapshotPanel
            key={`${base.id}:${selectedRecordId}`}
            recordId={selectedRecordId}
            baseId={recordScope === "base" ? base.id : ""}
            onDelete={removeQaRecord}
          />
        ) : deletedNoticeId ? (
          <section
            role="status"
            aria-label="问答引用快照"
            data-testid="qa-snapshot-deleted"
            className="mt-4 min-w-0 rounded-control border border-line bg-paper px-3 py-3 sm:px-4"
          >
            <h3 className="text-sm font-normal text-ink">问答引用快照</h3>
            <p className="mt-1 wrap-anywhere text-xs leading-6 text-ink-muted">
              这条问答记录已删除，不再显示其回答与引用快照。删除记录不会删除原始笔记。
            </p>
          </section>
        ) : records.length > 0 ? (
          <section
            aria-label="问答引用快照"
            data-testid="qa-snapshot-placeholder"
            className="mt-4 min-w-0 rounded-control border border-dashed border-line bg-paper/60 px-3 py-3 sm:px-4"
          >
            <h3 className="text-sm font-normal text-ink">问答引用快照</h3>
            <p className="mt-1 wrap-anywhere text-xs leading-6 text-ink-muted">
              从「问答记录」中选择一条记录，查看保存的问题、回答、引用快照与当前笔记的对比。
            </p>
          </section>
        ) : null}
      </div>
    </section>
  );
}

/* -------------------------------------------------------------------------- */
/*                      旧本地文件夹一次性导入弹窗                              */
/* -------------------------------------------------------------------------- */

function LegacyImportModal({
  userId,
  onClose,
  onBaseCreated,
  onRefresh,
  onToast,
}: {
  userId: string;
  onClose: () => void;
  onBaseCreated: (base: LocalBaseRead) => void;
  onRefresh: () => void;
  onToast: (message: string) => void;
}) {
  const [oldBases, setOldBases] = useState<KnowledgeBase[]>([]);
  const [listLoading, setListLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [listVersion, setListVersion] = useState(0);
  const [selectedId, setSelectedId] = useState("");
  const [targetName, setTargetName] = useState("");
  const [targetDirty, setTargetDirty] = useState(false);
  const [pickBusy, setPickBusy] = useState(false);
  const [busy, setBusy] = useState(false);
  const [progressText, setProgressText] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [result, setResult] = useState<LegacyResult | null>(null);
  const [progress, setProgress] = useState<LegacyProgress | null>(null);
  const pickerSupported = isFileSystemAccessSupported();

  // 列出旧 IndexedDB 登记（名称 / 笔记数 / 权限状态）。仅展示当前账号的记录。
  useEffect(() => {
    if (!userId) return;
    let cancelled = false;
    setListLoading(true);
    setListError("");
    void listLocalBases(userId)
      .then((list) => {
        if (cancelled) return;
        setOldBases(list);
        setSelectedId((previous) => {
          if (previous && list.some((item) => item.id === previous)) return previous;
          return list[0]?.id ?? "";
        });
        setListLoading(false);
      })
      .catch((cause) => {
        if (cancelled) return;
        setListError(errorText(cause));
        setListLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [userId, listVersion]);

  // 选中旧登记后，自动填入默认的新知识库名称「旧本地-<原名>」；用户手动改过则不再覆盖。
  useEffect(() => {
    if (targetDirty || progress) return;
    const old = oldBases.find((item) => item.id === selectedId);
    setTargetName(old ? defaultLegacyName(old.name) : "");
  }, [selectedId, oldBases, targetDirty, progress]);

  function chooseOld(id: string) {
    if (busy || pickBusy) return;
    setSelectedId(id);
    setTargetDirty(false);
    setError("");
    setNotice("");
    setResult(null);
    setProgress((previous) => (previous && previous.oldId === id ? previous : null));
  }

  async function chooseOther() {
    if (busy || pickBusy) return;
    if (!userId) {
      setListError("登录状态尚未就绪，请稍后重试。");
      return;
    }
    setPickBusy(true);
    setListError("");
    setNotice("");
    setError("");
    try {
      // createLocalBase 内部会在用户手势中调用 showDirectoryPicker 并登记到旧 IndexedDB（仅一次性）。
      let created = await createLocalBase(userId, "旧本地文件夹", "");
      const folderName = (created.folder_name || "").trim();
      if (folderName) {
        try {
          created = await updateLocalBase(userId, created.id, {
            name: folderName.slice(0, MAX_BASE_NAME_CHARS),
          });
        } catch {
          // 旧登记改名失败不影响导入，保留默认名
        }
      }
      setOldBases((previous) => [created, ...previous.filter((item) => item.id !== created.id)]);
      setSelectedId(created.id);
      setTargetDirty(false);
      setProgress(null);
      setResult(null);
      setNotice(
        `已登记所选旧文件夹「${created.folder_name || created.name}」。确认导入名称后点击「开始导入」；成功后只会移除旧登记，不会删除本地文件。`,
      );
    } catch (cause) {
      if (isCancel(cause)) return;
      setListError(errorText(cause));
    } finally {
      setPickBusy(false);
    }
  }

  async function startImport() {
    if (busy || pickBusy) return;
    if (!userId) {
      setError("登录状态尚未就绪，请稍后重试。");
      return;
    }
    const oldBase = oldBases.find((item) => item.id === selectedId);
    if (!oldBase) {
      setError("请先选择一个旧的本地文件夹登记。");
      return;
    }
    const resumed = progress && progress.oldId === oldBase.id ? progress : null;
    const proposedName = targetName.replace(/\s+/g, " ").trim();
    if (!resumed) {
      if (!proposedName) {
        setError("请填写新知识库的名称。");
        return;
      }
      if (proposedName.length > MAX_BASE_NAME_CHARS) {
        setError(`知识库名称不能超过 ${MAX_BASE_NAME_CHARS} 字。`);
        return;
      }
    }

    setBusy(true);
    setError("");
    setNotice("");
    setResult(null);
    setProgressText("");
    try {
      let items: KnowledgeImportItem[];
      let baseId: string;
      let baseName: string;
      let nextIndex = 0;
      let createdCount = 0;
      let skippedCount = 0;
      let skipped: { title: string; reason: string }[] = [];

      if (resumed) {
        items = resumed.items;
        baseId = resumed.baseId;
        baseName = resumed.baseName;
        nextIndex = resumed.nextIndex;
        createdCount = resumed.createdCount;
        skippedCount = resumed.skippedCount;
        skipped = [...resumed.skipped];
      } else {
        setProgressText("正在申请旧文件夹的读取权限…");
        await ensureLocalPermission(userId, oldBase.id, "readwrite");
        setProgressText("正在读取旧文件夹中的笔记…");
        const listed = await listLocalNotes(userId, oldBase.id);
        const collected: KnowledgeImportItem[] = [];
        for (let index = 0; index < listed.items.length; index += 1) {
          setProgressText(`正在读取旧笔记 ${index + 1}/${listed.items.length}…`);
          const summary = listed.items[index];
          const detail = await getLocalNote(userId, oldBase.id, summary.id);
          collected.push({
            title: detail.title,
            folder: detail.folder,
            content: detail.content,
            tags: detail.tags,
            aliases: detail.aliases,
            extra_frontmatter: detail.extra_frontmatter ?? "",
          });
        }
        items = collected;
        baseName = proposedName;
        setProgressText("正在新建本地知识库（默认不同步）…");
        const description = `从旧本地文件夹「${oldBase.name}」一次性导入；默认仅保存在本机、不同步云端`.slice(0, 200);
        const created = await createWorkspaceBase({
          name: baseName,
          description,
          sync_enabled: false,
        });
        baseId = created.id;
        setTargetName(baseName);
        setProgress({
          oldId: oldBase.id,
          baseId,
          baseName,
          items,
          nextIndex: 0,
          createdCount: 0,
          skippedCount: 0,
          skipped: [],
          total: items.length,
        });
        // 新建后立即让主界面刷新并选中它（弹窗仍保持打开，展示导入进度 / 结果）。
        onBaseCreated(created);
      }

      for (let offset = nextIndex; offset < items.length; offset += LEGACY_BATCH_SIZE) {
        const batch = items.slice(offset, offset + LEGACY_BATCH_SIZE);
        setProgressText(
          `正在导入第 ${offset + 1}–${Math.min(offset + batch.length, items.length)} 篇 / 共 ${items.length} 篇…`,
        );
        try {
          const response = await importWorkspaceNotes(baseId, batch, false);
          createdCount += response.created_count;
          skippedCount += response.skipped_count;
          skipped = [...skipped, ...response.skipped];
        } catch (batchError) {
          setProgress({
            oldId: oldBase.id,
            baseId,
            baseName,
            items,
            nextIndex: offset,
            createdCount,
            skippedCount,
            skipped,
            total: items.length,
          });
          setProgressText("");
          setError(
            `导入中断（已导入 ${createdCount} 篇）：${errorText(batchError)}\n旧本地登记「${oldBase.name}」已保留。可再次点击「继续导入」：会沿用已创建的知识库「${baseName}」，已完成批次不会重复导入。`,
          );
          return;
        }
        setProgress({
          oldId: oldBase.id,
          baseId,
          baseName,
          items,
          nextIndex: offset + batch.length,
          createdCount,
          skippedCount,
          skipped,
          total: items.length,
        });
      }

      setProgressText("正在移除旧登记（不会删除本地文件）…");
      let warning = "";
      try {
        await deleteLocalBase(userId, oldBase.id);
      } catch (removeError) {
        warning = `笔记已导入，但移除旧登记失败：${errorText(removeError)}。旧登记仍保留，可稍后重试。`;
      }
      if (!warning) {
        setOldBases((previous) => previous.filter((item) => item.id !== oldBase.id));
      }
      setResult({
        baseName,
        oldName: oldBase.name,
        createdCount,
        skippedCount,
        total: items.length,
        skipped,
        removed: !warning,
        warning,
      });
      setProgress(null);
      setProgressText("");
      setSelectedId("");
      setTargetDirty(false);
      setTargetName("");
      onRefresh();
      if (warning) onToast(`已导入 ${createdCount} 篇到「${baseName}」，但旧登记未移除，请查看提示`);
      else onToast(`已导入 ${createdCount} 篇到「${baseName}」，旧登记已移除，本地文件保留`);
    } catch (cause) {
      setProgressText("");
      setError(errorText(cause));
    } finally {
      setBusy(false);
    }
  }

  const selectedOld = oldBases.find((item) => item.id === selectedId) ?? null;
  const closeGuarded = () => {
    if (!busy) onClose();
  };

  return (
    <ModalShell
      title="导入旧本地文件夹"
      subtitle="把旧的浏览器本地文件夹登记一次性导入为本机知识库；只移除旧登记，不删除任何本地文件。"
      onClose={closeGuarded}
      wide
    >
      {result ? (
        <div data-testid="legacy-import-result" role="status" className="rounded-control border border-line bg-paper px-4 py-4">
          <h3 className="font-serif text-lg text-ink">导入完成</h3>
          <p className="mt-2 text-sm leading-7 text-ink">
            已导入 <span className="font-mono font-normal text-ok">{result.createdCount}</span> 篇，跳过{" "}
            <span className="font-mono font-normal text-warn">{result.skippedCount}</span> 篇（旧文件夹共{" "}
            <span className="font-mono">{result.total}</span> 篇）。
          </p>
          <p className="mt-1 text-xs leading-6 text-ink-muted">
            新知识库「<span className="font-normal text-ink">{result.baseName}</span>」已创建并选中，默认仅保存在本机、不同步云端；可在主界面按需开启「同步云端」。
          </p>
          {result.removed ? (
            <p className="mt-1 text-xs leading-6 text-ink-muted">
              旧登记「{result.oldName}」已移除；原文件夹中的本地 Markdown 文件仍保留在原处，未删除。
            </p>
          ) : (
            <p role="alert" className="mt-2 rounded-control border border-warn/30 bg-warn/5 px-3 py-2 text-xs leading-6 text-warn">
              {result.warning}
            </p>
          )}
          {result.skipped.length > 0 ? (
            <ul className="mt-2 space-y-0.5 text-[12px] leading-6 text-ink-muted">
              {result.skipped.slice(0, 6).map((item, index) => (
                <li key={`${item.title}-${index}`} className="truncate">
                  {item.title}：{item.reason}
                </li>
              ))}
              {result.skipped.length > 6 ? <li>…另有 {result.skipped.length - 6} 篇未展示</li> : null}
            </ul>
          ) : null}
          <div className="mt-4 flex justify-end">
            <button
              type="button"
              onClick={onClose}
              className="inline-flex h-9 items-center rounded-control bg-ink px-4 text-xs font-normal text-paper transition-colors duration-150 hover:bg-accent"
            >
              完成
            </button>
          </div>
        </div>
      ) : (
        <>
          <div className="rounded-control border border-line bg-paper px-3 py-2.5 text-xs leading-6 text-ink-muted">
            旧的本地文件夹模式不再作为主模式。这里会把旧登记中的 Markdown 笔记读取出来，写入本机知识库目录下的一个新知识库（默认名为「旧本地-&lt;原名&gt;」，可编辑），
            <span className="text-ink">默认仅本地、不同步云端</span>。导入成功后只移除旧登记，<span className="text-ink">原文件夹中的文件保留</span>；导入失败会保留旧登记并提示。
          </div>

          {!userId ? (
            <div className="mt-4 flex items-center gap-2 rounded-control border border-line bg-paper px-3 py-4 text-xs text-ink-muted">
              <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden="true" />
              正在确认登录账号…
            </div>
          ) : (
            <>
              <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-normal text-ink">旧本地文件夹登记</h3>
                <button
                  type="button"
                  onClick={() => void chooseOther()}
                  disabled={busy || pickBusy || !pickerSupported}
                  className="inline-flex h-9 items-center rounded-control border border-line bg-surface px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
                >
                  {pickBusy ? "正在登记所选文件夹…" : "选择其他旧文件夹…"}
                </button>
              </div>
              {!pickerSupported ? (
                <p className="mt-1 text-[12px] leading-6 text-ink-muted">
                  当前浏览器不支持选择本地文件夹（请使用最新版 Chrome / Edge）；已有旧登记仍可导入。
                </p>
              ) : null}

              <div className="mt-2">
                {listLoading ? (
                  <div className="flex items-center gap-2 rounded-control border border-line bg-paper px-3 py-4 text-xs text-ink-muted">
                    <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden="true" />
                    正在读取旧的本地文件夹登记…
                  </div>
                ) : listError ? (
                  <div role="alert" className="rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger">
                    <p>读取旧登记失败：{listError}</p>
                    <button
                      type="button"
                      onClick={() => setListVersion((value) => value + 1)}
                      className="mt-1.5 h-8 rounded-control border border-danger/30 px-2.5 text-xs text-danger transition-colors hover:bg-danger hover:text-paper"
                    >
                      重新读取
                    </button>
                  </div>
                ) : oldBases.length === 0 ? (
                  <div className="rounded-control border border-dashed border-line px-4 py-5 text-center">
                    <p className="text-sm text-ink">没有找到旧的本地文件夹登记。</p>
                    <p className="mt-1 text-xs leading-6 text-ink-muted">
                      可以直接点「新建知识库」在本机目录下创建；如果还有旧文件夹想导入，点击上方「选择其他旧文件夹…」登记后即可一次性导入（不删除原文件）。
                    </p>
                  </div>
                ) : (
                  <div role="radiogroup" aria-label="旧本地文件夹登记" className="space-y-2">
                    {oldBases.map((old) => {
                      const selected = old.id === selectedId;
                      return (
                        <button
                          key={old.id}
                          type="button"
                          role="radio"
                          aria-checked={selected}
                          disabled={busy || pickBusy}
                          data-testid="legacy-old-base"
                          data-old-base-id={old.id}
                          onClick={() => chooseOld(old.id)}
                          className={`block w-full rounded-control border px-3 py-2.5 text-left transition-colors duration-150 disabled:opacity-60 ${
                            selected
                              ? "border-accent bg-accent-weak/50"
                              : "border-line bg-paper/40 hover:border-ink"
                          }`}
                        >
                          <div className="flex flex-wrap items-center gap-2">
                            <span
                              className={`flex h-4 w-4 shrink-0 items-center justify-center rounded-full border ${
                                selected ? "border-accent" : "border-line"
                              }`}
                              aria-hidden="true"
                            >
                              {selected ? <span className="h-2 w-2 rounded-full bg-accent" /> : null}
                            </span>
                            <span className="min-w-0 flex-1 truncate text-sm font-normal text-ink">{old.name}</span>
                            <span className="font-mono text-xs text-ink-muted">{old.note_count} 篇</span>
                          </div>
                          <div className="mt-1 flex flex-wrap items-center gap-2 pl-6 text-[12px] text-ink-muted">
                            <span className="min-w-0 truncate">
                              {old.folder_name ? `文件夹：${old.folder_name}` : "旧浏览器本地登记"}
                            </span>
                            <span
                              className={`rounded-control border px-1.5 py-0.5 ${
                                old.permission === "granted"
                                  ? "border-ok/20 bg-ok/5 text-ok"
                                  : "border-warn/25 bg-warn/5 text-warn"
                              }`}
                            >
                              {legacyPermissionLabel(old.permission)}
                            </span>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              {selectedOld ? (
                <div className="mt-4 rounded-control border border-line bg-paper/50 px-3 py-3">
                  <label htmlFor="knowledge-legacy-target-name" className="text-xs font-normal text-ink">
                    新知识库名称 <span className="font-normal text-ink-muted">（1–60 字，可编辑；默认「旧本地-&lt;原名&gt;」）</span>
                  </label>
                  <input
                    id="knowledge-legacy-target-name"
                    value={targetName}
                    onChange={(event) => {
                      setTargetName(event.target.value);
                      setTargetDirty(true);
                    }}
                    disabled={busy || Boolean(progress)}
                    maxLength={60}
                    autoComplete="off"
                    placeholder="例如：旧本地-合规研究库"
                    className="mt-1.5 h-10 w-full rounded-control border border-line bg-surface px-3 text-sm text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink disabled:opacity-60"
                  />
                  <p className="mt-1.5 text-[12px] leading-6 text-ink-muted">
                    {progress
                      ? `知识库「${progress.baseName}」已创建；继续导入剩余 ${Math.max(0, progress.total - progress.nextIndex)} 篇…`
                      : `将读取「${selectedOld.name}」中的 ${selectedOld.note_count} 篇笔记，按每批最多 ${LEGACY_BATCH_SIZE} 篇写入新知识库；同名笔记跳过、不覆盖。导入后默认仅保存在本机、不同步云端。`}
                  </p>
                </div>
              ) : null}

              {notice ? (
                <p className="mt-3 rounded-control border border-accent/20 bg-accent-weak px-3 py-2 text-xs leading-6 text-accent">
                  {notice}
                </p>
              ) : null}
              {error ? (
                <p
                  role="alert"
                  data-testid="legacy-import-error"
                  className="mt-3 whitespace-pre-wrap rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger"
                >
                  {error}
                </p>
              ) : null}
              {progressText ? (
                <p className="mt-3 flex items-center gap-2 text-xs text-ink-muted" aria-live="polite">
                  <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden="true" />
                  {progressText}
                </p>
              ) : null}

              <div className="mt-5 flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={closeGuarded}
                  disabled={busy}
                  className="inline-flex h-10 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
                >
                  取消
                </button>
                <button
                  type="button"
                  data-testid="legacy-import-start"
                  onClick={() => void startImport()}
                  disabled={busy || pickBusy || !selectedOld || !userId}
                  className="inline-flex h-10 items-center rounded-control bg-ink px-4 text-xs font-normal text-paper transition-colors duration-150 hover:bg-accent disabled:cursor-not-allowed disabled:opacity-40"
                >
                  {busy ? "正在导入…" : progress ? "继续导入" : "开始导入"}
                </button>
              </div>
            </>
          )}
        </>
      )}
    </ModalShell>
  );
}

/* -------------------------------------------------------------------------- */
/*                              本地优先工作区                                 */
/* -------------------------------------------------------------------------- */

export default function KnowledgeHub({
  scope = "all",
  onBack,
}: {
  /** all：全部知识库（含法条查询分库）；custom：仅自定义知识库（排除「法条查询 · …」分库） */
  scope?: "all" | "custom";
  onBack?: () => void;
} = {}) {
  const [userId, setUserId] = useState("");
  const [workspace, setWorkspace] = useState<LocalWorkspaceRead | null>(null);
  const [bases, setBases] = useState<LocalBaseRead[]>([]);
  const [basesLoading, setBasesLoading] = useState(true);
  const [basesError, setBasesError] = useState("");
  const [basesVersion, setBasesVersion] = useState(0);
  const [selectedBaseId, setSelectedBaseId] = useState("");
  const [syncBusy, setSyncBusy] = useState(false);
  const [syncToggling, setSyncToggling] = useState(false);
  const [pullBusy, setPullBusy] = useState(false);
  const [syncNotice, setSyncNotice] = useState("");

  const [notes, setNotes] = useState<KnowledgeNoteSummary[]>([]);
  const [notesLoading, setNotesLoading] = useState(false);
  const [notesError, setNotesError] = useState("");
  const [notesVersion, setNotesVersion] = useState(0);
  const [selectedNoteId, setSelectedNoteId] = useState("");
  const [noteDetail, setNoteDetail] = useState<KnowledgeNoteDetail | null>(null);
  const [noteLoading, setNoteLoading] = useState(false);
  const [noteError, setNoteError] = useState("");
  const [detailVersion, setDetailVersion] = useState(0);
  const [highlightHeading, setHighlightHeading] = useState("");

  const [view, setView] = useState<WorkspaceView>("notes");
  const [query, setQuery] = useState("");
  const [searchResult, setSearchResult] = useState<KnowledgeSearchResult | null>(null);
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [activeTag, setActiveTag] = useState("");
  const [collapsedFolders, setCollapsedFolders] = useState<Record<string, boolean>>({});

  const [editor, setEditor] = useState<EditorState | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [editorError, setEditorError] = useState("");

  const [toast, setToast] = useState<ToastState | null>(null);
  const toastSeqRef = useRef(0);
  const [kbModal, setKbModal] = useState<BaseModalState | null>(null);
  const [confirmState, setConfirmState] = useState<ConfirmState | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [importOverwrite, setImportOverwrite] = useState(false);
  const [importBusy, setImportBusy] = useState(false);
  const [importError, setImportError] = useState("");
  const [importResult, setImportResult] = useState<KnowledgeImportResult | null>(null);
  const [legacyOpen, setLegacyOpen] = useState(false);

  const pendingActionRef = useRef<(() => void) | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const folderInputRef = useRef<HTMLInputElement | null>(null);
  const editorTextareaRef = useRef<HTMLTextAreaElement | null>(null);
  const saveEditorRef = useRef<() => void>(() => undefined);

  const selectedBase = useMemo(
    () => bases.find((item) => item.id === selectedBaseId) ?? null,
    [bases, selectedBaseId],
  );
  const accountDir = workspace?.account_dir ?? "";
  const syncedCount = useMemo(() => bases.filter((item) => item.sync_enabled).length, [bases]);
  const totalNotes = useMemo(
    () => bases.reduce((sum, item) => sum + (Number.isFinite(item.note_count) ? item.note_count : 0), 0),
    [bases],
  );

  /* ------------------------------ 基础数据加载 ------------------------------ */

  useEffect(() => {
    const cached = getUser();
    if (cached) {
      setUserId(cached.id);
      return;
    }
    void fetchMe()
      .then((user) => setUserId(user.id))
      .catch(() => undefined);
  }, []);

  // 知识库列表：首次请求时后端会确保账号目录 / 默认知识库 / 旧云端库迁移 / 未登记目录登记。
  useEffect(() => {
    let cancelled = false;
    setBasesLoading(true);
    setBasesError("");
    void listWorkspaceBases()
      .then((data) => {
        if (cancelled) return;
        // 「自定义知识库」模块不混入「法条查询 · …」系列分库；「全部知识库」模块保留全部。
        const scopedItems =
          scope === "custom"
            ? data.items.filter(
          (item) => !isLawLibraryBaseName(item.name) && !isCaseLibraryBaseName(item.name),
        )
            : data.items;
        setWorkspace(data);
        setBases(scopedItems);
        setBasesLoading(false);
        const uid = getUser()?.id ?? "";
        setSelectedBaseId((previous) => {
          if (previous && scopedItems.some((item) => item.id === previous)) return previous;
          const stored = uid ? readStored(selectionKey(uid)) : "";
          if (stored && scopedItems.some((item) => item.id === stored)) return stored;
          return scopedItems[0]?.id ?? "";
        });
      })
      .catch((error) => {
        if (cancelled) return;
        setBasesError(errorText(error));
        setBasesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [basesVersion, scope]);

  // 切换知识库：清空笔记选择、编辑、搜索、标签与同步提示（编辑中的未保存修改由 guardNavigation 提前确认）。
  useEffect(() => {
    setSelectedNoteId("");
    setNoteDetail(null);
    setNoteError("");
    setNoteLoading(false);
    setEditor(null);
    setDirty(false);
    setEditorError("");
    setQuery("");
    setSearchResult(null);
    setSearchError("");
    setActiveTag("");
    setHighlightHeading("");
    setCollapsedFolders({});
    setSyncNotice("");
    setView("notes");
  }, [selectedBaseId]);

  useEffect(() => {
    const uid = userId || getUser()?.id || "";
    if (uid && selectedBaseId) writeStored(selectionKey(uid), selectedBaseId);
  }, [userId, selectedBaseId]);

  // 选中知识库后加载笔记列表；保留当前选择，否则恢复上次选择或第一篇。
  useEffect(() => {
    if (!selectedBaseId) {
      setNotes([]);
      setNotesLoading(false);
      setNotesError("");
      return;
    }
    let cancelled = false;
    setNotesLoading(true);
    setNotesError("");
    void listWorkspaceNotes(selectedBaseId)
      .then((result) => {
        if (cancelled) return;
        setNotes(result.items);
        const uid = getUser()?.id ?? "";
        setSelectedNoteId((previous) => {
          if (previous && result.items.some((item) => item.id === previous)) return previous;
          const stored = uid ? readStored(noteSelectionKey(uid, selectedBaseId)) : "";
          if (stored && result.items.some((item) => item.id === stored)) return stored;
          return result.items[0]?.id ?? "";
        });
        setNotesLoading(false);
      })
      .catch((error) => {
        if (cancelled) return;
        setNotesError(errorText(error));
        setNotes([]);
        setSelectedNoteId("");
        setNotesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedBaseId, notesVersion]);

  useEffect(() => {
    const uid = userId || getUser()?.id || "";
    if (uid && selectedBaseId && selectedNoteId) {
      writeStored(noteSelectionKey(uid, selectedBaseId), selectedNoteId);
    }
  }, [userId, selectedBaseId, selectedNoteId]);

  // 选中笔记后加载详情；编辑期间不覆盖编辑器状态，保存 / 取消后再取最新。
  useEffect(() => {
    // 本地笔记 id 形如 local:<base_id>:<b64url>：切换知识库的同一帧里 selectedNoteId 仍是旧库的 id，
    // 不能拿它去新知识库请求详情（否则会留下一次 404）；等重置 / 列表加载后选中的新 id 再取。
    const belongsToBase =
      !selectedNoteId.startsWith("local:") || selectedNoteId.startsWith(`local:${selectedBaseId}:`);
    if (!selectedBaseId || !selectedNoteId || editor || !belongsToBase) {
      if (!selectedNoteId && !editor) {
        setNoteDetail(null);
        setNoteLoading(false);
      }
      return;
    }
    let cancelled = false;
    setNoteLoading(true);
    setNoteError("");
    void getWorkspaceNote(selectedBaseId, selectedNoteId)
      .then((detail) => {
        if (cancelled) return;
        setNoteDetail(detail);
        setNoteLoading(false);
      })
      .catch((error) => {
        if (cancelled) return;
        setNoteError(errorText(error));
        setNoteDetail(null);
        setNoteLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedBaseId, selectedNoteId, detailVersion, editor]);

  // 搜索：输入停顿 260ms 后请求后端；本地知识库由服务端读取本机文件检索。
  useEffect(() => {
    const keyword = query.trim();
    if (!keyword || !selectedBaseId) {
      setSearchResult(null);
      setSearchError("");
      setSearchLoading(false);
      return;
    }
    let cancelled = false;
    setSearchLoading(true);
    setSearchError("");
    const timer = window.setTimeout(() => {
      void searchWorkspaceNotes(selectedBaseId, keyword, 12)
        .then((result) => {
          if (cancelled) return;
          setSearchResult(result);
          setSearchLoading(false);
        })
        .catch((error) => {
          if (cancelled) return;
          setSearchError(errorText(error));
          setSearchResult(null);
          setSearchLoading(false);
        });
    }, 260);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [query, selectedBaseId, notesVersion]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 3600);
    return () => window.clearTimeout(timer);
  }, [toast]);

  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [dirty]);

  useEffect(() => {
    if (importOpen) folderInputRef.current?.setAttribute("webkitdirectory", "");
  }, [importOpen]);

  // Ctrl / Cmd + S：编辑区任意位置（含标题 / 标签输入框）都可保存。
  useEffect(() => {
    if (!editor) return;
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        saveEditorRef.current();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [editor]);

  // [[note#heading]] / 问答引用跳转后定位标题。
  useEffect(() => {
    if (!highlightHeading || !noteDetail || view !== "notes" || editor) return;
    const wanted = highlightHeading.trim().toLowerCase();
    if (!wanted) {
      setHighlightHeading("");
      return;
    }
    const outline = extractHeadings(noteDetail.content);
    const match =
      outline.find((item) => item.text.trim().toLowerCase() === wanted) ??
      outline.find((item) => item.text.trim().toLowerCase().includes(wanted));
    if (match) {
      const timer = window.setTimeout(() => {
        document
          .getElementById(`heading-${match.index}`)
          ?.scrollIntoView({ behavior: "smooth", block: "start" });
        setHighlightHeading("");
      }, 80);
      return () => window.clearTimeout(timer);
    }
    setHighlightHeading("");
  }, [highlightHeading, noteDetail, view, editor]);

  /* --------------------------------- 派生数据 -------------------------------- */

  const allTags = useMemo(() => {
    const counts = new Map<string, { label: string; count: number }>();
    for (const note of notes) {
      for (const tag of note.tags) {
        const key = tag.toLowerCase();
        const current = counts.get(key);
        if (current) current.count += 1;
        else counts.set(key, { label: tag, count: 1 });
      }
    }
    return Array.from(counts.values()).sort(
      (a, b) => b.count - a.count || a.label.localeCompare(b.label, "zh-CN"),
    );
  }, [notes]);

  const filteredNotes = useMemo(() => {
    if (!activeTag) return notes;
    const wanted = activeTag.toLowerCase();
    return notes.filter((note) => note.tags.some((tag) => tag.toLowerCase() === wanted));
  }, [notes, activeTag]);

  const folderTree = useMemo(() => buildFolderTree(filteredNotes), [filteredNotes]);
  const folderOptions = useMemo(() => collectFolderPaths(notes), [notes]);
  const outline = useMemo(
    () => (noteDetail ? extractHeadings(noteDetail.content) : []),
    [noteDetail],
  );
  const graphData = useMemo(() => buildKnowledgeGraph(notes, 820, 520), [notes]);

  const visibleSearchItems = useMemo(() => {
    if (!searchResult) return [];
    if (!activeTag) return searchResult.items;
    const wanted = activeTag.toLowerCase();
    return searchResult.items.filter((item) =>
      item.tags.some((tag) => tag.toLowerCase() === wanted),
    );
  }, [searchResult, activeTag]);

  const effectiveSyncError = selectedBase
    ? selectedBase.sync_enabled
      ? (() => {
          const detail = selectedBase.sync_error || syncNotice;
          if (!detail) return "";
          return /^(同步失败|从云端恢复失败|同步知识库)/.test(detail)
            ? `${detail}。本地文件不受影响，可稍后重试。`
            : `同步失败：${detail}。本地文件不受影响，可稍后重试。`;
        })()
      : syncNotice
    : "";

  const localPathLabel =
    selectedBase && noteDetail
      ? `${selectedBase.dir_name}/${noteDetail.folder ? `${noteDetail.folder}/` : ""}${sanitizeFilename(noteDetail.title)}.md`
      : "";

  /* --------------------------------- 小工具 --------------------------------- */

  function showToast(message: string) {
    toastSeqRef.current += 1;
    setToast({ id: toastSeqRef.current, text: message });
  }

  function bumpBases() {
    setBasesVersion((value) => value + 1);
  }

  function bumpNotes() {
    setNotesVersion((value) => value + 1);
  }

  function bumpDetail() {
    setDetailVersion((value) => value + 1);
  }

  function applyBase(updated: LocalBaseRead) {
    setBases((previous) =>
      previous.some((item) => item.id === updated.id)
        ? previous.map((item) => (item.id === updated.id ? updated : item))
        : [...previous, updated],
    );
  }

  function guardNavigation(action: () => void) {
    if (editor && dirty) {
      pendingActionRef.current = action;
      setConfirmState({
        title: "放弃未保存的修改？",
        message: "当前笔记的修改尚未保存，离开后这些修改将丢失。",
        confirmLabel: "放弃修改",
        tone: "danger",
        action: () => {
          const next = pendingActionRef.current;
          pendingActionRef.current = null;
          setEditor(null);
          setDirty(false);
          setEditorError("");
          next?.();
        },
      });
      return;
    }
    action();
  }

  function selectBase(baseId: string) {
    if (baseId === selectedBaseId) return;
    guardNavigation(() => {
      setSelectedBaseId(baseId);
    });
  }

  function openNote(noteId: string, heading?: string) {
    guardNavigation(() => {
      setView("notes");
      setEditor(null);
      setDirty(false);
      setEditorError("");
      setSearchResult(null);
      setQuery("");
      setSearchError("");
      setNoteError("");
      setSelectedNoteId(noteId);
      setHighlightHeading(heading ?? "");
      if (noteId !== selectedNoteId) {
        setNoteDetail(null);
      } else {
        bumpDetail();
      }
    });
  }

  function changeView(next: WorkspaceView) {
    if (next === view) return;
    guardNavigation(() => {
      setEditor(null);
      setDirty(false);
      setEditorError("");
      setView(next);
      setSearchResult(null);
      setQuery("");
      setSearchError("");
    });
  }

  function openCreateEditor(title = "", folder = "") {
    guardNavigation(() => {
      setView("notes");
      setEditor({
        mode: "create",
        title,
        folder,
        tags: "",
        aliases: "",
        content: title ? `# ${title}\n\n` : "",
        extraFrontmatter: "",
      });
      setDirty(false);
      setEditorError("");
      setSelectedNoteId("");
      setNoteDetail(null);
      setNoteError("");
      setHighlightHeading("");
      setQuery("");
      setSearchResult(null);
      setSearchError("");
    });
  }

  function openEditEditor() {
    if (!noteDetail) return;
    setEditor({
      mode: "edit",
      noteId: noteDetail.id,
      title: noteDetail.title,
      folder: noteDetail.folder,
      tags: noteDetail.tags.join(", "),
      aliases: noteDetail.aliases.join(", "),
      content: noteDetail.content,
      version: noteDetail.version,
      extraFrontmatter: noteDetail.extra_frontmatter ?? "",
    });
    setDirty(false);
    setEditorError("");
    setHighlightHeading("");
  }

  function closeEditor() {
    setEditor(null);
    setDirty(false);
    setEditorError("");
    if (!selectedNoteId && notes[0]) setSelectedNoteId(notes[0].id);
  }

  function requestCloseEditor() {
    if (saving) return;
    if (!dirty) {
      closeEditor();
      return;
    }
    pendingActionRef.current = () => {
      closeEditor();
    };
    setConfirmState({
      title: "放弃未保存的修改？",
      message: "当前笔记的修改尚未保存，关闭后这些修改将丢失。",
      confirmLabel: "放弃修改",
      tone: "danger",
      action: () => {
        const next = pendingActionRef.current;
        pendingActionRef.current = null;
        next?.();
      },
    });
  }

  function updateEditor(patch: Partial<EditorState>) {
    setEditor((previous) => (previous ? { ...previous, ...patch } : previous));
    setDirty(true);
    setEditorError("");
  }

  function insertSyntax(before: string, after = "", placeholder = "") {
    const element = editorTextareaRef.current;
    if (!element || !editor) return;
    const start = element.selectionStart ?? editor.content.length;
    const end = element.selectionEnd ?? start;
    const selected = editor.content.slice(start, end);
    const inserted = selected ? `${before}${selected}${after}` : `${before}${placeholder}${after}`;
    const nextContent = editor.content.slice(0, start) + inserted + editor.content.slice(end);
    updateEditor({ content: nextContent });
    const selectionStart = start + before.length;
    const selectionEnd = selectionStart + (selected ? selected.length : placeholder.length);
    window.requestAnimationFrame(() => {
      element.focus();
      element.setSelectionRange(selectionStart, selectionEnd);
    });
  }

  async function saveEditor() {
    if (!editor || !selectedBase || saving) return;
    const titleResult = validateTitle(editor.title);
    if (!titleResult.ok || !titleResult.value) {
      setEditorError(titleResult.error ?? "请填写合法的笔记标题。");
      return;
    }
    const folderResult = validateFolder(editor.folder);
    if (!folderResult.ok) {
      setEditorError(folderResult.error ?? "文件夹路径不合法。");
      return;
    }
    const tags = splitListInput(editor.tags, true);
    const aliases = splitListInput(editor.aliases);
    if (tags.length > MAX_TAGS) {
      setEditorError(`标签最多 ${MAX_TAGS} 个。`);
      return;
    }
    if (tags.some((tag) => tag.length > MAX_TAG_CHARS)) {
      setEditorError(`单个标签不能超过 ${MAX_TAG_CHARS} 字。`);
      return;
    }
    if (aliases.length > MAX_ALIASES) {
      setEditorError(`别名最多 ${MAX_ALIASES} 个。`);
      return;
    }
    if (aliases.some((alias) => alias.length > MAX_ALIAS_CHARS)) {
      setEditorError(`单个别名不能超过 ${MAX_ALIAS_CHARS} 字。`);
      return;
    }
    const content = editor.content.replace(/\r\n?/g, "\n");
    if (content.length > MAX_NOTE_CHARS) {
      setEditorError(`笔记正文不能超过 ${MAX_NOTE_CHARS.toLocaleString("zh-CN")} 字，请拆分或精简。`);
      return;
    }
    const extraFrontmatter = (editor.extraFrontmatter ?? "").replace(/\r\n?/g, "\n");
    if (extraFrontmatter.length > 10000) {
      setEditorError("其他 frontmatter 属性不能超过 10,000 字。");
      return;
    }
    const input: KnowledgeNoteInput = {
      title: titleResult.value,
      folder: folderResult.value ?? "",
      content,
      tags,
      aliases,
      extra_frontmatter: extraFrontmatter,
    };
    const baseId = selectedBase.id;
    const mode = editor.mode;
    setSaving(true);
    setEditorError("");
    try {
      let saved: KnowledgeNoteDetail;
      if (mode === "create") {
        saved = await createWorkspaceNote(baseId, input);
      } else {
        const noteId = editor.noteId;
        if (!noteId) throw new Error("缺少要编辑的笔记编号。");
        // 重命名 / 移动后后端会返回新的 local:... id；用返回值重新选中。
        saved = await updateWorkspaceNote(baseId, noteId, input);
      }
      setEditor(null);
      setDirty(false);
      setEditorError("");
      setNoteDetail(saved);
      setSelectedNoteId(saved.id);
      setHighlightHeading("");
      bumpNotes();
      bumpDetail();
      bumpBases();
      showToast(mode === "create" ? "笔记已创建并保存到本机" : "笔记已保存到本机");
    } catch (error) {
      setEditorError(errorText(error));
    } finally {
      setSaving(false);
    }
  }

  function requestDeleteNote() {
    if (!noteDetail || !selectedBase) return;
    const base = selectedBase;
    const note = noteDetail;
    setConfirmState({
      title: "删除笔记",
      message: `确定删除「${note.title}」吗？对应的本地 Markdown 文件会从知识库目录中删除，无法恢复；若已开启同步，云端副本中的这篇笔记也会一并移除。`,
      confirmLabel: "删除笔记",
      tone: "danger",
      action: async () => {
        await deleteWorkspaceNote(base.id, note.id);
        setEditor(null);
        setDirty(false);
        setNoteDetail(null);
        setSelectedNoteId("");
        setHighlightHeading("");
        setNoteError("");
        bumpNotes();
        bumpBases();
        showToast("笔记已删除");
      },
    });
  }

  function downloadCurrentNote() {
    if (!noteDetail) return;
    const markdown = composeMarkdownFile({
      title: noteDetail.title,
      folder: noteDetail.folder,
      content: noteDetail.content,
      tags: noteDetail.tags,
      aliases: noteDetail.aliases,
      extraFrontmatter: noteDetail.extra_frontmatter ?? "",
    });
    const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${sanitizeFilename(noteDetail.title)}.md`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function handleWikiLink(target: string, heading?: string) {
    const existing = findNoteByLink(notes, target);
    if (existing) {
      openNote(existing.id, heading);
      return;
    }
    setConfirmState({
      title: "新建链接笔记",
      message: `当前知识库中还没有「${target}」。要现在创建这篇笔记吗？\n创建并保存后，原笔记里的 [[${target}]] 会自动连接到这篇新笔记，并出现在它的反向链接中。`,
      confirmLabel: "新建笔记",
      action: () => {
        openCreateEditor(target);
      },
    });
  }

  function isWikiLinkResolved(target: string): boolean {
    return Boolean(findNoteByLink(notes, target));
  }

  /* ------------------------------- 知识库操作 ------------------------------ */

  function openBaseModal(mode: "create" | "edit") {
    if (mode === "edit" && selectedBase) {
      setKbModal({
        mode: "edit",
        baseId: selectedBase.id,
        name: selectedBase.name,
        description: selectedBase.description,
        error: "",
        busy: false,
      });
    } else {
      setKbModal({ mode: "create", name: "", description: "", error: "", busy: false });
    }
  }

  function patchKbModal(patch: Partial<BaseModalState>) {
    setKbModal((previous) => (previous ? { ...previous, ...patch, error: patch.error ?? "" } : previous));
  }

  async function submitKbModal() {
    if (!kbModal || kbModal.busy) return;
    const name = kbModal.name.replace(/\s+/g, " ").trim();
    if (!name) {
      patchKbModal({ error: "请填写知识库名称。" });
      return;
    }
    if (name.length > MAX_BASE_NAME_CHARS) {
      patchKbModal({ error: `知识库名称不能超过 ${MAX_BASE_NAME_CHARS} 字。` });
      return;
    }
    const description = kbModal.description.trim();
    if (description.length > 200) {
      patchKbModal({ error: "说明不能超过 200 字。" });
      return;
    }
    patchKbModal({ busy: true, error: "" });
    try {
      if (kbModal.mode === "create") {
        const created = await createWorkspaceBase({ name, description });
        setKbModal(null);
        applyBase(created);
        setSelectedBaseId(created.id);
        bumpBases();
        showToast(`已新建知识库「${created.name}」，默认仅保存在本机`);
      } else if (kbModal.baseId) {
        const updated = await updateWorkspaceBase(kbModal.baseId, { name, description });
        setKbModal(null);
        applyBase(updated);
        bumpBases();
        showToast("知识库名称 / 说明已更新");
      }
    } catch (error) {
      patchKbModal({ busy: false, error: errorText(error) });
    }
  }

  function requestDeleteBase() {
    if (!selectedBase) return;
    const base = selectedBase;
    setConfirmState({
      title: "删除知识库",
      message: `确定删除知识库「${base.name}」吗？\n本地目录会移入本机知识库目录的 .trash 暂存（不会直接永久删除本地文件）；${
        base.sync_enabled
          ? "已开启同步，当前账号的云端副本也会一并删除。"
          : "当前未开启同步，不会影响云端；若之后重新创建同名知识库，不会恢复已移入 .trash 的内容。"
      }`,
      confirmLabel: "删除知识库",
      tone: "danger",
      action: async () => {
        await deleteWorkspaceBase(base.id);
        setSelectedBaseId("");
        setSelectedNoteId("");
        setNoteDetail(null);
        setEditor(null);
        setDirty(false);
        setQuery("");
        setActiveTag("");
        setSearchResult(null);
        bumpBases();
        showToast(
          base.sync_enabled
            ? "知识库已删除：本地目录已移入 .trash，云端副本已删除"
            : "知识库已删除：本地目录已移入 .trash，本地文件未直接永久删除",
        );
      },
    });
  }

  /* --------------------------------- 同步操作 -------------------------------- */

  async function toggleSync() {
    if (!selectedBase || syncBusy || syncToggling || pullBusy || editor) return;
    const base = selectedBase;
    if (base.sync_enabled) {
      setConfirmState({
        title: "关闭云端同步",
        message: "关闭后不再同步，并删除云端副本；本地文件保留。",
        confirmLabel: "关闭并删除云端副本",
        tone: "danger",
        action: async () => {
          const updated = await updateWorkspaceBase(base.id, { sync_enabled: false });
          applyBase(updated);
          setSyncNotice("");
          bumpBases();
          showToast("已关闭云端同步：云端副本已删除，本地文件保留");
        },
      });
      return;
    }
    setSyncToggling(true);
    setSyncNotice("");
    try {
      const updated = await updateWorkspaceBase(base.id, { sync_enabled: true });
      applyBase(updated);
      bumpBases();
      if (updated.sync_error) {
        showToast("已开启同步，但首次镜像未完成，请查看同步失败提示并重试");
      } else {
        showToast("已开启云端同步：本地文件为源，自动镜像到当前账号云端副本");
      }
    } catch (error) {
      setSyncNotice(errorText(error));
      showToast("开启同步失败，知识库仍为仅本地");
    } finally {
      setSyncToggling(false);
    }
  }

  async function syncNow() {
    if (!selectedBase || syncBusy || pullBusy || syncToggling || editor) return;
    const base = selectedBase;
    setSyncBusy(true);
    setSyncNotice("");
    try {
      const updated = await syncWorkspaceBase(base.id);
      applyBase(updated);
      bumpBases();
      showToast("已立即同步：本地与当前账号云端副本已对账");
    } catch (error) {
      setSyncNotice(errorText(error));
      bumpBases();
    } finally {
      setSyncBusy(false);
    }
  }

  function requestPull() {
    if (!selectedBase || syncBusy || pullBusy || syncToggling || editor) return;
    const base = selectedBase;
    setConfirmState({
      title: "从云端恢复",
      message:
        "云端同名笔记将覆盖本地；本地独有笔记保留。\n恢复会用当前账号云端副本覆盖本地同名文件，并补回云端有而本地缺失的笔记；本地独有（云端没有）的笔记不受影响。",
      confirmLabel: "从云端恢复",
      action: async () => {
        setPullBusy(true);
        try {
          const pulled = await pullWorkspaceBase(base.id);
          applyBase(pulled.base);
          setSyncNotice("");
          setNoteDetail(null);
          bumpBases();
          bumpNotes();
          bumpDetail();
          showToast(
            `已从云端恢复：补回 ${pulled.created} 篇、覆盖 ${pulled.overwritten} 篇，保留本地独有 ${pulled.kept_local} 篇`,
          );
        } finally {
          setPullBusy(false);
        }
      },
    });
  }

  /* -------------------------------- 导入 Markdown --------------------------- */

  function openImportModal() {
    if (!selectedBase) return;
    setImportOpen(true);
    setImportOverwrite(false);
    setImportError("");
    setImportResult(null);
    setImportBusy(false);
  }

  async function handleImportFiles(fileList: FileList | null, isFolder: boolean) {
    if (!selectedBase || !fileList || fileList.length === 0) return;
    const baseId = selectedBase.id;
    setImportError("");
    setImportResult(null);
    const allFiles = Array.from(fileList);
    const accepted = allFiles.filter((file) => /\.(md|markdown|txt)$/i.test(file.name));
    if (accepted.length === 0) {
      setImportError("请选择 .md / .markdown / .txt 文件；其它格式不会导入。");
      return;
    }
    if (accepted.length > MAX_IMPORT_FILES) {
      setImportError(`一次最多导入 ${MAX_IMPORT_FILES} 篇笔记，请分批选择。`);
      return;
    }
    if (accepted.some((file) => file.size > MAX_IMPORT_BYTES)) {
      setImportError("单个 Markdown 文件不能超过 1 MB，请拆分后再导入。");
      return;
    }
    setImportBusy(true);
    try {
      const payloads: ImportedFile[] = await Promise.all(
        accepted.map(async (file) => ({
          name: file.name,
          webkitRelativePath: (file as File & { webkitRelativePath?: string }).webkitRelativePath ?? "",
          text: await file.text(),
        })),
      );
      const parsed = parseImportedFiles(payloads, { stripRootFolder: isFolder });
      const valid: KnowledgeImportItem[] = [];
      let invalidCount = 0;
      for (const item of parsed) {
        const titleResult = validateTitle(item.title);
        const folderResult = validateFolder(item.folder ?? "");
        if (titleResult.ok && titleResult.value && folderResult.ok) {
          valid.push({
            ...item,
            title: titleResult.value,
            folder: folderResult.value ?? "",
          });
        } else {
          invalidCount += 1;
        }
      }
      if (valid.length === 0) {
        setImportError("所选文件中没有可导入的 Markdown 笔记（标题或目录名不合法）。");
        return;
      }
      const result = await importWorkspaceNotes(baseId, valid, importOverwrite);
      const adjusted: KnowledgeImportResult = invalidCount
        ? {
            ...result,
            skipped: [
              ...result.skipped,
              { title: `${invalidCount} 个无法导入的文件`, reason: "文件名或目录名不合法" },
            ],
            total: result.total + invalidCount,
            skipped_count: result.skipped_count + invalidCount,
          }
        : result;
      setImportResult(adjusted);
      if (result.created.length > 0) {
        setSelectedNoteId(result.created[0].id);
        setNoteDetail(null);
        setHighlightHeading("");
      }
      bumpNotes();
      bumpBases();
      bumpDetail();
      showToast(
        result.created_count > 0
          ? `已导入 ${result.created_count} 篇笔记`
          : "没有新增笔记（同名笔记已跳过）",
      );
    } catch (error) {
      setImportError(errorText(error));
    } finally {
      setImportBusy(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
      if (folderInputRef.current) folderInputRef.current.value = "";
    }
  }

  /* ------------------------------ 旧本地文件夹导入 --------------------------- */

  function handleLegacyBaseCreated(base: LocalBaseRead) {
    applyBase(base);
    setSelectedBaseId(base.id);
    bumpBases();
  }

  function handleLegacyRefresh() {
    bumpBases();
    bumpNotes();
    bumpDetail();
  }

  async function copyAccountDir() {
    if (!accountDir) return;
    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        await navigator.clipboard.writeText(accountDir);
      } else {
        throw new Error("clipboard unavailable");
      }
    } catch {
      try {
        const area = document.createElement("textarea");
        area.value = accountDir;
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        document.execCommand("copy");
        area.remove();
      } catch {
        // 剪贴板不可用时仍给出提示（路径已完整展示，可手动选择复制）
      }
    }
    showToast("已复制本机目录");
  }

  /* ------------------------------- 列表渲染函数 ------------------------------ */

  function renderFolderNode(node: FolderNode, depth: number): ReactNode {
    if (node.path) {
      const key = `folder:${node.path}`;
      const open = !collapsedFolders[key];
      const total = countNotes(node);
      return (
        <div key={key}>
          <button
            type="button"
            onClick={() =>
              setCollapsedFolders((previous) => ({ ...previous, [key]: !previous[key] }))
            }
            aria-expanded={open}
            className="flex w-full items-center gap-1.5 rounded-control py-1.5 pr-2 text-left text-xs text-ink transition-colors duration-150 hover:bg-paper"
            style={{ paddingLeft: 6 + depth * 14 }}
          >
            <ChevronMark open={open} />
            <span className="text-ink-muted">
              <FolderMark />
            </span>
            <span className="min-w-0 flex-1 truncate">{node.name}</span>
            <span className="font-mono text-xs text-ink-muted">{total}</span>
          </button>
          {open ? renderFolderChildren(node, depth + 1) : null}
        </div>
      );
    }
    return <div key={`root-${depth}`}>{renderFolderChildren(node, depth)}</div>;
  }

  function renderFolderChildren(node: FolderNode, depth: number): ReactNode {
    return (
      <>
        {node.notes.map((note) => renderNoteRow(note, depth))}
        {node.folders.map((child) => renderFolderNode(child, depth))}
      </>
    );
  }

  function renderNoteRow(note: KnowledgeNoteSummary, depth: number): ReactNode {
    const active = selectedNoteId === note.id && !editor;
    return (
      <button
        key={note.id}
        type="button"
        data-testid="note-row"
        data-note-id={note.id}
        data-note-title={note.title}
        aria-current={active ? "true" : undefined}
        onClick={() => openNote(note.id)}
        title={note.folder ? `${note.folder}/${note.title}` : note.title}
        className={`flex w-full items-center gap-1.5 rounded-control py-1.5 pr-2 text-left text-xs transition-colors duration-150 ${
          active ? "bg-accent-weak font-normal text-accent" : "text-ink hover:bg-paper"
        }`}
        style={{ paddingLeft: 22 + depth * 14 }}
      >
        <NoteMark />
        <span className="min-w-0 flex-1 truncate">{note.title}</span>
        {note.links.length > 0 ? (
          <span className="font-mono text-[12px] text-ink-muted" title={`${note.links.length} 条出链`}>
            ↔
          </span>
        ) : null}
      </button>
    );
  }

  const showSearch = query.trim().length > 0;
  const canImport = Boolean(selectedBase);
  saveEditorRef.current = () => {
    void saveEditor();
  };

  return (
    <div className="@container mx-auto w-full max-w-[1400px]">
      {/* 页面头部 */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          {onBack ? (
            <button
              type="button"
              onClick={() => guardNavigation(onBack)}
              className="mb-2 inline-flex items-center gap-1 rounded-control text-xs text-ink-muted transition-colors duration-150 hover:text-ink"
            >
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
                <path d="M9.5 3.5L5 8l4.5 4.5" />
              </svg>
              返回知识库
            </button>
          ) : null}
          <h1 className="font-serif text-2xl text-ink">
            {onBack ? (scope === "custom" ? "自定义知识库" : "全部知识库") : "知识库"}
          </h1>
          <p className="mt-1 text-xs text-ink-muted">
            {bases.length} 个知识库 · {totalNotes} 篇笔记
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => guardNavigation(() => openBaseModal("create"))}
            className="inline-flex h-10 items-center gap-1.5 rounded-control border border-line bg-surface px-4 text-xs font-normal text-ink transition-colors duration-150 hover:border-ink"
          >
            <PlusMark />
            新建知识库
          </button>
          <details className="relative">
            <summary className="flex h-10 cursor-pointer list-none items-center gap-1.5 rounded-control border border-line bg-surface px-3 text-xs text-ink transition-colors duration-150 hover:border-ink [&::-webkit-details-marker]:hidden">
              管理
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3 text-ink-muted" aria-hidden="true">
                <path d="M4 6l4 4 4-4" />
              </svg>
            </summary>
            <div className="absolute right-0 z-30 mt-1.5 w-[320px] max-w-[calc(100vw-2rem)] rounded-card border border-line bg-surface p-3 shadow-card">
              <div className="text-xs font-normal text-ink">本机目录</div>
              <div className="mt-1.5 flex items-center gap-1.5">
                <code
                  id="knowledge-account-dir"
                  title={accountDir || ""}
                  className="block min-w-0 flex-1 truncate rounded-control border border-line bg-paper px-2 py-1 font-mono text-[12px] text-ink-muted"
                >
                  {accountDir || "—"}
                </code>
                <button
                  type="button"
                  onClick={() => void copyAccountDir()}
                  aria-label="复制本机目录"
                  title="复制本机目录"
                  className="flex h-8 w-8 shrink-0 items-center justify-center rounded-control border border-line bg-surface text-ink-muted transition-colors duration-150 hover:border-ink hover:text-ink"
                >
                  <CopyMark />
                </button>
              </div>
              <div className="my-2.5 border-t border-line" />
              <button
                type="button"
                onClick={() => guardNavigation(() => setLegacyOpen(true))}
                className="flex w-full items-center justify-between rounded-control px-2 py-2 text-left text-xs text-ink transition-colors hover:bg-paper"
              >
                <span>导入旧本地文件夹</span>
                <span className="text-[11px] text-ink-muted">迁移</span>
              </button>
              <p className="mt-1 px-2 text-[11px] leading-5 text-ink-muted">
                笔记以 Markdown 保存在本机目录；需要跨设备时可在知识库设置中开启同步云端。
              </p>
            </div>
          </details>
        </div>
      </div>

      {basesError && bases.length > 0 ? (
        <div
          role="alert"
          className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger"
        >
          <span>知识库列表刷新失败：{basesError}</span>
          <button
            type="button"
            onClick={bumpBases}
            className="h-8 shrink-0 rounded-control border border-danger/30 px-2.5 text-xs text-danger transition-colors hover:bg-danger hover:text-paper"
          >
            重新加载
          </button>
        </div>
      ) : null}

      {basesLoading && bases.length === 0 ? (
        <div className="mt-5 flex items-center gap-2 rounded-card border border-line bg-surface px-4 py-8 text-xs text-ink-muted shadow-card">
          <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden="true" />
          正在加载知识库…
        </div>
      ) : bases.length === 0 ? (
        basesError ? (
          <section className="mt-5 rounded-card border border-danger/25 bg-danger/5 p-5 shadow-card">
            <h2 className="text-sm font-normal text-danger">知识库加载失败</h2>
            <p className="mt-1 text-xs leading-6 text-danger">{basesError}</p>
            <button
              type="button"
              onClick={bumpBases}
              className="mt-3 inline-flex h-9 items-center rounded-control border border-danger/30 px-3 text-xs text-danger transition-colors hover:bg-danger hover:text-paper"
            >
              重新加载
            </button>
          </section>
        ) : (
          <section className="mt-5 rounded-card border border-line bg-surface p-5 shadow-card sm:p-6">
            <h2 className="font-serif text-xl text-ink">还没有知识库</h2>
            <p className="mt-1 text-sm leading-7 text-ink-muted">
              新建一个知识库，开始记录你的合规笔记。
            </p>
            <button
              type="button"
              onClick={() => guardNavigation(() => openBaseModal("create"))}
              className="mt-4 inline-flex h-10 items-center gap-1.5 rounded-control bg-ink px-4 text-xs font-normal text-paper transition-colors duration-150 hover:bg-accent"
            >
              <PlusMark />
              新建知识库
            </button>
          </section>
        )
      ) : (
        <div className={`mt-4 grid gap-4 ${bases.length > 1 ? "@min-[880px]:grid-cols-[212px_minmax(0,1fr)]" : ""}`}>
          {bases.length > 1 ? (
          /* 左栏：知识库列表 */
          <aside
            className="min-w-0 @min-[880px]:sticky @min-[880px]:top-4 @min-[880px]:max-h-[calc(100vh-110px)] @min-[880px]:self-start @min-[880px]:overflow-y-auto"
            aria-label="知识库"
          >
            <section
              className="rounded-card border border-line bg-surface p-2 shadow-card"
              aria-label="知识库列表"
            >
              <div className="flex items-center justify-between gap-2 px-1.5 pb-1.5 pt-1">
                <h2 className="text-xs font-normal text-ink-muted">
                  {scope === "custom" ? "我的知识库" : "知识库"}
                </h2>
                <span className="font-mono text-xs text-ink-muted">{bases.length}</span>
              </div>
              <div
                role="list"
                aria-label="知识库"
                className="flex gap-1.5 overflow-x-auto pb-1 @min-[880px]:flex-col @min-[880px]:overflow-visible @min-[880px]:pb-0"
              >
                {bases.map((base) => {
                  const active = base.id === selectedBaseId;
                  return (
                    <div
                      key={base.id}
                      role="listitem"
                      className={`min-w-[168px] shrink-0 rounded-control border transition-colors duration-150 @min-[880px]:w-full @min-[880px]:min-w-0 ${
                        active
                          ? "border-ink bg-paper"
                          : "border-transparent hover:border-line hover:bg-paper/60"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => selectBase(base.id)}
                        aria-current={active ? "true" : undefined}
                        data-testid="base-item"
                        data-base-id={base.id}
                        data-base-name={base.name}
                        className="flex w-full items-center gap-2 rounded-control px-2.5 py-2 text-left"
                      >
                        <span className={base.sync_enabled ? "text-accent" : "text-ink-muted"}>
                          {base.sync_enabled ? <CloudMark /> : <LaptopMark />}
                        </span>
                        <span
                          className="min-w-0 flex-1 truncate text-xs font-normal text-ink"
                          title={base.name}
                        >
                          {base.name}
                        </span>
                        <span
                          className="font-mono text-[11px] text-ink-muted"
                          title={`${base.note_count} 篇笔记`}
                        >
                          {base.note_count}
                        </span>
                      </button>
                      {base.sync_error ? (
                        <span
                          data-testid="base-sync-error"
                          className="mx-2.5 mb-2 inline-flex items-center gap-1 rounded-control bg-danger/5 px-1.5 py-0.5 text-[11px] text-danger"
                          title={base.sync_error}
                        >
                          同步失败
                        </span>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            </section>
          </aside>
          ) : null}

          {/* ---------------------------------- 主区 ---------------------------------- */}
          <div className="min-w-0 space-y-3">
            {selectedBase ? (
              <>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <h2
                      data-testid="selected-base-name"
                      className="min-w-0 break-words font-serif text-xl leading-snug text-ink"
                    >
                      {selectedBase.name}
                    </h2>
                    {selectedBase.description ? (
                      <p className="mt-1 max-w-2xl break-words text-xs leading-6 text-ink-muted">
                        {selectedBase.description}
                      </p>
                    ) : null}
                  </div>
                  <details className="relative shrink-0">
                    <summary className="flex h-8 cursor-pointer list-none items-center gap-1.5 rounded-control px-2 text-xs text-ink-muted transition-colors hover:bg-paper hover:text-ink [&::-webkit-details-marker]:hidden">
                      设置
                      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3" aria-hidden="true">
                        <path d="M4 6l4 4 4-4" />
                      </svg>
                    </summary>
                    <div className="absolute right-0 z-30 mt-1.5 w-[340px] max-w-[calc(100vw-2rem)] rounded-card border border-line bg-surface p-3 shadow-card">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-2">
                          <button
                            id="knowledge-sync-toggle"
                            type="button"
                            role="switch"
                            aria-checked={selectedBase.sync_enabled}
                            aria-label="同步云端"
                            disabled={syncToggling || syncBusy || pullBusy || Boolean(editor)}
                            onClick={() => void toggleSync()}
                            className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50 ${
                              selectedBase.sync_enabled
                                ? "border-accent bg-accent"
                                : "border-line bg-[#d9dee5]"
                            }`}
                          >
                            <span
                              aria-hidden="true"
                              className={`inline-block h-3.5 w-3.5 rounded-full bg-surface shadow-sm transition-transform duration-150 ${
                                selectedBase.sync_enabled ? "translate-x-[18px]" : "translate-x-[2px]"
                              }`}
                            />
                          </button>
                          <label htmlFor="knowledge-sync-toggle" className="cursor-pointer text-xs font-normal text-ink">
                            同步云端
                          </label>
                        </div>
                        {selectedBase.sync_enabled ? (
                          <div className="flex flex-wrap items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => void syncNow()}
                              disabled={syncBusy || pullBusy || syncToggling || Boolean(editor)}
                              className="inline-flex h-8 items-center rounded-control border border-ink bg-surface px-2.5 text-xs font-normal text-ink transition-colors duration-150 hover:bg-ink hover:text-paper disabled:cursor-not-allowed disabled:opacity-40"
                            >
                              {syncBusy ? "同步中…" : "立即同步"}
                            </button>
                            <button
                              type="button"
                              onClick={requestPull}
                              disabled={syncBusy || pullBusy || syncToggling || Boolean(editor)}
                              className="inline-flex h-8 items-center rounded-control border border-line bg-surface px-2.5 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
                            >
                              {pullBusy ? "恢复中…" : "从云端恢复"}
                            </button>
                          </div>
                        ) : null}
                      </div>
                      <p className="mt-1.5 text-[11px] leading-5 text-ink-muted">
                        {selectedBase.sync_enabled
                          ? "本地为唯一写源，自动镜像到当前账号云端副本。"
                          : "仅保存在本机，不上传云端。"}
                      </p>
                      {selectedBase.sync_enabled ? (
                        <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] leading-5 text-ink-muted">
                          <span data-testid="sync-status">
                            最近同步：
                            {selectedBase.last_synced_at ? formatTime(selectedBase.last_synced_at) : "尚未完成首次同步"}
                          </span>
                          {editor ? <span className="text-warn">编辑中：保存或取消后可同步 / 恢复。</span> : null}
                        </div>
                      ) : null}
                      <div className="my-2.5 border-t border-line" />
                      <div className="flex items-center justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => guardNavigation(() => openBaseModal("edit"))}
                          className="inline-flex h-8 items-center rounded-control px-2 text-xs text-ink-muted transition-colors hover:bg-paper hover:text-ink"
                        >
                          重命名
                        </button>
                        <button
                          type="button"
                          onClick={() => guardNavigation(requestDeleteBase)}
                          className="inline-flex h-8 items-center rounded-control px-2 text-xs text-ink-muted transition-colors hover:bg-paper hover:text-danger"
                        >
                          删除知识库
                        </button>
                      </div>
                      <div className="mt-1 border-t border-line pt-2 text-[11px] leading-5 text-ink-muted">
                        <div className="flex items-center gap-1.5">
                          <span className="shrink-0">本机目录：</span>
                          <code
                            className="min-w-0 flex-1 truncate font-mono text-[11px]"
                            title={accountDir ? `${accountDir}${accountDir.includes("\\") ? "\\" : "/"}${selectedBase.dir_name}` : selectedBase.dir_name}
                          >
                            {selectedBase.dir_name}/
                          </code>
                        </div>
                      </div>
                    </div>
                  </details>
                </div>

                {effectiveSyncError ? (
                  <div
                    role="alert"
                    data-testid="sync-error"
                    className="mt-2 flex flex-wrap items-start justify-between gap-2 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger"
                  >
                    <span className="min-w-0 break-words">{effectiveSyncError}</span>
                    {selectedBase.sync_enabled ? (
                      <button
                        type="button"
                        onClick={() => void syncNow()}
                        disabled={syncBusy || pullBusy || Boolean(editor)}
                        className="inline-flex h-7 shrink-0 items-center rounded-control border border-danger/30 px-2 text-[12px] text-danger transition-colors hover:bg-danger hover:text-paper disabled:opacity-40"
                      >
                        重试同步
                      </button>
                    ) : null}
                  </div>
                ) : null}

                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div
                    className="inline-flex rounded-control border border-line bg-surface p-1"
                    role="tablist"
                    aria-label="知识库视图"
                  >
                    {(
                      [
                        { key: "notes", label: "笔记" },
                        { key: "ask", label: "问答" },
                        { key: "graph", label: "图谱" },
                      ] as { key: WorkspaceView; label: string }[]
                    ).map((tab) => {
                      const active = view === tab.key;
                      return (
                        <button
                          key={tab.key}
                          type="button"
                          role="tab"
                          aria-selected={active}
                          onClick={() => changeView(tab.key)}
                          className={`inline-flex h-8 items-center rounded-control px-3 text-xs transition-colors duration-150 ${
                            active
                              ? "bg-accent-weak font-normal text-accent"
                              : "text-ink-muted hover:text-ink"
                          }`}
                        >
                          {tab.label}
                        </button>
                      );
                    })}
                  </div>
                </div>

                {view === "ask" ? (
                  <AskPanel
                    key={selectedBase.id}
                    base={selectedBase}
                    notes={notes}
                    notesLoading={notesLoading}
                    notesError={notesError}
                    onOpenNote={(noteId, heading) => openNote(noteId, heading)}
                    onGoNotes={() => changeView("notes")}
                  />
                ) : view === "graph" ? (
                  <section
                    data-testid="graph-view"
                    className="rounded-card border border-line bg-surface p-4 shadow-card sm:p-5"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="min-w-0">
                        <h2 className="font-serif text-xl leading-snug text-ink">图谱</h2>
                        <p className="mt-1 max-w-2xl text-xs leading-6 text-ink-muted">
                        查看笔记之间的双向链接关系。
                      </p>
                      </div>
                      <span className="rounded-control border border-line bg-paper px-2.5 py-1 font-mono text-xs text-ink-muted">
                        {graphData.nodes.length} 节点 · {graphData.edges.length} 链接
                      </span>
                    </div>
                    {graphData.edges.length === 0 && graphData.nodes.length > 0 ? (
                      <p className="mt-3 rounded-control border border-dashed border-line bg-paper/60 px-3 py-2 text-xs leading-6 text-ink-muted">
                        目前还没有双链。在笔记正文中加入 <code className="font-mono">[[另一篇笔记的标题]]</code>，这里就会连成网络。
                      </p>
                    ) : null}
                    <div className="mt-4">
                      {notesLoading ? (
                        <div className="flex items-center gap-2 px-1 py-6 text-xs text-ink-muted">
                          <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden="true" />
                          正在加载图谱…
                        </div>
                      ) : (
                        <KnowledgeGraphView
                          graph={graphData}
                          selectedId={selectedNoteId}
                          onSelect={(noteId) => openNote(noteId)}
                        />
                      )}
                    </div>
                    {!notesLoading && notes.length === 0 ? (
                      <div className="mt-3 flex justify-center">
                        <button
                          type="button"
                          onClick={() => openCreateEditor()}
                          className="inline-flex h-9 items-center gap-1.5 rounded-control bg-ink px-3 text-xs font-normal text-paper transition-colors duration-150 hover:bg-accent"
                        >
                          <PlusMark />
                          新建第一篇笔记
                        </button>
                      </div>
                    ) : null}
                  </section>
                ) : (
                  <div className="@container min-w-0">
                    <div className={`grid gap-3 ${notes.length > 0 ? "@min-[620px]:grid-cols-[208px_minmax(0,1fr)] @min-[780px]:grid-cols-[232px_minmax(0,1fr)]" : ""}`}>
                      {/* ------------------------------ 笔记列表 ------------------------------ */}
                      {notes.length > 0 ? (
                      <section
                        data-testid="notes-panel"
                        aria-label="笔记列表"
                        className="min-w-0 self-start rounded-card border border-line bg-surface p-2.5 shadow-card @min-[620px]:sticky @min-[620px]:top-4 @min-[620px]:max-h-[calc(100vh-110px)] @min-[620px]:overflow-y-auto"
                      >
                        <div className="px-1">
                          <div className="relative">
                            <SearchMark />
                            <input
                              id="knowledge-search"
                              value={query}
                              onChange={(event) => setQuery(event.target.value)}
                              aria-label="搜索笔记"
                              placeholder="搜索笔记…"
                              autoComplete="off"
                              className="h-9 w-full rounded-control border border-line bg-paper pl-8 pr-8 text-xs text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
                            />
                            {query ? (
                              <button
                                type="button"
                                aria-label="清空搜索"
                                onClick={() => setQuery("")}
                                className="absolute right-2 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-full text-ink-muted transition-colors hover:bg-surface hover:text-ink"
                              >
                                <CloseMark />
                              </button>
                            ) : null}
                          </div>
                          <div className="mt-2 flex flex-wrap gap-1.5">
                            <button
                              type="button"
                              onClick={() => openCreateEditor()}
                              className="inline-flex h-9 flex-1 items-center justify-center gap-1 whitespace-nowrap rounded-control bg-ink px-2.5 text-xs font-normal text-paper transition-colors duration-150 hover:bg-accent"
                            >
                              <PlusMark />
                              新建笔记
                            </button>
                            <button
                              type="button"
                              onClick={openImportModal}
                              disabled={!canImport}
                              title="导入 Markdown 文件 / 文件夹"
                              aria-label="导入 Markdown 文件或文件夹"
                              className="inline-flex h-9 shrink-0 items-center justify-center whitespace-nowrap rounded-control border border-line px-2.5 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
                            >
                              导入
                            </button>
                          </div>
                        </div>

                        {allTags.length > 0 ? (
                          <details className="mt-3 border-t border-line px-1 pt-3">
                            <summary className="flex cursor-pointer list-none items-center justify-between gap-2 text-xs font-normal text-ink-muted [&::-webkit-details-marker]:hidden">
                              <span>按标签筛选</span>
                              <span className="text-[12px] font-normal text-ink-muted">
                                {activeTag ? `#${activeTag}` : `${allTags.length} 个标签`}
                              </span>
                            </summary>
                            <div className="mt-1.5 flex flex-wrap gap-1">
                              {allTags.slice(0, 24).map((tag) => {
                                const active = activeTag.toLowerCase() === tag.label.toLowerCase();
                                return (
                                  <button
                                    key={tag.label}
                                    type="button"
                                    onClick={() =>
                                      setActiveTag((previous) =>
                                        previous.toLowerCase() === tag.label.toLowerCase() ? "" : tag.label,
                                      )
                                    }
                                    aria-pressed={active}
                                    className={`inline-flex items-center gap-1 rounded-control border px-2 py-1 text-xs transition-colors duration-150 ${
                                      active
                                        ? "border-accent bg-accent-weak text-accent"
                                        : "border-line bg-surface text-ink-muted hover:border-ink hover:text-ink"
                                    }`}
                                  >
                                    #{tag.label}
                                    <span className="font-mono text-[12px] opacity-70">{tag.count}</span>
                                  </button>
                                );
                              })}
                            </div>
                            {activeTag ? (
                              <button
                                type="button"
                                onClick={() => setActiveTag("")}
                                className="mt-1.5 text-[12px] text-accent hover:underline"
                              >
                                清除标签筛选
                              </button>
                            ) : null}
                            {allTags.length > 24 ? (
                              <p className="mt-1 text-[12px] text-ink-muted">仅显示前 24 个标签。</p>
                            ) : null}
                          </details>
                        ) : null}

                        <div className="mt-3 border-t border-line px-1 pt-3">
                          <div className="flex items-center justify-between gap-2">
                            <h3 className="text-xs font-normal text-ink-muted">
                              {showSearch ? "搜索结果" : activeTag ? `标签 · ${activeTag}` : "笔记"}
                            </h3>
                            <span className="font-mono text-xs text-ink-muted">
                              {showSearch ? `${visibleSearchItems.length} 条` : `${filteredNotes.length}/${notes.length}`}
                            </span>
                          </div>
                          <div className="mt-1.5">
                            {showSearch ? (
                              searchLoading ? (
                                <p className="flex items-center gap-2 px-1 py-3 text-xs text-ink-muted">
                                  <span className="h-3 w-3 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden="true" />
                                  正在搜索…
                                </p>
                              ) : searchError ? (
                                <p
                                  role="alert"
                                  className="rounded-control border border-danger/25 bg-danger/5 px-2.5 py-2 text-xs leading-6 text-danger"
                                >
                                  {searchError}
                                </p>
                              ) : visibleSearchItems.length === 0 ? (
                                <p className="px-1 py-3 text-xs leading-6 text-ink-muted">
                                  没有找到匹配「{query.trim()}」的笔记。换一个关键词，或先新建一篇相关笔记。
                                </p>
                              ) : (
                                <div className="space-y-1">
                                  {visibleSearchItems.map((item) => (
                                    <button
                                      key={item.note_id}
                                      type="button"
                                      data-testid="search-result-row"
                                      data-note-id={item.note_id}
                                      data-note-title={item.title}
                                      onClick={() => openNote(item.note_id)}
                                      className="block w-full rounded-control px-1.5 py-2 text-left transition-colors duration-150 hover:bg-paper"
                                    >
                                      <div className="flex items-center gap-1.5 text-xs font-normal text-ink">
                                        <NoteMark />
                                        <span className="min-w-0 flex-1 truncate">{item.title}</span>
                                      </div>
                                      {item.folder ? (
                                        <div className="mt-0.5 pl-5 text-[12px] text-ink-muted">{item.folder}</div>
                                      ) : null}
                                      <p className="mt-1 line-clamp-3 whitespace-pre-wrap break-words pl-5 text-[12px] leading-6 text-ink-muted">
                                        {item.snippet}
                                      </p>
                                    </button>
                                  ))}
                                </div>
                              )
                            ) : notesLoading ? (
                              <div className="space-y-2 px-1 py-1" aria-label="正在加载笔记">
                                {[0, 1, 2].map((index) => (
                                  <div key={index} className="h-6 animate-pulse rounded-control bg-paper" />
                                ))}
                              </div>
                            ) : notesError ? (
                              <div
                                role="alert"
                                className="rounded-control border border-danger/25 bg-danger/5 px-2.5 py-2 text-xs leading-6 text-danger"
                              >
                                <p>{notesError}</p>
                                <button
                                  type="button"
                                  onClick={bumpNotes}
                                  className="mt-1.5 h-7 rounded-control border border-danger/30 px-2 text-xs text-danger hover:bg-danger hover:text-paper"
                                >
                                  重试
                                </button>
                              </div>
                            ) : filteredNotes.length === 0 ? (
                              activeTag ? (
                                <div className="rounded-control border border-dashed border-line px-3 py-4 text-center">
                                  <p className="text-xs leading-6 text-ink-muted">
                                    标签 #{activeTag} 下暂无笔记。
                                  </p>
                                  <button
                                    type="button"
                                    onClick={() => setActiveTag("")}
                                    className="mt-1.5 text-xs text-accent hover:underline"
                                  >
                                    清除标签筛选
                                  </button>
                                </div>
                              ) : (
                                <p className="rounded-control border border-dashed border-line px-3 py-4 text-center text-xs leading-6 text-ink-muted">
                                  还没有笔记
                                </p>
                              )
                            ) : (
                              <div className="space-y-0.5">
                                {folderTree.notes.length > 0 || folderTree.folders.length > 0 ? (
                                  renderFolderNode(folderTree, 0)
                                ) : (
                                  <p className="px-1 py-2 text-xs text-ink-muted">暂无笔记。</p>
                                )}
                              </div>
                            )}
                          </div>
                        </div>
                      </section>
                      ) : null}

                      {/* ------------------------------ 阅读 / 编辑区 ------------------------------ */}
                      <div className="@container min-w-0 space-y-3">
                        {editor ? (
                          <section
                            data-testid="note-editor"
                            className="rounded-card border border-line bg-surface p-4 shadow-card sm:p-5"
                          >
                            <div className="flex flex-wrap items-start justify-between gap-3">
                              <div className="min-w-0">
                                <h2 className="font-serif text-xl leading-snug text-ink">
                                  {editor.mode === "create" ? "新建笔记" : "编辑笔记"}
                                </h2>
                                
                              </div>
                              <div className="flex flex-wrap items-center gap-2">
                                {dirty ? (
                                  <span className="text-xs text-warn" data-testid="editor-dirty">
                                    未保存
                                  </span>
                                ) : null}
                                <button
                                  type="button"
                                  onClick={requestCloseEditor}
                                  disabled={saving}
                                  className="inline-flex h-9 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
                                >
                                  取消
                                </button>
                                <button
                                  type="button"
                                  onClick={() => void saveEditor()}
                                  disabled={saving}
                                  className="inline-flex h-9 items-center rounded-control bg-ink px-4 text-xs font-normal text-paper transition-colors duration-150 hover:bg-accent disabled:opacity-40"
                                >
                                  {saving ? "保存中…" : "保存笔记"}
                                </button>
                              </div>
                            </div>

                            {editorError ? (
                              <p
                                role="alert"
                                data-testid="editor-error"
                                className="mt-3 whitespace-pre-wrap rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger"
                              >
                                {editorError}
                              </p>
                            ) : null}

                            <div className="mt-4">
                              <label htmlFor="knowledge-note-title" className="text-xs font-normal text-ink">
                                标题
                              </label>
                              <input
                                id="knowledge-note-title"
                                value={editor.title}
                                onChange={(event) => updateEditor({ title: event.target.value })}
                                maxLength={120}
                                autoComplete="off"
                                placeholder="例如：个人信息保护影响评估要点"
                                className="mt-1.5 h-10 w-full rounded-control border border-line bg-paper px-3 text-sm text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
                              />
                            </div>
                            <details className="mt-3 rounded-control border border-line bg-paper/40 px-3 py-2">
                              <summary className="cursor-pointer text-xs font-normal text-ink">
                                更多属性（文件夹、标签、别名）
                              </summary>
                              <div className="mt-3 grid gap-3 @min-[480px]:grid-cols-2">
                                <div className="min-w-0">
                                  <label htmlFor="knowledge-note-folder" className="text-xs font-normal text-ink">
                                    文件夹
                                  </label>
                                  <input
                                    id="knowledge-note-folder"
                                    value={editor.folder}
                                    onChange={(event) => updateEditor({ folder: event.target.value })}
                                    list="knowledge-folder-options"
                                    autoComplete="off"
                                    placeholder="可选，如：法规/个保法"
                                    className="mt-1.5 h-10 w-full rounded-control border border-line bg-surface px-3 text-xs text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
                                  />
                                  <datalist id="knowledge-folder-options">
                                    {folderOptions.map((folder) => (
                                      <option key={folder} value={folder} />
                                    ))}
                                  </datalist>
                                </div>
                                <div className="min-w-0">
                                  <label htmlFor="knowledge-note-tags" className="text-xs font-normal text-ink">
                                    标签
                                  </label>
                                  <input
                                    id="knowledge-note-tags"
                                    value={editor.tags}
                                    onChange={(event) => updateEditor({ tags: event.target.value })}
                                    autoComplete="off"
                                    placeholder="逗号分隔，如：个保法, 评估"
                                    className="mt-1.5 h-10 w-full rounded-control border border-line bg-surface px-3 text-xs text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
                                  />
                                </div>
                                <div className="min-w-0 @min-[480px]:col-span-2">
                                  <label htmlFor="knowledge-note-aliases" className="text-xs font-normal text-ink">
                                    别名
                                  </label>
                                  <input
                                    id="knowledge-note-aliases"
                                    value={editor.aliases}
                                    onChange={(event) => updateEditor({ aliases: event.target.value })}
                                    autoComplete="off"
                                    placeholder="逗号分隔，如：PIA, 隐私影响评估"
                                    className="mt-1.5 h-10 w-full rounded-control border border-line bg-surface px-3 text-xs text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
                                  />
                                </div>
                              </div>
                              <div className="mt-3">
                                <label htmlFor="knowledge-note-extra" className="text-xs font-normal text-ink">
                                  其他 frontmatter 属性（可选）
                                </label>
                                <textarea
                                  id="knowledge-note-extra"
                                  value={editor.extraFrontmatter}
                                  onChange={(event) => updateEditor({ extraFrontmatter: event.target.value })}
                                  rows={3}
                                  spellCheck={false}
                                  placeholder={"source: 内训\npriority: high"}
                                  className="mt-1.5 w-full resize-y rounded-control border border-line bg-surface px-3 py-2 font-mono text-xs leading-6 text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
                                />
                              </div>
                            </details>

                            <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
                              <EditorToolbar onInsert={insertSyntax} />
                              <span className="font-mono text-xs text-ink-muted">
                                {editor.content.length.toLocaleString("zh-CN")} /{" "}
                                {MAX_NOTE_CHARS.toLocaleString("zh-CN")} 字
                              </span>
                            </div>

                            <div className="mt-2 grid gap-3 @min-[620px]:grid-cols-2">
                              <div className="min-w-0">
                                <label htmlFor="knowledge-note-content" className="text-xs font-normal text-ink">
                                  Markdown 正文
                                </label>
                                <textarea
                                  id="knowledge-note-content"
                                  ref={editorTextareaRef}
                                  value={editor.content}
                                  onChange={(event) => updateEditor({ content: event.target.value })}
                                  spellCheck={false}
                                  placeholder={"# 小节标题\n\n在这里写下你的笔记。使用 [[另一篇笔记]] 建立双向链接，支持 Markdown 标题、列表、表格与代码块。"}
                                  className="mt-1.5 min-h-[340px] w-full resize-y rounded-control border border-line bg-paper px-3 py-2.5 text-sm leading-7 text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
                                />
                              </div>
                              <div className="min-w-0">
                                <div className="flex items-center justify-between gap-2">
                                  <span className="text-xs font-normal text-ink">实时预览</span>
                                  <span className="text-[12px] text-ink-muted">Ctrl / ⌘ + S 保存</span>
                                </div>
                                <div
                                  data-testid="editor-preview"
                                  className="mt-1.5 max-h-[560px] min-h-[340px] overflow-y-auto rounded-control border border-line bg-paper/50 px-3.5 py-2.5"
                                >
                                  <KnowledgeMarkdown
                                    content={editor.content}
                                    idPrefix="editor-preview-heading"
                                    isWikiLinkResolved={isWikiLinkResolved}
                                  />
                                </div>
                              </div>
                            </div>
                          </section>
                        ) : noteError ? (
                          <section className="rounded-card border border-danger/25 bg-danger/5 p-5">
                            <h2 className="text-sm font-normal text-danger">笔记加载失败</h2>
                            <p className="mt-1 break-words text-xs leading-6 text-danger">{noteError}</p>
                            <div className="mt-3 flex flex-wrap gap-2">
                              <button
                                type="button"
                                onClick={bumpDetail}
                                className="inline-flex h-9 items-center rounded-control border border-danger/30 px-3 text-xs text-danger transition-colors hover:bg-danger hover:text-paper"
                              >
                                重新加载
                              </button>
                              <button
                                type="button"
                                onClick={bumpNotes}
                                className="inline-flex h-9 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors hover:border-ink"
                              >
                                刷新笔记列表
                              </button>
                            </div>
                          </section>
                        ) : (notesLoading && !noteDetail) || (noteLoading && !noteDetail) ? (
                          <section className="flex items-center gap-2 rounded-card border border-line bg-surface px-4 py-10 text-xs text-ink-muted shadow-card">
                            <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden="true" />
                            正在读取当前知识库的笔记…
                          </section>
                        ) : noteDetail ? (
                          <>
                            <article
                              data-testid="note-reader"
                              className="min-w-0 rounded-card border border-line bg-surface p-4 shadow-card sm:p-5"
                            >
                              <div className="flex flex-wrap items-start justify-between gap-3">
                                <div className="min-w-0 flex-1 basis-[220px]">
                                  <div className="flex flex-wrap items-center gap-1.5 text-xs text-ink-muted">
                                    <span>{noteFolderLabel(noteDetail.folder)}</span>
                                    <span aria-hidden="true">·</span>
                                    <span>更新于 {formatShortTime(noteDetail.updated_at)}</span>
                                  </div>
                                  <h2
                                    data-testid="note-title"
                                    className="mt-1 break-words font-serif text-xl leading-snug text-ink"
                                  >
                                    {noteDetail.title}
                                  </h2>
                                  <div className="mt-2 flex flex-wrap items-center gap-1.5">
                                    {noteDetail.tags.map((tag) => (
                                      <button
                                        key={tag}
                                        type="button"
                                        onClick={() => {
                                          setActiveTag(tag);
                                          setView("notes");
                                        }}
                                        className={`rounded-control border px-2 py-0.5 text-xs transition-colors duration-150 ${
                                          activeTag.toLowerCase() === tag.toLowerCase()
                                            ? "border-accent bg-accent-weak text-accent"
                                            : "border-line bg-paper text-ink-muted hover:border-ink hover:text-ink"
                                        }`}
                                      >
                                        #{tag}
                                      </button>
                                    ))}
                                    {noteDetail.aliases.length > 0 ? (
                                      <span className="text-xs text-ink-muted">
                                        别名：{noteDetail.aliases.join("、")}
                                      </span>
                                    ) : null}
                                  </div>
                                </div>
                                <div className="flex flex-wrap items-center gap-1.5">
                                  <button
                                    type="button"
                                    onClick={openEditEditor}
                                    className="inline-flex h-9 items-center gap-1.5 rounded-control bg-ink px-3 text-xs font-normal text-paper transition-colors duration-150 hover:bg-accent"
                                  >
                                    <EditMark />
                                    编辑
                                  </button>
                                  <button
                                    type="button"
                                    onClick={downloadCurrentNote}
                                    title="下载当前笔记为 Markdown（含 frontmatter）"
                                    className="inline-flex h-9 items-center rounded-control border border-line px-2.5 text-xs text-ink transition-colors duration-150 hover:border-ink"
                                  >
                                    下载 .md
                                  </button>
                                  <button
                                    type="button"
                                    onClick={requestDeleteNote}
                                    className="inline-flex h-9 items-center rounded-control border border-line px-2.5 text-xs text-danger transition-colors duration-150 hover:border-danger hover:bg-danger hover:text-paper"
                                  >
                                    删除
                                  </button>
                                </div>
                              </div>

                              <div className="mt-4 border-t border-line pt-3">
                                {noteLoading ? (
                                  <div className="flex items-center gap-2 py-6 text-xs text-ink-muted" aria-live="polite">
                                    <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden="true" />
                                    正在读取笔记…
                                  </div>
                                ) : (
                                  <KnowledgeMarkdown
                                    content={noteDetail.content}
                                    onWikiLink={handleWikiLink}
                                    isWikiLinkResolved={isWikiLinkResolved}
                                  />
                                )}
                              </div>
                            </article>

                            {outline.length > 0 || noteDetail.backlinks.length > 0 ? (
                              <details className="rounded-card border border-line bg-surface px-3 py-2 shadow-card">
                                <summary className="cursor-pointer list-none text-xs font-normal text-ink [&::-webkit-details-marker]:hidden">
                                  大纲与反向链接
                                </summary>
                                <div className="mt-3 grid gap-3 @min-[540px]:grid-cols-2">
                                  <div
                                    data-testid="outline-card"
                                    className="rounded-control border border-line bg-paper/40 p-3"
                                  >
                                <h3 className="text-xs font-normal text-ink-muted">大纲</h3>
                                {outline.length === 0 ? (
                                  <p className="mt-1.5 text-xs leading-6 text-ink-muted">
                                    正文里使用 <code className="font-mono">## 标题</code> 可生成可跳转大纲。
                                  </p>
                                ) : (
                                  <div className="mt-1.5 space-y-0.5">
                                    {outline.map((item) => (
                                      <button
                                        key={item.index}
                                        type="button"
                                        onClick={() =>
                                          document
                                            .getElementById(`heading-${item.index}`)
                                            ?.scrollIntoView({ behavior: "smooth", block: "start" })
                                        }
                                        className="block w-full truncate rounded-control py-1 pr-1 text-left text-xs text-ink-muted transition-colors hover:bg-paper hover:text-ink"
                                        style={{ paddingLeft: 4 + Math.max(0, item.level - 1) * 10 }}
                                        title={item.text}
                                      >
                                        {item.text}
                                      </button>
                                    ))}
                                  </div>
                                )}
                              </div>
                                  <div
                                    data-testid="backlinks-card"
                                    className="rounded-control border border-line bg-paper/40 p-3"
                                  >
                                <div className="flex items-center justify-between gap-2">
                                  <h3 className="text-xs font-normal text-ink-muted">反向链接</h3>
                                  <span className="font-mono text-xs text-ink-muted">
                                    {noteDetail.backlinks.length}
                                  </span>
                                </div>
                                {noteDetail.backlinks.length === 0 ? (
                                  <p className="mt-1.5 text-xs leading-6 text-ink-muted">
                                    还没有其他笔记链接到这里。在别的笔记正文里写{" "}
                                    <code className="font-mono">[[{noteDetail.title}]]</code> 即可建立双向链接。
                                  </p>
                                ) : (
                                  <div className="mt-1.5 space-y-1.5">
                                    {noteDetail.backlinks.map((backlink) => (
                                      <button
                                        key={backlink.note_id}
                                        type="button"
                                        data-backlink-note-id={backlink.note_id}
                                        onClick={() => openNote(backlink.note_id)}
                                        className="block w-full rounded-control border border-line bg-paper/60 px-2.5 py-2 text-left transition-colors hover:border-ink"
                                      >
                                        <div className="flex items-center gap-1.5 text-xs font-normal text-ink">
                                          <NoteMark />
                                          <span className="min-w-0 flex-1 truncate">{backlink.title}</span>
                                        </div>
                                        <p className="mt-1 line-clamp-2 break-words text-[12px] leading-6 text-ink-muted">
                                          {backlink.context}
                                        </p>
                                      </button>
                                    ))}
                                  </div>
                                )}
                                  </div>
                                </div>
                              </details>
                            ) : null}
                          </>
                        ) : (
                          <section className="mx-auto w-full max-w-3xl rounded-card border border-line bg-surface p-5 text-center shadow-card sm:p-8">
                            <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full bg-paper text-ink-muted">
                              <NoteMark />
                            </div>
                            <h2 className="mt-3 font-serif text-xl text-ink">
                              {notes.length === 0
                                ? activeTag
                                  ? `标签 #${activeTag} 下还没有笔记`
                                  : "还没有笔记"
                                : "选择一篇笔记"}
                            </h2>
                            <p className="mx-auto mt-1 max-w-md text-sm leading-7 text-ink-muted">
                              {notes.length === 0
                                ? activeTag
                                  ? "清除标签筛选，或新建一篇笔记。"
                                  : "新建一篇 Markdown 笔记，或导入已有文件。笔记保存在本机。"
                                : "从左侧选择一篇笔记开始阅读，或新建笔记。"}
                            </p>
                            {notes.length === 0 ? (
                              <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
                                {activeTag ? (
                                  <button
                                    type="button"
                                    onClick={() => setActiveTag("")}
                                    className="inline-flex h-10 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
                                  >
                                    清除标签筛选
                                  </button>
                                ) : (
                                  <>
                                    <button
                                      type="button"
                                      onClick={() => openCreateEditor()}
                                      className="inline-flex h-10 items-center gap-1.5 rounded-control bg-ink px-4 text-xs font-normal text-paper transition-colors duration-150 hover:bg-accent"
                                    >
                                      <PlusMark />
                                      新建笔记
                                    </button>
                                    <button
                                      type="button"
                                      onClick={openImportModal}
                                      className="inline-flex h-10 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
                                    >
                                      导入 Markdown
                                    </button>
                                  </>
                                )}
                              </div>
                            ) : null}
                          </section>
                        )}
                      </div>
                    </div>
                  </div>
                )}
              </>
            ) : (
              <div className="rounded-card border border-line bg-surface p-5 text-sm leading-7 text-ink-muted shadow-card">
                请从左侧选择一个知识库，或点击「新建知识库」开始。
              </div>
            )}
          </div>
        </div>
      )}

      {/* ------------------------------ 新建 / 重命名知识库 ------------------------------ */}
      {kbModal ? (
        <ModalShell
          title={kbModal.mode === "create" ? "新建知识库" : "重命名知识库"}
          subtitle={
            kbModal.mode === "create"
              ? "给知识库起个名字，笔记会保存在本机。"
              : "修改知识库名称与说明。"
          }
          onClose={() => (kbModal.busy ? undefined : setKbModal(null))}
        >
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void submitKbModal();
            }}
          >
            <label htmlFor="knowledge-kb-name" className="text-xs font-normal text-ink">
              名称
            </label>
            <input
              id="knowledge-kb-name"
              value={kbModal.name}
              onChange={(event) => patchKbModal({ name: event.target.value })}
              maxLength={60}
              autoFocus
              autoComplete="off"
              placeholder="例如：合规项目A"
              className="mt-1.5 h-10 w-full rounded-control border border-line bg-paper px-3 text-sm text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
            />
            <label htmlFor="knowledge-kb-description" className="mt-3 block text-xs font-normal text-ink">
              说明 <span className="font-normal text-ink-muted">（可选）</span>
            </label>
            <textarea
              id="knowledge-kb-description"
              value={kbModal.description}
              onChange={(event) => patchKbModal({ description: event.target.value })}
              maxLength={200}
              rows={2}
              placeholder="这个知识库主要记录什么？"
              className="mt-1.5 w-full resize-y rounded-control border border-line bg-paper px-3 py-2 text-xs leading-6 text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
            />
            {kbModal.error ? (
              <p
                role="alert"
                className="mt-3 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger"
              >
                {kbModal.error}
              </p>
            ) : null}
            <div className="mt-5 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setKbModal(null)}
                disabled={kbModal.busy}
                className="inline-flex h-10 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:opacity-40"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={kbModal.busy}
                className="inline-flex h-10 items-center rounded-control bg-ink px-4 text-xs font-normal text-paper transition-colors duration-150 hover:bg-accent disabled:opacity-40"
              >
                {kbModal.busy ? "处理中…" : kbModal.mode === "create" ? "创建知识库" : "保存修改"}
              </button>
            </div>
          </form>
        </ModalShell>
      ) : null}

      {/* ------------------------------ 导入 Markdown 笔记 ------------------------------ */}
      {importOpen && selectedBase ? (
        <ModalShell
          title="导入 Markdown 笔记"
          subtitle={`导入到「${selectedBase.name}」；支持 .md / .markdown / .txt，保留 frontmatter 中的标签、别名、额外属性与相对文件夹。`}
          onClose={() => (importBusy ? undefined : setImportOpen(false))}
        >
          <div className="rounded-control border border-line bg-paper px-3 py-2.5 text-xs leading-6 text-ink-muted">
            文件会写入本机目录下「{selectedBase.dir_name}/」的对应位置；单次最多 100 篇、单文件不超过 1 MB。同名笔记默认跳过，不覆盖已有内容。内容不会上传云端（除非该知识库已开启同步，届时会自动镜像到云端副本）。
          </div>
          <label className="mt-3 flex items-center gap-2 text-xs text-ink">
            <input
              type="checkbox"
              checked={importOverwrite}
              onChange={(event) => setImportOverwrite(event.target.checked)}
              className="h-3.5 w-3.5 accent-[var(--accent)]"
            />
            同名时覆盖已有笔记（本地文件会被覆盖，不可恢复）
          </label>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              disabled={importBusy}
              onClick={() => fileInputRef.current?.click()}
              className="inline-flex h-10 items-center rounded-control border border-ink bg-surface px-3 text-xs font-normal text-ink transition-colors hover:bg-ink hover:text-paper disabled:opacity-40"
            >
              选择 Markdown 文件
            </button>
            <button
              type="button"
              disabled={importBusy}
              onClick={() => folderInputRef.current?.click()}
              className="inline-flex h-10 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors hover:border-ink disabled:opacity-40"
            >
              选择文件夹（如 Obsidian 库）
            </button>
            {importBusy ? (
              <span className="inline-flex items-center gap-1.5 text-xs text-ink-muted">
                <span className="h-3 w-3 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden="true" />
                正在读取并导入…
              </span>
            ) : null}
          </div>
          <input
            id="knowledge-import-files"
            ref={fileInputRef}
            type="file"
            multiple
            accept=".md,.markdown,.txt,text/markdown,text/plain"
            className="hidden"
            aria-label="选择 Markdown 文件"
            onChange={(event: ChangeEvent<HTMLInputElement>) =>
              void handleImportFiles(event.target.files, false)
            }
          />
          <input
            id="knowledge-import-folder"
            ref={folderInputRef}
            type="file"
            multiple
            className="hidden"
            aria-label="选择 Markdown 文件夹"
            onChange={(event: ChangeEvent<HTMLInputElement>) =>
              void handleImportFiles(event.target.files, true)
            }
          />
          {importError ? (
            <p
              role="alert"
              data-testid="import-error"
              className="mt-3 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger"
            >
              {importError}
            </p>
          ) : null}
          {importResult ? (
            <div
              data-testid="import-result"
              className="mt-3 rounded-control border border-line bg-paper px-3 py-3"
            >
              <p className="text-xs leading-6 text-ink">
                已导入 <span className="font-mono font-normal text-ok">{importResult.created_count}</span> 篇，跳过{" "}
                <span className="font-mono font-normal text-warn">{importResult.skipped_count}</span> 篇（共{" "}
                <span className="font-mono">{importResult.total}</span> 个文件）。
              </p>
              {importResult.skipped.length > 0 ? (
                <ul className="mt-1.5 space-y-0.5 text-[12px] leading-6 text-ink-muted">
                  {importResult.skipped.slice(0, 6).map((item, index) => (
                    <li key={`${item.title}-${index}`} className="truncate">
                      {item.title}：{item.reason}
                    </li>
                  ))}
                  {importResult.skipped.length > 6 ? (
                    <li>…另有 {importResult.skipped.length - 6} 篇未展示</li>
                  ) : null}
                </ul>
              ) : null}
            </div>
          ) : null}
          <div className="mt-4 flex justify-end">
            <button
              type="button"
              disabled={importBusy}
              onClick={() => setImportOpen(false)}
              className="inline-flex h-9 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors hover:border-ink disabled:opacity-40"
            >
              完成
            </button>
          </div>
        </ModalShell>
      ) : null}

      {legacyOpen ? (
        <LegacyImportModal
          userId={userId}
          onClose={() => setLegacyOpen(false)}
          onBaseCreated={handleLegacyBaseCreated}
          onRefresh={handleLegacyRefresh}
          onToast={showToast}
        />
      ) : null}

      {confirmState ? <ConfirmDialog state={confirmState} onClose={() => setConfirmState(null)} /> : null}

      {toast ? (
        <div
          role="status"
          data-testid="hub-toast"
          className="fixed bottom-6 right-6 z-50 max-w-[calc(100vw-2rem)] rounded-control bg-ink px-3.5 py-2.5 text-xs text-paper shadow-card"
        >
          {toast.text}
        </div>
      ) : null}
    </div>
  );
}
