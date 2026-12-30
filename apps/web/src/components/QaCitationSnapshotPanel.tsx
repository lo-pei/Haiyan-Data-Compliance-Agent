"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";

import { ApiError, getLawQaCitations } from "@/lib/api";
import { isSafeSourceUrl } from "@/lib/reviewCitation";
import type {
  LawQaBasisCitationCheck,
  LawQaCitationDiffItem,
  LawQaCitationSnapshot,
} from "@/lib/types";

/** 快照对比字段的中文标签；未识别的字段原样显示，避免静默吞掉后端新增的差异。 */
const CHANGE_FIELD_LABELS: Record<string, string> = {
  content: "条文原文",
  topic: "主题",
  corpus_version: "语料版本",
  effective_date: "施行日期",
  source_url: "来源链接",
};

/** 顶层核对状态标签：文案固定，未知状态不冒充“一致”。 */
const TOP_STATUS_LABELS: Record<string, string> = {
  same: "与现行语料一致",
  changed: "存在差异",
  snapshot_missing: "未保存问答时条文快照",
};

const TOP_STATUS_TONES: Record<string, string> = {
  same: "text-ok",
  changed: "text-warn",
  snapshot_missing: "text-ink-muted",
};

/** 逐条对比状态标签；unknown 不显示为通过。 */
const ITEM_STATUS_LABELS: Record<string, string> = {
  same: "与现行语料一致",
  changed: "存在差异",
  current_unavailable: "现行版不可用",
};

const ITEM_STATUS_TONES: Record<string, string> = {
  same: "text-ok",
  changed: "text-warn",
  current_unavailable: "text-warn",
};

type BasisVerdict = "verified" | "mismatch" | "no_quote" | "no_snapshot" | "unknown";

/**
 * basis 原句核验结论只由 snapshot_found / quote_verified 两个布尔值推导：
 * 仅当 snapshot_found === true 且 quote_verified === true 才算通过；
 * false / null / 缺字段一律按未通过或未知如实展示。
 */
function basisVerdict(entry: LawQaBasisCitationCheck): BasisVerdict {
  if (entry.snapshot_found === true) {
    if (entry.quote_verified === true) return "verified";
    if (entry.quote_verified === false) return "mismatch";
    return "no_quote";
  }
  if (entry.snapshot_found === false) return "no_snapshot";
  return "unknown";
}

const BASIS_VERDICT_META: Record<BasisVerdict, { label: string; tone: string }> = {
  verified: { label: "原句已在问答时快照中核对", tone: "text-ok" },
  mismatch: { label: "原句未能在快照中逐字匹配，可能为改写", tone: "text-warn" },
  no_quote: { label: "未提供引用原句，未做原句核验", tone: "text-ink-muted" },
  no_snapshot: { label: "未找到对应条文快照，未做原句核验", tone: "text-warn" },
  unknown: { label: "核验结果未知，未确认原句", tone: "text-ink-muted" },
};

function textOr(value: string | null | undefined, fallback: string): string {
  const text = typeof value === "string" ? value.trim() : "";
  return text || fallback;
}

/** 施行日期缺失时标“日期待核”，不推定具体日期。 */
function effectiveDateLabel(value: string | null | undefined): string {
  return textOr(value, "日期待核");
}

function countOr(value: number | null | undefined, fallback: number): number {
  return typeof value === "number" && Number.isFinite(value) ? Math.max(0, value) : fallback;
}

/** 按后端 changes 字段名去空、去重、保序；只认字符串，避免脏数据渲染成对象。 */
function normalizeChanges(value: unknown): string[] {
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

function changeFieldLabel(field: string): string {
  return CHANGE_FIELD_LABELS[field] ?? field;
}

/** 仅 http/https 绝对地址可点击；其余来源按纯文本展示，不生成可执行链接。 */
function SourceLink({ url }: { url: string | null | undefined }) {
  const raw = (url ?? "").trim();
  if (!raw) return <span className="text-ink-muted">未标注</span>;
  if (!isSafeSourceUrl(raw)) {
    return (
      <span className="wrap-anywhere">
        <span className="text-ink">{raw}</span>
        <span className="ml-1 text-ink-muted">（非 http/https 链接，不可点击）</span>
      </span>
    );
  }
  return (
    <a
      href={raw}
      target="_blank"
      rel="noopener noreferrer"
      className="wrap-anywhere text-ink underline underline-offset-4 hover:text-accent"
    >
      {raw}
    </a>
  );
}

function ChangedTag({ active }: { active: boolean }) {
  if (!active) return null;
  return <span className="ml-1 text-[11px] text-warn">有变化</span>;
}

/** 单条问答时条文快照：问答时字段、可折叠原文、与现行版的差异或不可用说明。 */
function CitationDiffCard({
  item,
  index,
}: {
  item: LawQaCitationDiffItem;
  index: number;
}) {
  const snapshot = item.snapshot;
  const current = item.current;
  const status = item.status;
  const lawName = textOr(item.law_name, textOr(snapshot?.law_name, "法规未标注"));
  const articleNo = textOr(item.article_no, textOr(snapshot?.article_no, "条号未标注"));
  const statusLabel =
    ITEM_STATUS_LABELS[status] ??
    (status ? `其他对比状态（${status}）` : "对比状态未知");
  const statusTone = ITEM_STATUS_TONES[status] ?? "text-ink-muted";
  const changes = normalizeChanges(item.changes);
  const changedFields = new Set(status === "changed" ? changes : []);
  const isChanged = status === "changed";
  const snapshotContent = (snapshot?.content ?? "").trim() ? snapshot.content : "";
  const currentContent = (current?.content ?? "").trim() ? current.content : "";
  const currentAvailable = current?.available === true;
  const snapshotTopic = textOr(snapshot?.topic, "未标注");
  const snapshotVersion = textOr(snapshot?.corpus_version, "未标注");
  const snapshotSource = snapshot?.source_url ?? "";

  return (
    <li className="min-w-0 rounded-control border border-line bg-surface px-3 py-3">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <p className="min-w-0 flex-1 basis-[200px] text-xs leading-5 text-ink">
          <span className="font-mono">
            {lawName} · {articleNo}
          </span>
          <span className="ml-2 font-mono text-[11px] text-ink-muted">快照 {index + 1}</span>
        </p>
        <span
          className={`inline-flex shrink-0 items-center rounded-control border border-line px-1.5 py-0.5 text-[11px] leading-5 ${statusTone}`}
        >
          {statusLabel}
        </span>
      </div>

      <dl className="mt-2 grid gap-x-4 gap-y-1.5 text-[11px] leading-5 sm:grid-cols-2">
        <div className="min-w-0">
          <dt className="text-ink-muted">主题（问答时）</dt>
          <dd className="wrap-anywhere text-ink">{snapshotTopic}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-ink-muted">语料版本（问答时）</dt>
          <dd className="break-all text-ink">{snapshotVersion}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-ink-muted">施行日期（问答时）</dt>
          <dd className="wrap-anywhere text-ink">
            {effectiveDateLabel(snapshot?.effective_date)}
          </dd>
        </div>
        <div className="min-w-0">
          <dt className="text-ink-muted">来源链接（问答时）</dt>
          <dd className="min-w-0 wrap-anywhere text-ink">
            <SourceLink url={snapshotSource} />
          </dd>
        </div>
      </dl>

      {snapshotContent ? (
        <details className="mt-2 border-t border-line pt-2">
          <summary className="cursor-pointer text-[11px] leading-5 text-ink-muted hover:text-ink">
            问答时条文原文（{snapshotContent.length} 字）
          </summary>
          <p className="mt-2 whitespace-pre-wrap wrap-anywhere border-l-2 border-line pl-3 text-sm leading-6 text-ink">
            {snapshotContent}
          </p>
        </details>
      ) : (
        <p className="mt-2 border-t border-line pt-2 text-[11px] leading-5 text-ink-muted">
          问答时快照未包含条文原文。
        </p>
      )}

      {isChanged ? (
        <div className="mt-2 border-t border-line pt-2">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <h5 className="text-[11px] leading-5 text-ink-muted">与现行语料存在差异</h5>
            {changes.length > 0 ? (
              <ul aria-label="发生变化的字段" className="flex flex-wrap gap-1">
                {changes.map((field) => (
                  <li
                    key={field}
                    className="rounded-control border border-line px-1.5 py-0.5 text-[11px] leading-5 text-warn"
                  >
                    {changeFieldLabel(field)}
                  </li>
                ))}
              </ul>
            ) : (
              <span className="text-[11px] leading-5 text-ink-muted">
                后端未列出具体变化字段
              </span>
            )}
          </div>

          {currentAvailable ? (
            <div className="mt-2">
              <dl className="grid gap-x-4 gap-y-1.5 text-[11px] leading-5 sm:grid-cols-2">
                <div className="min-w-0">
                  <dt className="text-ink-muted">
                    现行版主题
                    <ChangedTag active={changedFields.has("topic")} />
                  </dt>
                  <dd className="wrap-anywhere text-ink">
                    {textOr(current?.topic, "未标注")}
                  </dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-ink-muted">
                    现行版语料版本
                    <ChangedTag active={changedFields.has("corpus_version")} />
                  </dt>
                  <dd className="break-all text-ink">
                    {textOr(current?.corpus_version, "未标注")}
                  </dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-ink-muted">
                    现行版施行日期
                    <ChangedTag active={changedFields.has("effective_date")} />
                  </dt>
                  <dd className="wrap-anywhere text-ink">
                    {effectiveDateLabel(current?.effective_date)}
                  </dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-ink-muted">
                    现行版来源链接
                    <ChangedTag active={changedFields.has("source_url")} />
                  </dt>
                  <dd className="min-w-0 wrap-anywhere text-ink">
                    <SourceLink url={current?.source_url} />
                  </dd>
                </div>
              </dl>

              {currentContent ? (
                <details className="mt-2 border-t border-line pt-2">
                  <summary className="cursor-pointer text-[11px] leading-5 text-ink-muted hover:text-ink">
                    现行版条文原文（{currentContent.length} 字）
                    <ChangedTag active={changedFields.has("content")} />
                  </summary>
                  <p className="mt-2 whitespace-pre-wrap wrap-anywhere border-l-2 border-line pl-3 text-sm leading-6 text-ink">
                    {currentContent}
                  </p>
                </details>
              ) : (
                <p className="mt-2 border-t border-line pt-2 text-[11px] leading-5 text-ink-muted">
                  现行版未返回条文原文。
                </p>
              )}

              {current?.message ? (
                <p className="mt-1.5 wrap-anywhere border-l-2 border-line pl-3 text-[11px] leading-5 text-ink-muted">
                  {current.message}
                </p>
              ) : null}
            </div>
          ) : (
            <p className="mt-1.5 wrap-anywhere border-l-2 border-warn pl-3 text-xs leading-6 text-ink">
              现行版不可用：
              {textOr(current?.message, "现行语料未收录该条文，暂无法查看现行版。")}
            </p>
          )}
        </div>
      ) : null}

      {status === "current_unavailable" ? (
        <div className="mt-2 border-t border-line pt-2">
          <p className="wrap-anywhere border-l-2 border-warn pl-3 text-xs leading-6 text-ink">
            现行版不可用：
            {textOr(current?.message, "现行语料未收录该条文，暂无法与现行版对比。")}
          </p>
        </div>
      ) : null}
    </li>
  );
}

/** 单条 basis 原句核验：通过 / 未逐字匹配 / 无快照 / 无原句 / 未知 五种结论分开显示。 */
function BasisCheckRow({ entry }: { entry: LawQaBasisCitationCheck }) {
  const verdict = basisVerdict(entry);
  const meta = BASIS_VERDICT_META[verdict];
  const quote = (entry.quote ?? "").trim() ? entry.quote : "";
  const lawName = textOr(entry.law_name, "法规未标注");
  const articleNo = textOr(entry.article_no, "条号未标注");
  const snapshotArticleNo = textOr(entry.snapshot_article_no, "");
  const note = (entry.note ?? "").trim();
  const showNote = Boolean(note) && note !== meta.label;
  // 长引文或含换行的引文默认折叠，短引文直接展示；两者内容都在 DOM 中可读。
  const foldQuote = quote.length > 80 || quote.includes("\n");
  const snapshotFoundText =
    entry.snapshot_found === true ? "true" : entry.snapshot_found === false ? "false" : "未知";
  const quoteVerifiedText =
    entry.quote_verified === true ? "true" : entry.quote_verified === false ? "false" : "null";

  return (
    <li className="min-w-0 rounded-control border border-line bg-surface px-3 py-2.5">
      <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <p className="min-w-0 flex-1 basis-[200px] text-xs leading-5 text-ink">
          <span className="font-mono">
            {lawName} · {articleNo}
          </span>
          {snapshotArticleNo && snapshotArticleNo !== articleNo ? (
            <span className="ml-2 text-[11px] text-ink-muted">
              快照匹配条文：{snapshotArticleNo}
            </span>
          ) : null}
        </p>
        <span
          className={`inline-flex shrink-0 items-center rounded-control border border-line px-1.5 py-0.5 text-[11px] leading-5 ${meta.tone}`}
        >
          {meta.label}
        </span>
      </div>

      {quote ? (
        foldQuote ? (
          <details className="mt-1.5">
            <summary className="cursor-pointer text-[11px] leading-5 text-ink-muted hover:text-ink">
              引用原句（{quote.length} 字，点击展开）
            </summary>
            <blockquote className="mt-1.5 whitespace-pre-wrap wrap-anywhere border-l-2 border-line pl-3 text-sm leading-6 text-ink">
              「{quote}」
            </blockquote>
          </details>
        ) : (
          <blockquote className="mt-1.5 whitespace-pre-wrap wrap-anywhere border-l-2 border-line pl-3 text-sm leading-6 text-ink">
            「{quote}」
          </blockquote>
        )
      ) : (
        <p className="mt-1.5 text-[11px] leading-5 text-ink-muted">未提供引用原句。</p>
      )}

      {entry.reason ? (
        <p className="mt-1 wrap-anywhere text-[11px] leading-5 text-ink-muted">
          引用理由：{entry.reason}
        </p>
      ) : null}

      <p className="mt-1 font-mono text-[11px] leading-5 text-ink-muted">
        snapshot_found={snapshotFoundText} · quote_verified={quoteVerifiedText}
      </p>

      {showNote ? (
        <p className="mt-1 wrap-anywhere border-l-2 border-line pl-3 text-[11px] leading-5 text-ink-muted">
          核验说明：{note}
        </p>
      ) : null}
    </li>
  );
}

type QaCitationSnapshotPanelProps = {
  /** 当前激活答案对应的问答记录 ID；为空时不发请求，只显示短提示。 */
  recordId: string;
};

/**
 * “问答引用快照”面板：按问答记录读取问答时条文快照、与现行语料对比及 basis 原句核验。
 * 加载/错误/重试状态全部收敛在本组件内，不影响答案正文、反馈、继续会话、导出与检索。
 * 记录切换或卸载时通过序号作废在途响应；父组件传入 recordId 作为 key 以重置展开状态。
 */
export default function QaCitationSnapshotPanel({ recordId }: QaCitationSnapshotPanelProps) {
  const headingId = useId();
  const normalizedId = (recordId ?? "").trim();

  const [data, setData] = useState<LawQaCitationSnapshot | null>(null);
  // 有记录编号时首帧即视为加载中，避免挂载瞬间闪过“尚未读取”的空态。
  const [loading, setLoading] = useState(() => Boolean(normalizedId));
  const [error, setError] = useState("");
  const seqRef = useRef(0);

  const load = useCallback(async () => {
    if (!normalizedId) return;
    const seq = seqRef.current + 1;
    seqRef.current = seq;
    setLoading(true);
    setError("");
    try {
      const snapshot = await getLawQaCitations(normalizedId);
      if (seqRef.current !== seq) return;
      setData(snapshot);
    } catch (err) {
      if (seqRef.current !== seq) return;
      setError(
        err instanceof ApiError && err.message
          ? err.message
          : "读取问答引用快照失败，请稍后重试",
      );
    } finally {
      if (seqRef.current === seq) setLoading(false);
    }
  }, [normalizedId]);

  useEffect(() => {
    // 切换答案/记录：作废在途响应、清空上一份快照，再自动加载一次。
    seqRef.current += 1;
    setData(null);
    setError("");
    setLoading(false);
    if (!normalizedId) return;
    void load();
    return () => {
      // 卸载或 recordId 变化后忽略陈旧响应。
      seqRef.current += 1;
    };
  }, [normalizedId, load]);

  if (!normalizedId) {
    return (
      <section
        aria-labelledby={headingId}
        className="mt-5 min-w-0 rounded-control border border-line bg-paper px-3 py-3 sm:px-4"
      >
        <h3 id={headingId} className="text-xs text-ink">
          问答引用快照
        </h3>
        <p className="mt-1 wrap-anywhere text-xs leading-5 text-ink-muted">
          当前答案未关联问答记录，无法核对问答时条文快照与引用原句。
        </p>
      </section>
    );
  }

  const status = data?.status ?? "";
  const topStatusLabel =
    TOP_STATUS_LABELS[status] ??
    (data ? (status ? `核对状态未知（${status}）` : "核对状态未知") : "");
  const topStatusTone = TOP_STATUS_TONES[status] ?? "text-ink-muted";
  const items = Array.isArray(data?.items) ? data.items : [];
  const basis = Array.isArray(data?.basis) ? data.basis : [];
  const total = countOr(data?.total, items.length);
  const changedCount = countOr(data?.changed_count, 0);
  const unavailableCount = countOr(data?.unavailable_count, 0);
  const message = textOr(data?.message, "");
  const errorPrefix = data ? "重新核对失败" : "读取问答引用快照失败";

  return (
    <section
      aria-labelledby={headingId}
      aria-busy={loading}
      className="mt-5 min-w-0 rounded-control border border-line bg-paper"
    >
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 border-b border-line px-3 py-3 sm:px-4">
        <div className="min-w-0 flex-1 basis-[220px]">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <h3 id={headingId} className="text-xs text-ink">
              问答引用快照
            </h3>
            {topStatusLabel ? (
              <span
                className={`inline-flex items-center rounded-control border border-line px-1.5 py-0.5 text-[11px] leading-5 ${topStatusTone}`}
              >
                {topStatusLabel}
              </span>
            ) : null}
          </div>
          <p className="mt-1 max-w-[78ch] text-[11px] leading-5 text-ink-muted">
            展示问答时保存的条文快照，并与现行语料逐项对比；basis 引用原句仅依据问答时快照核验。
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading}
          aria-busy={loading}
          className="h-8 shrink-0 border border-line rounded-control bg-surface px-3 text-xs text-ink transition-colors hover:border-ink disabled:opacity-40"
        >
          {loading ? "核对中…" : "重新核对"}
        </button>
      </div>

      <div className="px-3 py-3 text-xs sm:px-4">
        {loading && !data ? (
          <p role="status" className="leading-6 text-ink-muted">
            正在读取问答引用快照…
          </p>
        ) : null}

        {error ? (
          <div
            role="alert"
            className="flex flex-wrap items-center gap-x-3 gap-y-1 border-l-2 border-danger pl-3 text-xs leading-6 text-danger"
          >
            <span className="min-w-0 wrap-anywhere">
              {errorPrefix}：{error}
            </span>
            <button
              type="button"
              onClick={() => void load()}
              disabled={loading}
              className="shrink-0 text-xs text-ink underline underline-offset-4 hover:text-ink-muted disabled:opacity-40"
            >
              {loading ? "重试中…" : "重试"}
            </button>
          </div>
        ) : null}

        {loading && data ? (
          <p role="status" className="mb-2 text-[11px] leading-5 text-ink-muted">
            正在重新核对问答引用快照…
          </p>
        ) : null}

        {!data && !loading && !error ? (
          <p className="leading-6 text-ink-muted">尚未读取到问答引用快照。</p>
        ) : null}

        {data ? (
          <div className="space-y-4">
            <div>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] leading-5 text-ink-muted">
                <span>条文总数 {total}</span>
                <span>存在差异 {changedCount}</span>
                <span>现行版不可用 {unavailableCount}</span>
              </div>
              {message ? (
                <p className="mt-1.5 wrap-anywhere border-l-2 border-line pl-3 leading-6 text-ink">
                  {message}
                </p>
              ) : null}
            </div>

            <div>
              <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                <h4 className="text-xs text-ink-muted">问答时条文快照与现行版对比</h4>
                <span className="font-mono text-[11px] text-ink-muted">共 {items.length} 条</span>
              </div>
              {items.length > 0 ? (
                <ul className="mt-2 flex flex-col gap-3">
                  {items.map((item, index) => (
                    <CitationDiffCard
                      key={`${item.law_code}-${item.article_no}-${index}`}
                      item={item}
                      index={index}
                    />
                  ))}
                </ul>
              ) : (
                <p className="mt-2 wrap-anywhere border-l-2 border-line pl-3 leading-6 text-ink-muted">
                  {data.snapshot_available
                    ? "本次问答未保存可对比的条文快照。"
                    : "未保存问答时条文快照，无法与现行语料逐条对比。"}
                </p>
              )}
            </div>

            <div>
              <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                <h4 className="text-xs text-ink-muted">basis 引用原句核验</h4>
                <span className="font-mono text-[11px] text-ink-muted">共 {basis.length} 条</span>
              </div>
              <p className="mt-1 max-w-[78ch] text-[11px] leading-5 text-ink-muted">
                仅核验引用原句是否逐字出现在问答时保存的条文快照中；未逐字匹配、未找到快照或结果未知均不视为通过。
              </p>
              {basis.length > 0 ? (
                <ul className="mt-2 flex flex-col gap-2.5">
                  {basis.map((entry, index) => (
                    <BasisCheckRow
                      key={`${entry.law_name}-${entry.article_no}-${index}`}
                      entry={entry}
                    />
                  ))}
                </ul>
              ) : (
                <p className="mt-2 text-[11px] leading-5 text-ink-muted">
                  本次问答没有可核验的 basis 引用。
                </p>
              )}
            </div>
          </div>
        ) : null}
      </div>
    </section>
  );
}
