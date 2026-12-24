// IDCA desktop shell (Windows/macOS/Linux): a minimal Electron window around the
// local IDCA web UI. Start the API (8000) and Next (3000) first; scripts/launch_desktop.ps1
// does that for Windows. This is still a local-service wrapper, not an offline installer.
const path = require("node:path");
const fs = require("node:fs/promises");
const {
  app,
  BrowserWindow,
  dialog,
  ipcMain,
  Menu,
  nativeImage,
  shell,
  Tray,
} = require("electron");

const APP_URL = process.env.IDCA_DESKTOP_URL || "http://127.0.0.1:3000";

let mainWindow = null;
let tray = null;
let isQuitting = false;

function showMainWindow() {
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
    return;
  }
  void createWindow();
}

function requestQuitFromTray() {
  if (
    mainWindow &&
    !mainWindow.isDestroyed() &&
    mainWindow.isVisible() &&
    !mainWindow.isMinimized()
  ) {
    // 托盘退出与「文件 → 退出程序」保持同一套关机动画/退出流程；无响应时兜底退出。
    mainWindow.webContents.send("idca:quit-request");
    setTimeout(() => {
      if (!isQuitting) {
        isQuitting = true;
        app.quit();
      }
    }, 3000);
    return;
  }
  isQuitting = true;
  app.quit();
}

function createTray() {
  if (tray) return;
  try {
    const iconPath = path.join(__dirname, "icon.ico");
    const icon = nativeImage.createFromPath(iconPath);
    tray = new Tray(icon.isEmpty() ? iconPath : icon);
    tray.setToolTip("海晏 · 智能数据合规");
    tray.setContextMenu(
      Menu.buildFromTemplate([
        { label: "显示主窗口", click: showMainWindow },
        { type: "separator" },
        {
          label: "退出",
          click: requestQuitFromTray,
        },
      ]),
    );
    tray.on("click", showMainWindow);
    tray.on("double-click", showMainWindow);
  } catch {
    // 托盘不可用时退化为普通窗口行为
  }
}

async function createWindow() {
  const win = new BrowserWindow({
    // CR-404：初始窗口改为紧凑尺寸（900×560），居中；不自动最大化，保留用户手势放大。
    // 侧栏 / TopBar 的桌面布局断点同步降到 880px，保证小窗口仍显示桌面侧栏。
    width: 900,
    height: 560,
    minWidth: 860,
    minHeight: 500,
    center: true,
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
  mainWindow = win;
  win.setMenuBarVisibility(false);
  win.once("ready-to-show", () => win.show());
  // 关闭窗口默认隐藏到托盘；仅「文件 → 退出程序」或托盘右键「退出」真正退出。
  win.on("close", (event) => {
    if (isQuitting) return;
    event.preventDefault();
    win.hide();
  });
  win.on("closed", () => {
    if (mainWindow === win) mainWindow = null;
  });
  // 服务端 SSR 读取该 cookie 后给 <html> 加 data-idca-electron，
  // 客户端水合前后一致，避免“preload 改 html 属性”导致 hydration mismatch。
  try {
    await win.webContents.session.cookies.set({
      url: APP_URL,
      name: "idca_electron",
      value: "1",
      path: "/",
      httpOnly: true,
      sameSite: "lax",
    });
  } catch {
    // cookie 设置失败仍可加载页面，仅自定义窗口按钮延后到水合后显示
  }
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
  const win = windowFromEvent(event);
  if (!win) return;
  if (isQuitting) win.close();
  else win.hide();
});

ipcMain.on("idca:app-quit", () => {
  isQuitting = true;
  app.quit();
});

// 选择已有本地文件夹作为项目：返回绝对路径；取消返回 null。
// 由后端直接在该文件中写项目记忆/日志（不移动文件夹）。
ipcMain.handle("idca:choose-folder", async (event) => {
  const owner = windowFromEvent(event);
  const options = {
    title: "选择项目文件夹",
    properties: ["openDirectory", "createDirectory"],
  };
  const result = owner
    ? await dialog.showOpenDialog(owner, options)
    : await dialog.showOpenDialog(options);
  if (result.canceled || !result.filePaths?.length) return null;
  return result.filePaths[0];
});

// 法规 DOCX 下载：由桌面端直接写入系统「桌面」目录；仅接受 .docx，限制文件名并避免覆盖已有文件。
ipcMain.handle("idca:save-desktop-file", async (_event, payload) => {
  try {
    const originalName = typeof payload?.fileName === "string" ? payload.fileName : "";
    const baseName = path.basename(originalName).replace(/[<>:"/\\|?*\x00-\x1f]/g, "_").trim();
    if (!baseName || ![".docx", ".doc"].includes(path.extname(baseName).toLowerCase())) {
      return { ok: false, error: "仅支持保存 .doc / .docx 文件" };
    }
    const base64 = typeof payload?.base64 === "string" ? payload.base64 : "";
    if (!base64) return { ok: false, error: "文件内容为空" };
    const buffer = Buffer.from(base64, "base64");
    if (!buffer.length || buffer.length > 30 * 1024 * 1024) {
      return { ok: false, error: "文件内容无效或过大" };
    }
    const desktopDir = app.getPath("desktop");
    await fs.mkdir(desktopDir, { recursive: true });
    const ext = path.extname(baseName);
    const stem = baseName.slice(0, -ext.length) || "法律法规";
    let target = path.join(desktopDir, baseName);
    for (let index = 2; index < 1000; index += 1) {
      try {
        await fs.access(target);
      } catch {
        break;
      }
      target = path.join(desktopDir, `${stem} (${index})${ext}`);
    }
    await fs.writeFile(target, buffer);
    return { ok: true, path: target };
  } catch (error) {
    return { ok: false, error: error instanceof Error ? error.message : "保存到桌面失败" };
  }
});

// 用系统默认应用打开本次产出的文件；仅允许文档/图片等非可执行类型。
ipcMain.handle("idca:open-path", async (_event, targetPath) => {
  if (typeof targetPath !== "string" || !targetPath.trim()) return "无效文件路径";
  const allowed = new Set([
    ".md", ".txt", ".pdf", ".doc", ".docx", ".xlsx", ".pptx",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg",
  ]);
  if (!allowed.has(path.extname(targetPath).toLowerCase())) {
    return "不支持直接用默认应用打开该类型文件";
  }
  try {
    return (await shell.openPath(targetPath)) || "";
  } catch (error) {
    return error instanceof Error ? error.message : "打开文件失败";
  }
});

app.whenReady().then(() => {
  void createWindow();
  createTray();
  app.on("activate", () => {
    showMainWindow();
  });
});

app.on("before-quit", () => {
  isQuitting = true;
});

app.on("window-all-closed", () => {
  // 默认关闭窗口只隐藏到托盘；真正退出由菜单/托盘退出触发。
  if (isQuitting && process.platform !== "darwin") app.quit();
});
