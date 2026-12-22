# CR-20261222-393 · 侧边栏「插件」下方改为「项目 / 最近」：折叠、筛选、新建项目与最近会话

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261222-393 |
| 项目版本 | v0.303.4 → v0.304.0 |
| 变更类型 | feat（前端侧边栏信息架构：项目与最近会话） |
| 日期 | 2026-12-22 |
| 责任人 | A（前端 / 交互） |
| 关联里程碑 | M1 内测 · 侧边栏体验 |
| 关联 CR | CR-332（Codex 式侧边栏：项目模块 / 历史对话）、CR-369（服务端会话 / `project` 字段）、CR-383（知识库入口）、CR-384（设置中心）、CR-390（上下文浮层紧凑化） |
| Git commit | 见包含此文件的提交 |

## 1. 背景与反馈

用户附两张参考截图（WorkBuddy 侧边栏）并说明「插件下面这么构建」：

- 「插件」下方分区为「项目」（标题带折叠箭头；右侧筛选图标与 `+` 图标，`+` 悬停提示「新建项目」）→ 没有项目时显示「没有项目」；
- 再下方是「最近」→ 没有会话时显示「无聊天」。

IDCA 原侧边栏把业务模块（文档审查 / 法规检索 / …）直接列在「项目」标题下，并用「历史对话」展示最近 5 条审查记录；语义与参考不一致，也不是用户自己的项目 / 最近对话。本 CR 按参考重构这一区域，并接上现有服务端会话的 `project` 字段，使功能有真实数据支撑。

## 2. 变更内容（`apps/web/src/components/AppShell.tsx`、`apps/web/src/app/page.tsx`）

### 2.1 项目

- 新状态：`storedProjects`（本机新建项目名，`localStorage.idca.projects.v1`，最多保留 30 个）+ 从最近 30 条服务端会话的 `project` 字段归并出的项目名；大小写不敏感去重，按中文排序。
- 分区标题行：左侧「项目」+ 折叠箭头（点击收起 / 展开项目列表，`aria-expanded` / `aria-controls`）；右侧筛选图标（切换项目筛选输入，`aria-pressed`）、`+` 图标（悬停 `TooltipHint` 显示「新建项目」）。
- 筛选输入 `筛选项目`：按项目名包含过滤；无匹配显示「没有匹配的项目」；无任何项目显示「没有项目」。
- 项目行：点击切换 `activeProject`，仅将下方「最近」过滤为该项目的会话；再次点击取消；标题属性说明用途，`aria-pressed` 标记选中。
- 新建项目：`+` 打开居中弹窗「新建项目」（`role=dialog`、Esc 关闭、点遮罩关闭）；名称必填、折叠空格、最多 40 字、同名去重；保存到本机项目名册后跳转 `/?project=<名称>` 开始新对话：
  - 对话页初次 mount 读取 `?project=` 并填写 composer 的项目名（截断 120 字）；发送时仍走既有 `project` 请求字段，服务端会话持久化该字段。
  - 若恢复 `?session=` 且会话带 `project`，同步把 composer 项目名设为该值。
  - 会话消息处理结束（`finally`）派发 `window` 事件 `idca:sessions-updated`；AppShell 监听并重新拉取最近会话，侧边栏即时更新。
- **合规工具保留**：原业务模块不删除，收进「最近」下方可折叠的「合规工具」（默认收起）以保留数据资产 / 审计日志 / 安全事件等入口；`active` 高亮继续生效。

### 2.2 最近

- 数据改为 `listAssistantSessions(30, 0)`：不再为侧边栏调用 `listReviews`；移除 `history` / `ReviewSummary` / `REVIEW_ROLES` 与「历史对话」逻辑。
- 展示最多 5 条最近助手会话（按服务端返回顺序），链接 `/?session=<id>` 可恢复会话；标题为空时显示「未命名对话」；空态显示「无聊天」。
- 选中项目过滤时只显示 `session.project === activeProject` 的会话，标题右侧出现「全部」清除过滤。
- 挂载用户变化时重新拉取；监听 `idca:sessions-updated` 事件；任何登录角色都可读取自己的会话（不再要求 review:read）。

### 2.3 其他

- 新建项目弹窗在 AppShell 内渲染，样式沿用现有卡片 / 输入 / 按钮 tokens；Esc 监听 `useEffect`；`useMemo` 合并项目名。
- 无后端 / 接口 / 数据库 / 配置 / Prompt 变化；`AssistantSessionSummary.project` 与 `listAssistantSessions` 为既有能力（CR-369）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `AppShell.tsx`（侧边栏项目 / 最近区、项目弹窗、会话拉取）；`page.tsx`（读取 `?project=` / 恢复会话 project、完成后派发刷新事件） |
| 接口 API | 否 | 复用 `GET /api/v1/assistant/sessions`；无新增 |
| 数据模型/迁移 | 否 | 无；`project` 字段已有 |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 最近会话仅调用本人会话接口；新建项目仅存本机项目名（不含文件内容） |
| 移动端 | 是（间接） | 移动菜单保持原状（模块入口仍在）；桌面侧栏结构变化 |

## 4. 兼容性与迁移

- 无迁移。原侧边栏的「历史对话」（审查记录）不再展示；审查记录仍可从 `/workbench` / `/library` 进入。业务模块收进「合规工具」折叠区（默认收起），链接、权限过滤与原高亮不变。
- 项目名：服务端会话已有 `project` 字段直接显示；本机新建但尚无会话的项目名只存在浏览器 localStorage，不跨设备同步；首次发消息后服务端会话会记录项目名。
- 旧 localStorage（`idca.sidebarCollapsed`、`idca.uiPrefs`）与配色主题不受影响。

## 5. 验证方式与结果

- `npx tsc --noEmit`：通过。
- `python scripts/check_changelog.py --mode all`：通过（并行 CR-394 的索引补齐后复验）。
- 未新增后端测试（纯前端交互）；最近一次全量回归 **927 passed, 6 skipped**（CR-387 收尾）；本次只改前端，未重跑后端全量。
- 无浏览器自动化 E2E / 截图验收；交互（折叠、筛选、新建弹窗、跳转 `?project=`、会话恢复）按代码路径与类型检查验证，建议在浏览器实际点击验收。

## 6. 回滚方案

`git revert <本次提交>` 或手改：

1. `AppShell.tsx`：恢复 `history` 状态与 `listReviews(5, 0)` 的 effect；恢复 `REVIEW_ROLES`、`ReviewSummary` 导入；移除 `storedProjects` / `projectOpen` / `projectFilterOpen` / `projectQuery` / `activeProject` / `newProjectOpen` / `newProjectName` / `newProjectError`、`listAssistantSessions` 与会话 effect、项目名 helper 与新建项目函数及弹窗; 把「项目 / 最近 / 合规工具」块恢复为原来的模块列表 + 「历史对话」块；
2. `page.tsx`：移除 `?project=` / 恢复会话 `detail.project` 的 `setProjectName`，移除 `finally` 中 `idca:sessions-updated` 派发。

## 7. 遗留与下一步

- 项目只是「项目名 + 最近会话过滤」：无项目表、无成员 / 权限 / 共享 / 重命名 / 删除 / 归档；本机新建项目名不跨设备同步；无项目内的任务看板。
- 「最近」最多 5 条、未分页；排序依据服务端会话列表顺序；不区分置顶 / 时间分组。
- 原业务模块收进「合规工具」默认折叠，可发现性略低于原侧栏；后续可评估更合适的工具入口。
- 新建项目后带走 `?project=`，但当前页已有会话时是整页跳转（新对话），不会保留未发送草稿。
- 无浏览器 E2E / 视觉回归测试；需要补交互测试与截图验收。

## 8. 决策记录

- **用真实会话 `project` 字段承载项目名**：不新建没有后端的项目实体；本机新建项目名用于空白项目，消息发出后随既有 `session.project` 同步。
- **「项目」点击为筛选最近会话**：让侧边栏项目不是死链接；「全部」恢复显示；新建项目直接带项目上下文开新对话。
- **保留业务模块到「合规工具」折叠区**：避免丢失数据资产 / 审计 / 安全事件等入口；移动端菜单不变。
- **最近改用 assistant sessions 而非审查记录**：语义上与「最近 / 无聊天」一致，也覆盖所有登录角色，不再只限有 review:read 的角色。
