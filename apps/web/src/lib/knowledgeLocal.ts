// 本地知识库适配层（CR-20261222-383）：「不随账号转移」模式。
// 只读写用户通过 File System Access API 选择的本地文件夹中的 .md / .markdown 文件；
// 浏览器 IndexedDB 仅保存目录句柄与知识库登记信息（按登录用户 owner_user_id 隔离显示）；
// 本文件不发起任何网络请求、不上传笔记内容，也不删除用户的本地文件（删除知识库只移除登记）。

import {
  buildLocalAskResult,
  composeMarkdownFile,
  computeBacklinkIndex,
  excerptOf,
  isLocalKnowledgeId,
  LOCAL_ID_PREFIX,
  MAX_ALIAS_CHARS,
  MAX_ALIASES,
  MAX_BASE_DESCRIPTION_CHARS,
  MAX_BASE_NAME_CHARS,
  MAX_IMPORT_NOTES,
  MAX_LOCAL_BASES,
  MAX_LOCAL_NOTES,
  MAX_NOTE_CHARS,
  MAX_QUESTION_CHARS,
  MAX_SCAN_DEPTH,
  MAX_SCAN_FILE_BYTES,
  MAX_SCAN_FILES,
  MAX_TAG_CHARS,
  MAX_TAGS,
  normalizeTitle,
  parseFrontmatter,
  relativePathToTitle,
  resolveLinks,
  rewriteWikiLinks,
  searchKnowledgeNotes,
  splitFolderAndTitle,
  titleToRelativePath,
  validateFolder,
  validateTitle,
  type KnowledgeAskResult,
  type KnowledgeBacklink,
  type KnowledgeBase,
  type KnowledgeImportItem,
  type KnowledgeImportResult,
  type KnowledgeLink,
  type KnowledgeNoteDetail,
  type KnowledgeNoteInput,
  type KnowledgeNoteSummary,
  type KnowledgePermission,
  type KnowledgeSearchResult,
} from "./knowledge";

// 页面既可从 knowledge.ts 也可从本模块导入这两个符号
export { isLocalKnowledgeId, LOCAL_ID_PREFIX } from "./knowledge";

/* -------------------------------------------------------------------------- */
/*                                  常量与错误                                  */
/* -------------------------------------------------------------------------- */

export const LOCAL_INDEXED_DB = "idca-knowledge-local";
export const LOCAL_VAULTS_STORE = "vaults";
export const LOCAL_KNOWLEDGE_DB_VERSION = 1;

export type LocalKnowledgeErrorCode =
  | "unsupported"
  | "cancelled"
  | "permission"
  | "invalid"
  | "duplicate"
  | "not_found"
  | "io"
  | "limit";

const LOCAL_ERROR_DEFAULT_MESSAGE: Record<LocalKnowledgeErrorCode, string> = {
  unsupported: "当前浏览器不支持本地文件夹访问，请使用最新版 Chrome 或 Edge。",
  cancelled: "已取消选择文件夹。",
  permission: "尚未获得本地文件夹的访问权限，请授权后再试。",
  invalid: "输入内容不合法。",
  duplicate: "已存在同名笔记或文件。",
  not_found: "本地知识库或笔记不存在。",
  io: "读写本地文件夹失败，请重试。",
  limit: "超出本地知识库数量限制。",
};

/** 本地知识库错误：`code` 供 UI 区分取消（静默）/ 权限 / 重名 / 不存在等；`message` 为中文可读提示。 */
export class LocalKnowledgeError extends Error {
  code: LocalKnowledgeErrorCode;

  constructor(code: LocalKnowledgeErrorCode, message?: string) {
    super(message || LOCAL_ERROR_DEFAULT_MESSAGE[code] || "本地知识库操作失败。");
    this.name = "LocalKnowledgeError";
    this.code = code;
    Object.setPrototypeOf(this, new.target.prototype);
  }
}

/* -------------------------------------------------------------------------- */
/*                    最小 File System Access 接口（兼容 mock）                 */
/* -------------------------------------------------------------------------- */

type FsPermissionState = "granted" | "prompt" | "denied";
type FsPermissionMode = "read" | "readwrite";
type FsPermissionDescriptor = { mode: FsPermissionMode };

type FsWritableLike = {
  write: (data: string | Blob | BufferSource | ArrayBuffer | ArrayBufferView) => Promise<void> | void;
  close: () => Promise<void>;
  abort?: () => Promise<void>;
};

type FsFileLike = {
  text: () => Promise<string>;
  lastModified?: number;
  size?: number;
  name?: string;
};

type FsFileHandleLike = {
  kind?: "file";
  name?: string;
  getFile: () => Promise<FsFileLike>;
  createWritable: (options?: { keepExistingData?: boolean }) => Promise<FsWritableLike>;
};

type FsDirectoryHandleLike = {
  kind?: "directory";
  name?: string;
  queryPermission?: (descriptor?: FsPermissionDescriptor) => Promise<FsPermissionState>;
  requestPermission?: (descriptor?: FsPermissionDescriptor) => Promise<FsPermissionState>;
  entries: () => AsyncIterable<[string, FsEntryLike]> | Iterable<[string, FsEntryLike]>;
  values?: () => AsyncIterable<FsEntryLike> | Iterable<FsEntryLike>;
  getDirectoryHandle: (name: string, options?: { create?: boolean }) => Promise<FsDirectoryHandleLike>;
  getFileHandle: (name: string, options?: { create?: boolean }) => Promise<FsFileHandleLike>;
  removeEntry: (name: string, options?: { recursive?: boolean }) => Promise<void>;
};

type FsEntryLike = FsFileHandleLike | FsDirectoryHandleLike;

/** IndexedDB `vaults` store 中保存的登记记录（目录句柄通过 structured clone 存储）。 */
type VaultRecord = {
  id: string;
  owner_user_id: string;
  name: string;
  description: string;
  handle: FileSystemDirectoryHandle;
  folder_name: string;
  created_at: string;
  updated_at: string;
  note_count: number;
  char_count: number;
};

/* -------------------------------------------------------------------------- */
/*                                 小工具                                      */
/* -------------------------------------------------------------------------- */

function toText(value: unknown): string {
  if (value === undefined || value === null) return "";
  return typeof value === "string" ? value : String(value);
}

function stripBom(text: string): string {
  return text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
}

function isoNow(): string {
  return new Date().toISOString();
}

function isoFromMs(ms: number): string {
  try {
    return new Date(ms).toISOString();
  } catch {
    return isoNow();
  }
}

/** 读取 File.lastModified（毫秒）；缺失或非正数时回退当前时间。 */
function fileModifiedMs(file: { lastModified?: number } | null | undefined, fallback = Date.now()): number {
  const ms = file && typeof file.lastModified === "number" && Number.isFinite(file.lastModified) && file.lastModified > 0 ? file.lastModified : fallback;
  return ms;
}

function errorMessage(err: unknown): string {
  if (err instanceof LocalKnowledgeError) return err.message;
  if (err instanceof Error && err.message) return err.message;
  return typeof err === "string" ? err : "未知错误";
}

function isNotFoundError(err: unknown): boolean {
  if (!err || typeof err !== "object") return false;
  const e = err as { name?: string; message?: string };
  if (e.name === "NotFoundError" || e.name === "TypeMismatchError") return true;
  const message = String(e.message ?? "").toLocaleLowerCase();
  return message.includes("not found") || message.includes("notfound") || message.includes("不存在");
}

function toLocalError(err: unknown, fallbackMessage: string): LocalKnowledgeError {
  if (err instanceof LocalKnowledgeError) return err;
  const name = err && typeof err === "object" ? String((err as { name?: unknown }).name ?? "") : "";
  if (name === "AbortError") return new LocalKnowledgeError("cancelled", "已取消操作。");
  if (name === "NotAllowedError" || name === "SecurityError") {
    return new LocalKnowledgeError("permission", "浏览器未授予本地文件夹访问权限，请重试并在提示中选择允许。");
  }
  if (name === "QuotaExceededError") {
    return new LocalKnowledgeError("limit", "浏览器本地存储空间不足，无法保存登记信息。");
  }
  const detail = errorMessage(err);
  return new LocalKnowledgeError("io", detail && detail !== "未知错误" ? `${fallbackMessage}：${detail}` : `${fallbackMessage}。`);
}

/** 统一把未知异常包装为 LocalKnowledgeError（已是 LocalKnowledgeError 的原样抛出）。 */
async function guard<T>(work: () => Promise<T>, fallbackMessage: string): Promise<T> {
  try {
    return await work();
  } catch (err) {
    if (err instanceof LocalKnowledgeError) throw err;
    throw toLocalError(err, fallbackMessage);
  }
}

function requireUserId(userId: unknown): string {
  const uid = toText(userId).trim();
  if (!uid) throw new LocalKnowledgeError("invalid", "无法识别当前登录账号，请重新登录后再试。");
  return uid;
}

function newLocalBaseId(): string {
  const cryptoObj = (globalThis as unknown as { crypto?: { randomUUID?: () => string } }).crypto;
  if (cryptoObj && typeof cryptoObj.randomUUID === "function") return `${LOCAL_ID_PREFIX}${cryptoObj.randomUUID()}`;
  return `${LOCAL_ID_PREFIX}${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

/* -------------------------------------------------------------------------- */
/*                               IndexedDB 访问                                */
/* -------------------------------------------------------------------------- */

function requestResult<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("IndexedDB 请求失败"));
  });
}

function openVaultDb(): Promise<IDBDatabase> {
  if (typeof indexedDB === "undefined") {
    return Promise.reject(
      new LocalKnowledgeError("unsupported", "当前浏览器不支持本地存储（IndexedDB），无法登记本地知识库。"),
    );
  }
  return new Promise<IDBDatabase>((resolve, reject) => {
    let request: IDBOpenDBRequest;
    try {
      request = indexedDB.open(LOCAL_INDEXED_DB, LOCAL_KNOWLEDGE_DB_VERSION);
    } catch (err) {
      reject(err);
      return;
    }
    request.onupgradeneeded = () => {
      try {
        const db = request.result;
        const names = db.objectStoreNames as unknown as {
          contains?: (name: string) => boolean;
          length?: number;
          [index: number]: string;
        };
        let exists = false;
        if (names && typeof names.contains === "function") exists = names.contains(LOCAL_VAULTS_STORE);
        else if (names && typeof names.length === "number") {
          for (let i = 0; i < names.length; i++) {
            if (names[i] === LOCAL_VAULTS_STORE) exists = true;
          }
        }
        if (!exists) db.createObjectStore(LOCAL_VAULTS_STORE, { keyPath: "id" });
      } catch (err) {
        reject(err);
      }
    };
    request.onsuccess = () => {
      const db = request.result;
      try {
        // 其他标签页升级数据库版本时主动释放连接，下次调用会重新打开
        db.onversionchange = () => {
          try {
            db.close();
          } catch {
            /* ignore */
          }
        };
      } catch {
        /* ignore */
      }
      resolve(db);
    };
    request.onerror = () => reject(request.error ?? new Error("无法打开本地知识库登记数据库"));
    request.onblocked = () => {
      /* 等待其他标签页释放旧连接；不主动失败 */
    };
  });
}

/** 每次操作打开连接、操作结束在 finally 中可靠 close，避免连接泄漏。 */
async function withVaultDb<T>(work: (db: IDBDatabase) => Promise<T>): Promise<T> {
  const db = await openVaultDb();
  try {
    return await work(db);
  } finally {
    try {
      db.close();
    } catch {
      /* ignore */
    }
  }
}

async function readAllVaultRecords(): Promise<VaultRecord[]> {
  return withVaultDb(async (db) => {
    const tx = db.transaction(LOCAL_VAULTS_STORE, "readonly");
    const store = tx.objectStore(LOCAL_VAULTS_STORE);
    if (typeof store.getAll === "function") {
      const result = await requestResult(store.getAll());
      return Array.isArray(result) ? (result as VaultRecord[]) : [];
    }
    // 兼容没有 getAll 的实现：游标遍历
    return new Promise<VaultRecord[]>((resolve, reject) => {
      const out: VaultRecord[] = [];
      const request = store.openCursor();
      request.onsuccess = () => {
        const cursor = request.result;
        if (cursor) {
          out.push(cursor.value as VaultRecord);
          cursor.continue();
        } else {
          resolve(out);
        }
      };
      request.onerror = () => reject(request.error ?? new Error("读取本地知识库登记失败"));
    });
  });
}

async function readVaultRecord(id: string): Promise<VaultRecord | undefined> {
  return withVaultDb(async (db) => {
    const tx = db.transaction(LOCAL_VAULTS_STORE, "readonly");
    const store = tx.objectStore(LOCAL_VAULTS_STORE);
    const result = await requestResult(store.get(id));
    return result ? (result as VaultRecord) : undefined;
  });
}

async function putVaultRecord(record: VaultRecord): Promise<void> {
  await withVaultDb(async (db) => {
    const tx = db.transaction(LOCAL_VAULTS_STORE, "readwrite");
    const store = tx.objectStore(LOCAL_VAULTS_STORE);
    await requestResult(store.put(record));
  });
}

async function deleteVaultRecord(id: string): Promise<void> {
  await withVaultDb(async (db) => {
    const tx = db.transaction(LOCAL_VAULTS_STORE, "readwrite");
    const store = tx.objectStore(LOCAL_VAULTS_STORE);
    await requestResult(store.delete(id));
  });
}

/* -------------------------------------------------------------------------- */
/*                              权限 / 句柄 / 基础视图                           */
/* -------------------------------------------------------------------------- */

/** 查询目录权限：缺少 queryPermission 的 mock / 非 Chromium 实现视为 granted；抛错视为 unavailable。 */
async function queryDirPermission(
  handle: FsDirectoryHandleLike | null | undefined,
  mode: FsPermissionMode = "readwrite",
): Promise<KnowledgePermission> {
  if (!handle || typeof handle.queryPermission !== "function") return "granted";
  try {
    const state = await handle.queryPermission({ mode });
    if (state === "granted" || state === "prompt" || state === "denied") return state;
    return "prompt";
  } catch {
    return "unavailable";
  }
}

async function requireGranted(record: VaultRecord): Promise<FsDirectoryHandleLike> {
  const handle = record.handle as unknown as FsDirectoryHandleLike | undefined;
  if (!handle || typeof handle.getFileHandle !== "function" || typeof handle.entries !== "function") {
    throw new LocalKnowledgeError("not_found", "本地文件夹句柄已失效，请点击「重新绑定文件夹」重新选择。");
  }
  const permission = await queryDirPermission(handle, "readwrite");
  if (permission !== "granted") {
    throw new LocalKnowledgeError(
      "permission",
      "尚未获得本地文件夹的访问权限，请点击「授权并打开」并在浏览器提示中选择允许访问。",
    );
  }
  return handle;
}

async function getOwnedRecord(userId: unknown, kbId: unknown): Promise<VaultRecord> {
  const uid = requireUserId(userId);
  const id = typeof kbId === "string" ? kbId : "";
  if (!id || !isLocalKnowledgeId(id)) {
    throw new LocalKnowledgeError("not_found", "本地知识库不存在，或不属于当前账号。");
  }
  const record = await readVaultRecord(id);
  // 不同账号在同一浏览器中互不可见：不属于当前用户的登记一律按不存在处理
  if (!record || record.owner_user_id !== uid) {
    throw new LocalKnowledgeError("not_found", "本地知识库不存在，或不属于当前账号。");
  }
  return record;
}

function baseFromRecord(record: VaultRecord, permission: KnowledgePermission): KnowledgeBase {
  const folderName = record.folder_name || (record.handle && typeof record.handle.name === "string" ? record.handle.name : "");
  return {
    id: record.id,
    name: record.name,
    description: record.description ?? "",
    mode: "local",
    note_count: typeof record.note_count === "number" && Number.isFinite(record.note_count) ? record.note_count : 0,
    char_count: typeof record.char_count === "number" && Number.isFinite(record.char_count) ? record.char_count : 0,
    created_at: record.created_at,
    updated_at: record.updated_at,
    folder_name: folderName,
    permission,
  };
}

function validateBaseName(raw: unknown): string {
  const original = toText(raw);
  if (/[\u0000-\u001f\u007f]/.test(original)) {
    throw new LocalKnowledgeError("invalid", "知识库名称不能包含控制字符或换行。");
  }
  const value = original.replace(/\s+/g, " ").trim();
  if (!value) throw new LocalKnowledgeError("invalid", "知识库名称不能为空。");
  if (value.length > MAX_BASE_NAME_CHARS) {
    throw new LocalKnowledgeError("invalid", `知识库名称不能超过 ${MAX_BASE_NAME_CHARS} 个字符。`);
  }
  return value;
}

function validateBaseDescription(raw: unknown): string {
  const value = toText(raw).replace(/\r\n?/g, "\n").trim();
  if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(value)) {
    throw new LocalKnowledgeError("invalid", "知识库说明不能包含控制字符。");
  }
  if (value.length > MAX_BASE_DESCRIPTION_CHARS) {
    throw new LocalKnowledgeError("invalid", `知识库说明不能超过 ${MAX_BASE_DESCRIPTION_CHARS} 个字符。`);
  }
  return value;
}

/* -------------------------------------------------------------------------- */
/*                                文件系统读写                                  */
/* -------------------------------------------------------------------------- */

function dirSegments(folder: string): string[] {
  return toText(folder)
    .replace(/\\/g, "/")
    .split("/")
    .map((segment) => segment.trim())
    .filter(Boolean);
}

async function resolveDirectory(
  root: FsDirectoryHandleLike,
  folder: string,
  create = false,
): Promise<FsDirectoryHandleLike> {
  let current = root;
  for (const segment of dirSegments(folder)) {
    current = create
      ? await current.getDirectoryHandle(segment, { create: true })
      : await current.getDirectoryHandle(segment);
  }
  return current;
}

function normalizeNoteId(noteId: unknown): string {
  return toText(noteId)
    .replace(/\\/g, "/")
    .replace(/^\.?\/+/, "")
    .replace(/\/+/g, "/");
}

function lastPathSegment(relPath: string): string {
  const path = normalizeNoteId(relPath);
  return path.slice(path.lastIndexOf("/") + 1);
}

function folderOfRelPath(relPath: string): string {
  const path = normalizeNoteId(relPath);
  const slash = path.lastIndexOf("/");
  return slash >= 0 ? path.slice(0, slash) : "";
}

async function fileHandleIfExists(dir: FsDirectoryHandleLike, fileName: string): Promise<FsFileHandleLike | null> {
  try {
    return await dir.getFileHandle(fileName);
  } catch {
    return null;
  }
}

/** 按相对路径写入文本（自动逐级创建目录），返回写入后重新读取的 lastModified。 */
async function writeByRelPath(root: FsDirectoryHandleLike, relPath: string, text: string): Promise<number> {
  const normalized = normalizeNoteId(relPath);
  const folder = folderOfRelPath(normalized);
  const fileName = lastPathSegment(normalized);
  const dir = await resolveDirectory(root, folder, true);
  return writeTextFile(dir, fileName, text);
}

async function removeByRelPath(root: FsDirectoryHandleLike, relPath: string): Promise<void> {
  const normalized = normalizeNoteId(relPath);
  const folder = folderOfRelPath(normalized);
  const fileName = lastPathSegment(normalized);
  const dir = await resolveDirectory(root, folder, false);
  await dir.removeEntry(fileName);
}

async function writeTextFile(dir: FsDirectoryHandleLike, fileName: string, text: string): Promise<number> {
  const fileHandle = await dir.getFileHandle(fileName, { create: true });
  const writable = await fileHandle.createWritable();
  try {
    await writable.write(text);
    await writable.close();
  } catch (err) {
    try {
      if (typeof writable.abort === "function") await writable.abort();
    } catch {
      /* ignore */
    }
    throw err;
  }
  try {
    const file = await fileHandle.getFile();
    return fileModifiedMs(file);
  } catch {
    return Date.now();
  }
}

/* -------------------------------------------------------------------------- */
/*                                  扫描                                       */
/* -------------------------------------------------------------------------- */

type ScannedNote = {
  id: string;
  title: string;
  folder: string;
  tags: string[];
  aliases: string[];
  extra_frontmatter: string;
  content: string;
  excerpt: string;
  char_count: number;
  links: KnowledgeLink[];
  backlinks: KnowledgeBacklink[];
  created_at: string;
  updated_at: string;
};

function classifyEntry(name: string, entry: FsEntryLike): "directory" | "file" | "other" {
  const candidate = entry as unknown as {
    kind?: string;
    getFile?: unknown;
    entries?: unknown;
    values?: unknown;
    getFileHandle?: unknown;
    getDirectoryHandle?: unknown;
  };
  if (candidate.kind === "directory") return "directory";
  if (candidate.kind === "file") return "file";
  if (
    typeof candidate.entries === "function" ||
    typeof candidate.values === "function" ||
    typeof candidate.getFileHandle === "function" ||
    typeof candidate.getDirectoryHandle === "function"
  ) {
    return "directory";
  }
  if (typeof candidate.getFile === "function") return "file";
  if (/\.(md|markdown|txt)$/i.test(name)) return "file";
  return "other";
}

/**
 * 本地文件正文：composeMarkdownFile 会确保文件末尾换行；读取时去掉这一个由写盘追加的换行，
 * 使「保存什么、读回什么」保持一致（parseFrontmatter 本身仍原样保留正文）。
 */
function contentFromFile(fmContent: string): string {
  if (fmContent.endsWith("\r\n")) return fmContent.slice(0, -2);
  if (fmContent.endsWith("\n") || fmContent.endsWith("\r")) return fmContent.slice(0, -1);
  return fmContent;
}

/**
 * 递归扫描本地文件夹：忽略 `.` 开头目录与 node_modules；只读 .md/.markdown；深度 ≤8、文件数 ≤1000、
 * 单文件 ≤1 MB；读取失败的文件跳过并 console.warn；按相对路径排序；标题=文件名去扩展名。
 * 重复标题全部保留；links 解析时同标题以「最短路径优先、同长度按路径」为准。
 */
async function scanVault(root: FsDirectoryHandleLike): Promise<ScannedNote[]> {
  type RawNote = {
    id: string;
    title: string;
    folder: string;
    tags: string[];
    aliases: string[];
    extra_frontmatter: string;
    content: string;
    created_at: string;
    updated_at: string;
  };
  const rawNotes: RawNote[] = [];
  let filesSeen = 0;
  let truncated = false;

  const walk = async (dir: FsDirectoryHandleLike, relDir: string, depth: number): Promise<void> => {
    let iterable: AsyncIterable<[string, FsEntryLike]> | Iterable<[string, FsEntryLike]>;
    try {
      iterable = dir.entries();
    } catch (err) {
      console.warn("[knowledgeLocal] 无法枚举目录，已跳过：", relDir || "(根目录)", err);
      return;
    }
    try {
      for await (const pair of iterable as AsyncIterable<[string, FsEntryLike]>) {
        if (!pair) continue;
        const name = toText(pair[0]);
        const entry = pair[1];
        if (!name || !entry) continue;
        const kind = classifyEntry(name, entry);
        if (kind === "directory") {
          if (name.startsWith(".") || name.toLocaleLowerCase() === "node_modules") continue;
          if (depth + 1 > MAX_SCAN_DEPTH) continue;
          const childRel = relDir ? `${relDir}/${name}` : name;
          try {
            await walk(entry as FsDirectoryHandleLike, childRel, depth + 1);
          } catch (err) {
            console.warn("[knowledgeLocal] 读取子目录失败，已跳过：", childRel, err);
          }
        } else if (kind === "file") {
          if (!/\.(md|markdown)$/i.test(name)) continue;
          if (filesSeen >= MAX_SCAN_FILES) {
            truncated = true;
            continue;
          }
          filesSeen++;
          const relPath = relDir ? `${relDir}/${name}` : name;
          try {
            const fileHandle = entry as FsFileHandleLike;
            const file = await fileHandle.getFile();
            const declaredSize = typeof file.size === "number" && Number.isFinite(file.size) ? file.size : -1;
            if (declaredSize > MAX_SCAN_FILE_BYTES) {
              console.warn(`[knowledgeLocal] 文件超过 1 MB，已跳过：${relPath}`);
              continue;
            }
            const raw = await file.text();
            if (declaredSize < 0) {
              let bytes = raw.length;
              try {
                if (typeof TextEncoder !== "undefined") bytes = new TextEncoder().encode(raw).length;
              } catch {
                bytes = raw.length * 3;
              }
              if (bytes > MAX_SCAN_FILE_BYTES) {
                console.warn(`[knowledgeLocal] 文件超过 1 MB，已跳过：${relPath}`);
                continue;
              }
            }
            const fm = parseFrontmatter(raw);
            const content = contentFromFile(fm.content);
            const title = normalizeTitle(relativePathToTitle(name)) || "未命名笔记";
            const iso = isoFromMs(fileModifiedMs(file));
            rawNotes.push({
              id: relPath,
              title,
              folder: relDir,
              tags: fm.tags,
              aliases: fm.aliases,
              extra_frontmatter: fm.extraFrontmatter,
              content,
              created_at: iso,
              updated_at: iso,
            });
          } catch (err) {
            console.warn(`[knowledgeLocal] 读取笔记失败，已跳过：${relPath}`, err);
          }
        }
      }
    } catch (err) {
      console.warn("[knowledgeLocal] 枚举目录中断：", relDir || "(根目录)", err);
    }
  };

  await walk(root, "", 0);
  if (truncated) {
    console.warn(`[knowledgeLocal] 笔记数量超过 ${MAX_SCAN_FILES} 篇，仅加载前 ${MAX_SCAN_FILES} 篇。`);
  }
  rawNotes.sort((a, b) => a.id.localeCompare(b.id, "zh-CN"));

  // 链接解析用元数据：最短路径优先（同长度按路径），重复标题时以先出现者为准
  const linkMeta = rawNotes
    .slice()
    .sort((a, b) => a.id.length - b.id.length || a.id.localeCompare(b.id, "zh-CN"))
    .map((note) => ({ id: note.id, title: note.title, aliases: note.aliases }));
  const backlinkIndex = computeBacklinkIndex(rawNotes);

  return rawNotes.map((note) => ({
    ...note,
    excerpt: excerptOf(note.content, note.title),
    char_count: note.content.length,
    links: resolveLinks(note.content, linkMeta),
    backlinks: backlinkIndex.get(note.id) ?? [],
  }));
}

/** 刷新登记中的统计缓存（note_count / char_count / updated_at）；写失败不影响主流程。 */
async function persistStats(record: VaultRecord, notes: ScannedNote[], touch: boolean): Promise<VaultRecord> {
  let charCount = 0;
  let latest = record.updated_at || "";
  for (const note of notes) {
    charCount += note.char_count;
    if (note.updated_at > latest) latest = note.updated_at;
  }
  if (touch) {
    const now = isoNow();
    if (now > latest) latest = now;
  }
  const next: VaultRecord = {
    ...record,
    note_count: notes.length,
    char_count: charCount,
    updated_at: latest || isoNow(),
    folder_name: record.folder_name || (record.handle && typeof record.handle.name === "string" ? record.handle.name : ""),
  };
  const changed =
    next.note_count !== record.note_count ||
    next.char_count !== record.char_count ||
    next.updated_at !== record.updated_at ||
    next.folder_name !== record.folder_name;
  if (changed) {
    try {
      await putVaultRecord(next);
    } catch (err) {
      console.warn("[knowledgeLocal] 更新知识库统计缓存失败（不影响本次操作）", err);
    }
  }
  return next;
}

function summaryOf(note: ScannedNote, kbId: string): KnowledgeNoteSummary {
  return {
    id: note.id,
    kb_id: kbId,
    title: note.title,
    folder: note.folder,
    tags: [...note.tags],
    aliases: [...note.aliases],
    excerpt: note.excerpt,
    char_count: note.char_count,
    links: note.links.map((link) => ({ ...link })),
    created_at: note.created_at,
    updated_at: note.updated_at,
    version: 1,
  };
}

function detailOf(note: ScannedNote, kbId: string): KnowledgeNoteDetail {
  return {
    ...summaryOf(note, kbId),
    content: note.content,
    extra_frontmatter: note.extra_frontmatter,
    backlinks: note.backlinks.map((item) => ({ ...item })),
  };
}

/* -------------------------------------------------------------------------- */
/*                              笔记输入校验 / 草稿                             */
/* -------------------------------------------------------------------------- */

type NoteDraft = {
  title: string;
  folder: string;
  content: string;
  tags: string[];
  aliases: string[];
  extra_frontmatter: string;
};

function cleanStringList(raw: unknown, kind: "tags" | "aliases"): string[] {
  if (raw === undefined || raw === null) return [];
  if (!Array.isArray(raw)) {
    throw new LocalKnowledgeError("invalid", `${kind === "tags" ? "标签" : "别名"}必须是字符串数组。`);
  }
  const label = kind === "tags" ? "标签" : "别名";
  const maxCount = kind === "tags" ? MAX_TAGS : MAX_ALIASES;
  const maxChars = kind === "tags" ? MAX_TAG_CHARS : MAX_ALIAS_CHARS;
  const out: string[] = [];
  const seen = new Set<string>();
  for (const item of raw) {
    if (item === undefined || item === null) continue;
    if (typeof item !== "string") throw new LocalKnowledgeError("invalid", `${label}必须是字符串。`);
    let value = item.replace(/[\r\n\t]+/g, " ").trim();
    if (kind === "tags") value = value.replace(/^#+/, "").trim();
    if (!value) continue;
    if (value.length > maxChars) {
      throw new LocalKnowledgeError("invalid", `单个${label}不能超过 ${maxChars} 个字符。`);
    }
    const key = value.toLocaleLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(value);
  }
  if (out.length > maxCount) throw new LocalKnowledgeError("invalid", `${label}最多 ${maxCount} 个。`);
  return out;
}

function validateContent(raw: unknown): string {
  const content = raw === undefined || raw === null ? "" : typeof raw === "string" ? raw : String(raw);
  if (content.length > MAX_NOTE_CHARS) {
    throw new LocalKnowledgeError("invalid", `笔记正文不能超过 ${MAX_NOTE_CHARS} 个字符。`);
  }
  return content;
}

function normalizeExtraForWrite(raw: unknown): string {
  const text = stripBom(toText(raw)).replace(/\r\n?/g, "\n");
  const lines = text.split("\n");
  while (lines.length && !lines[0].trim()) lines.shift();
  while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
  const result = lines.join("\n");
  if (/^[ \t]*(?:---|\.\.\.)[ \t]*$/m.test(result)) {
    throw new LocalKnowledgeError("invalid", "附加 frontmatter 不能包含 --- 或 ... 分隔行。");
  }
  return result;
}

function draftForCreate(input: KnowledgeNoteInput): NoteDraft {
  if (!input || typeof input !== "object") throw new LocalKnowledgeError("invalid", "笔记内容不能为空。");
  const titleCheck = validateTitle(input.title);
  if (!titleCheck.ok || !titleCheck.value) {
    throw new LocalKnowledgeError("invalid", titleCheck.error ?? "笔记标题不合法。");
  }
  const folderCheck = validateFolder(input.folder ?? "");
  if (!folderCheck.ok) throw new LocalKnowledgeError("invalid", folderCheck.error ?? "文件夹路径不合法。");
  return {
    title: titleCheck.value,
    folder: folderCheck.value ?? "",
    content: validateContent(input.content ?? ""),
    tags: cleanStringList(input.tags, "tags"),
    aliases: cleanStringList(input.aliases, "aliases"),
    extra_frontmatter: normalizeExtraForWrite(input.extra_frontmatter ?? ""),
  };
}

function draftForUpdate(existing: ScannedNote, input: Partial<KnowledgeNoteInput>): NoteDraft {
  if (!input || typeof input !== "object") throw new LocalKnowledgeError("invalid", "笔记更新内容不合法。");
  let title = existing.title;
  if (input.title !== undefined) {
    const titleCheck = validateTitle(input.title);
    if (!titleCheck.ok || !titleCheck.value) {
      throw new LocalKnowledgeError("invalid", titleCheck.error ?? "笔记标题不合法。");
    }
    title = titleCheck.value;
  }
  let folder = existing.folder;
  if (input.folder !== undefined) {
    const folderCheck = validateFolder(input.folder ?? "");
    if (!folderCheck.ok) throw new LocalKnowledgeError("invalid", folderCheck.error ?? "文件夹路径不合法。");
    folder = folderCheck.value ?? "";
  }
  return {
    title,
    folder,
    content: input.content !== undefined ? validateContent(input.content) : existing.content,
    tags: input.tags !== undefined ? cleanStringList(input.tags, "tags") : [...existing.tags],
    aliases: input.aliases !== undefined ? cleanStringList(input.aliases, "aliases") : [...existing.aliases],
    extra_frontmatter:
      input.extra_frontmatter !== undefined
        ? normalizeExtraForWrite(input.extra_frontmatter)
        : existing.extra_frontmatter,
  };
}

function draftForImport(item: KnowledgeImportItem): NoteDraft {
  const titleCheck = validateTitle(item.title);
  if (!titleCheck.ok || !titleCheck.value) {
    throw new LocalKnowledgeError("invalid", titleCheck.error ?? "笔记标题不合法。");
  }
  const folderCheck = validateFolder(item.folder ?? "");
  if (!folderCheck.ok) throw new LocalKnowledgeError("invalid", folderCheck.error ?? "文件夹路径不合法。");
  return {
    title: titleCheck.value,
    folder: folderCheck.value ?? "",
    content: validateContent(item.content ?? ""),
    tags: cleanStringList(item.tags, "tags"),
    aliases: cleanStringList(item.aliases, "aliases"),
    extra_frontmatter: normalizeExtraForWrite(item.extra_frontmatter ?? ""),
  };
}

function composeDraft(draft: NoteDraft): string {
  return composeMarkdownFile({
    content: draft.content,
    tags: draft.tags,
    aliases: draft.aliases,
    extraFrontmatter: draft.extra_frontmatter,
  });
}

/* -------------------------------------------------------------------------- */
/*                       写入 / 重命名 / 双链改写（核心）                       */
/* -------------------------------------------------------------------------- */

type VaultContext = {
  record: VaultRecord;
  handle: FsDirectoryHandleLike;
  notes: ScannedNote[];
};

/**
 * 把草稿写入本地文件并同步 ctx.notes 内存状态，返回最终笔记 ID。
 * - existing 为 null：新建（调用方已完成重名检查）；
 * - 仅内容/标签等变化：原路径写回；
 * - 标题或目录变化：写入新路径后删除旧文件（仅大小写不同的重命名经临时文件中转，兼容大小写不敏感文件系统）；
 * - 标题变化：用 rewriteWikiLinks 改写同库其他笔记正文（保留 #heading / |alias），写回变化文件。
 */
async function applyNoteWrite(ctx: VaultContext, existing: ScannedNote | null, draft: NoteDraft): Promise<string> {
  const root = ctx.handle;
  const text = composeDraft(draft);
  const now = isoNow();

  if (!existing) {
    const newId = titleToRelativePath(draft.title, draft.folder);
    const ms = await writeByRelPath(root, newId, text);
    const iso = isoFromMs(ms);
    ctx.notes.push({
      id: newId,
      title: draft.title,
      folder: draft.folder,
      tags: draft.tags,
      aliases: draft.aliases,
      extra_frontmatter: draft.extra_frontmatter,
      content: draft.content,
      excerpt: excerptOf(draft.content, draft.title),
      char_count: draft.content.length,
      links: [],
      backlinks: [],
      created_at: iso,
      updated_at: iso,
    });
    return newId;
  }

  const oldId = existing.id;
  const oldTitle = existing.title;
  const oldFolder = existing.folder;
  const titleChanged = draft.title !== oldTitle;
  const folderChanged = draft.folder !== oldFolder;
  const newId = titleChanged || folderChanged ? titleToRelativePath(draft.title, draft.folder) : oldId;
  const oldFileName = lastPathSegment(oldId);
  const newFileName = lastPathSegment(newId);

  if (newId === oldId) {
    await writeByRelPath(root, oldId, text);
  } else if (newId.toLocaleLowerCase() === oldId.toLocaleLowerCase()) {
    // 仅大小写不同的重命名：临时文件中转（先备份内容 → 删旧名 → 写新名 → 删临时文件）
    const oldDir = await resolveDirectory(root, oldFolder, false);
    const newDir = await resolveDirectory(root, draft.folder, true);
    const tempName = `.idca-rename-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}.tmp`;
    await writeTextFile(newDir, tempName, text);
    try {
      await oldDir.removeEntry(oldFileName);
      await writeTextFile(newDir, newFileName, text);
    } catch (err) {
      // 尽力恢复旧文件，避免数据丢失
      try {
        await writeTextFile(
          oldDir,
          oldFileName,
          composeDraft({
            title: oldTitle,
            folder: oldFolder,
            content: existing.content,
            tags: existing.tags,
            aliases: existing.aliases,
            extra_frontmatter: existing.extra_frontmatter,
          }),
        );
      } catch {
        /* ignore */
      }
      try {
        await newDir.removeEntry(tempName);
      } catch {
        /* ignore */
      }
      throw err;
    }
    try {
      await newDir.removeEntry(tempName);
    } catch {
      /* ignore */
    }
  } else {
    // 普通移动 / 重命名：先写新路径，再删旧文件（写新失败时旧文件保持原样）
    const newDir = await resolveDirectory(root, draft.folder, true);
    await writeTextFile(newDir, newFileName, text);
    try {
      const oldDir = await resolveDirectory(root, oldFolder, false);
      await oldDir.removeEntry(oldFileName);
    } catch (err) {
      if (!isNotFoundError(err)) throw err;
    }
  }

  // 同步内存中的笔记（供同批次后续导入项的重名检查与链接改写使用；最终以重新扫描结果为准）
  existing.id = newId;
  existing.title = draft.title;
  existing.folder = draft.folder;
  existing.content = draft.content;
  existing.tags = draft.tags;
  existing.aliases = draft.aliases;
  existing.extra_frontmatter = draft.extra_frontmatter;
  existing.char_count = draft.content.length;
  existing.excerpt = excerptOf(draft.content, draft.title);
  existing.updated_at = now;
  existing.links = [];
  existing.backlinks = [];

  // 标题变化：改写同库其他笔记中的 [[oldTitle]] / [[oldTitle#h|alias]]
  if (titleChanged) {
    for (const other of ctx.notes) {
      if (other === existing) continue;
      const rewritten = rewriteWikiLinks(other.content, oldTitle, draft.title);
      if (!rewritten.changed) continue;
      try {
        const ms = await writeByRelPath(
          root,
          other.id,
          composeDraft({
            title: other.title,
            folder: other.folder,
            content: rewritten.content,
            tags: other.tags,
            aliases: other.aliases,
            extra_frontmatter: other.extra_frontmatter,
          }),
        );
        other.content = rewritten.content;
        other.char_count = rewritten.content.length;
        other.updated_at = isoFromMs(ms);
      } catch (err) {
        console.warn("[knowledgeLocal] 改写其他笔记的双链失败，已跳过：", other.id, err);
      }
    }
  }
  return newId;
}

/* -------------------------------------------------------------------------- */
/*                                导出：目录选择                                */
/* -------------------------------------------------------------------------- */

/** 当前环境是否支持 File System Access API 的目录选择器。 */
export function isFileSystemAccessSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof (window as unknown as { showDirectoryPicker?: unknown }).showDirectoryPicker === "function"
  );
}

/**
 * 调起目录选择器（readwrite）：`showDirectoryPicker({ mode: "readwrite", id: "idca-knowledge", startIn: "documents" })`。
 * 用户取消抛 `LocalKnowledgeError("cancelled")`；不支持抛 `unsupported`。
 */
export async function pickLocalDirectory(): Promise<FileSystemDirectoryHandle> {
  if (!isFileSystemAccessSupported()) {
    throw new LocalKnowledgeError(
      "unsupported",
      "当前浏览器不支持选择本地文件夹，请使用最新版 Chrome 或 Edge 浏览器。",
    );
  }
  let picked: unknown;
  try {
    picked = await (
      window as unknown as {
        showDirectoryPicker: (options: {
          mode: "readwrite";
          id: string;
          startIn: string;
        }) => Promise<FileSystemDirectoryHandle>;
      }
    ).showDirectoryPicker({ mode: "readwrite", id: "idca-knowledge", startIn: "documents" });
  } catch (err) {
    if (err instanceof LocalKnowledgeError) throw err;
    const name = err && typeof err === "object" ? String((err as { name?: unknown }).name ?? "") : "";
    if (name === "AbortError") throw new LocalKnowledgeError("cancelled", "已取消选择文件夹。");
    if (name === "NotAllowedError" || name === "SecurityError") {
      throw new LocalKnowledgeError("permission", "浏览器未允许访问所选文件夹，请重试并在提示中选择允许。");
    }
    throw toLocalError(err, "打开文件夹选择器失败");
  }
  if (!picked) throw new LocalKnowledgeError("cancelled", "未选择文件夹。");
  return picked as FileSystemDirectoryHandle;
}

/* -------------------------------------------------------------------------- */
/*                              导出：知识库登记 CRUD                            */
/* -------------------------------------------------------------------------- */

/**
 * 列出当前用户的本地知识库登记：逐库查询权限；已授权则扫描目录刷新 note_count / char_count / updated_at 缓存，
 * prompt / denied 时返回缓存计数与对应 permission（不抛错）；扫描失败返回 unavailable + 缓存计数。
 * 按 updated_at 倒序；不返回其他账号的登记。
 */
export async function listLocalBases(userId: string): Promise<KnowledgeBase[]> {
  return guard(async () => {
    const uid = requireUserId(userId);
    if (typeof indexedDB === "undefined") return [];
    const records = (await readAllVaultRecords()).filter((record) => record && record.owner_user_id === uid);
    const out: KnowledgeBase[] = [];
    for (const record of records) {
      const handle = record.handle as unknown as FsDirectoryHandleLike | undefined;
      const permission = handle ? await queryDirPermission(handle, "readwrite") : "unavailable";
      if (permission === "granted" && handle) {
        try {
          const notes = await scanVault(handle);
          const updated = await persistStats(record, notes, false);
          out.push(baseFromRecord(updated, "granted"));
          continue;
        } catch (err) {
          console.warn("[knowledgeLocal] 扫描本地知识库失败，展示缓存计数：", record.id, err);
          out.push(baseFromRecord(record, "unavailable"));
          continue;
        }
      }
      out.push(baseFromRecord(record, permission));
    }
    out.sort(
      (a, b) =>
        b.updated_at.localeCompare(a.updated_at) ||
        b.created_at.localeCompare(a.created_at) ||
        a.name.localeCompare(b.name, "zh-CN"),
    );
    return out;
  }, "读取本地知识库列表失败");
}

/**
 * 新建本地知识库：先调起目录选择器（保持用户手势），再登记到 IndexedDB 并扫描目录。
 * name 1–60 字；每用户最多 50 个登记；id = `local:` + crypto.randomUUID()。
 */
export async function createLocalBase(userId: string, name: string, description = ""): Promise<KnowledgeBase> {
  return guard(async () => {
    const uid = requireUserId(userId);
    const cleanName = validateBaseName(name);
    const cleanDescription = validateBaseDescription(description);
    // 必须在用户手势内先调用 picker
    const handle = await pickLocalDirectory();
    const dir = handle as unknown as FsDirectoryHandleLike;
    const permission = await queryDirPermission(dir, "readwrite");
    if (permission !== "granted") {
      throw new LocalKnowledgeError("permission", "未获得所选文件夹的读写权限，请重试并允许浏览器访问该文件夹。");
    }
    const records = await readAllVaultRecords();
    const owned = records.filter((record) => record && record.owner_user_id === uid);
    if (owned.length >= MAX_LOCAL_BASES) {
      throw new LocalKnowledgeError(
        "limit",
        `本地知识库最多创建 ${MAX_LOCAL_BASES} 个，请先删除不用的知识库登记（不会删除本地文件）。`,
      );
    }
    let notes: ScannedNote[];
    try {
      notes = await scanVault(dir);
    } catch (err) {
      throw toLocalError(err, "扫描所选文件夹失败，未创建本地知识库");
    }
    const now = isoNow();
    let updatedAt = now;
    let charCount = 0;
    for (const note of notes) {
      charCount += note.char_count;
      if (note.updated_at > updatedAt) updatedAt = note.updated_at;
    }
    const record: VaultRecord = {
      id: newLocalBaseId(),
      owner_user_id: uid,
      name: cleanName,
      description: cleanDescription,
      handle,
      folder_name: typeof handle.name === "string" ? handle.name : "",
      created_at: now,
      updated_at: updatedAt,
      note_count: notes.length,
      char_count: charCount,
    };
    await putVaultRecord(record);
    return baseFromRecord(record, "granted");
  }, "创建本地知识库失败");
}

/** 更新本地知识库登记的名称 / 说明（不触碰本地文件，无需文件夹权限）。 */
export async function updateLocalBase(
  userId: string,
  kbId: string,
  patch: { name?: string; description?: string },
): Promise<KnowledgeBase> {
  return guard(async () => {
    const record = await getOwnedRecord(userId, kbId);
    const next: VaultRecord = { ...record };
    let changed = false;
    if (patch && patch.name !== undefined) {
      const name = validateBaseName(patch.name);
      if (name !== next.name) {
        next.name = name;
        changed = true;
      }
    }
    if (patch && patch.description !== undefined) {
      const description = validateBaseDescription(patch.description);
      if (description !== (next.description ?? "")) {
        next.description = description;
        changed = true;
      }
    }
    if (changed) {
      next.updated_at = isoNow();
      await putVaultRecord(next);
    }
    const permission = await queryDirPermission(next.handle as unknown as FsDirectoryHandleLike, "readwrite");
    return baseFromRecord(next, permission);
  }, "更新本地知识库失败");
}

/** 删除本地知识库「登记」：只移出 IndexedDB，绝不删除本地文件夹与文件。 */
export async function deleteLocalBase(userId: string, kbId: string): Promise<void> {
  return guard(async () => {
    const record = await getOwnedRecord(userId, kbId);
    await deleteVaultRecord(record.id);
  }, "删除本地知识库登记失败");
}

/**
 * 确保已获得本地文件夹权限：queryPermission 已 granted 直接返回；否则调 requestPermission（须由用户手势触发）。
 * 用户拒绝 / 未授予时抛 `LocalKnowledgeError("permission")`；不可用抛相应错误。
 */
export async function ensureLocalPermission(
  userId: string,
  kbId: string,
  mode: "read" | "readwrite" = "readwrite",
): Promise<KnowledgeBase> {
  return guard(async () => {
    const record = await getOwnedRecord(userId, kbId);
    const handle = record.handle as unknown as FsDirectoryHandleLike | undefined;
    if (!handle) throw new LocalKnowledgeError("not_found", "本地文件夹句柄已失效，请重新绑定文件夹。");
    const requestedMode: FsPermissionMode = mode === "read" ? "read" : "readwrite";
    const state = await queryDirPermission(handle, requestedMode);
    if (state === "granted") return baseFromRecord(record, "granted");
    if (typeof handle.requestPermission !== "function") {
      throw new LocalKnowledgeError(
        "permission",
        "当前浏览器无法重新申请本地文件夹权限，请点击「重新绑定文件夹」重新选择。",
      );
    }
    let next: string;
    try {
      next = await handle.requestPermission({ mode: requestedMode });
    } catch (err) {
      if (err instanceof LocalKnowledgeError) throw err;
      throw new LocalKnowledgeError(
        "permission",
        "未能获得本地文件夹的访问权限，请在浏览器提示中选择允许访问后重试。",
      );
    }
    if (next !== "granted") {
      throw new LocalKnowledgeError(
        "permission",
        next === "denied"
          ? "本地文件夹访问权限已被拒绝，请在浏览器的网站设置中允许后重试，或重新绑定文件夹。"
          : "尚未获得本地文件夹的访问权限，请重试并在浏览器提示中选择允许。",
      );
    }
    return baseFromRecord(record, "granted");
  }, "申请本地文件夹访问权限失败");
}

/** 重新选择本地文件夹并替换登记句柄（保留库名 / ID）：先 picker，再扫描，成功后才更新登记。 */
export async function rebindLocalBase(userId: string, kbId: string): Promise<KnowledgeBase> {
  return guard(async () => {
    const record = await getOwnedRecord(userId, kbId);
    const handle = await pickLocalDirectory();
    const dir = handle as unknown as FsDirectoryHandleLike;
    const permission = await queryDirPermission(dir, "readwrite");
    if (permission !== "granted") {
      throw new LocalKnowledgeError("permission", "未获得所选文件夹的读写权限，请重试并允许浏览器访问该文件夹。");
    }
    let notes: ScannedNote[];
    try {
      notes = await scanVault(dir);
    } catch (err) {
      throw toLocalError(err, "扫描所选文件夹失败，本地知识库绑定未变更");
    }
    let updatedAt = isoNow();
    let charCount = 0;
    for (const note of notes) {
      charCount += note.char_count;
      if (note.updated_at > updatedAt) updatedAt = note.updated_at;
    }
    const next: VaultRecord = {
      ...record,
      handle,
      folder_name: typeof handle.name === "string" ? handle.name : "",
      note_count: notes.length,
      char_count: charCount,
      updated_at: updatedAt,
    };
    await putVaultRecord(next);
    return baseFromRecord(next, "granted");
  }, "重新绑定本地文件夹失败");
}

/* -------------------------------------------------------------------------- */
/*                               导出：笔记读取                                 */
/* -------------------------------------------------------------------------- */

/** 列出本地知识库全部笔记摘要（按相对路径排序）；未获授权抛 permission。 */
export async function listLocalNotes(
  userId: string,
  kbId: string,
): Promise<{ items: KnowledgeNoteSummary[]; total: number }> {
  return guard(async () => {
    const record = await getOwnedRecord(userId, kbId);
    const handle = await requireGranted(record);
    const notes = await scanVault(handle);
    await persistStats(record, notes, false);
    const items = notes.map((note) => summaryOf(note, record.id));
    return { items, total: items.length };
  }, "读取本地笔记列表失败");
}

/** 读取单篇笔记详情（含正文、附加 frontmatter、反链）；noteId 为相对路径（如 `合规/个保法.md`）。 */
export async function getLocalNote(userId: string, kbId: string, noteId: string): Promise<KnowledgeNoteDetail> {
  return guard(async () => {
    const record = await getOwnedRecord(userId, kbId);
    const handle = await requireGranted(record);
    const notes = await scanVault(handle);
    const wanted = normalizeNoteId(noteId);
    const raw = toText(noteId);
    const note =
      notes.find((item) => item.id === wanted || item.id === raw) ??
      notes.find((item) => item.id.toLocaleLowerCase() === wanted.toLocaleLowerCase());
    if (!note) {
      throw new LocalKnowledgeError("not_found", "笔记不存在，可能已在本地文件夹中被移动或删除。");
    }
    return detailOf(note, record.id);
  }, "读取本地笔记失败");
}

/* -------------------------------------------------------------------------- */
/*                               导出：笔记 CRUD                                */
/* -------------------------------------------------------------------------- */

/** 新建本地笔记：写入对应目录的 `标题.md`（不写 title frontmatter）；同库同标题（忽略大小写）→ duplicate。 */
export async function createLocalNote(
  userId: string,
  kbId: string,
  input: KnowledgeNoteInput,
): Promise<KnowledgeNoteDetail> {
  return guard(async () => {
    const record = await getOwnedRecord(userId, kbId);
    const handle = await requireGranted(record);
    const draft = draftForCreate(input);
    const notes = await scanVault(handle);
    if (notes.length >= MAX_LOCAL_NOTES) {
      throw new LocalKnowledgeError("limit", `本地知识库最多支持 ${MAX_LOCAL_NOTES} 篇笔记，请先清理不用的文件。`);
    }
    const titleKey = draft.title.toLocaleLowerCase();
    if (notes.some((note) => note.title.toLocaleLowerCase() === titleKey)) {
      throw new LocalKnowledgeError("duplicate", `已存在同名笔记「${draft.title}」，请换一个标题。`);
    }
    const targetId = titleToRelativePath(draft.title, draft.folder);
    const targetKey = targetId.toLocaleLowerCase();
    if (notes.some((note) => note.id.toLocaleLowerCase() === targetKey)) {
      throw new LocalKnowledgeError("duplicate", `目标位置已存在同名文件：${targetId}`);
    }
    // 目标目录中可能已有未纳入扫描的同名文件（例如超过 1 MB 被跳过）
    try {
      const targetDir = await resolveDirectory(handle, draft.folder, false);
      const existingHandle = await fileHandleIfExists(targetDir, lastPathSegment(targetId));
      if (existingHandle) throw new LocalKnowledgeError("duplicate", `目标位置已存在同名文件：${targetId}`);
    } catch (err) {
      if (err instanceof LocalKnowledgeError) throw err;
      /* 目录尚不存在 → 无冲突 */
    }
    const ctx: VaultContext = { record, handle, notes };
    const newId = await applyNoteWrite(ctx, null, draft);
    const freshNotes = await scanVault(handle);
    await persistStats(record, freshNotes, true);
    const saved = freshNotes.find((note) => note.id === newId);
    if (!saved) throw new LocalKnowledgeError("io", "创建后未能重新读取该笔记，请检查本地文件夹。");
    return detailOf(saved, record.id);
  }, "创建本地笔记失败");
}

/**
 * 更新本地笔记：缺省字段沿用旧值；标题 / 目录变化时移动或重命名文件（目标冲突 → duplicate），
 * 标题变化时用 rewriteWikiLinks 改写同库其他笔记的双链并写回；`expected_version` 本地忽略。
 */
export async function updateLocalNote(
  userId: string,
  kbId: string,
  noteId: string,
  input: Partial<KnowledgeNoteInput> & { expected_version?: number },
): Promise<KnowledgeNoteDetail> {
  return guard(async () => {
    const record = await getOwnedRecord(userId, kbId);
    const handle = await requireGranted(record);
    const notes = await scanVault(handle);
    const wanted = normalizeNoteId(noteId);
    const raw = toText(noteId);
    const existing =
      notes.find((item) => item.id === wanted || item.id === raw) ??
      notes.find((item) => item.id.toLocaleLowerCase() === wanted.toLocaleLowerCase());
    if (!existing) {
      throw new LocalKnowledgeError("not_found", "笔记不存在，可能已在本地文件夹中被移动或删除。");
    }
    const draft = draftForUpdate(existing, input ?? {});
    const oldId = existing.id;
    const newId =
      draft.title !== existing.title || draft.folder !== existing.folder
        ? titleToRelativePath(draft.title, draft.folder)
        : oldId;
    if (newId !== oldId) {
      const newKey = newId.toLocaleLowerCase();
      const oldKey = oldId.toLocaleLowerCase();
      if (newKey !== oldKey) {
        if (notes.some((note) => note.id !== oldId && note.id.toLocaleLowerCase() === newKey)) {
          throw new LocalKnowledgeError("duplicate", `目标位置已存在同名文件：${newId}`);
        }
        if (
          draft.title !== existing.title &&
          notes.some((note) => note.id !== oldId && note.title.toLocaleLowerCase() === draft.title.toLocaleLowerCase())
        ) {
          throw new LocalKnowledgeError("duplicate", `已存在同名笔记「${draft.title}」，请换一个标题。`);
        }
        // 目标目录中可能已有未纳入扫描的同名文件
        try {
          const targetDir = await resolveDirectory(handle, draft.folder, false);
          const existingHandle = await fileHandleIfExists(targetDir, lastPathSegment(newId));
          if (existingHandle) throw new LocalKnowledgeError("duplicate", `目标位置已存在同名文件：${newId}`);
        } catch (err) {
          if (err instanceof LocalKnowledgeError) throw err;
          /* 目录不存在 → 无冲突 */
        }
      }
    }
    const ctx: VaultContext = { record, handle, notes };
    const finalId = await applyNoteWrite(ctx, existing, draft);
    const freshNotes = await scanVault(handle);
    await persistStats(record, freshNotes, true);
    const saved = freshNotes.find((note) => note.id === finalId);
    if (!saved) throw new LocalKnowledgeError("io", "保存后未能重新读取该笔记，请检查本地文件夹。");
    return detailOf(saved, record.id);
  }, "更新本地笔记失败");
}

/** 删除本地笔记文件；被其他笔记链接时保留链接（解析为未解析），不自动改写或删除其他笔记。 */
export async function deleteLocalNote(
  userId: string,
  kbId: string,
  noteId: string,
): Promise<{ deleted: true }> {
  return guard(async () => {
    const record = await getOwnedRecord(userId, kbId);
    const handle = await requireGranted(record);
    const notes = await scanVault(handle);
    const wanted = normalizeNoteId(noteId);
    const raw = toText(noteId);
    const existing =
      notes.find((item) => item.id === wanted || item.id === raw) ??
      notes.find((item) => item.id.toLocaleLowerCase() === wanted.toLocaleLowerCase());
    if (!existing) {
      throw new LocalKnowledgeError("not_found", "笔记不存在，可能已在本地文件夹中被移动或删除。");
    }
    try {
      const dir = await resolveDirectory(handle, existing.folder, false);
      await dir.removeEntry(lastPathSegment(existing.id));
    } catch (err) {
      if (isNotFoundError(err)) {
        throw new LocalKnowledgeError("not_found", "笔记文件已不存在，可能已在本地文件夹中被删除。");
      }
      throw err;
    }
    const freshNotes = await scanVault(handle);
    await persistStats(record, freshNotes, true);
    return { deleted: true as const };
  }, "删除本地笔记失败");
}

/* -------------------------------------------------------------------------- */
/*                                导出：导入                                   */
/* -------------------------------------------------------------------------- */

/**
 * 批量导入本地笔记（1–100 项；超过 100 抛 limit）。每项校验标题 / 目录 / 标签 / 正文长度；
 * 不合法项进入 skipped；同库已有同名（忽略大小写）：overwrite=false → skipped（"同名笔记已存在"），
 * overwrite=true → 覆盖已有笔记（必要时移动 / 重命名并改写双链）；批内重复项一律 skipped。
 * `created` 含新建与覆盖保存后的摘要（与云端导入一致，created_count + skipped_count == total）。
 */
export async function importLocalNotes(
  userId: string,
  kbId: string,
  items: KnowledgeImportItem[],
  overwrite = false,
): Promise<KnowledgeImportResult> {
  return guard(async () => {
    const record = await getOwnedRecord(userId, kbId);
    const handle = await requireGranted(record);
    if (!Array.isArray(items)) throw new LocalKnowledgeError("invalid", "导入数据格式不正确。");
    if (items.length > MAX_IMPORT_NOTES) {
      throw new LocalKnowledgeError("limit", `单次最多导入 ${MAX_IMPORT_NOTES} 篇笔记，请分批导入。`);
    }
    if (items.length === 0) {
      return { created: [], skipped: [], total: 0, created_count: 0, skipped_count: 0 };
    }
    const notes = await scanVault(handle);
    const ctx: VaultContext = { record, handle, notes };
    const skipped: { title: string; reason: string }[] = [];
    const createdIds: string[] = [];
    const seenTitles = new Set<string>();

    for (let index = 0; index < items.length; index++) {
      const rawItem = items[index];
      const rawTitle = rawItem && typeof rawItem.title === "string" ? rawItem.title : "";
      let draft: NoteDraft;
      try {
        if (!rawItem || typeof rawItem !== "object") {
          throw new LocalKnowledgeError("invalid", "导入项格式不正确。");
        }
        draft = draftForImport(rawItem);
      } catch (err) {
        skipped.push({
          title: normalizeTitle(rawTitle) || rawTitle || `第 ${index + 1} 篇`,
          reason: errorMessage(err),
        });
        continue;
      }
      const titleKey = draft.title.toLocaleLowerCase();
      // 批内同名：无论 overwrite 与否都跳过后续重复项（与云端导入一致），避免同一批内互相覆盖
      if (seenTitles.has(titleKey)) {
        skipped.push({ title: draft.title, reason: "同名笔记已存在" });
        continue;
      }
      seenTitles.add(titleKey);
      const existing = ctx.notes.find((note) => note.title.toLocaleLowerCase() === titleKey) ?? null;
      const targetId = titleToRelativePath(draft.title, draft.folder);
      if (existing) {
        if (!overwrite) {
          skipped.push({ title: draft.title, reason: "同名笔记已存在" });
          continue;
        }
        try {
          const finalId = await applyNoteWrite(ctx, existing, draft);
          createdIds.push(finalId);
        } catch (err) {
          skipped.push({ title: draft.title, reason: `写入失败：${errorMessage(err)}` });
        }
        continue;
      }
      try {
        if (ctx.notes.length >= MAX_LOCAL_NOTES) {
          skipped.push({ title: draft.title, reason: `本地知识库最多支持 ${MAX_LOCAL_NOTES} 篇笔记` });
          continue;
        }
        // 目标路径可能已有未纳入扫描的文件（被跳过的大文件 / 不可读文件）
        let targetDir: FsDirectoryHandleLike | null = null;
        try {
          targetDir = await resolveDirectory(handle, draft.folder, false);
        } catch {
          targetDir = null;
        }
        const existsOnDisk = targetDir ? !!(await fileHandleIfExists(targetDir, lastPathSegment(targetId))) : false;
        if (existsOnDisk && !overwrite) {
          skipped.push({ title: draft.title, reason: "同名笔记已存在" });
          continue;
        }
        const finalId = await applyNoteWrite(ctx, null, draft);
        createdIds.push(finalId);
      } catch (err) {
        skipped.push({ title: draft.title, reason: `写入失败：${errorMessage(err)}` });
      }
    }

    const freshNotes = await scanVault(handle);
    await persistStats(record, freshNotes, true);
    const byId = new Map(freshNotes.map((note) => [note.id, note]));
    const created: KnowledgeNoteSummary[] = [];
    const seenCreated = new Set<string>();
    for (const id of createdIds) {
      if (seenCreated.has(id)) continue;
      seenCreated.add(id);
      const saved = byId.get(id);
      if (saved) created.push(summaryOf(saved, record.id));
    }
    return {
      created,
      skipped,
      total: items.length,
      created_count: created.length,
      skipped_count: skipped.length,
    };
  }, "导入本地笔记失败");
}

/* -------------------------------------------------------------------------- */
/*                              导出：搜索 / 问答                                */
/* -------------------------------------------------------------------------- */

/** 本地全文搜索：读取全部笔记完整内容后调用 `searchKnowledgeNotes`；空 query 返回空结果。 */
export async function searchLocalNotes(
  userId: string,
  kbId: string,
  query: string,
  limit = 12,
): Promise<KnowledgeSearchResult> {
  return guard(async () => {
    const record = await getOwnedRecord(userId, kbId);
    const handle = await requireGranted(record);
    const q = toText(query).trim();
    if (!q) return { query: "", items: [], total: 0 };
    const notes = await scanVault(handle);
    return searchKnowledgeNotes(
      notes.map((note) => ({
        id: note.id,
        title: note.title,
        folder: note.folder,
        tags: note.tags,
        aliases: note.aliases,
        excerpt: note.excerpt,
        content: note.content,
      })),
      q,
      limit,
    );
  }, "搜索本地笔记失败");
}

/**
 * 本地摘录式问答：读取全部笔记 → `buildLocalAskResult`（chunkMarkdown + retrieveChunks）。
 * 只在本机检索，不调用云端模型、不发起网络请求；question 须为 1–1000 字。
 */
export async function askLocalKnowledge(
  userId: string,
  kbId: string,
  question: string,
  topK = 5,
): Promise<KnowledgeAskResult> {
  return guard(async () => {
    const record = await getOwnedRecord(userId, kbId);
    const handle = await requireGranted(record);
    const q = toText(question).trim();
    if (!q) throw new LocalKnowledgeError("invalid", "请输入要提问的内容。");
    if (q.length > MAX_QUESTION_CHARS) {
      throw new LocalKnowledgeError("invalid", `问题不能超过 ${MAX_QUESTION_CHARS} 个字符，请精简后再试。`);
    }
    const notes = await scanVault(handle);
    const k = Number.isFinite(topK) && topK > 0 ? Math.floor(topK) : 5;
    return buildLocalAskResult(
      q,
      notes.map((note) => ({
        id: note.id,
        title: note.title,
        folder: note.folder,
        tags: note.tags,
        content: note.content,
      })),
      k,
    );
  }, "本地知识库问答失败");
}

// 供测试 / 调试使用：导出路径小工具（不改变页面接线）
export { folderOfRelPath, splitFolderAndTitle };
