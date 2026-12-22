"use client";

import { useMemo, useState, type ReactNode } from "react";

import { askKnowledgeBase } from "@/lib/knowledgeApi";
import { askLocalKnowledge } from "@/lib/knowledgeLocal";
import type {
  KnowledgeAskResult,
  KnowledgeBase,
  KnowledgeCitation,
  KnowledgeNoteSummary,
} from "@/lib/knowledge";

// 知识库 RAG 问答（CR-20261222-383）：云端走服务端检索 + 可选模型 + 引用核验；
// 本地知识库只在浏览器内做检索与原文摘录，不调用云端接口、不上传内容。

function errorText(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  return "提问失败，请稍后重试。";
}

function engineLabel(result: KnowledgeAskResult): string {
  if (result.engine === "llm") return "模型回答 · 引用已核验";
  if (result.engine === "local-extractive") return "本机检索 · 原文摘录";
  return "摘录式回答 · 未调用模型";
}

function citationHeading(heading: string): string | undefined {
  const parts = heading
    .split(" / ")
    .map((part) => part.trim())
    .filter(Boolean);
  return parts.length > 0 ? parts[parts.length - 1] : undefined;
}

function inlineWithCitations(
  text: string,
  keyPrefix: string,
  byIndex: Map<number, KnowledgeCitation>,
  onCitationClick: (index: number) => void,
): ReactNode[] {
  const parts = text.split(/(\[\d+\])/g);
  return (
    parts.map((part, index) => {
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
            className="mx-0.5 inline-flex h-[18px] min-w-[18px] translate-y-[-1px] items-center justify-center rounded-[5px] bg-accent-weak px-1 align-middle font-mono text-xs font-medium text-accent transition-colors duration-150 hover:bg-accent hover:text-paper"
          >
            {citationIndex}
          </button>
        );
      }
      return <span key={`${keyPrefix}-text-${index}`}>{part}</span>;
    })
  );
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
      <p key={`p-${index}`} className="my-2 whitespace-pre-wrap break-words text-sm leading-7 text-ink first:mt-0 last:mb-0">
        {inlineWithCitations(paragraph.join("\n"), `p${index}`, byIndex, onCitationClick)}
      </p>,
    );
  }
  return <div className="text-sm leading-7 text-ink">{blocks}</div>;
}

export default function KnowledgeAskPanel({
  kb,
  userId,
  notes,
  llmConfigured,
  onOpenNote,
  onGoNotes,
}: {
  kb: KnowledgeBase;
  userId: string;
  notes: KnowledgeNoteSummary[];
  llmConfigured: boolean;
  onOpenNote: (noteId: string, heading?: string) => void;
  onGoNotes: () => void;
}) {
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<KnowledgeAskResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const suggestions = useMemo(() => {
    const items: string[] = [];
    if (notes[0]) items.push(`总结《${notes[0].title}》的要点`);
    const tag = notes.flatMap((note) => note.tags).find(Boolean);
    if (tag) items.push(`关于「${tag}」有哪些记录？`);
    if (notes[1]) items.push(`《${notes[1].title}》主要讲了什么？`);
    return items.slice(0, 3);
  }, [notes]);

  const localLocked = kb.mode === "local" && kb.permission !== "granted";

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
    if (localLocked) {
      setError("本地文件夹尚未授权，请先在左侧重新授权后再提问。");
      return;
    }
    setLoading(true);
    setError("");
    setResult(null);
    try {
      const data =
        kb.mode === "cloud"
          ? await askKnowledgeBase(kb.id, text, 5)
          : await askLocalKnowledge(userId, kb.id, text, 5);
      setResult(data);
    } catch (cause) {
      setError(errorText(cause));
    } finally {
      setLoading(false);
    }
  }

  function jumpToCitation(index: number) {
    const citation = result?.citations.find((item) => item.index === index);
    if (citation) onOpenNote(citation.note_id, citationHeading(citation.heading));
  }

  return (
    <section className="rounded-card border border-line bg-surface p-4 shadow-card sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="font-serif text-xl leading-snug text-ink">问知识库</h2>
          <p className="mt-1 max-w-2xl text-xs leading-6 text-ink-muted">
            先在当前知识库中检索相关段落，再基于这些段落作答；结论会附上可回到原文的引用，没有找到依据时不猜测。
          </p>
        </div>
        <span className="inline-flex shrink-0 items-center gap-1.5 rounded-control border border-line bg-paper px-2.5 py-1 text-xs text-ink-muted">
          <span
            className={`h-1.5 w-1.5 rounded-full ${kb.mode === "cloud" ? "bg-accent" : "bg-ok"}`}
            aria-hidden="true"
          />
          {kb.mode === "cloud" ? "云端检索" : "本机检索"}
        </span>
      </div>

      {kb.mode === "local" ? (
        <div className="mt-3 rounded-control border border-line bg-paper px-3 py-2.5 text-xs leading-6 text-ink-muted">
          本地知识库的问答与检索都只在当前浏览器内完成：内容不会上传服务器，也不会调用云端模型；回答为本机检索到的原文摘录。
        </div>
      ) : !llmConfigured ? (
        <div className="mt-3 rounded-control border border-line bg-paper px-3 py-2.5 text-xs leading-6 text-ink-muted">
          当前服务端未启用语义模型，提问后会返回与问题最相关的原文摘录；启用模型后才会生成归纳回答，并逐条校验引用。
        </div>
      ) : (
        <div className="mt-3 rounded-control border border-line bg-paper px-3 py-2.5 text-xs leading-6 text-ink-muted">
          模型只能依据检索到的笔记片段作答；引用编号与原文片段会逐条核验，模型调用失败时自动回退为原文摘录。
        </div>
      )}

      {localLocked ? (
        <div className="mt-4 rounded-control border border-dashed border-line px-3 py-4 text-xs leading-6 text-ink-muted">
          本地文件夹尚未获得读写授权。请先在左侧知识库卡片上点击「重新授权文件夹」，再回来提问。
        </div>
      ) : notes.length === 0 ? (
        <div className="mt-4 rounded-control border border-dashed border-line px-4 py-6 text-center">
          <p className="text-sm text-ink">这个知识库还没有可检索的笔记。</p>
          <p className="mt-1 text-xs text-ink-muted">先添加几篇笔记，再让知识库基于你自己的内容回答。</p>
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
              <label htmlFor="knowledge-ask-question" className="text-xs font-medium text-ink">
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
                className="inline-flex h-10 items-center justify-center rounded-control bg-ink px-4 text-xs font-medium text-paper transition-colors duration-150 hover:bg-accent disabled:cursor-not-allowed disabled:opacity-40"
              >
                {loading ? "正在检索与组织回答…" : "检索并回答"}
              </button>
              {result ? (
                <button
                  type="button"
                  onClick={() => {
                    setResult(null);
                    setError("");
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
                正在检索相关片段并核验引用…
              </div>
            </div>
          ) : null}

          {result ? (
            <div className="mt-4 border-t border-line pt-4" aria-live="polite">
              <div className="rounded-control border border-line bg-paper px-4 py-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-medium text-ink">
                    {result.status === "insufficient" ? "未找到足够依据" : "回答"}
                  </h3>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="rounded-control border border-line bg-surface px-2 py-0.5 text-xs text-ink-muted">
                      {engineLabel(result)}
                    </span>
                    {result.model ? (
                      <span className="font-mono text-xs text-ink-muted">{result.model}</span>
                    ) : null}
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
                  <p className="mt-2.5 text-xs leading-6 text-ink-muted">{result.degraded_reason}</p>
                ) : null}
                <p className="mt-2.5 text-xs leading-6 text-ink-muted">
                  {kb.mode === "local"
                    ? "以上内容只在当前浏览器内检索与摘录，未上传服务器。"
                    : "回答仅依据当前知识库中的笔记；请点击引用回到原文核对。"}
                </p>
              </div>

              {result.citations.length > 0 ? (
                <div className="mt-3">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-xs font-medium text-ink">引用来源</h3>
                    <span className="font-mono text-xs text-ink-muted">
                      {result.citations.length} 条 · 命中 {result.retrieved_count} 段
                    </span>
                  </div>
                  <ol className="mt-2 space-y-2">
                    {result.citations.map((citation) => (
                      <li key={`${citation.note_id}-${citation.chunk_index}-${citation.index}`}>
                        <button
                          type="button"
                          onClick={() => onOpenNote(citation.note_id, citationHeading(citation.heading))}
                          className="group block w-full rounded-control border border-line bg-surface px-3 py-2.5 text-left transition-colors duration-150 hover:border-ink"
                        >
                          <div className="flex items-start gap-2">
                            <span className="mt-0.5 inline-flex h-[18px] min-w-[18px] shrink-0 items-center justify-center rounded-[5px] bg-accent-weak px-1 font-mono text-xs font-medium text-accent">
                              {citation.index}
                            </span>
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                                <span className="text-sm font-medium text-ink group-hover:text-accent">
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
    </section>
  );
}
