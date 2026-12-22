// IDCA desktop shell (Windows/macOS/Linux): a minimal Electron window around the
// local IDCA web UI. Start the API (8000) and Next (3000) first; scripts/launch_desktop.ps1
// does that for Windows. This is still a local-service wrapper, not an offline installer.
const path = require("node:path");
const { app, BrowserWindow, ipcMain, shell } = require("electron");

const APP_URL = process.env.IDCA_DESKTOP_URL || "http://127.0.0.1:3000";

function createWindow() {
  const win = new BrowserWindow({
    width: 1320,
    height: 900,
    minWidth: 1024,
    minHeight: 680,
    title: "海晏",
    icon: path.join(__dirname, "icon.ico"),
    backgroundColor: "#f7f6f4",
    // CR-401：网页内 TopBar 已是应用最顶部，移除 Electron 原生标题栏/边框，
    // 保留 thickFrame（默认）以保留 Windows 的拖动边缘缩放/阴影；自定义窗口按钮由页面提供。
    frame: false,
    autoHideMenuBar: true,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  win.setMenuBarVisibility(false);
  win.once("ready-to-show", () => win.show());
  win.loadURL(APP_URL).catch(() => undefined);

  const notifyMaximized = () => {
    if (!win.isDestroyed()) win.webContents.send("idca:window-maximized", win.isMaximized());
  };
  win.on("maximize", notifyMaximized);
  win.on("unmaximize", notifyMaximized);

  // Retry while the dev server is compiling on first launch.
  win.webContents.on("did-fail-load", () => {
    setTimeout(() => {
      if (!win.isDestroyed()) void win.loadURL(APP_URL).catch(() => undefined);
    }, 1500);
  });

  // External links open in the user's browser, not inside the desktop shell.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith("http://") || url.startsWith("https://")) {
      void shell.openExternal(url);
    }
    return { action: "deny" };
  });
}

// 无边框窗口：由网页顶栏的窗口按钮通过 preload 暴露的 idcaDesktop 调用。
function windowFromEvent(event) {
  return BrowserWindow.fromWebContents(event.sender);
}

ipcMain.on("idca:window-minimize", (event) => {
  windowFromEvent(event)?.minimize();
});

ipcMain.handle("idca:window-is-maximized", (event) => {
  return windowFromEvent(event)?.isMaximized() ?? false;
});

ipcMain.handle("idca:window-toggle-maximize", (event) => {
  const win = windowFromEvent(event);
  if (!win) return false;
  if (win.isMaximized()) win.unmaximize();
  else win.maximize();
  return win.isMaximized();
});

ipcMain.on("idca:window-close", (event) => {
  windowFromEvent(event)?.close();
});

app.whenReady().then(() => {
  createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});
