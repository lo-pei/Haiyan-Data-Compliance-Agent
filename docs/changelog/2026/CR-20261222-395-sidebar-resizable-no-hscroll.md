# CR-20261222-395 · 侧边栏去除横向滚动条 + 拖拽右缘调整宽度

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-395 |
| 项目版本 | v0.305.0 → v0.305.1 |
| 变更类型 | fix（侧边栏溢出 / 可调整宽度；UI only） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端） |
| 关联里程碑 | M1 内测 · 侧边栏体验 |
| 关联 CR | CR-386（侧边栏收起 / 展开滑动）、CR-393（侧边栏项目 / 最近 + 新建项目 tooltip）、CR-361（可收起侧栏） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户截图显示侧边栏底部出现一个横向滚动条（左右箭头 + 轨道），并反馈：**「不要左右滑动这个组件，用户可以直接拖拽侧边栏边缘对侧边栏宽度进行调整」**。

根因：CR-393 后侧边栏的内容滚动容器是 `overflow-y-auto`（单轴设为 auto 时另一轴按规范计算为 auto）；「项目」标题行里的两个 `TooltipHint` 绝对定位且 `whitespace-nowrap`，向右溢出滚动区域，触发横向滚动条。同时侧栏宽度固定 248px，用户无法按需调宽。

## 2. 变更内容（`apps/web/src/components/AppShell.tsx`）

- **去掉横向滚动**
  - 侧栏内容容器改为 `min-w-0 flex-1 overflow-x-hidden overflow-y-auto`；仅垂直滚动。
  - 「项目」筛选 / `+` 图标的 tooltip 从共用的居中 `TooltipHint` 改为**在各自按钮内右对齐、显示在按钮下方**的黑色圆角提示（`absolute right-0 top-full ... group-hover:opacity-100 group-focus-visible:opacity-100`），避免向右溢出，也不再被滚动容器顶部裁切。
- **拖拽右缘调整宽度**
  - 新增 `sidebarWidth` 状态（默认 248），范围 **200–420px**；`localStorage.idca.sidebarWidth` 持久化，刷新 / 重开恢复。
  - `<aside>` 使用 `style={{ width: sidebarCollapsed ? 0 : sidebarWidth }}`，内层内容 `style={{ width: sidebarWidth }}`；移除写死的 `w-[248px]`。拖拽时暂时移除宽度 transition，其余时间保留 CR-386 的收起 / 展开宽度过渡（300ms）。
  - 侧栏右缘新增 `role="separator"` 的 6px 拖拽把手（`aria-orientation="vertical"`、`aria-valuemin/max/now`、`aria-label="调整侧边栏宽度"`、`title` 提示、`tabIndex=0`）；`pointerdown` 后监听 window `pointermove/pointerup/pointercancel`，按 `clientX` 增量调整并写 localStorage；拖拽中设置 `body.style.cursor="col-resize"` 与 `userSelect="none"`，结束后恢复。
  - 键盘可访问：把手聚焦后 `ArrowLeft` / `ArrowRight` 每次 ±16px；双击把手恢复默认 248px。
  - 收起状态不渲染把手（避免在宽度 0 时仍可点）；`overflow-hidden` 继续裁剪收起时的内容。
- 工具提示：筛选 / 新建项目下方 tooltip 仍为深色胶囊；`aria-label` 与 `aria-pressed` 保持不变。`TooltipHint` 仍用于账号额度提示。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 仅 `apps/web/src/components/AppShell.tsx` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 宽度只存本机 localStorage；不改服务端权限 |
| 响应式 | 是 | 桌面 lg 断点显示侧栏；宽度范围 200–420，默认 248；移动端菜单不受影响 |

## 4. 兼容性与迁移

- 无迁移。旧用户的 `idca.sidebarWidth` 不存在 → 默认 248（与原 CR-393 一致）；已有值会被 clamp 到 200–420。
- 收起状态用 CR-386 的 width/opacity 过渡；拖拽时无过渡延迟。侧栏内容长文本已有 truncate，宽度变化不改变数据。
- 浏览器需支持 Pointer Events（现代 Chromium / Firefox / Safari 均支持）；键盘与双击为鼠标之外的替代操作。
- 无横向滚动条；内容滚动容器仍可上下滚动，且刻意将横向滚动裁掉。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过。
- 未新增后端测试（纯前端）；最近一次全量回归 **927 passed, 6 skipped**（CR-387 收尾），本次未重跑后端全量。
- 未做浏览器拖拽自动化 / 截图验收；建议在浏览器中实际确认：无横向滚动条、拖动右缘 200–420 可调、刷新保持宽度、键盘箭头与双击复位可用。

## 6. 回滚方案

`git revert <本次提交>`；或在 `AppShell.tsx` 中移除 `SIDEBAR_WIDTH_*` 常量、`sidebarWidth`/`resizingSidebar` 状态、`clampSidebarWidth`/`persistSidebarWidth`/`applySidebarWidth`/`startSidebarResize`/`handleSidebarResizeKey`、localStorage 读取、`<aside>` 的 style 与内层 style、右缘 `role="separator"` 块；恢复 `w-[248px]` 与内容容器 `overflow-y-auto`（无 overflow-x-hidden）；把两个 tooltip 改回 `TooltipHint`。

## 7. 遗留与下一步

- 宽度只存本机 localStorage，不随账号跨设备同步；未做服务端用户 UI 偏好字段（如需可后续并入 CR-384 的 `user_ui_preferences`）。
- 拖拽事件使用 window pointermove，未用 Pointer Capture；极端情况（拖拽中切窗口 / 卸载）可能留下 body cursor 状态，需实际验收。
- 无自动化 E2E / 截图回归；tooltip 改为向下显示，与参考截图（上方）略有差异但避免顶部裁切与横向溢出。
- 阈值 200–420 为经验值；后续可按可用屏幕宽度自适应上限。

## 8. 决策记录

- **用 overflow-x-hidden + 右对齐向下 tooltip**：既去除横向滚动条，也不让 tooltip 溢出导致新的滚动；不再用 centered TooltipHint 冒裁切风险。
- **宽度范围 200–420，默认 248**：保持原侧栏视觉不变，同时容纳较长的项目名；上限避免挤压主内容。
- **持久化到 localStorage（非服务端 UI 偏好）**：宽度属于本机显示偏好，与 `idca.sidebarCollapsed` 同属一类；不引入迁移 / 接口。
- **可访问性**：把手提供 ARIA separator 值与键盘左右键；双击复位，便于无鼠标操作 / 恢复默认。
