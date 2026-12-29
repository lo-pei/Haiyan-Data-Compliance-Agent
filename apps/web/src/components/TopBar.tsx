"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { requestNewChat } from "@/lib/chatLifecycle";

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
  onCloseProgram: () => void;
  onHideToTray: () => void;
};

const SHORTCUTS = [
  ["新建对话", "Ctrl+N"],
  ["账号设置", "Ctrl+,"],
  ["显示 / 隐藏侧边栏", "Ctrl+Shift+S"],
  ["显示键盘快捷键", "Ctrl+/"],
  ["放大", "Ctrl+="],
  ["缩小", "Ctrl+-"],
  ["实际大小", "Ctrl+0"],
  ["切换全屏", "F11"],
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
  onCloseProgram,
  onHideToTray,
}: Props) {
  const router = useRouter();
  const [open, setOpen] = useState<MenuId | null>(null);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [aboutOpen, setAboutOpen] = useState(false);
  const barRef = useRef<HTMLElement | null>(null);
  const [isMaximized, setIsMaximized] = useState(false);

  // CR-401：Electron 无边框窗口才显示最小化/最大化按钮（preload 注入 idcaDesktop）。
  useEffect(() => {
    const bridge = window.idcaDesktop;
    if (!bridge) return;
    document.documentElement.dataset.idcaElectron = "true";
    let cancelled = false;
    void bridge
      .isMaximized()
      .then((value) => {
        if (!cancelled) setIsMaximized(Boolean(value));
      })
      .catch(() => undefined);
    const unsubscribe = bridge.onMaximizedChange?.((value) => {
      if (!cancelled) setIsMaximized(Boolean(value));
    });
    return () => {
      cancelled = true;
      unsubscribe?.();
    };
  }, []);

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
      if (event.altKey || event.metaKey) return;
      const key = event.key.toLowerCase();
      if (event.ctrlKey && event.shiftKey && key === "s") {
        event.preventDefault();
        onToggleSidebar();
        return;
      }
      if (event.ctrlKey && !event.shiftKey && key === "n") {
        event.preventDefault();
        newChat();
        return;
      }
      if (event.ctrlKey && !event.shiftKey && key === ",") {
        event.preventDefault();
        close();
        onOpenAccount();
        return;
      }
      if (event.ctrlKey && !event.shiftKey && key === "/") {
        event.preventDefault();
        close();
        setShortcutsOpen(true);
        return;
      }
      if (event.ctrlKey && (key === "=" || key === "+")) {
        event.preventDefault();
        zoom(0.1);
        return;
      }
      if (event.ctrlKey && key === "-") {
        event.preventDefault();
        zoom(-0.1);
        return;
      }
      if (event.ctrlKey && key === "0") {
        event.preventDefault();
        zoom(null);
        return;
      }
      if (event.key === "F11") {
        event.preventDefault();
        toggleFullscreen();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onOpenAccount, onToggleSidebar]);

  function close() {
    setOpen(null);
  }

  function go(path: string) {
    close();
    router.push(path);
  }

  function newChat() {
    close();
    requestNewChat();
    if (window.location.pathname !== "/" || window.location.search) {
      router.push("/");
    }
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
        { label: "工作台", action: () => go("/new") },
        { label: "文档夹", action: () => go("/library") },
        { label: "拓展坞", action: () => go("/plugins") },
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
        {
          label: "退出程序",
          action: () => {
            close();
            onCloseProgram();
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
          label: "账号设置",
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
        { label: "放大", shortcut: "Ctrl+=", action: () => zoom(0.1) },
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
        { label: "关于 海晏", action: () => { close(); setAboutOpen(true); } },
      ],
    },
  };

  return (
    <>
      <header
        ref={barRef}
        className="app-drag-region relative z-40 hidden h-8 shrink-0 items-center border-b border-line bg-surface px-2 text-xs text-ink-muted min-[880px]:flex"
      >
        <div className="flex items-center gap-0.5">
          <button
            type="button"
            onClick={onToggleSidebar}
            aria-label={sidebarCollapsed ? "展开侧边栏" : "收起侧边栏"}
            title={sidebarCollapsed ? "展开侧边栏" : "收起侧边栏"}
            className="flex h-6 w-6 items-center justify-center rounded-[6px] text-ink-muted transition-colors duration-150 hover:bg-side-active hover:text-ink"
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4" aria-hidden="true">
              <rect x="2" y="2.5" width="12" height="11" rx="2" />
              <path d="M6 2.5v11" />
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
                className={`rounded-[6px] px-2 py-0.5 text-xs text-ink-muted transition-colors duration-150 hover:bg-side-active hover:text-ink ${
                  open === id ? "bg-side-active text-ink" : ""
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
                          <kbd className="font-mono text-xs text-ink-muted">{item.shortcut}</kbd>
                        ) : null}
                      </button>
                    ),
                  )}
                </div>
              ) : null}
            </div>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-0.5">
          <div className="electron-window-controls items-center gap-0.5">
              <button
                type="button"
                onClick={() => window.idcaDesktop?.minimize()}
                aria-label="最小化窗口"
                title="最小化"
                className="flex h-6 w-6 items-center justify-center rounded-[6px] text-ink-muted transition-colors duration-150 hover:bg-side-active hover:text-ink"
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-3.5 w-3.5" aria-hidden="true">
                  <path d="M3.5 8h9" />
                </svg>
              </button>
              <button
                type="button"
                onClick={() => {
                  void window.idcaDesktop
                    ?.toggleMaximize()
                    .then((value) => setIsMaximized(Boolean(value)))
                    .catch(() => undefined);
                }}
                aria-label={isMaximized ? "还原窗口" : "最大化窗口"}
                title={isMaximized ? "还原" : "最大化"}
                className="flex h-6 w-6 items-center justify-center rounded-[6px] text-ink-muted transition-colors duration-150 hover:bg-side-active hover:text-ink"
              >
                {isMaximized ? (
                  <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
                    <rect x="5" y="5" width="7" height="7" rx="1" />
                    <path d="M3.5 10V4.5a1 1 0 0 1 1-1H10" />
                  </svg>
                ) : (
                  <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5" aria-hidden="true">
                    <rect x="3.5" y="3.5" width="9" height="9" rx="1" />
                  </svg>
                )}
              </button>
          </div>
          <button
            type="button"
            onClick={onHideToTray}
            aria-label="关闭到托盘"
            title="关闭到托盘"
            className="flex h-6 w-6 items-center justify-center rounded-[6px] text-ink-muted transition-colors duration-150 hover:bg-side-active hover:text-ink"
          >
            <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-3.5 w-3.5" aria-hidden="true">
              <path d="M4 4l8 8M12 4l-8 8" />
            </svg>
          </button>
        </div>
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
                className="flex h-8 w-8 items-center justify-center rounded-full text-ink-muted hover:bg-side-hover hover:text-ink"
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
          aria-label="关于 海晏"
          className="fixed inset-0 z-[60] flex items-center justify-center bg-black/30 px-4"
          onClick={() => setAboutOpen(false)}
        >
          <div
            className="w-full max-w-sm rounded-card border border-line bg-surface p-5 shadow-card"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <h2 className="font-serif text-base text-ink">关于 海晏</h2>
              <button
                type="button"
                onClick={() => setAboutOpen(false)}
                aria-label="关闭关于 海晏"
                className="flex h-8 w-8 items-center justify-center rounded-full text-ink-muted hover:bg-side-hover hover:text-ink"
              >
                <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-4 w-4" aria-hidden="true">
                  <path d="M4 4l8 8M12 4l-8 8" />
                </svg>
              </button>
            </div>
            <p className="mt-3 text-sm leading-relaxed text-ink-muted">
              海晏 · 智能数据合规 Agent。规则先判，证据可查。
            </p>
            <p className="mt-1 text-xs text-ink-muted">规则与模型输出不构成法律意见，结论需人工复核。</p>
            <div className="mt-3 border-t border-line pt-3">
              <p className="text-xs text-ink-muted">
                邮箱：
                <a
                  href="mailto:lopei20020126@gmail.com"
                  className="text-accent underline-offset-2 hover:underline"
                >
                  lopei20020126@gmail.com
                </a>
              </p>
              <p className="mt-1 text-xs leading-relaxed text-ink-muted">
                欢迎来信交流合规实践、产品想法或使用反馈。
              </p>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
