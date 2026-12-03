# CR-20261204-119 · 整改任务重开（closed → open）

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-119 |
| 项目版本 | v0.81.0 → v0.82.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（整改闭环） |
| 关联里程碑 | M2 试点准备（整改闭环增强） |
| 关联 CR | CR-20261203-105（整改状态机基线）；CR-20261204-117（转派与期限） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

整改任务关闭后是终态：监管补充问询、复验遗漏或整改回潮时，只能新建任务并引用旧任务，
导致原任务的时间线、会签与附件被割裂。本条补 `closed → open` 的重开动作，要求填写理由，
并让重开后的任务重新进入提醒/升级巡检。

## 2. 变更内容

**2.1 状态机（`domains/compliance/remediation.py`）**

- `TRANSITIONS` 新增 `reopen: (closed, open)`，`ACTION_LABEL` 补「重开任务」；
- 重开必须填写理由，空理由 422「重开必须填写理由」；
- 非 `closed` 状态重开返回「当前状态为 X，不能执行 重开任务」；
- 重开时清空 `reminder_sent_at` / `escalated_at`，让任务重新纳入 SLA 巡检；
- 追加一条 `action="reopen"` 的事件（`closed → open`），审计沿用
  `remediation_task_transitioned`，`detail.action=reopen`。

**2.2 接口与页面**

- `RemediationTransition.action` 白名单增加 `reopen`；
- `/remediation` 已关闭任务的提示改为「重开任务」按钮，复用备注输入框作为理由；
  前端先校验理由非空，后端再校验一次；
- `api.ts` 流转动作类型同步扩展。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/compliance/remediation.py`、`api/schemas.py`、`apps/web` |
| 前端页面 | 是 | `/remediation` 已关闭任务新增「重开任务」 |
| 数据模型/迁移 | 否 | 复用状态字段、提醒标记与事件表，无迁移 |
| 配置/环境变量 | 否 | — |
| 规则 DSL / Prompt | 否 | — |
| 部署清单 | 否 | 无新增依赖与迁移 |
| 权限/安全 | 是 | 仍为 `workflow:write`；重开理由进事件与审计；租户隔离不变 |

## 4. 兼容性与迁移

- 状态机新增一条合法边，既有流转不受影响；
- 无数据库迁移；历史已关闭任务可直接重开；
- 回滚：`git revert <本 CR 提交>`，无需数据回滚；已产生的重开事件保留。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**396 passed + 6 skipped**（新增 3 项重开用例）；
- `ruff check src tests scripts`：通过；
- `cd apps/web && npx tsc --noEmit`：通过；
- 无模型改动，`alembic check` 保持无漂移（迁移头 0039）。

**5.2 用例覆盖（`tests/test_remediation_reopen.py`）**

| 场景 | 断言 |
| --- | --- |
| 关闭后重开 | 200，状态回到 `open`，事件 `closed → open`，理由保留，提醒/升级标记清空 |
| 审计 | `remediation_task_transitioned` 最新一条 `action=reopen` |
| 空理由 | 422，提示「重开必须填写理由」 |
| 非关闭状态 | 422，提示当前状态不能重开 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 重启 API 与前端；已关闭任务不再显示「重开任务」按钮，接口拒绝 `reopen`；
3. 已重开任务保持 `open` 状态，如需回到关闭需重新流转，无需数据迁移。

## 7. 遗留与下一步

- 重开不重置会签结论与上次复验快照：再次提交复验会重置会签行，但历史复验人/时间仍显示；
- 重开不要求审批，任意 `workflow:write` 用户可操作；无重开次数限制与专门统计；
- 重开后若期限已过，任务立即显示逾期并可能触发提醒/升级；
- 重开审计复用 `remediation_task_transitioned`，没有独立事件名，按 `detail.action` 区分；
- 前端没有独立「重开原因」弹窗，复用页面备注输入框。

## 8. 决策记录

- **只允许 closed → open**：`verified` 已通过复验，若需返工应先驳回或关闭后再重开，避免绕过复验语义；
- **理由必填**：重开是推翻已关闭结论的动作，必须留下可审计的原因；
- **清空提醒/升级标记**：重开意味着重新进入整改周期，沿用旧标记会让任务不再提醒；
- **复用流转审计**：减少新事件类型，`action` 字段已能区分，报告与筛选按动作过滤即可。
