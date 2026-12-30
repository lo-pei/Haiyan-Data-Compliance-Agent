# CR-20261230-008 · P1-A 第一阶段：修订稿复查与逐项比较（不自动结案）

## 元信息

| CR 编号 | CR-20261230-008 |
| --- | --- |
| 项目版本 | v0.385.0 → v0.386.0 |
| 变更类型 | feat（整改任务修订稿复查、关联记录、逐项比较 API、迁移 0095、前端复查面板） |
| 日期 | 2026-12-30 |
| 责任人 | A（集成/生产迁移/真实浏览器验证；协作者 revision-backend、revision-ui） |
| 关联 CR | CR-20261230-007（报告冻结，v0.385.0）、产品建议书三 P1-A、产品与功能完善计划 Phase 3 |
| Git commit | 见包含此文件的提交 |

## 目标与范围

建议书将“带着原问题复查修订稿”列为最有辨识度的功能。本 CR 交付其**第一阶段可运行闭环**：整改任务页上传修订稿，复用现有文档解析与审查队列生成一次新审查，再按**原审查问题的顺序**逐项比较，列出仍需处理、未再次命中、旧规则不可用与新增问题；明确不自动结案、不改整改任务/原 finding 决策。

> 本阶段不包含：人工确认后更新整改状态/验收、报告同步列明原问题与修改前后证据、规则升级原因归因、10 对脱敏稿试点验收。它们保留到后续阶段。

## 1. 实现

### 数据模型与迁移

- 新增 `RevisionCheck`（表 `revision_checks`，`src/idca/platform/models.py`）：`id`、`tenant_id`、`task_id`、`original_review_id`、`new_review_id`、`created_by`、`created_at`。外键分别指向 `remediation_tasks.id` 及原/新 `reviews.id`（`ON DELETE CASCADE`），唯一约束 `uq_revision_checks_tenant_task_new_review(tenant_id, task_id, new_review_id)`，索引覆盖任务最新记录查询。
- 迁移 `0095_revision_checks`（`down_revision=0094_report_snapshots`）：SQLite 真实 upgrade/downgrade 往返通过；PostgreSQL 仅离线 DDL 渲染。真实库已升到 **`0095_revision_checks (head)`**。
- `revision_checks` 只保存关联；比较结果**不落库**，每次读取按新审查实时状态计算；创建/查询不改变整改任务、finding、决策、审查或其事件表。
- 现有 `tests/test_review_citations.py` 与 `tests/test_report_snapshots.py` 的迁移 head 断言更新为 0095，并保留 0094→0093→0092 父链断言。

### 后端服务与 API

- `src/idca/domains/reviews/revision_checks.py`：`RevisionCheckService`、纯函数 `build_comparison`、`derive_status` 及固定中文文案。
  - 新审查由前端复用现有 `uploadDocument` + `createReview` 流程创建；本服务不执行规则、不创建审查。
  - `POST /api/v1/remediation/tasks/{task_id}/revision-checks`（body `{new_review_id}`，201）：要求同时具备 `review:write` + `workflow:write`；任务必须当前租户、`source=="review"` 且 `source_id` 为原审查；原审查必须 `completed`；新审查须当前租户且不能等于原审查。重复同一任务+新审查幂等返回已有记录（仍 201，不新增行、不重复写审计）。
  - `GET /api/v1/remediation/tasks/{task_id}/revision-checks?limit=10`（limit 1..50，新→旧，返回 `{items,total}`）与 `GET /api/v1/remediation/revision-checks/{check_id}`：要求同时具备 `review:read` + `workflow:read`；任务/记录跨租户或不存在统一 404。
  - 状态派生：新审查 `completed` → `ready` + comparison；`failed` → `new_review_failed`（message 标明修订稿审查失败、材料不足，comparison=null）；其他 → `pending`（等待完成，comparison=null）。原审查必须在创建时已完成。
  - 审计：仅首次创建写 `revision_check_created`，detail 仅含任务、原/新审查、check id，不含正文/证据/意见。
  - SQLite 取出的 `created_at` 统一补 UTC 后返回，避免前端按本地时间误读。
- **比较规则**：
  - 原 findings 按审查详情的既有顺序（严重度、rule_id）输出；每条带原复核状态、复核意见、首条证据 quote 与片段序号，`is_task_finding` 标记本任务对应问题。
  - 新审查 findings 按同一顺序处理；旧 rule_id 不在当前内置规则集（`idca.rules.engine.load_rules()` 的规则 id 集合）→ `rule_unavailable`；否则在同 rule 的未匹配新 findings 中按证据相似度/稳定顺序一对一消耗：找到 → `still_present`（附新证据）；找不到 → `possibly_resolved`（note 明确“可能已解决或材料不足、不能自动结案、需人工确认”）。所有未匹配新 finding 按新审查顺序单列为 `new_findings`。
  - `rule_set_changed = original.rule_set_version != new.rule_set_version`，不同时输出规则集版本变化警告；固定 `disclaimer` 说明未命中原因与人工确认要求。
  - 输出模型：`RevisionCheckRead`（原/新审查摘要、状态、message、comparison）、`RevisionComparison`（summary、old_findings、new_findings、rule_set_warning、disclaimer）及嵌套 finding 模型；`summary` 含 original_total/still_present/possibly_resolved/rule_unavailable/new_total。
- 权限依赖新增在 `src/idca/api/deps.py`（`RevisionCheckReadUser`、`RevisionCheckWriteUser`）；路由放 `src/idca/api/routers/remediation.py`；响应 schema 在 `src/idca/api/schemas.py`。

### 前端

- 新增 `apps/web/src/components/RevisionCheckPanel.tsx`，接入 `apps/web/src/app/remediation/page.tsx` 的已选整改任务详情（位于状态操作区之后、通知记录之前）。
  - 仅 `source === "review"` 且 `source_id` 非空时提供复查；其它来源显示说明，不发请求。进入任务读取最近一次复查；若 `pending` 每 2 秒轮询至 `ready`/`new_review_failed`，约 180 秒超时停止并提示去新审查查看、提供“重新查询”；卸载/切任务停止轮询并忽略陈旧响应。
  - 上传表单 accept `.pdf/.docx/.txt/.md/.markdown`；流程固定为 `uploadDocument(file,"auto")` → 仅当 `status==="parsed"` 且 `char_count>0` 才 `createReview` → `createRevisionCheck(taskId, newReviewId)`。上传失败/无文本不创建审查；`createReview` 成功但创建复查失败时保留新审查链接与“重试创建复查”（复用同一 newReviewId）。同一时间只允许一个在途流程，上传/生成审查/等待期间禁用提交；错误仅面板内展示。
  - `ready` 展示：原/新审查文件名与规则集版本、可点击的原/新审查链接、规则集版本警告、五项摘要、按原顺序的原问题卡片（原复核状态与意见、原证据、复查结论/说明、matched 新证据、本任务对应标记）、“新增问题”单列、固定免责声明。`pending`/`new_review_failed` 显示 message 与新审查链接。
  - 面板只调用 `uploadDocument`、`createReview`、`createRevisionCheck`、`listRevisionChecks`、`getRevisionCheck`，**不调用任何整改状态流转、验收、结案或 PATCH 接口**。
  - `types.ts` 增加 Revision 相关类型；`api.ts` 增加 `createRevisionCheck`、`listRevisionChecks`、`getRevisionCheck` 及契约字段。
- 复查使用的新审查会作为一条普通审查记录存在，可在 `/reviews/{new_review_id}` 打开。

## 2. 验证

### 自动检查

- 新增 `tests/test_revision_checks.py` **14 项**：任务/审查校验（非 review 来源、未完成原审查、同/跨租户新审查、同一审查、重复提交）、pending→ready→failed 状态、still_present/possibly_resolved（含免责声明）、同规则旧 2/新 1 与旧 1/新 2 的一对一匹配、新规则、规则集版本警告、旧规则不可用、原顺序保持、创建/读取不改变任务/验收字段/finding 决策/决策历史/事件、租户隔离、读写权限组合、迁移 0095 往返与 PostgreSQL 离线 DDL。
- Lead 最终合并运行（16 个文件）：
  `test_revision_checks.py`、`test_remediation*.py` 10 个、`test_review_remediation.py`、`test_reviews.py`、`test_review_citations.py`、`test_report_snapshots.py`、`test_schema_guard.py`
  → **152 passed, 3 warnings**（均为 Alembic 既有 `path_separator` 弃用提示）。
- `npx tsc --noEmit` → **exit 0**；`py_compile` 新/改模块通过；`check_changelog --mode all` 通过。

### 真实迁移、浏览器 E2E 与恢复

- 迁移前备份：`var/backups/idca-before-revision-checks-20261230T130856.db`；`alembic upgrade head` 把真实 `var/idca.db` 从 0094 升到 **0095_revision_checks**；迁移后、测试前备份：`var/backups/idca-before-revision-ui-20261230T130907.db`。
- 真实场景：以完成的审查 `27476d9d-6eff-48f2-a4cc-52622297927e`（`eval-t10-10-20261224231438.txt`）为原审查，将其 finding `CN-PIPL-24-001` 采纳并转出整改任务 `276740ce-3b57-44f3-9904-304a2cf53410`（`source=review`、`status=open`）；测试修订稿 `eval-t10-10-20261224231438-修订稿.txt`（572 字）在自动化决策段落加入“决策逻辑、不针对其个人特征的选项、便捷的拒绝方式”，并新增敏感个人信息段落（人脸信息、不含单独同意）。
- 真实 Headless Chrome 按整改页正常流程验证：
  1. 打开该整改任务，出现“修订稿复查”面板；上传修订稿并提交。
  2. 页面先后显示原/新审查文件名与规则集版本、等待状态；后台完成新审查后自动展示比较，无需刷新。
  3. UI 摘要：原问题总数 **15**、仍需处理 **12**、未再次命中 **3**、旧规则不可用 **0**、新增问题 **2**。UI 摘要卡显示 5 个计数，原/新审查链接分别指向 `/reviews/27476d9d…` 与 `/reviews/d4b2a795-76c3-4eab-a550-f922505c1eb1`。
  4. 原问题按要求输出在原顺序中；本任务 finding `CN-PIPL-24-001` 带“本任务对应问题”标记、原复核状态“已采纳”、原意见“同意整改-修订稿复查验证”，结论为 **possibly_resolved**（“未再次命中（可能已解决或材料不足，需人工确认）”）；`CN-PIPL-24-003` 也列为未再次命中。新增问题列出 `CN-PIPL-29-001`、`CN-PIPL-30-001`（敏感个人信息相关）。页面显示不自动结案提示与免责声明，无面板 `role=alert` 错误。
  5. API 读取复查详情：`status=ready`，`rule_set_changed=false`，summary 与 UI 一致，task_finding.outcome=possibly_resolved；`created_at` 带 UTC 时区（`2026-12-30T05:17:40.435485Z`），浏览器显示为本地 `13:17:40`。
  6. **只读性验证**：复查创建前后整改任务均为 `open`，`verified_by` 与 `verification_note` 保持空；原 finding 仍为 `accepted`、not changed；审计 `revision_check_created` 恰 1 条。
- **测试后恢复**：停止后端、恢复迁移后/测试前备份、删除测试文档的 `var/storage/<tenant>/<doc_id>` 目录、停止 Chrome、删除 token、重启后端。恢复后核对：文档 12 / 审查 12 / finding 190 / 整改任务 2 / 修订稿复查 **0** / 报告版本 0；被修改 finding 回到 `pending` 且意见为空；测试任务、测试修订稿审查及审计事件均已消失；迁移保留在 `0095_revision_checks`。

## 3. 未完成边界 / 已知限制

- **本阶段只到“复查清单”**：不提供人工确认动作、不更新整改状态/验收字段，不将复查结果写入审查报告或冻结报告；报告同步（原问题、修改前后证据、复验人、日期）与规则升级原因归因仍属后续。
- **比较结果实时派生、未落库**：每次读取按当时原/新审查 findings、决策、当前内置规则集重算；若之后规则集或原审查状态变化，历史复查页面的内容可能变化，不是冻结结果。`rule_unavailable` 以当前内置规则集判断，而非新审查运行时的规则库存档。
- 匹配是启发式：同 rule 按证据 quote 相似度/顺序一对一匹配，不做语义或章节结构对齐；`possibly_resolved` 同时涵盖“可能已解决”与“材料不足”，需人工逐项确认；规则集版本不同只给全局警告，不区分文档修改与规则变化贡献。
- 上传/创建审查/创建关联是三次顺序请求；若用户在创建审查后、创建关联前切换离开，可能留下无关联的新审查；`createReview` 成功但创建复查失败时界面提供复用同一审查的重试，但未实现后台自动续接。新审查是正式审查记录，会出现在审查列表中。
- `ready/new_review_failed` 后 UI 可再次发起，本轮仅展示最近一次复查（API 支持 limit 1..50，未做历史复查列表/翻页）。180 秒超时由浏览器计时，非服务端取消。
- 真实迁移与 E2E 仅在 SQLite 完成；PostgreSQL 只做离线 DDL；真实 PostgreSQL 并发/锁/RLS 未验证；权限只读/缺权限分支由后端测试覆盖，真实浏览器仅用管理员账号。
- 未新增前端浏览器自动化测试（本次 lead 手工 CDP 脚本验证）；前端隔离 mock/静态验证由协作者报告，真实失败/超时分支未在浏览器逐一触发。未运行 `next build`（避免破坏共享 dev 缓存）。

## 4. 文件与回滚

- 后端：`src/idca/platform/models.py`、`alembic/versions/0095_revision_checks.py`（新）、`src/idca/domains/reviews/revision_checks.py`（新）、`src/idca/api/routers/remediation.py`、`src/idca/api/schemas.py`、`src/idca/api/deps.py`。
- 前端：`apps/web/src/lib/types.ts`、`apps/web/src/lib/api.ts`、`apps/web/src/components/RevisionCheckPanel.tsx`（新）、`apps/web/src/app/remediation/page.tsx`。
- 测试：新增 `tests/test_revision_checks.py`；更新 `tests/test_review_citations.py`、`tests/test_report_snapshots.py` 的迁移 head。
- 文档/版本：本 CR、`docs/产品与功能完善计划-20261229.md`、`docs/changelog/README.md`、`docs/changelog/STATE.md`、`README.md`（版本徽章与合规流程说明）、`pyproject.toml`、`src/idca/__init__.py`、`uv.lock`。
- 回滚：还原代码与版本号；数据库可 `alembic downgrade 0094_report_snapshots` 删除 `revision_checks` 关联表（不影响原审查/整改任务）。测试产生的文档、审查、任务、关联与审计均已通过备份恢复清理；工作区有并行未提交改动，本次未单独 git 提交/推送。
