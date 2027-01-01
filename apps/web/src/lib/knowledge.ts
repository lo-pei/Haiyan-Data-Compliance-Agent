// 知识库前端基础库（CR-20261222-383）：共享类型 + 纯函数。
// 覆盖：标题/目录校验、frontmatter、Markdown 导入、[[wikilink]] 解析/改写、反链、摘要/大纲、
// 标题感知分块、本地检索/摘录式问答、确定性力导向图谱布局。
// 本文件不依赖 React / DOM，可同时在浏览器与 Node 中运行；不发起任何网络请求。

/* -------------------------------------------------------------------------- */
/*                                  类型                                       */
/* -------------------------------------------------------------------------- */

export type KnowledgeMode = "cloud" | "local";
export type KnowledgePermission = "granted" | "prompt" | "denied" | "unavailable";

export type KnowledgeBase = {
  id: string;
  name: string;
  description: string;
  mode: KnowledgeMode;
  note_count: number;
  char_count: number;
  created_at: string;
  updated_at: string;
  folder_name?: string;
  permission?: KnowledgePermission;
};

export type KnowledgeLink = { title: string; target_id: string | null };

export type KnowledgeNoteSummary = {
  id: string;
  kb_id: string;
  title: string;
  folder: string;
  tags: string[];
  aliases: string[];
  excerpt: string;
  char_count: number;
  publish_date?: string;
  effective_date?: string;
  links: KnowledgeLink[];
  created_at: string;
  updated_at: string;
  version: number;
};

export type KnowledgeBacklink = { note_id: string; title: string; context: string };

export type KnowledgeNoteDetail = KnowledgeNoteSummary & {
  content: string;
  extra_frontmatter: string;
  backlinks: KnowledgeBacklink[];
};

export type KnowledgeNoteInput = {
  title: string;
  folder?: string;
  content?: string;
  tags?: string[];
  aliases?: string[];
  extra_frontmatter?: string;
  expected_version?: number;
};

export type KnowledgeRevisionSummary = {
  id: string;
  note_id: string;
  version: number;
  title: string;
  tags: string[];
  saved_by: string;
  saved_at: string;
  char_count: number;
};

export type KnowledgeRevisionDetail = KnowledgeRevisionSummary & {
  folder: string;
  content: string;
  aliases: string[];
  extra_frontmatter: string;
};

export type KnowledgeSearchItem = {
  note_id: string;
  title: string;
  folder: string;
  tags: string[];
  snippet: string;
  score: number;
  match_type?: "title" | "tag" | "body" | string;
};

export type KnowledgeSearchResult = {
  query: string;
  items: KnowledgeSearchItem[];
  total: number;
};

export type KnowledgeCitation = {
  index: number;
  note_id: string;
  note_title: string;
  folder: string;
  heading: string;
  quote: string;
  score: number;
  chunk_index: number;
};

export type KnowledgeAskResult = {
  question: string;
  status: "answered" | "insufficient";
  answer: string;
  engine: "llm" | "extractive" | "local-extractive";
  model: string;
  prompt_version: string;
  citations: KnowledgeCitation[];
  retrieved_count: number;
  degraded_reason: string;
  /** 每次成功问答自动保存到当前账号的问答记录 id；旧响应 / mock 可能不带。 */
  record_id?: string;
};

/* ------------------------------ 问答历史与引用快照 ------------------------------ */

/** 详情总体对比状态：全部引用一致 / 有变化或缺失 / 无引用可对比。 */
export type KnowledgeQaComparisonStatus = "same" | "changed" | "no_citations";

/** 单条引用快照与当前笔记的对比状态。 */
export type KnowledgeQaCitationStatus = "same" | "changed" | "note_missing" | "base_missing";

/** `changes` 键：正文 / 标题 / 目录 / 标题层级 / 原句未在当前笔记中逐字出现。 */
export type KnowledgeQaCitationChange = "content" | "title" | "folder" | "heading" | "quote";

/** 引用对应的当前笔记侧信息（由后端对比得出；缺失 / 不可用时 `available=false`）。 */
export type KnowledgeQaCitationCurrent = {
  available: boolean;
  note_title: string;
  folder: string;
  note_sha256: string;
  note_char_count: number;
  quote_present: boolean | null;
  message: string;
};

/**
 * 保存的引用快照：`note_title/folder/heading/quote/note_sha256` 始终是问答时的值，
 * 不会被当前笔记覆盖；`status/changes/current` 才是与当前笔记的对比结果。
 */
export type KnowledgeQaCitation = KnowledgeCitation & {
  note_sha256: string;
  note_char_count: number;
  status: KnowledgeQaCitationStatus;
  changes: KnowledgeQaCitationChange[];
  current: KnowledgeQaCitationCurrent;
};

/** GET /knowledge/workspace/qa-records 的列表项（仅当前账号；created_at desc）。 */
export type KnowledgeQaRecordSummary = {
  id: string;
  base_id: string;
  base_name: string;
  question: string;
  status: "answered" | "insufficient";
  engine: string;
  model: string;
  prompt_version: string;
  degraded_reason: string;
  retrieved_count: number;
  top_k: number;
  citation_count: number;
  created_at: string;
};

/** GET /knowledge/workspace/qa-records/{record_id} 的详情：保存的问答 + 引用快照对比。 */
export type KnowledgeQaRecordDetail = KnowledgeQaRecordSummary & {
  answer: string;
  citations: KnowledgeQaCitation[];
  changed_count: number;
  missing_count: number;
  comparison_status: KnowledgeQaComparisonStatus;
  comparison_message: string;
};

export type KnowledgeQaRecordList = {
  items: KnowledgeQaRecordSummary[];
  total: number;
};

export type KnowledgeQaDeleteResult = { deleted: boolean; record_id: string };

export type KnowledgeMeta = {
  llm_configured: boolean;
  rag_prompt_version: string;
  max_bases_per_user: number;
  max_notes_per_kb: number;
  max_note_chars: number;
  max_import_notes: number;
};

export type KnowledgeImportItem = {
  title: string;
  folder?: string;
  content?: string;
  tags?: string[];
  aliases?: string[];
  extra_frontmatter?: string;
};

export type KnowledgeImportResult = {
  created: KnowledgeNoteSummary[];
  skipped: { title: string; reason: string }[];
  total: number;
  created_count: number;
  skipped_count: number;
};

export type KnowledgeHeading = { level: number; text: string; index: number };

export type KnowledgeGraphNode = {
  id: string;
  title: string;
  folder: string;
  tags: string[];
  degree: number;
  x: number;
  y: number;
  group: number;
};

export type KnowledgeGraphEdge = { source: string; target: string };
export type KnowledgeGraph = { nodes: KnowledgeGraphNode[]; edges: KnowledgeGraphEdge[] };

/** 本地 RAG / 检索使用的分块；`content` 恒为原文 `content.slice(char_start, char_end)` 的连续子串。 */
export type KnowledgeChunk = {
  note_id?: string;
  note_title?: string;
  folder?: string;
  chunk_index: number;
  heading: string;
  content: string;
  char_start: number;
  char_end: number;
  /** 检索时可选传入的标签（`chunkMarkdown` 不产出；`buildLocalAskResult` 会附带）。 */
  tags?: string[];
};

export type KnowledgeValidationResult = { ok: boolean; value?: string; error?: string };

export type KnowledgeParsedFrontmatter = {
  title?: string;
  tags: string[];
  aliases: string[];
  extraFrontmatter: string;
  content: string;
};

export type KnowledgeImportFile = { name: string; webkitRelativePath?: string; text: string };

export type KnowledgeWikiLinkOccurrence = {
  /** `[[` 的起始下标 */
  start: number;
  /** `]]` 之后的下标 */
  end: number;
  /** `[[...]]` 之间的原始文本 */
  raw: string;
  /** 去掉 `#heading` 与 `|alias` 后的目标标题（已 trim） */
  target: string;
  heading: string;
  alias: string;
  /** 目标标题在原文中的起止下标（用于仅替换标题、保留外围空白） */
  targetStart: number;
  targetEnd: number;
};

/** `searchKnowledgeNotes` 可接受的笔记形态（完整 summary 或本地扫描结果均可）。 */
export type KnowledgeSearchNote = {
  id: string;
  title: string;
  folder?: string;
  tags?: string[];
  aliases?: string[];
  content?: string;
  excerpt?: string;
};

export type KnowledgeSearchInput = KnowledgeSearchNote[] | { notes: KnowledgeSearchNote[] };

/** `buildLocalAskResult` 需要的笔记字段。 */
export type KnowledgeAskNote = {
  id: string;
  title: string;
  folder?: string;
  tags?: string[];
  content: string;
};

/** `buildKnowledgeGraph` 需要的笔记字段（`KnowledgeNoteSummary` 可直接传入）。 */
export type KnowledgeGraphNote = Pick<
  KnowledgeNoteSummary,
  "id" | "title" | "aliases" | "folder" | "tags" | "links"
>;

/* -------------------------------------------------------------------------- */
/*                                  常量                                       */
/* -------------------------------------------------------------------------- */

export const MAX_TITLE_CHARS = 120;
export const MAX_FOLDER_CHARS = 200;
export const MAX_TAGS = 20;
export const MAX_TAG_CHARS = 40;
export const MAX_ALIASES = 10;
export const MAX_ALIAS_CHARS = 80;
export const MAX_NOTE_CHARS = 200000;
export const CHUNK_TARGET_CHARS = 500;
export const CHUNK_MAX_CHARS = 800;
export const CHUNK_OVERLAP_CHARS = 75;
export const LOCAL_ID_PREFIX = "local:";

/** 以下为增补常量（与后端/本地适配层约定共用） */
export const MAX_FOLDER_SEGMENT_CHARS = 60;
export const MAX_FOLDER_DEPTH = 6;
export const MAX_LOCAL_BASES = 50;
export const MAX_LOCAL_NOTES = 1000;
export const MAX_IMPORT_NOTES = 100;
export const MAX_SCAN_FILES = 1000;
export const MAX_SCAN_DEPTH = 8;
export const MAX_SCAN_FILE_BYTES = 1_000_000;
export const MAX_QUESTION_CHARS = 1000;
export const MAX_BASE_NAME_CHARS = 60;
export const MAX_BASE_DESCRIPTION_CHARS = 500;
export const MAX_CHUNK_HEADING_CHARS = 300;

export const LOCAL_ASK_ENGINE = "local-extractive";
export const LOCAL_ASK_PROMPT_VERSION = "local-rag-v1";
export const LOCAL_ASK_HEADER =
  "以下为本地知识库中与问题最相关的原文摘录（仅本机检索，未上传内容、未调用模型生成结论）：";
export const LOCAL_ASK_INSUFFICIENT_ANSWER = "知识库中没有找到与该问题相关的内容，暂不能回答。";
export const LOCAL_ASK_DEGRADED_REASON = "本地知识库仅在本机检索，不调用云端模型";

/* -------------------------------------------------------------------------- */
/*                                 小工具                                      */
/* -------------------------------------------------------------------------- */

function asString(value: unknown): string {
  if (value === undefined || value === null) return "";
  return typeof value === "string" ? value : String(value);
}

function stripBom(text: string): string {
  return text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
}

function fold(value: unknown): string {
  return asString(value).trim().toLocaleLowerCase();
}

function round4(value: number): number {
  return Math.round((value + Number.EPSILON) * 10000) / 10000;
}

function isHighSurrogate(code: number): boolean {
  return code >= 0xd800 && code <= 0xdbff;
}

function isLowSurrogate(code: number): boolean {
  return code >= 0xdc00 && code <= 0xdfff;
}

/* -------------------------------------------------------------------------- */
/*                         标题 / 目录 / 路径 校验与规范化                       */
/* -------------------------------------------------------------------------- */

/** 标题规范化：trim，并去掉末尾连续的点与空白（保留中文与内部空格）。 */
export function normalizeTitle(raw: unknown): string {
  return asString(raw).trim().replace(/[.\s]+$/u, "");
}

/** 校验标题：1–120 字，禁止控制字符与 `/ \ : * ? " < > |`，禁止 `.` / `..`，末尾点/空格规范化后判空。 */
export function validateTitle(raw: unknown): KnowledgeValidationResult {
  const input = asString(raw);
  if (/[\u0000-\u001f\u007f]/.test(input)) return { ok: false, error: "标题不能包含控制字符或换行" };
  const value = normalizeTitle(input);
  if (!value) return { ok: false, error: "标题不能为空" };
  if (value === "." || value === "..") return { ok: false, error: "标题不能为 . 或 .." };
  if (/[\\/:*?"<>|]/.test(value)) {
    return { ok: false, error: '标题不能包含 / \\ : * ? " < > | 等字符' };
  }
  if (value.length > MAX_TITLE_CHARS) {
    return { ok: false, error: `标题不能超过 ${MAX_TITLE_CHARS} 个字符` };
  }
  return { ok: true, value };
}

/** 宽松规范化目录：`\`→`/`、去首尾空白与斜杠、压缩空段。不做合法性校验（保留 `..` 供 validateFolder 拒绝）。 */
export function normalizeFolderPath(raw: unknown): string {
  return asString(raw)
    .replace(/\\/g, "/")
    .trim()
    .split("/")
    .map((segment) => segment.trim())
    .filter((segment) => segment.length > 0)
    .join("/");
}

/**
 * 校验文件夹：`\`→`/`，压缩并去首尾 `/`；每段 ≤60 字、深度 ≤6、总长 ≤200；
 * 禁止 `.` / `..`、`: * ? " < > |` 与控制字符；空字符串表示根目录。
 */
export function validateFolder(raw: unknown): KnowledgeValidationResult {
  const segments = normalizeFolderPath(raw).split("/").filter(Boolean);
  if (segments.length === 0) return { ok: true, value: "" };
  if (segments.length > MAX_FOLDER_DEPTH) {
    return { ok: false, error: `文件夹层级不能超过 ${MAX_FOLDER_DEPTH} 层` };
  }
  for (const segment of segments) {
    if (segment === "." || segment === "..") return { ok: false, error: "文件夹名称不能为 . 或 .." };
    if (/[\u0000-\u001f\u007f]/.test(segment)) return { ok: false, error: "文件夹名称不能包含控制字符" };
    if (/[:*?"<>|]/.test(segment)) return { ok: false, error: '文件夹名称不能包含 : * ? " < > | 等字符' };
    if (segment.length > MAX_FOLDER_SEGMENT_CHARS) {
      return { ok: false, error: `文件夹名称每段不能超过 ${MAX_FOLDER_SEGMENT_CHARS} 个字符` };
    }
  }
  const value = segments.join("/");
  if (value.length > MAX_FOLDER_CHARS) {
    return { ok: false, error: `文件夹路径不能超过 ${MAX_FOLDER_CHARS} 个字符` };
  }
  return { ok: true, value };
}

/** 把标题转为可用于本地文件名的片段：非法字符换成 `-`、截断、去首尾点/空格，空则「未命名笔记」。 */
export function sanitizeFilename(title: unknown): string {
  let name = asString(title)
    .normalize("NFC")
    .replace(/[\u0000-\u001f\u007f]/g, "-")
    .replace(/[\\/:*?"<>|]/g, "-");
  name = name.replace(/\s+/g, " ").trim();
  if (name.length > MAX_TITLE_CHARS) name = name.slice(0, MAX_TITLE_CHARS);
  name = name.replace(/[.\s]+$/g, "").trim();
  return name || "未命名笔记";
}

/** 标题 + 目录 → 本地相对路径（正斜杠，`.md` 扩展名）。 */
export function titleToRelativePath(title: unknown, folder?: unknown): string {
  const dir = normalizeFolderPath(folder);
  const file = `${sanitizeFilename(title)}.md`;
  return dir ? `${dir}/${file}` : file;
}

/** 相对路径 / note id → 标题（文件名去 `.md` / `.markdown` 扩展名）。 */
export function relativePathToTitle(relPath: unknown): string {
  const path = asString(relPath).replace(/\\/g, "/").replace(/^\.?\/+/, "").replace(/\/+$/, "");
  const base = path.slice(path.lastIndexOf("/") + 1);
  return base.replace(/\.(md|markdown)$/i, "");
}

/** 相对路径 → `{folder, title}`；根目录的 folder 为 `""`。 */
export function splitFolderAndTitle(relPath: unknown): { folder: string; title: string } {
  const path = asString(relPath).replace(/\\/g, "/").replace(/^\.?\/+/, "").replace(/\/+$/, "");
  if (!path) return { folder: "", title: "" };
  const slash = path.lastIndexOf("/");
  const folder = slash >= 0 ? path.slice(0, slash).split("/").filter(Boolean).join("/") : "";
  const base = slash >= 0 ? path.slice(slash + 1) : path;
  return { folder, title: relativePathToTitle(base) };
}

/** 拼接目录与名称；空目录返回名称本身。 */
export function joinFolder(folder: unknown, name: unknown): string {
  const dir = normalizeFolderPath(folder);
  const file = asString(name).replace(/\\/g, "/").replace(/^\/+/, "");
  if (!dir) return file;
  return file ? `${dir}/${file}` : dir;
}

/** 文件夹展示标签：根目录显示「根目录」，其余原样返回。 */
export function formatFolderLabel(folder: unknown): string {
  const dir = normalizeFolderPath(folder);
  return dir || "根目录";
}

/** 是否为本地知识库 / 本地笔记 ID（`local:` 前缀）。 */
export function isLocalKnowledgeId(id: unknown): boolean {
  return typeof id === "string" && id.startsWith(LOCAL_ID_PREFIX);
}

/* -------------------------------------------------------------------------- */
/*                        行扫描 / 代码围栏 / 行内代码                          */
/* -------------------------------------------------------------------------- */

type LineInfo = { raw: string; start: number; end: number; next: number };
type FenceInfo = { char: "`" | "~"; len: number };

function scanLines(text: string): LineInfo[] {
  const lines: LineInfo[] = [];
  if (!text) return lines;
  let pos = 0;
  while (pos <= text.length) {
    let i = pos;
    while (i < text.length && text[i] !== "\n" && text[i] !== "\r") i++;
    const raw = text.slice(pos, i);
    let next = i;
    if (i < text.length) next = text[i] === "\r" && text[i + 1] === "\n" ? i + 2 : i + 1;
    lines.push({ raw, start: pos, end: i, next });
    if (i >= text.length) break;
    pos = next;
  }
  return lines;
}

function matchFenceOpen(raw: string): FenceInfo | null {
  const m = /^\s*(`{3,}|~{3,})/.exec(raw);
  if (!m) return null;
  return { char: m[1][0] as "`" | "~", len: m[1].length };
}

function isFenceClose(raw: string, fence: FenceInfo): boolean {
  const m = /^\s*(`{3,}|~{3,})\s*$/.exec(raw);
  return !!m && m[1][0] === fence.char && m[1].length >= fence.len;
}

/** 移除围栏代码块（``` / ~~~，含围栏行与内容）。 */
function stripFencedCodeBlocks(text: string): string {
  const out: string[] = [];
  let fence: FenceInfo | null = null;
  for (const line of scanLines(text)) {
    if (fence) {
      if (isFenceClose(line.raw, fence)) fence = null;
      continue;
    }
    const open = matchFenceOpen(line.raw);
    if (open) {
      fence = open;
      continue;
    }
    out.push(line.raw);
  }
  return out.join("\n");
}

/** 返回与原文等长的副本：围栏代码块与行内代码（含反引号）全部替换为空格，换行保留。 */
function maskCode(text: string): string {
  const chars = text.split("");
  const mask = (from: number, to: number) => {
    for (let i = from; i < to; i++) {
      if (chars[i] !== "\n" && chars[i] !== "\r") chars[i] = " ";
    }
  };
  let fence: FenceInfo | null = null;
  let fenceStart = -1;
  for (const line of scanLines(text)) {
    if (fence) {
      if (isFenceClose(line.raw, fence)) {
        mask(fenceStart, line.next);
        fence = null;
        fenceStart = -1;
      }
      continue;
    }
    const open = matchFenceOpen(line.raw);
    if (open) {
      fence = open;
      fenceStart = line.start;
    }
  }
  if (fence && fenceStart >= 0) mask(fenceStart, text.length);
  // 行内代码：在未屏蔽区域找等长反引号闭合串
  let i = 0;
  while (i < chars.length) {
    if (chars[i] !== "`") {
      i++;
      continue;
    }
    let run = 1;
    while (chars[i + run] === "`") run++;
    let j = i + run;
    let close = -1;
    while (j < chars.length) {
      if (chars[j] !== "`") {
        j++;
        continue;
      }
      let r = 1;
      while (chars[j + r] === "`") r++;
      if (r === run) {
        close = j;
        break;
      }
      j += r;
    }
    if (close === -1) {
      i += run;
      continue;
    }
    const end = close + run;
    mask(i, end);
    i = end;
  }
  return chars.join("");
}

/** 行内 Markdown → 纯文本（保留中文；不处理块级标记）。 */
function decodeHtmlEntities(text: string): string {
  const named: Record<string, string> = {
    amp: "&",
    lt: "<",
    gt: ">",
    quot: '"',
    apos: "'",
    nbsp: " ",
    ensp: " ",
    emsp: " ",
    thinsp: " ",
    hellip: "…",
    mdash: "—",
    ndash: "–",
    copy: "©",
    reg: "®",
    trade: "™",
    middot: "·",
    ldquo: "“",
    rdquo: "”",
    lsquo: "‘",
    rsquo: "’",
  };
  return text.replace(/&(#x[0-9a-fA-F]+|#\d+|[a-zA-Z]+);/g, (whole, body: string) => {
    if (body[0] === "#") {
      const code =
        body[1] === "x" || body[1] === "X" ? parseInt(body.slice(2), 16) : parseInt(body.slice(1), 10);
      if (Number.isFinite(code) && code > 0 && code <= 0x10ffff) {
        try {
          return String.fromCodePoint(code);
        } catch {
          return whole;
        }
      }
      return whole;
    }
    const key = body.toLowerCase();
    return Object.prototype.hasOwnProperty.call(named, key) ? named[key] : whole;
  });
}

/** 把行内代码抽出为占位符，返回占位后的文本与代码内容列表。 */
function extractInlineCode(text: string): { text: string; codes: string[] } {
  const codes: string[] = [];
  let out = "";
  let i = 0;
  while (i < text.length) {
    if (text[i] !== "`") {
      out += text[i];
      i++;
      continue;
    }
    let run = 1;
    while (text[i + run] === "`") run++;
    let j = i + run;
    let close = -1;
    while (j < text.length) {
      if (text[j] !== "`") {
        j++;
        continue;
      }
      let r = 1;
      while (text[j + r] === "`") r++;
      if (r === run) {
        close = j;
        break;
      }
      j += r;
    }
    if (close === -1) {
      out += text.slice(i, i + run);
      i += run;
      continue;
    }
    let inner = text.slice(i + run, close);
    if (inner.length >= 2 && inner.startsWith(" ") && inner.endsWith(" ") && inner.trim().length > 0) {
      inner = inner.slice(1, -1);
    }
    codes.push(inner);
    out += `\u0000K${codes.length - 1}\u0000`;
    i = close + run;
  }
  return { text: out, codes };
}

const INLINE_CODE_PLACEHOLDER_RE = /\u0000K(\d+)\u0000/g;

function parseWikiInner(inner: string): { target: string; heading: string; alias: string } {
  const pipe = inner.indexOf("|");
  const targetPart = pipe >= 0 ? inner.slice(0, pipe) : inner;
  const alias = pipe >= 0 ? inner.slice(pipe + 1).trim() : "";
  const hash = targetPart.indexOf("#");
  const target = (hash >= 0 ? targetPart.slice(0, hash) : targetPart).trim();
  const heading = hash >= 0 ? targetPart.slice(hash + 1).trim() : "";
  return { target, heading, alias };
}

/** 行内 Markdown → 纯文本：wikilink 转别名/标题、图片/链接转文字、去强调与 HTML 标签、解码实体。 */
function stripInlineMarkdown(input: string): string {
  let text = asString(input);
  if (!text) return "";
  const extracted = extractInlineCode(text);
  text = extracted.text;
  text = text.replace(/<!--[\s\S]*?-->/g, " ");
  // Obsidian 嵌入 ![[...]] 不进入纯文本
  text = text.replace(/!\[\[[^\[\]\r\n]*\]\]/g, " ");
  // [[wikilink]]
  text = text.replace(/\[\[([^\[\]\r\n]+?)\]\]/g, (_whole, inner: string) => {
    const parsed = parseWikiInner(inner);
    return parsed.alias || parsed.target || parsed.heading;
  });
  // 图片 → alt；链接 → 文字
  text = text.replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1");
  text = text.replace(/!\[([^\]]*)\]\[[^\]]*\]/g, "$1");
  text = text.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1");
  text = text.replace(/\[([^\]]+)\]\[[^\]]*\]/g, "$1");
  // 自动链接
  text = text.replace(/<((?:https?|mailto|tel):[^>\s]+)>/gi, "$1");
  // HTML 标签：换行标签转为空格，其余移除（避免在中文标点前引入多余空格）
  text = text.replace(/<br\s*\/?>/gi, " ");
  text = text.replace(/<\/?[A-Za-z][^>]*>/g, "");
  // 表格竖线（wikilink 别名、行内代码已处理/占位，剩余竖线按空白处理）
  text = text.replace(/\|/g, " ");
  // HTML 实体
  text = decodeHtmlEntities(text);
  // 反斜杠转义
  text = text.replace(/\\([\\`*_{}\[\]()#+\-.!|>~])/g, "$1");
  // 强调 / 删除线
  text = text.replace(/\*\*+/g, "").replace(/\*+/g, "").replace(/~~+/g, "");
  text = text.replace(/(^|[^A-Za-z0-9])_{1,3}([^_\n]+?)_{1,3}(?=[^A-Za-z0-9]|$)/g, "$1$2");
  // 还原行内代码
  text = text.replace(INLINE_CODE_PLACEHOLDER_RE, (_whole, idx: string) => extracted.codes[Number(idx)] ?? "");
  return text.replace(/\s+/g, " ").trim();
}

function truncatePlain(text: string, max: number): string {
  if (max <= 0) return "";
  if (text.length <= max) return text;
  let cut = max - 1;
  if (cut > 0 && isHighSurrogate(text.charCodeAt(cut - 1))) cut--;
  return `${text.slice(0, cut).replace(/\s+$/, "")}…`;
}

/* -------------------------------------------------------------------------- */
/*                                 frontmatter                                 */
/* -------------------------------------------------------------------------- */

function stripYamlComment(raw: string): string {
  let quote: '"' | "'" | "" = "";
  for (let i = 0; i < raw.length; i++) {
    const ch = raw[i];
    if (quote) {
      if (quote === '"' && ch === "\\") {
        i++;
        continue;
      }
      if (ch === quote) {
        if (quote === "'" && raw[i + 1] === "'") {
          i++;
          continue;
        }
        quote = "";
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      continue;
    }
    if (ch === "#" && (i === 0 || raw[i - 1] === " " || raw[i - 1] === "\t")) {
      return raw.slice(0, i);
    }
  }
  return raw;
}

function decodeDoubleQuoted(inner: string): string {
  return inner.replace(/\\(u[0-9a-fA-F]{4}|["\\/bfnrt])/g, (_whole, esc: string) => {
    if (esc[0] === "u") return String.fromCharCode(parseInt(esc.slice(1), 16));
    switch (esc) {
      case "n":
        return "\n";
      case "r":
        return "\r";
      case "t":
        return "\t";
      case "b":
        return "\b";
      case "f":
        return "\f";
      case '"':
        return '"';
      case "\\":
        return "\\";
      case "/":
        return "/";
      default:
        return esc;
    }
  });
}

/** 解析单个 YAML 标量（支持单/双引号、去行尾注释）。 */
function parseYamlScalar(raw: string): string {
  const s = raw.trim();
  if (!s) return "";
  const first = s[0];
  if (first === '"' || first === "'") {
    let end = -1;
    if (first === '"') {
      for (let i = 1; i < s.length; i++) {
        if (s[i] === "\\") {
          i++;
          continue;
        }
        if (s[i] === '"') {
          end = i;
          break;
        }
      }
    } else {
      for (let i = 1; i < s.length; i++) {
        if (s[i] === "'") {
          if (s[i + 1] === "'") {
            i++;
            continue;
          }
          end = i;
          break;
        }
      }
    }
    if (end > 0) {
      const inner = s.slice(1, end);
      return first === '"' ? decodeDoubleQuoted(inner) : inner.replace(/''/g, "'");
    }
    return s;
  }
  return stripYamlComment(s).trim();
}

/** 拆分 YAML 行内列表（`[a, b]` 或 `a, b`，逗号在引号内不拆）。 */
function parseInlineYamlList(raw: string): string[] {
  let s = raw.trim();
  if (s.startsWith("[") && s.endsWith("]")) s = s.slice(1, -1);
  else s = stripYamlComment(s);
  const items: string[] = [];
  let current = "";
  let quote: '"' | "'" | "" = "";
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (quote) {
      current += ch;
      if (quote === '"' && ch === "\\" && i + 1 < s.length) {
        current += s[++i];
        continue;
      }
      if (ch === quote) {
        if (quote === "'" && s[i + 1] === "'") {
          current += s[++i];
          continue;
        }
        quote = "";
      }
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      current += ch;
      continue;
    }
    if (ch === "," || ch === "，") {
      items.push(current);
      current = "";
      continue;
    }
    current += ch;
  }
  items.push(current);
  return items.map((item) => parseYamlScalar(item)).filter(Boolean);
}

function cleanYamlList(values: string[]): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const raw of values) {
    const value = asString(raw).replace(/[\r\n]+/g, " ").trim();
    if (!value) continue;
    const key = value.toLocaleLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(value);
  }
  return out;
}

function normalizeExtraFrontmatter(raw: unknown): string {
  const text = stripBom(asString(raw)).replace(/\r\n?/g, "\n");
  const lines = text.split("\n");
  while (lines.length && !lines[0].trim()) lines.shift();
  while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
  return lines.join("\n");
}

/**
 * 解析 YAML 前置元数据（`---` 包裹，可 CRLF）。
 * 支持 `tags: [a, b]`、`tags: a, b`、块列表 `tags:\n  - a`（aliases 同理）；
 * `title/tags/aliases` 不进入 extraFrontmatter，其余行原样保留；无 frontmatter 时原样返回正文（仅去 BOM）。
 */
export function parseFrontmatter(raw: unknown): KnowledgeParsedFrontmatter {
  const source = stripBom(asString(raw));
  const result: KnowledgeParsedFrontmatter = {
    tags: [],
    aliases: [],
    extraFrontmatter: "",
    content: source,
  };
  const open = /^---[ \t]*(\r\n|\n|\r)/.exec(source);
  if (!open) return result;
  let pos = open[0].length;
  let fmEnd = -1;
  let contentStart = -1;
  while (pos <= source.length) {
    let i = pos;
    while (i < source.length && source[i] !== "\n" && source[i] !== "\r") i++;
    const line = source.slice(pos, i);
    if (/^---[ \t]*$/.test(line)) {
      fmEnd = pos;
      if (i >= source.length) contentStart = source.length;
      else contentStart = source[i] === "\r" && source[i + 1] === "\n" ? i + 2 : i + 1;
      break;
    }
    if (i >= source.length) break;
    pos = source[i] === "\r" && source[i + 1] === "\n" ? i + 2 : i + 1;
  }
  if (fmEnd < 0 || contentStart < 0) return result;

  let fmText = source.slice(open[0].length, fmEnd);
  if (fmText.endsWith("\r\n")) fmText = fmText.slice(0, -2);
  else if (fmText.endsWith("\n") || fmText.endsWith("\r")) fmText = fmText.slice(0, -1);
  const fmLines = fmText.length ? fmText.split(/\r\n|\n|\r/) : [];
  const extraLines: string[] = [];
  let title: string | undefined;
  let tags: string[] = [];
  let aliases: string[] = [];

  let index = 0;
  while (index < fmLines.length) {
    const line = fmLines[index];
    const keyMatch = /^([^\s:][^:]*?)\s*:\s*(.*)$/.exec(line);
    if (!keyMatch) {
      extraLines.push(line);
      index++;
      continue;
    }
    const key = keyMatch[1].trim().toLocaleLowerCase();
    const rest = keyMatch[2] ?? "";
    if (key !== "title" && key !== "tags" && key !== "aliases") {
      extraLines.push(line);
      index++;
      continue;
    }
    if (key === "title") {
      const value = parseYamlScalar(rest);
      if (value) title = value;
      index++;
      continue;
    }
    const trimmedRest = rest.trim();
    let values: string[] = [];
    if (trimmedRest === "" || trimmedRest.startsWith("#")) {
      // 块列表：`- item`（允许缩进或顶格）
      let j = index + 1;
      let lastItem = index;
      while (j < fmLines.length) {
        const current = fmLines[j];
        if (!current.trim()) {
          j++;
          continue;
        }
        const itemMatch = /^\s*-\s*(.*)$/.exec(current);
        if (!itemMatch) break;
        const itemValue = parseYamlScalar(itemMatch[1]);
        if (itemValue) values.push(itemValue);
        lastItem = j;
        j++;
      }
      index = lastItem + 1;
    } else {
      values = parseInlineYamlList(rest);
      index++;
    }
    if (key === "tags") {
      values = values.map((v) => v.replace(/^#+/, "").trim()).filter(Boolean);
      tags = cleanYamlList(values);
    } else {
      aliases = cleanYamlList(values);
    }
  }

  result.title = title;
  result.tags = tags;
  result.aliases = aliases;
  result.extraFrontmatter = normalizeExtraFrontmatter(extraLines.join("\n"));
  result.content = source.slice(contentStart);
  return result;
}

/** 把标量写成 YAML 安全形式：含特殊字符 / 类数字 / 类布尔时加双引号。 */
function formatYamlScalar(raw: string): string {
  const value = asString(raw).replace(/[\r\n\t]+/g, " ").trim();
  if (!value) return '""';
  const needsQuote =
    /^[\s\-?:,\[\]{}#&*!|>'"%@`]/.test(value) ||
    /[:\s]#/.test(value) ||
    /:(\s|$)/.test(value) ||
    /^(?:true|false|null|yes|no|on|off|~)$/i.test(value) ||
    /^[-+]?(?:\d+\.?\d*|\.\d+)$/.test(value);
  if (!needsQuote) return value;
  return `"${value.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`;
}

/**
 * 生成写盘的 Markdown 文件内容（本地 .md 用）：仅在存在 tags / aliases / extraFrontmatter 时写 frontmatter；
 * 块列表风格；不写 title（Obsidian 以文件名为标题）；统一 LF 并确保末尾换行。
 */
export function composeMarkdownFile(note: {
  title?: string;
  folder?: string;
  content: string;
  tags?: string[];
  aliases?: string[];
  extraFrontmatter?: string;
}): string {
  const content = stripBom(asString(note?.content)).replace(/\r\n?/g, "\n");
  const tags = cleanYamlList(Array.isArray(note?.tags) ? note.tags : []);
  const aliases = cleanYamlList(Array.isArray(note?.aliases) ? note.aliases : []);
  const extra = normalizeExtraFrontmatter(note?.extraFrontmatter);
  let out = "";
  if (tags.length || aliases.length || extra) {
    out += "---\n";
    if (tags.length) {
      out += "tags:\n";
      for (const tag of tags) out += `  - ${formatYamlScalar(tag)}\n`;
    }
    if (aliases.length) {
      out += "aliases:\n";
      for (const alias of aliases) out += `  - ${formatYamlScalar(alias)}\n`;
    }
    if (extra) out += extra.endsWith("\n") ? extra : `${extra}\n`;
    out += "---\n";
  }
  out += content;
  // 末尾确保换行（空内容且无 frontmatter 时也输出单个换行，读取时会被还原为空正文）
  if (!out.endsWith("\n")) out += "\n";
  return out;
}

/* -------------------------------------------------------------------------- */
/*                                 Markdown 导入                               */
/* -------------------------------------------------------------------------- */

function normalizeImportFilename(filename: unknown): string {
  return asString(filename)
    .replace(/\\/g, "/")
    .replace(/^[A-Za-z]:\//, "")
    .replace(/^\.?\/+/, "")
    .replace(/\/+/g, "/");
}

/**
 * 解析单个导入文件：标题取文件名（去目录与 .md/.markdown/.txt 扩展名）并规范化；
 * 文件名标题非法或为空时回退「未命名笔记」；folder 默认取传入值，否则取 filename 的目录部分。
 */
export function parseImportedMarkdown(filename: string, raw: string, folder?: string): KnowledgeImportItem {
  const path = normalizeImportFilename(filename);
  const slash = path.lastIndexOf("/");
  const dir = slash >= 0 ? path.slice(0, slash) : "";
  const base = slash >= 0 ? path.slice(slash + 1) : path;
  const stem = base.replace(/\.(md|markdown|txt)$/i, "");
  const normalized = normalizeTitle(stem);
  const titleCheck = validateTitle(normalized);
  const title = titleCheck.ok && titleCheck.value ? titleCheck.value : "未命名笔记";
  const folderValue = folder !== undefined && folder !== null ? normalizeFolderPath(folder) : normalizeFolderPath(dir);
  const fm = parseFrontmatter(asString(raw));
  return {
    title,
    folder: folderValue,
    content: fm.content,
    tags: fm.tags,
    aliases: fm.aliases,
    extra_frontmatter: fm.extraFrontmatter,
  };
}

/**
 * 批量解析导入文件：仅接受 .md / .markdown / .txt；folder 保留相对目录。
 * `stripRootFolder: true` 且路径多于一段时去掉首个根文件夹名（目录上传的 webkitRelativePath 根段）。
 */
export function parseImportedFiles(
  files: KnowledgeImportFile[],
  opts?: { stripRootFolder?: boolean },
): KnowledgeImportItem[] {
  const out: KnowledgeImportItem[] = [];
  const stripRoot = opts?.stripRootFolder === true;
  const list = Array.isArray(files) ? files : [];
  for (const file of list) {
    if (!file) continue;
    const relative =
      typeof file.webkitRelativePath === "string" && file.webkitRelativePath.trim()
        ? file.webkitRelativePath
        : asString(file.name);
    const normalized = normalizeImportFilename(relative);
    let segments = normalized.split("/").filter(Boolean);
    if (segments.length === 0) continue;
    const base = segments[segments.length - 1];
    if (!/\.(md|markdown|txt)$/i.test(base)) continue;
    if (stripRoot && segments.length > 1) segments = segments.slice(1);
    out.push(parseImportedMarkdown(segments.join("/"), asString(file.text)));
  }
  return out;
}

/* -------------------------------------------------------------------------- */
/*                            wikilink：扫描 / 解析 / 改写                      */
/* -------------------------------------------------------------------------- */

/** 扫描正文中所有（代码区之外的）`[[wikilink]]` 出现位置；不做去重。 */
export function scanWikiLinks(text: unknown): KnowledgeWikiLinkOccurrence[] {
  const source = asString(text);
  if (!source || source.indexOf("[[") < 0) return [];
  const masked = maskCode(source);
  const out: KnowledgeWikiLinkOccurrence[] = [];
  const re = /\[\[([^\[\]\r\n]+?)\]\]/g;
  let match: RegExpExecArray | null;
  while ((match = re.exec(masked))) {
    const start = match.index;
    let backslashes = 0;
    for (let k = start - 1; k >= 0 && source[k] === "\\"; k--) backslashes++;
    if (backslashes % 2 === 1) continue;
    const raw = source.slice(start + 2, start + 2 + match[1].length);
    const pipe = raw.indexOf("|");
    const targetPartRaw = pipe >= 0 ? raw.slice(0, pipe) : raw;
    const alias = pipe >= 0 ? raw.slice(pipe + 1).trim() : "";
    const hash = targetPartRaw.indexOf("#");
    const titleRaw = hash >= 0 ? targetPartRaw.slice(0, hash) : targetPartRaw;
    const heading = hash >= 0 ? targetPartRaw.slice(hash + 1).trim() : "";
    const target = titleRaw.trim();
    if (!target) continue;
    const lead = titleRaw.length - titleRaw.trimStart().length;
    const targetStart = start + 2 + lead;
    out.push({
      start,
      end: start + 2 + raw.length + 2,
      raw,
      target,
      heading,
      alias,
      targetStart,
      targetEnd: targetStart + target.length,
    });
  }
  return out;
}

/**
 * 提取 wikilink 目标标题（去重、按出现顺序）。支持 `[[title]]`、`[[title|alias]]`、
 * `[[title#heading]]`、`[[title#heading|alias]]`；忽略 ``` / ~~~ 围栏代码与行内代码；空目标忽略。
 */
export function extractWikiLinks(text: unknown): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const occ of scanWikiLinks(text)) {
    const key = fold(occ.target);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push(occ.target);
  }
  return out;
}

/**
 * 解析正文中的 wikilink 为 `{title, target_id}`（每个目标去重、保留首次出现的原始写法）。
 * 匹配顺序：标题（大小写不敏感）优先，其次别名；同名/同别名以 notes 中先出现者为准。
 */
export function resolveLinks(
  content: unknown,
  notes: Pick<KnowledgeNoteSummary, "id" | "title" | "aliases">[],
): KnowledgeLink[] {
  const byTitle = new Map<string, string>();
  const byAlias = new Map<string, string>();
  for (const note of Array.isArray(notes) ? notes : []) {
    if (!note) continue;
    const titleKey = fold(note.title);
    if (titleKey && !byTitle.has(titleKey)) byTitle.set(titleKey, note.id);
    for (const alias of Array.isArray(note.aliases) ? note.aliases : []) {
      const key = fold(alias);
      if (key && !byAlias.has(key)) byAlias.set(key, note.id);
    }
  }
  const out: KnowledgeLink[] = [];
  const seenResolved = new Set<string>();
  const seenUnresolved = new Set<string>();
  for (const occ of scanWikiLinks(content)) {
    const key = fold(occ.target);
    if (!key) continue;
    const targetId = byTitle.get(key) ?? byAlias.get(key) ?? null;
    // 已解析的链接按目标笔记去重（[[标题]] 与 [[别名]] 指向同一篇时合并保留首次出现）；
    // 未解析链接按目标标题（忽略大小写）去重。
    if (targetId !== null) {
      if (seenResolved.has(targetId)) continue;
      seenResolved.add(targetId);
    } else {
      if (seenUnresolved.has(key)) continue;
      seenUnresolved.add(key);
    }
    out.push({ title: occ.target, target_id: targetId });
  }
  return out;
}

/** `resolveLinks` 的别名（兼容旧调用名）。 */
export const contentLinks = resolveLinks;

/**
 * 把目标标题等于 oldTitle（忽略大小写/首尾空白）的 wikilink 改写为 newTitle；
 * 保留 `#heading`、`|alias` 与外围空白；代码区不改；非目标链接原样保留。
 */
export function rewriteWikiLinks(
  text: string,
  oldTitle: string,
  newTitle: string,
): { content: string; changed: boolean } {
  const source = asString(text);
  const oldKey = fold(oldTitle);
  const replacement = asString(newTitle).trim();
  if (!oldKey || !replacement) return { content: source, changed: false };
  const occurrences = scanWikiLinks(source).filter(
    (occ) => fold(occ.target) === oldKey && occ.target !== replacement,
  );
  if (occurrences.length === 0) return { content: source, changed: false };
  let out = "";
  let cursor = 0;
  for (const occ of occurrences) {
    out += source.slice(cursor, occ.targetStart) + replacement;
    cursor = occ.targetEnd;
  }
  out += source.slice(cursor);
  return { content: out, changed: true };
}

/* -------------------------------------------------------------------------- */
/*                                  反链                                       */
/* -------------------------------------------------------------------------- */

function backlinkContextLine(content: string, start: number, end: number): string {
  const lineStart = content.lastIndexOf("\n", start - 1) + 1;
  let lineEnd = content.indexOf("\n", Math.max(end, start));
  if (lineEnd < 0) lineEnd = content.length;
  return plainText(content.slice(lineStart, lineEnd), 160);
}

function sortBacklinks(list: KnowledgeBacklink[]): KnowledgeBacklink[] {
  return list.sort(
    (a, b) => a.title.localeCompare(b.title, "zh-CN") || a.note_id.localeCompare(b.note_id, "zh-CN"),
  );
}

/**
 * 计算指向 target 的反链：来源笔记正文中出现指向 target 标题或别名的 wikilink（排除自身）；
 * 每条来源笔记取第一处所在行作为 context（去 Markdown 标记、截到约 160 字）；按来源标题排序。
 */
export function computeBacklinks(
  target: { id: string; title: string; aliases: string[] },
  all: { id: string; title: string; aliases: string[]; content: string }[],
): KnowledgeBacklink[] {
  const wanted = new Set<string>();
  const titleKey = fold(target?.title);
  if (titleKey) wanted.add(titleKey);
  for (const alias of Array.isArray(target?.aliases) ? target.aliases : []) {
    const key = fold(alias);
    if (key) wanted.add(key);
  }
  const out: KnowledgeBacklink[] = [];
  if (wanted.size === 0) return out;
  for (const source of Array.isArray(all) ? all : []) {
    if (!source || source.id === target.id) continue;
    const content = asString(source.content);
    let hit: KnowledgeWikiLinkOccurrence | null = null;
    for (const occ of scanWikiLinks(content)) {
      if (wanted.has(fold(occ.target))) {
        hit = occ;
        break;
      }
    }
    if (!hit) continue;
    out.push({
      note_id: source.id,
      title: source.title,
      context: backlinkContextLine(content, hit.start, hit.end),
    });
  }
  return sortBacklinks(out);
}

/**
 * 一次性计算全库反链索引（扫描每篇正文一次，供本地扫描等批量场景使用）；结果按来源标题排序。
 */
export function computeBacklinkIndex(
  notes: { id: string; title: string; aliases: string[]; content: string }[],
): Map<string, KnowledgeBacklink[]> {
  const list = Array.isArray(notes) ? notes.filter(Boolean) : [];
  const byTitle = new Map<string, string>();
  const byAlias = new Map<string, string>();
  for (const note of list) {
    const titleKey = fold(note.title);
    if (titleKey && !byTitle.has(titleKey)) byTitle.set(titleKey, note.id);
    for (const alias of Array.isArray(note.aliases) ? note.aliases : []) {
      const key = fold(alias);
      if (key && !byAlias.has(key)) byAlias.set(key, note.id);
    }
  }
  const index = new Map<string, KnowledgeBacklink[]>();
  for (const source of list) {
    const content = asString(source.content);
    const seen = new Set<string>();
    for (const occ of scanWikiLinks(content)) {
      const key = fold(occ.target);
      const targetId = byTitle.get(key) ?? byAlias.get(key);
      if (!targetId || targetId === source.id || seen.has(targetId)) continue;
      seen.add(targetId);
      const entry: KnowledgeBacklink = {
        note_id: source.id,
        title: source.title,
        context: backlinkContextLine(content, occ.start, occ.end),
      };
      const bucket = index.get(targetId);
      if (bucket) bucket.push(entry);
      else index.set(targetId, [entry]);
    }
  }
  for (const bucket of index.values()) sortBacklinks(bucket);
  return index;
}

/* -------------------------------------------------------------------------- */
/*                              纯文本 / 摘要 / 大纲                            */
/* -------------------------------------------------------------------------- */

/**
 * Markdown → 纯文本：去 frontmatter、围栏代码块、Markdown 标记；wikilink 转别名/标题、
 * 图片/链接转文字、HTML 标签与实体粗略处理；保留中文；压缩空白。`limit` 为最大字数（超出加省略号）。
 */
export function plainText(markdown: unknown, limit?: number): string {
  let text = stripBom(asString(markdown)).replace(/\r\n?/g, "\n");
  if (/^---[ \t]*\n/.test(text)) {
    try {
      text = parseFrontmatter(text).content;
    } catch {
      /* 忽略：按普通正文处理 */
    }
  }
  text = stripFencedCodeBlocks(text);
  const kept: string[] = [];
  for (let line of text.split("\n")) {
    // 表格分隔行
    if (/^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line)) continue;
    // 分隔线 / Setext 下划线
    if (/^\s{0,3}((\*\s*){3,}|(-\s*){3,}|(_\s*){3,})$/.test(line)) continue;
    if (/^\s{0,3}=+\s*$/.test(line)) continue;
    // 引用块（可嵌套）
    line = line.replace(/^(\s{0,3}>\s?)+/, "");
    // ATX 标题
    const headingMatch = /^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$/.exec(line);
    if (headingMatch) line = headingMatch[1];
    // 列表 / 任务列表
    line = line.replace(/^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?/, "");
    line = line.replace(/^\s*\[[ xX]\]\s+/, "");
    // 脚注定义
    line = line.replace(/^\s*\[\^[^\]]+\]:\s*/, "");
    kept.push(line);
  }
  let plain = stripInlineMarkdown(kept.join("\n"));
  if (limit !== undefined && limit !== null && Number.isFinite(limit)) {
    plain = truncatePlain(plain, Math.max(0, Math.floor(limit)));
  }
  return plain;
}

/**
 * 生成笔记摘要：正文纯文本（≤ limit 字）。若正文首个非空行是标题且与 title 一致，会先去掉该标题行，
 * 避免摘要与标题重复；正文为空时返回 ""。
 */
export function excerptOf(content: unknown, title?: string, limit = 140): string {
  let text = asString(content);
  const cleanTitle = normalizeTitle(title);
  const parsed = parseFrontmatter(text);
  let body = parsed.content;
  if (cleanTitle) {
    const lines = body.replace(/\r\n?/g, "\n").split("\n");
    let i = 0;
    while (i < lines.length && !lines[i].trim()) i++;
    if (i < lines.length) {
      const m = /^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$/.exec(lines[i]);
      if (m && fold(stripInlineMarkdown(m[1])) === fold(cleanTitle)) {
        lines.splice(i, 1);
        body = lines.join("\n");
      }
    }
  }
  return plainText(body, limit);
}

const HEADING_LINE_RE = /^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$/;

/**
 * 提取 ATX 标题大纲（`#`–`######`，忽略围栏代码块）。`index` 按出现顺序从 0 递增，
 * 与阅读视图 `heading-0/1/...` 的锚点序号对齐。`text` 为去除行内 Markdown 后的标题文字。
 */
export function extractHeadings(content: unknown): KnowledgeHeading[] {
  let text = stripBom(asString(content)).replace(/\r\n?/g, "\n");
  if (/^---[ \t]*\n/.test(text)) text = parseFrontmatter(text).content;
  const out: KnowledgeHeading[] = [];
  let fence: FenceInfo | null = null;
  let index = 0;
  for (const line of scanLines(text)) {
    if (fence) {
      if (isFenceClose(line.raw, fence)) fence = null;
      continue;
    }
    const open = matchFenceOpen(line.raw);
    if (open) {
      fence = open;
      continue;
    }
    const m = HEADING_LINE_RE.exec(line.raw);
    if (!m) continue;
    out.push({
      level: m[1].length,
      text: stripInlineMarkdown(m[2]).trim() || m[2].trim(),
      index,
    });
    index++;
  }
  return out;
}

/** `extractHeadings` 的同义导出。 */
export function outlineFromContent(content: unknown): KnowledgeHeading[] {
  return extractHeadings(content);
}

/** 提取行内 `#标签`（忽略代码区、标题行、纯数字与十六进制颜色）；标签主数据仍以 frontmatter 为准。 */
export function extractInlineTags(content: unknown): string[] {
  const text = stripFencedCodeBlocks(stripBom(asString(content)).replace(/\r\n?/g, "\n"));
  const masked = maskCode(text);
  const out: string[] = [];
  const seen = new Set<string>();
  const re = /(^|[^\p{L}\p{N}_#&/])#([\p{L}\p{N}_][\p{L}\p{N}_\-/]*)/gu;
  let m: RegExpExecArray | null;
  while ((m = re.exec(masked))) {
    const tag = m[2];
    if (!tag || /^\d+$/.test(tag)) continue;
    if (/^[0-9a-fA-F]{3,8}$/.test(tag) && /^[0-9a-fA-F]+$/.test(tag) && /[a-fA-F]/.test(tag) && /^\d/.test(tag) === false) {
      // 形如 #fff / #a1b2c3 的颜色值不作为标签
      continue;
    }
    const key = tag.toLocaleLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(tag);
  }
  return out;
}

/* -------------------------------------------------------------------------- */
/*                                  分块                                       */
/* -------------------------------------------------------------------------- */

type ChunkMeta = { localStart: number; skipToBoundary: boolean };
type ChunkInternal = { chunks: KnowledgeChunk[]; metas: ChunkMeta[] };

function pickClosest(candidates: number[], ideal: number): number {
  let best = candidates[0];
  let bestDistance = Math.abs(best - ideal);
  for (let i = 1; i < candidates.length; i++) {
    const distance = Math.abs(candidates[i] - ideal);
    if (distance < bestDistance) {
      best = candidates[i];
      bestDistance = distance;
    }
  }
  return best;
}

/**
 * 在 `[lower, limit]` 内寻找靠近 `ideal` 的切分点（绝对下标）。
 * 优先段落边界（空行），其次句子/换行边界；找不到返回 -1。
 */
function findChunkBoundary(
  content: string,
  start: number,
  limit: number,
  ideal: number,
  lower: number,
): number {
  const win = content.slice(start, limit);
  if (!win) return -1;
  const relLower = Math.max(0, lower - start);
  const relIdeal = ideal - start;
  // 1) 段落边界：空行序列的起点（其后空白会被 trim）
  const paragraph: number[] = [];
  const paraRe = /\r?\n[ \t]*\r?\n+/g;
  let pm: RegExpExecArray | null;
  while ((pm = paraRe.exec(win))) {
    if (pm.index >= relLower && pm.index <= win.length) paragraph.push(pm.index);
  }
  if (paragraph.length > 0) return start + pickClosest(paragraph, relIdeal);
  // 2) 句子 / 换行边界
  const sentences: number[] = [];
  for (let i = 0; i < win.length; i++) {
    const ch = win[i];
    let boundary = -1;
    if (ch === "\n" || ch === "\r") {
      boundary = i;
    } else if (/[。！？；!?;…]/.test(ch)) {
      let j = i + 1;
      while (j < win.length && /[。！？；!?;…]/.test(win[j])) j++;
      while (j < win.length && /[”’」』）)\]】》"']/.test(win[j])) j++;
      boundary = j;
    } else if (ch === ".") {
      const next = i + 1 < win.length ? win[i + 1] : "";
      const prev = i > 0 ? win[i - 1] : "";
      if ((next === "" || /\s/.test(next)) && !/\d/.test(prev)) boundary = i + 1;
    }
    if (boundary > 0 && boundary >= relLower && boundary <= win.length) sentences.push(boundary);
  }
  if (sentences.length > 0) return start + pickClosest(sentences, relIdeal);
  return -1;
}

function chunkMarkdownInternal(
  content: string,
  noteTitle: string,
  noteId: string,
  folder: string,
): ChunkInternal {
  const result: ChunkInternal = { chunks: [], metas: [] };
  if (!content || !content.trim()) return result;

  // 1) 识别标题（忽略围栏代码块内的 #），构建分节
  const headings: { level: number; text: string; lineStart: number; bodyStart: number }[] = [];
  let fence: FenceInfo | null = null;
  for (const line of scanLines(content)) {
    if (fence) {
      if (isFenceClose(line.raw, fence)) fence = null;
      continue;
    }
    const open = matchFenceOpen(line.raw);
    if (open) {
      fence = open;
      continue;
    }
    const m = HEADING_LINE_RE.exec(line.raw);
    if (m) {
      headings.push({
        level: m[1].length,
        text: stripInlineMarkdown(m[2]).trim() || m[2].trim(),
        lineStart: line.start,
        bodyStart: line.next,
      });
    }
  }
  type Section = { heading: string; bodyStart: number; bodyEnd: number };
  const sections: Section[] = [];
  if (headings.length === 0) {
    sections.push({ heading: "", bodyStart: 0, bodyEnd: content.length });
  } else {
    if (headings[0].lineStart > 0) {
      sections.push({ heading: "", bodyStart: 0, bodyEnd: headings[0].lineStart });
    }
    const stack: { level: number; text: string }[] = [];
    for (let hi = 0; hi < headings.length; hi++) {
      const heading = headings[hi];
      while (stack.length && stack[stack.length - 1].level >= heading.level) stack.pop();
      stack.push({ level: heading.level, text: heading.text });
      let path = stack
        .map((item) => item.text)
        .filter(Boolean)
        .join(" / ");
      if (path.length > MAX_CHUNK_HEADING_CHARS) path = path.slice(0, MAX_CHUNK_HEADING_CHARS);
      const bodyEnd = hi + 1 < headings.length ? headings[hi + 1].lineStart : content.length;
      sections.push({ heading: path, bodyStart: heading.bodyStart, bodyEnd });
    }
  }

  // 2) 逐节分块：相邻块在原文中重叠 CHUNK_OVERLAP_CHARS 字（跨节同样携带上一块尾部），
  //    每块都是原文的连续切片：content.slice(char_start, char_end) === chunk.content。
  let prev: { start: number; end: number; endedHard: boolean } | null = null;
  let chunkIndex = 0;
  for (const section of sections) {
    let bodyFirst = section.bodyStart;
    while (bodyFirst < section.bodyEnd && /\s/.test(content[bodyFirst])) bodyFirst++;
    if (bodyFirst >= section.bodyEnd) continue;

    let pos: number;
    if (!prev) {
      pos = bodyFirst;
    } else {
      // 上一块足够长时从「上一块尾部 75 字」开始连续切片；上一块很短（≤75 字）时无法重叠，从上一块结束处继续
      const prevInfo = prev;
      const candidate = prevInfo.end - CHUNK_OVERLAP_CHARS;
      pos = candidate > prevInfo.start ? candidate : prevInfo.end;
      while (pos < section.bodyEnd && /\s/.test(content[pos])) pos++;
      if (pos >= section.bodyEnd) pos = bodyFirst;
    }

    let firstInSection = true;
    let lastEnd = -1;
    let lastEndedHard = false;
    let safety = 0;
    while (pos < section.bodyEnd && safety++ < 100000) {
      let start = pos;
      while (start < section.bodyEnd && /\s/.test(content[start])) start++;
      // 重叠起点不切断代理对（emoji 等）
      if (start > 0 && start < content.length && isLowSurrogate(content.charCodeAt(start))) start--;
      if (start >= section.bodyEnd) break;

      const limit = Math.min(start + CHUNK_MAX_CHARS, section.bodyEnd);
      let end: number;
      let usedSoft = false;
      let finalChunk = false;
      if (section.bodyEnd - start <= CHUNK_MAX_CHARS) {
        end = section.bodyEnd;
        finalChunk = true;
      } else {
        const ideal = start + CHUNK_TARGET_CHARS;
        let lower = start + 100;
        if (firstInSection) lower = Math.max(lower, Math.min(section.bodyEnd, bodyFirst + 40));
        lower = Math.min(lower, limit);
        const boundary = findChunkBoundary(content, start, limit, ideal, lower);
        if (boundary > start && boundary <= limit) {
          end = boundary;
          usedSoft = boundary < limit;
        } else {
          end = limit;
        }
      }
      // 统一去掉块尾空白（含最终块；避免块以换行/空格结尾）
      while (end > start && /\s/.test(content[end - 1])) end--;
      if (end <= start) {
        end = Math.min(limit, section.bodyEnd);
        if (!finalChunk) usedSoft = false;
      }
      if (end > start + 1 && isHighSurrogate(content.charCodeAt(end - 1))) end--;
      if (end <= start) break;
      const text = content.slice(start, end);
      let localStart = 0;
      let skipToBoundary = false;
      if (firstInSection) {
        localStart = start < bodyFirst ? bodyFirst - start : 0;
      } else {
        localStart = lastEnd > start ? lastEnd - start : 0;
        skipToBoundary = lastEndedHard;
      }
      if (localStart >= text.length) localStart = 0;
      if (localStart < 0) localStart = 0;

      result.chunks.push({
        note_id: noteId,
        note_title: noteTitle,
        folder,
        chunk_index: chunkIndex,
        heading: section.heading,
        content: text,
        char_start: start,
        char_end: end,
      });
      result.metas.push({ localStart, skipToBoundary });
      chunkIndex++;

      const endedHard = !finalChunk && !usedSoft;
      prev = { start, end, endedHard };
      lastEnd = end;
      lastEndedHard = endedHard;
      firstInSection = false;
      if (finalChunk || end >= section.bodyEnd) break;

      const nextCandidate = end - CHUNK_OVERLAP_CHARS;
      let nextPos = nextCandidate > start ? nextCandidate : end;
      while (nextPos < section.bodyEnd && /\s/.test(content[nextPos])) nextPos++;
      if (nextPos <= start) nextPos = start + 1;
      if (nextPos >= section.bodyEnd) break;
      pos = nextPos;
    }
  }
  return result;
}

/**
 * 标题感知分块（与后端约定一致，供本地 RAG / 检索）：
 * 按 Markdown 标题分节（忽略代码块中的 #），heading 为 `父 / 子` 路径（≤300 字）；
 * 每块 ≤800 字、目标 ~500 字；超长按段落/句子/换行拆分；相邻块在原文中重叠 ~75 字；
 * 每块均为原文连续切片：`content.slice(char_start, char_end) === chunk.content`；空内容返回 []。
 */
export function chunkMarkdown(
  content: string,
  noteTitle = "",
  noteId = "",
  folder = "",
): KnowledgeChunk[] {
  return chunkMarkdownInternal(asString(content), asString(noteTitle), asString(noteId), asString(folder)).chunks;
}

/* -------------------------------------------------------------------------- */
/*                              检索 / 搜索 / 问答                              */
/* -------------------------------------------------------------------------- */

const STOP_WORDS_ZH = new Set<string>([
  // 常见疑问 / 虚词（多字，整词过滤）
  "什么", "怎么", "如何", "是否", "可以", "哪些", "哪个", "哪里", "请问", "一下", "关于",
  "以及", "或者", "进行", "需要", "应该", "这个", "那个", "我们", "你们", "他们", "知识",
  "笔记", "内容", "介绍", "说明", "总结", "为什么", "怎么样", "怎样", "能否", "可否",
  "是不是", "有没有", "多少", "帮我", "告诉", "知道", "一下", "相关", "有关", "其中",
  "主要", "具体", "分别", "包括", "包含", "根据", "依据", "按照", "通过", "对于", "如果",
  "那么", "因为", "所以", "但是", "然后", "还有", "一些", "这些", "那些", "这里", "那里",
  "时候", "方面", "问题", "情况", "方式", "方法", "办法", "要求", "规定", "请", "问",
  // 单字虚词（仅在单字 CJK 串时整词过滤）
  "的", "了", "吗", "呢", "吧", "啊", "呀", "哦", "嗯", "嘛", "是", "在", "和", "与", "及",
  "或", "等", "我", "你", "他", "她", "它", "这", "那", "有", "就", "都", "也", "很", "要",
  "会", "能", "对", "于", "把", "被", "给", "让", "从", "到", "向", "但", "而", "且", "若",
  "则", "其", "之", "所", "者", "为", "以", "中", "上", "下", "里", "后", "前", "时", "请",
  "谁", "哪", "几", "多", "少", "不", "没", "无", "有", "个", "些", "么", "呢", "啊",
]);

const STOP_WORDS_EN = new Set<string>([
  "a", "an", "and", "are", "as", "at", "be", "by", "do", "does", "for", "from", "how", "in",
  "is", "it", "of", "on", "or", "that", "the", "this", "to", "was", "what", "when", "where",
  "which", "who", "why", "will", "with", "can", "could", "should", "would", "about", "into",
]);

/**
 * 分词：NFKC + 小写；ASCII 词（≥2 字符，去英文停用词）；中文连续串取 bigram（单字保留）。
 * `filterStopwords` 为 true 时过滤中文停用词（检索 / 问答用）；false 时仅过滤单字虚词（搜索用，保留「知识」等词）。
 */
function tokenizeKnowledgeText(text: unknown, filterStopwords: boolean): string[] {
  const normalized = asString(text).normalize("NFKC").toLocaleLowerCase();
  const tokens: string[] = [];
  const re = /[a-z0-9]+|[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(normalized))) {
    const part = m[0];
    if (/^[a-z0-9]/.test(part)) {
      if (part.length >= 2 && !STOP_WORDS_EN.has(part)) tokens.push(part);
    } else if (part.length === 1) {
      if (!STOP_WORDS_ZH.has(part)) tokens.push(part);
    } else {
      for (let i = 0; i + 1 < part.length; i++) {
        const bigram = part.slice(i, i + 2);
        if (filterStopwords && STOP_WORDS_ZH.has(bigram)) continue;
        tokens.push(bigram);
      }
    }
  }
  return tokens;
}

function countTokens(tokens: string[]): Map<string, number> {
  const map = new Map<string, number>();
  for (const token of tokens) map.set(token, (map.get(token) ?? 0) + 1);
  return map;
}

/**
 * 在分块中检索与问题最相关的块：中文 bigram / ASCII 词，过滤常见疑问停用词；
 * IDF = log((N+1)/(df+1))+1；得分 = Σ idf ×（content 次数 + heading×2 + note_title×2 + tags×2）；
 * 仅返回得分 > 0 的块，按得分倒序、同分按 note_title / chunk_index 升序；limit 默认 5。
 */
export function retrieveChunks(
  chunks: KnowledgeChunk[],
  question: string,
  limit = 5,
): (KnowledgeChunk & { score: number })[] {
  const list = Array.isArray(chunks) ? chunks : [];
  const total = list.length;
  const max = Number.isFinite(limit) ? Math.max(0, Math.floor(limit)) : 5;
  if (total === 0 || max === 0) return [];
  const queryTokens = Array.from(new Set(tokenizeKnowledgeText(question, true)));
  if (queryTokens.length === 0) return [];

  const fields = list.map((chunk) => ({
    content: countTokens(tokenizeKnowledgeText(chunk?.content ?? "", true)),
    heading: countTokens(tokenizeKnowledgeText(chunk?.heading ?? "", true)),
    title: countTokens(tokenizeKnowledgeText(chunk?.note_title ?? "", true)),
    tags: countTokens(tokenizeKnowledgeText((Array.isArray(chunk?.tags) ? chunk.tags : []).join(" "), true)),
  }));

  const docFreq = new Map<string, number>();
  for (const token of queryTokens) {
    let df = 0;
    for (const field of fields) {
      if (
        field.content.has(token) ||
        field.heading.has(token) ||
        field.title.has(token) ||
        field.tags.has(token)
      ) {
        df++;
      }
    }
    docFreq.set(token, df);
  }

  const scored: { chunk: KnowledgeChunk; score: number }[] = [];
  for (let i = 0; i < total; i++) {
    const field = fields[i];
    let score = 0;
    for (const token of queryTokens) {
      const df = docFreq.get(token) ?? 0;
      const idf = Math.log((total + 1) / (df + 1)) + 1;
      const weight =
        (field.content.get(token) ?? 0) +
        2 * (field.heading.get(token) ?? 0) +
        2 * (field.title.get(token) ?? 0) +
        2 * (field.tags.get(token) ?? 0);
      if (weight > 0) score += idf * weight;
    }
    if (score > 0) scored.push({ chunk: list[i], score });
  }
  scored.sort(
    (a, b) =>
      b.score - a.score ||
      asString(a.chunk.note_title).localeCompare(asString(b.chunk.note_title), "zh-CN") ||
      a.chunk.chunk_index - b.chunk.chunk_index ||
      asString(a.chunk.note_id).localeCompare(asString(b.chunk.note_id), "zh-CN"),
  );
  return scored.slice(0, max).map((item) => ({ ...item.chunk, score: round4(item.score) }));
}

function normalizeSearchNotes(input: KnowledgeSearchInput | { items?: KnowledgeSearchNote[] }): KnowledgeSearchNote[] {
  if (Array.isArray(input)) return input.filter(Boolean);
  if (input && typeof input === "object") {
    const record = input as { notes?: KnowledgeSearchNote[]; items?: KnowledgeSearchNote[] };
    if (Array.isArray(record.notes)) return record.notes.filter(Boolean);
    if (Array.isArray(record.items)) return record.items.filter(Boolean);
  }
  return [];
}

function snippetFallback(note: KnowledgeSearchNote, content: string): string {
  const excerpt = typeof note.excerpt === "string" ? note.excerpt.trim() : "";
  if (excerpt) return truncatePlain(plainText(excerpt, 150), 150);
  const plain = excerptOf(content, note.title, 150);
  if (plain) return plain;
  const fromContent = plainText(content, 150);
  if (fromContent) return fromContent;
  const tags = Array.isArray(note.tags) ? note.tags.filter(Boolean) : [];
  if (tags.length) return `标签：${tags.join("、")}`;
  return asString(note.title);
}

function buildSearchSnippet(
  note: KnowledgeSearchNote,
  content: string,
  hitTokens: { token: string; idf: number }[],
): string {
  if (!content.trim()) return snippetFallback(note, content);
  // 选一个在正文中出现且 IDF 最高（同分取更长 / 更早出现）的查询词作为命中锚点
  const rawLower = content.toLocaleLowerCase();
  let best: { index: number; token: string; idf: number } | null = null;
  for (const item of hitTokens) {
    const index = rawLower.indexOf(item.token);
    if (index < 0) continue;
    if (
      !best ||
      item.idf > best.idf + 1e-9 ||
      (Math.abs(item.idf - best.idf) <= 1e-9 && item.token.length > best.token.length)
    ) {
      best = { index, token: item.token, idf: item.idf };
    }
  }
  if (!best) return snippetFallback(note, content);
  const len = content.length;
  let start = Math.max(0, best.index - 48);
  let end = Math.min(len, best.index + best.token.length + 92);
  if (start > 0 && isLowSurrogate(content.charCodeAt(start))) start--;
  if (end < len && end > 0 && isHighSurrogate(content.charCodeAt(end - 1))) end++;
  const windowText = content.slice(start, end);
  let snippet = plainText(windowText, 150);
  if (!snippet) return snippetFallback(note, content);
  if (start > 0 && !snippet.startsWith("…")) snippet = `…${snippet}`;
  if (end < len && !snippet.endsWith("…")) snippet = `${snippet}…`;
  return snippet;
}

/**
 * 全文搜索笔记：基于正文 / 标题 / 别名 / 标签匹配（中文 bigram、ASCII 词小写；不过滤多字疑问词）。
 * - `notes` 可直接传 `KnowledgeNoteSummary[]`（可带 content），或 `{notes: [...]}`；
 * - 标题、别名、标签命中权重高于正文；同分按标题、id 升序；`total` 为命中总数（截断前）；
 * - snippet 取命中附近约 120–160 字纯文本；仅标题/标签命中时回退为正文摘要；空 query 返回空。
 */
export function searchKnowledgeNotes(
  notes: KnowledgeSearchInput | { items?: KnowledgeSearchNote[] },
  query: string,
  limit = 12,
): KnowledgeSearchResult {
  const list = normalizeSearchNotes(notes);
  const q = asString(query).trim();
  const max = Number.isFinite(limit) ? Math.max(0, Math.floor(limit)) : 12;
  const empty: KnowledgeSearchResult = { query: q, items: [], total: 0 };
  if (!q || list.length === 0) return empty;
  const queryTokens = Array.from(new Set(tokenizeKnowledgeText(q, false)));
  if (queryTokens.length === 0) return empty;

  const total = list.length;
  type Prepared = {
    note: KnowledgeSearchNote;
    title: string;
    titleLower: string;
    aliasesLower: string[];
    tagsLower: string[];
    tags: string[];
    content: string;
    contentLower: string;
    titleTokens: Map<string, number>;
    aliasTokens: Map<string, number>;
    tagTokens: Map<string, number>;
    contentTokens: Map<string, number>;
  };
  const prepared: Prepared[] = list.map((note) => {
    const title = asString(note.title);
    const aliases = Array.isArray(note.aliases) ? note.aliases.map((a) => asString(a)) : [];
    const tags = Array.isArray(note.tags) ? note.tags.map((t) => asString(t)) : [];
    const content = asString(note.content ?? note.excerpt ?? "");
    return {
      note,
      title,
      titleLower: title.normalize("NFKC").toLocaleLowerCase(),
      aliasesLower: aliases.map((a) => a.normalize("NFKC").toLocaleLowerCase()),
      tagsLower: tags.map((t) => t.normalize("NFKC").toLocaleLowerCase()),
      tags,
      content,
      contentLower: content.normalize("NFKC").toLocaleLowerCase(),
      titleTokens: countTokens(tokenizeKnowledgeText(title, false)),
      aliasTokens: countTokens(tokenizeKnowledgeText(aliases.join(" "), false)),
      tagTokens: countTokens(tokenizeKnowledgeText(tags.join(" "), false)),
      contentTokens: countTokens(tokenizeKnowledgeText(content, false)),
    };
  });

  const docFreq = new Map<string, number>();
  for (const token of queryTokens) {
    let df = 0;
    for (const item of prepared) {
      if (
        item.titleTokens.has(token) ||
        item.aliasTokens.has(token) ||
        item.tagTokens.has(token) ||
        item.contentTokens.has(token)
      ) {
        df++;
      }
    }
    docFreq.set(token, df);
  }
  const idfOf = (token: string) => Math.log((total + 1) / ((docFreq.get(token) ?? 0) + 1)) + 1;
  const qNorm = q.normalize("NFKC").toLocaleLowerCase();

  const matched: { item: Prepared; score: number; hitTokens: { token: string; idf: number }[] }[] = [];
  for (const item of prepared) {
    let score = 0;
    const hitTokens: { token: string; idf: number }[] = [];
    for (const token of queryTokens) {
      const idf = idfOf(token);
      const weight =
        (item.titleTokens.get(token) ?? 0) * 5 +
        (item.aliasTokens.get(token) ?? 0) * 4 +
        (item.tagTokens.get(token) ?? 0) * 4 +
        (item.contentTokens.get(token) ?? 0) * 1;
      if (weight > 0) {
        score += idf * weight;
        if (item.contentTokens.has(token)) hitTokens.push({ token, idf });
      }
    }
    // 整词 / 短语命中加成（标题 > 别名 / 标签 > 正文）
    if (item.titleLower === qNorm) score += 15;
    else if (item.titleLower.includes(qNorm)) score += 8;
    if (item.aliasesLower.some((a) => a === qNorm)) score += 8;
    else if (item.aliasesLower.some((a) => a.includes(qNorm))) score += 5;
    if (item.tagsLower.some((t) => t === qNorm)) score += 8;
    else if (item.tagsLower.some((t) => t.includes(qNorm))) score += 4;
    if (item.contentLower.includes(qNorm)) score += 3;
    if (score > 0) matched.push({ item, score, hitTokens });
  }
  if (matched.length === 0) return empty;
  matched.sort(
    (a, b) =>
      b.score - a.score ||
      a.item.title.localeCompare(b.item.title, "zh-CN") ||
      asString(a.item.note.id).localeCompare(asString(b.item.note.id), "zh-CN"),
  );
  const items: KnowledgeSearchItem[] = matched.slice(0, max).map(({ item, score, hitTokens }) => ({
    note_id: asString(item.note.id),
    title: item.title,
    folder: asString(item.note.folder),
    tags: item.tags,
    snippet: buildSearchSnippet(item.note, item.content, hitTokens),
    score: round4(score),
  }));
  return { query: q, items, total: matched.length };
}

/**
 * 从命中块中截取 ≤200 字的连续原文作为引用：尽量从该块的「新内容」起点开始（跳过重叠前缀与标题），
 * 跳过行首列表/引用标记；截断时回退到句末。quote 恒为 chunk.content 的连续子串，因而也存在于笔记正文中。
 */
function pickCitationQuote(
  chunkContent: string,
  localStart: number,
  skipToBoundary: boolean,
): string {
  const content = asString(chunkContent);
  const maxChars = 200;
  if (!content) return "";
  let start = Math.max(0, Math.min(localStart, content.length));
  while (start < content.length && /\s/.test(content[start])) start++;
  if (skipToBoundary && start < content.length) {
    const scanEnd = Math.min(content.length, start + 64);
    for (let i = start; i < scanEnd; i++) {
      if (/[。！？；!?;…\n]/.test(content[i])) {
        let j = i + 1;
        while (j < content.length && /[”’」』）)\]】》"']/.test(content[j])) j++;
        if (content.slice(j).trim().length >= 24) {
          start = j;
          break;
        }
      }
    }
    while (start < content.length && /\s/.test(content[start])) start++;
  }
  // 跳过行首的列表 / 引用标记（保留其余原文）
  for (let guard = 0; guard < 3; guard++) {
    const head = content.slice(start, start + 16);
    const marker = /^(?:>\s?|(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?)/.exec(head);
    if (!marker || marker[0].length === 0) break;
    start += marker[0].length;
  }
  if (start >= content.length) start = 0;
  if (start > 0 && start < content.length && isLowSurrogate(content.charCodeAt(start))) start--;
  let end = Math.min(content.length, start + maxChars);
  if (end < content.length) {
    const minCut = start + 110;
    for (let i = end - 1; i >= minCut; i--) {
      if (/[。！？；!?;\n]/.test(content[i])) {
        end = i + 1;
        break;
      }
    }
  }
  let quote = content.slice(start, end).replace(/\s+$/, "");
  if (!quote) quote = content.slice(0, Math.min(maxChars, content.length)).trim();
  return quote;
}

/**
 * 本地摘录式问答（不调用任何模型、不发起网络请求）：
 * chunkMarkdown → retrieveChunks；无命中返回 insufficient；有命中时 answer 以固定声明开头，
 * 列出 top 2–3 条（《标题》· heading + ≤200 字原文节选）；citations 与 answer 列出的条目一一对应
 * （top 2–3 条，index 1..n，与云端摘录式回退一致）；retrieved_count 为 topK 内的命中块总数；
 * quote 为 chunk.content 的连续节选且必存在于对应笔记正文。
 */
export function buildLocalAskResult(
  question: string,
  notes: KnowledgeAskNote[],
  topK = 5,
): KnowledgeAskResult {
  const q = asString(question).trim();
  const list = Array.isArray(notes) ? notes.filter(Boolean) : [];
  const k = Number.isFinite(topK) && topK > 0 ? Math.floor(topK) : 5;
  const insufficient: KnowledgeAskResult = {
    question: q,
    status: "insufficient",
    answer: LOCAL_ASK_INSUFFICIENT_ANSWER,
    engine: LOCAL_ASK_ENGINE,
    model: "",
    prompt_version: LOCAL_ASK_PROMPT_VERSION,
    citations: [],
    retrieved_count: 0,
    degraded_reason: LOCAL_ASK_DEGRADED_REASON,
  };
  if (!q) return insufficient;

  const allChunks: KnowledgeChunk[] = [];
  const metaByKey = new Map<string, ChunkMeta>();
  for (const note of list) {
    const internal = chunkMarkdownInternal(
      asString(note.content),
      asString(note.title),
      asString(note.id),
      asString(note.folder),
    );
    for (let i = 0; i < internal.chunks.length; i++) {
      const chunk = internal.chunks[i];
      allChunks.push({ ...chunk, tags: Array.isArray(note.tags) ? note.tags : [] });
      metaByKey.set(`${chunk.note_id ?? ""}\u0000${chunk.chunk_index}`, internal.metas[i]);
    }
  }
  if (allChunks.length === 0) return insufficient;
  const hits = retrieveChunks(allChunks, q, k);
  if (hits.length === 0) return insufficient;

  // 与云端摘录式回退保持一致：citations 只包含答案中实际列出的 top 2–3 条（index 1..n），
  // retrieved_count 为本次检索命中的块数（topK 内）；answer 与 citations 一一对应。
  const selected = hits.slice(0, Math.min(3, hits.length));
  const citations: KnowledgeCitation[] = selected.map((hit, i) => {
    const meta = metaByKey.get(`${hit.note_id ?? ""}\u0000${hit.chunk_index}`);
    const quote = pickCitationQuote(hit.content ?? "", meta?.localStart ?? 0, meta?.skipToBoundary ?? false);
    return {
      index: i + 1,
      note_id: hit.note_id ?? "",
      note_title: hit.note_title ?? "",
      folder: hit.folder ?? "",
      heading: hit.heading ?? "",
      quote,
      score: round4(hit.score),
      chunk_index: hit.chunk_index,
    };
  });
  const lines: string[] = [LOCAL_ASK_HEADER, ""];
  for (const citation of citations) {
    const headingPart = citation.heading ? ` · ${citation.heading}` : "";
    lines.push(`[${citation.index}]《${citation.note_title || "未命名笔记"}》${headingPart}`);
    lines.push(citation.quote);
    lines.push("");
  }
  return {
    question: q,
    status: "answered",
    answer: lines.join("\n").trimEnd(),
    engine: LOCAL_ASK_ENGINE,
    model: "",
    prompt_version: LOCAL_ASK_PROMPT_VERSION,
    citations,
    retrieved_count: hits.length,
    degraded_reason: LOCAL_ASK_DEGRADED_REASON,
  };
}

/* -------------------------------------------------------------------------- */
/*                              关系图谱与布局                                  */
/* -------------------------------------------------------------------------- */

function clampNumber(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return (min + max) / 2;
  return value < min ? min : value > max ? max : value;
}

/**
 * 确定性力导向布局：初始圆环 + 150 次斥力 / 弹簧 / 向心迭代（无随机数），
 * 返回带 x/y 的新节点数组，坐标均在 `[0,width] × [0,height]` 内。
 */
export function layoutKnowledgeGraph(
  nodes: KnowledgeGraphNode[],
  edges: KnowledgeGraphEdge[],
  width = 820,
  height = 520,
): KnowledgeGraphNode[] {
  const list = Array.isArray(nodes) ? nodes : [];
  const n = list.length;
  if (n === 0) return [];
  const W = Number.isFinite(width) && width > 0 ? width : 820;
  const H = Number.isFinite(height) && height > 0 ? height : 520;
  const cx = W / 2;
  const cy = H / 2;
  const pad = Math.min(28, Math.min(W, H) * 0.08);
  const radius = Math.min(W, H) * 0.34;
  const indexOf = new Map<string, number>();
  list.forEach((node, i) => {
    if (node && typeof node.id === "string" && !indexOf.has(node.id)) indexOf.set(node.id, i);
  });
  const xs = new Array<number>(n).fill(cx);
  const ys = new Array<number>(n).fill(cy);
  for (let i = 0; i < n; i++) {
    if (n === 1) {
      xs[i] = cx;
      ys[i] = cy;
    } else {
      const angle = (Math.PI * 2 * i) / n - Math.PI / 2;
      xs[i] = cx + Math.cos(angle) * radius;
      ys[i] = cy + Math.sin(angle) * radius;
    }
  }
  const pairs: [number, number][] = [];
  const seenPairs = new Set<string>();
  for (const edge of Array.isArray(edges) ? edges : []) {
    if (!edge) continue;
    const a = indexOf.get(edge.source);
    const b = indexOf.get(edge.target);
    if (a === undefined || b === undefined || a === b) continue;
    const key = a < b ? `${a}|${b}` : `${b}|${a}`;
    if (seenPairs.has(key)) continue;
    seenPairs.add(key);
    pairs.push([a, b]);
  }

  const iterations = n === 1 ? 0 : 150;
  const k = Math.sqrt((W * H) / Math.max(n, 1)) * 0.55;
  const k2 = k * k;
  const gravity = 0.045;
  let temperature = Math.min(W, H) * 0.12;
  const dxs = new Array<number>(n).fill(0);
  const dys = new Array<number>(n).fill(0);
  for (let iteration = 0; iteration < iterations; iteration++) {
    dxs.fill(0);
    dys.fill(0);
    // 斥力（所有节点对）
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        let dx = xs[i] - xs[j];
        let dy = ys[i] - ys[j];
        let dist2 = dx * dx + dy * dy;
        if (dist2 < 0.01) {
          dx = (((i * 7 + j * 13) % 11) - 5) * 0.1 + 0.05;
          dy = (((i * 5 + j * 17) % 13) - 6) * 0.1 + 0.03;
          dist2 = dx * dx + dy * dy;
          if (dist2 < 0.0001) {
            dx = 0.05;
            dy = 0.03;
            dist2 = dx * dx + dy * dy;
          }
        }
        const dist = Math.sqrt(dist2);
        const force = k2 / dist;
        const fx = (dx / dist) * force;
        const fy = (dy / dist) * force;
        dxs[i] += fx;
        dys[i] += fy;
        dxs[j] -= fx;
        dys[j] -= fy;
      }
    }
    // 弹簧引力（仅边）
    for (const [a, b] of pairs) {
      const dx = xs[a] - xs[b];
      const dy = ys[a] - ys[b];
      const dist2 = dx * dx + dy * dy;
      if (dist2 < 0.0001) continue;
      const dist = Math.sqrt(dist2);
      const force = dist2 / k;
      const fx = (dx / dist) * force;
      const fy = (dy / dist) * force;
      dxs[a] -= fx;
      dys[a] -= fy;
      dxs[b] += fx;
      dys[b] += fy;
    }
    // 向心
    for (let i = 0; i < n; i++) {
      dxs[i] += (cx - xs[i]) * gravity;
      dys[i] += (cy - ys[i]) * gravity;
    }
    // 按温度限幅更新并夹在画布内
    for (let i = 0; i < n; i++) {
      const fx = dxs[i];
      const fy = dys[i];
      const length = Math.sqrt(fx * fx + fy * fy);
      if (!Number.isFinite(length) || length <= 0) continue;
      const step = Math.min(length, temperature);
      xs[i] = clampNumber(xs[i] + (fx / length) * step, pad, W - pad);
      ys[i] = clampNumber(ys[i] + (fy / length) * step, pad, H - pad);
    }
    temperature *= 0.985;
  }
  return list.map((node, i) => ({
    ...node,
    x: Math.round(clampNumber(xs[i], 0, W) * 100) / 100,
    y: Math.round(clampNumber(ys[i], 0, H) * 100) / 100,
  }));
}

/**
 * 构建笔记关系图：节点为笔记（最多 100 个，优先连接数高者），边来自 `links[].target_id`（目标存在；
 * 忽略自环；同一对笔记的重复/双向链接合并为一条，保留首次出现方向）；degree 为最终图中关联边数；
 * group 按一级 folder 分组编号（根目录优先为 0）；坐标为确定性力导向布局结果。
 */
export function buildKnowledgeGraph(
  notes: KnowledgeGraphNote[],
  width = 820,
  height = 520,
): KnowledgeGraph {
  const list = (Array.isArray(notes) ? notes : []).filter((note) => note && typeof note.id === "string");
  const byId = new Map<string, KnowledgeGraphNote>();
  for (const note of list) {
    if (!byId.has(note.id)) byId.set(note.id, note);
  }
  if (byId.size === 0) return { nodes: [], edges: [] };

  const allEdges: KnowledgeGraphEdge[] = [];
  const seenPairs = new Set<string>();
  const fullDegree = new Map<string, number>();
  for (const note of list) {
    for (const link of Array.isArray(note.links) ? note.links : []) {
      const targetId = link?.target_id;
      if (!targetId || targetId === note.id || !byId.has(targetId)) continue;
      const key = note.id < targetId ? `${note.id}\u0000${targetId}` : `${targetId}\u0000${note.id}`;
      if (seenPairs.has(key)) continue;
      seenPairs.add(key);
      allEdges.push({ source: note.id, target: targetId });
      fullDegree.set(note.id, (fullDegree.get(note.id) ?? 0) + 1);
      fullDegree.set(targetId, (fullDegree.get(targetId) ?? 0) + 1);
    }
  }

  const ordered = Array.from(byId.values()).map((note, index) => ({
    note,
    index,
    degree: fullDegree.get(note.id) ?? 0,
  }));
  ordered.sort((a, b) => b.degree - a.degree || a.index - b.index);
  const selected = ordered.slice(0, 100).map((entry) => entry.note);
  const selectedIds = new Set(selected.map((note) => note.id));
  const edges = allEdges.filter((edge) => selectedIds.has(edge.source) && selectedIds.has(edge.target));
  const degree = new Map<string, number>();
  for (const edge of edges) {
    degree.set(edge.source, (degree.get(edge.source) ?? 0) + 1);
    degree.set(edge.target, (degree.get(edge.target) ?? 0) + 1);
  }

  const topFolder = (folder: unknown): string => {
    const first = asString(folder)
      .replace(/\\/g, "/")
      .split("/")
      .map((part) => part.trim())
      .filter(Boolean)[0];
    return first ?? "";
  };
  const folderKeys = Array.from(new Set(selected.map((note) => topFolder(note.folder))));
  folderKeys.sort((a, b) => (a === "" ? -1 : b === "" ? 1 : a.localeCompare(b, "zh-CN")));
  const groupOf = new Map<string, number>();
  folderKeys.forEach((key, index) => groupOf.set(key, index));

  const baseNodes: KnowledgeGraphNode[] = selected.map((note) => ({
    id: note.id,
    title: asString(note.title),
    folder: asString(note.folder),
    tags: Array.isArray(note.tags) ? note.tags.map((tag) => asString(tag)) : [],
    degree: degree.get(note.id) ?? 0,
    x: 0,
    y: 0,
    group: groupOf.get(topFolder(note.folder)) ?? 0,
  }));
  const nodes = layoutKnowledgeGraph(baseNodes, edges, width, height);
  return { nodes, edges };
}
