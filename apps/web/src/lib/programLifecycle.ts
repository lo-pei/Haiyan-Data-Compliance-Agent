// 程序级生命周期事件（CR-395）：仅在「退出程序」入口触发关闭动画，不用于路由切换/退出登录。
export const CLOSE_PROGRAM_EVENT = "idca:close-program";

// Electron 无边框窗口（desktop/preload.cjs）注入的窗口控制桥；普通浏览器中不存在。
export type IdcaDesktopBridge = {
  minimize: () => void;
  toggleMaximize: () => Promise<boolean>;
  isMaximized: () => Promise<boolean>;
  close: () => void;
  onMaximizedChange?: (callback: (value: boolean) => void) => () => void;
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
