"use client";

import { useMemo } from "react";

/**
 * 法规正文排版（CR-445）：
 * - 编 / 章 / 节：黑体、居中，独立成行；
 * - 条文：条号（第一条、第二条…）黑体，正文仿宋_GB2312，首行缩进 2 字符；
 * - 相邻条文之间不空行；编 / 章 / 节与条文之间、非条文段落之间空一行；
 * - 域外法规（Article / § / 제N조）按条文处理：标题黑体，正文仿宋。
 */

// CR-449：数字、字母统一 Times New Roman；中文仍按黑体 / 仿宋排版。
const HEITI = '"Times New Roman", Times, "黑体", "SimHei", "Microsoft YaHei", sans-serif';
const FANGSONG =
  '"Times New Roman", Times, "仿宋_GB2312", "FangSong_GB2312", "仿宋", "FangSong", "STFangsong", serif';

const CN_NUM = "零〇一二三四五六七八九十百千万两0-9";
const DIVISION_RE = new RegExp(`^第[${CN_NUM}]+(分编|编|章|节)`);
const ARTICLE_RE = new RegExp(
  `^(第[${CN_NUM}]+条(?:之[${CN_NUM}]+)?)[\\s　]*([\\s\\S]*)$`,
);
const FOREIGN_HEADING_RE = /^(?:Article\s+\d+|§+\s*[\dA-Za-z]|제\s*\d+\s*조)/i;
const ENUM_MARKER_RE = /（(?:[一二三四五六七八九十百千零〇两]+|[0-9]+)）/g;

/**
 * 法条正文分段（CR-446）：
 * 含两个及以上「（一）（二）…」枚举项时，冒号后换行、每个枚举项独立成段；
 * 枚举后的后续句子也按句号独立成段。普通条文保持一段。
 * 例：第三十八条「…应当具备下列条件之一：（一）…；（二）…；…。后续句。后续句。」
 */
function splitArticleParagraphs(text: string): string[] {
  const markers = [...text.matchAll(ENUM_MARKER_RE)];
  if (markers.length < 2) return [text];
  const sentences = text
    .split(/(?<=。)/)
    .map((sentence) => sentence.trim())
    .filter(Boolean);
  const paragraphs: string[] = [];
  for (const sentence of sentences) {
    const parts = sentence
      .split(/(?=（(?:[一二三四五六七八九十百千零〇两]+|[0-9]+)）)/)
      .map((part) => part.trim())
      .filter(Boolean);
    paragraphs.push(...parts);
  }
  return paragraphs.length ? paragraphs : [text];
}

type Unit =
  | { kind: "division"; title: string; level: "bian" | "zhang" | "jie" }
  | { kind: "article"; number: string; paragraphs: string[] }
  | { kind: "foreign-article"; heading: string; paragraphs: string[] }
  | { kind: "heading"; title: string }
  | { kind: "plain"; paragraphs: string[] };

function parseUnits(content: string): Unit[] {
  const lines = (content || "").replace(/\r\n?/g, "\n").split("\n");
  const blocks: { heading: boolean; text: string }[] = [];
  let buffer: string[] = [];
  const flush = () => {
    const text = buffer.join("\n").trim();
    if (text) blocks.push({ heading: false, text });
    buffer = [];
  };
  for (const rawLine of lines) {
    const line = rawLine.trimEnd();
    const headingMatch = /^#{1,6}\s+(.*\S)\s*$/.exec(line.trim());
    if (headingMatch) {
      flush();
      blocks.push({ heading: true, text: headingMatch[1].trim() });
    } else if (!line.trim()) {
      flush();
    } else {
      buffer.push(line.trim());
    }
  }
  flush();

  const units: Unit[] = [];

  const appendLine = (line: string) => {
    const last = units[units.length - 1];
    if (last && (last.kind === "article" || last.kind === "foreign-article")) {
      last.paragraphs.push(line);
    } else if (last && last.kind === "plain") {
      last.paragraphs.push(line);
    } else {
      units.push({ kind: "plain", paragraphs: [line] });
    }
  };

  const pushArticle = (number: string, rest: string) => {
    const text = rest.trim();
    units.push({
      kind: "article",
      number,
      paragraphs: text ? splitArticleParagraphs(text) : [],
    });
  };

  for (const block of blocks) {
    if (block.heading) {
      const title = block.text;
      const division = DIVISION_RE.exec(title);
      if (division) {
        const suffix = division[1];
        units.push({
          kind: "division",
          title,
          level: suffix === "节" ? "jie" : title.includes("分编") || suffix === "编" ? "bian" : "zhang",
        });
        continue;
      }
      const article = ARTICLE_RE.exec(title);
      if (article) {
        pushArticle(article[1], article[2]);
        continue;
      }
      if (FOREIGN_HEADING_RE.test(title)) {
        units.push({ kind: "foreign-article", heading: title, paragraphs: [] });
        continue;
      }
      units.push({ kind: "heading", title });
      continue;
    }

    // 域外法规（EU / US / KR）的 article.text 常以单换行分段：
    // 合并为一段连续正文，避免出现「(a)」独占一行且整段被拆散的情况。
    const previous = units[units.length - 1];
    if (previous && previous.kind === "foreign-article") {
      const joined = block.text
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean)
        .join(" ");
      if (joined) previous.paragraphs.push(joined);
      continue;
    }

    for (const line of block.text.split("\n")) {
      const text = line.trim();
      if (!text) continue;
      const article = ARTICLE_RE.exec(text);
      if (article) {
        pushArticle(article[1], article[2]);
        continue;
      }
      appendLine(text);
    }
  }
  return units;
}

function ArticleBody({
  number,
  paragraphs,
  domId,
  unitIndex,
}: {
  number: string;
  paragraphs: string[];
  domId?: string;
  unitIndex?: number;
}) {
  const first = paragraphs[0] || "";
  const separator = !first || /^[：:、，。；;]/.test(first) ? "" : "　";
  return (
    <>
      <p
        id={domId}
        data-law-unit-index={unitIndex}
        className="law-article m-0 text-[16px] leading-[2] text-ink"
        data-law-article="true"
        data-law-article-paragraph="true"
        style={{ fontFamily: FANGSONG, textIndent: "2em", textAlign: "justify" }}
      >
        <span
          data-law-article-number="true"
          style={{ fontFamily: HEITI, fontWeight: 400 }}
        >
          {number}
        </span>
        {first ? (
          <span>
            {separator}
            {first}
          </span>
        ) : null}
      </p>
      {paragraphs.slice(1).map((paragraph, index) => (
        <p
          key={`${number}-p-${index}`}
          className="law-article m-0 text-[16px] leading-[2] text-ink"
          data-law-article-paragraph="true"
          style={{ fontFamily: FANGSONG, textIndent: "2em", textAlign: "justify" }}
        >
          {paragraph}
        </p>
      ))}
    </>
  );
}

export type LawOutlineItem = {
  index: number;
  level: "bian" | "zhang" | "jie" | "heading" | "article";
  text: string;
};

/**
 * 从正文自动识别目录：优先 编/章/节 / 其他小标题 / 域外 Article 标题；
 * 如正文没有任何标题（部分简短决定、办法），退化为列出条号。
 */
export function extractLawOutline(content: string): LawOutlineItem[] {
  const units = parseUnits(content);
  const structured = units.some(
    (unit) => unit.kind === "division" || unit.kind === "heading" || unit.kind === "foreign-article",
  );
  const items: LawOutlineItem[] = [];
  units.forEach((unit, index) => {
    if (unit.kind === "division") {
      items.push({ index, level: unit.level, text: unit.title });
      return;
    }
    if (unit.kind === "heading") {
      items.push({ index, level: "heading", text: unit.title });
      return;
    }
    if (unit.kind === "foreign-article") {
      items.push({ index, level: "article", text: unit.heading });
      return;
    }
    if (!structured && unit.kind === "article") {
      items.push({ index, level: "article", text: unit.number });
    }
  });
  return items;
}

export default function LawBody({
  content,
  idPrefix = "law-unit",
}: {
  content: string;
  idPrefix?: string;
}) {
  const units = useMemo(() => parseUnits(content), [content]);
  if (!units.length) return null;

  return (
    <div className="law-body" data-law-body="true">
      {units.map((unit, index) => {
        const domId = `${idPrefix}-${index}`;
        if (unit.kind === "division") {
          const sizeClass =
            unit.level === "bian"
              ? "mt-8 mb-3 text-[18px] first:mt-0"
              : unit.level === "zhang"
                ? "mt-7 mb-3 text-[17px] first:mt-0"
                : "mt-5 mb-3 text-[16px] first:mt-0";
          return (
            <h3
              key={`division-${index}`}
              id={domId}
              data-law-unit-index={index}
              data-law-division={unit.level}
              className={`law-division scroll-mt-4 text-center text-ink ${sizeClass} leading-8`}
              style={{ fontFamily: HEITI, fontWeight: 400 }}
            >
              {unit.title}
            </h3>
          );
        }
        if (unit.kind === "article") {
          return (
            <ArticleBody
              key={`article-${index}`}
              number={unit.number}
              paragraphs={unit.paragraphs}
              domId={domId}
              unitIndex={index}
            />
          );
        }
        if (unit.kind === "foreign-article") {
          return (
            <div
              key={`foreign-${index}`}
              id={domId}
              data-law-unit-index={index}
              className="law-foreign-article m-0 scroll-mt-4"
              data-law-foreign-article="true"
            >
              <p
                className="law-article m-0 text-[16px] leading-[2] text-ink"
                style={{ fontFamily: HEITI, textIndent: "2em", fontWeight: 400, textAlign: "justify" }}
              >
                {unit.heading}
              </p>
              {unit.paragraphs.map((paragraph, pIndex) => (
                <p
                  key={`foreign-${index}-p-${pIndex}`}
                  className="law-article m-0 text-[16px] leading-[2] text-ink"
                  data-law-article-paragraph="true"
                  style={{ fontFamily: FANGSONG, textIndent: "2em", textAlign: "justify" }}
                >
                  {paragraph}
                </p>
              ))}
            </div>
          );
        }
        if (unit.kind === "heading") {
          return (
            <h3
              key={`heading-${index}`}
              id={domId}
              data-law-unit-index={index}
              className="law-heading scroll-mt-4 mt-7 mb-3 text-[16px] leading-8 text-ink first:mt-0"
              style={{ fontFamily: HEITI, fontWeight: 400 }}
            >
              {unit.title}
            </h3>
          );
        }
        return (
          <div key={`plain-${index}`} id={domId} data-law-unit-index={index} className="law-plain scroll-mt-4">
            {unit.paragraphs.map((paragraph, pIndex) => {
              const text = paragraph.trim();
              const isPromulgation =
                text.startsWith("（") &&
                text.endsWith("）") &&
                /通过|公布|修正|修订|批准|施行|废止/.test(text);
              return (
                <p
                  key={`plain-${index}-p-${pIndex}`}
                  data-law-promulgation={isPromulgation ? "true" : undefined}
                  className={
                    isPromulgation
                      ? "law-promulgation mb-5 break-words text-[16px] leading-[2] text-ink"
                      : "law-plain-paragraph my-3 text-[16px] leading-[2] text-ink first:mt-0 last:mb-0"
                  }
                  style={{ fontFamily: FANGSONG, textIndent: "2em", textAlign: "justify" }}
                >
                  {paragraph}
                </p>
              );
            })}
          </div>
        );
      })}
    </div>
  );
}
