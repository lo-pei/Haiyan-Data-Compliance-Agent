# CR-20261204-111 · 整改提醒 Webhook 与升级接收人

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-111 |
| 项目版本 | v0.73.0 → v0.74.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（C4 整改闭环 / 平台） |
| 关联里程碑 | C4 整改闭环（计划书 §4.4 整改闭环与通知） |
| 关联 CR | CR-20261203-109（提醒/升级巡检基线）；CR-20261204-110（前序） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-109 的到期提醒与超期升级只写审计流水，责任人不会收到任何主动通知，运维要自己盯审计页；
资产同步告警已有 Webhook 出口，整改链路却没有。本条把「提醒 / 升级」接上 Webhook：
配置一个 URL 即可推到钉钉/企业微信机器人或自建网关，接收人随载荷下发，由接收方决定路由。

## 2. 变更内容

**2.1 通知模块（`domains/compliance/remediation_alerts.py`）**

- `parse_recipients(raw)`：逗号或分号分隔，去空、去重、保持原顺序；
- `build_payload(...)`：事件、租户、任务 ID/标题/状态/严重度、责任人、期限、检查时间、
  剩余小时或逾期小时、`recipients`、`occurred_at`；
- `send_alert(payload)`：`httpx.AsyncClient` POST JSON，超时取配置；URL 为空直接返回 `False`，
  网络与远端异常只记应用日志并返回 `False`，不抛给巡检。

载荷示例（内容为占位，不含真实数据）：

```json
{
  "event": "remediation_task_escalated",
  "tenant_id": "00000000-0000-0000-0000-000000000001",
  "task_id": "6f1c...",
  "title": "补充第三方共享的单独同意",
  "status": "open",
  "severity": "high",
  "owner_email": "owner@example.com",
  "due_at": "2026-12-03T10:00:00+00:00",
  "checked_at": "2026-12-04T10:00:00+00:00",
  "hours_left": null,
  "overdue_hours": 24.0,
  "recipients": ["lead@example.com"],
  "occurred_at": "2026-12-04T10:00:00+00:00"
}
```

**2.2 巡检接线（`remediation_watch.py`）**

- 提醒/升级仍先置位 `reminder_sent_at` / `escalated_at` 并写原审计，随后调用通知：
  同一任务同一动作只推一次，第二轮巡检不再重复；
- 未配置 URL 时静默跳过，行为与 v0.73.0 一致；
- 推送结果各写一条审计：成功 `remediation_task_notified`、失败 `remediation_task_notify_failed`，
  `detail` 含 `notify_event`（提醒/升级）、`channel=webhook`、`recipients`；
- 推送失败不影响已置位的提醒/升级状态与任务状态，只计数；
- 返回值 `summary` 增加 `notified` / `notify_failed`，worker 日志同步打印两项计数。

**2.3 配置（`platform/config.py`，前缀 `IDCA_`）**

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `IDCA_REMEDIATION_ALERT_WEBHOOK_URL` | 空 | 留空关闭；配置后 POST JSON |
| `IDCA_REMEDIATION_ALERT_WEBHOOK_TIMEOUT_SECONDS` | `5.0` | 单次推送超时 |
| `IDCA_REMEDIATION_ALERT_RECIPIENTS` | 空 | 逗号/分号分隔的接收人，仅随载荷下发 |

**2.4 页面**

- 审计日志页新增 2 个事件筛选项：`remediation_task_notified`（成功，accent）、
  `remediation_task_notify_failed`（失败，danger）；
- 整改页不改：提醒/升级是否推送由服务端配置决定，页面无需新增开关。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/compliance/remediation_alerts.py`（新增）、`remediation_watch.py`、`platform/config.py` |
| 前端页面 | 是 | 仅 `/audit` 两个事件筛选项 |
| 数据模型/迁移 | 否 | 复用 `reminder_sent_at` / `escalated_at` 幂等字段 |
| 配置/环境变量 | 是 | 新增 3 个 `IDCA_REMEDIATION_ALERT_*` |
| 规则 DSL / Prompt | 否 | — |
| 部署清单 | 是 | 部署侧配置 Webhook URL 与接收人；多副本仍需单副本或独立调度 |
| 权限/安全 | 是 | URL 与接收人来自环境变量，不入库、不回显；载荷含责任人邮箱与任务标题，接收方需可信 |

## 4. 兼容性与迁移

- 默认 `IDCA_REMEDIATION_ALERT_WEBHOOK_URL=""`，不配置时推送完全跳过，审计与状态和 v0.73.0 一致；
- 无迁移、无接口与权限变动，`alembic check` 无漂移；
- 回滚：`git revert <本 CR 提交>` 即可移除通知；已产生的 `remediation_task_notified` / `_notify_failed`
  审计保留（审计流水不随回滚删除）。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**361 passed + 6 skipped**（新增 5 项通知用例）；
- `ruff check src tests scripts`：通过；
- `alembic check`：无漂移（本期无迁移）；
- `cd apps/web && npx tsc --noEmit`：通过。

**5.2 用例覆盖（`tests/test_remediation_alerts.py`）**

| 场景 | 断言 |
| --- | --- |
| 接收人解析 | 逗号/分号混合、去空、去重、保序 |
| 未配置 URL | `send_alert` 返回 `False`；巡检只写提醒/升级审计，不写通知审计 |
| 提醒与升级各推一次 | 载荷含事件、责任人、接收人、`hours_left`/`overdue_hours`；第二轮巡检不再推送 |
| 推送失败 | 任务仍保持 `open` 且升级时间已置位；写 `remediation_task_notify_failed`；第二轮不再重复失败 |

测试通过 monkeypatch 注入假 `send_alert`，不发起真实网络请求。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. 不需要 `alembic downgrade`（无迁移）；
3. 重启 API 后回到「只写审计」的提醒/升级行为；已写审计与已置位字段保留。

## 7. 遗留与下一步

- 推送失败不重试也不补发：幂等字段先置位，失败只留审计与日志，需人工核对；
- 单 URL 全局配置，无按租户/按事件分流、无签名、无自定义 Header 与投递记录；
- 接收人只是载荷字段，服务端不按人发信，也没有「升级时抄送上级」的固定规则；
- 多副本部署时各副本都会巡检，理论上同一任务可能被并发推送两次；
- 下一步可做：推送失败重试与投递记录、HMAC 签名与 Bearer、按严重度/租户配置接收人、
  任务转派与附件。

## 8. 决策记录

- **失败不重试**：先在数据库置位再推送，才能保证「同一任务同一动作只发一次」；为失败补重试需要
  额外的发送状态字段，本期不做，失败有审计可人工补发；
- **接收人只作载荷字段**：不同客户的 IM/邮件网关接收人格式不一致，服务端硬编码路由不如让接收方处理；
- **通知审计分成功/失败两条事件**：与提醒/升级审计区分开，便于在审计页筛出「通知没送达」的任务；
- **复用 httpx 直发而非引入通知框架**：与资产告警保持同一写法，依赖最少。
