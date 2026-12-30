# CR-20261230-027 · P1-B 任务级深链：影响面板任务、复查提示收件箱与更新单提示列表直达 `/remediation?task=`

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261230-027 |
| 项目版本 | v0.402.1 → v0.403.0 |
| 变更类型 | feat（前端只读深链；无后端逻辑/接口/模型/迁移变更） |
| 日期 | 2026-12-30 |
| 责任人 | A（前端集成） |
| 关联 CR | CR-20261230-010（只读影响清单，原「不提供任务深链」边界）、CR-20261230-012（整改任务 `/remediation?task=` 深链）、CR-20261230-013（精确复查提示闭环），计划 §4.2.3「任务级深链（`/remediation?task=` 已存在，但通知/影响清单目前只链到整改首页；法规页影响面板也有此提示）」 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

CR-20261230-012 已为整改页实现 `/remediation?task=<task_id>` 深链（自动打开对应任务详情，无效深链显示错误并清掉地址参数）。但法规更新影响面板的任务列表只显示文字标题、复查提示收件箱只显示「关联整改任务 N 项」、更新单提示列表只列规则/负责人，用户要从影响清单或提示跳到具体任务仍须手动到整改闭环里查找。

本 CR 在前端三处把已有的任务 ID 接上既有深链：

1. **法规页 `LawUpdateImpactPanel` 受影响整改任务**：任务标题变为链接 `/remediation?task=<task_id>`，说明文字由「本面板不提供任务深链」改为「点击任务标题可在整改闭环打开对应任务；本面板只读，不修改任务」；
2. **工作台复查提示收件箱 `NoticeCard`**：「关联整改任务」改为按 `task_ids` 逐个列出短 ID 链接（前 8 位；无任务仍显示「0 项」）；
3. **法规页更新单提示列表**：当 `task_ids` 非空时新增「关联整改任务：任务 xxxxxxxx、…」链接行。

**范围边界**：纯前端只读链接，不改后端接口/字段/权限/数据、不加动作按钮、不改提示状态机；不处理大租户限流、站外通知投递、Action 按负责人限制或可能相关折叠区里的任务链接。

## 2. 实现

### `apps/web/src/app/law/page.tsx`

- `LawUpdateImpactPanel` 受影响整改任务列表：`<span>` 标题替换为 `<Link href={`/remediation?task=${encodeURIComponent(task.task_id)}`} className="wrap-anywhere text-ink underline underline-offset-4 hover:text-accent">`；任务状态标签、责任人、到期日、规则信息保持原样。
- 任务列表说明文案改为「点击任务标题可在整改闭环打开对应任务；本面板只读，不修改任务。」（保留「整改闭环」链接）。
- 更新单复查提示列表：在「规则：…」行之后，若 `notice.task_ids.length > 0`，渲染「关联整改任务：任务 `<id 前 8 位>`、…」，每条为 `/remediation?task=<encodeURIComponent(id)>` 链接（`font-mono` 下划线样式，与审查链接一致）；无任务不渲染该行。

### `apps/web/src/components/LawImpactNoticeInbox.tsx`

- `NoticeCard` 中 `taskCount` 改为 `taskIds`（过滤空串/非字符串并 `trim`）；「关联整改任务」`<dd>` 改为：有任务时逐个渲染 `taskId.slice(0, 8)` 链接（`/remediation?task=<encoded>`），无任务显示「0 项」；其余负责人、规则摘要、状态、动作表单不变。
- 未在提示卡片内增加任何写操作或状态变更；任务链接仅导航。

### `apps/web/src/lib/types.ts`

- 更新 `LawImpactTask` 注释为「只读；可经 `/remediation?task=<task_id>` 打开对应任务」，与实现一致。

### 后端/接口/数据

- 无改动：`/api/v1/law/updates/{id}/impact` 已返回 `tasks[].task_id`，`/api/v1/law/impact-notices` 已返回 `task_ids`；数据库与迁移（head `0099_revision_finding_dispositions`）不变。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `apps/web/src/app/law/page.tsx`、`apps/web/src/components/LawImpactNoticeInbox.tsx`、`apps/web/src/lib/types.ts`（仅注释） |
| 接口 API | 否 | 复用既有 `task_id` / `task_ids` 字段 |
| 数据模型/迁移 | 否 | 无迁移，head 仍 `0099_revision_finding_dispositions` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 链接只读；目标页 `/remediation?task=` 自身仍按权限与租户过滤，无效任务显示既有错误提示 |
| 审计 | 否 | 无新增审计事件 |

## 4. 兼容性与迁移

- 纯前端链接增强，不改变接口或数据结构；旧提示/影响清单数据里的 `task_ids` 若为空，收件箱显示「0 项」、更新单提示列表不渲染任务行，与旧版一致。
- 任务 ID 经 `encodeURIComponent` 编码后拼入查询串；`/remediation` 页对 `task` 参数做了长度截断与容错（既有 `readStateFromUrl`），无效或已删除任务会进入既有错误提示，不影响页面其余部分。
- 无数据迁移与回滚数据步骤。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 前端类型检查 | `apps/web` 下 `npx tsc --noEmit` | 通过（未运行 `next build`） |
| 深链目标 | 代码核对 `remediation/page.tsx::openDetail`（既有 CR-012）：`?task=<id>` 自动加载详情，无效深链显示错误并清掉参数 | 既有实现，本批未改动 |
| 三处链接 | 代码走查：影响面板任务标题链接、收件箱 `task_ids` 逐个链接、更新单提示列表任务行；`encodeURIComponent` 编码 | 未做真实浏览器点击验收（见下） |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --check` | 均通过（版本 0.403.0） |

未覆盖：未启动真实前后端在浏览器中点击三处链接验证任务详情自动打开（沿用既有 `/remediation?task=` 实测结论）；未重跑后端测试套件（本批未改后端）；未做 `next build`（共享环境约束）。

## 6. 回滚方案

1. 代码：`git checkout -- apps/web/src/app/law/page.tsx apps/web/src/components/LawImpactNoticeInbox.tsx apps/web/src/lib/types.ts`。
2. 版本与记录：三处版本号回退到 `0.402.1`，删除本 CR，回退 `docs/changelog/README.md` 索引行、`STATE.md`、`docs/产品与功能完善计划-20261229.md` 对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
3. 无数据/接口回滚步骤。

## 7. 遗留与下一步

- P1-B 第三阶段仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制；「可能相关」折叠区候选目前无任务关联（其 finding 未精确匹配，不强行关联任务）。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- Phase 4 检索范围/按日查看/案例法条关联、Phase 2 剩余、Phase 5 5 人试点/模块拆分待续；代码审核余量 medium 38 / low 31 未变。

## 8. 决策记录

1. **复用既有 `/remediation?task=` 深链，不新增路由或弹窗**：整改页已实现 `?task=` 自动打开任务详情、无效 ID 容错与关闭详情清理参数；影响面板与提示卡片只需给出链接，避免重复实现任务详情。
2. **提示卡片用短 ID（前 8 位）展示**：提示载荷只有 `task_ids` 没有任务标题，短 ID 足够在卡片上辨认并可点击；完整 ID 仍在 `href` 中，不引入额外请求去反查标题。
3. **只读导航，不加动作**：影响面板与提示卡片继续不提供任务状态动作；动作仍由整改闭环页按权限处理。
