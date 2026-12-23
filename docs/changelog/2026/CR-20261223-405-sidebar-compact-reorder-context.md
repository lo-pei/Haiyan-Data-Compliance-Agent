# CR-20261223-405 · 侧边栏/顶栏去横线 + 更紧凑高度 + 拖动到左缘收起 + 子项去点/拖拽排序/右键置顶与删除

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-405 |
| 项目版本 | v0.310.1 → v0.311.0 |
| 变更类型 | feat（侧栏交互：排序 / 置顶 / 右键菜单 / 折叠阈值；视觉紧凑化） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 交互） |
| 关联里程碑 | M1 内测 · 侧边栏体验 |
| 关联 CR | CR-393/395/398/402（项目 / 最近 / 工作台、宽度拖拽、侧栏记忆、字号）、CR-403（字号回收 / 登录页）、CR-404（紧凑窗口） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户附 4 张截图（侧栏导航、顶栏、Codex 风格顶栏与侧栏、项目/最近/工作台）并提出：

1. 组件高度再稍微缩小一点，更紧凑；
2. 取消侧边栏和顶部的横线，做成类似 Codex 的无分割线风格；
3. 持续把侧边栏宽度缩放手柄拖到程序最左侧边线时，触发与点击收起按钮相同的收起效果；
4. 这三个目录（项目 / 最近 / 工作台）的子目录内容前面不用加点；子目录默认按创建时间先后顺序排列；
5. 子目录可点击拖拽调换位置；
6. 子目录可右键弹出菜单，有置顶、删除等选项；
7. 侧边栏左上角 logo 再稍微缩小一点。

## 2. 变更内容（`AppShell.tsx`、`TopBar.tsx`、`DesktopWindowControls.tsx`、`login/page.tsx`）

### 2.1 去线 & 高度微缩

- **去线**：`TopBar` 顶栏去掉 `border-b border-line`；AppShell 侧栏 `<aside>` 去掉 `border-side-line` / `border-r`（含收起态 `border-r-0`）；移动端 header 去掉 `border-b border-line`。保留弹出菜单 / 账号弹窗内部的分隔线。
- **高度**：
  - `TopBar` header `h-9`→`h-8`；菜单按钮 `px-2.5 py-1` → `px-2 py-0.5`；顶栏按钮 `h-7 w-7` → `h-6 w-6`（圆角 7→6）；`DesktopWindowControls` 登录页按钮同步 `h-6 w-6`；登录页 drag header `h-9`→`h-8`。
  - `SideRow`（主导航 / 工作台）`py-[5px]`→`py-1`（4px）。
  - 侧栏品牌区 `pb-2 pt-4`→`pb-1.5 pt-3`；滚动容器 `mt-3 pb-3`→`mt-2 pb-2`；分区上间距 `mt-4`→`mt-3`。
  - 项目 / 最近行 `py-1`→`py-[3px]`；账号按钮 `py-1`→`py-0.5`；账号菜单项 `py-1`→`py-0.5`；右键菜单项 `py-0.5`。
- **Logo**：左上角 logo 从 `h-6` 降到 `h-5`（文字海晏仍 16px）；移动端 header 保持 `h-5`。

### 2.2 将宽度缩放手柄拖到最左缘 → 收起

- 新常量 `SIDEBAR_COLLAPSE_THRESHOLD = 36`。`startSidebarResize` 的 `pointermove`：先算 `rawWidth = startWidth + delta`：
  - `rawWidth <= 36`：调用 `finish()` 清除拖拽 cursor / 监听，设置 `sidebarCollapsed=true`、`sidebarMemory.sidebarCollapsed=true`、写 `localStorage.idca.sidebarCollapsed = "1"`；**不**把 36 写入 sidebarWidth；
  - 否则 `applySidebarWidth(rawWidth)`（clamp 200–420，和 CR-395 一样）。
- 再次展开时恢复之前 sidebarWidth（248 或用户调过的宽度）；与顶部折叠按钮效果一致。拖拽开始时持有 `sidebarWidth` 快照，故不会因收起而变小。

### 2.3 子项去点 / 默认按创建时间 / 拖拽排序 / 右键菜单 / 置顶 / 删除

- **去掉 bullet**：项目行、最近行前的 `h-1.5 w-1.5` 圆点 span 删除；工作台子项原有功能图标保持不变（不是圆点）。
- **默认顺序**：
  - 最近：按 `created_at` 升序（早→晚，缺失时间排末尾，同时间按 id）；
  - 项目：先本机 `idca.projects.v1` 名册插入顺序（旧→新），会话专属项目按该 project 最早的 `created_at` 升序；合并去重且 `hiddenProjects` 隐藏项跳过；
  - 工作台：按 `MODULES` 数组原始顺序（创建顺序）。
- **拖拽排序**（HTML5 drag）：
  - 三个列表每一项外层 `draggable`；`onDragStart` 写 `application/x-idca-sidebar-item` JSON `{kind,id}`，`onDragOver preventDefault`，`onDrop` 按同 kind 调用 `reorderItem(kind, source, target)`；
  - `reorderItem` 用 `moveId` 从当前顺序列表移除 source 并插入 target 前；分别写入 `localStorage.idca.projectOrder.v1` / `idca.sessionOrder.v1` / `idca.workbenchOrder.v1`；
  - 显示用 `orderWithPins(items, getId, order, pins)`：pinned 优先（按 pins 数组顺序），其次按自定义 order 的索引，再按原始规范顺序；新出现的项目 / 会话排在未指定顺序项之后。
  - 项目/最近行 `cursor-grab active:cursor-grabbing`。
- **右键菜单**：
  - 项目行 / 最近行 / 工作台子项 `onContextMenu` → `openSidebarContextMenu(kind,id,label)`（`preventDefault` + 坐标 clamp 到视口内）；
  - 全屏透明遮罩点击 / 右键 / 滚动 / Esc 关闭；菜单 `role=menu` 显示目标名 +「置顶 / 取消置顶」+「删除」（危险色）；
  - 置顶：`togglePinned` 把 id 插到 pins 数组首（取消则移除），落盘 `idca.projectPins.v1` / `idca.sessionPins.v1` / `idca.workbenchPins.v1`；
  - 删除：项目 / 最近沿用 CR-393/402 的确认弹窗（最近调用既有 DELETE）；工作台子项删除 → 确认弹窗「隐藏工作台入口」→ 写入 `idca.workbenchHidden.v1`，列表隐藏；工作台列表底部显示「恢复隐藏项」按钮可一键清空隐藏列表；删除时同时清理对应 order / pins 数组。
- 状态读取：挂载时 `readStringList` 载入以上 7 个 localStorage 键（order ×3、pins ×3、hidden modules ×1）；用户切换 / 退出由既有 `sidebarMemory` 与 localStorage 保存。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `AppShell.tsx`（大量侧栏 item 渲染 + 新排序/置顶/右键/折叠阈值逻辑）、`TopBar.tsx`、`DesktopWindowControls.tsx`、`login/page.tsx`（高度 / 去线） |
| 接口 API | 否 | 无（排序 / 置顶 / 隐藏工作台均为本机 localStorage；最近删除仍走既有会话 DELETE） |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 上下文菜单 / 隐藏仅本机 UI；项目 / 会话原权限不变 |
| 存储 | 是 | 新增 localStorage 键：`idca.projectOrder.v1`、`idca.projectPins.v1`、`idca.sessionOrder.v1`、`idca.sessionPins.v1`、`idca.workbenchOrder.v1`、`idca.workbenchPins.v1`、`idca.workbenchHidden.v1` |

## 4. 兼容性与迁移

- 无迁移；旧 localStorage（`projects` / `projectsHidden` / `sidebarWidth`…）不变；新键缺失时使用默认顺序 / 无置顶 / 无隐藏。
- 默认顺序变更：最近不再是 API 返回顺序（updated_at desc），改为 `created_at` 升序；项目不再按中文名称排序；已有用户如自定义过顺序则沿用。
- 拖拽用 HTML5 Drag & Drop，现代 Chromium/Electron 可用；触屏不支持拖拽排序（右键菜单用 contextmenu，触屏长按可能触发）。
- 工作台删除是「隐藏 + 可恢复」，不会删除业务模块 / 数据；如隐藏全部模块，工作台标题仍显示且展开后有「恢复隐藏项」。
- 拖动到 36px 内即收起，阈值是经验值；收起后需用户点击顶栏侧栏按钮展开（不会自动重新展开）。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过；`python scripts/check_changelog.py --mode all`：通过。
- Electron remote debugging（CDP）在 900px 紧凑窗口下实测：TopBar 高约 32px、`border-bottom-width: 0px`；aside `border-right-width: 0px`；SideRow 高约 29.4px；项目 / 最近 bullet 圆点数 0；对最近项派发 contextmenu → 弹出 `[role=menu]`，菜单项为「置顶」「删除」，按 Esc 可关闭；页面 `innerWidth=904`、`scrollWidth=904` 无横向溢出。
- 未做自动化验证：HTML5 拖拽跨项排序、置顶后的排序持久化、工作台隐藏 / 恢复、把缩放手柄拖到 ≤36px 触发收起（需实际交互验收）。
- 无后端 / 数据 / 迁移变更；最近一次后端全量回归 **927 passed, 6 skipped**（CR-387 收尾）。
- `python scripts/check_changelog.py --mode all` 待收尾。

## 6. 回滚方案

`git revert <本次提交>`；手改：

1. 恢复 `TopBar` `h-9` / `border-b border-line` / 按钮 `h-7 w-7` / 菜单 `py-1`；恢复 `AppShell` aside 的 `border-r`/`border-side-line`、移动 header 的 border-b、SideRow `py-5`、品牌 padding、submenu bullet span、`<details>` 工作台（若需要）等旧样式；
2. 删除 `orderWithPins` / `moveId` / 7 个新 localStorage 常量与读写、`project/session/moduleOrder/Pins/hiddenModules/contextMenu` state、`togglePinned` / `reorderItem` / `startSidebarItemDrag` / `allowSidebarItemDrop` / `dropSidebarItem` / `openSidebarContextMenu`、右键菜单 JSX、列表的 draggable/onDrag*/onContextMenu props、工作台「恢复隐藏项」；
3. `startSidebarResize` 去掉 `SIDEBAR_COLLAPSE_THRESHOLD` 分支；删除 `requestDelete`/`confirmDelete` 的 module 支持与 `DELETE` 分支；
4. `DesktopWindowControls` / login header 的 h-6/h-8 改回 h-7/h-9。

## 7. 遗留与下一步

- 拖拽与右键菜单未做 E2E / 自动化测试；实际 HTML5 drag 在 Electron 内的可用性、拖拽时 Link 是否误触发导航、菜单在滚动 / 多屏 / DPI 下的位置需人工验收。
- `orderWithPins` 对 pinned 之间的拖拽：排序受 `pins` 数组固定顺序限制（拖拽 pinned 项的重排结果要改 pins 顺序才能体现），当前只对未置顶项直观有效。
- 项目默认按「本机名册插入顺序 + 最早会话 created_at」并非完整创建时间记录（旧项目无 createdAt 元数据）。
- 「子目录内容前面不用加点」：本轮只去掉了项目 / 最近 bullet 圆点；工作台模块仍保留功能图标（未去掉）；如用户指的是所有图标也需去掉需下一轮调整。
- 工作台隐藏模块的恢复入口只在展开工作台且 hiddenModules 非空时出现；隐藏后若折叠则需先展开。
- 右键菜单使用固定定位 + 透明遮罩，无法在另一个打开菜单时同时操作；未支持键盘方向键导航。

## 8. 决策记录

- **去线**：去掉 TopBar 底边、侧栏右边线、移动 header 底边，向 Codex 无边框 Chrome 风格靠拢；弹层内部分隔线保留。
- **缩到 36px 触发收起**：复用收起逻辑（state + localStorage + sidebarMemory），不写入最小宽度，保证展开恢复原宽度。
- **顺序 + 置顶存 localStorage**：无需新增后端接口；用户本机偏好即可。pins 优先于自定义顺序。
- **工作台删除=隐藏可恢复**：内置模块是业务导航，直接删会不可达；改为 hidden + 底部恢复。
- **只去 bullet 不去图标**：按「前面不用加点」的字面去掉圆点，保留工作台模块的功能图标。
