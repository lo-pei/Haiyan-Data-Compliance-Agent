# CR-20261203-103 · C4 个人信息安全事件登记与 72 小时时限

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261203-103 |
| 项目版本 | v0.65.0 → v0.66.0 |
| 变更类型 | feat |
| 日期 | 2026-12-03 |
| 责任人 | A（合规流程 / API） |
| 关联里程碑 | C4 流程自动化（计划书 §4.4；第五十七条通知义务） |
| 关联 CR | CR-20261203-102（DPIA，同为 C4 最小切片；**勘误**：其 §5.1 的「312 passed / 新增 12 项」应为「311 passed / 新增 11 项」，实测用例数为 11，本条不再改动历史 CR） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

《个人信息保护法》第五十七条要求：发生或可能发生泄露、篡改、丢失时立即补救，并通知监管部门与个人。
平台此前只有审查与评估，没有事件登记，也没有把「是否必须上报」「还剩多少时间」这两件事前置暴露。

本条做事件响应的最小闭环：登记 → 自动判定通知义务 → 72 小时倒计时 → 处置进展 → 报送材料草稿。

## 2. 变更内容

**2.1 数据模型（迁移 0030）**

新建 `data_incidents`：标题、发现/发生时间、类别 JSON、影响人数、严重程度、描述、已采取措施、
状态（reported/assessing/notifying/closed）、通知判定与首次通知时间、登记人；
按 `(tenant_id, created_at)` 建索引。发现时间是 72 小时时限的起算点。

**2.2 判定与时限（`domains/compliance/incidents.py`）**

- `assess()`：满足任一条件即需通知监管 —— 严重程度为高、涉及敏感类别、影响人数 ≥100；
  需通知个人 —— 严重程度为高、涉及敏感类别、影响人数 ≥1000；返回判定与理由；
- `sla_state()`：截止时间 = 发现时间 + 72 小时；已打点上报即视为达成，否则按 UTC 判断是否逾期；
- `report_markdown()`：事件概览、描述、措施、通知义务判定、时限与后续计划。

**2.3 接口与权限**

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| POST | `/api/v1/incidents` | `workflow:write` | 登记事件并判定通知义务，201 |
| GET | `/api/v1/incidents` | `workflow:read` | 分页，支持 `status` 过滤，按发现时间倒序 |
| GET | `/api/v1/incidents/{id}` | `workflow:read` | 详情，含 `sla`（截止时间、剩余小时、是否逾期） |
| PATCH | `/api/v1/incidents/{id}` | `workflow:write` | 更新状态/措施/描述，或标记已通知（记录首次时间） |
| GET | `/api/v1/incidents/{id}/report` | `workflow:read` | 导出监管报送材料草稿（Markdown） |

审计：`incident_created`、`incident_updated`、`incident_report_exported`。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`api/routers/incidents.py`、`api/schemas.py`、`api/main.py`、`domains/compliance/incidents.py` |
| 接口 API | 是 | 新增 5 个接口 |
| 数据模型/迁移 | 是 | 迁移 0030 新建 `data_incidents` |
| 配置/环境变量 | 否 | 阈值是模块常量 |
| 规则 DSL | 否 | — |
| Prompt | 否 | 未使用模型 |
| 部署清单 | 是 | 执行 `alembic upgrade head` |
| 权限/安全 | 是 | 复用 `workflow:read/write`（reviewer 已有）；事件内容属敏感业务数据，接口按租户隔离 |

## 4. 兼容性与迁移

- 新增表与接口，不改既有表；
- 时间统一按 UTC 存储与计算；SQLite 读回的无时区值按 UTC 处理；
- 回滚：`alembic downgrade 0029_dpia_assessments` 删表并移除路由。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**321 passed + 6 skipped**（新增 10 项事件用例）；
- `ruff check src tests scripts`：通过；
- `alembic upgrade head` + `alembic check`：无漂移。

**5.2 用例覆盖**

| 场景 | 断言 |
| --- | --- |
| 通知判定（5 组参数） | 低危少量不上报；≥100 仅监管；≥1000 两者；高危两者；敏感类别两者 |
| 登记 | 201、`notify_regulator=True`、`hours_left` ≈ 71 |
| 逾期 | 100 小时前发现 → `overdue=True` |
| 标记上报 | 记录时间、`regulator_notified=True`、不再逾期 |
| 报告 | 含「通知义务判定」「72 小时时限」与措施文本 |
| 权限 | `auditor` 登记 403 |
| 租户隔离 | 租户 B 读取 404 |
| 列表过滤 | `status=reported` 只返回该状态 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. `alembic downgrade 0029_dpia_assessments`；
3. 重启 API；已登记事件随表删除。

## 7. 遗留与下一步

- 无前端页面，事件只能通过接口与 Markdown 报告使用；
- 通知判定是阈值启发式（高/敏感/人数），未区分「可能造成危害」的实质判断；
- 未集成短信/邮件/站内信，通知动作靠人工打点；
- 无整改任务联动、无根因分析与复验流程，也不与审查/资产数据自动关联；
- 报送材料是固定草稿，未提供监管模板字段配置；
- 无事件统计看板（按类型、按月、逾期数）。

## 8. 决策记录

- **判定确定性、阈值显式**：把「是否必须上报」变成可解释的规则，避免漏报时无人可追溯；
- **以发现时间起算 72 小时**：与监管口径一致，发生时间只做记录；
- **通知打点不覆盖首次时间**：重复点击不改变既成事实，便于留痕；
- **先做登记与时限，不做通知通道**：通知渠道依赖客户环境（短信/邮件网关），先把合规动作与证据链固定下来。
