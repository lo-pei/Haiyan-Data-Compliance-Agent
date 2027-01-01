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

// CR-20261231-015：IPC 通道名与 preload 共用同一份定义（审核 low #103）
const { CHANNELS } = require("./ipc-channels.cjs");

const APP_URL = process.env.IDCA_DESKTOP_URL || "http://127.0.0.1:3000";
// CR-20261227-002：渲染进程的信任边界只认应用本源。任何外站页面即便被导航进本窗口，
// 也不能使用 preload 暴露的 IPC 能力。
const APP_ORIGIN = (() => {
  try {
    return new URL(APP_URL).origin;
  } catch {
    return "";
  }
})();


// CR-20261229-007：记住上次离开时的页面 URL（知识库/法规详情等），重开应用直接回到离开的页面。
const LAST_ROUTE_FILE = () => path.join(app.getPath("userData"), "idca-last-route.json");

async function readLastRouteUrl() {
  try {
    const raw = await fs.readFile(LAST_ROUTE_FILE(), "utf8");
    const saved = JSON.parse(raw);
    const url = saved && typeof saved.url === "string" ? saved.url : "";
    if (!url || !url.startsWith(APP_ORIGIN) || url.includes("/login")) return "";
    return url;
  } catch {
    return "";
  }
}

async function saveLastRouteUrl(url) {
  try {
    if (!url || !url.startsWith(APP_ORIGIN) || url.includes("/login")) return;
    await fs.mkdir(path.dirname(LAST_ROUTE_FILE()), { recursive: true });
    await fs.writeFile(LAST_ROUTE_FILE(), JSON.stringify({ url, savedAt: Date.now() }), "utf8");
  } catch {
    // 写入失败不影响正常使用
  }
}

// 允许用系统默认应用打开的目录（产出文件所在目录）：
// 系统桌面、后端默认 projects/recent、用户在本次或历史会话中选择的本地项目文件夹。
const outputRoots = new Set();
const chosenOutputRoots = new Set();

let mainWindow = null;
let tray = null;
let isQuitting = false;

function addOutputRoot(dir, persist = false) {
  if (typeof dir !== "string" || !dir.trim()) return;
  try {
    const resolved = path.resolve(dir);
    outputRoots.add(resolved);
    if (persist) chosenOutputRoots.add(resolved);
  } catch {
    // 非法路径直接忽略
  }
}

function outputRootsFile() {
  return path.join(app.getPath("userData"), "output-roots.json");
}

async function loadChosenOutputRoots() {
  try {
    const parsed = JSON.parse(await fs.readFile(outputRootsFile(), "utf8"));
    if (!Array.isArray(parsed)) return;
    for (const dir of parsed) {
      if (typeof dir === "string") {
        addOutputRoot(dir);
        chosenOutputRoots.add(path.resolve(dir));
      }
    }
  } catch {
    // 首次运行或文件损坏：仅使用默认目录
  }
}

async function persistChosenOutputRoots() {
  try {
    await fs.mkdir(path.dirname(outputRootsFile()), { recursive: true });
    await fs.writeFile(outputRootsFile(), JSON.stringify([...chosenOutputRoots], null, 2), "utf8");
  } catch {
    // 持久化失败不影响本次会话使用
  }
}

// 后端把用户在应用内选择的本地项目文件夹登记在 <projects_root>/.idca-local-projects.json，
// 读取它们可以在重启/升级后继续打开这些目录里的产出。
async function loadRegisteredLocalProjects(projectsRoot) {
  try {
    const raw = await fs.readFile(path.join(projectsRoot, ".idca-local-projects.json"), "utf8");
    const items = JSON.parse(raw);
    if (!Array.isArray(items)) return;
    for (const item of items) {
      if (item && typeof item.path === "string") addOutputRoot(item.path);
    }
  } catch {
    // 未登记或文件损坏时忽略
  }
}

// 关闭/重启后仍能打开「本地选中的项目文件夹」里的产出。
async function initOutputRoots() {
  addOutputRoot(app.getPath("desktop"));
  // 与后端 projects_root / recent_root 保持一致；可用 IDCA_DESKTOP_OUTPUT_ROOTS（path.delimiter 分隔）
  // 覆盖为多渠道部署时的实际目录。
  const configured = (process.env.IDCA_DESKTOP_OUTPUT_ROOTS || "")
    .split(path.delimiter)
    .map((item) => item.trim())
    .filter(Boolean);
  const defaults =
    configured.length > 0
      ? configured
      : [
          path.join(process.cwd(), "projects"),
          path.join(process.cwd(), "recent"),
          // 从快捷方式/打包目录启动时 cwd 不是仓库根目录，按 desktop/ 的上级目录再兜底一次
          path.join(__dirname, "..", "projects"),
          path.join(__dirname, "..", "recent"),
        ];
  defaults.forEach((dir) => addOutputRoot(dir));
  for (const dir of defaults) {
    await loadRegisteredLocalProjects(dir);
  }
  await loadChosenOutputRoots();
}

async function isInsideOutputRoots(targetPath) {
  let resolved;
  try {
    resolved = await fs.realpath(path.resolve(targetPath));
  } catch {
    return false;
  }
  for (const root of outputRoots) {
    let realRoot = root;
    try {
      realRoot = await fs.realpath(root);
    } catch {
      // 目录不存在时保留原值，交给下一轮比较（目标文件存在则根目录必然存在）
    }
    const relative = path.relative(realRoot, resolved);
    if (relative && !relative.startsWith("..") && !path.isAbsolute(relative)) return true;
  }
  return false;
}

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
    mainWindow.webContents.send(CHANNELS.quitRequest);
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
  } catch (error) {
    // 托盘不可用时退化为普通窗口行为（关闭即退出，见 createWindow 的 close 处理）
    console.warn("[idca-desktop] 系统托盘创建失败，已退化为普通窗口模式：", error?.message || error);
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
    // 托盘创建失败（部分 Linux 桌面/无托盘环境）时隐藏窗口将无法再恢复，按退出处理
    if (!tray) {
      isQuitting = true;
      return;
    }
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
  const initialRoute = await readLastRouteUrl();
  let currentLoadUrl = initialRoute || APP_URL;
  const rememberRoute = (url) => {
    if (!url || !url.startsWith(APP_ORIGIN)) return;
    currentLoadUrl = url;
    void saveLastRouteUrl(url);
  };
  win.webContents.on("did-navigate", (_event, url) => rememberRoute(url));
  win.webContents.on("did-navigate-in-page", (_event, url, isMainFrame) => {
    if (isMainFrame !== false) rememberRoute(url);
  });
  win.loadURL(currentLoadUrl).catch(() => undefined);

  const notifyMaximized = () => {
    if (!win.isDestroyed()) win.webContents.send(CHANNELS.windowMaximized, win.isMaximized());
  };
  win.on("maximize", notifyMaximized);
  win.on("unmaximize", notifyMaximized);

  // Retry while the dev server is compiling on first launch.
  // 只对主框架失败重试：子帧失败与 -3（用户取消）不应触发，且限制次数避免重载风暴。
  let reloadTimer = null;
  let failedLoads = 0;
  win.webContents.on("did-fail-load", (_event, errorCode, _description, _url, isMainFrame) => {
    if (!isMainFrame || errorCode === -3 || reloadTimer) return;
    if (failedLoads >= 10) return;
    failedLoads += 1;
    reloadTimer = setTimeout(() => {
      reloadTimer = null;
      if (!win.isDestroyed()) void win.loadURL(currentLoadUrl || APP_URL).catch(() => undefined);
    }, 1500);
  });
  win.webContents.on("did-finish-load", () => {
    failedLoads = 0;
  });
  win.on("closed", () => {
    if (reloadTimer) {
      clearTimeout(reloadTimer);
      reloadTimer = null;
    }
  });

  // CR-20261227-002：同窗口导航只允许应用本源（含服务端重定向），外链交给系统浏览器。
  // 否则远端页面会在带 preload 桥的窗口内运行，直接获得 IPC 能力。
  const handleNavigation = (event, url) => {
    let sameOrigin = false;
    try {
      sameOrigin = new URL(url).origin === APP_ORIGIN;
    } catch {
      sameOrigin = false;
    }
    if (sameOrigin) return;
    event.preventDefault();
    if (/^https?:\/\//i.test(url)) void shell.openExternal(url);
  };
  win.webContents.on("will-navigate", handleNavigation);
  win.webContents.on("will-redirect", handleNavigation);

  // External links open in the user's browser, not inside the desktop shell.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith("http://") || url.startsWith("https://")) {
      void shell.openExternal(url);
    }
    return { action: "deny" };
  });
}

// 无边框窗口：由网页顶栏的窗口按钮通过 preload 暴露的 idcaDesktop 调用。
// CR-20261227-002：只接受来自应用本源的 IPC；外站页面或跨源子帧一律拒绝。
function isTrustedSender(event) {
  try {
    const frameUrl = event?.senderFrame?.url;
    return Boolean(frameUrl) && new URL(frameUrl).origin === APP_ORIGIN;
  } catch {
    return false;
  }
}

function windowFromEvent(event) {
  if (!isTrustedSender(event)) return null;
  return BrowserWindow.fromWebContents(event.sender);
}

ipcMain.on(CHANNELS.windowMinimize, (event) => {
  windowFromEvent(event)?.minimize();
});

ipcMain.handle(CHANNELS.windowIsMaximized, (event) => {
  return windowFromEvent(event)?.isMaximized() ?? false;
});

ipcMain.handle(CHANNELS.windowToggleMaximize, (event) => {
  const win = windowFromEvent(event);
  if (!win) return false;
  if (win.isMaximized()) win.unmaximize();
  else win.maximize();
  return win.isMaximized();
});

ipcMain.on(CHANNELS.windowClose, (event) => {
  const win = windowFromEvent(event);
  if (!win) return;
  if (isQuitting) win.close();
  else win.hide();
});

ipcMain.on(CHANNELS.appQuit, (event) => {
  if (!isTrustedSender(event)) return;
  isQuitting = true;
  app.quit();
});

// 选择已有本地文件夹作为项目：返回绝对路径；取消返回 null。
// 由后端直接在该文件中写项目记忆/日志（不移动文件夹）。
ipcMain.handle(CHANNELS.chooseFolder, async (event) => {
  const owner = windowFromEvent(event);
  const options = {
    title: "选择项目文件夹",
    properties: ["openDirectory", "createDirectory"],
  };
  const result = owner
    ? await dialog.showOpenDialog(owner, options)
    : await dialog.showOpenDialog(options);
  if (result.canceled || !result.filePaths?.length) return null;
  // 用户显式选择的项目文件夹会写入产出，登记为可用默认应用打开的目录（跨会话保留）。
  addOutputRoot(result.filePaths[0], true);
  await persistChosenOutputRoots();
  return result.filePaths[0];
});

// 法规 DOCX 下载：由桌面端直接写入系统「桌面」目录；仅接受 .docx，限制文件名并避免覆盖已有文件。
ipcMain.handle(CHANNELS.saveDesktopFile, async (event, payload) => {
  if (!windowFromEvent(event)) return { ok: false, error: "调用来源不受信任" };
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
    // 用 wx（O_EXCL）创建：探测与写入是同一个原子操作，并发保存不会互相覆盖；
    // 名称占用时顺延 (2)…(1000)，仍冲突则退化为带时间戳的文件名，不会覆盖已有文件。
    let savedPath = null;
    for (let index = 1; index <= 1000 && !savedPath; index += 1) {
      const candidate = path.join(
        desktopDir,
        index === 1 ? baseName : `${stem} (${index})${ext}`,
      );
      try {
        await fs.writeFile(candidate, buffer, { flag: "wx" });
        savedPath = candidate;
      } catch (error) {
        if (!error || error.code !== "EEXIST") throw error;
      }
    }
    if (!savedPath) {
      savedPath = path.join(desktopDir, `${stem} (${Date.now()})${ext}`);
      await fs.writeFile(savedPath, buffer, { flag: "wx" });
    }
    return { ok: true, path: savedPath };
  } catch (error) {
    return { ok: false, error: error instanceof Error ? error.message : "保存到桌面失败" };
  }
});

// 用系统默认应用打开本次产出的文件；仅允许文档/图片等非可执行类型，
// 且必须位于已知产出目录（CR-20261227-002：不再接受任意绝对路径）。
ipcMain.handle(CHANNELS.openPath, async (event, targetPath) => {
  if (!windowFromEvent(event)) return "调用来源不受信任";
  if (typeof targetPath !== "string" || !targetPath.trim()) return "无效文件路径";
  const allowed = new Set([
    ".md", ".txt", ".pdf", ".doc", ".docx", ".xlsx", ".pptx",
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg",
  ]);
  if (!allowed.has(path.extname(targetPath).toLowerCase())) {
    return "不支持直接用默认应用打开该类型文件";
  }
  if (!(await isInsideOutputRoots(targetPath))) {
    return "仅允许打开本次产出或已知输出目录内的文件";
  }
  try {
    return (await shell.openPath(targetPath)) || "";
  } catch (error) {
    return error instanceof Error ? error.message : "打开文件失败";
  }
});

app.whenReady().then(async () => {
  await initOutputRoots();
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
