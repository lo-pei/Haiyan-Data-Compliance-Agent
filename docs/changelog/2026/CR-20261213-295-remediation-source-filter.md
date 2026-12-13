# CR-20261213-295 · 整改任务支持按来源筛选并在事件详情展示关联任务

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261213-295 |
| 项目版本 | v0.254.0 → v0.255.0 |
| 变更类型 | feat（事件响应 ↔ 整改闭环） |
| 日期 | 2026-12-13 |
| 责任人 | A（事件响应闭环） |
| 关联里程碑 | M1 内测 · C4 事件响应 |
| 关联 CR | CR-20261203-105（整改闭环）；CR-20261213-293（事件一键转整改）；CR-20261213-294（投递关联筛选） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-293 支持从事件详情一键创建整改任务并写入 `source=incident` + `source_id`，但事件详情看不到已创建的任务，只能去 `/remediation` 全量列表里翻找；整改列表与导出也没有来源筛选，无法按事件维度核对整改情况。本条补上来源筛选与事件详情的关联任务列表。

## 2. 变更内容

**2.1 后端**

- `src/idca/domains/compliance/remediation.py`：`list_tasks` 新增 `source` / `source_id` 过滤条件（与状态、责任人、逾期、待审重开并列）。
- `src/idca/api/routers/remediation.py`：
  - `GET /remediation/tasks` 新增 `source`（manual/review/dpia/incident，非法 422）与 `source_id`（≤36，空白不过滤）；
  - `GET /remediation/tasks/export` 同步支持两项筛选，导出审计 `remediation_tasks_exported` 增记 `source` / `source_id`。
- `tests/test_remediation.py`：`test_list_filters_and_permissions` 增加事件来源任务、按来源 + 来源 ID 过滤、非法来源 422 的用例。

**2.2 前端**

- `apps/web/src/lib/api.ts`：`listRemediationTasks` 参数新增 `source` / `sourceId`。
- `apps/web/src/app/incidents/page.tsx`：
  - 详情新增「关联整改任务」区块：按 `source=incident&source_id=<事件 ID>` 取最近 5 条，展示标题、状态（待处理/整改中/待复验/已复验/已关闭）、责任人、期限与逾期标红；
  - 转整改任务成功后自动刷新该列表；读取失败静默回落为「尚未创建整改任务」；
  - 区块右上角提供「整改工作台」链接。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 整改领域层查询、整改路由、`/incidents` 页面 |
| 接口 API | 是 | `GET /remediation/tasks` 与 `/tasks/export` 增可选筛选（只增） |
| 数据模型/迁移 | 否 | 复用 `remediation_tasks.source` / `source_id`，无迁移 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随后端版本部署 |
| 权限/安全 | 否 | 仍为 `workflow:read`；租户过滤不变 |
| 审计 | 是 | 导出审计增记 `source` / `source_id`（列表查询不写审计） |

## 4. 兼容性与迁移

- 不传新参数时列表与导出行为不变；
- 非法来源返回 422，来源 ID 只做精确匹配；
- 事件详情多两次只读请求（通知记录 + 关联任务），失败均静默、不影响主流程；
- 回滚：revert 本 CR 提交并重新部署后端与前端，无数据影响。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_remediation.py -q`：13 passed（30.15s）；
- `.venv\Scripts\python.exe -m pytest -q`（全量）：786 passed, 6 skipped（576.35s）；
- `npm run typecheck`：通过；`npm run build`：通过（`/incidents` 7.75 kB / First Load 120 kB）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| `source=incident&source_id=incident-123` | 只返回该来源任务，字段与过滤条件一致 |
| `source=unknown` | 422 |
| 事件详情 | 展示关联任务的标题/状态/责任人/期限，转整改后自动出现 |
| 导出按来源筛选 | 只导出匹配任务，审计记录来源条件 |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；
- 事件详情只展示最近 5 条，更多任务需到整改工作台查看；
- 任务标题/状态不回链事件页之外的深链（整改页无任务级 URL 状态）。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署后端与前端；
2. 无迁移与数据变更；已创建任务与其 `source_id` 保留。

## 7. 遗留与下一步

- 事件详情未提供任务转派/流转操作，仍需到整改工作台；
- 无「同一事件只允许一个未关闭任务」约束与状态自动联动；
- 下一步可做整改完成回写事件状态、法规问答会话多轮等。

## 8. 决策记录

1. **在既有列表接口加筛选而非新增 `/incidents/{id}/remediation-tasks`**：来源筛选对整改工作台与导出同样有价值，避免重复端点；
2. **列表与导出同步支持**：保持筛选口径一致，避免「列表能筛、导出不能」；
3. **事件详情只读展示**：写操作继续集中在整改工作台，降低事件页职责。
