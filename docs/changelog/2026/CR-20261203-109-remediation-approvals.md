# CR-20261203-109 · 整改审批会签与超期升级

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-109 |
| 项目版本 | v0.71.0 → v0.72.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（合规流程 / 前端） |
| 关联里程碑 | C4 流程自动化（计划书 §4.4 整改闭环与审批流） |
| 关联 CR | CR-20261203-106（整改闭环基线，本条补齐会签与提醒）；CR-20261203-108（进程内巡检写法参照） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-106 的整改闭环只有「提交复验 → 任一有 `workflow:write` 的人通过」：谁有权复验没有细分，
一条任务一个人就能放行；同时任务到期前没有提醒、逾期后也没有升级信号，闭环在时间维度上是断的。
本条把复验改造成可选的多人会签（按人记录意见、达到阈值才通过），并补充到期提醒与超期升级。

## 2. 变更内容

**2.1 数据模型（迁移 0034）**

- `remediation_tasks` 增加：`approvers`（JSON 邮箱列表）、`approval_threshold`（通过人数，默认 1）、
  `reminder_sent_at`、`escalated_at`；
- 新建 `remediation_approvals`：每位会签人一行，记录 `decision`（pending/approved/rejected）、
  意见、决定时间；`(task_id, approver_email)` 唯一，按 `tenant_id`、`task_id`、
  `(tenant_id, decision)` 建索引。

**2.2 会签语义（`domains/compliance/remediation.py`）**

- 创建任务可传 `approvers` 与 `approval_threshold`：邮箱去空、去重、统一小写，最多 10 位；
  通过人数留空时等于会签人数，越界 422；
- 未配置会签人时保持原「单人复验」语义，既有调用方不受影响；
- 配置会签人后，`approve` 改为逐人记录：未达阈值写 `countersign` 事件、任务仍 `pending_review`，
  达到阈值自动置 `verified` 并写 `approve` 事件，`verification_note` 记录「会签 n/m 通过」；
- `reject` 必须由会签人本人操作，退回 `in_progress` 并记录该人的驳回结论；重新 `submit` 时
  所有会签行重置为 `pending`（驳回理由保留在事件日志）；
- 非会签人执行通过/驳回返回 403（`NotApproverError` → `ForbiddenError`）；重复通过同一任务 422。

**2.3 提醒与超期升级（`domains/compliance/remediation_watch.py`）**

- 扫描未复验/未关闭且设有期限的任务：到期前 `IDCA_REMEDIATION_REMINDER_HOURS`（默认 24）小时内
  写一次 `reminder_sent_at` 并审计 `remediation_task_reminded`（含剩余小时）；
  已逾期且未升级的写一次 `escalated_at` 并审计 `remediation_task_escalated`（含逾期小时）；
- 两个字段各自只置位一次，巡检重复执行不会重复写审计；
- 进程内 `RemediationWatchWorker`，`IDCA_REMEDIATION_WATCH_INTERVAL_MINUTES`（默认 60，0 关闭），
  多副本会各跑一次（与既有巡检一致）。

**2.4 接口与页面**

- `POST /remediation/tasks` 入参补 `approvers` / `approval_threshold`；详情返回 `approvers`、
  `approval_threshold`、`approvals`、`reminder_sent_at`、`escalated_at`；
  `stats` 新增 `due_soon`（24 小时内到期）与 `escalated`；
- `/remediation`：新建表单补会签人与通过人数，详情展示会签进度与逐人结论、已提醒/已升级标记，
  顶部指标补临近到期与已升级；审计页补两个事件筛选项。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`platform/config.py`、`domains/compliance/remediation.py`、新增 `remediation_watch.py`、`api/schemas.py`、`api/routers/remediation.py`、`api/main.py` |
| 前端页面 | 是 | `/remediation` 会签与提醒展示；`/audit` 事件筛选 |
| 数据模型/迁移 | 是 | 迁移 0034：任务表加 4 列 + 新建会签表 |
| 配置/环境变量 | 是 | `IDCA_REMEDIATION_WATCH_INTERVAL_MINUTES`（默认 60）、`IDCA_REMEDIATION_REMINDER_HOURS`（默认 24） |
| 规则 DSL / Prompt | 否 | — |
| 部署清单 | 是 | 执行 `alembic upgrade head`；巡检默认开启，可用环境变量关闭 |
| 权限/安全 | 是 | 仍复用 `workflow:read/write`；会签人校验在服务层强制，越权 403 |

## 4. 兼容性与迁移

- 新增列均有默认值（`approvers=[]`、`approval_threshold=1`），历史任务自动保持单人复验语义；
- 会签人只在创建任务时配置，本期不提供改会签人的接口；
- 回滚：`alembic downgrade 0033_law_source_watches` 删除会签表与任务表新增列，
  移除巡检 worker 与页面字段。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**349 passed + 6 skipped**（新增 4 项会签/提醒用例）；
- `ruff check src tests scripts`：通过；
- `alembic upgrade head` + `alembic check`：迁移到 0034，无漂移；
- `cd apps/web && npx tsc --noEmit`：通过。

**5.2 用例覆盖**

| 场景 | 断言 |
| --- | --- |
| 双人会签 | 1/2 通过后仍 `pending_review` 且事件为 `countersign`；第 2 人通过后自动 `verified`，复验意见含「会签 2/2 通过」 |
| 重复会签 | 同一审批人再次通过返回 422 |
| 非会签人 | 不在名单的 `workflow:write` 用户通过返回 403 |
| 阈值缺省 | 只传 1 位会签人时阈值自动为 1，通过即复验 |
| 驳回与重提 | 会签人驳回退回 `in_progress`；重新提交后所有会签行回到 `pending` |
| 提醒与升级 | 2 小时后到期的任务写 `reminder_sent_at`，逾期任务写 `escalated_at`；重复巡检计数为 0；审计两类事件各 ≥1；`stats` 的 `due_soon` / `escalated` 反映状态 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. `alembic downgrade 0033_law_source_watches`；
3. 重启 API；会签记录随表删除，任务回到单人复验语义。

## 7. 遗留与下一步

- 会签人按任务配置，没有租户级的审批角色/审批组与「按严重程度自动选人」；
- 提醒与升级只写审计，不发送邮件/短信/Webhook，也没有升级接收人配置；
- 无会签转派、加签、超时自动通过或自动驳回；无会签意见附件；
- 任务不能改期限/责任人，因此提醒只对创建时的期限生效；
- 多副本部署时巡检会各跑一次，需单副本或改为外部 cron；
- 下一步可做：法规更新单会签（复用本条的会签表结构）、DPIA/法规问答 Word/PDF 报告。

## 8. 决策记录

- **会签做在现有 `approve` 动作上而不是新增接口**：前端动作与状态机不变，未配置会签人的调用方零改动；
- **阈值默认等于人数**：安全默认，避免配置了 3 人却 1 人通过；需要「过半数」时显式传阈值；
- **驳回只记当前人结论**：其余会签行保持原状，重新提交统一重置，历史异议留在事件日志；
- **提醒/升级用字段幂等而不是查审计**：查询成本低、并发下最多重复一条审计，不会重复打扰；
- **通知只落审计**：本期没有通知通道与接收人配置，先把时间信号做成可查询、可追溯。
