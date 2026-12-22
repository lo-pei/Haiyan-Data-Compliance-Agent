// IDCA desktop shell (Windows/macOS/Linux): a minimal Electron window around the
// local IDCA web UI. Start the API (8000) and Next (3000) first; scripts/launch_desktop.ps1
// does that for Windows. This is still a local-service wrapper, not an offline installer.
const { app, BrowserWindow, shell } = require("electron");

const APP_URL = process.env.IDCA_DESKTOP_URL || "http://127.0.0.1:3000";

function createWindow() {
  const win = new BrowserWindow({
    width: 1320,
    height: 900,
    minWidth: 1024,
    minHeight: 680,
    title: "IDCA · 智能数据合规",
    backgroundColor: "#f7f6f4",
    autoHideMenuBar: true,
    show: false,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  win.setMenuBarVisibility(false);
  win.once("ready-to-show", () => win.show());
  win.loadURL(APP_URL).catch(() => undefined);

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

app.whenReady().then(() => {
  createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});
