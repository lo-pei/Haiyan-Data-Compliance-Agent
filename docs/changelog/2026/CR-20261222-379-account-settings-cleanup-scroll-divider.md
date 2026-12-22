# CR-20261222-379 · 账号设置：移除头像与角色标签、右侧内容独立滚动、左栏细分隔线

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-379 |
| 项目版本 | v0.298.1 → v0.298.2 |
| 变更类型 | fix（前端：账号设置弹窗清理与滚动布局） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验改进 |
| 关联 CR | CR-377（弹窗固定 880×680、左侧五目录、隐私政策/使用条款）、CR-357（头像上传） |
| Git commit | 见包含此文件的提交 |

## 1. 变更内容

- **删除「移除头像」按钮**（`AccountSettings.tsx`）：删掉 `onClick={removeAvatar}` 的条件按钮、配套 `removeAvatar()` 函数与 `clearAvatar` import；仅保留「上传头像」。后端 `DELETE /auth/me/avatar` 接口仍保留，仅移除该 UI 入口。
- **删除角色标签**：删掉基本资料区的 `租户管理员` / `超级管理员` 等 `accent-weak` 胶囊及其 `ROLE_LABEL` 常量（角色数据仍用于权限判定，不影响接口）。
- **右侧内容独立滚动、左侧目录固定**：
  - `AppShell` 账号设置弹窗内容包裹从 `overflow-y-auto` 改为 `flex min-h-0 flex-1 flex-col overflow-hidden px-4 py-3`；
  - `AccountSettings` 弹窗布局改为 `flex min-h-0 flex-1 flex-col gap-3 sm:flex-row sm:gap-0`；左侧 tablist `sm:w-44`（176px）固定不滚动，右侧 `tabpanel` 改为 `min-w-0 flex-1 overflow-y-auto sm:pl-5`，`data-account-settings-scroll` 从 AppShell 移到右侧 panel；切换目录后 `switchTab()` 仍回顶右侧滚动位置；`/account` 页面版同步应用左栏 + 右面板布局（页面随文档流滚动）。
  - **视觉分隔**：左侧目录加 `sm:border-r sm:border-line sm:pr-3`（1px 细线，实测 `border-right: 1px rgb(227,232,238)`），右侧 `sm:pl-5` 留白。
- 未改变弹窗外框 880×680、目录 5 项（基本资料 / 登录与安全 / 助手偏好 / 隐私政策 / 使用条款）及法务文本内容。

## 2. 验证方式与结果

- `npx tsc --noEmit` 通过。
- Headless Chrome（1440×900）实测：弹窗内层 880×680；左栏 176×572，`borderRight=1px rgb(227,232,238)`，`overflow-y:visible`；右 panel 670×572，`overflow-y:auto`，基本资料 `[572,572]`、隐私政策 `[572,1148]`。点击隐私政策后设 `panel.scrollTop=320`，左右 panel top/tablist top 均保持 205，tablist.scrollTop 保持 0；切换回基本资料后 panel.scrollTop 回到 0。
- 基本资料内容中「移除头像」「租户管理员」「超级管理员」均不再出现，「上传头像」仍在；`/account` 页 5 个目录仍正常渲染且无这两类元素。
- 未跑后端 pytest（仅前端改动）。

## 3. 影响范围

`apps/web/src/components/AccountSettings.tsx`、`apps/web/src/components/AppShell.tsx` 两个前端文件 + docs/版本号。无后端、接口、迁移、配置或权限改动。

## 4. 回滚方案

`git revert <本次提交>`：恢复 `clearAvatar` import / `ROLE_LABEL` / `removeAvatar()` 与两个按钮/标签；AccountSettings 恢复 `sm:gap-6` 无 border 的平铺左栏与 `overflow-y-auto` 的 AppShell 包裹；同步版本号与 changelog。

## 5. 遗留与下一步

- 删除的仅是「移除头像」UI；如需替换头像可重新上传。若希望彻底删除后端头像清理接口，属于后端契约变更，未在本 CR 处理。
- 保留角色标签数据仅从界面移除，不改变权限或审计。
- 左栏 5 项在 min 尺寸（<640px）仍横向滚动；固定高度由 86vh 兜底。

## 6. 决策记录

- 滚动边界：把滚动容器从弹窗 body 下移到右侧 `tabpanel`，左目录不进入滚动容器；`data-account-settings-scroll` 随之迁移，回顶逻辑无需改动。
- 分隔线用左栏 `border-r` 而不是独立占位 div：与 572px 的 tablist 高度一致，切 tab 不跳动。
