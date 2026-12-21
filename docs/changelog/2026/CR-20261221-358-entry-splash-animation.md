# CR-20261221-358 · 进入程序开屏画面（等待加载期间的全屏动画）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261221-358 |
| 项目版本 | v0.291.1 → v0.291.2 |
| 变更类型 | feat（前端：进入页面 / 程序的等待画面） |
| 日期 | 2026-12-21 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | 用户反馈：增加一个进入页面的动画，即等待进入程序期间的画面 |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容（`apps/web`）

- **新增 `src/components/AppSplash.tsx`**：全屏开屏画面——`--paper` 底色，居中终端标记（灰圆环 + 旋转弧 + 提示符）+ `IDCA` 字标 +「正在进入工作台…」；`aria-hidden` 不干扰读屏。
  - 阶段：`visible` →（约 520ms）`leaving`（300ms 透明度/可见性过渡）→ `done` 卸载；
  - `prefers-reduced-motion: reduce` 时关闭浮动/旋转动画，仅约 120ms 停留后淡出。
- **`src/app/layout.tsx`**：RootLayout `<body>` 内挂载 `<AppSplash />`，覆盖所有页面入口（登录页、对话页、各业务页）；作为客户端组件随 SSR 首屏输出，等待 JS 水合 / 编译期间立即可见。
- **`src/app/globals.css`**：新增 `.app-splash` / `.app-splash-leaving` / `.app-splash-mark` / `.app-splash-arc` 与 `splash-spin` / `splash-float` 关键帧，`prefers-reduced-motion` 下禁用动画。

## 2. 影响范围

仅 `apps/web`（layout、globals.css、新增组件）。无后端、接口、迁移改动。

## 3. 验证方式与结果

- `npx tsc --noEmit` 通过；
- 实机（本地 next dev）：
  - 页面 SSR HTML 含 `app-splash` 节点（`fetch('/')` 命中），首屏文本出现「IDCA / 正在进入工作台…」；
  - 水合后 `document.querySelector('.app-splash')` 由存在变为 `null`（约 0.9s 内完成淡出卸载）；对话页 / 账号页加载后 splash 均已消失；
  - `prefers-reduced-motion` 下动画为 none（CSS 媒体查询规则已写入；未做系统级「减少动态效果」模拟）；
  - 控制台无报错；375 / 1440 视口无横向溢出。

## 4. 回滚方案

revert 本 CR（移除 AppSplash 挂载与样式）。

## 5. 遗留与下一步

- 开屏为固定时长（~0.9s 含淡出），不感知实际数据加载进度；后续如需「加载完成才关闭」可按路由 / 鉴权状态接管；
- DESIGN.md 既有「不做入场动效」的约束按用户本次明确要求开此例外（开屏仅此一处，且尊重 reduced-motion）。

## 6. 决策记录

- 挂在 RootLayout 而不是某个页面：登录页与各业务页进入时都有等待画面，客户端组件 SSR 直出首帧；
- 固定短暂停留后自动淡出：避免每次切页都长时间遮挡，同时覆盖首屏编译 / 水合的等待窗口；
- `aria-hidden` + `pointer-events` 覆盖（全屏层）→ 期间点击不会误触底层，卸载后恢复。