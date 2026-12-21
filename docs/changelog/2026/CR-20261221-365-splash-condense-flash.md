# CR-20261221-365 · 开屏退场动画：整页凝缩成黑色圆球 → 闪光消失

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261221-365 |
| 项目版本 | v0.291.8 → v0.291.9 |
| 变更类型 | feat（前端：进入程序开屏画面的退场动画） |
| 日期 | 2026-12-21 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | CR-358（AppSplash 开屏画面）；用户要求：关闭动画是整个页面凝缩成一个黑色的球，然后闪光消失 |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容（`apps/web`）

- **`src/components/AppSplash.tsx`**：阶段由 `visible → leaving(淡出) → done` 改为 `visible → condense → flash → done`：
  - visible 停留 420ms；condense 380ms；flash 260ms 后卸载；
  - `prefers-reduced-motion`：不做动画，180ms 后直接结束；
  - 内容包进 `.app-splash-content`；flash 阶段额外渲染全屏 `.app-splash-flash` 闪光层。
- **`src/app/globals.css`**：
  - `.app-splash-condense`（凝缩）：关键帧动画 inset `0 → calc(50% - 34px)`、`border-radius 0 → 50%`、底色 `--paper → #050505`——整页纸色底与内容向屏幕中心收缩成一个 68×68 的**黑色圆球**（内容 `.app-splash-content` 160ms 淡出，`overflow: hidden` 裁切溢出内容）；
  - `.app-splash-condensed`（黑球保持 + 淡出）：`splash-ball-out` 260ms，`opacity 1 → 0`、`scale 1 → 0.2`；
  - `.app-splash-flash::before`（闪光）：96px 白色径向圆斑，`splash-flash` 260ms，`scale 0.4 → 1.15 → 2.4`、`opacity 0 → 1 → 0`；
  - 移除旧的 `.app-splash-leaving` 淡出规则；原 logo 浮动 / 旋转弧动画与 reduced-motion 规则保留。

## 2. 影响范围

仅 `apps/web` 两个文件（AppSplash 与 globals.css）。无后端、接口、迁移改动。

## 3. 验证方式与结果

- `npx tsc --noEmit` 通过；
- 实机（临时 3001 端口自起 web）：样式表含 `splash-condense / splash-ball-out / splash-flash` 规则；用同款类名创建临时 DOM 逐帧采样计算样式：
  - 凝缩 100ms：框已从 598×646 缩到 587×634；380ms 终态：**68×68、居中（cx 299 ≈ 598/2，cy 323 ≈ 646/2）、border-radius 50%、背景 `rgb(5, 5, 5)`、内容 opacity 0**（黑色圆球）；
  - 闪光阶段 90ms：`::before` opacity 0.997、scale 1.15（闪一下）；结束：黑球 opacity 0 / scale 0.2、闪光 opacity 0；
  - 页面加载完成后开屏正常卸载，控制台无报错。

## 4. 回滚方案

revert 本 CR（恢复 CR-358 的淡出退场）。

## 5. 遗留与下一步

- 时序参数（420 / 380 / 260ms）写在 `AppSplash.tsx` 与 `globals.css`，如需更快可调；
- 球体直径 68px（`calc(50% - 34px)`）固定，不随视口变化。

## 6. 决策记录

- 用 `inset` 动画把整页矩形收缩成正方形 + 50% 圆角得到「正圆黑球」（若用 `transform: scale` 非等比屏幕会变椭圆）；
- 闪光用独立的 `::before` 径向白斑叠在球心，与黑球淡出同时进行即为「闪光消失」；
- reduced-motion 直接跳过凝缩与闪光，避免前庭敏感用户看到剧烈缩放。