# CR-20261213-289 · 事件响应支持 Webhook 与邮件通知通道

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261213-289 |
| 项目版本 | v0.248.0 → v0.249.0 |
| 变更类型 | feat（事件响应：通知通道） |
| 日期 | 2026-12-13 |
| 责任人 | A（事件响应闭环） |
| 关联里程碑 | M1 内测 · C4 事件响应 |
| 关联 CR | CR-20261203-103（事件响应基建）；CR-20261204-114（投递记录）；CR-20261204-120（投递控制台）；CR-20261204-133（SMTP 邮件通道）；CR-20261213-286（通道筛选） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

事件响应此前只有登记、通知义务判定与报送草稿导出，STATE §7 明确记录「无短信/邮件通道」，发现安全事件后只能人工线下通知。本条新增事件级通知能力：按配置向 Webhook 与邮件接收人推送事件摘要，逐通道落统一投递记录，失败可在 `/deliveries` 查看与重投。

## 2. 变更内容

**2.1 后端**

- `src/idca/platform/config.py`：新增 `incident_alert_webhook_url`（留空则该通道不发送）、`incident_alert_webhook_timeout_seconds`（默认 5 秒）、`incident_alert_recipients`（逗号/分号分隔，留空则不发邮件）。
- `.env.example`：补充上述三个配置项与「两者都留空时接口 422」的说明。
- 新建 `src/idca/domains/compliance/incident_alerts.py`：
  - `build_payload`：只含事件元信息（事件 ID、标题、严重程度、状态、类别、影响人数、发现时间、两项通知义务），不含描述与措施正文；
  - `build_email`：主题 `[IDCA] 安全事件通知：{title}`，正文含严重程度、状态、类别、影响人数、发现时间、通知义务与 72 小时提示；
  - `_send_webhook`：`httpx` POST JSON，异常只记日志并返回错误摘要；
  - `notify_incident`：两通道都未配置时抛 `ValueError`；配置了哪个通道就发哪个，各通道独立 best-effort，逐通道调用 `record_delivery`（`event=incident_notification`、`channel=webhook|email`，邮件 target 为收件人逗号串），返回 `[{channel, delivered, error}]`。
- `src/idca/api/schemas.py`：新增 `IncidentNotifyChannelRead`（`channel` / `delivered` / `error`）与 `IncidentNotifyRead`（`channels`）。
- `src/idca/api/routers/incidents.py`：新增 `POST /incidents/{id}/notify`（`workflow:write`）：事件不存在 404；未配置通道 422；写审计 `incident_notified`（事件 ID 与各通道是否送达，不记正文）。
- `tests/test_incidents.py`：新增 `test_notify_incident_webhook_and_email`，覆盖双通道送达、两行投递记录（事件、通道、邮件 target）、审计、清空配置后 422。

**2.2 前端**

- `apps/web/src/lib/types.ts`：新增 `IncidentNotifyChannel` / `IncidentNotifyResult`。
- `apps/web/src/lib/api.ts`：新增 `notifyIncident(incidentId)`。
- `apps/web/src/app/incidents/page.tsx`：详情操作区新增「发送通知」按钮与 `notifying` 状态；成功后按通道拼接「Webhook 已送达；邮件已送达」等提示（失败通道带错误摘要），未配置通道时展示后端 422 文案；打开另一条详情时清空提示。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | compliance 领域层新增通知模块、API schema / router、`/incidents` 页面 |
| 接口 API | 是 | 新增 `POST /api/v1/incidents/{id}/notify` |
| 数据模型/迁移 | 否 | 复用 `alert_deliveries`，无迁移 |
| 配置/环境变量 | 是 | 新增三个 `incident_alert_*` 配置，全部留空时接口 422 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 是 | 需要部署侧配置 Webhook 地址与/或收件人（邮件还依赖既有 SMTP 配置） |
| 权限/安全 | 否 | 沿用 `workflow:write`；未新增对外暴露面 |
| 审计 | 是 | 新增 `incident_notified`，只记事件 ID 与通道送达结果 |

## 4. 兼容性与迁移

- 不改变事件登记、通知义务判定、SLA 与报送草稿行为；
- 未配置任何通道时接口返回 422，页面展示配置缺失原因，不产生投递记录；
- 各通道失败不影响事件本身，失败记录可通过 `/deliveries` 手动重投（既有分发按通道处理）；
- 无迁移，回滚只需 revert 并重新部署。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_incidents.py -q -k "notify"`：1 passed, 15 deselected；
- `.venv\Scripts\python.exe -m pytest -q`（全量，含前端未改时基线）：785 passed, 6 skipped（659.92s）；
- `npm run typecheck`：通过；`npm run build`：通过（`/incidents` 6.96 kB / First Load 119 kB）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 配置 Webhook + 收件人 | 200，两通道均 `delivered=true`，两行投递记录（`incident_notification`） |
| 邮件 target | 收件人按逗号串落库（`ops@example.com,sec@example.com`） |
| 审计 | `incident_notified` 含两通道与送达结果 |
| 两通道都清空 | 422，消息含「未配置事件通知通道」，不新增投递记录 |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据），前端以类型检查与生产构建验证；
- 未验证真实 SMTP / 外部 Webhook 端到端送达（单测均以 monkeypatch 替身）；
- 通知失败后页面只展示错误摘要，重投需到 `/deliveries` 操作。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署后端与前端；
2. 无迁移与数据结构变更；已产生的 `alert_deliveries` 行保留，不影响既有投递控制台；
3. 如需临时关闭通道，清空 `IDCA_INCIDENT_ALERT_WEBHOOK_URL` 与 `IDCA_INCIDENT_ALERT_RECIPIENTS` 即可（接口将返回 422）。

## 7. 遗留与下一步

- 无短信通道、无事件通知模板配置与发送预览；
- 通知失败不会自动进入既有退避重试队列（仅落失败记录，需手动重投）；
- 两个通道各自 `record_delivery` 会各提交一次事务，非原子；
- 下一步按 STATE §7 继续挑小步 CR（法规问答会话多轮、审计报告正文查看留痕、整改与事件联动等）。

## 8. 决策记录

1. **独立模块而非复用整改告警**：整改告警载荷与模板绑定任务语义，事件通知单独建模更清晰；
2. **未配置返回 422 而非静默成功**：让页面明确提示配置缺失，避免「以为已通知」；
3. **逐通道 best-effort 并落投递记录**：单通道失败不影响另一通道与事件本身，失败可在投递控制台重投；
4. **审计不记正文**：只记事件 ID 与通道送达结果，避免把事件描述扩散到审计流水。
