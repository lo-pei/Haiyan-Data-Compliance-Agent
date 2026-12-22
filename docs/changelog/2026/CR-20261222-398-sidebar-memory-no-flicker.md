# CR-20261222-398 · 目录切换时侧边栏不再闪现/跳动（跨路由侧栏快照）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-398 |
| 项目版本 | v0.306.0 → v0.306.1 |
| 变更类型 | fix（侧边栏路由切换稳定性；UI only） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 体验修复 |
| 关联 CR | CR-393（侧栏项目/最近）、CR-386（侧栏收起宽度过渡）、CR-395（侧栏拖拽调宽）；用户反馈：在不同目录之间切换，侧边栏闪现、跳动 |
| Git commit | 见包含此文件的提交 |

## 1. 根因

- 当前 21 个页面各自在页面组件内渲染 `<AppShell active=…>`（非共享 layout）；每次目录切换，AppShell 卸载后重新挂载，侧栏 DOM 与全部本地 state 都会重建。
- remount 首帧 `user=null`、`recentSessions=[]`、`storedProjects=[]`、`quota=null` → 权限相关项目模块、最近对话、项目列表、额度图标先消失，随后 `getUser()`/`fetchMe`、`listAssistantSessions`、`getMyQuota` 异步返回再补回。实测默认账号：侧栏链接数 **20 → 8 → 16 → 20**（约 170–450ms），视觉上就是模块闪现/跳动。
- `sidebarCollapsed`、`sidebarWidth` 初值也不会从本机/上一次状态继承（`useState(false/248)`，再在 effect 里读 localStorage）：用户收起侧栏或调过宽度后，切页先按默认 248px 渲染再切回收起/自定义宽度 → 明显闪开/跳宽。
- 侧栏内容滚动容器的 `scrollTop` 随节点卸载归零：在下方「审计日志/历史对话」附近点目录后，新页面侧栏跳回顶部。

## 2. 修复内容（`apps/web/src/components/AppShell.tsx`）

- 新增模块级 `sidebarMemory` 快照（跨 AppShell 实例保留）：`userId/user/quota/recentSessions/storedProjects/sidebarCollapsed/sidebarWidth/projectOpen/projectQuery/activeProject/scrollTop`。
  - 按 `getUser()?.id` 与 `userId` 校验归属；退出登录、`clearSession` 触发的 `idca:user-updated` 会清空用户相关缓存（`resetSidebarMemory`），换账号不复用旧数据；`logout()` 也显式重置。
  - 侧栏数据/宽度/项目折叠/筛选/当前项目等 state 的初始化改为从快照读取；首次进入程序（模块缓存为空）仍走原加载流程，后续目录切换首帧直接与上一页一致。
  - 原有 user/quota/sessions/storedProjects/project 状态变化通过 effect 写回快照；`fetchMe` 成功、`toggleSidebar`、`applySidebarWidth` 也即时写入。
  - 修正 user 挂载 effect：本机 localStorage 无 user 但已有同会话快照时不再先用 `setUser(null)` 把侧栏打回空态；仍会在缺失时 `fetchMe` 补全。
- 滚动位置：新增 `sidebarScrollRef` 与稳定 `restoreSidebarScroll` 回调 ref——新 AppShell 提交时在绘制前把 `scrollTop` 恢复；滚动时（`onScroll`）实时写回 `sidebarMemory.scrollTop`。
- 未改动侧栏宽度拖拽、收起动画、菜单项和页面数据接口；仅让重建后的首帧「像从未离开过」。

## 3. 验证方式与结果

- `npx tsc --noEmit` 通过；`check_changelog` 通过。
- Headless Chrome（1440×600 强制侧栏出现纵向滚动；真实登录，目录切换均为 Next 客户端路由）：
  - 修复前：`/ → /plugins` 采样侧栏链接数 `20 → 8 → 16 → 20`（`t=173/224/274ms`）。
  - 修复后：
    - 侧栏滚到 `scrollTop=107`（max=107）后切 `/plugins → /audit → /workbench → /library`：每段导航从首帧到结束均为 `links=20`、`scrollTop=107`、`width=248`、`opacity=1`，无任何中间空态或跳动。
    - 拖拽右缘把手把宽度调到 **318**（localStorage 同步）后切 `/audit → /workbench`：全程 `width=318`、links=20、scrollTop=107，无先 248 再弹到 318。
    - 顶栏收起侧栏（`width=0, aria-hidden=true`）后从文件菜单切 `/library`：全程 `width=0, opacity=0, aria-hidden=true, links=20`，不再闪开 248；展开回到自定义宽度 318。
    - 同一页面内首帧 vs 后续采样无 `aside=null` 或宽度变化；AppSplash 关闭/开屏未受影响（该轮页面无 boot overlay）。
  - 代码路径检查：logout/`idca:user-updated` 空用户会清空 user/quota/sessions/projects；侧栏 `sidebarCollapsed/width` 作为设备级偏好仍保留。
- 未跑全量 pytest（纯前端改动；并行知识库/账号设置测试进行中）。

## 4. 影响范围

仅 `apps/web/src/components/AppShell.tsx` + docs/版本号。无后端、迁移、接口改动。

## 5. 回滚方案

`git revert <本次提交>`：删除 `SidebarMemory/sidebarMemory/sidebarMemoryUser/cachedForSidebarUser/resetSidebarMemory` 与相关 state 初始化、同步 effect、`restoreSidebarScroll` 回调及 onScroll；恢复 `useState` 默认初值与 user effect。

## 6. 遗留与下一步

- 仍保留各页面独立 `AppShell` 的现有架构（未搬入共享 layout）；本次通过跨路由快照使重建「无感」，未从根上消除重复挂载/重复拉取会话/额度接口。
- 首次从登录页进入工作台（该 SPA 会话尚无任何侧栏快照）时，最近对话/额度仍会随首次接口返回补入；只在「已打开过工作台的目录切换」保持稳定。
- 完整刷新（F5/新窗口）= 重新开启程序，会播开屏动画，侧栏滚动位置/项目展开等只在内存快照里保留，不会跨整页刷新持久化（宽度、收起状态仍按 localStorage 恢复）。
- 侧栏「筛选项目」弹层开合、新建项目弹窗等临时 UI 仍按挂载重置；不影响侧栏主体稳定。
