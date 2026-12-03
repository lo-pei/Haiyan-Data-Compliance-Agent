# CR-20261203-106 · C4 整改闭环与审批流

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-106 |
| 项目版本 | v0.68.0 → v0.69.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（合规流程 / 前端） |
| 关联里程碑 | C4 流程自动化（计划书 §4.4 整改闭环与审批流） |
| 关联 CR | CR-20261203-102/103（DPIA、事件响应，本条补齐整改闭环）；CR-20261203-091（同秒事件乱序的同类问题） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

C4 已有 DPIA 与事件响应，但没有「风险 → 任务 → 责任人 → 期限 → 复验 → 关闭」的整改闭环，
评估与事件暴露的问题无法落到人、落到期限，也没有复验与审批留痕。本条补齐这一块。

## 2. 变更内容

**2.1 数据模型（迁移 0031）**

- `remediation_tasks`：标题、来源（manual/review/dpia/incident）与来源单号、严重程度、责任人邮箱、
  期限、整改要求、状态、复验意见/复验人/复验时间、创建人；按 `(tenant_id, status)` 与
  `(tenant_id, due_at)` 建索引；
- `remediation_events`：任务每次流转追加一行（动作、前后状态、操作者、意见、时间），不覆盖历史。

**2.2 状态机（`domains/compliance/remediation.py`）**

| 动作 | 允许状态 → 目标状态 | 说明 |
| --- | --- | --- |
| start | open → in_progress | 开始处理 |
| submit | in_progress → pending_review | 提交复验 |
| approve | pending_review → verified | 复验通过，记录复验人、时间与意见 |
| reject | pending_review → in_progress | 驳回必须填写理由 |
| close | verified → closed | 关闭任务 |

逾期口径：有期限、状态不是「已复验 / 已关闭」且期限已过；统计接口返回各状态数量与逾期数。

**2.3 接口与权限**

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/v1/remediation/tasks` | `workflow:write` | 创建任务（初始 open）并写创建事件 |
| GET | `/api/v1/remediation/tasks` | `workflow:read` | 分页，支持 `status` / `owner_email` / `overdue` |
| GET | `/api/v1/remediation/tasks/stats` | `workflow:read` | 各状态数量与逾期数 |
| GET | `/api/v1/remediation/tasks/{id}` | `workflow:read` | 详情 + 全部流转记录 |
| POST | `/api/v1/remediation/tasks/{id}/transition` | `workflow:write` | 按状态机流转，非法流转 422 |

审计：`remediation_task_created`、`remediation_task_transitioned`（动作与前后状态）。

**2.4 前端页面（`/remediation`）**

- 顶部指标：待处理 / 整改中 / 待复验 / 已复验 / 逾期；
- 左侧新建任务（标题、来源、严重程度、责任人、期限、整改要求）；
- 右侧任务详情：状态、期限、责任人、来源、要求，按当前状态给出可用动作（开始 / 提交复验 / 通过 / 驳回 / 关闭），
  复验意见与驳回理由共用输入框；流转记录按时间展示操作者与意见；
- 列表支持状态筛选、仅看逾期、分页；空态、加载态、错误态齐备；无 `workflow:*` 角色显示提示。

**2.5 审计事件筛选**

审计页事件下拉补「整改任务创建」「整改任务流转」。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`api/routers/remediation.py`、`api/schemas.py`、`api/main.py`、`domains/compliance/remediation.py` |
| 前端页面 | 是 | 新增 `/remediation`；导航与审计筛选微调 |
| 数据模型/迁移 | 是 | 迁移 0031 新建两张表 |
| 配置/环境变量 | 否 | — |
| 规则 DSL / Prompt | 否 | — |
| 部署清单 | 是 | 执行 `alembic upgrade head`；前端随常规构建发布 |
| 权限/安全 | 是 | 复用 `workflow:read/write`；租户隔离在服务层强制过滤 |

## 4. 兼容性与迁移

- 新增表与接口，不改既有表；
- 流转事件显式写带微秒的时间戳：SQLite `CURRENT_TIMESTAMP` 只到秒，同一秒内多次流转会按随机 UUID 排序
  （与 CR-091 审计流水同类问题）；
- 回滚：`alembic downgrade 0030_data_incidents` 删两张表，移除路由与页面。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**328 passed + 6 skipped**（新增 6 项整改闭环用例）；
- `ruff check src tests`：通过；
- `alembic upgrade head` + `alembic check`：无漂移；
- `cd apps/web && npx tsc --noEmit`：通过。

**5.2 用例覆盖**

| 场景 | 断言 |
| --- | --- |
| 创建 | 201、状态 open、事件含 create、审计 `remediation_task_created` |
| 完整流转 | start → submit → approve（记录复验人与意见）→ close，事件顺序稳定 |
| 非法流转 | open 直接 approve 返回 422；驳回未填理由 422；填理由后退回 in_progress |
| 逾期与统计 | 期限为昨天的任务 `overdue=true`，统计逾期 ≥1；复验后不再逾期 |
| 列表与权限 | `status=open` 过滤生效；`auditor` 创建 403 |
| 租户隔离 | 租户 B 读取任务 404 |

**5.3 浏览器实测（真实接口数据）**

- `/remediation` 创建任务 → 开始处理 → 提交复验 → 复验通过，详情出现「关闭任务」且流转记录含 4 条事件与意见；
- 1440 / 1024 / 768 / 390 四档无横向滚动；控制台仅登录前 2 条 `auth/me` 401。

截图：`var/_shots-remediation/remediation-1440.png`、`remediation-verified-1440.png`（本地验证产物，不入库）。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. `alembic downgrade 0030_data_incidents`；
3. 重启 API；任务与流转记录随表删除。

## 7. 遗留与下一步

- 无审批人会签与角色配置：复验通过只要求 `workflow:write`，没有「谁有权复验」的细分；
- 不支持附件、提醒与超期升级，也不与审查风险项 / 事件自动建单；
- 无批量操作、导出与看板趋势；
- 无重开（reopen）与任务转派（改责任人只靠新建）。

## 8. 决策记录

- **固定五状态而不是可配置工作流**：先把闭环跑通，状态机写死便于校验与测试，可配置留到有明确客户需求时；
- **驳回必须写理由**：否则整改方无法知道要补什么，闭环会退化成来回点击；
- **复验意见与驳回理由共用字段**：两者语义都是「本次流转的说明」，合并减少字段；
- **事件时间显式微秒**：避免同一秒内多次流转的顺序随机，保证时间线可复核。
