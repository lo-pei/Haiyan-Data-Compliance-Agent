// 文档库与个性化（CR-364）：对话历史本地存储、文件类型归类、文件类型配色（可在个性化中修改）

export type DocKind = "word" | "pdf" | "sheet" | "md" | "chat" | "other";

export type DocColors = {
  word: string;
  pdf: string;
  sheet: string;
  md: string;
};

/** 默认配色：Word 蓝 / PDF 红 / 表格 绿 / Markdown 紫 */
export const DEFAULT_DOC_COLORS: DocColors = {
  word: "#2563eb",
  pdf: "#dc2626",
  sheet: "#16a34a",
  md: "#7c3aed",
};

const DOC_COLORS_KEY = "idca.docColors";
const CHAT_SESSIONS_KEY = "idca.chatSessions";
const MAX_CHAT_SESSIONS = 20;

export function loadDocColors(): DocColors {
  try {
    const raw = window.localStorage.getItem(DOC_COLORS_KEY);
    if (!raw) return { ...DEFAULT_DOC_COLORS };
    const parsed = JSON.parse(raw) as Partial<DocColors>;
    return {
      word: typeof parsed.word === "string" ? parsed.word : DEFAULT_DOC_COLORS.word,
      pdf: typeof parsed.pdf === "string" ? parsed.pdf : DEFAULT_DOC_COLORS.pdf,
      sheet: typeof parsed.sheet === "string" ? parsed.sheet : DEFAULT_DOC_COLORS.sheet,
      md: typeof parsed.md === "string" ? parsed.md : DEFAULT_DOC_COLORS.md,
    };
  } catch {
    return { ...DEFAULT_DOC_COLORS };
  }
}

export function saveDocColors(colors: DocColors): void {
  try {
    window.localStorage.setItem(DOC_COLORS_KEY, JSON.stringify(colors));
    window.dispatchEvent(new CustomEvent("idca:doc-colors-updated"));
  } catch {
    // 本机存储不可用时忽略
  }
}

/** 按扩展名归类：doc/docx/wps→Word，pdf→PDF，xls/xlsx/csv/et→表格，md/markdown→Markdown */
export function docKindByFilename(filename: string): DocKind {
  const lower = (filename || "").toLowerCase();
  if (/\.(docx?|wps)$/.test(lower)) return "word";
  if (/\.pdf$/.test(lower)) return "pdf";
  if (/\.(xlsx?|csv|et)$/.test(lower)) return "sheet";
  if (/\.(md|markdown)$/.test(lower)) return "md";
  return "other";
}

export type StoredMessage = {
  id: number;
  role: "user" | "assistant";
  text: string;
  reply?: unknown;
};

export type ChatSession = {
  id: string;
  title: string;
  updatedAt: number;
  messages: StoredMessage[];
};

export function loadChatSessions(): ChatSession[] {
  try {
    const raw = window.localStorage.getItem(CHAT_SESSIONS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is ChatSession =>
        Boolean(item) &&
        typeof (item as ChatSession).id === "string" &&
        Array.isArray((item as ChatSession).messages),
    );
  } catch {
    return [];
  }
}

/** 新建或更新一个对话会话（按 updatedAt 倒序，最多保留 20 条） */
export function upsertChatSession(session: ChatSession): void {
  try {
    const others = loadChatSessions().filter((item) => item.id !== session.id);
    const next = [session, ...others]
      .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0))
      .slice(0, MAX_CHAT_SESSIONS);
    window.localStorage.setItem(CHAT_SESSIONS_KEY, JSON.stringify(next));
  } catch {
    // 本机存储不可用时忽略
  }
}