// 知识库云端接口（CR-20261222-383）：「随账号转移」模式调用这些接口；
// 「不随账号转移」的本地文件夹模式只走 knowledgeLocal.ts，不经过这里。
import { apiRequest } from "@/lib/api";
import type {
  KnowledgeAskResult,
  KnowledgeBase,
  KnowledgeImportItem,
  KnowledgeImportResult,
  KnowledgeMeta,
  KnowledgeNoteDetail,
  KnowledgeNoteInput,
  KnowledgeNoteSummary,
  KnowledgeRevisionDetail,
  KnowledgeRevisionSummary,
  KnowledgeSearchResult,
} from "@/lib/knowledge";

type CloudKnowledgeBase = Omit<KnowledgeBase, "mode">;
type ItemList<T> = { items: T[]; total?: number };
type RevisionList = { items: KnowledgeRevisionSummary[]; total: number };

const BASE = "/api/v1/knowledge";

function cloudBase(item: CloudKnowledgeBase): KnowledgeBase {
  return { ...item, mode: "cloud" };
}

export async function getKnowledgeMeta(): Promise<KnowledgeMeta> {
  return apiRequest<KnowledgeMeta>(`${BASE}/meta`);
}

export async function listKnowledgeBases(): Promise<KnowledgeBase[]> {
  const data = await apiRequest<ItemList<CloudKnowledgeBase>>(`${BASE}/bases`);
  return data.items.map(cloudBase);
}

export async function createKnowledgeBase(payload: {
  name: string;
  description?: string;
}): Promise<KnowledgeBase> {
  const data = await apiRequest<CloudKnowledgeBase>(`${BASE}/bases`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return cloudBase(data);
}

export async function updateKnowledgeBase(
  kbId: string,
  payload: { name?: string; description?: string },
): Promise<KnowledgeBase> {
  const data = await apiRequest<CloudKnowledgeBase>(
    `${BASE}/bases/${encodeURIComponent(kbId)}`,
    { method: "PATCH", body: JSON.stringify(payload) },
  );
  return cloudBase(data);
}

export async function deleteKnowledgeBase(kbId: string): Promise<{ deleted: boolean }> {
  return apiRequest<{ deleted: boolean }>(`${BASE}/bases/${encodeURIComponent(kbId)}`, {
    method: "DELETE",
  });
}

export async function listKnowledgeNotes(kbId: string): Promise<ItemList<KnowledgeNoteSummary>> {
  return apiRequest<ItemList<KnowledgeNoteSummary>>(
    `${BASE}/bases/${encodeURIComponent(kbId)}/notes`,
  );
}

export async function getKnowledgeNote(
  kbId: string,
  noteId: string,
): Promise<KnowledgeNoteDetail> {
  return apiRequest<KnowledgeNoteDetail>(
    `${BASE}/bases/${encodeURIComponent(kbId)}/notes/${encodeURIComponent(noteId)}`,
  );
}

export async function createKnowledgeNote(
  kbId: string,
  input: KnowledgeNoteInput,
): Promise<KnowledgeNoteDetail> {
  return apiRequest<KnowledgeNoteDetail>(
    `${BASE}/bases/${encodeURIComponent(kbId)}/notes`,
    {
      method: "POST",
      body: JSON.stringify({
        title: input.title,
        folder: input.folder ?? "",
        content: input.content ?? "",
        tags: input.tags ?? [],
        aliases: input.aliases ?? [],
        extra_frontmatter: input.extra_frontmatter ?? "",
      }),
    },
  );
}

export async function updateKnowledgeNote(
  kbId: string,
  noteId: string,
  input: Partial<KnowledgeNoteInput> & { expected_version?: number },
): Promise<KnowledgeNoteDetail> {
  return apiRequest<KnowledgeNoteDetail>(
    `${BASE}/bases/${encodeURIComponent(kbId)}/notes/${encodeURIComponent(noteId)}`,
    {
      method: "PUT",
      body: JSON.stringify(input),
    },
  );
}

export async function deleteKnowledgeNote(
  kbId: string,
  noteId: string,
): Promise<{ deleted: boolean }> {
  return apiRequest<{ deleted: boolean }>(
    `${BASE}/bases/${encodeURIComponent(kbId)}/notes/${encodeURIComponent(noteId)}`,
    { method: "DELETE" },
  );
}

export async function importKnowledgeNotes(
  kbId: string,
  notes: KnowledgeImportItem[],
  overwrite = false,
): Promise<KnowledgeImportResult> {
  return apiRequest<KnowledgeImportResult>(
    `${BASE}/bases/${encodeURIComponent(kbId)}/notes/import`,
    {
      method: "POST",
      body: JSON.stringify({ notes, overwrite }),
    },
  );
}

export async function searchKnowledgeNotes(
  kbId: string,
  query: string,
  limit = 12,
): Promise<KnowledgeSearchResult> {
  const params = new URLSearchParams({ q: query, limit: String(limit) });
  return apiRequest<KnowledgeSearchResult>(
    `${BASE}/bases/${encodeURIComponent(kbId)}/search?${params.toString()}`,
  );
}

export async function askKnowledgeBase(
  kbId: string,
  question: string,
  topK = 5,
): Promise<KnowledgeAskResult> {
  return apiRequest<KnowledgeAskResult>(
    `${BASE}/bases/${encodeURIComponent(kbId)}/ask`,
    {
      method: "POST",
      body: JSON.stringify({ question, top_k: topK }),
    },
  );
}

export async function listKnowledgeRevisions(
  kbId: string,
  noteId: string,
  limit = 30,
  offset = 0,
): Promise<RevisionList> {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  return apiRequest<RevisionList>(
    `${BASE}/bases/${encodeURIComponent(kbId)}/notes/${encodeURIComponent(noteId)}/revisions?${params.toString()}`,
  );
}

export async function getKnowledgeRevision(
  kbId: string,
  noteId: string,
  revisionId: string,
): Promise<KnowledgeRevisionDetail> {
  return apiRequest<KnowledgeRevisionDetail>(
    `${BASE}/bases/${encodeURIComponent(kbId)}/notes/${encodeURIComponent(noteId)}/revisions/${encodeURIComponent(revisionId)}`,
  );
}

export async function restoreKnowledgeRevision(
  kbId: string,
  noteId: string,
  revisionId: string,
): Promise<KnowledgeNoteDetail> {
  return apiRequest<KnowledgeNoteDetail>(
    `${BASE}/bases/${encodeURIComponent(kbId)}/notes/${encodeURIComponent(noteId)}/revisions/${encodeURIComponent(revisionId)}/restore`,
    { method: "POST" },
  );
}
