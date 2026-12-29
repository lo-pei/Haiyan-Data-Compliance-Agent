# CR-20261224-468 · 复核结论一键转整改与状态回写

## 元信息

| CR 编号 | CR-20261224-468 |
| --- | --- |
| 项目版本 | v0.366.2 → v0.367.0 |
| 变更类型 | feat |
| 日期 | 2026-12-24 |
| 责任人 | A（审查与整改链路） |
| 关联里程碑 | 阶段二 W3–W4（复核 → 报告 → 整改主链路） |
| 关联 CR | CR-20261201-009（复核与报告）、CR-20261203-106（整改闭环）、CR-20261213-293（事件转整改） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

《下一阶段计划书》阶段二要求打通「复核 → 报告 → 整改」：高风险结论采纳后应能一键转成整改任务，整改状态回写审查与工作台，报告体现整改跟踪。现状是审查（`reviews`）与整改（`remediation`）各自完整但互不相通：整改任务只接受手工填写 `source_id`，无法关联到具体风险项，也没有入口把采纳结论转过去，报告只描述风险、不描述处理进展。

## 2. 变更内容

数据层：

- 迁移 `0090_remediation_finding_link`：`remediation_tasks` 新增 `finding_id`（VARCHAR(36)，默认空串）与 `(tenant_id, finding_id)` 索引；`RemediationTask` 模型同步。
- `create_task()` 增 `finding_id` 参数；整改创建接口透传可选 `finding_id`。

接口层：

- `POST /api/v1/reviews/{id}/findings/{finding_id}/remediation`（`review:decide`）：单条转整改，`owner_email` / `due_at` / `note` 可选；重复调用返回既有任务（`result=existing`），不重复建。
- `POST /api/v1/reviews/{id}/findings/remediation-batch`（`review:decide`）：1–100 条，服务端去重，返回 `{requested,created,existing,skipped,items}`，逐条给出 `created/existing/skipped` 与原因。
- 规则：只处理 `status=accepted` 的结论；`pending` 返回「尚未复核采纳」、`rejected` 返回「结论已驳回」，均不建任务；审查未完成 400、跨租户 404。
- 任务内容：标题 `规则编号 规则名称`，描述含受审文档、审查编号、法条、严重度、复核意见、证据原文与整改建议；`source=review`、`source_id=审查 id`、`finding_id=风险项 id`。
- 审计：单条与批量均写 `remediation_task_created_from_review`（review_id、finding_id/task_ids、created/existing/skipped）。
- 读模型：`GET /reviews/{id}`、`GET /reviews/{id}/findings`、复核与恢复接口的响应中，每条 finding 带 `remediation_task_id` / `remediation_status`；开放接口保持不暴露。
- 看板：`GET /reviews/stats` 新增 `remediation_total` / `remediation_open`（`source=review`，未关闭=open+in_progress+pending_review）。

报告：

- `build_markdown` / `build_docx` / `build_pdf` 新增 `remediation_tasks` 可选参数；三套模板（标准 / 管理层摘要 / 监管举证）× 三种格式统一插入「整改跟踪」小节：总数/未关闭/已关闭 + 规则、严重度、状态、责任人、期限表；无任务时输出「暂无由结论生成的整改任务」。
- 报告接口按 `source=review & source_id=审查 id` 取任务，随导出写审计（明细不变）。

前端：

- 审查详情：采纳后出现「转整改」按钮（未采纳禁用并提示），已转整改显示「整改任务：状态 / 去整改页」；风险列表行显示「整改·状态」；批量工具条新增「批量转整改」（只提交勾选中的已采纳项，结果提示创建/已有/跳过数量）。
- 工作台：指标卡由 5 格扩为 6 格，新增「待整改（来自审查）」。
- 类型与接口封装：`Finding` 增整改字段、`RemediationTask` 增 `finding_id`、`ReviewStats` 增两个计数；新增 `createFindingRemediation` / `createFindingsRemediationBatch`。

文档：

- README 复核步骤补充「采纳的结论可一键或批量转整改任务」与「报告自动附整改跟踪」；
- `docs/项目结构与维护.md`、`docs/changelog/STATE.md` 同步迁移 head、测试基线与接口清单。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/reviews/remediation_link.py`（新增）、`domains/compliance/remediation.py`、`api/routers/reviews.py`、`presenters.py`、`domains/reviews/report.py`、`service.py` |
| 接口 API | 是 | 新增 2 个 POST；`/reviews/{id}` 与 `/findings` 增加只读字段；`/reviews/stats` 增加 2 个计数；`/remediation/tasks` 接受可选 `finding_id` |
| 数据模型/迁移 | 是 | 迁移 0090：新增列与索引，向后兼容（默认空串） |
| 配置/环境变量 | 否 | 无新增配置 |
| 规则 DSL | 否 | 未改规则与规则集 |
| Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 是 | 转整改要求 `review:decide`；租户隔离沿用服务层过滤 |
| 审计 | 是 | 新增事件 `remediation_task_created_from_review` |

## 4. 兼容性与迁移

- 迁移 0090 仅加列与索引，历史任务 `finding_id` 为空串，不影响既有列表、导出与状态机。
- 报告在未传 `remediation_tasks` 时行为与旧版一致（不输出整改跟踪），旧调用方无需改动。
- 前端对新增字段全部可选读取，旧后端响应不会导致报错。

## 5. 验证方式与结果

- `pytest -q`（`IDCA_LLM_ENABLED=false`）：**980 passed / 6 skipped**（6m57s），新增 `tests/test_review_remediation.py` 10 项覆盖单条、幂等、待复核/驳回跳过、批量混合、未完成 400、跨租户 404、权限 403、看板计数、三模板报告。
- `ruff check`（改动文件）：通过；全仓 `ruff check src tests` 仍有 88 项历史告警，全部位于 `builtin_skills/` 等既有文件，未在本 CR 触碰。
- `alembic upgrade head` + `alembic check`：无漂移。
- `npx tsc --noEmit` 与 `npm run build`（apps/web）：均通过，`/reviews/[id]` 11 kB、`/workbench` 6.62 kB。
- 未做真实浏览器点击演示；报告 DOCX/PDF 由测试与构建路径覆盖（三格式调用未抛错），整改页深链仍未支持。

## 6. 回滚方案

1. 应用回滚：`alembic downgrade 0089_law_original_promulgation`（删除 `finding_id` 列与索引，已建的关联信息丢失，任务本身保留）。
2. 代码回滚：`git revert <本 CR 提交>`，同时回退前端按钮、报告小节与文档三处。
3. 已写入的审计事件保留（审计只追加，不回删）；已创建任务可按 `source=review` + `source_id` 手工清理。

## 7. 遗留与下一步

- 审查列表/工作台尚未展示单次审查的整改完成率，只有聚合「待整改」；
- 整改页未支持 `?task=<id>` 深链，审查详情目前跳到整改列表而非具体任务；
- 阶段二剩余：语义通道 A/B（需 `IDCA_LLM_API_KEY`）、案例—法规双向关联；
- 建议下一 CR 做「案例 frontmatter 关联法条 + 法规详情相关案例」，完成 W4 的另一半验收。

## 8. 决策记录

1. **只允许 accepted 转整改**：避免把未复核/已驳回的误报变成待办；批量入口同样在服务端逐条复验，前端过滤只是体验优化。
2. **幂等而非 409**：同一风险项重复点击直接返回已有任务，减少前端对错误分支的处理，也便于批量重试。
3. **用 `finding_id` 而非描述文本关联**：报告、回写与去重都依赖稳定键；历史任务留空串即可，不做回填。
4. **报告三模板三格式统一加小节**：模板差异只在内容取舍，整改跟踪属共同事实，避免「管理层摘要看不到整改进展」。
