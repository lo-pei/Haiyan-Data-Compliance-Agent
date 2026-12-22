# CR-20261222-396 · 开启程序播放 V3 浪花字符动画；关闭程序整页凝缩黑点 + 闪光；其他情境不播动画

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-396 |
| 项目版本 | v0.305.1 → v0.305.2 |
| 变更类型 | feat（程序级开屏/关闭动效）；fix（旧开屏退场动画不再用于开启） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | CR-358（原开屏）、CR-365（黑球凝缩+闪光；此前误用于开屏退场）、CR-386（侧栏动效）；用户要求：将 `C:\Users\lenovo\OneDrive\Desktop\V3 浪花字符动画页.html` 作为开启程序的加载动画；把「收缩为黑点」作为关闭程序的动画；其他情境不播任何动画 |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容

### 1.1 开启程序：V3 浪花字符动画

- 将用户提供的 `V3 浪花字符动画页.html` 原样复制为 `apps/web/public/splash-wave.html`（7444 字节；9s 字符网格、V3 浪花/盾牌/对勾、末尾转蓝；未改其脚本）。
- `AppSplash.tsx` 重写：初始阶段 `boot` 渲染全屏 `.app-boot-splash`（z-index:100、`#05070a` 底、iframe 指向 `/splash-wave.html`，`aria-hidden`、不可聚焦），**完整播放 9000ms**（对应 HTML `DURATION=9.0`）后直接卸载，不再播放旧 logo/凝缩/闪光退场。
- reduced-motion 下不显示动效（CSS 隐藏 iframe；240ms 后结束 boot 阶段）。
- 删除旧 `.app-splash` 开屏/内容/浮动/旋转/condense/flash CSS；`.rise`（登录页既有）与侧栏过渡等其他 UI 动效不在本轮范围。

### 1.2 关闭程序：整页凝缩黑点 + 闪光

- `layout.tsx` 用 `<div id="idca-page-root">` 包裹真实页面（`min-height:100dvh; background:var(--paper)`）；`AppSplash` 触发关闭时给 `html` 加 `data-program-closing="true"`：
  - `.app-closing-dot`：68px 黑圆浮层（380ms 内由透明/0.35 → 1）；
  - `#idca-page-root`：`program-page-condense` 380ms（`scale 1→0.012`、`border-radius 0→50%`、`filter brightness(1)→0`），整页（实际 DOM：侧栏/页面/弹层）向中心收缩压暗成一个点，背景 `--paper` 留在外面；
  - 380ms 时切换 `flash` 阶段：`.app-closing-flash::before` 96px 白色径向闪光，`program-flash` 260ms（scale .4→1.15→2.4、opacity 0→1→0）；同时继续显示黑点；
  - 640ms 后移除 `data-program-closing`，显示静态 `.app-closed-screen`（`#050505` 背景 +「IDCA 已关闭 / 可关闭此标签页」），调用 `window.close()`；若浏览器阻止脚本关闭窗口，则停留在静态关闭页（无动画）。
- `lib/programLifecycle.ts` 新增 `CLOSE_PROGRAM_EVENT` / `requestProgramClose()`；只有显式「关闭程序」入口触发事件：
  - 顶栏「文件」菜单新增 **退出程序**（在「退出登录」之后）；
  - 顶栏最右新增 `aria-label="关闭程序"` 的 × 按钮；
  - 移动端菜单新增「关闭程序」；
  - 「退出登录」仍只做原登出流程，不播关闭动画；路由切换/侧栏跳转/刷新后的普通交互均不播开屏或退场动画（刷新=重新开启程序，会播浪花开屏）。

### 1.3 其他情境

- `.app-boot-splash` 只在 `AppSplash` 初始 `boot` 阶段存在；卸载后不再出现；
- `.app-closing-dot/.app-closing-flash` 只在 `closing/flash` 阶段存在；`closed` 后为静态页；
- 浏览器自身标签页右上角的关闭按钮无法被网页拦截/延迟，因此无法在那里播放自定义关闭动画；关闭动画绑定在应用内「退出程序」入口（菜单 / 顶栏 × / 移动菜单）。

## 2. 验证方式与结果

- `npx tsc --noEmit` 通过；`check_changelog` 通过。
- Headless Chrome（1440×900，真实登录）：
  - 打开 `/`：`.app-boot-splash` 存在、iframe src=`/splash-wave.html`、iframe 内 canvas 已加载、背景 `rgb(5,7,10)`；无旧 `.app-splash`；domcontentloaded 后约 9.72s 遮罩卸载（计时器 9s + hydration 启动延迟），期间截图与 V3 浪花一致；
  - 路由点击侧栏 `/plugins`：无 `.app-boot-splash`、`.app-closing-dot`、`.app-closed-screen`，`#idca-page-root` animationName=`none`；
  - 文件菜单项确认包含 `退出登录`、`退出程序`；顶栏关闭按钮存在；
  - 点击「退出程序」时间线（ms）：65 attr=true/anim=program-page-condense、宽 1430；194 宽 1263/filter .876；316 宽 807/dot=0.08；440 宽 17/filter brightness(0)/flash=true；668 attr 清除/closed=true/window.close 调用 1 次；关闭页文本「IDCA 已关闭 可关闭此标签页」，无动画；
  - 验证时用 `window.close` 计数桩以免 headless 直接关页；真实浏览器阻止脚本关闭时停在静态关闭页。
- 截图确认：开屏为浪花字符；关闭中间帧整页缩小、中心黑点；关闭页静态黑底。

## 3. 影响范围

`apps/web/src/components/AppSplash.tsx`、`src/lib/programLifecycle.ts`（新增）、`src/app/layout.tsx`、`src/app/globals.css`、`src/components/TopBar.tsx`、`src/components/AppShell.tsx`；`public/splash-wave.html`（新增）；docs/版本号。
本提交还带有并行会话已写入的 CR-395 文档/索引（侧栏拖拽调宽实现由并行进度另行落地）。

## 4. 回滚方案

`git revert <本次提交>`：删除 `public/splash-wave.html`、`programLifecycle.ts`；还原 `AppSplash.tsx` 为 CR-365 版本（需按 git 历史取回）；还原 layout 无 wrapper、globals 旧开屏 CSS、TopBar/AppShell 关闭入口；同步版本号/changelog。

## 5. 遗留与下一步

- 浏览器标签页/窗口的右上关闭按钮无法拦截；若需要关闭浏览器也能播放，需要桌面壳（Electron/Tauri 等）或由外部启动器配合。
- 开屏固定 9000ms（参考 HTML 的 `DURATION`）；若觉得等待过长，可只调 `AppSplash.tsx` 的 `BOOT_MS`，或由产品决定是否随加载完成提前结束。
- 关闭后 `window.close()` 在普通浏览器 tab 通常被阻止，停留静态「IDCA 已关闭」页；在脚本打开的窗口/桌面壳中可真正关闭。
- 纯前端改动，未改后端/迁移；全量 pytest 未重跑（此前 44 项 + 4 项 + 10 项相关测试通过）。
