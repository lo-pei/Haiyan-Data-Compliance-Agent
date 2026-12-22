// CR-401：无边框窗口的窗口控制桥。只暴露最小化 / 最大化切换 / 关闭 / 最大化状态，
// 不向页面暴露 Node 或任意 IPC。
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("idcaDesktop", {
  minimize: () => ipcRenderer.send("idca:window-minimize"),
  toggleMaximize: () => ipcRenderer.invoke("idca:window-toggle-maximize"),
  isMaximized: () => ipcRenderer.invoke("idca:window-is-maximized"),
  close: () => ipcRenderer.send("idca:window-close"),
  onMaximizedChange: (callback) => {
    const listener = (_event, value) => callback(Boolean(value));
    ipcRenderer.on("idca:window-maximized", listener);
    return () => ipcRenderer.removeListener("idca:window-maximized", listener);
  },
});
