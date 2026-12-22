# CR-20261222-399 · 软件版窗口边框改白色系（Electron 原生窗口 + DWM 标题栏配色 + theme-color / manifest）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-399 |
| 项目版本 | v0.306.1 → v0.307.0 |
| 变更类型 | feat/fix（桌面窗口体验：白色系标题栏 / 边框 + Electron 原生壳） |
| 日期 | 2026-12-22 |
| 责任人 | A（桌面体验 / 前端） |
| 关联里程碑 | M1 内测 · 软件版试用 |
| 关联 CR | CR-397（账号设置整合 / V5 动画 / Edge app 模式启动器）、CR-384（主题）、CR-390（浮层紧凑化） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户试用 CR-397 的「软件版」后截图（1510×120）：Edge app 窗口顶部标题栏为系统强调色浅蓝（`IDCA · 智能数据合规`），与页面白色系不协调；要求「边框采用同样的颜色，白色系」。

根因：Windows 上 Edge/Chrome 的 `--app` 窗口标题栏使用系统强调色，网页 `theme-color` / manifest 对 `--app` 合成窗口不生效；Chromium 自绘标题栏也不响应 `DwmSetWindowAttribute(DWMWA_CAPTION_COLOR)`（实测 DWM 返回 0 但标题栏仍为浅蓝）。

## 2. 变更内容

### 2.1 Electron 原生桌面壳（新 `desktop/`）

- `desktop/package.json`：`idca-desktop`，`main: main.cjs`，`devDependencies.electron ^45.8.2`（`package-lock.json` 一并新增；`node_modules/` 已被 .gitignore 忽略）。
- `desktop/main.cjs`：最小 Electron 壳：
  - `BrowserWindow` 1320×900、minWidth 1024 / minHeight 680、`title: "IDCA · 智能数据合规"`、`backgroundColor: "#f7f6f4"`、`autoHideMenuBar: true`、`show: false` + `ready-to-show` 再显示；
  - `webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true }`；
  - 加载 `IDCA_DESKTOP_URL`（默认 `http://127.0.0.1:3000`）；`did-fail-load` 1.5s 后重试（应对 Next dev 首次编译）；
  - `setWindowOpenHandler`：外部 http(s) 用系统浏览器打开并 deny 新窗；
  - window-all-closed 退出（macOS 除外）；activate 无窗时重建。
- Electron 使用系统原生窗口框（非 Chromium 自绘）；Windows 11 下 `DwmSetWindowAttribute` 可实际改变标题栏 / 边框颜色（实测成功）。

### 2.2 启动器更新（`scripts/launch_desktop.ps1`）

- 等待 API/Web 就绪后：若存在 `desktop\node_modules\electron\dist\electron.exe`，优先启动 Electron：
  - 启动前 `Remove-Item Env:\ELECTRON_RUN_AS_NODE`（部分开发/harness 环境继承 `ELECTRON_RUN_AS_NODE=1`，否则 Electron 会以 Node 模式运行并报 `app` undefined；普通双击无此变量）；
  - `Start-Process electron.exe` 的 app 路径参数加引号（路径含空格 / 中文，如 `D:\A项目\Intelligent Data Compliance Agent (IDCA)\desktop`）。
- 未安装 Electron 时回落到 Edge / Chrome `--app`（保持 CR-397 行为；但标题栏仍为系统强调色）。
- 新增 `Set-AppWindowWhite`（PowerShell Add-Type `IdcaDwmWindow`）：
  - 20s 内查找进程 `MainWindowTitle -like '*IDCA*'` 的顶层窗口；
  - `DwmSetWindowAttribute`：`DWMWA_CAPTION_COLOR=35` `#F7F6F4`（COLORREF 0x00F4F6F7）、`DWMWA_BORDER_COLOR=34` 同色、`DWMWA_TEXT_COLOR=36` `#141B24`；
  - 返回值写入 `var/desktop-launch.log`（0 成功）；找不到窗口时记 skipped。
- 保留 `Test-Port` 监听探测、后台按需启动 API/Web、日志等 CR-397 行为。

### 2.3 页面主题信号（辅助）

- `apps/web/src/app/layout.tsx`：`viewport.themeColor = "#f7f6f4"`；`metadata.manifest = "/manifest.webmanifest"`。
- 新增 `apps/web/public/manifest.webmanifest`：name `IDCA · 智能数据合规` / short_name `IDCA` / start_url `/` / display `standalone` / background_color `#f5f7f9` / theme_color `#f7f6f4`。
- `README.md` §5.1.1 更新：优先 Electron（首次需 `desktop/` 下 `npm install`，Electron 二进制未自动下载时 `node node_modules/electron/install.js`），说明白色标题栏由启动器设置；未安装时回落 Edge/Chrome app 模式；仍非离线安装包。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `desktop/main.cjs` / `package.json` / `package-lock.json`；改 `scripts/launch_desktop.ps1`、`apps/web/src/app/layout.tsx`、`apps/web/public/manifest.webmanifest`、`README.md` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 可选 `IDCA_DESKTOP_URL`（默认 3000）；启动器会清理子进程的 `ELECTRON_RUN_AS_NODE` |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无；desktop 仅本机壳 |
| 权限/安全 | 是（桌面壳配置） | BrowserWindow `contextIsolation:true` / `nodeIntegration:false` / `sandbox:true`；外部链接交系统浏览器，不内嵌 |
| 依赖 | 是 | `desktop/` 新增 Electron 45.8.2（本地已安装 `desktop/node_modules`；.gitignore 忽略；package-lock 已记录） |

## 4. 兼容性与迁移

- 无迁移 / 无接口变更。现有 `IDCA 软件版.cmd` / 桌面快捷方式仍指向同一启动器；重开即走 Electron。
- 首次/新机器需要 `cd desktop && npm install`，必要时 `node node_modules/electron/install.js` 下载二进制；否则回落到 Edge/Chrome app 模式（标题栏仍系统强调色）。
- `viewport.themeColor` 与 manifest 对浏览器 / 安装 PWA 可提供主题信号；对 `--app` 合成窗口无强制作用。
- DWM 标题栏设置了固定浅色；若用户切到深色主题，标题栏仍为白色系（用户要求白色系；非动态跟随）。
- 仅 Windows 启动器；macOS/Linux 上 Electron 壳本身可跨平台运行（启动脚本为 PowerShell / .cmd）。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过；`scripts/launch_desktop.ps1` PowerShell 语法解析通过。
- 实际安装 Electron：`desktop/` 下 `npm install`（13 packages）后，Electron 二进制未自动落盘，执行 `node node_modules/electron/install.js` 后 `desktop/node_modules/electron/dist/electron.exe` 存在（约 250MB）；依赖安装成功。
- 启动器实测：关闭此前 Edge app 窗口 → 运行 `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\launch_desktop.ps1` → exit 0；日志：`Opening Electron desktop window...` → `Window frame color result: 0x00000000` → `Done.`；窗口进程 `electron`，标题 `IDCA · 智能数据合规`。
- 标题栏验证：将 Electron 窗口置顶后用 `CopyFromScreen` 抓取顶部 90px，截图显示标题栏为白色系（不再浅蓝）、标题文字深色；DWM 返回 0。此前 Edge 窗口在同样 DWM 调用下仍为浅蓝，故改为 Electron 原生窗口。
- `python scripts/check_changelog.py --mode all`：通过。
- 本次无后端 / 数据 / Prompt 改动；最近一次后端全量回归 **927 passed, 6 skipped**（CR-387 收尾），未重跑。
- 未做打包（Electron Builder / Tauri）验收；未做 macOS/Linux 桌面壳测试。

## 6. 回滚方案

`git revert <本次提交>`；手改：

1. 删除 `desktop/`（含 node_modules 本地目录可保留或删除）、`apps/web/public/manifest.webmanifest`；恢复 `layout.tsx` 去掉 Viewport import / viewport export / manifest 字段（改为 CR-397 的 `metadata` 两字段）；
2. `scripts/launch_desktop.ps1` 去掉 `IdcaDwmWindow` Add-Type、`Set-AppWindowWhite`、Electron 分支与 `ELECTRON_RUN_AS_NODE` 清理，恢复 CR-397 的 Edge/Chrome 分支（标题栏会回到系统强调色）；
3. `README.md` §5.1.1 恢复 CR-397 描述。

## 7. 遗留与下一步

- 仍需本机 Python venv + Node / Next 服务；非离线安装包，未做 Electron Builder 打包 / 自动更新 / 托盘 / 退出时关闭后台服务。
- 标题栏固定白色系，不跟随深色主题；DWM 调用仅 Windows 11 生效（Windows 10 可能忽略 caption color）。
- Electron 本地安装体积约 250MB（node_modules 不入库）；克隆后需按 README 安装，否则回落 Edge app 模式。
- 启动器会临时移除 `ELECTRON_RUN_AS_NODE` 环境变量（仅脚本进程子进程），其他 harness 不受影响。
- 本次只做窗口标题栏颜色与壳；没有改动页面内 CSS 边框 / 主题色，也没有改 V5 启动动画逻辑。

## 8. 决策记录

- **改走 Electron 原生窗口**：实测 Edge app 模式 + `theme-color`/manifest/DWM 都不能把 Chromium 自绘标题栏变白；Electron 原生窗口的 DWM 标题栏能按 `DWMWA_CAPTION_COLOR` 着色，并保留系统窗口按钮。
- **启动器自动优先 Electron、不可用回落 Edge/Chrome**：保持现有快捷方式可用；用户无需改启动命令。
- **DWM 颜色用页面白色系 `#F7F6F4` + 深色文字 `#141B24`**：与侧栏白底、页面 light token 一致；固定浅色，不随系统深色切换。
- **theme-color / manifest 仍补齐**：为浏览器、PWA 安装等未来入口提供主题信号；不影响现有 web 运行。
