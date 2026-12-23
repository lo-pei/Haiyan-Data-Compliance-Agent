"use client";

import React from "react";

import { readCachedUiPreferences } from "@/lib/uiPreferences";

// 知识库 Markdown 阅读视图（CR-20261222-383）：无第三方依赖、无 raw HTML。
// 支持标题 / 段落 / 列表 / 任务列表 / 引用 / 代码块 / 表格 / 分隔线 / 常见行内语法，
// 以及 Obsidian 风格 [[标题]]、[[标题|别名]]、[[标题#章节]] 双链；链接解析结果由父组件提供。

export type KnowledgeMarkdownProps = {
  content: string;
  /** 点击 [[wikilink]]；未提供时只渲染不可点击样式。 */
  onWikiLink?: (target: string, heading?: string) => void;
  /** 目标笔记是否存在；未提供时按已存在样式渲染。 */
  isWikiLinkResolved?: (target: string) => boolean;
  /** 内容标题相对页面 h1 的起始层级（默认 2：Markdown # 渲染为 h3，避免跳级）。 */
  headingBase?: number;
  /** 同一页面出现多个阅读区时用于避免 heading id 冲突（默认 heading）。 */
  idPrefix?: string;
  className?: string;
  /** 链接打开方式；未传时读取本地缓存的个性化设置。 */
  linkOpenMode?: "same" | "new_tab";
};

type RenderContext = {
  onWikiLink?: (target: string, heading?: string) => void;
  isWikiLinkResolved?: (target: string) => boolean;
  headingBase: number;
  idPrefix: string;
  linkOpenMode: "same" | "new_tab";
  /** 引用块内的标题不进入大纲（与 extractHeadings 的统计口径一致），避免后续锚点错位。 */
  inBlockquote?: boolean;
};

type RenderState = { heading: number; key: number };

const FENCE_RE = /^\s*(`{3,}|~{3,})(.*)$/;
const HEADING_RE = /^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$/;
const HR_RE = /^\s{0,3}((\*\s*){3,}|(-\s*){3,}|(_\s*){3,})$/;
const LIST_RE = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const QUOTE_RE = /^\s{0,3}>\s?(.*)$/;

function isTableSeparator(line: string): boolean {
  return /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
}

function isTableStart(lines: string[], index: number): boolean {
  if (index + 1 >= lines.length) return false;
  return lines[index].includes("|") && isTableSeparator(lines[index + 1]);
}

function isBlockStart(lines: string[], index: number): boolean {
  const line = lines[index] ?? "";
  return (
    !line.trim() ||
    FENCE_RE.test(line) ||
    HEADING_RE.test(line) ||
    HR_RE.test(line) ||
    LIST_RE.test(line) ||
    QUOTE_RE.test(line) ||
    isTableStart(lines, index)
  );
}

function safeUrl(raw: string): string | null {
  const url = raw.trim();
  if (!url) return null;
  if (url.startsWith("#")) return url;
  if (/^(https?:|mailto:|tel:)/i.test(url)) return url;
  return null;
}

function splitTableRow(line: string): string[] {
  let text = line.trim();
  if (text.startsWith("|")) text = text.slice(1);
  if (text.endsWith("|")) text = text.slice(0, -1);
  return text.split("|").map((cell) => cell.trim());
}

function tableAlign(cell: string): "left" | "center" | "right" {
  const trimmed = cell.trim();
  if (trimmed.startsWith(":") && trimmed.endsWith(":")) return "center";
  if (trimmed.endsWith(":")) return "right";
  return "left";
}

function parseWikiRaw(raw: string): { target: string; heading: string; alias: string } {
  const pipe = raw.indexOf("|");
  const targetPart = pipe >= 0 ? raw.slice(0, pipe) : raw;
  const alias = pipe >= 0 ? raw.slice(pipe + 1).trim() : "";
  const hash = targetPart.indexOf("#");
  const target = (hash >= 0 ? targetPart.slice(0, hash) : targetPart).trim();
  const heading = hash >= 0 ? targetPart.slice(hash + 1).trim() : "";
  return { target, heading, alias };
}

function renderWikiLink(raw: string, key: string, ctx: RenderContext): React.ReactNode {
  const { target, heading, alias } = parseWikiRaw(raw);
  if (!target) return <span key={key}>[[{raw}]]</span>;
  const resolved = ctx.isWikiLinkResolved ? ctx.isWikiLinkResolved(target) : true;
  const label = alias || (heading ? `${target} › ${heading}` : target);
  const cls = `rounded-[3px] text-left transition-colors duration-150 ${
    resolved
      ? "text-accent underline decoration-accent/35 underline-offset-2 hover:decoration-accent"
      : "border-b border-dashed border-ink-muted text-ink-muted hover:text-ink"
  }`;
  if (!ctx.onWikiLink) {
    return (
      <span key={key} className={cls} title={`[[${raw}]]`}>
        {label}
      </span>
    );
  }
  return (
    <button
      key={key}
      type="button"
      title={`[[${raw}]]${resolved ? "" : " · 尚未创建，点击新建"}`}
      onClick={(event) => {
        event.preventDefault();
        event.stopPropagation();
        ctx.onWikiLink?.(target, heading || undefined);
      }}
      className={`${cls} cursor-pointer`}
    >
      {label}
    </button>
  );
}

function renderInline(text: string, keyPrefix: string, ctx: RenderContext): React.ReactNode[] {
  const out: React.ReactNode[] = [];
  let buffer = "";
  let index = 0;
  const flush = () => {
    if (buffer) {
      out.push(buffer);
      buffer = "";
    }
  };

  while (index < text.length) {
    const ch = text[index];

    if (
      ch === "\\" &&
      index + 1 < text.length &&
      /[\\`*_{}[\]()#+\-.!|>~]/.test(text[index + 1])
    ) {
      buffer += text[index + 1];
      index += 2;
      continue;
    }

    if (text.startsWith("[[", index)) {
      const close = text.indexOf("]]", index + 2);
      if (close !== -1) {
        flush();
        out.push(renderWikiLink(text.slice(index + 2, close), `${keyPrefix}-w${index}`, ctx));
        index = close + 2;
        continue;
      }
    }

    if (ch === "`") {
      let run = 1;
      while (text[index + run] === "`") run += 1;
      const fence = "`".repeat(run);
      const close = text.indexOf(fence, index + run);
      if (close !== -1) {
        flush();
        out.push(
          <code
            key={`${keyPrefix}-code${index}`}
            className="rounded-[5px] border border-line bg-paper px-1 py-0.5 font-mono text-[0.9em] text-ink"
          >
            {text.slice(index + run, close)}
          </code>,
        );
        index = close + run;
        continue;
      }
    }

    if (ch === "!" && text[index + 1] === "[") {
      const close = text.indexOf("](", index + 2);
      if (close !== -1) {
        const end = text.indexOf(")", close + 2);
        if (end !== -1) {
          const alt = text.slice(index + 2, close).trim();
          const url = safeUrl(text.slice(close + 2, end));
          if (url && /^https?:\/\//i.test(url)) {
            flush();
            out.push(
              // eslint-disable-next-line @next/next/no-img-element
              <img
                key={`${keyPrefix}-img${index}`}
                src={url}
                alt={alt}
                loading="lazy"
                className="my-2 max-h-80 max-w-full rounded-control border border-line object-contain"
              />,
            );
            index = end + 1;
            continue;
          }
          if (url) {
            flush();
            out.push(
              <a
                key={`${keyPrefix}-imglink${index}`}
                href={url}
                target={ctx.linkOpenMode === "same" ? undefined : "_blank"}
                rel={ctx.linkOpenMode === "same" ? undefined : "noopener noreferrer"}
                className="text-accent underline decoration-accent/35 underline-offset-2"
              >
                {alt || "图片"}
              </a>,
            );
            index = end + 1;
            continue;
          }
        }
      }
    }

    if (ch === "[" && text[index + 1] !== "[") {
      const close = text.indexOf("](", index + 1);
      if (close !== -1) {
        const end = text.indexOf(")", close + 2);
        if (end !== -1) {
          const label = text.slice(index + 1, close);
          const url = safeUrl(text.slice(close + 2, end));
          if (url) {
            flush();
            out.push(
              <a
                key={`${keyPrefix}-link${index}`}
                href={url}
                target={
                  url.startsWith("#") || ctx.linkOpenMode === "same"
                    ? undefined
                    : "_blank"
                }
                rel={
                  url.startsWith("#") || ctx.linkOpenMode === "same"
                    ? undefined
                    : "noopener noreferrer"
                }
                className="text-accent underline decoration-accent/35 underline-offset-2 transition-colors hover:decoration-accent"
              >
                {renderInline(label, `${keyPrefix}-lt${index}`, ctx)}
              </a>,
            );
            index = end + 1;
            continue;
          }
        }
      }
    }

    if (text.startsWith("**", index) || text.startsWith("__", index)) {
      const delim = text.slice(index, index + 2);
      const close = text.indexOf(delim, index + 2);
      if (close > index + 2) {
        flush();
        out.push(
          <strong key={`${keyPrefix}-strong${index}`} className="font-semibold text-ink">
            {renderInline(text.slice(index + 2, close), `${keyPrefix}-s${index}`, ctx)}
          </strong>,
        );
        index = close + 2;
        continue;
      }
    }

    if (text.startsWith("~~", index)) {
      const close = text.indexOf("~~", index + 2);
      if (close > index + 2) {
        flush();
        out.push(
          <del key={`${keyPrefix}-del${index}`} className="text-ink-muted line-through">
            {renderInline(text.slice(index + 2, close), `${keyPrefix}-d${index}`, ctx)}
          </del>,
        );
        index = close + 2;
        continue;
      }
    }

    if (ch === "*" || ch === "_") {
      const prev = index > 0 ? text[index - 1] : "";
      const next = text[index + 1] ?? "";
      const boundaryOk =
        ch === "*" ? next !== "*" && next !== " " : !/[\p{L}\p{N}_]/u.test(prev) && !/\s/.test(next);
      if (boundaryOk && next) {
        const close = text.indexOf(ch, index + 1);
        if (close > index + 1) {
          flush();
          out.push(
            <em key={`${keyPrefix}-em${index}`} className="italic">
              {renderInline(text.slice(index + 1, close), `${keyPrefix}-e${index}`, ctx)}
            </em>,
          );
          index = close + 1;
          continue;
        }
      }
    }

    if (ch === "\n") {
      flush();
      out.push(<br key={`${keyPrefix}-br${index}`} />);
      index += 1;
      continue;
    }

    buffer += ch;
    index += 1;
  }

  flush();
  return out;
}

function headingClass(level: number): string {
  if (level <= 3) return "mt-6 mb-2 font-serif text-xl leading-snug text-ink first:mt-0";
  if (level === 4) return "mt-5 mb-1.5 font-serif text-lg leading-snug text-ink";
  return "mt-4 mb-1 text-sm font-semibold leading-snug text-ink";
}

function renderBlocks(lines: string[], state: RenderState, ctx: RenderContext): React.ReactNode[] {
  const nodes: React.ReactNode[] = [];
  let index = 0;

  while (index < lines.length) {
    const line = lines[index];

    if (!line.trim()) {
      index += 1;
      continue;
    }

    const fenceMatch = FENCE_RE.exec(line);
    if (fenceMatch) {
      const marker = fenceMatch[1];
      const fenceChar = marker[0];
      const fenceLen = marker.length;
      const language = fenceMatch[2].trim().split(/\s+/)[0] ?? "";
      const codeLines: string[] = [];
      index += 1;
      while (index < lines.length) {
        const current = lines[index];
        const trimmed = current.trim();
        const isClosingFence =
          trimmed.length >= fenceLen &&
          Array.from(trimmed).every((character) => character === fenceChar);
        if (isClosingFence) {
          index += 1;
          break;
        }
        codeLines.push(current);
        index += 1;
      }
      nodes.push(
        <div key={`block-${state.key++}`} className="my-3">
          {language ? (
            <div className="mb-1 font-mono text-xs uppercase tracking-wide text-ink-muted">
              {language}
            </div>
          ) : null}
          <pre className="overflow-x-auto rounded-control border border-line bg-paper p-3 text-xs leading-6 text-ink">
            <code className="font-mono">{codeLines.join("\n")}</code>
          </pre>
        </div>,
      );
      continue;
    }

    const headingMatch = HEADING_RE.exec(line);
    if (headingMatch) {
      const markdownLevel = headingMatch[1].length;
      const tagLevel = Math.min(6, Math.max(2, ctx.headingBase + markdownLevel));
      const id = ctx.inBlockquote
        ? `${ctx.idPrefix}-quoted-${state.key}`
        : `${ctx.idPrefix}-${state.heading}`;
      if (!ctx.inBlockquote) state.heading += 1;
      const Tag = `h${tagLevel}` as "h2" | "h3" | "h4" | "h5" | "h6";
      nodes.push(
        <Tag
          key={`block-${state.key++}`}
          id={id}
          className={`scroll-mt-24 ${headingClass(tagLevel)}`}
        >
          {renderInline(headingMatch[2].trim(), `h${state.key}`, ctx)}
        </Tag>,
      );
      index += 1;
      continue;
    }

    if (HR_RE.test(line)) {
      nodes.push(
        <hr key={`block-${state.key++}`} className="my-5 border-0 border-t border-line" />,
      );
      index += 1;
      continue;
    }

    if (QUOTE_RE.test(line)) {
      const inner: string[] = [];
      while (index < lines.length && QUOTE_RE.test(lines[index])) {
        const match = QUOTE_RE.exec(lines[index]);
        inner.push(match ? match[1] : "");
        index += 1;
      }
      nodes.push(
        <blockquote
          key={`block-${state.key++}`}
          className="my-3 border-l-2 border-gold/70 bg-paper/60 py-1.5 pl-3.5 pr-2 text-ink-muted [&_p]:my-1.5 [&_p]:text-ink-muted"
        >
          {renderBlocks(inner, state, { ...ctx, inBlockquote: true })}
        </blockquote>,
      );
      continue;
    }

    if (isTableStart(lines, index)) {
      const headerCells = splitTableRow(lines[index]);
      const alignments = splitTableRow(lines[index + 1]).map(tableAlign);
      index += 2;
      const bodyRows: string[][] = [];
      while (index < lines.length && lines[index].trim() && lines[index].includes("|")) {
        if (FENCE_RE.test(lines[index]) || HEADING_RE.test(lines[index])) break;
        bodyRows.push(splitTableRow(lines[index]));
        index += 1;
      }
      nodes.push(
        <div key={`block-${state.key++}`} className="my-3 overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-line">
                {headerCells.map((cell, cellIndex) => (
                  <th
                    key={`th-${cellIndex}`}
                    className={`px-2.5 py-2 font-medium text-ink-muted ${
                      alignments[cellIndex] === "right"
                        ? "text-right"
                        : alignments[cellIndex] === "center"
                          ? "text-center"
                          : "text-left"
                    }`}
                  >
                    {renderInline(cell, `th-${cellIndex}`, ctx)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {bodyRows.map((row, rowIndex) => (
                <tr key={`tr-${rowIndex}`} className="border-b border-line/70 last:border-b-0">
                  {headerCells.map((_, cellIndex) => (
                    <td
                      key={`td-${rowIndex}-${cellIndex}`}
                      className={`px-2.5 py-2 align-top leading-6 text-ink ${
                        alignments[cellIndex] === "right"
                          ? "text-right"
                          : alignments[cellIndex] === "center"
                            ? "text-center"
                            : "text-left"
                      }`}
                    >
                      {renderInline(row[cellIndex] ?? "", `td-${rowIndex}-${cellIndex}`, ctx)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    if (LIST_RE.test(line)) {
      const items: { ordered: boolean; depth: number; text: string }[] = [];
      while (index < lines.length) {
        const match = LIST_RE.exec(lines[index]);
        if (!match) break;
        const indent = match[1].replace(/\t/g, "  ").length;
        items.push({
          ordered: /\d/.test(match[2]),
          depth: Math.min(4, Math.floor(indent / 2)),
          text: match[3],
        });
        index += 1;
      }
      const firstOrdered = items[0]?.ordered ?? false;
      nodes.push(
        <div key={`block-${state.key++}`} className="my-2.5">
          {React.createElement(
            firstOrdered ? "ol" : "ul",
            {
              className: `space-y-1.5 ${firstOrdered ? "list-decimal" : "list-disc"} pl-5 text-ink marker:text-ink-muted`,
            },
            items.map((item, itemIndex) => {
              const task = /^\[([ xX])\]\s+(.*)$/.exec(item.text);
              return (
                <li
                  key={`li-${itemIndex}`}
                  className="pl-0.5 leading-7"
                  style={item.depth > 0 ? { marginLeft: item.depth * 16 } : undefined}
                >
                  {task ? (
                    <span className="mr-1.5 inline-flex translate-y-[1px] items-center">
                      <input
                        type="checkbox"
                        checked={task[1].toLowerCase() === "x"}
                        readOnly
                        disabled
                        aria-label={task[1].toLowerCase() === "x" ? "已完成" : "未完成"}
                        className="h-3.5 w-3.5 accent-[var(--accent)]"
                      />
                    </span>
                  ) : null}
                  {renderInline(task ? task[2] : item.text, `li-${itemIndex}`, ctx)}
                </li>
              );
            }),
          )}
        </div>,
      );
      continue;
    }

    // 段落：收集到空行或下一个块级语法前；保留软换行，便于中文笔记逐行阅读。
    const paragraph: string[] = [line];
    index += 1;
    while (index < lines.length && !isBlockStart(lines, index)) {
      paragraph.push(lines[index]);
      index += 1;
    }
    nodes.push(
      <p
        key={`block-${state.key++}`}
        className="my-2.5 break-words text-sm leading-7 text-ink first:mt-0 last:mb-0"
      >
        {renderInline(paragraph.join("\n"), `p${state.key}`, ctx)}
      </p>,
    );
  }

  return nodes;
}

export default function KnowledgeMarkdown({
  content,
  onWikiLink,
  isWikiLinkResolved,
  headingBase = 2,
  idPrefix = "heading",
  className = "",
  linkOpenMode,
}: KnowledgeMarkdownProps) {
  const normalized = (content || "").replace(/\r\n?/g, "\n");
  const resolvedLinkOpenMode =
    linkOpenMode ?? readCachedUiPreferences()?.link_open_mode ?? "new_tab";
  if (!normalized.trim()) {
    return (
      <p className={`text-sm leading-7 text-ink-muted ${className}`}>
        这篇笔记还是空的。点击「编辑」开始书写，或用 <code className="font-mono">[[标题]]</code>{" "}
        链接到其他笔记。
      </p>
    );
  }
  const state: RenderState = { heading: 0, key: 0 };
  const ctx: RenderContext = {
    onWikiLink,
    isWikiLinkResolved,
    headingBase,
    idPrefix,
    linkOpenMode: resolvedLinkOpenMode,
  };
  return (
    <div className={`knowledge-prose min-w-0 break-words ${className}`}>
      {renderBlocks(normalized.split("\n"), state, ctx)}
    </div>
  );
}
