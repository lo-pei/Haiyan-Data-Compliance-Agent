// CR-401：无边框窗口的窗口控制桥。暴露面：最小化 / 最大化切换 / 最大化状态 /
// 选择文件夹 / 保存文件到桌面 / 用默认应用打开产出 / 关闭 / 退出 / 最大化与退出事件订阅，
// 不向页面暴露 Node 或任意 IPC。
const { contextBridge, ipcRenderer } = require("electron");

const { CHANNELS } = require("./ipc-channels.cjs");

// 注意：不要在这里修改 <html> 的 data 属性。Next SSR 无法看到该修改，
// 会触发 React hydration mismatch（Next 开发浮层显示 Issue）。窗口标记已由
// Electron 主进程写入 idca_electron cookie，由 RootLayout 在服务端渲染到 html。
// minimize / close / quit 使用 send（单向、无返回值）：最小化/隐藏到托盘/退出
// 可能立即销毁渲染进程，不需要也无法可靠接收回复；需要返回值的操作统一用 invoke。
function subscribe(channel, callback, wrap) {
  // 页面误传非函数时立即抛错，而不是等 IPC 事件到达时在监听器内部炸掉（难定位）
  if (typeof callback !== "function") {
    throw new TypeError(`idcaDesktop: ${channel} 的订阅回调必须是函数`);
  }
  const listener = (_event, ...args) => wrap(callback, ...args);
  ipcRenderer.on(channel, listener);
  return () => ipcRenderer.removeListener(channel, listener);
}

contextBridge.exposeInMainWorld("idcaDesktop", {
  // 审核 #101：minimize/close/quit 用 fire-and-forget 的 send，与 main.cjs 里
  // ipcMain.on(CHANNELS.windowMinimize / windowClose / appQuit) 一一对应。
  // 关闭/退出不可能在窗口销毁后再 resolve promise，所以这里刻意不用 invoke；
  // 通道名由 CHANNELS 常量统一，新增 send 通道时必须同时在 main.cjs 注册对应 on。
  minimize: () => ipcRenderer.send(CHANNELS.windowMinimize),
  toggleMaximize: () => ipcRenderer.invoke(CHANNELS.windowToggleMaximize),
  isMaximized: () => ipcRenderer.invoke(CHANNELS.windowIsMaximized),
  chooseFolder: () => ipcRenderer.invoke(CHANNELS.chooseFolder),
  saveFileToDesktop: (fileName, base64) =>
    ipcRenderer.invoke(CHANNELS.saveDesktopFile, { fileName, base64 }),
  openPath: (targetPath) => ipcRenderer.invoke(CHANNELS.openPath, targetPath),
  close: () => ipcRenderer.send(CHANNELS.windowClose),
  quit: () => ipcRenderer.send(CHANNELS.appQuit),
  onMaximizedChange: (callback) =>
    subscribe(
      CHANNELS.windowMaximized,
      callback,
      (cb, value) => cb(Boolean(value)),
    ),
  onQuitRequest: (callback) =>
    subscribe(CHANNELS.quitRequest, callback, (cb) => cb()),
});
