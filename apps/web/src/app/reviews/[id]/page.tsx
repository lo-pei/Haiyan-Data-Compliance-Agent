"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import AppShell from "@/components/AppShell";
import {
  ApiError,
  getDocument,
  getReview,
  getSegments,
  getToken,
} from "@/lib/api";
import type { DocumentItem, Finding, Review, Segment } from "@/lib/types";

const SEVERITY = {
  high: { label: "高", color: "var(--danger)" },
  medium: { label: "中", color: "var(--warn)" },
  low: { label: "低", color: "var(--ink-muted)" },
} as const;

export default function ReviewPage() {
  const router = useRouter();
  const params = useParams<{ id: string }>();
  const reviewId = params.id;

  const [review, setReview] = useState<Review | null>(null);
  const [document, setDocument] = useState<DocumentItem | null>(null);
  const [segments, setSegments] = useState<Segment[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }

    let cancelled = false;

    async function load() {
      try {
        const current = await getReview(reviewId);
        const [doc, segs] = await Promise.all([
          getDocument(current.document_id),
          getSegments(current.document_id),
        ]);
        if (cancelled) return;
        setReview(current);
        setDocument(doc);
        setSegments(segs);
        setSelectedId(current.findings[0]?.id ?? "");
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.message : "加载审查结果失败");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void load();
    return () => {
      cancelled = true;
    };
  }, [reviewId, router]);

  const findings = review?.findings ?? [];
  const selected = useMemo(
    () => findings.find((item) => item.id === selectedId) ?? findings[0] ?? null,
    [findings, selectedId],
  );

  const flaggedSegments = useMemo(() => {
    const map = new Map<number, Finding[]>();
    for (const finding of findings) {
      if (finding.segment_index === null) continue;
      const list = map.get(finding.segment_index) ?? [];
      list.push(finding);
      map.set(finding.segment_index, list);
    }
    return map;
  }, [findings]);

  function jumpTo(finding: Finding) {
    setSelectedId(finding.id);
    if (finding.segment_index === null) return;
    const anchor = window.document.getElementById(`segment-${finding.segment_index}`);
    anchor?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  return (
    <AppShell active="workbench">
      <div className="flex flex-wrap items-center gap-3 text-xs text-ink-muted">
        <Link href="/" className="underline underline-offset-4 hover:text-ink">
          返回工作台
        </Link>
        <span>/</span>
        <span className="font-mono">审查 {reviewId.slice(0, 8)}</span>
      </div>

      <div className="mt-4 flex flex-wrap items-end justify-between gap-4 border-b border-line pb-5">
        <div>
          <h1 className="font-serif text-2xl text-ink">
            {document?.filename ?? "加载中…"}
          </h1>
          <p className="mt-1 font-mono text-[11px] text-ink-muted">
            规则集 {review?.rule_set_version ?? "—"} · 文本 {document?.char_count ?? 0} 字 ·
            条款 {segments.length} 条
          </p>
        </div>
        <div className="text-right">
          <p className="text-[11px] text-ink-muted">风险项</p>
          <p className="font-mono text-2xl text-ink">{review?.findings_count ?? 0}</p>
        </div>
      </div>

      {error ? (
        <p role="alert" className="mt-4 border-l-2 border-danger pl-3 text-xs text-danger">
          {error}
        </p>
      ) : null}

      {loading ? (
        <p className="py-16 text-xs text-ink-muted">正在加载审查结果…</p>
      ) : (
        <div className="mt-6 grid gap-8 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1.1fr)]">
          <section aria-label="原文条款">
            <h2 className="mb-3 text-[11px] uppercase tracking-wider text-ink-muted">
              原文
            </h2>
            <div className="max-h-[68vh] overflow-y-auto border-t border-line pr-2">
              {segments.map((segment) => {
                const hits = flaggedSegments.get(segment.index) ?? [];
                const isSelected =
                  selected?.segment_index !== null && selected?.segment_index === segment.index;
                const body = segment.text.startsWith(segment.heading)
                  ? segment.text.slice(segment.heading.length).trimStart()
                  : segment.text;
                return (
                  <article
                    key={segment.index}
                    id={`segment-${segment.index}`}
                    className={`border-b border-line py-4 pl-4 ${
                      hits.length
                        ? "border-l-[3px] border-l-danger"
                        : "border-l-[3px] border-l-transparent"
                    } ${isSelected ? "bg-accent-weak/40" : ""}`}
                  >
                    <div className="flex items-baseline gap-3">
                      <span className="font-mono text-[11px] text-ink-muted">
                        {String(segment.index + 1).padStart(2, "0")}
                      </span>
                      <h3 className="font-serif text-[15px] text-ink">{segment.heading}</h3>
                    </div>
                    {body ? (
                      <p className="mt-2 whitespace-pre-wrap text-[13px] leading-7 text-ink">
                        {body}
                      </p>
                    ) : null}
                  </article>
                );
              })}
            </div>
          </section>

          <section aria-label="风险清单" className="xl:border-l xl:border-line xl:pl-8">
            <h2 className="mb-3 text-[11px] uppercase tracking-wider text-ink-muted">
              风险清单
            </h2>
            {findings.length === 0 ? (
              <div className="border border-line bg-surface p-5">
                <p className="text-sm text-ink">内置规则未发现风险</p>
                <p className="mt-2 text-xs leading-6 text-ink-muted">
                  这只代表当前规则集覆盖的检查项通过，不等同于整体合规。语义判定通道尚未接入。
                </p>
              </div>
            ) : (
              <ul className="divide-y divide-line border-t border-line">
                {findings.map((finding) => {
                  const severity = SEVERITY[finding.severity] ?? SEVERITY.low;
                  const active = selected?.id === finding.id;
                  return (
                    <li key={finding.id}>
                      <button
                        type="button"
                        onClick={() => jumpTo(finding)}
                        aria-pressed={active}
                        className={`block w-full border-l-[3px] py-4 pl-4 pr-3 text-left transition-colors duration-150 ${
                          active ? "bg-accent-weak/50" : "hover:bg-surface"
                        }`}
                        style={{ borderLeftColor: severity.color }}
                      >
                        <div className="flex items-center justify-between gap-3">
                          <span className="text-sm text-ink">{finding.rule_name}</span>
                          <span
                            className="font-mono text-[11px]"
                            style={{ color: severity.color }}
                          >
                            {severity.label}
                          </span>
                        </div>
                        <div className="mt-1 font-mono text-[11px] text-ink-muted">
                          {finding.rule_id} · {finding.article}
                        </div>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          <section aria-label="证据" className="xl:border-l xl:border-line xl:pl-8">
            <h2 className="mb-3 text-[11px] uppercase tracking-wider text-ink-muted">
              证据与依据
            </h2>
            {selected ? (
              <div className="space-y-6">
                <div>
                  <p className="text-[11px] text-ink-muted">法条</p>
                  <p className="mt-1 text-sm text-ink">{selected.law}</p>
                  <p className="font-mono text-[13px] text-ink">{selected.article}</p>
                </div>

                <div>
                  <p className="text-[11px] text-ink-muted">原文引用</p>
                  <blockquote className="mt-1 border-l-2 border-line pl-4 text-[13px] leading-7 text-ink">
                    {selected.evidences[0]?.quote ?? "该规则为缺失项判定，无对应原文引用。"}
                  </blockquote>
                  {selected.evidences[0] ? (
                    <p className="mt-1 font-mono text-[11px] text-ink-muted">
                      位置 {selected.evidences[0].char_start}–{selected.evidences[0].char_end}
                    </p>
                  ) : null}
                </div>

                <div>
                  <p className="text-[11px] text-ink-muted">整改建议</p>
                  <p className="mt-1 text-[13px] leading-7 text-ink">{selected.suggestion}</p>
                </div>

                <dl className="grid grid-cols-2 gap-3 border-t border-line pt-4 text-[11px] text-ink-muted">
                  <div>
                    <dt>判定来源</dt>
                    <dd className="font-mono text-ink">{selected.source}</dd>
                  </div>
                  <div>
                    <dt>置信度</dt>
                    <dd className="font-mono text-ink">{selected.confidence.toFixed(2)}</dd>
                  </div>
                </dl>
              </div>
            ) : (
              <p className="text-xs text-ink-muted">选择左侧风险项查看依据。</p>
            )}
          </section>
        </div>
      )}
    </AppShell>
  );
}
