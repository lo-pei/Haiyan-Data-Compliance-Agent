# CR-20261223-413 · 登录页 / 顶栏窗口按钮改为 SSR + preload 标记即时显示（修复最大化/最小化/关闭消失）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-413 |
| 项目版本 | v0.317.0 → v0.317.1 |
| 变更类型 | fix（Electron 无边框窗口按钮首屏可见性） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 桌面壳） |
| 关联里程碑 | M1 内测 · 桌面壳窗口控制 |
| 关联 CR | CR-401（frame:false + preload 自定义窗口按钮）、CR-403/404（登录页 / 紧凑窗口）、CR-406（按钮 h-7→h-6） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户附登录页截图：右上角的最小化 / 最大化 / 关闭按钮不见了。

检查代码：
- `login/page.tsx` 仍渲染 `<DesktopWindowControls onClose={requestProgramClose} />`；
- `DesktopWindowControls.tsx` 与 `TopBar.tsx` 的窗口按钮都先判断 `isDesktopWindow`（`useState(false)`，在 `useEffect` 中检测 `window.idcaDesktop` 后才 `setIsDesktopWindow(true)`）；
- 客户端组件首屏 SSR 输出时 `isDesktopWindow=false`，所以 **初始 HTML 不含窗口按钮**；只有在 React 水合并且 effect 执行后才插入按钮。Next dev 冷启动 / JS chunk 还在编译时，登录页（服务端 HTML）已经可见，右上角没有按钮，形成“又没了”的现象。
- 另确认若用普通浏览器 / Edge fallback 打开页面，本来就没有 Electron bridge，自定义窗口按钮不应出现。

## 2. 变更内容

### 2.1 preload 标记（`desktop/preload.cjs`）

- 新增 `markElectronWindow()`：把 `document.documentElement.dataset.idcaElectron = "true"`；
- preload 在 `document.readyState === "loading"` 时监听 `DOMContentLoaded` 执行，否则立即执行；
- 仍在同一 preload 通过 contextBridge 暴露 `idcaDesktop`（minimize / toggleMaximize / isMaximized / close / onMaximizedChange），行为不变。
- 因为 preload 在页面脚本前运行，Electron 中 `html[data-idca-electron="true"]` 在首屏后立刻存在，无需等待 React 水合即可通过 CSS 显示按钮；普通浏览器不会得到该标记。

### 2.2 按钮无条件渲染 + CSS 控制（`DesktopWindowControls.tsx`、`TopBar.tsx`、`globals.css`）

- `DesktopWindowControls.tsx`：
  - 移除 `isDesktopWindow` state 与 `if (!isDesktopWindow) return null` 门控；
  - 始终返回 `<div className="electron-window-controls flex items-center gap-0.5">`；
  - `useEffect` 若检测到 `window.idcaDesktop` 仍幂等地写入 `data-idca-electron="true"`（防止标记事件稍晚），并保持 isMaximized 查询 / 订阅。
- `TopBar.tsx`：
  - 移除 `isDesktopWindow` state 与最小化/最大化按钮的 `{isDesktopWindow ? ... : null}` 条件；
  - 将最小化、最大化按钮放进 `<div className="electron-window-controls items-center gap-0.5">`（保持原按钮、样式、事件不变）；关闭程序按钮保持原样始终渲染。
  - `useEffect` 保留 isMaximized 状态 / `onMaximizedChange` 订阅；检测到 bridge 时同步写入标记。
- `globals.css`：
  ```css
  .electron-window-controls { display: none !important; }
  html[data-idca-electron="true"] .electron-window-controls { display: flex !important; }
  ```
  - GPU/浏览器模式：无 marker → 自定义按钮隐藏；
  - Electron：preload marker → 按钮从首屏（SSR HTML 已包含）立刻显示，无需等待 useState/effect。
- 副作用：普通浏览器（含 Edge/Chrome fallback）下登录页右上角与其他页面仍不显示自定义最小化/最大化；这符合设计，因为浏览器无法绑定 Electron 窗口控制。TopBar 的「关闭程序」按钮在普通浏览器仍保留（原行为）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 桌面壳 | 是 | `desktop/preload.cjs` 增加 DOM marker，仍仅在 Electron 注入 |
| 前端 | 是 | `DesktopWindowControls.tsx`、`TopBar.tsx` 移除状态门控 + `.electron-window-controls` 容器；`globals.css` 两条可见性规则 |
| 正常页面 | 是（仅显示时机） | TopBar 最小化/最大化按钮现在 SSR 输出、CSS 控制显隐；关闭按钮不变；交互事件 / 最大化状态不变 |
| 业务 API / 数据 / 迁移 | 否 | 无 |
| 安全 | 否（保持） | contextBridge 暴露内容不变；仅在 preload 标记 DOM 属性 |

## 4. 兼容性与迁移

- 无迁移。已有 Electron 安装将直接加载新 preload / 页面；旧窗口需重启软件版才会加载新 preload（Next dev 页面更新会自动水合，但 marker 需新 preload）。
- 如果 Electron 的 preload 加载失败（极端情况），没有 marker，按钮仍会隐藏；这与“没有 bridge 就无法控制窗口”一致。
- 若在浏览器打开应用，自定义窗口按钮仍隐藏，需要使用桌面启动器（海晏.cmd / 桌面快捷方式）获得无边框窗口控制。
- TopBar 与 DesktopWindowControls 仍使用相同的 h-6 w-6 样式、aria-label（最小化窗口/最大化窗口/还原窗口/关闭程序）与事件；可访问性名称不变。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过；`python scripts/check_changelog.py --mode all`：待收尾执行。
- 当前 Electron（debug port）验证：
  - `window.idcaDesktop` 存在（keys: minimize/toggleMaximize/isMaximized/close/onMaximizedChange）；
  - `document.documentElement.dataset.idcaElectron === "true"`；
  - 页面 `.electron-window-controls` computed display = `flex`，按钮 aria-label = `最小化窗口` / `最大化窗口`（其余页面含关闭按钮）。
- **SSR 首屏验证**：`GET http://127.0.0.1:3000/login` HTML 长度 17892，包含 `electron-window-controls`、`最小化窗口`、`关闭程序` 字样（不再依赖客户端水合才出现）。
- 浏览器模式（无 marker）下 CSS 将 `.electron-window-controls` 隐藏；未单独用浏览器截图验证（规则简单确定）。
- 未点击实际最小化/最大化/关闭按钮测试（事件与 CR-401 相同；debug 会话中曾通过 bridge 验证过 isMaximized 状态）。

## 6. 回滚方案

`git revert <本次提交>`；或手动：删除 preload 的 marker、移除 CSS 两条规则、恢复 DesktopWindowControls / TopBar 的 `isDesktopWindow` 门控与条件渲染。

## 7. 遗留与下一步

- 根因是按钮此前只在客户端 effect 后渲染；如果用户确实是在普通浏览器里打开（不是 Electron），仍不会看到自定义按钮（浏览器本身有标题栏/最大化按钮）。诊断时可通过 `window.idcaDesktop` / `html[data-idca-electron]` 判断。
- preload marker 若在 DOM 尚未创建时走 DOMContentLoaded，首帧理论仍有极短空窗；当前 React SSR 已输出按钮，DOMContentLoaded 通常与 CSS/首屏同步完成，实际观感已修复。
- 其他可能依赖 `isDesktopWindow` effect 的地方已全部检查（TopBar / DesktopWindowControls）；如有新窗口按钮组件应复用 `.electron-window-controls`。

## 8. 决策记录

- **不用同步 `useState(() => Boolean(window.idcaDesktop))`**：会导致 SSR/hydration 不一致；改为 preload 写 DOM 属性 + 始终渲染 + CSS 显隐，既首屏可见又避免 hydration mismatch。
- **普通浏览器继续隐藏**：不伪装成 Electron 窗口控制；顶栏关闭程序按钮保持原样。
- **保留 isMaximized 的 useEffect**：最大化图标状态仍需要 bridge 查询/订阅；仅把按钮的显隐逻辑从 React 状态改为 CSS 标记。
