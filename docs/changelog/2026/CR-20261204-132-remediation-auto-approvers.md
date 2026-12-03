# CR-20261204-132 · 整改按严重程度自动选会签人

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-132 |
| 项目版本 | v0.94.0 → v0.95.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（整改闭环） |
| 关联里程碑 | M2 试点准备（分级审批可落地） |
| 关联 CR | CR-20261204-91（整改会签与提醒）；CR-20261204-99（转派与期限） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

整改会签人目前只能在创建任务时手填，漏填即退回「单人复验」。高风险问题本应走多人会签，
但依赖创建人记得填写，试点中很容易被绕过。本条按任务严重程度从服务端配置自动带出会签人，
把分级审批落到默认行为上，同时保留显式填写的优先级。

## 2. 变更内容

- `platform/config.py`：新增 `remediation_approvers_by_severity`（环境变量
  `IDCA_REMEDIATION_APPROVERS_BY_SEVERITY`），JSON 对象，形如
  `{"high": ["a@x.com", "b@x.com"], "medium": "c@x.com"}`；数组或逗号分隔字符串均可。
- `domains/compliance/remediation.default_approvers(severity, raw=None)`：解析配置并按严重程度取值，
  复用 `normalize_approvers` 去空、去重、小写与上限校验；未配置、非法 JSON、类型不符或超限时
  记 warning 并返回空列表，不阻塞创建。
- `create_task`：显式传入会签人时照旧优先；未填时按 `severity` 取默认会签人，
  通过人数仍走 `normalize_threshold`（未指定即全员通过）；创建事件备注补
  「（按严重程度自动带出）」以区分来源。
- 前端 `/remediation` 创建表单说明改为「留空会签人时按严重程度自动带出（服务端未配置则单人复验）」。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/config.py`、`domains/compliance/remediation.py`、`apps/web/src/app/remediation/page.tsx`、`tests/test_remediation.py` |
| 前端页面 | 是 | 仅调整创建表单的会签说明文案 |
| 数据模型/迁移 | 否 | 复用既有 `approvers` / `approval_threshold` / `remediation_approvals` |
| 配置/环境变量 | 是 | 新增 `IDCA_REMEDIATION_APPROVERS_BY_SEVERITY`，默认空 = 不启用 |
| 规则 DSL / Prompt | 否 | — |
| 部署清单 | 否 | 无迁移；按需在部署环境补该变量 |
| 权限/安全 | 是 | 自动带出的邮箱沿用会签校验：只有名单内用户可 approve/reject；配置只影响服务端行为 |

## 4. 兼容性与迁移

- 默认配置为空，未设置该变量时行为与旧版完全一致（未填会签人 = 单人复验）；
- 显式传入 `approvers` 时不再读取配置，既有调用方与用例不受影响；
- 无数据库变更与迁移；回滚只需 revert 提交，已创建任务的会签数据不受影响。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**414 passed + 6 skipped**；
- `tests/test_remediation.py`：11 passed（新增 1 条自动会签用例）；
- `ruff check src tests scripts`：通过；
- `cd apps/web && npx tsc --noEmit`：通过；
- 无迁移变更，迁移头仍为 `0040_law_qa_feedback`。

**5.2 用例覆盖（`tests/test_remediation.py::test_approvers_auto_filled_by_severity`）**

| 步骤 | 断言 |
| --- | --- |
| 配置 high 两位（含大小写重复与重复项）、low 为逗号字符串 | — |
| 创建 high 任务且不填会签人 | 201，会签人去重小写为 2 位、阈值 2、会签行全 pending、创建事件含「自动带出」 |
| 创建 high 任务但显式填 1 位 | 以显式名单为准，不受配置影响 |
| 创建 medium 任务（配置无此级别） | 会签人与会签行为空，退回单人复验 |
| 配置改为非法 JSON 后创建 high 任务 | 仍 201，会签人为空（只告警不阻塞） |

## 6. 回滚方案

1. `git revert <本 CR 提交>`，重启 API 与前端；
2. 清空 `IDCA_REMEDIATION_APPROVERS_BY_SEVERITY` 后新任务即回到单人复验；
3. 已生成的任务会签名单保留，不因回滚丢失。

## 7. 遗留与下一步

- 配置为全局一份，不支持按租户或审批组配置，也没有页面维护入口；
- 自动模式的通过人数固定为「全员通过」，无法按严重程度分别配置阈值；
- 未做配置合法性启动校验，非法 JSON 只在创建任务时告警；
- 自动带出的会签人不发通知（现有提醒只面向责任人）。

## 8. 决策记录

- **单 JSON 变量而非三个布尔/列表变量**：一个配置即可表达任意级别，避免环境变量膨胀；
- **空列表视为「未填」**：与表单语义一致，避免出现「显式要求无会签」与默认策略打架；
- **非法配置降级而非报错**：配置错误不应让业务创建任务失败，告警留给运维排查；
- **自动模式默认全员通过**：与手工填会签人时的既有阈值语义保持一致，减少认知差异。
