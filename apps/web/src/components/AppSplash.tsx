"use client";

import { useEffect, useState } from "react";

// 进入程序的开屏画面（CR-358）：等待页面加载 / 鉴权期间显示，短暂停留后淡出并卸载；
// 系统开启「减少动态效果」时不动画，只做极短停留。
export default function AppSplash() {
  const [phase, setPhase] = useState<"visible" | "leaving" | "done">("visible");

  useEffect(() => {
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const hold = reduced ? 120 : 520;
    const leaveTimer = window.setTimeout(() => setPhase("leaving"), hold);
    const doneTimer = window.setTimeout(() => setPhase("done"), hold + 320);
    return () => {
      window.clearTimeout(leaveTimer);
      window.clearTimeout(doneTimer);
    };
  }, []);

  if (phase === "done") return null;
  return (
    <div aria-hidden="true" className={`app-splash ${phase === "leaving" ? "app-splash-leaving" : ""}`}>
      <div className="app-splash-mark">
        <svg viewBox="0 0 48 48" fill="none" className="h-12 w-12" aria-hidden="true">
          <circle cx="24" cy="24" r="18.5" stroke="#dcd9d2" strokeWidth="2.5" />
          <path
            className="app-splash-arc"
            d="M24 5.5a18.5 18.5 0 0 1 18.5 18.5"
            stroke="#1b3555"
            strokeWidth="2.5"
            strokeLinecap="round"
          />
          <path
            d="M17 18.5l7 5.5-7 5.5M27 29.5h5"
            stroke="#1b3555"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </div>
      <div className="mt-4 font-mono text-[15px] tracking-[0.2em] text-ink">IDCA</div>
      <div className="mt-1.5 text-xs text-ink-muted">正在进入工作台…</div>
    </div>
  );
}