# CR-20261230-012 · Phase 4：工作台“继续处理”入口（待复核 / 临近到期 / 上次中断）

## 元信息

| CR 编号 | CR-20261230-012 |
| --- | --- |
| 项目版本 | v0.389.0 → v0.390.0 |
| 变更类型 | feat（工作台只读“继续处理”汇总接口、顶栏入口、整改任务深链；无迁移） |
| 日期 | 2026-12-30 |
| 责任人 | A（集成 / 真实数据与浏览器验证；协作者 continue-backend、continue-ui） |
| 关联 CR | CR-20261230-003（首页未读提示）、CR-20261230-006（文件问答）、CR-20261230-010（法规影响清单）、产品建议书 Phase 4 P4-UI、计划第 181 行 |
| Git commit | 见包含此文件的提交 |

## 目标与范围

产品建议书 Phase 4 的 P4-UI 要求工作台提供“继续处理”入口：最多 3 项，按**待我复核 → 临近到期 → 上次中断**排序；无待办整组收起；从首页到上次未完成的具体问题不超过 2 次点击。

本 CR 交付该入口的第一阶段：

- 新增只读汇总接口，将当前租户中最近待复核的审查、当前用户负责且临近到期/已逾期的整改任务、当前用户最近一次运行失败或取消的助手会话汇总为最多 3 个可点击入口。
- 在工作台入口（`/new`，侧栏“工作台”实际落点）与文档审查页（`/workbench`）顶部展示；无待办整组收起，错误只在组内提示并可重试。
- 为整改任务增加 `?task=<id>` 深链，从入口一次点击直接打开具体任务详情，形成“首页 → 工作台 → 具体待办”的 2 次点击路径。
- 只读、无数据库迁移；不新增通知/待办表，不改变审查、finding、整改任务、助手会话或法规数据。检索范围/按日查看、案例法条关联、窄屏与其他界面连续性仍属 Phase 4 后续。

> 语义边界：`Review` 目前没有“指派人/负责人”字段，因此 review 项是当前租户最新一条“已完成且仍有待复核结论”的审查，不声称“指派给我”；整改任务和助手会话严格按当前用户邮箱/用户 ID 筛选。详见下文“边界”。

## 1. 实现

### 后端

- 新增 `src/idca/domains/workbench_next.py`：`collect_continue_items(session, *, user, now=None)`，固定顺序，每类最多一条；`ContinueItem` 使用 `kind / target_id / title / detail / href / badge / timestamp`。
- 新增 `GET /api/v1/workbench/continue`（`src/idca/api/routers/workbench.py`，在 `main.py` 注册）：登录用户 `CurrentUser` 即可调用；权限不足只省略对应条目，不返回 403。
- **review（待复核）**：仅当 `is_superuser` 或角色含 `review:read` 时计算。当前租户最新一条 `status=completed` 且至少有一条 `Finding.status=pending` 的审查（`created_at desc, id desc`），统计其全部待复核结论数。不按 `created_by` 或当前用户过滤（无审查指派人模型）。`href=/reviews/{id}`，`badge=待复核`。
- **remediation（临近到期）**：仅当 `is_superuser` 或角色含 `workflow:read` 时计算。当前租户、`owner_email` 与当前用户邮箱忽略大小写相等、状态为 `open / in_progress / pending_review`（排除 `verified / closed`）、`due_at` 非空且不晚于 `now(UTC)+7 天`；逾期任务同样纳入。取 `due_at` 最早一条（并列按 id）。`badge` 区分“已逾期/临近到期”；`href=/remediation?task={quote(id, safe="")}`。
- **assistant（上次中断）**：当前租户、当前 `user_id` 的助手会话；按会话 `updated_at` 倒序遍历，用窗口函数取每个会话最新一条运行（`created_at desc, id desc`），取最新一个最新运行状态为 `failed` 或 `cancelled` 的会话；最新运行为 `running` 或 `completed` 的会话不算。仅本人会话，超级管理员也不例外。`href=/?session={quote(session.id, safe="")}`，`badge=上次中断`，`detail` 区分“失败/已取消”。
- 时间统一归一为 UTC aware 后比较与输出（SQLite 读回的 naive 时间按 UTC 处理）；URL 参数整体 quote。接口纯只读，不写审计。
- `src/idca/api/schemas.py` 新增 `WorkbenchContinueItemRead` / `WorkbenchContinueRead`，并校验 `timestamp` 输出带时区。

### 前端

- `apps/web/src/lib/types.ts` 新增 `WorkbenchContinueKind`、`WorkbenchContinueItem`、`WorkbenchContinue`；`apps/web/src/lib/api.ts` 新增 `getWorkbenchContinue()`（GET `/api/v1/workbench/continue`）。
- 新增 `apps/web/src/components/WorkbenchContinuePanel.tsx`：
  - 挂载后自动加载一次，`requestSeq` + `mountedRef` 防陈旧响应/卸载后更新；无数据且无错误时返回 `null`，整组收起；加载中保持安静，不产生大块占位。
  - 展示“继续处理”标题、最多 3 个 Next `Link` 卡片（badge / title / detail / 按类别标注的本地时间：审查时间、到期时间、中断时间），保持后端返回顺序与数量，不重排、不截断、不自行拼链接。
  - 请求失败仅在组内显示 `role="alert"` + 错误消息 + “重试”按钮；重试不阻塞工作台其他内容。时间仅在客户端加载后渲染，避免水合差异。
- 接入 `apps/web/src/app/new/page.tsx`（工作台落地页）与 `apps/web/src/app/workbench/page.tsx`（文档审查页）顶部，均在统计/功能卡片之前。
  - 侧栏“工作台”当前落点是 `/new`，因此在 `/new` 顶部展示后，从首页 `/` 只需“工作台”一次点击、再点具体条目一次，共 2 次点击即可到达待办。
- 整改任务深链（`apps/web/src/app/remediation/page.tsx`）：
  - 仅挂载后读取 `?task=`（不在首次渲染读 window），等权限与首次列表请求就绪后调用现有 `openDetail` 一次；失败走现有错误提示并清理无效深链；打开后 URL 保留 `task=<selected.id>`，关闭详情移除；用户主动打开其他任务时放弃尚未完成的深链响应。
  - 列表筛选/分页地址栏写回逻辑保持原有行为，仅追加 `task` 参数；原有筛选、新建、批量与详情操作不变。

### 测试与校验

- 新增 `tests/test_workbench_continue.py` **15 项**：401/空结果；三类齐全固定顺序且最多 3；部分类型省略；review 的 completed+pending 最新选择、同刻 id 兜底、更晚无 pending 排除、运行中/其他租户排除、标题回退与计数、权限缺失只省略；remediation 邮箱大小写、逾期/临近、超过 7 天（含精确边界）、verified/closed 排除、其他 owner/租户排除、最早到期及 id 兜底、href 编码；assistant 最新 failed/cancelled 入选、最新 completed/running 不入选、仅本人与超级管理员不例外、排序兜底、href 编码；UTC 带时区输出；只读性（相关 7 表计数与业务字段前后不变、无新增审计）。
- Lead 复核：`tests/test_workbench_continue.py` + `test_health.py` + `test_schema_guard.py` + `test_open_api_versioning.py` **28 passed**；`npx tsc --noEmit`、`py_compile`、`ruff check`、`check_changelog.py --mode all` 均通过；最终版本健康检查见下。

## 2. 真实验证

测试前备份：`var/backups/idca-before-workbench-continue-uitest-20261230T143148.db`。真实库 head 保持 `0096_revision_confirmations`（无迁移）。

### 真实数据准备（通过真实 API / 服务）

1. **待复核审查**：沿用真实库中最新 completed 且仍有 pending 的审查 `27476d9d-6eff-48f2-a4cc-52622297927e`（`eval-t10-10-20261224231438.txt`，15 条待复核）。未修改审查/finding。
2. **临近到期整改任务**：以当前租户管理员 `lopei20020126@gmail.com` 调用 `POST /api/v1/remediation/tasks` 创建手工任务 `789b9235-df9b-4f80-9f52-b865fc9d598b`（`P4继续处理-临近到期整改验证`，owner 为本人，状态 open，due `2027-01-01T07:32:05Z`，距当前约 2 天）。
3. **上次中断助手会话**：调用真实 `POST /api/v1/assistant/sessions/smy1nzp2mnqwd/fork` 生成会话 `asst_5f126007ba9b466e`（标题“P4继续处理-上次中断验证”）；写入一条测试用 `running` 运行 `run_cont_cb56591b5518`，再调用真实取消接口 `POST /api/v1/assistant/runs/{run_id}/cancel`，运行落为 `cancelled`，错误“本次运行已取消。”。

准备前 `GET /api/v1/workbench/continue` 只返回 1 项 review；准备后返回 3 项，顺序为：

| 顺序 | kind | target_id | badge | detail |
| --- | --- | --- | --- | --- |
| 1 | review | `27476d9d-6eff-48f2-a4cc-52622297927e` | 待复核 | 尚有 15 条审查结论待复核 |
| 2 | remediation | `789b9235-df9b-4f80-9f52-b865fc9d598b` | 临近到期 | 责任人是你 · 请尽快处理 |
| 3 | assistant | `asst_5f126007ba9b466e` | 上次中断 | 上次运行已取消，可继续该会话 |

### 真实浏览器（Headless Chrome，登录态，1464×940）

- 首页 `/` → 点击侧栏“工作台”到 `/new`（1 次点击）→ 页面顶部显示“继续处理”3 张卡片，含对应 badge、标题、说明与本地时间（审查时间 / 到期时间 / 中断时间）→ 点击“临近到期”整改任务卡片（第 2 次点击）→ URL 为 `/remediation?task=789b9235-df9b-4f80-9f52-b865fc9d598b`，右侧自动打开该任务详情（标题、状态“待处理”、责任人、到期日、来源与描述均正确）。无控制台错误。
- 直接打开 `/workbench` 顶部同样显示 3 项；点击 review 卡片 → `/reviews/27476d9d-6eff-48f2-a4cc-52622297927e` 并展示对应审查与待复核；点击 assistant 卡片 → `/?session=asst_5f126007ba9b466e` 并加载该会话的真实对话内容。三者均无控制台错误。
- 状态验证（通过 CDP 拦截 `*/workbench/continue` 的响应，仅验证前端渲染）：返回 `items=[]` 时，“继续处理”整组不渲染（标题数 0、无错误提示，页面其余正常）；返回 500 时，组内显示真实错误消息与“重试”按钮且页面不崩；取消拦截后重新加载，真实 3 项恢复。空数据与错误路径另由新增后端单元测试与前端类型检查覆盖。
- 截图保存在执行机 `%TEMP%\idca-workbench-continue\`（未进仓库）：`ui-new-panel.png`、`ui-remediation-detail.png`、`ui-workbench-panel.png`、`ui-empty-workbench.png`、`ui-error-new.png` 等。

### 清理与恢复

- 测试后从备份恢复真实库，并删除 `var/_ui-token.txt`、关闭测试 Chrome/调试端口。恢复后：文档 12 / 审查 12 / finding 190 / 整改任务 2 / 助手会话 2 / 助手运行 13 / 法规更新单 0 / 法规问答记录 0 / 报告快照 0 / 修订稿复查 0；head `0096_revision_confirmations`。未新增文档存储目录。
- 测试准备阶段产生的会话、运行、整改任务与相应审计记录均已随备份恢复移除。

## 3. 文件与回滚

- 新增：`src/idca/domains/workbench_next.py`、`src/idca/api/routers/workbench.py`、`tests/test_workbench_continue.py`、`apps/web/src/components/WorkbenchContinuePanel.tsx`、本 CR。
- 修改：`src/idca/api/main.py`、`src/idca/api/schemas.py`、`apps/web/src/lib/types.ts`、`apps/web/src/lib/api.ts`、`apps/web/src/app/workbench/page.tsx`、`apps/web/src/app/new/page.tsx`、`apps/web/src/app/remediation/page.tsx`、`docs/产品与功能完善计划-20261229.md`、`docs/changelog/README.md`、`docs/changelog/STATE.md`、`README.md`、`pyproject.toml`、`src/idca/__init__.py`、`uv.lock`。
- 无数据库迁移；回滚只需还原上述代码、文档与版本文件（测试数据已恢复）。
- 本次未单独 git commit/push；工作区含并行未提交改动。

## 4. 边界与后续

- **review 不是按人指派**：当前 `Review` 无审查负责人字段，因此 review 入口展示当前租户最新待复核审查，可能由他人发起；不把它标成“指派给我”。后续如引入审查分派/负责人，可在此接口统一按人过滤。
- **整改任务**只展示 `owner_email` 等于当前登录邮箱的未关闭任务，最多取最早到期一条；`7 天`为硬编码窗口；未分配责任人的任务不会出现；不替代既有的逾期/升级通知与整改页面提醒。
- **助手会话**只将“最新一条运行状态为 failed/cancelled”的会话视为上次中断；最新运行仍 running 的会话、以及历史失败但最新运行已完成的会话都不会出现；未展示具体失败原因或错误消息。
- **最多 3 项**由每类各一条实现；同一类有更多待办时不提供分页/展开。
- 审查入口为租户共享；整改入口为个人；助手入口为个人。权限不足只省略对应条目，接口仍 200。
- 整改深链只在直接加载或由其他页面进入时自动打开；若已在 `/remediation` 页面内仅通过客户端查询参数从 `task=A` 改为 `task=B`，不会自动切换详情（当前入口均从其他页面进入）。任务 ID 超过 128 字符会被截断并按无效深链处理。
- 深链/空态/错误态的前端验证部分使用了 CDP 响应拦截；后端真实数据与真实浏览器已分别验证。未在 PostgreSQL/多浏览器/屏幕阅读器下验证，未做真实并发竞态测试。
