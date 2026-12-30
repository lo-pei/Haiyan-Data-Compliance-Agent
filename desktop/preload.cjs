// CR-401：无边框窗口的窗口控制桥。只暴露最小化 / 最大化切换 / 关闭 / 最大化状态，
// 不向页面暴露 Node 或任意 IPC。
const { contextBridge, ipcRenderer } = require("electron");

// 注意：不要在这里修改 <html> 的 data 属性。Next SSR 无法看到该修改，
// 会触发 React hydration mismatch（Next 开发浮层显示 Issue）。窗口标记已由
// Electron 主进程写入 idca_electron cookie，由 RootLayout 在服务端渲染到 html。
// minimize / close / quit 使用 send（单向、无返回值）：最小化/隐藏到托盘/退出
// 可能立即销毁渲染进程，不需要也无法可靠接收回复；需要返回值的操作统一用 invoke。
contextBridge.exposeInMainWorld("idcaDesktop", {
  minimize: () => ipcRenderer.send("idca:window-minimize"),
  toggleMaximize: () => ipcRenderer.invoke("idca:window-toggle-maximize"),
  isMaximized: () => ipcRenderer.invoke("idca:window-is-maximized"),
  chooseFolder: () => ipcRenderer.invoke("idca:choose-folder"),
  saveFileToDesktop: (fileName, base64) =>
    ipcRenderer.invoke("idca:save-desktop-file", { fileName, base64 }),
  openPath: (targetPath) => ipcRenderer.invoke("idca:open-path", targetPath),
  close: () => ipcRenderer.send("idca:window-close"),
  quit: () => ipcRenderer.send("idca:app-quit"),
  onMaximizedChange: (callback) => {
    const listener = (_event, value) => callback(Boolean(value));
    ipcRenderer.on("idca:window-maximized", listener);
    return () => ipcRenderer.removeListener("idca:window-maximized", listener);
  },
  onQuitRequest: (callback) => {
    const listener = () => callback();
    ipcRenderer.on("idca:quit-request", listener);
    return () => ipcRenderer.removeListener("idca:quit-request", listener);
  },
});
