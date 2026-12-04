# CR-20261204-170 · 整改任务重开审批（租户级开关 + 待审批申请）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-170 |
| 项目版本 | v0.129.0 → v0.130.0 |
| 变更类型 | feat（租户级重开审批开关 + 待审批重开申请表 + 通过与驳回接口，含迁移 0051） |
| 日期 | 2026-12-04 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M2 产品化 · 整改闭环 |
| 关联 CR | CR-20261204-101（整改任务重开）、CR-20261204-169（重开次数统计与上限，本 CR 的前置）、CR-20261204-164（租户级三值覆盖模式先例）、CR-20261204-165（租户级自动会签人）、CR-20261204-167（按严重度配置整改告警接收人）、CR-20261204-168（批量转派） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-169 给重开补上了次数统计与上限，但两次上限之间的每一次重开仍是「单人即时生效」（CR-101 语义）：发起重开的成员自己就能把已关闭任务拉回进行中，缺少职责分离。STATE §7 与 §8 第 4 条一直把「重开审批」列为待补齐能力。

本 CR 把重开升级为租户可选的「申请-审批」流：租户开启审批后，`reopen` 不再直接改任务状态，而是登记一条待审批申请，须由**其他**具备 `workflow:write` 的成员通过后才真正重开并累计次数；驳回需填写理由，任务保持关闭，可再次申请。开关默认关闭，不配置时行为与 CR-169 完全一致。

## 2. 变更内容

### 2.1 数据（迁移 0051）

- `tenant_settings.remediation_reopen_approval`（Boolean，nullable）：租户级审批开关覆盖值；`NULL` 表示未覆盖、回落全局配置；
- 新表 `remediation_reopen_requests`：`id / tenant_id / task_id / requested_by / reason / status / decided_by / decided_at / decision_note / created_at`。`status` 取值 `pending / approved / rejected`，决策写回同一行（一次申请一个终态）；`task_id` 外键级联删除；索引 `(tenant_id, status)` 与 `(task_id, status)`。

迁移 `0051_remediation_reopen_approval`（down_revision `0050_remediation_reopen_limit`）建表并加列，downgrade 删表删列。

### 2.2 配置

`Settings.remediation_reopen_approval`（环境变量 `IDCA_REMEDIATION_REOPEN_APPROVAL`），默认 `False` 即全局不要求审批——默认行为与旧版本完全一致。

### 2.3 设置接口

新增 `GET /api/v1/settings/remediation-reopen-approval`（`settings:read`）与 `PUT`（`settings:write`）：

- GET 返回三值：`required`（租户覆盖原始值，可为 `null`）、`effective`（生效值）、`global_required`（全局配置），以及 `updated_by / updated_at`；
- PUT 载荷 `required` 为布尔或 `null`（清除覆盖、回落全局）；
- 每次 PUT 写审计 `settings_updated`，detail 含 `section=remediation_reopen_approval / required / overridden`。

### 2.4 状态机与申请

`transition` 的 `reopen` 动作按以下顺序处理：

1. 已有待审批申请 → 422「该任务已有待审批的重开申请」；
2. CR-169 的次数上限校验（超限 422「重开次数已达上限 N 次」）；
3. 按生效开关分流：**开启** → 只登记一条 pending 申请（`requested_by` 为发起人、`reason` 为重开理由），任务保持 `closed`、不累计 `reopen_count`、事件 action 为 `reopen_request`；**关闭** → 原直接重开逻辑（`reopen` 事件、`reopen_count + 1`、清 reminder/escalated）。

新增两个决策接口（`workflow:write`）：

- `POST /api/v1/remediation/reopen-requests/{request_id}/approve`：校验申请存在且仍在 pending（已处理 → 422「该重开申请已处理」）、申请人不能审批自己的申请（403「申请人不能审批自己的重开申请」）、任务仍为 closed（否则 422）、重开上限**通过前再次校验**（申请期间上限可能被调低，超限 422 且申请保持待审）；通过后任务置 `open`、`reopen_count + 1`、清 reminder/escalated、事件 `reopen`（note 为申请理由 +「；审批意见：…」）、申请置 `approved`；
- `POST /api/v1/remediation/reopen-requests/{request_id}/reject`：理由必填（空白 → 422「驳回重开申请必须填写理由」），任务保持 `closed`、事件 `reopen_rejected`、申请置 `rejected`；驳回后可重新申请。

审计：`remediation_reopen_requested / remediation_reopen_request_approved / remediation_reopen_request_rejected`，detail 含 `task_id / request_id / reopen_count / note[:200]`。

### 2.5 读取与统计

- `RemediationRead` 新增 `pending_reopen`（是否有待审批申请）与 `pending_reopen_request`（申请对象：申请人、理由、状态、决策人与时间）；
- 任务列表新增 `reopen_pending=true` 过滤参数，每行带 `pending_reopen` 标记；
- `GET /remediation/tasks/stats` 新增 `reopen_pending`（待审批申请数）。

### 2.6 前端（apps/web）

- 设置页新增「重开审批」区块：三态选择（跟随全局 / 开启 / 关闭）、生效状态展示、保存与最近操作人；
- 整改页统计条新增「重开待审 N」（N > 0 时警示色）；筛选区新增「仅看待审重开」；列表行内「重开待审」标记；
- 任务详情：待审批申请框（申请人、理由、申请时间；本人申请时提示不能自审）；已关闭任务按钮按状态拆分——无申请时「重开任务」，有 pending 申请时「通过重开」+「驳回重开申请」（本人申请时禁用审批按钮）；备注框复用为重开理由与审批意见（驳回必填）。

### 2.7 测试

新增 `tests/test_remediation_reopen_approval.py` 13 个用例：设置默认回落全局、保存与清除覆盖、写权限（reviewer/auditor/outsider 403）、审计写入、租户覆盖隔离、开启审批后重开只产生 pending 申请（任务仍 closed、计数不变、事件/审计/统计/列表过滤）、重复申请 422、申请人自审 403、审批通过重开后状态与事件/审计、重复审批 422、驳回理由必填与驳回后可重新申请、默认关闭时直接重开不变、审批前上限被调低时通过被拦截、未覆盖时全局开关生效。

## 3. 影响范围

| 范围 | 内容 |
| --- | --- |
| API | 新增 `GET/PUT /api/v1/settings/remediation-reopen-approval`、`POST /api/v1/remediation/reopen-requests/{id}/approve|reject`；`RemediationRead` 新增 `pending_reopen / pending_reopen_request`；列表新增 `reopen_pending` 过滤；stats 新增 `reopen_pending`；既有契约不破坏 |
| 数据 | 迁移 0051：`tenant_settings.remediation_reopen_approval` 列 + `remediation_reopen_requests` 表（任务删除级联） |
| 配置 | 新增 `IDCA_REMEDIATION_REOPEN_APPROVAL`（默认 False） |
| 前端 | 设置页「重开审批」区块；整改页统计、筛选、行内标记、详情申请框与审批按钮；`lib/api.ts` 新增四个函数与两个类型 |
| 权限 | 设置读写沿用 `settings:read / settings:write`；申请审批用 `workflow:write`，申请人不能审批自己 |
| 通知 | 无变更（申请不发通知，列为遗留） |

## 4. 兼容性与迁移

- 列与表均为纯增量；全局默认 `False`，升级后不配置任何东西时重开行为与 CR-169 完全一致；
- 审批仅在租户显式开启后生效：此时 reopen 的响应从「任务已重开（status=open）」变为「申请已登记（status=closed、pending_reopen=true）」——这是有意的语义变化，只影响主动开启审批的租户；
- 事件 action 新增 `reopen_request / reopen_rejected`（`reopen` 复用），前端 ACTION_LABEL 已补齐，旧客户端应容忍未知 action；
- 设置覆盖语义（`NULL` 回落）与 CR-164/165/167/169 的租户覆盖模式一致。

## 5. 验证方式与结果

### 5.1 聚焦用例

`pytest tests/test_remediation_reopen_approval.py tests/test_remediation_reopen.py tests/test_remediation_reopen_limit.py`：26 passed。

### 5.2 静态检查

- `ruff check src alembic`：All checks passed；
- `npx tsc --noEmit`（apps/web）：无错误；
- `python scripts/check_changelog.py --mode all`：通过。

### 5.3 迁移检查

`alembic upgrade head` 后 `alembic check`：无新迁移（No new upgrade operations detected）。

### 5.4 全量回归

`pytest`：555 passed + 6 skipped（本 CR 新增 13 例；跳过项为既有外部依赖用例）。

## 6. 回滚方案

- 代码回滚：还原 `remediation.py`、`settings` 服务与路由、`schemas.py`、`config.py`、`models.py` 与前端三处文件即可；设置与决策端点为纯新增，回滚不影响既有数据；
- 数据回滚：`alembic downgrade 0050_remediation_reopen_limit` 删除表与列（待审批与历史申请随之丢失）；
- 审计不可删，`settings_updated`（section=remediation_reopen_approval）与三条重开审计记录保留。

## 7. 遗留与下一步

- **审批人不做名单/角色限制**：任何具备 `workflow:write` 的其他成员均可审批，无租户级审批组、按组织选人；申请人不能自审是唯一约束；
- 申请与决策**不发通知**（Webhook/邮件提醒审批人属后续可选项）；待审批申请无独立聚合列表页，只通过整改页筛选与统计角标查看；
- 驳回后可无限次重新申请；申请记录随任务删除级联清理，无独立留存策略；
- 告警/转派邮件模板化与短信通道仍未做（短信依赖外部服务商账号，属外部阻塞项，需用户拍板后接入）。

## 8. 决策记录

1. **三值覆盖沿用 `NULL` 回落模式**：与 CR-164/165/167/169 一致，全局默认关闭，租户可显式开启或关闭。
2. **申请与决策同一行**：`status` 单字段走 pending → approved/rejected，一次申请一个终态；重复申请新建行。相比 append-only 决策表，读取与列表过滤都是一行判断，复杂度更低。
3. **审批时重新校验状态与上限**：申请期间上限可能被调低、任务状态可能被改动，通过时再查一遍，防止过期申请绕过新约束（测试覆盖「审批前调低上限被拦截」）。
4. **申请人不能审批自己的申请**：最小职责分离；不引入审批组/名单（记录为遗留），实现为「申请人本人 403」。
5. **待审批期间再次 reopen 直接 422**：不复用已有申请、不产生第二条 pending 行，文案「该任务已有待审批的重开申请」明确指向待处理的那一条。
6. **审批通过的 reopen 事件复用 `reopen` action**：与直接重开的事件语义一致，下游统计不区分来源；note 合并申请理由与审批意见，事件流单行可读。
7. **申请阶段不累计 `reopen_count`、不清提醒标记**：任务事实上仍是 closed，提醒/升级状态不应因一次尚未批准的申请而重置。