# CR-20261222-401 · 桌面版去掉 Electron 原生标题栏，网页内 TopBar 作为应用最顶部

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-401 |
| 项目版本 | v0.308.0 → v0.308.1 |
| 变更类型 | feat/fix（桌面窗口无边框化 + 自定义窗口控制；UI / Electron shell） |
| 日期 | 2026-12-22 |
| 责任人 | A（桌面体验 / 前端） |
| 关联里程碑 | M1 内测 · 软件版试用 |
| 关联 CR | CR-397（Electron 壳 / V5 开屏）、CR-399（先改原生标题栏为白色系）、CR-396（关闭凝缩黑点 + 闪光）、CR-400（并行本地优先知识库，同批发布）；用户截图反馈：「这一排（网页内 TopBar）就是我的应用最顶部，后一个（Electron 原生标题栏）不再需要」 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

- CR-397/399 的 Electron 窗口带系统原生标题栏（白色系，含应用标题 + 最小化/最大/关闭）；网页内已有自己的 TopBar（侧栏按钮、文件/编辑/视图/帮助、品牌 + 关闭 ×）。两项叠在一起形成两条顶部栏。
- 用户明确：网页内这一排才是应用最顶部；原生标题栏 （后一个）不再需要。
- CR-399 的白色 DWM 标题栏方案在本轮被**无边框窗口**取代：原生标题栏整行移除，不保留原生窗口按钮。

## 2. 变更内容

### 2.1 Electron 主进程（`desktop/main.cjs`、新增 `desktop/preload.cjs`）

- `BrowserWindow` 增加 **`frame: false`**：移除 Windows/macOS/Linux 的原生标题栏与边框（`thickFrame` 默认保留，仍可拖边缩放、保留阴影；`minWidth:1024`、`minHeight:680` 不变）。
- `webPreferences.preload = desktop/preload.cjs`；继续 `contextIsolation:true / nodeIntegration:false / sandbox:true`。
- `preload.cjs` 通过 `contextBridge` 暴露 `window.idcaDesktop`：`minimize()`、`toggleMaximize() → Promise<boolean>`、`isMaximized() → Promise<boolean>`、`close()`、`onMaximizedChange(cb)`；不暴露 Node / 任意 IPC。
- 主进程新增最小 IPC 通道：
  - `idca:window-minimize` → `win.minimize()`
  - `idca:window-is-maximized` → `win.isMaximized()`
  - `idca:window-toggle-maximize` → 最大化/还原并返回最新状态
  - `idca:window-close` → `win.close()`（随后 `window-all-closed` 退出应用）
  - `maximize` / `unmaximize` 事件向页面发送 `idca:window-maximized`，同步还原/最大化图标。
- 任务栏标题仍为 `IDCA · 智能数据合规`；菜单栏保持隐藏。

### 2.2 网页 TopBar（`apps/web/src/components/TopBar.tsx`、`programLifecycle.ts`、`AppSplash.tsx`、`globals.css`）

- 仅当 `window.idcaDesktop` 存在（Electron 桌面壳）时，在顶栏右侧品牌后、关闭 × 前渲染 **最小化 / 最大化（还原）** 两个按钮；普通浏览器不渲染，保持原样。
  - 最大化按钮监听主进程最大化事件并切换 `aria-label="最大化窗口" / "还原窗口"`、title 与图标；点击 `toggleMaximize()`。
  - 原右侧关闭按钮保留（`aria-label="关闭程序"`），仍走 CR-396 整页凝缩黑点 + 闪光 → 关闭；关闭时 `closeProgramWindow()` 优先调用 `idcaDesktop.close()`，浏览器环境仍 `window.close()`，失败则停静态关闭页。
- `TopBar` `<header>` 增加 `.app-drag-region`：`-webkit-app-region: drag`，空白区/品牌文字可拖动窗口；所有 `button/a/input/[role=menu]` 显式 `no-drag`，保证菜单、侧栏按钮、窗口按钮可点。普通浏览器忽略该 CSS。
- `programLifecycle.ts` 导出 `IdcaDesktopBridge` 类型并声明 `Window.idcaDesktop?`。
- 未改菜单项、页面布局、侧栏、V5 开屏、关闭动画视觉；仅在 Electron 下多两个窗口按钮。

### 2.3 文档

- README §5.1.1 更新：Electron 无原生标题栏，网页 TopBar 即最顶部，空白处可拖动，右侧有最小化/最大化/关闭；Edge/Chrome 回落模式仍有浏览器自身边框。

## 3. 验证方式与结果

- `npx tsc --noEmit`：通过。
- Electron 45.8.2（`desktop/node_modules/electron/dist/electron.exe`）带 `--remote-debugging-port=9222` 实测（1440 桌面、DPR 1.3875、已登录状态）：
  - 截图见 `apps/web/scripts/_tmp_electron_top.png`（验证后清理）：**最顶部直接是网页内 TopBar**（收起侧边栏 / 文件 / 编辑 / 视图 / 帮助 / 品牌 / − / □ / ×），无 Electron 原生标题栏；
  - `window.outerHeight - innerHeight = 7`、`outerWidth - innerWidth = 13`（仅无边框阴影/边框；有原生标题栏时会多约 31–40px 标题栏高度）；
  - `window.idcaDesktop` 存在且暴露 `minimize/toggleMaximize/isMaximized/close/onMaximizedChange`；`header` 的 `-webkit-app-region` 计算值为 `drag`；顶栏按钮（aria-label）包含 `最小化窗口`、`最大化窗口`、`关闭程序`；
  - 点击最大化：`innerWidth/Height = 1322×736 → 1384×736`，按钮 label 变为 `还原窗口`；点击还原回到 `1322×736`，label 恢复 `最大化窗口`；
  - 点击顶栏 ×：`t=120ms` 时 `html[data-program-closing]=true` 且 `.app-closing-dot` 存在；约 0.64s 后 CDP 端口关闭、所有 Electron 进程退出（`window.idcaDesktop.close()` 生效）；自定义关闭动画在桌面版继续可用；
  - 重启（无调试端口的正常启动）后窗口正常打开，用户可继续使用。
- 未自动化验证：拖拽移动窗口（依赖 `-webkit-app-region: drag`，按钮已确认 `no-drag` 时可点击）、最小化按钮点击（与最大化/关闭同一 preload/IPC 通道）；未处理 Alt+F4 / 任务栏关闭等系统级关闭的动画。
- `python scripts/check_changelog.py --mode all`：通过（见提交前校验）。
- 纯桌面壳/前端改动，无后端/数据库/接口/迁移改动。

## 4. 影响范围

`desktop/main.cjs`、新增 `desktop/preload.cjs`、`apps/web/src/components/TopBar.tsx`、`apps/web/src/components/AppSplash.tsx`、`apps/web/src/lib/programLifecycle.ts`、`apps/web/src/app/globals.css`、`README.md`、docs/版本号。

## 5. 兼容与限制

- Windows 下 `frame:false` + 默认 `thickFrame`：仍可从窗口边缘拖拽缩放；不再有系统标题栏/系统最小化最大化关闭浮层，由顶栏按钮代替。`Win+↑/↓` 等系统贴靠快捷键依 Electron/系统行为为准。
- 若未安装 Electron 回落到 Edge/Chrome `--app` 窗口，浏览器自带的标题栏/窗口按钮无法由页面移除，仍会可见；此时 TopBar 不显示最小化/最大化（没有 `idcaDesktop`）。
- 直接使用 Alt+F4、任务栏关闭、系统托盘退出不会触发应用内关闭动画；应用内 × / 文件→退出程序仍触发。
- 仅 Windows 做了实机 Electron 验证；macOS/Linux 的 Electron 无边框行为未实测（自定义按钮会显示在右侧）。

## 6. 回滚方案

`git revert <本次提交>`：`desktop/main.cjs` 去掉 `frame:false`、`preload` 与 IPC；删除 `desktop/preload.cjs`；`TopBar.tsx` 移除桌面窗口按钮/detect effect 与 `app-drag-region`；`programLifecycle.ts` 去掉 `IdcaDesktopBridge`；`AppSplash.tsx` 恢复 `window.close()`；`globals.css` 去掉 drag CSS；README/docs/版本回退。回滚后回到 CR-399 的「Electron 原生白色标题栏」方案。

## 7. 遗留与下一步

- 若需要真正的系统级关闭拦截（Alt+F4/任务栏也能播关闭动画），可在主进程 `win.on("close")` 中 `preventDefault()` 后通知渲染进程播动画再关闭；本轮按用户反馈只处理顶部栏去留与窗口控制。
- 如需 Windows 11 Snap Layouts（悬停最大化按钮弹出贴靠布局），需要 Electron 的 `titleBarOverlay` / 自定义 snap 支持，目前自定义按钮不提供 Snap Layouts 浮层。
- 桌面版仍为本机 Python venv + Node/Next 服务壳，未做成独立安装包；Electron 壳资源在 `desktop/node_modules`，不入库。
- 关窗后后台 API/Web 开发服务仍会运行（本轮未改启动器生命周期）；可在后续做桌面退出时托管子服务。
