"use client";

import { useEffect, useState } from "react";

import {
  DEFAULT_DOC_COLORS,
  loadDocColors,
  saveDocColors,
  type DocColors,
} from "@/lib/docLibrary";

// 个性化（CR-364 / CR-397）：文档库文件类型配色，修改即时生效并保存在本机。
// 内联版 PersonalizeSettings 供账号设置「更多设置」分区使用；默认导出保留为独立弹窗外壳。

const ROWS: { key: keyof DocColors; label: string; desc: string }[] = [
  { key: "word", label: "Word 文档", desc: ".doc / .docx" },
  { key: "pdf", label: "PDF 文档", desc: ".pdf" },
  { key: "sheet", label: "表格", desc: ".xls / .xlsx / .csv" },
  { key: "md", label: "Markdown", desc: ".md" },
];

export function PersonalizeSettings({ showTitle = true }: { showTitle?: boolean }) {
  const [colors, setColors] = useState<DocColors>(() => {
    if (typeof window === "undefined") return { ...DEFAULT_DOC_COLORS };
    return loadDocColors();
  });
  const [notice, setNotice] = useState("");

  function update(key: keyof DocColors, value: string) {
    const next = { ...colors, [key]: value };
    setColors(next);
    saveDocColors(next);
    setNotice("已保存到本机");
  }

  function resetDefaults() {
    const next = { ...DEFAULT_DOC_COLORS };
    setColors(next);
    saveDocColors(next);
    setNotice("已恢复默认配色");
  }

  return (
    <section>
      {showTitle ? (
        <>
          <h2 className="font-serif text-lg text-ink">个性化</h2>
          <p className="mt-0.5 text-xs text-ink-muted">
            文档库文件类型配色；修改即时生效并保存在本机。
          </p>
        </>
      ) : null}
      <div className={showTitle ? "mt-4 space-y-1" : "space-y-1"}>
        {ROWS.map((row) => (
          <label
            key={row.key}
            className="flex items-center gap-3 rounded-control px-1.5 py-2"
          >
            <span
              className="flex h-5 w-5 shrink-0 items-center justify-center rounded-[5px]"
              style={{ backgroundColor: colors[row.key] }}
              aria-hidden="true"
            >
              <svg viewBox="0 0 16 16" fill="none" stroke="#ffffff" strokeWidth="1.6" className="h-2.5 w-2.5" aria-hidden="true">
                <path d="M4 3.4h5l3 3v6.2H4z" />
              </svg>
            </span>
            <span className="min-w-0 flex-1">
              <span className="block text-xs text-ink">{row.label}</span>
              <span className="block text-xs text-ink-muted">{row.desc}</span>
            </span>
            <span className="font-mono text-xs uppercase text-ink-muted">
              {colors[row.key]}
            </span>
            <input
              type="color"
              value={colors[row.key]}
              onChange={(event) => update(row.key, event.target.value)}
              aria-label={`${row.label}颜色`}
              className="h-7 w-9 cursor-pointer rounded-[6px] border border-line bg-transparent p-0.5"
            />
          </label>
        ))}
      </div>
      {notice ? <p className="mt-1 text-xs text-ok">{notice}</p> : null}
      <div className="mt-4">
        <button
          type="button"
          onClick={resetDefaults}
          className="h-9 rounded-control border border-line px-3 text-xs text-ink transition-colors duration-150 hover:border-ink"
        >
          恢复默认
        </button>
      </div>
    </section>
  );
}

export default function PersonalizeModal({ onClose }: { onClose: () => void }) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 px-4"
      onClick={onClose}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="个性化"
        className="w-full max-w-sm rounded-card border border-line bg-surface p-4 shadow-card"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="font-serif text-lg text-ink">个性化</h2>
            <p className="mt-0.5 text-xs text-ink-muted">
              文档库文件类型配色；修改即时生效并保存在本机。
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭个性化"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-ink-muted transition-colors duration-150 hover:bg-[#eceae6] hover:text-ink"
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-4 w-4" aria-hidden="true">
              <path d="M4 4l8 8M12 4l-8 8" />
            </svg>
          </button>
        </div>
        <div className="mt-4">
          <PersonalizeSettings showTitle={false} />
        </div>
        <div className="mt-4 flex justify-end">
          <button
            type="button"
            onClick={onClose}
            className="h-9 rounded-control bg-ink px-4 text-xs text-paper transition-colors duration-150 hover:bg-ink/90"
          >
            完成
          </button>
        </div>
      </div>
    </div>
  );
}
