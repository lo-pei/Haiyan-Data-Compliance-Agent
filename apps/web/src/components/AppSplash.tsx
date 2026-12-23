"use client";

import { useEffect, useRef, useState } from "react";

import { getUser } from "@/lib/api";
import { CLOSE_PROGRAM_EVENT } from "@/lib/programLifecycle";

// 程序级开屏/退场（CR-395）：
// 1) 开启程序：播放用户提供的 V5 像素浪花动画（public/splash-wave.html，完整 5s），结束后直接露出版面；
// 2) 关闭程序：由「退出程序」入口触发——整页被黑洞吸入并收缩 → 奇点化为光点 → 光点消散 → window.close()；
// 3) 其余路由切换 / 退出登录 / 刷新之后的普通交互不播任何开屏或退场动画。
type SplashPhase = "checking" | "boot" | "idle" | "closing" | "flash" | "closed";

const BOOT_MS = 5000;
const REDUCED_BOOT_MS = 240;
const CLOSE_SHRINK_MS = 1100;
const CLOSE_FLASH_MS = 560;

// Electron 无边框窗口通过 preload 桥真正退出；普通浏览器仍走 window.close()。
function closeProgramWindow() {
  try {
    if (window.idcaDesktop?.quit) {
      window.idcaDesktop.quit();
      return;
    }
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
  const [phase, setPhase] = useState<SplashPhase>("checking");
  const timersRef = useRef<number[]>([]);

  // 开机动画默认关闭；仅在用户于「个性化 → 皮肤 → 开机」开启时播放。
  useEffect(() => {
    let enabled = false;
    try {
      enabled = window.localStorage.getItem("idca.splashAnimationEnabled") === "1";
    } catch {
      // 本机存储不可用时按默认关闭处理
    }
    const loggedIn = Boolean(getUser());
    const onLoginPage = window.location.pathname.startsWith("/login");
    if (!enabled || !loggedIn || onLoginPage) {
      setPhase("idle");
      return;
    }
    setPhase("boot");
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    const timer = window.setTimeout(
      () => setPhase((current) => (current === "boot" ? "idle" : current)),
      reduced ? REDUCED_BOOT_MS : BOOT_MS,
    );
    return () => window.clearTimeout(timer);
  }, []);

  // 关闭程序：整页被黑洞吸入并收缩 → 奇点化为光点 → 光点消散 → 关闭窗口；浏览器阻止 window.close 时停在静态关闭页。
  useEffect(() => {
    const unsubscribe = window.idcaDesktop?.onQuitRequest?.(() => {
      window.dispatchEvent(new Event(CLOSE_PROGRAM_EVENT));
    });
    return () => unsubscribe?.();
  }, []);

  useEffect(() => {
    const onCloseProgram = () => {
      if (phase === "closing" || phase === "flash" || phase === "closed") return;
      let animationEnabled = false;
      try {
        animationEnabled =
          window.localStorage.getItem("idca.shutdownAnimationEnabled") === "1";
      } catch {
        // 本机存储不可用时按默认关闭处理
      }
      const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
      if (!animationEnabled || reduced) {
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

  if (phase === "checking") return null;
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
        <p className="app-closed-title">海晏 已关闭</p>
        <p className="app-closed-note">可关闭此标签页</p>
      </div>
    );
  }
  return (
    <>
      {phase === "closing" ? (
        <>
          <div className="app-closing-veil" aria-hidden="true" />
          <div className="app-closing-singularity" aria-hidden="true">
            <span className="app-closing-halo" />
            <span className="app-closing-accretion" />
            <span className="app-closing-ring" />
            <span className="app-closing-void" />
          </div>
        </>
      ) : (
        <div className="app-closing-spark" aria-hidden="true" />
      )}
    </>
  );
}
