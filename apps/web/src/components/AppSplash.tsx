"use client";

import { useEffect, useRef, useState } from "react";

import { CLOSE_PROGRAM_EVENT } from "@/lib/programLifecycle";

// 程序级开屏/退场（CR-395）：
// 1) 开启程序：播放用户提供的 V5 像素浪花动画（public/splash-wave.html，完整 5s），结束后直接露出版面；
// 2) 关闭程序：由「退出程序」入口触发——整页向中心凝缩为黑点 → 闪光 → 尝试 window.close()；
// 3) 其余路由切换 / 退出登录 / 刷新之后的普通交互不播任何开屏或退场动画。
type SplashPhase = "boot" | "idle" | "closing" | "flash" | "closed";

const BOOT_MS = 5000;
const REDUCED_BOOT_MS = 240;
const CLOSE_SHRINK_MS = 380;
const CLOSE_FLASH_MS = 260;

// Electron 无边框窗口通过 preload 桥关闭；普通浏览器仍走 window.close()。
function closeProgramWindow() {
  try {
    if (window.idcaDesktop) {
      window.idcaDesktop.close();
      return;
    }
    window.close();
  } catch {
    // 浏览器阻止脚本关闭窗口时，静态关闭页会留在原地。
  }
}

export default function AppSplash() {
  const [phase, setPhase] = useState<SplashPhase>("boot");
  const timersRef = useRef<number[]>([]);

  // 开启程序：V5 像素浪花动画完整播放 5s 后卸载（reduced-motion 只做极短停留）。
  useEffect(() => {
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    const timer = window.setTimeout(
      () => setPhase((current) => (current === "boot" ? "idle" : current)),
      reduced ? REDUCED_BOOT_MS : BOOT_MS,
    );
    return () => window.clearTimeout(timer);
  }, []);

  // 关闭程序：整页凝缩 → 黑点 + 闪光 → 关闭窗口；浏览器阻止 window.close 时停在静态关闭页。
  useEffect(() => {
    const onCloseProgram = () => {
      if (phase === "closing" || phase === "flash" || phase === "closed") return;
      const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
      if (reduced) {
        setPhase("closed");
        timersRef.current.push(
          window.setTimeout(() => {
            closeProgramWindow();
          }, 0),
        );
        return;
      }
      setPhase("closing");
      document.documentElement.dataset.programClosing = "true";
      timersRef.current.push(
        window.setTimeout(() => setPhase("flash"), CLOSE_SHRINK_MS),
        window.setTimeout(() => {
          delete document.documentElement.dataset.programClosing;
          setPhase("closed");
          closeProgramWindow();
        }, CLOSE_SHRINK_MS + CLOSE_FLASH_MS),
      );
    };
    window.addEventListener(CLOSE_PROGRAM_EVENT, onCloseProgram);
    return () => window.removeEventListener(CLOSE_PROGRAM_EVENT, onCloseProgram);
  }, [phase]);

  useEffect(
    () => () => {
      timersRef.current.forEach((timer) => window.clearTimeout(timer));
      delete document.documentElement.dataset.programClosing;
    },
    [],
  );

  if (phase === "boot") {
    return (
      <div className="app-boot-splash" aria-hidden="true">
        <iframe
          src="/splash-wave.html"
          title=""
          tabIndex={-1}
          aria-hidden="true"
          className="h-full w-full border-0"
        />
      </div>
    );
  }
  if (phase === "idle") return null;
  if (phase === "closed") {
    return (
      <div className="app-closed-screen" role="status" aria-live="polite">
        <span className="app-closed-dot" aria-hidden="true" />
        <p className="app-closed-title">IDCA 已关闭</p>
        <p className="app-closed-note">可关闭此标签页</p>
      </div>
    );
  }
  return (
    <>
      <div className="app-closing-dot" aria-hidden="true" />
      {phase === "flash" ? <div className="app-closing-flash" aria-hidden="true" /> : null}
    </>
  );
}
