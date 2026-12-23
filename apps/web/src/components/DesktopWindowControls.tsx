"use client";

import { useEffect, useState } from "react";

/** Electron 无边框窗口的最小化 / 最大化 / 关闭按钮（登录页等无 TopBar 的页面复用）。 */
export default function DesktopWindowControls({
  onClose,
  className = "",
}: {
  onClose: () => void;
  className?: string;
}) {
  const [isMaximized, setIsMaximized] = useState(false);

  useEffect(() => {
    const bridge = window.idcaDesktop;
    if (!bridge) return;
    // 与 preload 的标记幂等：即使标记事件在首屏之后才到，也能让按钮立即显示。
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

  return (
    <div className={`electron-window-controls flex items-center gap-0.5 ${className}`}>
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
      <button
        type="button"
        onClick={onClose}
        aria-label="关闭到托盘"
        title="关闭到托盘"
        className="flex h-6 w-6 items-center justify-center rounded-[6px] text-ink-muted transition-colors duration-150 hover:bg-side-active hover:text-ink"
      >
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-3.5 w-3.5" aria-hidden="true">
          <path d="M4 4l8 8M12 4l-8 8" />
        </svg>
      </button>
    </div>
  );
}
