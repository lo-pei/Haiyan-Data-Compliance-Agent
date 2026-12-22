"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

type MenuId = "file" | "edit" | "view" | "help";

type MenuEntry =
  | { divider: true }
  | {
      divider?: false;
      label: string;
      shortcut?: string;
      disabled?: boolean;
      preserveFocus?: boolean;
      action: () => void;
    };

type Props = {
  sidebarCollapsed: boolean;
  onToggleSidebar: () => void;
  onOpenAccount: () => void;
  onLogout: () => void;
};

const SHORTCUTS = [
  ["新建对话", "Ctrl+N"],
  ["显示 / 隐藏侧边栏", "Ctrl+Shift+S"],
  ["发送", "Enter"],
  ["换行", "Shift+Enter"],
  ["听写", "Ctrl+Shift+D"],
  ["关闭弹层 / 菜单", "Esc"],
];

/**
 * 桌面端顶部菜单栏（CR-372）：参考桌面客户端的窗口顶栏——
 * 最左侧栏开关、前进后退，以及 文件 / 编辑 / 视图 / 帮助 四个下拉菜单。
 * 移动端隐藏（由 AppShell 现有移动顶栏负责）。
 */
export default function TopBar({
  sidebarCollapsed,
  onToggleSidebar,
  onOpenAccount,
  onLogout,
}: Props) {
  const router = useRouter();
  const [open, setOpen] = useState<MenuId | null>(null);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [aboutOpen, setAboutOpen] = useState(false);
  const barRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (barRef.current && !barRef.current.contains(event.target as Node)) {
        setOpen(null);
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(null);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey && event.shiftKey && event.key.toLowerCase() === "s") {
        event.preventDefault();
        onToggleSidebar();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onToggleSidebar]);

  function close() {
    setOpen(null);
  }

  function go(path: string) {
    close();
    router.push(path);
  }

  function newChat() {
    close();
    window.location.assign("/");
  }

  function editCommand(command: string) {
    close();
    try {
      // execCommand 虽然标记为废弃，但对浏览器内文本框仍是同步的撤销/剪贴板入口。
      document.execCommand(command);
    } catch {
      // 浏览器拒绝时静默；不阻断菜单交互。
    }
  }

  function zoom(delta: number | null) {
    close();
    const current = Number(document.body.style.zoom || "1") || 1;
    const next =
      delta === null ? 1 : Math.min(1.5, Math.max(0.75, Math.round((current + delta) * 100) / 100));
    document.body.style.zoom = String(next);
  }

  function toggleFullscreen() {
    close();
    if (document.fullscreenElement) {
      void document.exitFullscreen?.();
    } else {
      void document.documentElement.requestFullscreen?.();
    }
  }

  const menus: Record<MenuId, { label: string; width: string; items: MenuEntry[] }> = {
    file: {
      label: "文件",
      width: "w-56",
      items: [
        { label: "新建对话", shortcut: "Ctrl+N", action: newChat },
        { label: "新建任务", action: () => go("/new") },
        { label: "文档库", action: () => go("/library") },
        { label: "插件", action: () => go("/plugins") },
        { divider: true },
        {
          label: "账号设置",
          shortcut: "Ctrl+,",
          action: () => {
            close();
            onOpenAccount();
          },
        },
        { divider: true },
        {
          label: "退出登录",
          action: () => {
            close();
            onLogout();
          },
        },
      ],
    },
    edit: {
      label: "编辑",
      width: "w-52",
      items: [
        { label: "撤销", shortcut: "Ctrl+Z", action: () => editCommand("undo"), preserveFocus: true },
        { label: "重做", shortcut: "Ctrl+Y", action: () => editCommand("redo"), preserveFocus: true },
        { divider: true },
        { label: "剪切", shortcut: "Ctrl+X", action: () => editCommand("cut"), preserveFocus: true },
        { label: "复制", shortcut: "Ctrl+C", action: () => editCommand("copy"), preserveFocus: true },
        { label: "粘贴", shortcut: "Ctrl+V", action: () => editCommand("paste"), preserveFocus: true },
        { label: "全选", shortcut: "Ctrl+A", action: () => editCommand("selectAll"), preserveFocus: true },
        { divider: true },
        {
          label: "设置",
          shortcut: "Ctrl+,",
          action: () => {
            close();
            onOpenAccount();
          },
        },
      ],
    },
    view: {
      label: "视图",
      width: "w-72",
      items: [
        {
          label: sidebarCollapsed ? "显示侧边栏" : "隐藏侧边栏",
          shortcut: "Ctrl+Shift+S",
          action: () => {
            close();
            onToggleSidebar();
          },
        },
        { divider: true },
        { label: "返回", shortcut: "Ctrl+[", action: () => { close(); router.back(); } },
        { label: "前进", shortcut: "Ctrl+]", action: () => { close(); router.forward(); } },
        { divider: true },
        { label: "放大", shortcut: "Ctrl+Shift+=", action: () => zoom(0.1) },
        { label: "缩小", shortcut: "Ctrl+-", action: () => zoom(-0.1) },
        { label: "实际大小", shortcut: "Ctrl+0", action: () => zoom(null) },
        { divider: true },
        { label: "切换全屏", shortcut: "F11", action: toggleFullscreen },
      ],
    },
    help: {
      label: "帮助",
      width: "w-52",
      items: [
        { label: "显示键盘快捷键", shortcut: "Ctrl+/", action: () => { close(); setShortcutsOpen(true); } },
        { divider: true },
        { label: "关于 IDCA", action: () => { close(); setAboutOpen(true); } },
      ],
    },
  };

  return (
    <>
      <header
        ref={barRef}
        className="relative z-40 hidden h-9 shrink-0 items-center border-b border-line bg-[#f5f5f4] px-2 text-xs text-ink-muted lg:flex"
      >
        <div className="flex items-center gap-0.5">
          <button
            type="button"
            onClick={onToggleSidebar}
            aria-label={sidebarCollapsed ? "展开侧边栏" : "收起侧边栏"}
            title={sidebarCollapsed ? "展开侧边栏" : "收起侧边栏"}
            className="flex h-7 w-7 items-center justify-center rounded-[7px] text-ink-muted transition-colors duration-150 hover:bg-[#e9e8e5] hover:text-ink"
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
              <rect x="2" y="2.5" width="12" height="11" rx="2" />
              <path d="M6 2.5v11" />
            </svg>
          </button>
          <button
            type="button"
            onClick={() => router.back()}
            aria-label="返回"
            className="flex h-7 w-7 items-center justify-center rounded-[7px] text-ink-muted transition-colors duration-150 hover:bg-[#e9e8e5] hover:text-ink"
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
              <path d="M9.5 4L6 8l3.5 4" />
            </svg>
          </button>
          <button
            type="button"
            onClick={() => router.forward()}
            aria-label="前进"
            className="flex h-7 w-7 items-center justify-center rounded-[7px] text-ink-muted transition-colors duration-150 hover:bg-[#e9e8e5] hover:text-ink"
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
              <path d="M6.5 4L10 8l-3.5 4" />
            </svg>
          </button>
        </div>
        <nav aria-label="应用菜单" className="ml-2 flex items-center gap-0.5">
          {(Object.keys(menus) as MenuId[]).map((id) => (
            <div key={id} className="relative">
              <button
                type="button"
                aria-haspopup="menu"
                aria-expanded={open === id}
                onClick={() => setOpen(open === id ? null : id)}
                className={`rounded-[6px] px-2.5 py-1 text-xs text-ink-muted transition-colors duration-150 hover:bg-[#e9e8e5] hover:text-ink ${
                  open === id ? "bg-[#e9e8e5] text-ink" : ""
                }`}
              >
                {menus[id].label}
              </button>
              {open === id ? (
                <div
                  role="menu"
                  aria-label={menus[id].label}
                  className={`absolute top-full z-50 mt-1 ${menus[id].width} rounded-card border border-line bg-surface p-1.5 shadow-card`}
                >
                  {menus[id].items.map((item, index) =>
                    item.divider ? (
                      <div key={`divider-${index}`} className="my-1 h-px bg-line" />
                    ) : (
                      <button
                        key={item.label}
                        type="button"
                        role="menuitem"
                        disabled={item.disabled}
                        onMouseDown={(event) => {
                          if (item.preserveFocus) event.preventDefault();
                        }}
                        onClick={item.action}
                        className="flex w-full items-center justify-between gap-3 rounded-[6px] px-2 py-1.5 text-left text-xs text-ink transition-colors duration-150 hover:bg-[#f1f0ed] disabled:opacity-40"
                      >
                        <span>{item.label}</span>
                        {item.shortcut ? (
                          <span className="font-mono text-xs text-ink-muted">{item.shortcut}</span>
                        ) : null}
                      </button>
                    ),
                  )}
                </div>
              ) : null}
            </div>
          ))}
        </nav>
        <span className="ml-auto truncate px-2 text-xs text-ink-muted">IDCA · 智能数据合规</span>
      </header>

      {shortcutsOpen ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="键盘快捷键"
          className="fixed inset-0 z-[60] flex items-center justify-center bg-black/30 px-4"
          onClick={() => setShortcutsOpen(false)}
        >
          <div
            className="w-full max-w-md rounded-card border border-line bg-surface p-5 shadow-card"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <h2 className="font-serif text-base text-ink">键盘快捷键</h2>
              <button
                type="button"
                onClick={() => setShortcutsOpen(false)}
                aria-label="关闭键盘快捷键"
                className="flex h-8 w-8 items-center justify-center rounded-full text-ink-muted hover:bg-[#eceae6] hover:text-ink"
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-4 w-4" aria-hidden="true">
                  <path d="M4 4l8 8M12 4l-8 8" />
                </svg>
              </button>
            </div>
            <dl className="mt-4 space-y-2">
              {SHORTCUTS.map(([label, shortcut]) => (
                <div key={label} className="flex items-center justify-between gap-4 text-sm text-ink-muted">
                  <dt>{label}</dt>
                  <dd className="rounded-[6px] bg-[#f1f0ed] px-2 py-0.5 font-mono text-xs text-ink">{shortcut}</dd>
                </div>
              ))}
            </dl>
          </div>
        </div>
      ) : null}

      {aboutOpen ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="关于 IDCA"
          className="fixed inset-0 z-[60] flex items-center justify-center bg-black/30 px-4"
          onClick={() => setAboutOpen(false)}
        >
          <div
            className="w-full max-w-sm rounded-card border border-line bg-surface p-5 shadow-card"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <h2 className="font-serif text-base text-ink">关于 IDCA</h2>
              <button
                type="button"
                onClick={() => setAboutOpen(false)}
                aria-label="关闭关于 IDCA"
                className="flex h-8 w-8 items-center justify-center rounded-full text-ink-muted hover:bg-[#eceae6] hover:text-ink"
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-4 w-4" aria-hidden="true">
                  <path d="M4 4l8 8M12 4l-8 8" />
                </svg>
              </button>
            </div>
            <p className="mt-3 text-sm leading-relaxed text-ink-muted">
              IDCA · 智能数据合规 Agent。规则先判，证据可查。
            </p>
            <p className="mt-1 text-xs text-ink-muted">规则与模型输出不构成法律意见，结论需人工复核。</p>
          </div>
        </div>
      ) : null}
    </>
  );
}
