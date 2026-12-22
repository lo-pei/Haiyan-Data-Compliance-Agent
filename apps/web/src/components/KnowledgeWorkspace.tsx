"use client";

import Link from "next/link";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ChangeEvent,
  type ReactNode,
} from "react";

import KnowledgeAskPanel from "@/components/knowledge/KnowledgeAskPanel";
import KnowledgeGraphView from "@/components/knowledge/KnowledgeGraph";
import KnowledgeMarkdown from "@/components/knowledge/KnowledgeMarkdown";
import { ApiError, fetchMe, getUser } from "@/lib/api";
import {
  askKnowledgeBase,
  createKnowledgeBase,
  createKnowledgeNote,
  deleteKnowledgeBase,
  deleteKnowledgeNote,
  getKnowledgeMeta,
  getKnowledgeNote,
  getKnowledgeRevision,
  importKnowledgeNotes,
  listKnowledgeBases,
  listKnowledgeNotes,
  listKnowledgeRevisions,
  restoreKnowledgeRevision,
  searchKnowledgeNotes,
  updateKnowledgeBase,
  updateKnowledgeNote,
} from "@/lib/knowledgeApi";
import {
  createLocalBase,
  createLocalNote,
  deleteLocalBase,
  deleteLocalNote,
  ensureLocalPermission,
  getLocalNote,
  importLocalNotes,
  isFileSystemAccessSupported,
  listLocalBases,
  listLocalNotes,
  LocalKnowledgeError,
  rebindLocalBase,
  searchLocalNotes,
  updateLocalBase,
  updateLocalNote,
} from "@/lib/knowledgeLocal";
import {
  buildKnowledgeGraph,
  composeMarkdownFile,
  extractHeadings,
  MAX_ALIASES,
  MAX_ALIAS_CHARS,
  MAX_NOTE_CHARS,
  MAX_TAGS,
  MAX_TAG_CHARS,
  parseImportedFiles,
  sanitizeFilename,
  validateFolder,
  validateTitle,
  type KnowledgeBase,
  type KnowledgeImportItem,
  type KnowledgeImportResult,
  type KnowledgeMeta,
  type KnowledgeNoteDetail,
  type KnowledgeNoteInput,
  type KnowledgeNoteSummary,
  type KnowledgeRevisionDetail,
  type KnowledgeRevisionSummary,
  type KnowledgeSearchResult,
} from "@/lib/knowledge";

// 知识库工作区（CR-20261222-383）
// - 「随账号转移」：云端按 tenant + user 存储，走 /api/v1/knowledge；
// - 「不随账号转移」：浏览器 File System Access API 直接读写用户选择的本地文件夹，
//   目录句柄只存本机 IndexedDB，内容不经过任何网络接口。
// 两种模式共享 Markdown 阅读/编辑、[[双链]]/反链、标签、搜索、关系图谱与 RAG 问答。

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

type KbModalState = {
  mode: "create" | "edit";
  kbId?: string;
  name: string;
  description: string;
  storage: "cloud" | "local";
  error: string;
  busy: boolean;
};

type ImportedFile = { name: string; webkitRelativePath?: string; text: string };

const SELECTION_PREFIX = "idca.knowledge.selected.";
const NOTE_SELECTION_PREFIX = "idca.knowledge.note.";
const MAX_IMPORT_FILES = 100;
const MAX_IMPORT_BYTES = 1_000_000;

function selectionKey(userId: string): string {
  return `${SELECTION_PREFIX}${userId}`;
}

function noteSelectionKey(userId: string, kbId: string): string {
  return `${NOTE_SELECTION_PREFIX}${userId}.${kbId}`;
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

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 409) {
      return "这篇笔记已在其他设备或标签页被修改。请取消编辑并重新打开最新版本，再合并你的修改后保存。";
    }
    return error.message || "请求失败，请稍后重试。";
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
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-ink-muted transition-colors duration-150 hover:bg-[#eceae6] hover:text-ink"
          >
            <CloseMark />
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4 sm:px-5">{children}</div>
      </div>
    </div>
  );
}

function KbBadge({ kb, small = false }: { kb: KnowledgeBase; small?: boolean }) {
  const local = kb.mode === "local";
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1 rounded-control border px-1.5 py-0.5 text-xs ${
        local
          ? "border-line bg-paper text-ink-muted"
          : "border-accent/15 bg-accent-weak text-accent"
      } ${small ? "text-[12px]" : ""}`}
      title={
        local
          ? "不随账号转移：文件保存在你选择的本地文件夹，内容不上传"
          : "随账号转移：保存在账号云端，登录即可浏览"
      }
    >
      {local ? <LaptopMark className="h-3 w-3" /> : <CloudMark className="h-3 w-3" />}
      {local ? "仅本机" : "随账号"}
    </span>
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
        <p role="alert" className="mt-3 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger">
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
          onClick={() => void confirm()}
          disabled={busy}
          className={`inline-flex h-9 items-center rounded-control px-4 text-xs font-medium transition-colors duration-150 disabled:opacity-40 ${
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

export default function KnowledgeWorkspace() {
  const [userId, setUserId] = useState("");
  const [cloudBases, setCloudBases] = useState<KnowledgeBase[]>([]);
  const [localBases, setLocalBases] = useState<KnowledgeBase[]>([]);
  const [meta, setMeta] = useState<KnowledgeMeta | null>(null);
  const [basesLoading, setBasesLoading] = useState(true);
  const [basesError, setBasesError] = useState("");
  const [basesVersion, setBasesVersion] = useState(0);

  const [selectedKbId, setSelectedKbId] = useState("");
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

  const [toast, setToast] = useState("");
  const [kbModal, setKbModal] = useState<KbModalState | null>(null);
  const [confirmState, setConfirmState] = useState<ConfirmState | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [importOverwrite, setImportOverwrite] = useState(false);
  const [importBusy, setImportBusy] = useState(false);
  const [importError, setImportError] = useState("");
  const [importResult, setImportResult] = useState<KnowledgeImportResult | null>(null);

  const [historyOpen, setHistoryOpen] = useState(false);
  const [revisions, setRevisions] = useState<KnowledgeRevisionSummary[]>([]);
  const [revisionsLoading, setRevisionsLoading] = useState(false);
  const [revisionsError, setRevisionsError] = useState("");
  const [revisionPreview, setRevisionPreview] = useState<KnowledgeRevisionDetail | null>(null);
  const [revisionBusyId, setRevisionBusyId] = useState("");

  const pendingActionRef = useRef<(() => void) | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const folderInputRef = useRef<HTMLInputElement | null>(null);
  const editorTextareaRef = useRef<HTMLTextAreaElement | null>(null);

  const bases = useMemo(() => [...cloudBases, ...localBases], [cloudBases, localBases]);
  const selectedKb = useMemo(
    () => bases.find((item) => item.id === selectedKbId) ?? null,
    [bases, selectedKbId],
  );
  const selectedKbMode = selectedKb?.mode;
  const selectedKbPermission = selectedKb?.permission;
  const localLocked =
    selectedKb?.mode === "local" && selectedKb.permission !== "granted";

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

  useEffect(() => {
    if (!userId) return;
    let cancelled = false;
    void getKnowledgeMeta()
      .then((data) => {
        if (!cancelled) setMeta(data);
      })
      .catch(() => {
        if (!cancelled) setMeta(null);
      });
    return () => {
      cancelled = true;
    };
  }, [userId]);

  // 加载云端 + 本机知识库；保留当前选择，否则恢复上次选择或第一个。
  useEffect(() => {
    if (!userId) return;
    let cancelled = false;
    setBasesLoading(true);
    setBasesError("");
    void Promise.allSettled([listKnowledgeBases(), listLocalBases(userId)]).then(
      ([cloudResult, localResult]) => {
        if (cancelled) return;
        const cloud = cloudResult.status === "fulfilled" ? cloudResult.value : [];
        const local = localResult.status === "fulfilled" ? localResult.value : [];
        setCloudBases(cloud);
        setLocalBases(local);
        const errors: string[] = [];
        if (cloudResult.status === "rejected") {
          errors.push(`云端知识库加载失败：${errorText(cloudResult.reason)}`);
        }
        if (localResult.status === "rejected") {
          errors.push(`本地知识库加载失败：${errorText(localResult.reason)}`);
        }
        setBasesError(errors.join(" "));
        const all = [...cloud, ...local];
        setSelectedKbId((previous) => {
          if (previous && all.some((item) => item.id === previous)) return previous;
          const stored = readStored(selectionKey(userId));
          if (stored && all.some((item) => item.id === stored)) return stored;
          return all[0]?.id ?? "";
        });
        setBasesLoading(false);
      },
    );
    return () => {
      cancelled = true;
    };
  }, [userId, basesVersion]);

  useEffect(() => {
    if (userId && selectedKbId) writeStored(selectionKey(userId), selectedKbId);
  }, [userId, selectedKbId]);

  // 选中知识库后加载笔记列表（本地库未授权时不读盘，等待用户重新授权）。
  useEffect(() => {
    if (!userId || !selectedKbId) {
      setNotes([]);
      setNotesLoading(false);
      return;
    }
    if (!selectedKb) return;
    if (selectedKb.mode === "local" && selectedKb.permission !== "granted") {
      setNotes([]);
      setNotesLoading(false);
      setNotesError("");
      setSelectedNoteId("");
      setNoteDetail(null);
      return;
    }
    let cancelled = false;
    setNotesLoading(true);
    setNotesError("");
    const load =
      selectedKb.mode === "cloud"
        ? listKnowledgeNotes(selectedKb.id)
        : listLocalNotes(userId, selectedKb.id);
    void load
      .then((result) => {
        if (cancelled) return;
        setNotes(result.items);
        setSelectedNoteId((previous) => {
          if (previous && result.items.some((item) => item.id === previous)) return previous;
          const stored = readStored(noteSelectionKey(userId, selectedKb.id));
          if (stored && result.items.some((item) => item.id === stored)) return stored;
          return result.items[0]?.id ?? "";
        });
        setNotesLoading(false);
      })
      .catch((error) => {
        if (cancelled) return;
        setNotesError(errorText(error));
        setNotesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [userId, selectedKbId, selectedKb, notesVersion]);

  useEffect(() => {
    if (userId && selectedKbId && selectedNoteId) {
      writeStored(noteSelectionKey(userId, selectedKbId), selectedNoteId);
    }
  }, [userId, selectedKbId, selectedNoteId]);

  // 选中笔记后加载详情；编辑期间不覆盖编辑器状态，保存/取消后再取最新。
  useEffect(() => {
    if (!userId || !selectedKb || !selectedNoteId || editor) {
      if (!selectedNoteId) setNoteDetail(null);
      return;
    }
    if (selectedKb.mode === "local" && selectedKb.permission !== "granted") {
      setNoteDetail(null);
      return;
    }
    let cancelled = false;
    setNoteLoading(true);
    setNoteError("");
    const load =
      selectedKb.mode === "cloud"
        ? getKnowledgeNote(selectedKb.id, selectedNoteId)
        : getLocalNote(userId, selectedKb.id, selectedNoteId);
    void load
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
  }, [userId, selectedKb, selectedNoteId, detailVersion, editor]);

  // 搜索：输入停顿 260ms 后请求；云端走后端检索，本地在本机扫描。
  useEffect(() => {
    const keyword = query.trim();
    if (
      !keyword ||
      !selectedKb ||
      !userId ||
      (selectedKb.mode === "local" && selectedKb.permission !== "granted")
    ) {
      setSearchResult(null);
      setSearchError("");
      setSearchLoading(false);
      return;
    }
    let cancelled = false;
    setSearchLoading(true);
    setSearchError("");
    const timer = window.setTimeout(() => {
      const run =
        selectedKb.mode === "cloud"
          ? searchKnowledgeNotes(selectedKb.id, keyword, 12)
          : searchLocalNotes(userId, selectedKb.id, keyword, 12);
      void run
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
  }, [query, selectedKb, userId, notesVersion]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(""), 3200);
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

  // [[note#heading]] 跳转后定位标题。
  useEffect(() => {
    if (!highlightHeading || !noteDetail) return;
    const wanted = highlightHeading.trim().toLowerCase();
    if (!wanted) return;
    const outline = extractHeadings(noteDetail.content);
    const match =
      outline.find((item) => item.text.trim().toLowerCase() === wanted) ??
      outline.find((item) => item.text.trim().toLowerCase().includes(wanted));
    if (match) {
      const timer = window.setTimeout(() => {
        document
          .getElementById(`heading-${match.index}`)
          ?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 60);
      setHighlightHeading("");
      return () => window.clearTimeout(timer);
    }
    setHighlightHeading("");
  }, [highlightHeading, noteDetail]);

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

  function bumpBases() {
    setBasesVersion((value) => value + 1);
  }

  function bumpNotes() {
    setNotesVersion((value) => value + 1);
  }

  function bumpDetail() {
    setDetailVersion((value) => value + 1);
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

  function selectBase(kbId: string) {
    if (kbId === selectedKbId) return;
    guardNavigation(() => {
      setSelectedKbId(kbId);
      setSelectedNoteId("");
      setNoteDetail(null);
      setNoteError("");
      setEditor(null);
      setDirty(false);
      setEditorError("");
      setView("notes");
      setQuery("");
      setSearchResult(null);
      setActiveTag("");
      setHighlightHeading("");
      setCollapsedFolders({});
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
      setNoteError("");
      setSelectedNoteId(noteId);
      setHighlightHeading(heading ?? "");
      if (noteId !== selectedNoteId) setNoteDetail(null);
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
      setHighlightHeading("");
      setQuery("");
      setSearchResult(null);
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

  function closeEditor() {
    setEditor(null);
    setDirty(false);
    setEditorError("");
    if (!selectedNoteId && notes[0]) setSelectedNoteId(notes[0].id);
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
    if (!editor || !selectedKb || saving) return;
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
    const input: KnowledgeNoteInput = {
      title: titleResult.value,
      folder: folderResult.value ?? "",
      content,
      tags,
      aliases,
      extra_frontmatter: editor.extraFrontmatter ?? "",
    };
    setSaving(true);
    setEditorError("");
    try {
      let saved: KnowledgeNoteDetail;
      if (editor.mode === "create") {
        saved =
          selectedKb.mode === "cloud"
            ? await createKnowledgeNote(selectedKb.id, input)
            : await createLocalNote(userId, selectedKb.id, input);
      } else {
        const noteId = editor.noteId;
        if (!noteId) throw new Error("缺少要编辑的笔记编号。");
        saved =
          selectedKb.mode === "cloud"
            ? await updateKnowledgeNote(selectedKb.id, noteId, {
                ...input,
                expected_version: editor.version,
              })
            : await updateLocalNote(userId, selectedKb.id, noteId, input);
      }
      setEditor(null);
      setDirty(false);
      setEditorError("");
      setNoteDetail(saved);
      setSelectedNoteId(saved.id);
      setSelectedKbId(selectedKb.id);
      setHighlightHeading("");
      bumpNotes();
      bumpDetail();
      bumpBases();
      setToast(editor.mode === "create" ? "笔记已创建并保存" : "笔记已保存");
    } catch (error) {
      setEditorError(errorText(error));
    } finally {
      setSaving(false);
    }
  }

  function requestDeleteNote() {
    if (!noteDetail || !selectedKb) return;
    const message =
      selectedKb.mode === "cloud"
        ? `确定删除「${noteDetail.title}」吗？它的历史版本与检索分块会一并删除，且无法恢复。`
        : `确定删除「${noteDetail.title}」吗？对应的本地 Markdown 文件会从你选择的文件夹中删除，无法恢复。`;
    setConfirmState({
      title: "删除笔记",
      message,
      confirmLabel: "删除笔记",
      tone: "danger",
      action: async () => {
        if (selectedKb.mode === "cloud") {
          await deleteKnowledgeNote(selectedKb.id, noteDetail.id);
        } else {
          await deleteLocalNote(userId, selectedKb.id, noteDetail.id);
        }
        setEditor(null);
        setDirty(false);
        setNoteDetail(null);
        setSelectedNoteId("");
        setHighlightHeading("");
        bumpNotes();
        bumpBases();
        setToast("笔记已删除");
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
      message: `知识库中还没有「${target}」。要现在创建这篇笔记吗？\n创建并保存后，原笔记里的 [[${target}]] 会自动连接到这篇新笔记，并出现在它的反向链接中。`,
      confirmLabel: "新建笔记",
      action: () => {
        openCreateEditor(target);
      },
    });
  }

  function isWikiLinkResolved(target: string): boolean {
    return Boolean(findNoteByLink(notes, target));
  }

  function openKbModal(mode: "create" | "edit", storage: "cloud" | "local" = "cloud") {
    if (mode === "edit" && selectedKb) {
      setKbModal({
        mode: "edit",
        kbId: selectedKb.id,
        name: selectedKb.name,
        description: selectedKb.description,
        storage: selectedKb.mode,
        error: "",
        busy: false,
      });
    } else {
      setKbModal({ mode: "create", name: "", description: "", storage, error: "", busy: false });
    }
  }

  function patchKbModal(patch: Partial<KbModalState>) {
    setKbModal((previous) => (previous ? { ...previous, ...patch, error: patch.error ?? "" } : previous));
  }

  async function submitKbModal() {
    if (!kbModal || kbModal.busy) return;
    const name = kbModal.name.trim();
    if (!name) {
      patchKbModal({ error: "请填写知识库名称。" });
      return;
    }
    if (name.length > 60) {
      patchKbModal({ error: "知识库名称不能超过 60 字。" });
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
        if (kbModal.storage === "local") {
          if (!isFileSystemAccessSupported()) {
            patchKbModal({
              busy: false,
              error: "当前浏览器不支持本地文件夹访问，请使用桌面版 Chrome / Edge，或改选「随账号转移」。",
            });
            return;
          }
          const created = await createLocalBase(userId, name, description);
          setKbModal(null);
          setSelectedKbId(created.id);
          bumpBases();
          setToast("本地知识库已创建，文件将保存在你选择的文件夹");
        } else {
          const created = await createKnowledgeBase({ name, description });
          setKbModal(null);
          setSelectedKbId(created.id);
          bumpBases();
          setToast("云端知识库已创建，登录同一账号即可跨设备浏览");
        }
      } else if (kbModal.kbId) {
        if (kbModal.storage === "local") {
          await updateLocalBase(userId, kbModal.kbId, { name, description });
        } else {
          await updateKnowledgeBase(kbModal.kbId, { name, description });
        }
        setKbModal(null);
        bumpBases();
        setToast("知识库信息已更新");
      }
    } catch (error) {
      if (isCancel(error)) {
        patchKbModal({ busy: false, error: "未选择文件夹，已取消操作。" });
      } else {
        patchKbModal({ busy: false, error: errorText(error) });
      }
    }
  }

  function requestDeleteBase() {
    if (!selectedKb) return;
    const kb = selectedKb;
    const message =
      kb.mode === "cloud"
        ? `确定删除云端知识库「${kb.name}」吗？其中的 ${kb.note_count} 篇笔记、历史版本与检索分块会永久删除，无法恢复。`
        : `确定移除本地知识库「${kb.name}」吗？\n只会移除当前浏览器里的知识库登记与授权，不会删除你选择的本地文件夹（${kb.folder_name || "本机文件夹"}）中的任何 Markdown 文件。`;
    setConfirmState({
      title: kb.mode === "cloud" ? "删除云端知识库" : "移除本地知识库",
      message,
      confirmLabel: kb.mode === "cloud" ? "删除知识库" : "移除登记",
      tone: "danger",
      action: async () => {
        if (kb.mode === "cloud") await deleteKnowledgeBase(kb.id);
        else await deleteLocalBase(userId, kb.id);
        setSelectedKbId("");
        setSelectedNoteId("");
        setNoteDetail(null);
        setEditor(null);
        setDirty(false);
        setQuery("");
        setActiveTag("");
        setSearchResult(null);
        bumpBases();
        setToast(kb.mode === "cloud" ? "云端知识库已删除" : "已移除本地知识库登记，本地文件未改动");
      },
    });
  }

  async function authorizeLocal(kb: KnowledgeBase) {
    try {
      await ensureLocalPermission(userId, kb.id, "readwrite");
      bumpBases();
      bumpNotes();
      setToast("已获得本地文件夹访问权限");
    } catch (error) {
      if (isCancel(error)) return;
      setBasesError(errorText(error));
    }
  }

  async function rebindLocalFolder(kb: KnowledgeBase) {
    if (!isFileSystemAccessSupported()) {
      setBasesError("当前浏览器不支持本地文件夹访问，请使用桌面版 Chrome / Edge。");
      return;
    }
    try {
      await rebindLocalBase(userId, kb.id);
      bumpBases();
      bumpNotes();
      setToast("已重新绑定本地文件夹");
    } catch (error) {
      if (isCancel(error)) return;
      setBasesError(errorText(error));
    }
  }

  function openImportModal() {
    if (!selectedKb) return;
    setImportOpen(true);
    setImportOverwrite(false);
    setImportError("");
    setImportResult(null);
    setImportBusy(false);
  }

  async function handleImportFiles(fileList: FileList | null, isFolder: boolean) {
    if (!selectedKb || !fileList || fileList.length === 0) return;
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
      const result =
        selectedKb.mode === "cloud"
          ? await importKnowledgeNotes(selectedKb.id, valid, importOverwrite)
          : await importLocalNotes(userId, selectedKb.id, valid, importOverwrite);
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
      bumpNotes();
      bumpBases();
      if (result.created.length > 0) {
        setSelectedNoteId(result.created[0].id);
        bumpDetail();
      }
    } catch (error) {
      setImportError(errorText(error));
    } finally {
      setImportBusy(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
      if (folderInputRef.current) folderInputRef.current.value = "";
    }
  }

  async function openHistory() {
    if (!selectedKb || selectedKb.mode !== "cloud" || !noteDetail) return;
    setHistoryOpen(true);
    setRevisionPreview(null);
    setRevisions([]);
    setRevisionsLoading(true);
    setRevisionsError("");
    try {
      const result = await listKnowledgeRevisions(selectedKb.id, noteDetail.id, 30, 0);
      setRevisions(result.items);
    } catch (error) {
      setRevisionsError(errorText(error));
    } finally {
      setRevisionsLoading(false);
    }
  }

  async function previewRevision(revision: KnowledgeRevisionSummary) {
    if (!selectedKb || !noteDetail) return;
    setRevisionBusyId(revision.id);
    try {
      const detail = await getKnowledgeRevision(selectedKb.id, noteDetail.id, revision.id);
      setRevisionPreview(detail);
    } catch (error) {
      setRevisionsError(errorText(error));
    } finally {
      setRevisionBusyId("");
    }
  }

  function requestRestoreRevision(revision: KnowledgeRevisionSummary) {
    if (!selectedKb || !noteDetail) return;
    setConfirmState({
      title: `恢复到 v${revision.version}`,
      message: `将把笔记「${noteDetail.title}」恢复到 ${formatTime(revision.saved_at)} 保存的内容。\n当前版本会先记入历史，恢复后生成一个新版本；若标题变化，其他笔记中指向旧标题的双链会同步更新。`,
      confirmLabel: "恢复此版本",
      action: async () => {
        const restored = await restoreKnowledgeRevision(selectedKb.id, noteDetail.id, revision.id);
        setHistoryOpen(false);
        setRevisionPreview(null);
        setNoteDetail(restored);
        setSelectedNoteId(restored.id);
        bumpNotes();
        bumpDetail();
        bumpBases();
        setToast(`已恢复到 v${revision.version}`);
      },
    });
  }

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
        onClick={() => openNote(note.id)}
        title={note.folder ? `${note.folder}/${note.title}` : note.title}
        className={`flex w-full items-center gap-1.5 rounded-control py-1.5 pr-2 text-left text-xs transition-colors duration-150 ${
          active
            ? "bg-accent-weak font-medium text-accent"
            : "text-ink hover:bg-paper"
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
  const canImport = Boolean(selectedKb) && !localLocked;

  return (
    <div className="mx-auto w-full max-w-[1360px]">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <nav aria-label="位置" className="flex items-center gap-1.5 text-xs text-ink-muted">
            <Link href="/library" className="transition-colors hover:text-ink">
              文档库
            </Link>
            <span aria-hidden="true">/</span>
            <span>知识库</span>
          </nav>
          <h1 className="mt-1 font-serif text-2xl text-ink">知识库</h1>
          <p className="mt-1 max-w-3xl text-xs leading-6 text-ink-muted">
            沉淀你的合规笔记、法规解读与项目经验：支持 Markdown、[[双向链接]]、标签、历史版本与带引用的问答。每个知识库可独立选择「随账号转移」或「不随账号转移」。
          </p>
        </div>
        <button
          type="button"
          onClick={() => guardNavigation(() => openKbModal("create", "cloud"))}
          className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-control border border-ink bg-surface px-4 text-xs font-medium text-ink transition-colors duration-150 hover:bg-ink hover:text-paper"
        >
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" className="h-3.5 w-3.5" aria-hidden="true">
            <path d="M8 3v10M3 8h10" />
          </svg>
          新建知识库
        </button>
      </div>

      {basesError ? (
        <div role="alert" className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger">
          <span>{basesError}</span>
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
          正在加载云端与本机知识库…
        </div>
      ) : bases.length === 0 ? (
        <section className="mt-5">
          <div className="rounded-card border border-line bg-surface p-5 shadow-card sm:p-6">
            <h2 className="font-serif text-xl text-ink">还没有知识库</h2>
            <p className="mt-1 max-w-2xl text-sm leading-7 text-ink-muted">
              先创建一个属于你的知识库。它存在哪里由你决定，之后也可以同时拥有多个云端与本地知识库。
            </p>
            <div className="mt-5 grid gap-3 md:grid-cols-2">
              <div className="flex flex-col rounded-card border border-line bg-paper/50 p-4">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-medium text-ink">随账号转移</h3>
                  <span className="inline-flex items-center gap-1 rounded-control border border-accent/15 bg-accent-weak px-2 py-0.5 text-xs text-accent">
                    <CloudMark className="h-3 w-3" />
                    云端存储
                  </span>
                </div>
                <p className="mt-2 flex-1 text-xs leading-6 text-ink-muted">
                  数据保存在账号云端；只要登录同一账号，在任何设备或浏览器都能继续浏览与编辑。笔记正文不会写入审计，管理动作仅记录元数据。
                </p>
                <button
                  type="button"
                  onClick={() => guardNavigation(() => openKbModal("create", "cloud"))}
                  className="mt-4 inline-flex h-10 items-center justify-center rounded-control bg-ink px-4 text-xs font-medium text-paper transition-colors duration-150 hover:bg-accent"
                >
                  创建云端知识库
                </button>
              </div>
              <div className="flex flex-col rounded-card border border-line bg-paper/50 p-4">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-medium text-ink">不随账号转移</h3>
                  <span className="inline-flex items-center gap-1 rounded-control border border-line bg-surface px-2 py-0.5 text-xs text-ink-muted">
                    <LaptopMark className="h-3 w-3" />
                    仅本机
                  </span>
                </div>
                <p className="mt-2 flex-1 text-xs leading-6 text-ink-muted">
                  直接读写你选择的本地文件夹中的 Markdown 文件（兼容 Obsidian 风格）。内容只在本机，不上传服务器、不随账号同步；检索与摘录式问答也在浏览器内完成。
                </p>
                <button
                  type="button"
                  onClick={() => openKbModal("create", "local")}
                  disabled={!isFileSystemAccessSupported()}
                  className="mt-4 inline-flex h-10 items-center justify-center rounded-control border border-ink bg-surface px-4 text-xs font-medium text-ink transition-colors duration-150 hover:bg-ink hover:text-paper disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:bg-surface disabled:hover:text-ink"
                >
                  选择本地文件夹创建
                </button>
                {!isFileSystemAccessSupported() ? (
                  <p className="mt-2 text-xs leading-6 text-warn">
                    当前浏览器不支持本地文件夹访问，请使用桌面版 Chrome / Edge 创建本地知识库。
                  </p>
                ) : null}
              </div>
            </div>
          </div>
        </section>
      ) : (
        <div className="mt-4 grid gap-4 lg:grid-cols-[250px_minmax(0,1fr)]">
          <aside className="min-w-0 rounded-card border border-line bg-surface p-2.5 shadow-card lg:sticky lg:top-4 lg:max-h-[calc(100vh-110px)] lg:overflow-y-auto">
            <div className="flex items-center justify-between gap-2 px-1 pb-1.5">
              <h2 className="text-xs font-medium text-ink-muted">知识库空间</h2>
              <button
                type="button"
                onClick={() => guardNavigation(() => openKbModal("create", "cloud"))}
                aria-label="新建知识库"
                title="新建知识库"
                className="flex h-8 w-8 items-center justify-center rounded-control text-ink-muted transition-colors duration-150 hover:bg-paper hover:text-ink"
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" className="h-3.5 w-3.5" aria-hidden="true">
                  <path d="M8 3v10M3 8h10" />
                </svg>
              </button>
            </div>
            <div className="flex gap-1.5 overflow-x-auto pb-1 lg:flex-col lg:overflow-visible lg:pb-0" role="list" aria-label="知识库列表">
              {bases.map((kb) => {
                const active = kb.id === selectedKbId;
                return (
                  <div
                    key={kb.id}
                    role="listitem"
                    className={`min-w-[190px] shrink-0 rounded-control border transition-colors duration-150 lg:w-full lg:min-w-0 ${
                      active
                        ? "border-ink bg-paper"
                        : "border-transparent hover:border-line hover:bg-paper/60"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => selectBase(kb.id)}
                      aria-current={active ? "true" : undefined}
                      className="block w-full rounded-control px-2.5 py-2 text-left"
                    >
                      <div className="flex items-center gap-2">
                        <span className={kb.mode === "local" ? "text-ink-muted" : "text-accent"}>
                          {kb.mode === "local" ? <LaptopMark /> : <CloudMark />}
                        </span>
                        <span className="min-w-0 flex-1 truncate text-xs font-medium text-ink">{kb.name}</span>
                        <span className="font-mono text-xs text-ink-muted">{kb.note_count}</span>
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-1 pl-5">
                        <span className={`text-[12px] ${kb.mode === "local" ? "text-ink-muted" : "text-accent"}`}>
                          {kb.mode === "local" ? "仅本机文件夹" : "云端 · 随账号"}
                        </span>
                        {kb.mode === "local" && kb.permission !== "granted" ? (
                          <span className="rounded-control bg-warn/10 px-1.5 py-0.5 text-[12px] text-warn">需授权</span>
                        ) : null}
                      </div>
                    </button>
                    {active && kb.mode === "local" && kb.permission !== "granted" ? (
                      <div className="px-2.5 pb-2 pl-7">
                        <button
                          type="button"
                          onClick={(event) => {
                            event.stopPropagation();
                            void authorizeLocal(kb);
                          }}
                          className="inline-flex h-7 items-center rounded-control border border-ink px-2 text-[12px] text-ink transition-colors hover:bg-ink hover:text-paper"
                        >
                          授权文件夹
                        </button>
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>

            {selectedKb ? (
              <>
                <div className="mt-3 border-t border-line px-1 pt-3">
                  <label htmlFor="knowledge-search" className="text-xs font-medium text-ink">
                    搜索当前知识库
                  </label>
                  <div className="relative mt-1.5">
                    <SearchMark />
                    <input
                      id="knowledge-search"
                      value={query}
                      onChange={(event) => setQuery(event.target.value)}
                      placeholder="搜索标题、正文或标签…"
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
                  <div className="mt-2.5 flex flex-wrap gap-1.5">
                    <button
                      type="button"
                      onClick={() => openCreateEditor()}
                      disabled={localLocked}
                      className="inline-flex h-9 flex-1 items-center justify-center gap-1 rounded-control bg-ink px-2.5 text-xs font-medium text-paper transition-colors duration-150 hover:bg-accent disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" className="h-3.5 w-3.5" aria-hidden="true">
                        <path d="M8 3v10M3 8h10" />
                      </svg>
                      新建笔记
                    </button>
                    <button
                      type="button"
                      onClick={openImportModal}
                      disabled={!canImport}
                      className="inline-flex h-9 items-center justify-center rounded-control border border-line px-2.5 text-xs text-ink transition-colors duration-150 hover:border-ink disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      导入
                    </button>
                  </div>
                </div>

                {allTags.length > 0 ? (
                  <div className="mt-3 border-t border-line px-1 pt-3">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-xs font-medium text-ink-muted">标签</h3>
                      {activeTag ? (
                        <button
                          type="button"
                          onClick={() => setActiveTag("")}
                          className="text-[12px] text-accent hover:underline"
                        >
                          清除筛选
                        </button>
                      ) : null}
                    </div>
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
                    {allTags.length > 24 ? (
                      <p className="mt-1 text-[12px] text-ink-muted">仅显示前 24 个标签，可在搜索中按标签名查找。</p>
                    ) : null}
                  </div>
                ) : null}

                <div className="mt-3 border-t border-line px-1 pt-3">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-xs font-medium text-ink-muted">
                      {showSearch ? "搜索结果" : activeTag ? `标签 · ${activeTag}` : "笔记"}
                    </h3>
                    <span className="font-mono text-xs text-ink-muted">
                      {showSearch
                        ? `${visibleSearchItems.length} 条`
                        : `${filteredNotes.length}/${notes.length}`}
                    </span>
                  </div>
                  <div className="mt-1.5">
                    {localLocked ? (
                      <p className="rounded-control bg-paper px-2.5 py-3 text-xs leading-6 text-ink-muted">
                        本地文件夹尚未授权，暂不能读取笔记。请点击上方知识库卡片中的「授权文件夹」。
                      </p>
                    ) : showSearch ? (
                      searchLoading ? (
                        <p className="flex items-center gap-2 px-1 py-3 text-xs text-ink-muted">
                          <span className="h-3 w-3 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden="true" />
                          正在搜索…
                        </p>
                      ) : searchError ? (
                        <p role="alert" className="rounded-control border border-danger/25 bg-danger/5 px-2.5 py-2 text-xs leading-6 text-danger">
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
                              onClick={() => openNote(item.note_id)}
                              className="block w-full rounded-control px-1.5 py-2 text-left transition-colors duration-150 hover:bg-paper"
                            >
                              <div className="flex items-center gap-1.5 text-xs font-medium text-ink">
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
                      <div role="alert" className="rounded-control border border-danger/25 bg-danger/5 px-2.5 py-2 text-xs leading-6 text-danger">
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
                      <div className="rounded-control border border-dashed border-line px-3 py-4 text-center">
                        <p className="text-xs leading-6 text-ink-muted">
                          {activeTag
                            ? `标签 #${activeTag} 下暂时没有笔记。`
                            : "这个知识库还没有笔记。"}
                        </p>
                        {activeTag ? (
                          <button
                            type="button"
                            onClick={() => setActiveTag("")}
                            className="mt-1.5 text-xs text-accent hover:underline"
                          >
                            清除标签筛选
                          </button>
                        ) : (
                          <button
                            type="button"
                            onClick={() => openCreateEditor()}
                            className="mt-2 inline-flex h-8 items-center rounded-control border border-line px-2.5 text-xs text-ink hover:border-ink"
                          >
                            新建第一篇笔记
                          </button>
                        )}
                      </div>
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
              </>
            ) : null}
          </aside>

          <div className="min-w-0 space-y-3">
            {selectedKb ? (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="inline-flex rounded-control border border-line bg-surface p-1" role="tablist" aria-label="知识库视图">
                    {(
                      [
                        { key: "notes", label: "笔记" },
                        { key: "ask", label: "问知识库" },
                        { key: "graph", label: "关系图谱" },
                      ] as { key: WorkspaceView; label: string }[]
                    ).map((tab) => (
                      <button
                        key={tab.key}
                        type="button"
                        role="tab"
                        aria-selected={view === tab.key}
                        onClick={() => changeView(tab.key)}
                        className={`inline-flex h-8 items-center rounded-control px-3 text-xs transition-colors duration-150 ${
                          view === tab.key
                            ? "bg-accent-weak font-medium text-accent"
                            : "text-ink-muted hover:text-ink"
                        }`}
                      >
                        {tab.label}
                      </button>
                    ))}
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <span className="truncate text-xs font-medium text-ink">{selectedKb.name}</span>
                      <KbBadge kb={selectedKb} small />
                    </div>
                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => guardNavigation(() => openKbModal("edit"))}
                        className="inline-flex h-8 items-center rounded-control px-2 text-xs text-ink-muted transition-colors hover:bg-surface hover:text-ink"
                      >
                        重命名
                      </button>
                      <button
                        type="button"
                        onClick={() => guardNavigation(requestDeleteBase)}
                        className="inline-flex h-8 items-center rounded-control px-2 text-xs text-ink-muted transition-colors hover:bg-surface hover:text-danger"
                      >
                        删除知识库
                      </button>
                    </div>
                  </div>
                </div>

                {selectedKb.description ? (
                  <p className="rounded-control border border-line bg-surface px-3 py-2 text-xs leading-6 text-ink-muted">
                    {selectedKb.description}
                  </p>
                ) : null}

                {view === "ask" ? (
                  <KnowledgeAskPanel
                    key={selectedKb.id}
                    kb={selectedKb}
                    userId={userId}
                    notes={notes}
                    llmConfigured={Boolean(meta?.llm_configured)}
                    onOpenNote={(noteId, heading) => openNote(noteId, heading)}
                    onGoNotes={() => changeView("notes")}
                  />
                ) : view === "graph" ? (
                  <section className="rounded-card border border-line bg-surface p-4 shadow-card sm:p-5">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div>
                        <h2 className="font-serif text-xl leading-snug text-ink">关系图谱</h2>
                        <p className="mt-1 max-w-2xl text-xs leading-6 text-ink-muted">
                          每篇笔记是一个节点；在正文里写 <code className="font-mono">[[标题]]</code> 即建立一条有向链接。点击节点可打开笔记，选中后可看到它的直接邻居。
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
                      <KnowledgeGraphView
                        graph={graphData}
                        selectedId={selectedNoteId}
                        onSelect={(noteId) => openNote(noteId)}
                      />
                    </div>
                  </section>
                ) : editor ? (
                  <section className="rounded-card border border-line bg-surface p-4 shadow-card sm:p-5">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div>
                        <h2 className="font-serif text-xl leading-snug text-ink">
                          {editor.mode === "create" ? "新建笔记" : "编辑笔记"}
                        </h2>
                        <p className="mt-0.5 text-xs leading-6 text-ink-muted">
                          {editor.mode === "create"
                            ? "保存后会立即出现在左侧目录；标题相同的笔记不允许重复创建。"
                            : selectedKb.mode === "cloud"
                              ? "保存会生成一个新版本，原内容进入「历史」；若修改了标题，其他笔记里的 [[旧标题]] 链接会自动改写。"
                              : "保存会直接写回本地 Markdown 文件；若修改了标题或文件夹，文件会被重命名/移动，并同步改写其他笔记中的 [[旧标题]] 链接。"}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        {dirty ? <span className="text-xs text-warn">未保存</span> : null}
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
                          className="inline-flex h-9 items-center rounded-control bg-ink px-4 text-xs font-medium text-paper transition-colors duration-150 hover:bg-accent disabled:opacity-40"
                        >
                          {saving ? "保存中…" : "保存笔记"}
                        </button>
                      </div>
                    </div>

                    {editorError ? (
                      <p role="alert" className="mt-3 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger">
                        {editorError}
                      </p>
                    ) : null}

                    <div className="mt-4 grid gap-3 md:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
                      <div>
                        <label htmlFor="knowledge-note-title" className="text-xs font-medium text-ink">
                          标题 <span className="font-normal text-ink-muted">（必填，≤120 字）</span>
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
                      <div className="grid gap-3 sm:grid-cols-2">
                        <div>
                          <label htmlFor="knowledge-note-folder" className="text-xs font-medium text-ink">
                            文件夹
                          </label>
                          <input
                            id="knowledge-note-folder"
                            value={editor.folder}
                            onChange={(event) => updateEditor({ folder: event.target.value })}
                            list="knowledge-folder-options"
                            autoComplete="off"
                            placeholder="根目录（可填：法规/个保法）"
                            className="mt-1.5 h-10 w-full rounded-control border border-line bg-paper px-3 text-xs text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
                          />
                          <datalist id="knowledge-folder-options">
                            {folderOptions.map((folder) => (
                              <option key={folder} value={folder} />
                            ))}
                          </datalist>
                        </div>
                        <div>
                          <label htmlFor="knowledge-note-tags" className="text-xs font-medium text-ink">
                            标签
                          </label>
                          <input
                            id="knowledge-note-tags"
                            value={editor.tags}
                            onChange={(event) => updateEditor({ tags: event.target.value })}
                            autoComplete="off"
                            placeholder="逗号分隔，如：个保法, 评估"
                            className="mt-1.5 h-10 w-full rounded-control border border-line bg-paper px-3 text-xs text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
                          />
                        </div>
                      </div>
                    </div>
                    <div className="mt-3">
                      <label htmlFor="knowledge-note-aliases" className="text-xs font-medium text-ink">
                        别名 <span className="font-normal text-ink-muted">（可选，逗号分隔；[[别名]] 也能链接到本文）</span>
                      </label>
                      <input
                        id="knowledge-note-aliases"
                        value={editor.aliases}
                        onChange={(event) => updateEditor({ aliases: event.target.value })}
                        autoComplete="off"
                        placeholder="如：PIA, 隐私影响评估"
                        className="mt-1.5 h-10 w-full rounded-control border border-line bg-paper px-3 text-xs text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
                      />
                    </div>

                    <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
                      <EditorToolbar onInsert={insertSyntax} />
                      <span className="font-mono text-xs text-ink-muted">
                        {editor.content.length.toLocaleString("zh-CN")} / {MAX_NOTE_CHARS.toLocaleString("zh-CN")} 字
                      </span>
                    </div>

                    <div className="mt-2 grid gap-3 xl:grid-cols-2">
                      <div className="min-w-0">
                        <label htmlFor="knowledge-note-content" className="text-xs font-medium text-ink">
                          Markdown 正文
                        </label>
                        <textarea
                          id="knowledge-note-content"
                          ref={editorTextareaRef}
                          value={editor.content}
                          onChange={(event) => updateEditor({ content: event.target.value })}
                          onKeyDown={(event) => {
                            if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "s") {
                              event.preventDefault();
                              void saveEditor();
                            }
                          }}
                          spellCheck={false}
                          placeholder={"# 小节标题\n\n在这里写下你的笔记。使用 [[另一篇笔记]] 建立双向链接，支持 Markdown 标题、列表、表格与代码块。"}
                          className="mt-1.5 min-h-[440px] w-full resize-y rounded-control border border-line bg-paper px-3 py-2.5 text-sm leading-7 text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
                        />
                      </div>
                      <div className="min-w-0">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-medium text-ink">预览</span>
                          <span className="text-[12px] text-ink-muted">Ctrl / ⌘ + S 保存</span>
                        </div>
                        <div className="mt-1.5 max-h-[560px] min-h-[440px] overflow-y-auto rounded-control border border-line bg-paper/50 px-3.5 py-2.5">
                          <KnowledgeMarkdown
                            content={editor.content}
                            idPrefix="editor-preview-heading"
                            isWikiLinkResolved={isWikiLinkResolved}
                          />
                        </div>
                      </div>
                    </div>
                  </section>
                ) : localLocked && selectedKb ? (
                  <section className="rounded-card border border-line bg-surface p-5 shadow-card sm:p-6">
                    <div className="flex items-start gap-2">
                      <span className="mt-0.5 text-warn">
                        <LaptopMark className="h-4 w-4" />
                      </span>
                      <div className="min-w-0">
                        <h2 className="font-serif text-xl text-ink">本地知识库需要重新授权文件夹</h2>
                        <p className="mt-1 max-w-2xl text-sm leading-7 text-ink-muted">
                          「{selectedKb.name}」绑定的是本机文件夹{" "}
                          <span className="font-mono text-ink">{selectedKb.folder_name || "（未知）"}</span>
                          。浏览器出于安全考虑，在重新打开页面后需要你再次确认读写权限；授权后即可继续浏览与编辑，内容仍只留在本机、不会上传。
                        </p>
                        <div className="mt-4 flex flex-wrap gap-2">
                          <button
                            type="button"
                            onClick={() => void authorizeLocal(selectedKb)}
                            className="inline-flex h-10 items-center rounded-control bg-ink px-4 text-xs font-medium text-paper transition-colors duration-150 hover:bg-accent"
                          >
                            重新授权文件夹
                          </button>
                          <button
                            type="button"
                            onClick={() => void rebindLocalFolder(selectedKb)}
                            className="inline-flex h-10 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
                          >
                            重新选择文件夹
                          </button>
                        </div>
                      </div>
                    </div>
                  </section>
                ) : notesLoading && !noteDetail ? (
                  <section className="flex items-center gap-2 rounded-card border border-line bg-surface px-4 py-10 text-xs text-ink-muted shadow-card">
                    <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden="true" />
                    正在加载当前知识库的笔记…
                  </section>
                ) : noteError ? (
                  <section className="rounded-card border border-danger/25 bg-danger/5 p-5">
                    <h2 className="text-sm font-medium text-danger">笔记加载失败</h2>
                    <p className="mt-1 text-xs leading-6 text-danger">{noteError}</p>
                    <button
                      type="button"
                      onClick={bumpDetail}
                      className="mt-3 inline-flex h-9 items-center rounded-control border border-danger/30 px-3 text-xs text-danger transition-colors hover:bg-danger hover:text-paper"
                    >
                      重新加载
                    </button>
                  </section>
                ) : noteDetail ? (
                  <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_240px]">
                    <article className="min-w-0 rounded-card border border-line bg-surface p-4 shadow-card sm:p-5">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-1.5 text-xs text-ink-muted">
                            <span>{noteFolderLabel(noteDetail.folder)}</span>
                            <span aria-hidden="true">·</span>
                            <span>更新于 {formatShortTime(noteDetail.updated_at)}</span>
                            <span aria-hidden="true">·</span>
                            <span className="font-mono">{noteDetail.char_count.toLocaleString("zh-CN")} 字</span>
                          </div>
                          <h2 className="mt-1 break-words font-serif text-2xl leading-snug text-ink">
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
                            className="inline-flex h-9 items-center gap-1.5 rounded-control bg-ink px-3 text-xs font-medium text-paper transition-colors duration-150 hover:bg-accent"
                          >
                            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
                              <path d="M11.5 2.8l1.7 1.7-7.8 7.8-2.3.6.6-2.3z" />
                            </svg>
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
                          {selectedKb.mode === "cloud" ? (
                            <button
                              type="button"
                              onClick={() => void openHistory()}
                              className="inline-flex h-9 items-center rounded-control border border-line px-2.5 text-xs text-ink transition-colors duration-150 hover:border-ink"
                            >
                              历史
                            </button>
                          ) : null}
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
                      {selectedKb.mode === "local" ? (
                        <p className="mt-4 border-t border-line pt-2.5 text-xs leading-6 text-ink-muted">
                          本地文件：<span className="font-mono">{noteDetail.id}</span> · 只保存在你选择的文件夹；历史版本由文件夹的版本管理（如 Git）负责。
                        </p>
                      ) : null}
                    </article>

                    <aside className="min-w-0 space-y-3 xl:sticky xl:top-4 xl:self-start">
                      <div className="rounded-card border border-line bg-surface p-3 shadow-card">
                        <h3 className="text-xs font-medium text-ink-muted">大纲</h3>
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
                      <div className="rounded-card border border-line bg-surface p-3 shadow-card">
                        <div className="flex items-center justify-between gap-2">
                          <h3 className="text-xs font-medium text-ink-muted">反向链接</h3>
                          <span className="font-mono text-xs text-ink-muted">{noteDetail.backlinks.length}</span>
                        </div>
                        {noteDetail.backlinks.length === 0 ? (
                          <p className="mt-1.5 text-xs leading-6 text-ink-muted">
                            还没有其他笔记链接到这里。在别的笔记正文里写 <code className="font-mono">[[{noteDetail.title}]]</code> 即可建立双向链接。
                          </p>
                        ) : (
                          <div className="mt-1.5 space-y-1.5">
                            {noteDetail.backlinks.map((backlink) => (
                              <button
                                key={backlink.note_id}
                                type="button"
                                onClick={() => openNote(backlink.note_id)}
                                className="block w-full rounded-control border border-line bg-paper/60 px-2.5 py-2 text-left transition-colors hover:border-ink"
                              >
                                <div className="flex items-center gap-1.5 text-xs font-medium text-ink">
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
                      {selectedKb.mode === "local" ? (
                        <div className="rounded-card border border-line bg-surface p-3 shadow-card">
                          <h3 className="text-xs font-medium text-ink-muted">存储位置</h3>
                          <p className="mt-1.5 text-xs leading-6 text-ink-muted">
                            文件夹：<span className="break-all font-mono text-ink">{selectedKb.folder_name || "本机文件夹"}</span>
                          </p>
                          <p className="mt-1 text-xs leading-6 text-ink-muted">
                            内容只存在你的本机文件夹，不随账号同步、不上传服务器。
                          </p>
                        </div>
                      ) : (
                        <div className="rounded-card border border-line bg-surface p-3 shadow-card">
                          <h3 className="text-xs font-medium text-ink-muted">存储方式</h3>
                          <p className="mt-1.5 text-xs leading-6 text-ink-muted">
                            随账号转移：云端按当前账号隔离保存；只要登录同一账号，在任何设备都能看到这个知识库。
                          </p>
                        </div>
                      )}
                    </aside>
                  </div>
                ) : (
                  <section className="rounded-card border border-line bg-surface p-5 text-center shadow-card sm:p-8">
                    <h2 className="font-serif text-xl text-ink">
                      {activeTag ? `标签 #${activeTag} 下还没有笔记` : "这个知识库还没有笔记"}
                    </h2>
                    <p className="mx-auto mt-1 max-w-lg text-sm leading-7 text-ink-muted">
                      {selectedKb.mode === "local"
                        ? "可以新建一篇 Markdown 笔记，或把已有 .md 文件导入到这个本地文件夹；也可以直接把已有 Obsidian 文件夹作为知识库重新绑定。"
                        : "新建一篇 Markdown 笔记，或导入已有的 .md 文件；之后可以在「问知识库」中基于这些内容检索与提问。"}
                    </p>
                    <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
                      <button
                        type="button"
                        onClick={() => openCreateEditor()}
                        className="inline-flex h-10 items-center rounded-control bg-ink px-4 text-xs font-medium text-paper transition-colors duration-150 hover:bg-accent"
                      >
                        新建第一篇笔记
                      </button>
                      <button
                        type="button"
                        onClick={openImportModal}
                        className="inline-flex h-10 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
                      >
                        导入 Markdown
                      </button>
                      {selectedKb.mode === "local" ? (
                        <button
                          type="button"
                          onClick={() => void rebindLocalFolder(selectedKb)}
                          className="inline-flex h-10 items-center rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
                        >
                          重新选择文件夹
                        </button>
                      ) : null}
                    </div>
                  </section>
                )}
              </>
            ) : null}
          </div>
        </div>
      )}

      {kbModal ? (
        <ModalShell
          title={kbModal.mode === "create" ? "新建知识库" : "知识库设置"}
          subtitle={
            kbModal.mode === "create"
              ? "选择存储方式：随账号转移，或不随账号转移、仅保存在本机文件夹。"
              : "修改名称与说明不会改变已选定的存储方式。"
          }
          onClose={() => (kbModal.busy ? undefined : setKbModal(null))}
        >
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void submitKbModal();
            }}
          >
            <label htmlFor="knowledge-kb-name" className="text-xs font-medium text-ink">
              名称 <span className="font-normal text-ink-muted">（必填，≤60 字）</span>
            </label>
            <input
              id="knowledge-kb-name"
              value={kbModal.name}
              onChange={(event) => patchKbModal({ name: event.target.value })}
              maxLength={60}
              autoFocus
              autoComplete="off"
              placeholder="例如：合规工作笔记"
              className="mt-1.5 h-10 w-full rounded-control border border-line bg-paper px-3 text-sm text-ink outline-none transition-colors placeholder:text-ink-muted focus:border-ink"
            />
            <label htmlFor="knowledge-kb-description" className="mt-3 block text-xs font-medium text-ink">
              说明 <span className="font-normal text-ink-muted">（可选，≤200 字）</span>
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

            {kbModal.mode === "create" ? (
              <fieldset className="mt-4">
                <legend className="text-xs font-medium text-ink">存储方式</legend>
                <div className="mt-1.5 grid gap-2 sm:grid-cols-2">
                  <label
                    className={`flex cursor-pointer flex-col rounded-control border p-3 transition-colors ${
                      kbModal.storage === "cloud"
                        ? "border-accent bg-accent-weak/50"
                        : "border-line hover:border-ink"
                    }`}
                  >
                    <span className="flex items-center gap-2">
                      <input
                        type="radio"
                        name="knowledge-storage"
                        checked={kbModal.storage === "cloud"}
                        onChange={() => patchKbModal({ storage: "cloud" })}
                        className="accent-[var(--accent)]"
                      />
                      <span className="flex items-center gap-1.5 text-xs font-medium text-ink">
                        <CloudMark className="h-3.5 w-3.5 text-accent" />
                        随账号转移
                      </span>
                    </span>
                    <span className="mt-1.5 pl-5 text-xs leading-6 text-ink-muted">
                      存在云端，登录账号即可跨设备浏览；按当前账号隔离。
                    </span>
                  </label>
                  <label
                    className={`flex cursor-pointer flex-col rounded-control border p-3 transition-colors ${
                      kbModal.storage === "local"
                        ? "border-ink bg-paper"
                        : "border-line hover:border-ink"
                    } ${!isFileSystemAccessSupported() ? "cursor-not-allowed opacity-60" : ""}`}
                  >
                    <span className="flex items-center gap-2">
                      <input
                        type="radio"
                        name="knowledge-storage"
                        checked={kbModal.storage === "local"}
                        disabled={!isFileSystemAccessSupported()}
                        onChange={() => patchKbModal({ storage: "local" })}
                        className="accent-[var(--accent)]"
                      />
                      <span className="flex items-center gap-1.5 text-xs font-medium text-ink">
                        <LaptopMark className="h-3.5 w-3.5" />
                        不随账号转移
                      </span>
                    </span>
                    <span className="mt-1.5 pl-5 text-xs leading-6 text-ink-muted">
                      选择本机文件夹，直接读写其中的 Markdown 文件；内容不上传、不随账号同步。
                    </span>
                  </label>
                </div>
                {kbModal.storage === "local" ? (
                  <p className="mt-2 rounded-control border border-line bg-paper px-3 py-2 text-xs leading-6 text-ink-muted">
                    点击下方按钮后会打开系统文件夹选择器。建议选择空文件夹或已有 Markdown / Obsidian 笔记文件夹；同名文件会跳过，不会覆盖。
                    {!isFileSystemAccessSupported()
                      ? " 当前浏览器不支持本地文件夹访问，请使用桌面版 Chrome / Edge。"
                      : ""}
                  </p>
                ) : null}
              </fieldset>
            ) : null}

            {kbModal.error ? (
              <p role="alert" className="mt-3 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger">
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
                className="inline-flex h-10 items-center rounded-control bg-ink px-4 text-xs font-medium text-paper transition-colors duration-150 hover:bg-accent disabled:opacity-40"
              >
                {kbModal.busy
                  ? "处理中…"
                  : kbModal.mode === "edit"
                    ? "保存设置"
                    : kbModal.storage === "local"
                      ? "选择文件夹并创建"
                      : "创建知识库"}
              </button>
            </div>
          </form>
        </ModalShell>
      ) : null}

      {importOpen && selectedKb ? (
        <ModalShell
          title="导入 Markdown 笔记"
          subtitle={`导入到「${selectedKb.name}」；支持 .md / .markdown / .txt，保留 frontmatter 中的标签、别名与相对文件夹。`}
          onClose={() => (importBusy ? undefined : setImportOpen(false))}
        >
          <div className="rounded-control border border-line bg-paper px-3 py-2.5 text-xs leading-6 text-ink-muted">
            {selectedKb.mode === "cloud"
              ? "文件内容会发送到云端并存入当前账号的知识库；单次最多 100 篇、单文件不超过 1 MB。"
              : "文件会直接写入你选择的本地文件夹；单次最多 100 篇、单文件不超过 1 MB。内容不会上传服务器。"}
            同名笔记默认跳过，不覆盖已有内容。
          </div>
          <label className="mt-3 flex items-center gap-2 text-xs text-ink">
            <input
              type="checkbox"
              checked={importOverwrite}
              onChange={(event) => setImportOverwrite(event.target.checked)}
              className="h-3.5 w-3.5 accent-[var(--accent)]"
            />
            同名时覆盖已有笔记（云端会生成新历史版本）
          </label>
          <div className="mt-3 flex flex-wrap gap-2">
            <button
              type="button"
              disabled={importBusy}
              onClick={() => fileInputRef.current?.click()}
              className="inline-flex h-10 items-center rounded-control border border-ink bg-surface px-3 text-xs font-medium text-ink transition-colors hover:bg-ink hover:text-paper disabled:opacity-40"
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
            ref={fileInputRef}
            type="file"
            multiple
            accept=".md,.markdown,.txt,text/markdown,text/plain"
            className="hidden"
            aria-label="选择 Markdown 文件"
            onChange={(event: ChangeEvent<HTMLInputElement>) => void handleImportFiles(event.target.files, false)}
          />
          <input
            ref={folderInputRef}
            type="file"
            multiple
            className="hidden"
            aria-label="选择 Markdown 文件夹"
            onChange={(event: ChangeEvent<HTMLInputElement>) => void handleImportFiles(event.target.files, true)}
          />
          {importError ? (
            <p role="alert" className="mt-3 rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger">
              {importError}
            </p>
          ) : null}
          {importResult ? (
            <div className="mt-3 rounded-control border border-line bg-paper px-3 py-3">
              <p className="text-xs leading-6 text-ink">
                已导入 <span className="font-mono font-medium text-ok">{importResult.created_count}</span> 篇，跳过{" "}
                <span className="font-mono font-medium text-warn">{importResult.skipped_count}</span> 篇（共{" "}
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

      {historyOpen && selectedKb && noteDetail ? (
        <ModalShell
          title={`版本历史 · ${noteDetail.title}`}
          subtitle="每次保存（或恢复历史版本）都会先把当前版本记入历史；每篇笔记最多保留最近 50 条。"
          onClose={() => {
            setHistoryOpen(false);
            setRevisionPreview(null);
            setRevisionsError("");
          }}
          wide
        >
          {revisionsLoading ? (
            <div className="flex items-center gap-2 py-6 text-xs text-ink-muted">
              <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-line border-t-accent" aria-hidden="true" />
              正在读取历史版本…
            </div>
          ) : revisionsError ? (
            <p role="alert" className="rounded-control border border-danger/25 bg-danger/5 px-3 py-2 text-xs leading-6 text-danger">
              {revisionsError}
            </p>
          ) : revisions.length === 0 ? (
            <div className="rounded-control border border-dashed border-line px-4 py-6 text-center">
              <p className="text-sm text-ink">还没有历史版本。</p>
              <p className="mt-1 text-xs leading-6 text-ink-muted">
                这篇笔记只保存过一次；再次编辑并保存后，当前内容会自动记入历史。
              </p>
            </div>
          ) : (
            <div className="space-y-2">
              {revisions.map((revision) => (
                <div key={revision.id} className="rounded-control border border-line bg-paper/40 px-3 py-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-mono text-xs font-medium text-ink">v{revision.version}</span>
                        <span className="text-xs text-ink-muted">{formatTime(revision.saved_at)}</span>
                        <span className="text-xs text-ink-muted">· {revision.saved_by || "—"}</span>
                      </div>
                      <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[12px] text-ink-muted">
                        <span className="max-w-[24rem] truncate">标题：{revision.title}</span>
                        <span className="font-mono">· {revision.char_count} 字</span>
                        {revision.tags.length > 0 ? <span>· #{revision.tags.join(" #")}</span> : null}
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => void previewRevision(revision)}
                        disabled={revisionBusyId === revision.id}
                        className="inline-flex h-8 items-center rounded-control border border-line bg-surface px-2.5 text-xs text-ink transition-colors hover:border-ink disabled:opacity-40"
                      >
                        {revisionBusyId === revision.id ? "读取中…" : revisionPreview?.id === revision.id ? "已预览" : "查看"}
                      </button>
                      <button
                        type="button"
                        onClick={() => requestRestoreRevision(revision)}
                        className="inline-flex h-8 items-center rounded-control border border-line bg-surface px-2.5 text-xs text-ink transition-colors hover:border-ink"
                      >
                        恢复此版本
                      </button>
                    </div>
                  </div>
                  {revisionPreview?.id === revision.id ? (
                    <div className="mt-2.5 max-h-[300px] overflow-y-auto rounded-control border border-line bg-surface px-3.5 py-2.5">
                      <KnowledgeMarkdown content={revisionPreview.content} idPrefix="revision-preview-heading" />
                    </div>
                  ) : null}
                </div>
              ))}
            </div>
          )}
        </ModalShell>
      ) : null}

      {confirmState ? <ConfirmDialog state={confirmState} onClose={() => setConfirmState(null)} /> : null}

      {toast ? (
        <div
          role="status"
          className="fixed bottom-6 right-6 z-50 max-w-[calc(100vw-2rem)] rounded-control bg-ink px-3.5 py-2.5 text-xs text-paper shadow-card"
        >
          {toast}
        </div>
      ) : null}
    </div>
  );
}
