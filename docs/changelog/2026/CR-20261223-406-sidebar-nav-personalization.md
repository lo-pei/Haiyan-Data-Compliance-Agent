# CR-20261223-406 · 侧栏细滚动条 + 导航口径（新对话 / 工作台 / 文档夹 / 插件图标）+ 工作台并入新任务 + 账号菜单「个性化」整合偏好设置

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-406 |
| 项目版本 | v0.311.0 → v0.312.0 |
| 变更类型 | feat（导航重构 / 个性化整合 / 细节视觉） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 交互） |
| 关联里程碑 | M1 内测 · 导航与个性化 |
| 关联 CR | CR-384/397（设置中心 / 账号设置更多设置）、CR-402（海晏品牌 / 字体）、CR-403（字号 / 登录）、CR-405（侧栏紧凑 / 排序 / 右键） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户附 5 张截图（侧栏滚动条、权限四档菜单、视图菜单返回/前进、账号菜单、帮助菜单）并提出：

1. 侧栏滚动滑块组件的宽度太宽，变细；
2. 删除「新建任务」目录，取而代之「工作台」，把其内容和功能一并并入工作台；
3. 这里的字体还是太大（权限四档菜单）；
4. 视图里的返回 / 前进可以删除；
5. 账号设置底下增加「个性化」，把帮助里「偏好设置」内容全部移动到个性化，偏好设置字样改个性化，个性化遵循同账号设置的设计规范（B 端）；
6. logo 还是有点大；
7. 「对话」改为「新对话」；
8. 插件前面的 UI 改一下；
9. 「文档库」改名为「文档夹」。

## 2. 变更内容

### 2.1 侧栏滚动条 / 字号 / logo / 图标

- `AppShell.tsx` 侧栏滚动容器加 `sidebar-scroll` 类；`globals.css` 新增：`.sidebar-scroll { scrollbar-width: thin }`、`::-webkit-scrollbar { width:4px; height:4px }`、`::-webkit-scrollbar-button { display:none }`、thumb 1px 内缩（仅侧栏，其他区域仍 8px）。
- 侧栏 / 移动 header / 登录页 logo `brand-logo` 高度：侧栏 h-6→**h-4**、移动 header / 登录 h-5→**h-4**。
- 权限四档菜单（`page.tsx`）：条目 `text-[14px]`→`text-[12px]`、leading-5→1.45、`py-1.5`→`py-1`；说明 `text-[13px]`→`text-[11px]`、leading 1.55→1.5；图标 15→13px；EXP badge 11→10px；右侧选中/占位图标 14→12px。

### 2.2 侧栏导航重命名 / 工作台合并

- `AppShell.tsx` 顶部导航：`对话`→**新对话**；`新建任务`（href `/new`）→**工作台**（新增 `workbench` 四宫格图标）；`文档库`→**文档夹**；`plugins` 图标由挂锁改为**拼图**线框（新 path），其它顶栏项不变。
- **移除侧栏下部「工作台」可折叠模块列表**（原 orderedModules / hiddenModules 渲染块）及移动端菜单里的「项目」模块列表；原工作台内容与功能并入顶层 `/new` 工作台页。
- `app/new/page.tsx` 重命名组件为 `WorkbenchPage`，标题 **工作台**，说明改为「集中提供全部合规工具与任务入口…」；卡片从 6 项扩展到 10 项：
  文档合规审查、法规检索与问答、产品/平台合规审查、数据出境评估、影响评估（DPIA）、安全事件、整改任务、通知投递、数据资产、审计日志；新增 `ASSET_ROLES` + `asset` 分组按角色可见（`canReadAssets`），工作流 / 法规分组沿用原角色判断。
- 其它可见「文档库」文案：`DocLibrary` h1 & 筛选 aria-label →「文档夹」；`TopBar` 文件菜单「文档库」→「文档夹」；移动菜单同步。旧 `/library` 路由、页面组件文件名不变。
- 旧 `MODULES` / moduleOrder / modulePins / hiddenModules / workbenchOpen 相关代码暂保留（不再渲染；后续可清理），localStorage 旧键保留不读不写不阻塞。

### 2.3 视图菜单 / 账号菜单 / 个性化整合

- `TopBar.tsx` 视图菜单删除「返回 Ctrl+[」「前进 Ctrl+]」两项（保留侧栏显示/隐藏、放大/缩小/实际大小、全屏）。
- `AccountMenu` 在账号设置下方新增 **个性化**（palette icon，同 item 样式），点击打开账号设置弹窗并定位到新的「个性化」标签；`AppShell` 增 `accountInitialTab` state（profile / personalize），TopBar 账号设置保持 profile。
- `AccountSettings.tsx`：
  - `ACCOUNT_TABS` 在「助手偏好」后新增 `{ id: "personalize", label: "个性化" }`；组件新增 `initialTab?: AccountTab`（useState 初值）。
  - 新增 `personalizeSection`，在账号设置弹窗的统一 B 端卡片里呈现原 `/preferences` 的全部主要控件：
    主题模式（浅色 / 深色 / 跟随系统）、强调色 4 套、字号 5 档、链接打开方式、工具内容注入防护开关（GET/PUT `/me/ui-preferences`，乐观应用 + 失败回滚）、内联 `PersonalizeSettings` 文档配色、开机动画开关（localStorage）。
  - 旧「更多设置」tab 移除偏好设置入口卡片、内联配色和开机动画开关，仅保留按角色可见的管理中心入口（用户管理 / 平台设置 / 开放接口）与说明。
  - 移除帮助菜单里的「偏好设置」项；`/preferences` 页 h1 由「设置」改「个性化」，说明同步（保留独立路由可直接访问）。
- 账号菜单：账号设置 / 个性化 / ─ / 退出登录（退出图标保持 CR-403）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `AppShell.tsx`（导航文案 / 图标 / 移除下部工作台 / 账号菜单与初始 tab / scroll class / logo 尺寸）、`TopBar.tsx`（去返回前进 / 文档夹 / 移除偏好设置入口）、`AccountSettings.tsx`（新个性化 tab + ui prefs 集成）、`page.tsx`（权限菜单字号）、`app/new/page.tsx`（工作台 10 卡片）、`DocLibrary.tsx`、`globals.css` |
| 接口 API | 否 | 复用既有 `GET/PUT /api/v1/me/ui-preferences`；无新增 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 是（前端） | `/new` 工作台的数据资产卡片仅对有资产角色显示；权限菜单仍受服务端权限 |
| 存储 | 否 | 沿用既有 ui prefs / 开机动画 localStorage；排程/置顶旧键保留但工作台模块排序不再使用 |

## 4. 兼容性与迁移

- 无迁移；`/new` 路由保留（侧栏标签变工作台），`/library` 路由保留（文案变文档夹），`/preferences` 独立页保留但不再有导航入口（账号设置 → 个性化 tab 承载同样控件）。
- 原「新建任务」页面内容（卡片）扩展为 10 个模块，旧入口路径不变；旧工作台可折叠列表 / 移动端模块列表不再显示。
- 账号设置弹窗加一个 tab；原「更多设置」不删除（管理中心入口仍在此）。
- 页面全局字号沿用 CR-403 的 tokens；本轮仅额外缩小权限菜单 / 侧栏顶栏组件高度 / logo。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过；`python scripts/check_changelog.py --mode all`：通过。
- 通过 Electron remote debugging（CDP）实测：侧栏顶部链接文本 = 海晏 / 新对话 / 工作台 / 文档夹 / 知识库 / 插件；折叠区块只剩 `项目` / `最近`（无下部「工作台」）；账号菜单 = 账号设置 / 个性化 / 退出登录；点击个性化打开账号设置弹窗且 `aria-selected=True` 的 tab = 个性化（tabs 含 7 项），个性化内 `role=switch` 为「工具内容注入防护」「开机动画」且含主题模式 / 强调色 / 文档配色；帮助菜单 = 显示键盘快捷键 / 关于 海晏（无偏好设置）；视图菜单 = 隐藏侧边栏 / 放大 / 缩小 / 实际大小 / 切换全屏（无返回 / 前进）；权限菜单四项标题 font-size 12px、说明 11px。
- 未做自动化验证：滚动条实际像素（CSS `.sidebar-scroll` 4px / button none 已写入）、新 `/new` 工作台 10 张卡片的多角色可见性、logo / 插件新 SVG 的视觉观感、权限菜单点击选择仍正常（仅读取了字体 / DOM）。
- 无后端 / 数据变更；最近一次后端全量 **927 passed, 6 skipped**。
- `python scripts/check_changelog.py --mode all` 待收尾。

## 6. 回滚方案

`git revert <本次提交>`；手动恢复各文案 / 图标 path / 顶部 SideRow 标签 / `/new` 原 6 卡片（或保留 10 个不影响功能）/ 重加侧栏下方工作台块 / 视图菜单返回前进 / 帮助偏好设置 / AccountSettings 原更多设置内容 / 移除 personalize tab 与 initialTab / 权限菜单旧字号 / logo 旧高度 / 移除 sidebar-scroll CSS / 还原 TopBar / DocLibrary 文案。

## 7. 遗留与下一步

- 原独立的 `/preferences` 页面仍存在（只改了标题）；与其重复的偏好 UI 仍留在 AccountSettings → 个性化 tab，未来应抽共用组件或直接让 /preferences 重定向。
- 下部工作台移除后，原模块排序 / 置顶 / 隐藏 localStorage 键与相关 state/函数仍在（不渲染）；待清理并确认用户数据无影响。
- 新工作台页 10 张卡片「安全事件 / 通知投递 / 数据资产 / 审计日志」描述文案为新写；需与各页面实际能力核对。
- 权限菜单字号再缩小后 4 项是否仍然清晰可读、点击区域是否合适需实际确认。
- 移动端菜单没有单独「个性化」入口；仅桌面账号菜单有。移动端账号设置链接走 `/account` 页面（含 personalize tab 可切）。
- 「个性化」tab 未包含原 `/preferences` 的数据与安全只读说明、关于与帮助区块；仅移动主要偏好控件 + 文档配色 + 开机动画。如需完整迁移可补充。
- 未做浏览器 E2E；`/new` 的 WorkbenchPage 中新增资产角色判断未在多角色下逐一验证。

## 8. 决策记录

- **个性化放进 AccountSettings 新 tab，账号菜单直接打开该 tab**：符合「同账号设置同样的设计规范（B 端）」和「账号设置底下增加个性化」；复用已有 GET/PUT 偏好接口。
- **工作台 = `/new` 页 + 全量模块卡片**：将「新建任务」入口替换为工作台，并把侧栏下部的模块列表并入页面卡片，避免同一「工作台」出现两处；保留旧路由与 `active="new"`。
- **只改显示文案，不改路由 / 组件文件名**：文档库→文档夹、新建任务→工作台；减少路径破坏。
- **权限菜单、视图菜单、logo、滚动条按反馈直接微调**；不改变权限语义或历史路由能力（返回/前进仅从菜单移除）。
