# CR-20261204-174 · 审批组成员管理

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-174 |
| 项目版本 | v0.133.0 → v0.134.0 |
| 变更类型 | feat（租户级命名会签人模板，创建更新单/整改任务可按组带出，含迁移 0055） |
| 日期 | 2026-12-04 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M2 产品化 · 法规更新与整改流水线 |
| 关联 CR | CR-20261204-172（法规会签人按法规代码自动带出）、CR-20261204-165（整改自动会签人）、CR-20261204-173（回滚走会签） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

法规更新单与整改任务都支持会签（会签人 ≤10、通过人数阈值），但会签人**只能每次手填邮箱列表**：

- 法规侧按「法规代码 → 会签人」自动带出（CR-172），整改侧按严重程度自动带出（CR-165），两者都只能配置一整套固定名单；
- 同一组人（如「法务会签组」「安全会签组」）在不同单据里反复出现时，每次都要重新敲一遍邮箱，容易漏人、写错地址；
- 「按业务组选人」是 STATE §8 第 5 条「审批组成员管理」的直接诉求，也是 §7 两处「无审批组」限制的收敛点。

本 CR 增加**租户级命名审批组**：管理员在设置页维护「组名 + 成员邮箱」模板；创建法规更新单或整改任务时可整体选择审批组，由服务端把组成员带出为会签人。审批组只是模板——修改不影响已创建单据。

## 2. 变更内容

### 2.1 数据（迁移 0055）

- `tenant_settings` 新增 `approval_groups`（JSON，nullable）：`NULL` 表示未配置；非 `NULL` 时为 `[{"name": "...", "members": ["..."]}]`，与 `law_approvers_by_code` 等既有租户配置同列存储、整表替换；
- 迁移 `0055_approval_groups`（down_revision `0054_law_rollback_approvals`）：upgrade 加列，downgrade 删列。

### 2.2 服务层（`domains/settings/service.py`）

- 新增常量 `MAX_APPROVAL_GROUPS = 20`、`MAX_APPROVAL_GROUP_NAME = 60`；
- `normalize_approval_groups(groups)`：整表归一——每组名称去空白、1~60 字符、忽略大小写唯一；成员走既有 `normalize_approvers`（去空、去重、小写、≤10 位），每组至少一位成员；`None` 以外的非数组、超过 20 组、条目非对象均 `ValueError`（消息可读，接口转 422）；
- `approval_groups(tenant_id) -> (override, effective)`：读取租户行；逐组校验，脏数据逐组 `logger.warning` 跳过（不整体失效）、casefold 去重、满 20 组截断；
- `update_approval_groups(tenant_id, actor_email, *, groups)`：`None` 清空，否则归一后整表替换，显式 commit + refresh；
- `approval_group_members(tenant_id, name) -> list[str] | None`：按名称大小写不敏感查找生效组，未命中返回 `None`。

### 2.3 接口（`api/routers/settings.py`、`api/routers/law.py`、`api/routers/remediation.py`、`api/schemas.py`）

- 新增 `GET /api/v1/settings/approval-groups`（`settings:read`）：覆盖原始值（`groups`，null = 未配置）、生效组列表 `effective_groups`、组数/成员数上限与最近操作人；
- 新增 `PUT /api/v1/settings/approval-groups`（`settings:write`）：`{groups: [{name, members}] | null}`，null 清空；schema 预校验 ≤20 组，服务层归一失败 `ValueError → 422`；写审计 `settings_updated`（`section=approval_groups`，detail 含 `overridden`、组名列表与各组人数）；
- `LawCorpusUpdateCreate` 与 `RemediationCreate` 新增可选字段 `approver_group`（≤60 字符）：
  - 法规更新单：显式传 `approvers`（含空数组）与 `approver_group` 同时出现 → 422「不能同时指定审批组与手填会签人」；组不存在 → 422「审批组不存在：…」；命中则 `approvers = 组成员`（阈值缺省仍为全员通过）；审计 detail 增 `approver_group`，`approvers_source=group`；
  - 整改任务：手填 `approvers` 非空且带 `approver_group` → 422；组不存在 → 422；命中则整体带出；审计 detail 增 `approver_group` 与 `approvers_source=group/manual/auto`；
- 审批组在服务端解析（而非前端拼接后当手填提交），保证归一与互斥校验只有一处实现。

### 2.4 前端（`apps/web`）

- `lib/types.ts`：新增 `ApprovalGroup` 与 `ApprovalGroups`；
- `lib/api.ts`：新增 `getApprovalGroups()` / `updateApprovalGroups({ groups })`；
- `app/settings/page.tsx`：新增「审批组」区块（紧随「法规更新会签人」）：行式「组名 + 成员邮箱（逗号/顿号分隔）」、新增/删除行、保存（整表替换）与清空、生效摘要与最近操作人；前端预校验空名称/大小写重名/空成员/超限，服务端错误原样展示；
- `app/law/page.tsx` 与 `app/remediation/page.tsx`：创建表单在会签人输入旁新增「从审批组填入…」下拉（按名称列出成员数），选中后把成员 join 后填入会签人输入框；下拉只是填写辅助，提交仍是手填 `approvers`，不改变既有提交语义；读取审批组失败（无权或未配置）时静默隐藏下拉，不影响主流程。

### 2.5 测试

- 新增 `tests/test_approval_groups.py` 6 用例：
  - `normalize_approval_groups` 单元测试（名称去空白、成员小写去重、重名/空成员/超 20 组/空名称报错）；
  - 设置接口往返（空配置、保存归一、生效列表、只读可读/越权 403、重名与空成员与超限 422、null 清空）；
  - 服务层脏数据跳过（非法条目不影响其余组）；
  - 法规更新单 `approver_group` 解析（成员归一、阈值=人数、会签行、互斥 422、未知组 422）；
  - 整改任务 `approver_group` 解析（阈值、pending 会签行、互斥与未知组 422）；
  - 租户隔离（TENANT_B 看不到 TENANT_A 的组，按名称带入 422）。

## 3. 影响范围

| 范围 | 内容 |
| --- | --- |
| API | 新增 `GET/PUT /settings/approval-groups`；`POST /law/updates` 与 `POST /remediation/tasks` 新增可选 `approver_group` |
| 数据 | 迁移 0055：`tenant_settings.approval_groups`（JSON，nullable） |
| 配置 | 无新增环境变量（审批组按租户存库） |
| 前端 | 设置页「审批组」区块；`/law` 与 `/remediation` 创建表单的「从审批组填入」下拉 |
| 权限 | 读 `settings:read`（reviewer/auditor 可用），写 `settings:write`（租户管理员）；带入沿用建单接口自身权限 |
| 依赖 | 无新增第三方依赖 |

## 4. 兼容性与迁移

- `approver_group` 为可选字段，未传时两个建单接口行为与之前完全一致；既有客户端无需改动；
- 未配置审批组（`approval_groups = NULL`）时读取返回 `groups=null`、`effective_groups=[]`，前端下拉自动隐藏；
- 迁移为纯增量（加可空列），downgrade 删列；升级前的租户配置不受影响；
- 审批组修改只影响之后创建的单据：更新单与整改任务在创建时即固化会签人行，不随组变化；
- 法规侧「显式传 `approvers: []`」原本表示本次不会签（CR-172 语义），因此与 `approver_group` 同时出现也按互斥 422 处理，避免两个「不要会签/要会签」信号并存；
- 审计事件沿用 `settings_updated`，不新增事件类型，既有审计筛选不受影响。

## 5. 验证方式与结果

### 5.1 聚焦用例

`pytest tests/test_approval_groups.py`：6 passed。

### 5.2 静态检查

- `ruff check src alembic tests`：All checks passed；
- `npx tsc --noEmit`（apps/web）：无错误；
- `python scripts/check_changelog.py --mode all`：通过。

### 5.3 迁移检查

`alembic upgrade head`（0055）后 `alembic check`：无漂移（No new upgrade operations detected）。

### 5.4 全量回归

全量 `pytest -q`：590 passed + 6 skipped（含本 CR 新增 6 用例；RLS/PG/MySQL 用例按环境跳过），无失败。

## 6. 回滚方案

- 代码回滚：还原 `platform/models.py`、`domains/settings/service.py`、`api/schemas.py`、`api/routers/settings.py`、`api/routers/law.py`、`api/routers/remediation.py` 与前端四处文件即可；两个新端点与 `approver_group` 字段为纯新增，删除不影响既有接口；
- 数据回滚：`alembic downgrade 0054_law_rollback_approvals` 删除 `approval_groups` 列（已保存的审批组丢失，已创建单据的会签人不受影响——建单时已固化）；
- 审计不可删，`settings_updated` 中 `section=approval_groups` 的记录保留。

## 7. 遗留与下一步

- 审批组不校验成员是否为本租户账号（与手填会签人一致），也不支持按组织架构/角色选人；
- 审批组只是模板：重开审批、会签催办等流程仍不引用审批组，无组级通知；
- 每组上限 10 位成员、最多 20 组，无排序与备注；组成员不可嵌套其他组；
- 修改组不回溯已创建单据的会签名单（有意为之，见决策 5）；
- **结构化款/项 diff 与并排视图**仍为法规更新流水线剩余项（STATE §8 第 5 条）；
- 审批组不提供删除审计流水之外的变更历史（无版本快照）。

## 8. 决策记录

1. **JSON 列而不是独立表**：审批组只有「名称 + 成员」两字段、整表替换的维护方式与 `law_approvers_by_code` 等既有租户配置一致；独立表会引入 ID/排序/并发更新语义，当前无此需求。
2. **整表替换 PUT**：与其余 `settings/*` 端点保持同一模式（null 清空、否则整表覆盖），前端行式编辑后一次保存，避免增量合并的歧义。
3. **组名忽略大小写唯一、成员复用 `normalize_approvers`**：邮箱归一逻辑只维护一处（小写、去重、≤10）；组名大小写不敏感唯一可避免「法务组 / 法务組 ？」类近重复，展示保留用户输入的大小写。
4. **互斥而非覆盖**：同时给 `approver_group` 和 `approvers` 时报 422 而不是按优先级取一个——两个字段都表达「谁来会签」，静默覆盖会让调用方误以为手填生效；法规侧 `approvers=[]` 也是显式信号，因此与组同时出现同样拒绝。
5. **模板语义：改组不影响已建单据**：会签名单在建单时固化到 `approvers` 列，组只是输入辅助；这样审批组的修改不会追溯改变进行中的会签，责任边界清晰。
6. **服务端解析组名**：前端下拉只负责填入文本，提交仍走 `approvers`；`approver_group` 解析在服务端完成，归一、互斥与租户隔离只实现一次，API 调用方（脚本/开放接口）与页面行为一致。
7. **脏数据逐组跳过**：与其它 settings 读取一致，单条坏数据 `logger.warning` 后跳过，避免一个坏组让整个设置页不可用。