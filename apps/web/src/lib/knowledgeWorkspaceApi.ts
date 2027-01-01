// 知识库本地优先工作区接口（CR-20261222-400）：
// 一个账号一个总知识库（安装根 knowledge/<租户>/<用户>/），下面若干分知识库；笔记是真实 .md 文件。
// 所有写操作与检索问答都在服务端读取本机文件；开启「同步云端」的分知识库会镜像到当前账号云端副本。
// 响应沿用 ApiResponse（apiRequest 解包 data）；错误沿用 ApiError（422 / 409 / 502 的 message 直接展示）。
import { apiRequest, baseUrl, downloadFile } from "@/lib/api";
import type {
  KnowledgeAskResult,
  KnowledgeBase,
  KnowledgeImportItem,
  KnowledgeImportResult,
  KnowledgeNoteDetail,
  KnowledgeNoteInput,
  KnowledgeNoteSummary,
  KnowledgeQaDeleteResult,
  KnowledgeQaRecordDetail,
  KnowledgeQaRecordList,
  KnowledgeSearchResult,
} from "@/lib/knowledge";

const WORKSPACE = "/api/v1/knowledge/workspace";

export type WorkspaceStorageMode = "local-first";

/** 分知识库（本地优先工作区）。`id` 同时是云端副本 id；`dir_name` 是账号目录下的子目录名。 */
export type LocalBaseRead = {
  id: string;
  name: string;
  description: string;
  dir_name: string;
  sync_enabled: boolean;
  last_synced_at: string | null;
  sync_error: string;
  note_count: number;
  char_count: number;
  created_at: string;
  updated_at: string;
};

export type LocalWorkspaceRead = {
  items: LocalBaseRead[];
  root: string;
  account_dir: string;
  storage_mode: WorkspaceStorageMode;
  synced_count: number;
  local_count: number;
  default_base_name: string;
};

export type WorkspaceMetaRead = {
  root: string;
  account_dir: string;
  storage_mode: WorkspaceStorageMode;
  default_base_name: string;
  root_configured: string;
  limits: Record<string, number>;
};

/** 「从云端恢复」结果：云端有本地缺 → created；同名覆盖 → overwritten；本地独有保留 → kept_local。 */
export type LocalPullRead = {
  base: LocalBaseRead;
  created: number;
  overwritten: number;
  kept_local: number;
};

export type WorkspaceNoteListRead = {
  items: KnowledgeNoteSummary[];
  total: number;
};

export type WorkspaceImportRead = KnowledgeImportResult & {
  overwritten_count?: number;
};

export type WorkspaceBaseCreateInput = {
  name: string;
  description?: string;
  sync_enabled?: boolean;
};

export type WorkspaceBasePatchInput = {
  name?: string;
  description?: string;
  sync_enabled?: boolean;
};

/** 兼容旧 `KnowledgeBase` 形状的分知识库视图（`mode` 恒为 "local"；没有浏览器文件夹句柄 / 权限概念）。 */
export type LocalKnowledgeBase = KnowledgeBase & {
  mode: "local";
  dir_name: string;
  sync_enabled: boolean;
  last_synced_at: string | null;
  sync_error: string;
};

/** 把工作区分知识库转成旧组件可消费的 `KnowledgeBase` 形状（`mode: "local"`）。 */
export function toLocalKnowledgeBase(base: LocalBaseRead): LocalKnowledgeBase {
  return {
    id: base.id,
    name: base.name,
    description: base.description,
    mode: "local",
    note_count: base.note_count,
    char_count: base.char_count,
    created_at: base.created_at,
    updated_at: base.updated_at,
    folder_name: base.dir_name,
    permission: "granted",
    dir_name: base.dir_name,
    sync_enabled: base.sync_enabled,
    last_synced_at: base.last_synced_at,
    sync_error: base.sync_error,
  };
}

function basePath(baseId: string): string {
  return `${WORKSPACE}/bases/${encodeURIComponent(baseId)}`;
}

function notePath(baseId: string, noteId: string): string {
  return `${basePath(baseId)}/notes/${encodeURIComponent(noteId)}`;
}

/** GET /knowledge/workspace/meta：根路径 / 账号目录 / 上限；必要时初始化默认分知识库与迁移旧云端库。 */
export async function getWorkspaceMeta(): Promise<WorkspaceMetaRead> {
  return apiRequest<WorkspaceMetaRead>(`${WORKSPACE}/meta`);
}

/** GET /knowledge/workspace/bases：列出分知识库（含总知识库统计与账号目录）。 */
export async function listWorkspaceBases(): Promise<LocalWorkspaceRead> {
  return apiRequest<LocalWorkspaceRead>(`${WORKSPACE}/bases`);
}

/** POST /knowledge/workspace/bases：新建分知识库（默认仅本地、不同步）。 */
export async function createWorkspaceBase(input: WorkspaceBaseCreateInput): Promise<LocalBaseRead> {
  return apiRequest<LocalBaseRead>(`${WORKSPACE}/bases`, {
    method: "POST",
    body: JSON.stringify({
      name: input.name,
      description: input.description ?? "",
      sync_enabled: input.sync_enabled ?? false,
    }),
  });
}

/** PATCH /knowledge/workspace/bases/{id}：改名 / 改说明 / 开启或关闭云端同步。 */
export async function updateWorkspaceBase(
  baseId: string,
  patch: WorkspaceBasePatchInput,
): Promise<LocalBaseRead> {
  return apiRequest<LocalBaseRead>(basePath(baseId), {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

/** DELETE /knowledge/workspace/bases/{id}：目录移入 .trash，删除云端副本与本地登记。 */
export async function deleteWorkspaceBase(baseId: string): Promise<{ deleted: boolean }> {
  return apiRequest<{ deleted: boolean }>(basePath(baseId), { method: "DELETE" });
}

/** POST /knowledge/workspace/bases/{id}/sync：手动对账（要求已开启同步）。失败抛 502（code 1013）。 */
export async function syncWorkspaceBase(baseId: string): Promise<LocalBaseRead> {
  return apiRequest<LocalBaseRead>(`${basePath(baseId)}/sync`, { method: "POST" });
}

/** POST /knowledge/workspace/bases/{id}/pull：从云端恢复（云端同名覆盖本地；本地独有保留）。 */
export async function pullWorkspaceBase(baseId: string): Promise<LocalPullRead> {
  return apiRequest<LocalPullRead>(`${basePath(baseId)}/pull`, { method: "POST" });
}

/** GET /knowledge/workspace/bases/{id}/notes：分知识库笔记列表（可按 folder / tag 过滤）。 */
export async function listWorkspaceNotes(
  baseId: string,
  filters?: { folder?: string; tag?: string },
): Promise<WorkspaceNoteListRead> {
  const params = new URLSearchParams();
  if (filters?.folder !== undefined) params.set("folder", filters.folder);
  if (filters?.tag) params.set("tag", filters.tag);
  const query = params.toString();
  return apiRequest<WorkspaceNoteListRead>(
    `${basePath(baseId)}/notes${query ? `?${query}` : ""}`,
  );
}

/** POST /knowledge/workspace/bases/{id}/notes：新建本地 .md 笔记；返回的 `id` 为 `local:<base>:<b64url>`。 */
export async function createWorkspaceNote(
  baseId: string,
  input: KnowledgeNoteInput,
): Promise<KnowledgeNoteDetail> {
  return apiRequest<KnowledgeNoteDetail>(`${basePath(baseId)}/notes`, {
    method: "POST",
    body: JSON.stringify({
      title: input.title,
      folder: input.folder ?? "",
      content: input.content ?? "",
      tags: input.tags ?? [],
      aliases: input.aliases ?? [],
      extra_frontmatter: input.extra_frontmatter ?? "",
    }),
  });
}

/** GET /knowledge/workspace/bases/{id}/notes/{note_id}：笔记详情（含正文 / 额外 frontmatter / 反链 / 出链）。 */
export async function getWorkspaceNote(
  baseId: string,
  noteId: string,
): Promise<KnowledgeNoteDetail> {
  return apiRequest<KnowledgeNoteDetail>(notePath(baseId, noteId));
}

/**
 * PUT /knowledge/workspace/bases/{id}/notes/{note_id}：更新笔记。
 * 重命名 / 移动后笔记 id 会变化，返回的新 `KnowledgeNoteDetail.id` 才是最新 id；`expected_version` 被后端忽略。
 */
export async function updateWorkspaceNote(
  baseId: string,
  noteId: string,
  input: Partial<KnowledgeNoteInput>,
): Promise<KnowledgeNoteDetail> {
  return apiRequest<KnowledgeNoteDetail>(notePath(baseId, noteId), {
    method: "PUT",
    body: JSON.stringify(input),
  });
}

/** DELETE /knowledge/workspace/bases/{id}/notes/{note_id}：删除本地 .md 文件（可清空空目录）。 */
export async function deleteWorkspaceNote(
  baseId: string,
  noteId: string,
): Promise<{ deleted: boolean }> {
  return apiRequest<{ deleted: boolean }>(notePath(baseId, noteId), { method: "DELETE" });
}

/** POST /knowledge/workspace/bases/{id}/notes/import：批量导入（1–100 篇 / 批；默认跳过同名）。 */
export async function importWorkspaceNotes(
  baseId: string,
  notes: KnowledgeImportItem[],
  overwrite = false,
): Promise<WorkspaceImportRead> {
  return apiRequest<WorkspaceImportRead>(`${basePath(baseId)}/notes/import`, {
    method: "POST",
    body: JSON.stringify({ notes, overwrite }),
  });
}

/** GET /knowledge/workspace/bases/{id}/search?q=&limit=：标题 / 别名 / 标签 / 正文检索。 */
export async function searchWorkspaceNotes(
  baseId: string,
  query: string,
  limit = 12,
  mode: "fuzzy" | "phrase" = "fuzzy",
): Promise<KnowledgeSearchResult> {
  const params = new URLSearchParams({ q: query, limit: String(limit), mode });
  return apiRequest<KnowledgeSearchResult>(`${basePath(baseId)}/search?${params.toString()}`);
}

/**
 * POST /knowledge/workspace/bases/{id}/ask：本机检索 + 原文摘录，不调用云端模型。
 * 固定 engine="local-extractive"、prompt_version="local-rag-v1"、model=""；
 * 无命中返回 status="insufficient"、citations=[]。
 * 每次成功问答都会自动保存到当前账号并返回 `record_id`（旧响应 / mock 可能没有）。
 */
export async function askWorkspaceBase(
  baseId: string,
  question: string,
  topK = 5,
): Promise<KnowledgeAskResult> {
  return apiRequest<KnowledgeAskResult>(`${basePath(baseId)}/ask`, {
    method: "POST",
    body: JSON.stringify({ question, top_k: topK }),
  });
}

/**
 * GET /knowledge/workspace/qa-records：当前账号的问答历史（created_at desc，仅本人）。
 * 可选 `base_id` 过滤某个分知识库；`limit` 1..50（默认 20），`offset` 默认 0。
 */
export async function listWorkspaceQaRecords(params?: {
  baseId?: string;
  limit?: number;
  offset?: number;
}): Promise<KnowledgeQaRecordList> {
  const search = new URLSearchParams();
  if (params?.baseId) search.set("base_id", params.baseId);
  if (params?.limit !== undefined) search.set("limit", String(params.limit));
  if (params?.offset !== undefined) search.set("offset", String(params.offset));
  const query = search.toString();
  return apiRequest<KnowledgeQaRecordList>(`${WORKSPACE}/qa-records${query ? `?${query}` : ""}`);
}

/**
 * GET /knowledge/workspace/qa-records/{record_id}：保存的问答、引用快照与当前笔记的对比。
 * 仅本人可读；不存在或非本人返回 404。
 */
export async function getWorkspaceQaRecord(recordId: string): Promise<KnowledgeQaRecordDetail> {
  return apiRequest<KnowledgeQaRecordDetail>(
    `${WORKSPACE}/qa-records/${encodeURIComponent(recordId)}`,
  );
}

/**
 * DELETE /knowledge/workspace/qa-records/{record_id}：硬删除本人的问答记录。
 * 只删除问答记录（含引用快照），不会修改 / 删除任何原始笔记。
 */
export async function deleteWorkspaceQaRecord(
  recordId: string,
): Promise<KnowledgeQaDeleteResult> {
  return apiRequest<KnowledgeQaDeleteResult>(
    `${WORKSPACE}/qa-records/${encodeURIComponent(recordId)}`,
    { method: "DELETE" },
  );
}

/**
 * DELETE /knowledge/workspace/qa-records：批量删除本人问答记录（可传 baseId 只清某个分知识库）。
 * 只删除问答记录（含引用快照），不会修改 / 删除任何原始笔记；返回删除条数。
 */
export async function deleteAllWorkspaceQaRecords(
  baseId?: string,
): Promise<{ deleted: number; base_id: string }> {
  const query = baseId ? `?base_id=${encodeURIComponent(baseId)}` : "";
  return apiRequest<{ deleted: number; base_id: string }>(`${WORKSPACE}/qa-records${query}`, {
    method: "DELETE",
  });
}

/**
 * GET /knowledge/workspace/qa-records/{record_id}/export?format=md|json：
 * 导出本人一条问答记录（只含保存时的回答与引用快照，不含当前笔记的实时对比）。
 */
export async function downloadWorkspaceQaRecordExport(
  recordId: string,
  format: "md" | "json" = "md",
): Promise<void> {
  const extension = format === "json" ? "json" : "md";
  await downloadFile(
    `${WORKSPACE}/qa-records/${encodeURIComponent(recordId)}/export?format=${format}`,
    `知识库问答-${recordId.slice(0, 8)}.${extension}`,
    "导出问答记录失败",
  );
}

export type LawHistoryEvent = {
  date: string;
  label: string;
  detail: string;
  effective_date?: string;
  effective_source?: string;
};
export type LawOriginalInfo = {
  file_name: string;
  doc_date: string;
  title: string;
  base_title: string;
  history: LawHistoryEvent[];
  promulgation: string;
  versions: { note_id: string; date: string; file_name: string }[];
};

/** GET .../notes/{note_id}/original-info：原件元信息、历史沿革时间线、同法版本列表。 */
export async function getWorkspaceNoteOriginalInfo(
  baseId: string,
  noteId: string,
): Promise<{ original: LawOriginalInfo | null; source_promulgation: string }> {
  const data = await apiRequest<{
    original: LawOriginalInfo | null;
    source_promulgation?: string;
  }>(`${notePath(baseId, noteId)}/original-info`);
  return {
    original: data.original ?? null,
    source_promulgation: data.source_promulgation ?? "",
  };
}

/** GET /knowledge/workspace/bases/{id}/notes/{note_id}/export/docx：导出法规 DOCX（二进制）。
 * 已录入原件的法规由后端直接返回原件字节，文件名取 Content-Disposition。 */
export async function exportWorkspaceNoteDocx(
  baseId: string,
  noteId: string,
): Promise<{ blob: Blob; filename: string | null }> {
  const response = await fetch(
    `${baseUrl()}/api/v1/knowledge/workspace/bases/${encodeURIComponent(baseId)}/notes/${encodeURIComponent(noteId)}/export/docx`,
    { method: "GET", credentials: "include" },
  );
  if (!response.ok) {
    let message = "导出 DOCX 失败，请稍后重试";
    try {
      const payload = (await response.json()) as { message?: string };
      if (payload?.message) message = payload.message;
    } catch {
      // 非 JSON 错误响应
    }
    throw new Error(message);
  }
  let filename: string | null = null;
  const disposition = response.headers.get("content-disposition") || "";
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match?.[1]) {
    try {
      filename = decodeURIComponent(utf8Match[1]);
    } catch {
      filename = null;
    }
  }
  if (!filename) {
    const plainMatch = disposition.match(/filename="?([^";]+)"?/i);
    if (plainMatch?.[1]) filename = plainMatch[1];
  }
  return { blob: await response.blob(), filename };
}
