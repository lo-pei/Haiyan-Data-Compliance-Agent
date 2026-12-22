"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import {
  downloadReport,
  exportAssetFields,
  exportAssetMap,
  exportRemediationTasks,
  getUser,
  listAssistantSessions,
  listDocuments,
  listReviews,
} from "@/lib/api";
import {
  docKindByFilename,
  loadDocColors,
  type DocColors,
  type DocKind,
} from "@/lib/docLibrary";
import type { DocumentItem, ReviewSummary } from "@/lib/types";

// 文档库页面（CR-364）：树状展示历史对话与项目产出文档；文件类型按配色区分（可在个性化中修改）

type FileKind = DocKind | "chat";

type TreeNode = {
  id: string;
  name: string;
  node: "folder" | "file";
  kind?: FileKind;
  onOpen?: () => void;
  children?: TreeNode[];
};

const CHAT_COLOR = "#8f8f8f";
const OTHER_COLOR = "#9aa1a9";

function DocTypeIcon({ kind, color }: { kind: FileKind; color: string }) {
  const props = {
    viewBox: "0 0 16 16",
    fill: "none",
    stroke: "#ffffff",
    strokeWidth: 1.6,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    className: "h-2.5 w-2.5",
    "aria-hidden": true,
  };
  let mark: React.ReactNode;
  switch (kind) {
    case "word":
      mark = (
        <svg {...props}>
          <path d="M4 3.2h5l3 3v6.6H4z" />
          <path d="M9 3.2v3h3M6 8.6h4M6 10.8h3" />
        </svg>
      );
      break;
    case "pdf":
      mark = (
        <svg {...props}>
          <path d="M4 3.2h5l3 3v6.6H4z" />
          <path d="M6.2 11.4c1-.6.6-3.3 1.6-3.6s.8 3.2 1.8 3.2" />
        </svg>
      );
      break;
    case "sheet":
      mark = (
        <svg {...props}>
          <rect x="3" y="3.4" width="10" height="9.2" rx="1.4" />
          <path d="M3 6.6h10M3 9.4h10M6.4 3.4v9.2" />
        </svg>
      );
      break;
    case "md":
      mark = (
        <svg {...props}>
          <path d="M3 5v6M3 5l2.4 3L7.8 5v6M10.6 5v5.4M8.8 8.6l1.8 1.8 1.8-1.8" />
        </svg>
      );
      break;
    case "chat":
      mark = (
        <svg {...props}>
          <path d="M3 4.6h10v6H7.6L4.6 12.8v-2.2H3z" />
        </svg>
      );
      break;
    default:
      mark = (
        <svg {...props}>
          <path d="M4 3.2h5l3 3v6.6H4z" />
        </svg>
      );
  }
  return (
    <span
      className="flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-[3px]"
      style={{ backgroundColor: color }}
      aria-hidden="true"
    >
      {mark}
    </span>
  );
}

export default function DocLibrary() {
  const [colors, setColors] = useState<DocColors>(() => loadDocColors());
  const [sessions, setSessions] = useState<{ id: string; title: string }[]>([]);
  const [reviews, setReviews] = useState<ReviewSummary[]>([]);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [query, setQuery] = useState("");
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});

  useEffect(() => {
    setColors(loadDocColors());
    // 未登录或会话缺失时不做请求（避免触发 401 跳登录）
    if (!getUser()) return;
    let cancelled = false;
    // 历史对话改由服务端会话提供（CR-369）：跨设备 / 清浏览器后仍可恢复
    void Promise.allSettled([
      listAssistantSessions(20, 0),
      listReviews(8, 0),
      listDocuments(8, 0),
    ]).then(
      ([sessionsRes, reviewsRes, docsRes]) => {
        if (cancelled) return;
        if (sessionsRes.status === "fulfilled") {
          setSessions(
            sessionsRes.value.items.map((item) => ({
              id: item.id,
              title: item.title || "未命名对话",
            })),
          );
        }
        if (reviewsRes.status === "fulfilled") {
          setReviews(reviewsRes.value.items.filter((item) => item.status === "completed"));
        }
        if (docsRes.status === "fulfilled") {
          setDocuments(docsRes.value);
        }
      },
    );
    return () => {
      cancelled = true;
    };
  }, []);

  // 个性化改色后即时刷新配色
  useEffect(() => {
    const reload = () => setColors(loadDocColors());
    window.addEventListener("idca:doc-colors-updated", reload);
    return () => window.removeEventListener("idca:doc-colors-updated", reload);
  }, []);

  const colorOf = (kind?: FileKind): string => {
    if (kind === "word") return colors.word;
    if (kind === "pdf") return colors.pdf;
    if (kind === "sheet") return colors.sheet;
    if (kind === "md") return colors.md;
    if (kind === "chat") return CHAT_COLOR;
    return OTHER_COLOR;
  };

  const tree = useMemo<TreeNode[]>(() => {
    const safe = (promise: Promise<void>) => {
      void promise.catch(() => undefined);
    };
    const run = (action: () => void) => {
      try {
        action();
      } catch {
        // 忽略下载失败
      }
    };

    const chatFolder: TreeNode = {
      id: "chat",
      name: "历史对话",
      node: "folder",
      children: sessions.map((session) => ({
        id: `chat-${session.id}`,
        name: session.title,
        node: "file",
        kind: "chat",
        onOpen: () => {
          window.location.href = `/?session=${encodeURIComponent(session.id)}`;
        },
      })),
    };

    const reportFolder: TreeNode = {
      id: "reports",
      name: "审查报告",
      node: "folder",
      children: reviews.map((review) => {
        const base = review.document_filename || `审查 ${review.id.slice(0, 8)}`;
        return {
          id: `review-${review.id}`,
          name: base,
          node: "folder",
          children: [
            {
              id: `review-${review.id}-docx`,
              name: "审查报告.docx",
              node: "file",
              kind: "word",
              onOpen: () => run(() => safe(downloadReport(review.id, "docx"))),
            },
            {
              id: `review-${review.id}-pdf`,
              name: "审查报告.pdf",
              node: "file",
              kind: "pdf",
              onOpen: () => run(() => safe(downloadReport(review.id, "pdf"))),
            },
            {
              id: `review-${review.id}-md`,
              name: "审查报告.md",
              node: "file",
              kind: "md",
              onOpen: () => run(() => safe(downloadReport(review.id, "md"))),
            },
          ],
        };
      }),
    };

    const uploadFolder: TreeNode = {
      id: "uploads",
      name: "上传文档",
      node: "folder",
      children: documents.map((doc) => ({
        id: `doc-${doc.id}`,
        name: doc.filename,
        node: "file",
        kind: docKindByFilename(doc.filename),
        onOpen: () => {
          window.location.href = "/workbench";
        },
      })),
    };

    const exportFolder: TreeNode = {
      id: "exports",
      name: "数据导出",
      node: "folder",
      children: [
        {
          id: "exp-assets",
          name: "数据资产分级台账.xlsx",
          node: "file",
          kind: "sheet",
          onOpen: () => run(() => safe(exportAssetFields({ format: "xlsx" }))),
        },
        {
          id: "exp-map",
          name: "数据地图.xlsx",
          node: "file",
          kind: "sheet",
          onOpen: () => run(() => safe(exportAssetMap("xlsx"))),
        },
        {
          id: "exp-tasks",
          name: "整改任务.xlsx",
          node: "file",
          kind: "sheet",
          onOpen: () => run(() => safe(exportRemediationTasks({ format: "xlsx" }))),
        },
      ],
    };

    return [
      chatFolder,
      {
        id: "outputs",
        name: "文档产出",
        node: "folder",
        children: [reportFolder, uploadFolder, exportFolder],
      },
    ];
  }, [sessions, reviews, documents]);

  const filtered = useMemo<TreeNode[]>(() => {
    const keyword = query.trim().toLowerCase();
    if (!keyword) return tree;
    const prune = (nodes: TreeNode[]): TreeNode[] => {
      const result: TreeNode[] = [];
      for (const node of nodes) {
        if (node.node === "file") {
          if (node.name.toLowerCase().includes(keyword)) result.push(node);
        } else {
          const children = prune(node.children ?? []);
          if (children.length > 0 || node.name.toLowerCase().includes(keyword)) {
            result.push({ ...node, children });
          }
        }
      }
      return result;
    };
    return prune(tree);
  }, [tree, query]);

  const countFiles = (node: TreeNode): number =>
    (node.children ?? []).reduce(
      (sum, child) => sum + (child.node === "file" ? 1 : countFiles(child)),
      0,
    );

  const renderNodes = (nodes: TreeNode[], depth: number): React.ReactNode =>
    nodes.map((node) => {
      if (node.node === "folder") {
        const open = !collapsed[node.id];
        const children = node.children ?? [];
        return (
          <div key={node.id}>
            <button
              type="button"
              onClick={() =>
                setCollapsed((prev) => ({ ...prev, [node.id]: !prev[node.id] }))
              }
              aria-expanded={open}
              className="flex w-full items-center gap-1.5 rounded-control py-1.5 pr-2 text-left text-xs text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
              style={{ paddingLeft: 6 + depth * 16 }}
            >
              <svg
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
                strokeLinejoin="round"
                className={`h-3 w-3 shrink-0 text-ink-muted transition-transform duration-150 ${open ? "rotate-90" : ""}`}
                aria-hidden="true"
              >
                <path d="M6 3.5L10.5 8 6 12.5" />
              </svg>
              <svg
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.4"
                strokeLinecap="round"
                strokeLinejoin="round"
                className="h-3.5 w-3.5 shrink-0 text-ink-muted"
                aria-hidden="true"
              >
                <path d="M2.2 4.6a1 1 0 0 1 1-1h2.4l1.4 1.4h5.8a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1H3.2a1 1 0 0 1-1-1z" />
              </svg>
              <span className="flex-1 truncate">{node.name}</span>
              <span className="font-mono text-xs text-ink-muted">{countFiles(node)}</span>
            </button>
            {open ? (
              children.length > 0 ? (
                <div>{renderNodes(children, depth + 1)}</div>
              ) : (
                <div
                  className="py-1 text-xs text-ink-muted"
                  style={{ paddingLeft: 24 + depth * 16 }}
                >
                  暂无内容
                </div>
              )
            ) : null}
          </div>
        );
      }
      return (
        <button
          key={node.id}
          type="button"
          onClick={node.onOpen}
          className="flex w-full items-center gap-1.5 rounded-control py-1.5 pr-2 text-left text-xs text-ink transition-colors duration-150 hover:bg-[#f1f0ed]"
          style={{ paddingLeft: 6 + depth * 16 + 18 }}
        >
          <DocTypeIcon kind={node.kind ?? "other"} color={colorOf(node.kind)} />
          <span className="flex-1 truncate">{node.name}</span>
        </button>
      );
    });

  return (
    <div className="mx-auto w-full max-w-[860px]">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-serif text-2xl text-ink">文档库</h1>
          <p className="mt-1 text-xs text-ink-muted">
            历史对话与项目产出文档；点击文件可打开或下载，文件类型按颜色区分（可在「个性化」中修改配色）。
          </p>
        </div>
        <Link
          href="/knowledge"
          className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-control border border-line bg-surface px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
        >
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
            <rect x="3" y="2.8" width="10" height="10.4" rx="1.7" />
            <path d="M6 2.8v10.4M8.3 6h2.7M8.3 8.4h2.7" />
          </svg>
          知识库
        </Link>
      </div>
      <div className="relative mt-4 max-w-sm">
        <svg
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeLinecap="round"
          strokeLinejoin="round"
          className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted"
          aria-hidden="true"
        >
          <circle cx="7" cy="7" r="4" />
          <path d="M10 10l3.2 3.2" />
        </svg>
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          aria-label="筛选文档库"
          placeholder="筛选文件…"
          className="h-9 w-full rounded-control border border-line bg-paper pl-8 pr-3 text-xs text-ink outline-none focus:border-ink"
        />
      </div>
      <div className="mt-3 rounded-card border border-line bg-surface p-2 shadow-card">
        {filtered.length > 0 ? (
          renderNodes(filtered, 0)
        ) : (
          <p className="px-2 py-3 text-xs text-ink-muted">没有匹配的文档。</p>
        )}
      </div>
    </div>
  );
}
