# CR-20261204-168 · 批量转派整改任务

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-168 |
| 项目版本 | v0.127.0 → v0.128.0 |
| 变更类型 | feat（新增批量转派接口 + 整改页批量勾选，无接口契约破坏、无迁移） |
| 日期 | 2026-12-04 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M2 产品化 · 整改闭环 |
| 关联 CR | CR-20261204-99（单条转派与期限调整）、CR-20261204-166（转派通知）、CR-20261204-101（整改任务重开，批量语义对照）、CR-20261204-149（按严重度配置整改告警接收人，STATE §8 同批剩余项） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

整改任务转派自 CR-99 起只有单条接口 `PATCH /api/v1/remediation/tasks/{task_id}`：责任人变更一次只能处理一个任务。季度盘点、离职交接等场景下，负责人需要把名下几十个任务转给同一接替人，逐条点开、填表、保存效率很低；STATE §7 与 §8 第 4 条一直记录「批量转派」为待补齐能力。

直接复用逐条 PATCH 也不可行：勾选列表天然会混入已关闭或责任人本来就相同的任务，若整批拒绝（类似 `retry-batch` 的全量校验语义），用户需要先手工剔除再重试，体验差。因此本 CR 采用与复核批量接口（`/reviews/batch` 的 created/skipped 报告）一致的**逐项部分成功**语义：每项给出 `updated` 或 `skipped` 及跳过原因，一次调用完成能转的都转掉。

## 2. 变更内容

### 2.1 接口

新增 `POST /api/v1/remediation/tasks/batch-transfer`（`WorkflowWriteUser` 权限，auditor 只读角色 403）：

- 载荷：`task_ids`（1~50 个，重复 ID 自动去重）、`owner_email`（strip 后非空，空串/空白 → 422「接收人不能为空」）、`note`（可选，≤2000 字符，透传给每条任务的事件说明）；
- 响应：`requested / updated / skipped` 汇总 + `items` 逐项列表，每项含 `task_id / result（updated|skipped）/ reason / previous_owner / owner_email`。

### 2.2 逐项结果语义

- `updated`：责任人已改为目标邮箱，复用 `service.update_task`（写一条 `update` 事件，note 为空时自动生成「责任人 A → B」说明）；
- `skipped` 三种原因：`任务不存在`（含跨租户——租户过滤后按不存在处理，不会跨租户转派）、`已完成或已关闭的任务不能转派`（verified/closed，与单条 PATCH 一致）、`责任人未变化`；
- 跳过项不产生任何写入与通知。

### 2.3 通知

转派成功的任务复用 CR-166 的 `remediation_notify.notify_transfer`：仅当原责任人非空时通知（与单条 PATCH 语义一致，首次指派不通知）；单条通知失败仅 `logger.warning`，不回滚该任务转派、不影响批内其他任务（失败投递记录保留，可经投递记录手动重投）。

### 2.4 审计

每次批量调用写一条汇总审计事件 `remediation_task_batch_transferred`，detail 含 `task_ids / owner_email / updated / skipped / updated_task_ids / note[:200]`；每个成功任务的 `update` 事件由 service 照常写入任务事件流。

### 2.5 前端（apps/web 整改页）

- 任务列表每行前置复选框（verified/closed 行禁用），头部批量工具条显示「已选 N 项」、全选本页/取消全选、接收人邮箱输入框与「批量转派」按钮；
- 翻页或切换状态/逾期筛选时清空勾选（勾选只对当前页可见任务有意义）；
- 完成后按 `skipped` 原因集合生成提示：「已转派 X 个任务，跳过 Y 个（原因…）」或「已转派 X 个任务给 owner。」，并刷新列表。

### 2.6 测试

新增 `tests/test_remediation_batch_transfer.py` 6 个用例：全部转派成功（含事件与汇总审计断言）、三种跳过原因 + 重复 ID 去重、转派通知载荷与投递记录、通知失败不阻塞转派、载荷校验（空列表/超 50/空白接收人）、权限与租户隔离（auditor 403；他租户按不存在跳过且原任务不受影响）。

## 3. 影响范围

| 范围 | 内容 |
| --- | --- |
| API | 新增 `POST /api/v1/remediation/tasks/batch-transfer`；既有单条接口不变 |
| 数据 | 无新表、无新列、无迁移；仅复用既有任务事件与审计表 |
| 前端 | `apps/web` 整改页新增勾选与批量转派工具条；`lib/api.ts` 新增 `batchTransferRemediationTasks` |
| 权限 | `WorkflowWriteUser`（与单条转派一致） |
| 通知 | 复用 CR-166 转派通知与投递记录，无新通道 |

## 4. 兼容性与迁移

- 纯新增端点与前端交互，不改变任何既有接口契约；旧客户端不受影响。
- 无数据库结构变更，`alembic check` 无待生成迁移。
- 审计事件名新增 `remediation_task_batch_transferred`，既有审计查询/导出无需变更。

## 5. 验证方式与结果

### 5.1 聚焦用例

`pytest tests/test_remediation_batch_transfer.py tests/test_remediation.py tests/test_remediation_transfer_notify.py tests/test_remediation_alert_recipients.py`：16 passed。

### 5.2 静态检查

- `ruff check src tests`：All checks passed；
- `npx tsc --noEmit`（apps/web）：无错误；
- `python scripts/check_changelog.py --mode all`：通过。

### 5.3 迁移检查

`alembic check`：无新迁移（No new upgrade operations detected）。

### 5.4 全量回归

`pytest`：532 passed + 6 skipped（本 CR 新增 6 例；跳过项为既有外部依赖用例）。

## 6. 回滚方案

- 代码回滚：还原 `remediation.py`、`schemas.py` 与前端三处文件的改动即可；批量接口为纯新增，回滚不影响既有数据。
- 数据回滚：已转派任务如需还原，按审计事件 `remediation_task_batch_transferred` 中 `updated_task_ids` 与 `previous_owner` 逐条 PATCH 回原责任人；已写入的任务事件与审计保留（审计不可删）。

## 7. 遗留与下一步

- 转派审批（转派需上级确认）与「按组织架构选人」仍未支持，留待后续 CR；
- 告警/转派邮件模板化与短信通道仍未做（短信依赖外部服务商账号，属外部阻塞项，需用户拍板后接入）；
- 批量转派的逐项结果目前只回显在提示条，若后续需要「跳过明细列表」可在页面上展开。

## 8. 决策记录

1. **逐项部分成功，而非整批校验**：勾选列表天然混有已关闭/未变化任务，整批拒绝会迫使用户手工剔除；与复核批量接口的 created/skipped 报告先例一致。
2. **跨租户按「任务不存在」跳过**：不暴露他租户任务的存在性，与单条接口的 404 语义对齐。
3. **审计用单条汇总事件**：参照 `reviews_batch_created`、`alert_deliveries_retried` 先例，每任务的明细由任务事件流承担，避免审计表被 N 条记录淹没。
4. **前端勾选限定当前页**：翻页/切筛选即清空，避免「看不见的已勾选任务被转派」的误操作；已关闭任务在行上禁用勾选，服务端仍兜底跳过。