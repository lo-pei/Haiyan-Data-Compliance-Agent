# CR-20261204-169 · 整改任务重开次数统计与上限（租户级）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-169 |
| 项目版本 | v0.128.0 → v0.129.0 |
| 变更类型 | feat（重开次数计数列 + 租户级重开上限 + 统计字段，含迁移 0050） |
| 日期 | 2026-12-04 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M2 产品化 · 整改闭环 |
| 关联 CR | CR-20261204-101（整改任务重开）、CR-20261204-164（租户级附件上限，设置覆盖三值模式先例）、CR-20261204-165（租户级自动会签人）、CR-20261204-167（按严重度配置整改告警接收人）、CR-20261204-168（批量转派，STATE §8 同批剩余项） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

整改任务的重开能力自 CR-101 起没有任何约束：已关闭任务可被无限次重开，STATE §7 与 §8 第 4 条一直记录「重开审批与次数统计」为待补齐能力。反复重开一方面意味着责任人对整改结论不认可、需要运营介入，另一方面也会让「已关闭」这一状态失去严肃性。

本 CR 从该待办中拆出**次数统计与上限**两部分（审批流留待后续 CR）：每次 `closed → open` 重开都在任务上累计次数，租户可配置重开次数上限，达到上限后拒绝再次重开；列表统计与详情同步展示重开次数，让运营一眼看到被反复重开的任务。计数列同时为后续的「重开审批」提供数据基础。

## 2. 变更内容

### 2.1 数据（迁移 0050）

- `tenant_settings.remediation_reopen_limit`（Integer，nullable）：租户级重开次数上限覆盖值；`NULL` 表示未覆盖、回落全局配置，`0` 表示不限制；
- `remediation_tasks.reopen_count`（Integer，NOT NULL，default 0，server_default `"0"`）：任务累计重开次数，每次 `closed → open` 加 1。

迁移 `0050_remediation_reopen_limit`（down_revision `0049_tenant_remediation_alert_recipients`）新增两列，downgrade 逆序删除。

### 2.2 配置

`Settings.remediation_reopen_limit`（环境变量 `IDCA_REMEDIATION_REOPEN_LIMIT`），默认 `0` 即全局不限制——默认行为与旧版本完全一致。

### 2.3 设置接口

新增 `GET /api/v1/settings/remediation-reopen`（`settings:read`）与 `PUT`（`settings:write`）：

- GET 返回三值：`limit`（租户覆盖原始值，可为 `null`）、`effective_limit`（生效值）、`global_limit`（全局配置），以及 `updated_by / updated_at`；
- PUT 载荷 `limit` 为 0~100 的整数或 `null`（清除覆盖、回落全局；越界 422）；
- 每次 PUT 写审计 `settings_updated`，detail 含 `section=remediation_reopen / limit / overridden`。

### 2.4 状态机校验

`transition` 的 `reopen` 动作在状态校验之后、写入之前解析生效上限（租户覆盖优先，`NULL` 回落全局），当 `limit > 0` 且 `reopen_count >= limit` 时返回 422「重开次数已达上限 N 次」；拒绝的重开不产生任何写入。重开成功时 `reopen_count` 加 1，与原有 `reminder_sent_at / escalated_at` 清零逻辑一并执行。

### 2.5 统计

`GET /api/v1/remediation/tasks/stats` 新增两个字段：`reopened`（发生过重开的任务数）与 `reopen_total`（累计重开次数），由一条 `count + coalesce(sum)` 查询同源取得；`RemediationRead` 新增 `reopen_count`。

### 2.6 前端（apps/web）

- 设置页新增「重开次数上限」区块：标题右侧显示生效值（0 显示「不限制」）、单输入框（空表示清除覆盖）、保存/清空覆盖按钮、最近操作人；前端对 >100 的输入直接提示「重开次数上限最大为 100 次」；
- 整改页统计条新增「已重开 N」（N > 0 时警示色），任务详情元信息新增「已重开 N 次」。

### 2.7 测试

新增 `tests/test_remediation_reopen_limit.py` 10 个用例：默认回落全局、保存与清除覆盖、越界 422（-1 / 101）、写权限（reviewer/auditor/outsider 403）、审计写入、租户覆盖隔离、默认不限制时逐次累计计数与统计、租户上限拦截第二次重开（422 文案 + 详情 reopen_count 不变）、租户覆盖 0 可关闭全局上限、未覆盖时全局上限生效。

## 3. 影响范围

| 范围 | 内容 |
| --- | --- |
| API | 新增 `GET/PUT /api/v1/settings/remediation-reopen`；`RemediationRead` 新增 `reopen_count`；stats 新增 `reopened / reopen_total`；既有契约不破坏 |
| 数据 | 迁移 0050：`tenant_settings.remediation_reopen_limit`、`remediation_tasks.reopen_count` 两列 |
| 配置 | 新增 `IDCA_REMEDIATION_REOPEN_LIMIT`（默认 0 不限制） |
| 前端 | `apps/web` 设置页新增「重开次数上限」区块；整改页统计条与详情展示重开次数；`lib/api.ts` 新增两个设置函数 |
| 权限 | 设置读写沿用 `settings:read / settings:write`（与附件上限、告警接收人一致） |
| 通知 | 无变更 |

## 4. 兼容性与迁移

- 两列均为纯增量，既有任务 `reopen_count` 从 0 起算（历史重开不回溯计数——事件流仍可查）；
- 全局默认 `0` 不限制，升级后不配置任何东西时重开行为与旧版本完全一致；
- 设置覆盖语义（`NULL` 回落、`0` 不限制）与 CR-164/165/167 的租户覆盖模式一致；
- stats 与详情新增字段对旧客户端无影响；设置端点为纯新增。

## 5. 验证方式与结果

### 5.1 聚焦用例

`pytest tests/test_remediation_reopen_limit.py tests/test_remediation_reopen.py`：13 passed。

### 5.2 静态检查

- `ruff check .`：All checks passed；
- `npx tsc --noEmit`（apps/web）：无错误；
- `python scripts/check_changelog.py --mode all`：通过。

### 5.3 迁移检查

`alembic upgrade head` 后 `alembic check`：无新迁移（No new upgrade operations detected）。

### 5.4 全量回归

`pytest`：542 passed + 6 skipped（本 CR 新增 10 例；跳过项为既有外部依赖用例）。

## 6. 回滚方案

- 代码回滚：还原 `remediation.py`、`settings` 服务与路由、`schemas.py`、`config.py`、前端三处文件即可；设置端点为纯新增，回滚不影响既有数据；
- 数据回滚：`alembic downgrade 0049_tenant_remediation_alert_recipients` 删除两列（重开计数随之丢失，任务事件流中的 reopen 事件仍保留，可据此重算）；
- 审计不可删，`settings_updated`（section=remediation_reopen）记录保留。

## 7. 遗留与下一步

- **重开审批**（重开需上级确认）仍未做，本 CR 只落地计数与上限，审批流留待后续 CR；
- 上限只按租户配置，不区分严重度/任务类型；达到上限后只能调整配置，管理员无法单次豁免；
- 告警/转派邮件模板化与短信通道仍未做（短信依赖外部服务商账号，属外部阻塞项，需用户拍板后接入）。

## 8. 决策记录

1. **计数落列而非实时聚合事件**：`reopen_count` 在任务行上，统计与上限校验都是单行读取，避免每次重开都聚合事件表；重开事件流仍保留完整历史。
2. **沿用 `NULL` 回落三值覆盖模式**：与 CR-164/165/167 一致，`0` 允许租户显式关闭全局上限，避免「全局设了上限但个别租户需要放开」时无法处理。
3. **上限校验放在状态校验之后**：先报「当前状态不允许重开」这类状态错误，再报上限，422 文案顺序稳定且与既有测试兼容。
4. **上限最大 100**：防止误填极端值，覆盖任何合理运营场景，同时在契约层收紧输入。
5. **统计用一条 count + sum 查询**：`reopened` 与 `reopen_total` 同源取得，避免两次数据库往返。