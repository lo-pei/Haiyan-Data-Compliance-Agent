# CR-20261222-402 · 侧边栏「项目 / 最近 / 工作台」统一折叠与删除 + 海晏品牌 / logo / 图标 + 侧栏字号缩小

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-402 |
| 项目版本 | v0.308.1 → v0.309.0 |
| 变更类型 | feat（侧边栏项目 / 最近删除、分区折叠、品牌更名与图标、字号） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端 / 桌面体验） |
| 关联里程碑 | M1 内测 · 品牌与侧栏体验 |
| 关联 CR | CR-393（项目 / 最近）、CR-395/398（侧栏宽度 / 记忆）、CR-397（V5 / 账号设置）、CR-399（Electron 图标 / 白框）、CR-401（无边框窗口 TopBar） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户截图反馈：

1. 需要可删除「最近」里的对话，项目同样可删除；
2. 「合规工具」改名「工作台」；「项目 / 最近 / 工作台」统一为带收缩 / 展开按钮的格式；
3. 提供 `莫比乌斯logo-黑.svg`，替换对应 logo 位置与软件 icon，产品名用「logo + 海晏」；
4. 窗口「最小化」左边的标题字可删；
5. 整个侧边栏字体太大，需要缩小。

（另：CR-401 已在此之前把 Electron 窗口改为无边框、TopBar 内置最小化 / 最大化 / 关闭按钮；截图中的标题文字即 TopBar 里的 `IDCA · 智能数据合规` 文本。本轮移除它。）

## 2. 变更内容

### 2.1 删除最近对话 / 项目

- `AppShell.tsx` 引入 `deleteAssistantSession`（既有 `DELETE /api/v1/assistant/sessions/{id}`）；新增 `deleteTarget` / `deleteBusy` / `deleteError` 状态与居中确认弹窗（`role=dialog`、Esc / 点遮罩 / 取消；显示目标名；删除中禁用按钮）。
- **删除最近对话**：最近行 hover / 键盘聚焦显示垃圾桶按钮（`aria-label="删除对话 <title>"`）；确认后调用 `deleteAssistantSession(id)`，从 `recentSessions` 移除并同步 sidebarMemory；若当前 URL `?session=<id>` 正是被删对话，则 `window.location.assign("/")` 回到空白对话。最近过滤项目时同样生效。
- **删除项目**：项目行 hover / 聚焦显示垃圾桶按钮（`aria-label="删除项目 <name>"`）；确认后从本机项目名册 `idca.projects.v1` 移除，并把小写名称加入隐藏列表 `idca.projectsHidden.v1`（模块级 `hiddenProjects` + sidebarMemory）；`projectNames` 合并 storedProject + session.project 时跳过隐藏项；如正筛选该项目则清除 activeProject。确认弹窗明确「项目内对话仍保留在最近中，仅移除项目归类」。重新创建同名项目时会自动解除隐藏。
- Add `readHiddenProjects()` / `persistHiddenProjects()`；SidebarMemory 增 `hiddenProjects` / `recentOpen` / `workbenchOpen` 字段并在 reset / 同步 effects 中维护。

### 2.2 「项目 / 最近 / 工作台」统一格式与改名

- 「合规工具」→ **「工作台」**。
- `最近` 标题改为与项目一致的折叠按钮（文字 + 下箭头，`aria-expanded` / `aria-controls="sidebar-recent"`）；新增 `recentOpen` 状态，折叠时隐藏会话列表 / 空态。`全部` 清除项目筛选按钮保留在右侧。
- `工作台` 从 `<details>` 改为同样的按钮 + 下箭头（新增 `workbenchOpen` 状态），折叠时隐藏 `modules` 列表；不再使用 `summary` / `group-open`。
- 三个分区的开合状态存入 `sidebarMemory`（跨路由重建保留）；项目仍保留筛选 / 新建按钮。
- `项目` 折叠按钮样式与另外两项统一为 `text-[13px]` / 下箭头 h-3 w-3。

### 2.3 侧边栏字体整体缩小

仅侧边栏 / 账号菜单，不改全局字号（CR-386 的全局字号不动）：

| 元素 | 旧 | 新 |
| --- | --- | --- |
| SideRow（对话 / 新建任务 / 文档库 / 知识库 / 插件 / 工作台模块） | 16px，图标 18px，py-[7px]，gap-2.5 | 13px，图标 16px，py-[5px]，gap-2 |
| 分区标题（项目 / 最近 / 工作台） | 15px | 13px |
| 项目 / 最近行、空态、筛选输入 | 14px（输入高 8） | 12px（输入高 7） |
| 筛选 / 新建图标按钮、箭头 | h-7 w-7 / h-3.5 | h-6 w-6 / h-3；图标 h-3.5 |
| 侧栏 tooltip | text-xs 15px / h-7 | 11px / h-6 |
| 账号按钮（头像 + 名称） | 头像 24px / 14px / py-1.5 | 20px / 12px / py-1 |
| 账号下拉菜单 | w-48 / text-xs 15px | w-40 / 12px |
| 侧栏 logo 文字 | IDCA 20px + 智能数据合规 15px | logo + 海晏 16px |

### 2.4 海晏品牌 / logo / 软件图标

- 将用户提供的 `莫比乌斯logo-黑.svg`（114,912 bytes，881×533）复制到 `apps/web/public/logo.svg`；`globals.css` 新增 `.brand-logo`（浅色主题原色黑，深色主题 `filter: invert(1)` 反白）。
- 品牌位置：`AppShell` 桌面侧栏顶部 / 移动端顶栏 / `login` 页左侧品牌位改为 **logo + 海晏**；移除原 IDCA 字母与「智能数据合规」字标（页内其他说明 / 法务文本保持原样）。
- `layout.tsx` 页面标题改 `海晏 · 智能数据合规`；`manifest.webmanifest` name 改 `海晏 · 智能数据合规` / short_name `海晏`；TopBar 菜单「关于 海晏」、关于弹窗标题 / 文案；`AppSplash` 关闭页「海晏 已关闭」。
- TopBar 右侧窗口按钮组前的 `<span>IDCA · 智能数据合规</span>` 删除（无边框窗口下只留最小化 / 最大化 / 关闭按钮）。
- 图标：由原 SVG 渲染后生成 512×512 白底圆角图标 —
  - `apps/web/src/app/icon.png`（Next App Router 自动 favicon，512×512）；
  - `apps/web/public/favicon.ico`（legacy favicon，16–64px）；
  - `desktop/icon.ico`（16–256px 多尺寸，Electron 窗口 icon）。
- `desktop/main.cjs`：`title: "海晏"`，新增 `icon: path.join(__dirname, "icon.ico")`；`desktop/package.json` 增 `productName: "海晏"`。
- 根启动脚本 `IDCA 软件版.cmd` 重命名为 **`海晏.cmd`**；桌面快捷方式从 `IDCA 软件版.lnk` 更新为 `海晏.lnk`（图标用 `desktop/icon.ico`）；README §5.1.1 链接和说明同步。
- 启动器：Electron 无边框窗口无需 DWM 着色，`Set-AppWindowWhite` 仅在 Edge/Chrome 回退分支调用（原主路径找不到旧标题时白等 20s）；窗口匹配串兼容 `*海晏*` / `*IDCA*`；错误提示改「海晏 desktop launcher failed」。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `AppShell.tsx`、`TopBar.tsx`、`layout.tsx`、`login/page.tsx`、`AppSplash.tsx`、`globals.css`、`public/logo.svg`、`public/manifest.webmanifest`、新增 icon 文件；`desktop/main.cjs` / `package.json` / `icon.ico`；`scripts/launch_desktop.ps1`；`海晏.cmd`；README |
| 接口 API | 否 | 删除对话复用既有 `DELETE /assistant/sessions/{id}`；无新增接口 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 无（隐藏项目名册用 localStorage `idca.projectsHidden.v1`） |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 是（前端操作） | 删除对话走现有登录态 + 服务端会话归属校验；删除项目仅本机隐藏归类，不删会话；所有删除均二次确认 |
| 品牌 / 视觉 | 是 | 产品名 海晏、logo、favicon、桌面图标；侧栏字体缩小 |
| 打包 | 否 | 仍为 Electron 本机壳，未打包安装包 |

## 4. 兼容性与迁移

- 无 DB 迁移。旧 localStorage `idca.projects.v1` 保留；新增 `idca.projectsHidden.v1`（小写隐藏项目名数组），清空该键即可恢复显示隐藏项目。重复创建同名项目自动移除隐藏标记。
- 「最近」删除不可恢复；对话的 `project` 归类在删除项目后仍留在 session 中，只是项目名显示被隐藏，最近对话不消失。
- 原 `IDCA 软件版.cmd` / `.lnk` 不再存在，改为 `海晏.cmd` / 海晏.lnk；桌面快捷方式已更新。README 更新。
- `desktop/main.cjs` 的 `app.frame:false` / preload 来自 CR-401，未回退；`icon` 与 `title` 为其新增选项。启动器在无 Electron 时仍回落 Edge/Chrome app 模式。
- 页面标题 / manifest name 改为海晏；法务正文 / 设置页等处仍有 IDCA 文本（本轮只改品牌位 / 标题，未重写法律文档与全部文案）。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过。
- 启动器 PowerShell 语法解析通过（修改后）；手动重启 Electron 后窗口标题 `海晏 · 智能数据合规`，icon 选项路径存在；随后由启动器重新唤起的窗口显示登录页品牌「logo + 海晏」。
- 未做自动化点击删除（删除最近对话 / 项目确认弹窗）的 E2E；建议实际点击验收删除、取消、Esc、当前会话删除回空白页。`npx tsc` 通过。
- 未重跑后端全量；最近一次全量 **927 passed, 6 skipped**（CR-387 收尾）；本轮无后端改动。
- `python scripts/check_changelog.py --mode all`：待本轮收尾执行。
- 字体 / 侧栏的最终视觉效果未在已登录页面逐项截图确认（新 Electron profile 当前在登录页）。

## 6. 回滚方案

`git revert <本次提交>`；手改：

1. AppShell：恢复 SideRow 旧字号 / 间距、分区标题旧字号 / 结构（`<details>` 合规工具）、移除删除弹窗 / 隐藏项目 state/helpers / `deleteAssistantSession` import；恢复 TopBar 品牌 span；`desktop/main.cjs` 去 icon/改回 title；`package.json` 去 productName；
2. 恢复 `IDCA 软件版.cmd` / 桌面 `.lnk`；README 链接改回；
3. 品牌：恢复 `layout.tsx` title / manifest name / login / AppSplash / TopBar about 文案；删 `public/logo.svg` / icon 文件 / CSS `.brand-logo`；恢复启动器 `Set-AppWindowWhite` 调用位置与 `*IDCA*` 匹配。

## 7. 遗留与下一步

- 项目删除仅隐藏归类，不是服务端项目实体删除 / 成员权限 / 会话批量删除；项目仍来自 localStorage + session.project。
- 删除最近对话会真正调用现有 DELETE；当前页面若正在展示被删会话则回 `/`；其他页面（如 /library 引用的会话）下次操作会 404，未做全局列表联动。
- 字体只缩小侧栏（TopBar / 页面主体保持 CR-386 全局字号）；如仍偏大/偏小可按同一套 class 再调。
- 产品名已改「海晏」，但设置 / 法务 / 预览页部分文本仍写 IDCA；需另做全站文案梳理。
- Electron icon 为白底圆角 PNG 合成 ICO，不是矢量 .ico；`app.setName` 未改（package productName 已是 海晏），macOS 托盘 / 任务栏名称可能仍走 package name。
- `IDCA 软件版.cmd` 的旧引用（历史 CR / 桌面旧快捷方式）已清理本轮文件；state/history 记录保留旧名。

## 8. 决策记录

- **项目删除 = 隐藏归类而非删会话**：避免误删最近对话；确认弹窗明示。隐藏名册小写存储，便于大小写一致去重；重新创建自动解除。
- **最近删除复用既有 DELETE**：不新增 API；删除当前会话时回首页。
- **三个分区统一文字+箭头按钮**：不再混用 `<details>`；开合状态进 sidebarMemory 保持无闪烁。
- **品牌以用户 logo 为准**：侧栏 / 登录只显示 logo + 海晏；黑色 SVG 在深色主题反相；其他产品文本后续统一。
- **图标从 SVG 程序化生成**：白底圆角方形，避免黑 logo 在深色任务栏不可见；web favicon + Electron ico 同源。
- **无边框窗口后不再使用 DWM 白框**：CR-401 已无原生标题栏；启动器只在浏览器回退路径尝试 DWM，避免 20 秒空等。
