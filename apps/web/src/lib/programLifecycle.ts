// 程序级生命周期事件（CR-395）：仅在「退出程序」入口触发关闭动画，不用于路由切换/退出登录。
export const CLOSE_PROGRAM_EVENT = "idca:close-program";

// Electron 无边框窗口（desktop/preload.cjs）注入的窗口控制桥；普通浏览器中不存在。
export type IdcaDesktopBridge = {
  minimize: () => void;
  toggleMaximize: () => Promise<boolean>;
  isMaximized: () => Promise<boolean>;
  chooseFolder?: () => Promise<string | null>;
  openPath?: (targetPath: string) => Promise<string>;
  close: () => void;
  quit?: () => void;
  onMaximizedChange?: (callback: (value: boolean) => void) => () => void;
  onQuitRequest?: (callback: () => void) => () => void;
};

declare global {
  interface Window {
    idcaDesktop?: IdcaDesktopBridge;
  }
}

export function requestProgramClose(): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(CLOSE_PROGRAM_EVENT));
}

/** 右上角关闭等入口：桌面端默认隐藏到托盘，不触发关机动画/退出。 */
export function requestHideToTray(): void {
  if (typeof window === "undefined") return;
  const bridge = window.idcaDesktop;
  if (bridge) {
    bridge.close();
    return;
  }
  window.dispatchEvent(new Event(CLOSE_PROGRAM_EVENT));
}
