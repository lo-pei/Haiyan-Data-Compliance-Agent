# CR-20261230-010 · P1-B 第一阶段：法规更新单的历史审查/整改影响清单（只读）

## 元信息

| CR 编号 | CR-20261230-010 |
| --- | --- |
| 项目版本 | v0.387.0 → v0.388.0 |
| 变更类型 | feat（法规更新影响历史审查/整改的只读接口、法规页影响面板；无迁移） |
| 日期 | 2026-12-30 |
| 责任人 | A（集成/真实数据验证；协作者 law-impact-backend、law-impact-ui） |
| 关联 CR | CR-20261230-002（规则法规匹配）、CR-20261230-004（Finding 引用快照）、CR-20261230-008/009（修订稿复查）、产品建议书三 P1-B、计划 Phase 3 |
| Git commit | 见包含此文件的提交 |

## 目标与范围

产品建议书 P1-B 要求法规更新能指向具体历史工作。本 CR 先交付**只读精确影响清单**：对一份待审法规更新单，按本次修改/删除的条文，查找当前租户中**审查时已保存法条引用快照**的 finding，关联到原审查和整改任务，在法规页更新单条目内直接预览。

> 本阶段只读预览：不创建通知、待办或任务，不改更新单/审查/整改数据，不包含仅凭关键词或法规名称的“可能相关”项目。通知生成、去重、负责人动作、撤回与“可能相关”折叠等仍属后续 P1-B 阶段。

## 1. 实现

### 后端

- 新增 `src/idca/domains/law/impact.py`：
  - `changed_articles(update)`：仅取 `diff.updated` 与 `diff.removed` 的 `article_no`，按 updated→removed 出现顺序去重；`added` 不计入（新增条文不影响历史审查中已存在的引用）；diff 缺失/异常按空处理。
  - 匹配当前租户 findings：先按 `tenant_id` 与 `law_code` 预筛，最终严格以 `citation_snapshot.law` 为准——`law.law_code` 与更新单一致，且 `referenced_numbers(law.article_no)` 与变更条文集合有交集。单条、顿号列举、「第X条至第Y条」范围均支持；`article_not_indexed` 若条号匹配仍列入并在 `snapshot_status` 如实返回。
  - **没有 citation_snapshot 的旧 finding 不回填、不猜测、不列入**；不同法规、不同条文、其他租户均排除；不读取当前 LawArticle 作为替代依据。
  - 分组与排序：review 按 `created_at` 倒序、`id` 倒序；组内 findings 按严重度（high>medium>low，未知最后）、`rule_id`、`id` 排序。只返回匹配 finding。
  - 整改任务：当前租户 `finding_id` 属于匹配 finding 的任务（不限定 source；手工任务无 finding_id 自然不命中）；任务按未关闭优先 → `due_at` 升序（空置后）→ title → id 稳定排序。`affected_task_count` 为返回任务数；`active_task_count` 仅统计 status 不在 `verified`/`closed` 的数量。
  - `notes` 固定三条：仅已保存快照；仅精确引用、不含关键词“可能相关”、只读不自动创建待办/通知；已复验/已关闭仍列出但不计入 active。
  - 仅执行 SELECT，不 commit、不写审计、不写通知或待办。
- 新增 `GET /api/v1/law/updates/{update_id}/impact`（`src/idca/api/routers/law.py`）：
  - 权限需同时具备 `law:read` + `review:read` + `workflow:read`（`deps.py` 新增 `LawImpactReadUser`）；未认证 401、缺任一权限 403；更新单不存在 404。
  - 法规更新单为全局数据；返回的审查/整改清单限定当前租户。
  - 响应 `ApiResponse[LawUpdateImpactRead]`：
    - `update_id, law_code, law_name, update_status`；
    - `summary{changed_articles, affected_review_count, affected_finding_count, affected_task_count, active_task_count}`；
    - `reviews[{review_id, document_filename, review_status, created_at, matched_findings:[{finding_id, rule_id, rule_name, severity, law, article, decision_status, decision_note, snapshot_article_no, snapshot_status}]}]`；
    - `tasks[{task_id, title, status, owner_email, due_at, finding_id, review_id, rule_id, rule_name}]`；
    - `notes[]`。
  - 仅新增/未改动条文或 diff 为空：200 空清单；不改变更新单状态。
- 未新增数据库迁移；迁移 head 保持 `0096_revision_confirmations`。

### 前端

- `types.ts` 增加 `LawUpdateImpact*` 类型；`api.ts` 增加 `getLawUpdateImpact(updateId)`（GET，复用 request/ApiError）。
- `apps/web/src/app/law/page.tsx` 的“最近更新单”条目内新增只读 `LawUpdateImpactPanel`：
  - 仅当 `diff.updated` 或 `diff.removed` 非空时显示“受影响历史工作”按钮（旁注“只读 · 不创建通知或待办”）；点击后懒加载，可收起/恢复并重新加载，busy 时禁用并显示“检查中…”；支持刷新、局部错误 `role=alert` 与重试，不影响其他更新单、审批、应用、回滚、问答引用检查、检索或问答区域。
  - 展开面板（`role=region`）展示更新单状态、刷新按钮、影响摘要（受影响审查/结论/整改任务数、未关闭任务数、变更条文列表）、只读说明。
  - 受影响审查：文件名链接 `/reviews/{review_id}`、审查状态、本地可读创建时间；匹配 finding 显示规则编号/名称、严重度、结论引用法规与条文、快照条文、复核状态与备注；`snapshot_status` 非 captured 时给出可读说明（`article_not_indexed` 说明审查时未收录条文原文，`law_code_missing` 等）。
  - 受影响整改任务：标题、中文状态、责任人（空则未指派）、到期日、规则编号/名称，提示在整改闭环查看并链接 `/remediation`；不伪造任务深链。
  - 空态“未发现已保存引用快照的受影响审查或整改。”并显示后端 notes，不宣称没有任何影响；不承诺通知/待办。
  - 所有操作只调用 `getLawUpdateImpact`；不调用任何写入接口。中性灰白细边框小字号，键盘/ARIA 可用，窄屏换行不溢出。

## 2. 验证

### 自动检查

- 新增 `tests/test_law_update_impact.py` **10 项**：单条/顿号/范围匹配与多 review 分组排序；`changed_articles` 去重保序、added-only 200 空清单、异常 diff；缺失快照/不同法规/不同条文/旧行为排除与 `article_not_indexed`；双租户隔离；任务排序与 verified/closed 计数；404/401/缺 permission 403；只读性（update/review/finding/task/审计/通知表/整改事件前后无变化）；重复调用幂等。
- Lead 运行：`test_law_update_impact.py`、`test_law_updates.py`、`test_law.py`、`test_review_citations.py`、`test_law_rollback_approval.py`、`test_revision_checks.py`、`test_report_snapshots.py` → **108 passed, 3 warnings**（Alembic 既有 `path_separator` 提示）。
- `npx tsc --noEmit` → **exit 0**；`py_compile` 通过；`check_changelog --mode all` 通过；无迁移。
- 协作者另报告：新测试 10 项、合并 73 项通过（law impact/updates/law/citations/rollback approvals）及相邻 35 项通过；ruff 通过。

### 真实数据与浏览器验证

- 测试前备份：`var/backups/idca-before-law-impact-uitest-20261230T135833.db`。
- 通过真实 API 创建验证数据：
  1. 上传 `P1B-影响测试-隐私政策.txt`（572 字）并创建新审查 `3bd1bbfb-f730-4df7-bd9c-3d08f1311965`，完成后 14 条 finding，均带新引用快照；将 `CN-PIPL-17-004`（第十七条）采纳并转出整改任务 `ab085f7d-b8ad-45af-b541-8bda8b83d8a3`（`open`）。
  2. 以当前 PIPL 全部 74 条构造新语料（仅将第十七条正文加“测试修订：告知事项补充”），`POST /api/v1/law/updates` 创建待审更新单 `c6084a8d-f1b2-4457-8631-8332c0feeaea`（`pending`，`2026.12.2 → 2026.12.30-impact-test`，added 0 / updated 1 / removed 0 / unchanged 73，影响规则 4 条）。
- 真实 Headless Chrome 登录态打开 `/law`，在“最近更新单”中点击“受影响历史工作”：
  - 页面/接口返回摘要：受影响审查 **1**、受影响结论 **1**、整改任务 **1（未关闭 1）**、变更条文 **第十七条**。
  - 受影响审查显示 `P1B-影响测试-隐私政策.txt`、审查状态“已完成”、`CN-PIPL-17-004 未告知行使个人权利的方式和程序`、严重度中、引用法条第十七条、快照条号“第十七条”、复核状态“已采纳”、复核意见“同意整改-影响清单验证”；审查链接 `/reviews/3bd1bbfb…`。
  - 受影响整改任务显示 `CN-PIPL-17-004`、状态“待处理”（open）、责任人未指派、到期日未设；提示在整改闭环查看并链接 `/remediation`。
  - 三条边界说明完整显示；未保存引用快照的旧审查 `27476d9d…` **未出现**在清单中（符合预期）；无面板错误。
  - API `GET /law/updates/c6084a8d…/impact` 返回 200，`notes` 三条；调用前后更新单仍为 `pending`，未新建通知或待办、无影响接口审计写入。
- **测试后恢复**：停止后端、恢复测试前备份、删除测试文档的 `var/storage` 目录、关闭 Chrome、删除 token、重启后端。恢复后核对：文档 12 / 审查 12 / finding 190 / 整改任务 2 / 法规更新单 0 / 报告版本 0 / 修订稿复查 0；`tmp` 测试数据与 `law_corpus_update_created` 审计随备份恢复消失；迁移 head 仍为 `0096_revision_confirmations`。

## 3. 未完成边界 / 已知限制

- **P1-B 只完成影响预览第一阶段**：不生成通知/待办，不提供“安排复查 / 无需处理并说明理由 / 稍后提醒”动作，不去重、不合并同项目多条更新、不处理撤回；计划中的通知闭环仍待后续。
- 只按**已保存的审查时引用快照**精确匹配；旧审查（无 citation_snapshot）不列入，不回填、不以当前法条猜测；“可能相关”的关键词命中的项目本阶段完全未纳入，UI 已说明不可据此判断“无影响”。
- `referenced_numbers` 对「第X条之一」按基本条号 X 解析，可能把基本条号的变更与增补条文混同；如需严格区分需扩展解析器。
- 若历史手工数据中 `Finding.law_code` 与快照 `law_code` 不一致，预筛会跳过（正常审查落库保持一致）；`snapshot_status` 原样返回，不做推导补值。
- 清单不分页：当前租户匹配的所有审查/任务一次返回；大型租户的响应体与页面渲染量可能较大，后续可加限制与提示。
- 任务清单不限于未关闭（已复验/关闭会列出但不计入 active_task_count）；页面对任务只链接 `/remediation`，无任务级深链（整改页面暂不支持）。
- 真实迁移/界面联调仅 SQLite 与管理员账号；权限组合、租户隔离、旧记录排除由自动化测试覆盖；未在真实 PostgreSQL 或多用户角色下端到端验证。
- 无新增前端自动化测试（本次 lead 手工 CDP + API 验证；前端做了 mock/静态断言及 SSR 冒烟）。

## 4. 回滚与交付

- 后端：新增 `src/idca/domains/law/impact.py`、`tests/test_law_update_impact.py`；修改 `src/idca/api/routers/law.py`、`src/idca/api/schemas.py`、`src/idca/api/deps.py`。
- 前端：`apps/web/src/lib/types.ts`、`apps/web/src/lib/api.ts`、`apps/web/src/app/law/page.tsx`。
- 文档/版本：本 CR、`docs/产品与功能完善计划-20261229.md`、`docs/changelog/README.md`、`docs/changelog/STATE.md`、`README.md`（版本徽章）、`pyproject.toml`、`src/idca/__init__.py`、`uv.lock`。
- 无数据库迁移；回滚只需还原上述代码/版本。测试数据已通过备份恢复清理；工作区有并行未提交改动，本次未单独 git 提交/推送。
