# CR-20261222-397 · 账号菜单功能并入账号设置 + V5 像素浪花启动动画 + 桌面软件版试用启动器

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-397 |
| 项目版本 | v0.305.2 → v0.306.0 |
| 变更类型 | feat（账号设置整合 / 启动动画 V5 / Windows 桌面试用启动器） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端 / 桌面体验） |
| 关联里程碑 | M1 内测 · 体验与分发 |
| 关联 CR | CR-332/357（账号设置与管理中心）、CR-364（个性化配色）、CR-384/390（偏好设置 / 设置中心）、CR-396（程序开屏浪花 / 关闭凝缩） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户本轮提出三件事：

1. 附账号下拉菜单截图（偏好设置 / 用户管理 / 平台设置 / 开放接口 / 个性化），要求「把这几个功能都融入账号设置」；
2. 提供 `V5 像素浪花动画页.html` 作为新的启动动画；
3. 「另外我要试用软件版」。

## 2. 变更内容

### 2.1 账号菜单功能并入账号设置

- **账号下拉菜单收拢**（`AppShell.tsx`）：`AccountMenu` 只保留「账号设置」与「退出登录」；移除偏好设置 / 用户管理 / 平台设置 / 开放接口 / 个性化五个条目与对应 `onOpenPersonalize` / `canManage` / `canOpenApi` props，删除 `personalizeOpen` 状态、`PersonalizeModal` import / 渲染及不再使用的 `canManage` / `canOpenApi` / `OPEN_API_ROLES`。移动菜单中的独立「偏好设置」链接也移除。
- **账号设置新增「更多设置」分区**（`AccountSettings.tsx`）：
  - `ACCOUNT_TABS` 增加 `{ id: "more", label: "更多设置" }`（在「助手偏好」与「隐私政策」之间），`activeSection` 对应 `moreSection`；
  - 分区内包含（都位于账号设置内，登录态 / 角色仍然控制可见性）：
    - **偏好设置**卡片 → `/preferences`（主题 / 强调色、字号、链接方式、工具内容注入防护）；
    - **个性化**：内联渲染 `PersonalizeSettings`（文档库文件类型配色，改色即时保存本机）；
    - **管理中心**（仅 `canManage` / `canOpenApi` 显示）：用户管理 `/users`、平台设置 `/settings`、开放接口 `/open-api` 三张入口卡片；
  - 移除旧的在卡片外单独展示的 `adminSection`（避免重复）；`AccountSettings` 新增可选 `onNavigate` 回调，AppShell 模态传入 `() => setAccountModalOpen(false)`，点击偏好设置 / 管理员入口时先关闭账号设置弹窗再跳转；`/account` 页面模式不传则正常导航。
- **个性化组件拆分**（`PersonalizeModal.tsx`）：导出内联 `PersonalizeSettings({ showTitle })`（配色列表、即时保存提示、恢复默认）；默认导出的 `PersonalizeModal` 保留为可选弹窗外壳（使用内联组件，`showTitle=false`），AppShell 不再引用。

### 2.2 新启动动画 V5 像素浪花（5s）

- 用用户提供的 `C:\Users\lenovo\OneDrive\Desktop\V5 像素浪花动画页.html` **原样替换** `apps/web/public/splash-wave.html`（8,220 bytes，`DURATION=5.0`，`PITCH=5.0, DOT=2.6`，像素点阵 + 浪花泡沫 + 盾牌/对勾 + 结尾冲白渐隐）。
- `AppSplash.tsx`：`BOOT_MS` 由 9000 → **5000**（匹配 V5 的 5s 时长）；注释改为「V5 像素浪花动画，完整 5s」；iframe 路径仍 `/splash-wave.html`。
- `globals.css` 开屏注释更新为 V5。原有 reduced-motion（240ms）、关闭程序凝缩黑点 / 闪光、`data-program-closing` 逻辑不变。

### 2.3 桌面软件版试用启动器（Windows，本机应用窗口）

- 新增 `scripts/launch_desktop.ps1`：
  1. 用 `System.Net.Sockets.TcpClient` 检测 127.0.0.1:8000 / 3000 是否监听（避免 Next dev 首次编译响应慢导致重复启动）；未监听才分别启动 `.venv\Scripts\python.exe -m uvicorn idca.api.main:app --port 8000` 与 `cmd /c npm run dev`（工作目录 `apps/web`，均隐藏窗口）；
  2. 等待 `/healthz`（最长 90s）与前端首页（最长 150s）可用；
  3. 按 Edge → Chrome 顺序查找可用浏览器，以 **app 模式**打开 `http://127.0.0.1:3000`：`--app=... --window-size=1320,900 --user-data-dir=%LOCALAPPDATA%\IDCA\desktop-profile --no-first-run --no-default-browser-check`；
  4. 日志写入 `var/desktop-launch.log`，失败返回非 0 并打印原因。
- 根目录新增 `IDCA 软件版.cmd`：双击调用上述 PowerShell 脚本；失败时 pause。
- `README.md` 新增 §5.1.1 桌面软件版试用说明，明确这是**本机浏览器 app 模式独立窗口**，不是离线 `.exe` 安装包（仍依赖本地 venv / Node 依赖；已有 8000 / 3000 服务会复用；后续若要正式安装包需评估 Electron / Tauri）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `AppShell.tsx`（菜单收拢 / 移除个性化状态）、`AccountSettings.tsx`（更多设置 tab）、`PersonalizeModal.tsx`（拆分内联）、`AppSplash.tsx`（5s）、`globals.css`（注释）、`README.md`、新增 `scripts/launch_desktop.ps1`、`IDCA 软件版.cmd`、替换 `public/splash-wave.html` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 启动器复用现有 `.env`；未新增配置 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无（桌面试用脚本仅本机 Windows 试用） |
| 权限/安全 | 否 | 管理入口可见性仍按原 `canManage` / `canOpenApi`；账号设置与偏好设置权限不变 |
| 打包 | 否 | 未做离线安装包；仅为 app 模式启动器 |

## 4. 兼容性与迁移

- 无迁移 / 无 API 变更 / 无既有账号设置 API 变化。
- 偏好设置入口改到「账号设置 → 更多设置」；TopBar 帮助菜单「偏好设置」仍在（快捷方式）。（账号菜单 / 移动菜单不再单独列出。）
- 新的 V5 动画时长 5s，AppSplash 等待 5000ms 后卸载；动画仍通过 iframe 独立运行，CSS 变量不影响其 canvas。
- 桌面启动器仅 Windows PowerShell / Edge 或 Chrome；无 Edge/Chrome 时会提示用浏览器打开（退出码 1），不会自动安装浏览器。若应用服务尚未启动，首开需等待前端编译（最多 150s）。
- macOS / Linux 未提供启动器；README 仍以 web 启动方式为准。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过（账号设置 / 启动动画变更后复验）。
- 启动器实测：执行 `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\launch_desktop.ps1` → exit 0；`var/desktop-launch.log` 记录 `API server already running` / `Starting web dev server...` / `Opening app window with ...msedge.exe` / `Done.`；`Get-Process msedge` 出现新进程；`http://127.0.0.1:3000`、`http://127.0.0.1:8000/healthz` 均 200。随后补充 `Test-Port` 监听判断（避免 Next dev 首次编译响应慢时重复起 dev server），已重新通过 tsc / 脚本解析检查（未再次拉起新窗口）。
- `python scripts/check_changelog.py --mode all`：通过；`scripts/launch_desktop.ps1` 通过 PowerShell 语法解析检查。
- 本次无后端 / 模型 / 数据改动；最近一次后端全量回归 **927 passed, 6 skipped**（CR-387 收尾），未重跑。
- 未做浏览器自动化截图验收（V5 动画实际观感 / 5s 时序 / Edge app 窗口居中由用户目测验收）；未做真实 `.exe` 打包测试。

## 6. 回滚方案

`git revert <本次提交>`；手改：

1. 账号设置：恢复 `AppShell.tsx` 中 AccountMenu 的五个条目与 `onOpenPersonalize` / `canManage` / `canOpenApi` props、`personalizeOpen` 状态、`PersonalizeModal` import 与渲染、移动菜单偏好设置链接；恢复 `AccountSettings.tsx` 的 `adminSection` 卡片与 `APP` 无 `more` tab，去掉 `PersonalizeSettings` import 与 `onNavigate`；恢复 `PersonalizeModal.tsx` 旧文件；
2. 启动动画：把 `apps/web/public/splash-wave.html` 恢复为旧 V3 版本，`AppSplash.tsx` 的 `BOOT_MS` 改回 9000、注释改回 V3 9s，`globals.css` 注释恢复；
3. 桌面启动器：删除 `scripts/launch_desktop.ps1`、`IDCA 软件版.cmd`，移除 README §5.1.1。

## 7. 遗留与下一步

- 真实可分发的桌面安装包（Electron / Tauri / PyWebView + 打包）尚未实现；当前「软件版」是 Edge/Chrome app 模式独立窗口启动器，依赖本机 Python venv 与 Node，且非离线安装。
- 启动器没有托盘 / 自动更新 / 退出时关闭后台服务 / 应用图标；`关闭程序` 仅浏览器 `window.close()`（Edge app 窗口可关，但后台 API/Next 服务仍运行）。
- 账号设置「更多设置」里的偏好设置仍是跳转 `/preferences` 的卡片（未把整个偏好设置表单内联进账号设置）；用户管理 / 平台设置 / 开放接口是跳转入口，不是内嵌页面；个性化已内联。
- 未清理 `PersonalizeModal` 默认导出（保留供潜在复用，当前已无调用点）；后续可删或用于「外观」快捷入口。
- 顶部帮助菜单的「偏好设置」快捷入口仍在（用户截图的账号下拉菜单已移除这五项）。
- 现有 `backend` 服务需要重启才能加载本轮前的后端最新代码（本轮全部为前端 / 启动器，无后端改动）。

## 8. 决策记录

- **菜单收拢到「更多设置」tab**：保留偏好设置 / 个性化 / 管理员入口的发现性与角色可见性，同时账号下拉只留一个账号设置入口；避免在根菜单重复。
- **个性化拆出内联 `PersonalizeSettings`**：无需在账号设置内再开叠层弹窗；保留 `PersonalizeModal` 兼容导出。
- **V5 原样替换 + BOOT_MS 5s**：用户提供文件即权威实现；不改动画代码，仅按时长同步 iframe 卸载时机。
- **软件版先用 Edge/Chrome app 模式启动器**：在不引入 Electron 庞大依赖 / 打包流程的前提下提供可双击的独立应用窗口供试用；README 明确其边界，后续再评估真正安装包。
