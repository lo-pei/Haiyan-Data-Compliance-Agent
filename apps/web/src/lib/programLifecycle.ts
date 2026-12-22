// 程序级生命周期事件（CR-395）：仅在「退出程序」入口触发关闭动画，不用于路由切换/退出登录。
export const CLOSE_PROGRAM_EVENT = "idca:close-program";

export function requestProgramClose(): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(CLOSE_PROGRAM_EVENT));
}
