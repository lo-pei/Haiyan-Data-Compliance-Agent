# CR-20261223-409 · 额度光柱按余量变长 / 去数字 + 快捷操作新图标 + 项目/会话右键菜单（重命名、置顶、未读、分享、复制、归档、永久删除）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261223-409 |
| 项目版本 | v0.313.1 → v0.314.0 |
| 变更类型 | feat（额度可视化 / 快捷操作 UI / 侧栏项目与会话管理） |
| 日期 | 2026-12-23 |
| 责任人 | A（前端 / 交互） |
| 关联里程碑 | M1 内测 · 侧栏项目与会话管理 |
| 关联 CR | CR-405（右键菜单 / 排序 / 置顶）、CR-407（∞ 光柱额度）、CR-408（额度提示）、CR-406（导航 / 个性化） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户反馈（附聊天右键菜单截图）：

1. 光柱长度取决于剩余额度：剩余越多光柱越长，剩余越少越短且跑得越快；**不再显示数字**。
2. 快捷操作的 UI 换一个。
3. 右键目录中的项目 / 会话呈现图片中的内容：**重命名、置顶、标记为未读、分享、复制、Archive、永久删除**，并丰富对应功能。

## 2. 变更内容（`AppShell.tsx`、`app/page.tsx`）

### 2.1 ∞ 光柱额度（`QuotaBalance`）

- 新增 `remainingRatio = remaining / limit`；亮段 dash 长度改为随余量变化：`lightLength = max(5, round(remainingRatio * 70))`，`strokeDasharray = `${lightLength} ${100 - lightLength}``（pathLength=100）；余量越多光柱越长，越少越短。
- 速度沿用 CR-407：`animationDuration = max(0.55, 2.8 - usedRatio * 2.2)` 秒；颜色沿用蓝（used<2/3）/橙（≥2/3）/红（≥0.9）并随使用比例变化。
- **移除可见数字 span**（原 `remaining` 数字）；hover 提示文本改为 `今日剩余优化额度 · {status}`（不再显示数字，字号 10px 右对齐保持 CR-408 修复）；`aria-label` 仍含 `{remaining}/{limit}` 供屏幕阅读器 / 无障碍识别。

### 2.2 快捷操作 UI（`app/page.tsx`）

- composer 的「快捷操作」触发按钮图标从闪电改为星芒（sparkle 双星）线框；菜单顶部增加小标题「快捷操作」（10px muted）。菜单结构 / 功能（Skill 技能、MCP 连接器、压缩上下文）不变。

### 2.3 项目 / 会话右键菜单与本地管理（`AppShell.tsx`）

- 状态与 localStorage（新增键）：
  - `projectRenames` (`idca.projectRenames.v1`)：项目原名小写 → 显示名称。`projectDisplay(raw)` / `sessionProjectKey(session)` 用别名派生项目名、activeProject 过滤、归档过滤。
  - `sessionTitles` (`idca.sessionTitles.v1`)：会话 id → 本地显示标题；`sessionDisplayTitle(session)` 优先用覆盖名。
  - `sessionUnread` / `projectUnread` (`idca.sessionUnread.v1` / `idca.projectUnread.v1`)：未读 id 数组。
  - `sessionArchived` / `projectArchived` (`idca.sessionArchived.v1` / `idca.projectArchived.v1`)：归档 id/项目 key 数组。
  - `sidebarNotice` + timer（底部居中小 toast，2.2s 自动消失）；`renameTarget` / `renameValue` / `renameError` 弹窗状态；`archiveOpen`。
  - 这些状态在挂载时读 localStorage；初次无值时为空 / 默认。
- 右键菜单（项目 / 最近行）从 2 项扩展为（按截图层级）：**重命名、置顶/取消置顶、标记为未读/已读、分享、复制、Archive/取消归档、永久删除**（红）；菜单加宽 `min-w-[156px]`，菜单 y 坐标 clamp 改为 `innerHeight-268`。菜单项/状态根据 pinned / unread / archived 动态切换文案。
- 功能实现：
  - **重命名**：点击菜单项打开新 `重命名对话 / 重命名项目` 弹窗（input 默认当前名，80 字内、空值报错、Esc / 点遮罩关闭、取消 / 保存）。会话保存本地标题覆盖；项目批量更新 `projectRenames`、本机名册中旧显示名、order/pins/unread/archived、activeProject；同名校验（除自身外已有名字则报错）。
  - **置顶 / 取消置顶**：沿用 `togglePinned`（写入 pins，`orderWithPins` 排前）。
  - **标记为未读 / 已读**：session 写 `sessionUnread`；project 写 `projectUnread`（小写 key）。未读在最近 / 项目行标题尾显示蓝色小点（`ml-auto bg-[#3b82f6]`，保留原先去掉 bullet 的决定，只有未读才出现），未读的会话文字加粗；点击会话链接自动 `markSessionRead` 清除未读。
  - **分享**：构建 `【海晏对话/项目】{label}\n{origin}/?session=id 或 /?project=...`；若系统支持 `navigator.share` 则调用分享，否则复制文本到剪贴板并 toast「分享内容已复制到剪贴板」。
  - **复制**：复制该会话/项目的链接（`window.location.origin/?session=...` / `?project=...`）到剪贴板，toast「链接已复制」；`navigator.clipboard.writeText` 失败时回落 textarea + execCommand。
  - **Archive / 取消归档**：session 写 `sessionArchived` 隐藏出「最近」；project 写 `projectArchived` 隐藏项目且隐藏其会话出「最近」；取消归档恢复。侧栏新增「归档 N」折叠区（`archiveOpen`，在最近下方）；归档项目 / 会话以淡色列表显示，点击归档项目取消归档并设为 activeProject，点击归档会话链接取消归档并打开；归档项右键同样显示菜单（Archive 标签显示「取消归档」）。
  - **永久删除**：复用 `deleteTarget` 确认弹窗（按钮文字改为「永久删除」）；session 调用既有 `DELETE /assistant/sessions/{id}` 并清理 order/pins/unread/archived/title 本地映射；project 写入 hiddenProjects + 清理本机名册/order/pins/unread/archived/activeProject（项目会话仍保留在最近，沿用既有语义）。
  - 删除确认弹窗 / 右键菜单 / 新建项目 / 账户菜单等互不冲突；菜单关闭条件保留（遮罩点击 / 右键 / 滚动 / Esc）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `AppShell.tsx`（额度 dash 长度 / 数字移除、状态与 6 个 localStorage 新键、projectDisplay/sessionDisplayTitle、配额、右键菜单、Rename modal、归档区、toast、分享/复制/未读/归档处理、清理逻辑）；`app/page.tsx`（快捷操作图标 + 菜单小标题） |
| 接口 API | 否 | 复用既有 `DELETE /api/v1/assistant/sessions/{id}`；无新增 |
| 数据模型/迁移 | 否 | 无 |
| 配置/环境变量 | 否 | 无 |
| 权限/安全 | 是（本地数据） | 重命名 / 未读 / 归档 / 分享文本 / 复制 / 项目删除归类均本机 localStorage；永久删除会话走原服务端归属校验；无新增服务端权限 |
| 分享 | 是 | 仅 Web Share 或复制文本；**无服务端公开分享链接**（`?session=` 仅当前账号可访问；项目链接依赖本机项目名册） |
| 存储 | 是 | 新增 localStorage 键 6 个 + 归档/未读数组（见上） |

## 4. 兼容性与迁移

- 无迁移；旧 localStorage 键不变。
- 重命名 / 未读 / 归档 / 置顶是**本机账号侧栏偏好**（不跨设备同步）；服务端会话标题、project 字段不随本地重命名改变。删除会话仍服务端永久删除。
- 归档项目会让其会话从「最近」列表隐藏（仍存在服务器）；取消归档后恢复；归档会话可从归档区取消归档。
- 光柱长度现在按剩余比例（5–70 / 100）变化；颜色/速度阈值不变；没有可见数字时仍可通过 hover 状态颜色与 aria-label 获取信息。
- 右键菜单选项增加后高度变大，y 坐标限制已调整，避免贴底溢出。
- 快捷操作图标改 sparkle 后 aria-label / 功能入口不变。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过；`python scripts/check_changelog.py --mode all`：通过。
- Electron remote debugging（CDP）实测：
  - Quota：`aria-label` 文本为「今日剩余优化额度 · 额度充足」（无可见数字 span）；`.quota-flow-light` `stroke-dasharray="55 45"`（39/50 剩余 → 55/100）与 `animationDuration="2.32s"`。
  - 最近项右键菜单项 = `["重命名","置顶","标记为未读","分享","复制","Archive","永久删除"]`；点击「重命名」出现 aria-label=重命名对话 dialog，输入框初值为原标题。
  - 点击「标记为未读」→ localStorage `sessionUnread` 含 id、行出现未读点、菜单项变「标记为已读」；再次点击恢复。
  - 重命名输入「测试临时标题」保存 → `sessionTitles` 存储并侧栏显示；再改回原标题恢复。
  - 点击 Archive → archived localStorage 有 id，最近列表隐藏该会话；侧栏「归档1」出现；展开归档可找到链接，右键菜单变「取消归档」；点击取消归档后恢复最近显示。
  - 快捷操作触发按钮 svg path 变为星芒新 path；菜单打开首行文本为「快捷操作」。
- 未自动化验证：项目右键重命名/归档/未读（当前测试数据无项目）、分享实际 `navigator.share` / 剪贴板写入、复制 toast、永久删除确认、跨设备同步（本身为本机偏好）。
- 无后端 / 数据 / 迁移变更；最近一次后端全量 **927 passed, 6 skipped**。

## 6. 回滚方案

`git revert <本次提交>`；手改：恢复 quota `strokeDasharray="18 82"`、保留数字 span / 旧 tooltip 数字，恢复快捷操作闪电 path 并去掉菜单标题；删除新增 localStorage 状态读取与 handlers、归档区 / toast / 重命名弹窗、contextMenu 7 项，恢复 2 项菜单与 `startSidebarItemDrag` 等原逻辑。

## 7. 遗留与下一步

- **本机偏好，不跨设备同步**：session title override、project rename、unread、archive、pin、order 都只存在 localStorage；不同浏览器/设备看到原服务端数据。
- **分享不是真正公开链接**：`/?session=` 仅当前账号可访问，`/?project=` 依赖本机项目名册；未实现服务端匿名分享或权限分享。
- 会话重命名只影响侧栏显示（服务端 `assistant_sessions.title` 未改）；刷新 / 其他页面 / 审计仍可能用原标题。项目重命名用别名映射，原始 session.project 未改。
- 归档仅本地隐藏；无跨设备同步，也无自动归档 / 保留期；归档项目会话不再出现于最近，取消后可恢复。
- 项目永久删除仅移除本地项目归类（会话仍留在最近），与「永久删除」字面不完全一致；如需连会话一起删除须另加明确确认并批量 DELETE。
- 右键菜单没有实现截图里其它项（在新窗口中打开 / 移至分区 / 创建聊天分支 / 复制子菜单）及字母快捷键 R/P/U/W/A；按用户本轮列出的 7 项为准。
- 未做项目级菜单的 CDP 验证（测试库无项目）；未做键盘导航 / 触屏长按。
- 数字移除后只用颜色与光柱长度表达额度；色弱用户需要依赖 aria-label / tooltip 状态。
- `projectRenames` 旧别名链可能随多次重命名变复杂；重命名后的项目在本机名册中写新名，但原 session.project 未同步，如后续全量刷新/其他设备可能再现旧项目别名。

## 8. 决策记录

- **光柱长度 = remainingRatio × 70%（最小 5%）**：按用户要求「余量越多光柱越长」，同时保留 5% 下限可见；速度用 usedRatio 反向公式延续 CR-407。
- **去除所有可见数字**：移除数字 span，tooltip 只显示状态；`aria-label` 保留数量，不改变无障碍信息。
- **重命名 / 未读 / 归档 / 分享为本地 + 客户端能力**：不新增服务端表 / 接口；永久删除的会话仍走既有服务端 DELETE。
- **右键菜单统一为 7 项**：项目 / 会话相同顺序；Archive 在中段，永久删除红色在底部；当前归档项显示「取消归档」。
- **项目重命名用别名映射**：不用批量修改历史会话，保持原 project 字段不变；显示层统一映射。
- **快捷操作改星芒 + 标题**：保留原菜单布局和功能，只换触发图标与加小标题。
