// CR-20261231-015：主进程与 preload 共用的 IPC 通道名单一来源（审核 low #103）。
// 之前同一字符串在 main.cjs、preload.cjs 的 on/removeListener 里各写一遍，
// 任一处改名都会静默失联；这里集中定义，两边都从这里取。
const CHANNELS = Object.freeze({
  windowMinimize: "idca:window-minimize",
  windowToggleMaximize: "idca:window-toggle-maximize",
  windowIsMaximized: "idca:window-is-maximized",
  windowClose: "idca:window-close",
  windowMaximized: "idca:window-maximized",
  appQuit: "idca:app-quit",
  quitRequest: "idca:quit-request",
  chooseFolder: "idca:choose-folder",
  saveDesktopFile: "idca:save-desktop-file",
  openPath: "idca:open-path",
});

module.exports = { CHANNELS };
