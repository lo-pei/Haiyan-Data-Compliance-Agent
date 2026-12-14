# CR-20261214-301 · 事件通知模板支持测试发送

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261214-301 |
| 项目版本 | v0.260.0 → v0.261.0 |
| 变更类型 | feat（事件通知模板：测试发送） |
| 日期 | 2026-12-14 |
| 责任人 | A（事件响应闭环） |
| 关联里程碑 | M1 内测 · 通知可观测性 |
| 关联 CR | CR-20261214-299（模板后端）；CR-20261214-300（模板语法与设置页）；CR-20261204-133（SMTP 通道） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

模板保存后无法确认实际渲染效果，只能等真实事件触发通知；STATE §7 记录「暂无预览/测试发送」。本条提供测试发送：用当前生效模板与固定样例事件，向指定邮箱发一封测试邮件，返回投递结果并留审计。

## 2. 变更内容

**2.1 后端**

- `src/idca/domains/compliance/incident_alerts.py`：新增 `test_payload()`，提供固定样例事件（标题「模板测试事件」、高危、150 人、两类数据），与真实载荷同结构。
- `src/idca/api/schemas.py`：新增 `IncidentEmailTemplateTestRequest`（`to` 3–255）与 `IncidentEmailTemplateTestRead`（`delivered` / `error`）。
- `src/idca/api/routers/settings.py`：新增 `POST /settings/incident-email-template/test`（`settings:write`）：
  - 收件人去掉空白后必须含 `@`，否则 422；
  - 用租户生效模板渲染样例事件并调用 `platform/email.send_email`，SMTP 未配置或失败不抛错，返回 `delivered=false` 与错误摘要；
  - 写审计 `incident_template_test_sent`（收件人、是否送达、错误摘要前 200 字，不记正文）。
- `tests/test_incident_email_template.py`：新增 `test_template_test_send`，覆盖自定义模板渲染、审计、非法邮箱 422、非管理员 403，并在末尾清理模板覆盖，避免污染后续事件通知用例。

**2.2 前端**

- `apps/web/src/lib/types.ts`：新增 `IncidentEmailTemplateTestResult`。
- `apps/web/src/lib/api.ts`：新增 `testIncidentEmailTemplate(to)`。
- `apps/web/src/app/settings/page.tsx`：事件通知模板区块新增「测试收件人」输入与「测试发送」按钮，成功/失败分别提示，发送中禁用。
- `apps/web/src/app/audit/page.tsx`：事件筛选新增「事件通知模板测试」（`incident_template_test_sent`）。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 事件通知领域、设置路由、设置页与审计页 |
| 接口 API | 是 | 新增测试发送端点 |
| 数据模型/迁移 | 否 | 无迁移 |
| 配置/环境变量 | 否 | 依赖既有 SMTP 配置，未配置时返回失败原因 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随后端与前端版本部署 |
| 权限/安全 | 否 | `settings:write`；测试邮件只发指定单个收件人 |
| 审计 | 是 | 新增 `incident_template_test_sent`，不记正文 |

## 4. 兼容性与迁移

- 不影响真实事件通知链路，测试邮件不落 `alert_deliveries`；
- 测试使用当前生效模板（覆盖或默认），可直接验证刚保存的修改；
- 回滚：revert 本 CR 提交并重新部署。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_incident_email_template.py -q`：3 passed（15.06s）；
- `.venv\Scripts\python.exe -m pytest tests/test_incident_email_template.py tests/test_incidents.py -q`：19 passed（25.46s，验证测试清理后无状态污染）；
- `.venv\Scripts\python.exe -m pytest -q`（全量）：789 passed, 6 skipped（591.69s）；
- `npm run typecheck`：通过；`npm run build`：通过（`/settings` 15.9 kB、`/audit` 6.81 kB）。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 自定义模板测试发送 | 200，主题/正文按模板渲染样例事件 |
| 审计 | `incident_template_test_sent` 记收件人与送达结果 |
| 非法收件人 | 422 |
| 非管理员 | 403 |
| SMTP 未配置 | 200 + `delivered=false` + 错误摘要（页面提示失败原因） |

**5.3 未覆盖**

- 未做登录态浏览器实测（本地无可用登录凭据）；
- 测试邮件不进入投递控制台，也不参与重试；
- 无页面内预览（仅实际发送），无 HTML 正文。

## 6. 回滚方案

1. `git revert <本 CR 提交>` 并重新部署后端与前端；
2. 无迁移与数据变更；已发送的测试邮件无法撤回。

## 7. 遗留与下一步

- 模板页面内预览仍缺（可复用测试发送的渲染结果做只读预览）；
- 事件通知短信通道仍外部阻塞；
- 下一步继续法规问答会话多轮等方向。

## 8. 决策记录

1. **测试发送不落投递记录**：避免测试邮件混入真实通知统计与重试队列；
2. **SMTP 未配置返回 200 + 失败原因**：便于页面直接展示「为什么没收到」，而不是统一 5xx；
3. **固定样例载荷**：字段覆盖全部占位符，渲染结果稳定可比对。
