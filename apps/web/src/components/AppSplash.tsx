"use client";

import { useEffect, useState } from "react";

// 进入程序的开屏画面（CR-358）与退场动画（CR-365）：
// 可见 → 整页向中心凝缩成一个黑色圆球 → 闪光一下并消失 → 卸载；减少动态效果时只做极短停留。
type SplashPhase = "visible" | "condense" | "flash" | "done";

export default function AppSplash() {
  const [phase, setPhase] = useState<SplashPhase>("visible");

  useEffect(() => {
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduced) {
      const timer = window.setTimeout(() => setPhase("done"), 180);
      return () => window.clearTimeout(timer);
    }
    const timers = [
      window.setTimeout(() => setPhase("condense"), 420),
      window.setTimeout(() => setPhase("flash"), 420 + 380),
      window.setTimeout(() => setPhase("done"), 420 + 380 + 260),
    ];
    return () => timers.forEach((timer) => window.clearTimeout(timer));
  }, []);

  if (phase === "done") return null;
  return (
    <>
      <div
        aria-hidden="true"
        className={`app-splash ${
          phase === "condense"
            ? "app-splash-condense"
            : phase === "flash"
              ? "app-splash-condensed"
              : ""
        }`}
      >
        <div className="app-splash-content">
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
      </div>
      {phase === "flash" ? <div aria-hidden="true" className="app-splash-flash" /> : null}
    </>
  );
}