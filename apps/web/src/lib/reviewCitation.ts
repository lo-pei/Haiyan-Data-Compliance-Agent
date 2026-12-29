import type { CitationComparison, CitationSnapshot } from "@/lib/types";

/** 快照是否完整到可展示；旧数据可能为 {}、null、非对象或缺少 law。 */
export function resolveCitationSnapshot(value: unknown): CitationSnapshot | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const law = (value as { law?: unknown }).law;
  if (!law || typeof law !== "object" || Array.isArray(law)) return null;
  if (Object.keys(law).length === 0) return null;
  return value as CitationSnapshot;
}

/** 仅允许 http/https 绝对地址作为来源链接，其余一律按纯文本展示。 */
export function isSafeSourceUrl(value: string | null | undefined): boolean {
  if (typeof value !== "string") return false;
  const trimmed = value.trim();
  if (!trimmed) return false;
  if (!/^https?:\/\//i.test(trimmed)) return false;
  if (/[\s\u0000-\u001f\u007f]/.test(trimmed)) return false;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch {
    return false;
  }
}

const SNAPSHOT_STATUS_LABELS: Record<string, string> = {
  captured: "已保存审查时条文原文",
  article_not_indexed: "审查时未收录该条文原文快照",
  law_code_missing: "审查时未确定法规编码，未保存条文原文快照",
};

/** 快照自身状态说明；未知状态保留原值，避免静默当作已收录。 */
export function citationSnapshotStatusLabel(status: string | null | undefined): string {
  const key = (status ?? "").trim();
  if (!key) return "快照状态未知";
  return SNAPSHOT_STATUS_LABELS[key] ?? `其他快照状态（${key}）`;
}

/** 与后端 citation_snapshot_status 对齐：缺状态字段时按是否保存原文推断。 */
export function resolveCitationSnapshotStatus(law: {
  snapshot_status?: string | null;
  article_text?: string | null;
} | null | undefined): string {
  const status = (law?.snapshot_status ?? "").trim();
  if (status) return status;
  return (law?.article_text ?? "").trim() ? "captured" : "article_not_indexed";
}

/** 施行日期：缺失或标记 pending 时显示「日期待核」，不推定具体日期。 */
export function citationEffectiveDateLabel(
  effectiveDate: string | null | undefined,
  effectiveDateStatus?: string | null,
): string {
  const date = (effectiveDate ?? "").trim();
  const status = (effectiveDateStatus ?? "").trim().toLowerCase();
  if (status === "pending" || !date) return "日期待核";
  return date;
}

/** 缺失值展示兜底；仅用于展示，不用现行语料补历史快照空位。 */
export function citationDisplayValue(value: string | null | undefined, fallback = "未知"): string {
  const text = (value ?? "").trim();
  return text || fallback;
}

export const CITATION_CHANGE_FIELD_LABELS: Record<string, string> = {
  article_text: "条文原文",
  topic: "主题",
  effective_date: "施行日期",
  corpus_version: "语料版本",
  source_url: "来源链接",
};

export function citationChangeFieldLabel(field: string): string {
  return CITATION_CHANGE_FIELD_LABELS[field] ?? field;
}

/** changes 只保留后端返回的字段名（去空、去重、保序）。 */
export function normalizeCitationChanges(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  const seen = new Set<string>();
  const fields: string[] = [];
  for (const item of value) {
    if (typeof item !== "string") continue;
    const field = item.trim();
    if (!field || seen.has(field)) continue;
    seen.add(field);
    fields.push(field);
  }
  return fields;
}

export function citationCompareStatusLabel(status: string): string {
  switch (status) {
    case "same":
      return "与审查时一致";
    case "changed":
      return "与审查时相比有变化";
    case "snapshot_missing":
      return "未保存审查时快照，无法对比";
    case "current_unavailable":
      return "暂无法完成对比";
    default:
      return "对比结果未知";
  }
}

/** 对比状态对应的人工可读说明（不替代现行条文本身）。 */
export function citationCompareHint(data: Pick<CitationComparison, "status" | "current">): string {
  switch (data.status) {
    case "same":
      return "现行条文原文、主题、施行日期、语料版本与来源均与审查时快照一致。";
    case "changed":
      return "现行版与审查时快照不一致。原结论基于审查时版本，请结合下方现行条文人工复核是否仍适用。";
    case "snapshot_missing":
      return "该结论为旧数据，未保存审查时法条快照，仅记录法规名称与条号；下方现行版仅供核对，不代表审查时依据。";
    case "current_unavailable":
      return data.current?.available
        ? "审查时快照未收录条文原文，无法与现行版逐项对比；下方现行版仅供核对，不代表审查时依据。"
        : "无法与审查时快照逐项对比，原因见下方现行版说明。";
    default:
      return "接口返回了未识别的对比状态，请以快照与现行版内容为准。";
  }
}

/** changes 摘要为空时的说明。 */
export function citationChangesNote(status: string, changes: string[]): string {
  if (changes.length > 0) return "";
  switch (status) {
    case "same":
      return "无（与审查时一致）";
    case "changed":
      return "未返回具体字段，请以下方现行版内容为准";
    case "snapshot_missing":
      return "无可比快照";
    case "current_unavailable":
      return "无可比现行条文";
    default:
      return "—";
  }
}
