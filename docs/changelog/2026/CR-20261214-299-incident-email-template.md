# CR-20261214-299 · 安全事件通知邮件模板（租户级）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261214-299 |
| 项目版本 | v0.258.0 → v0.259.0 |
| 变更类型 | feat（事件响应：通知模板） |
| 日期 | 2026-12-14 |
| 责任人 | A（事件响应闭环） |
| 关联里程碑 | M1 内测 · 通知可观测性 |
| 关联 CR | CR-20261213-289（事件通知）；CR-20261204-171（整改邮件模板）；CR-20261204-133（SMTP 通道） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

事件通知邮件此前正文固定为内置格式，无法按企业口径调整措辞与字段顺序；STATE §7 记录「无发送模板配置与预览」。本条提供租户级事件通知邮件模板（主题 + 正文、占位符白名单），通知发送时按租户覆盖渲染，未覆盖回落内置默认。

## 2. 变更内容

**2.1 数据模型与迁移**

- 迁移 `0069_incident_email_template`：给 `tenant_settings` 增加 `incident_email_template`（JSON，可空）。
- `src/idca/platform/models.py`：`TenantSettings` 同步新增字段。

**2.2 后端**

- `src/idca/domains/compliance/incident_alerts.py`：
  - 新增默认主题/正文常量、占位符白名单（`title` / `severity` / `status` / `categories` / `affected_count` / `discovered_at` / `notify_regulator` / `notify_individuals`）与长度上限（200 / 4000）；
  - `template_values` 统一把载荷转成中文展示值，`build_email(payload, template=None)` 支持按模板渲染；
  - `notify_incident` 发送邮件前读取租户生效模板（本地导入 `SettingsService`，避免模块级循环依赖）。
- `src/idca/domains/settings/service.py`：新增 `incident_email_template`（返回覆盖原始值与生效模板，脏数据回落默认）与 `update_incident_email_template`（`None` 清除覆盖）。
- `src/idca/api/schemas.py`：新增 `IncidentEmailTemplate` / `IncidentEmailTemplateRead` / `IncidentEmailTemplateUpdate`（同时修复整改模板校验器被误置于新类的结构问题）。
- `src/idca/api/routers/settings.py`：新增 `GET/PUT /settings/incident-email-template`（`settings:read` / `settings:write`）：
  - GET 返回覆盖值、生效模板、内置默认、占位符与长度上限；
  - PUT 支持 `template=null` 清除覆盖；用 `string.Formatter` 校验占位符，未知字段或格式错误 422；
  - 写审计 `settings_updated`（`section=incident_email_template`）。
- `tests/test_incident_email_template.py`：新增默认模板与权限、更新/校验/清除、审计、自定义模板渲染通知的用例。

## 3. 影响范围

| 维度 | 影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 事件通知领域、设置服务、设置路由、API schema |
| 接口 API | 是 | 新增设置读写端点；通知邮件渲染逻辑变化 |
| 数据模型/迁移 | 是 | 迁移 0069 给 `tenant_settings` 加 JSON 列 |
| 配置/环境变量 | 否 | 无新增 |
| 规则 DSL | 否 | 不涉及 |
| Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 随后端版本迁移；未配置模板时行为与之前一致 |
| 权限/安全 | 否 | 设置读写沿用既有权限码 |
| 审计 | 是 | 复用 `settings_updated`，记录是否覆盖，不记模板正文 |

## 4. 兼容性与迁移

- 迁移只加可空列，存量租户 `template` 为 `null`，通知邮件与之前逐字一致；
- `build_email` 保留默认参数，旧调用方不受影响；
- 清除覆盖后立即回落内置默认；
- 回滚：`alembic downgrade 0068_product_reviewer_note_ignored` 删除列，再 revert 本 CR 提交并重新部署。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest tests/test_incident_email_template.py tests/test_settings_remediation_email_templates.py -q`：12 passed（34.32s）；
- `.venv\Scripts\python.exe -m pytest -q`（全量）：788 passed, 6 skipped（607.89s）；
- `.venv\Scripts\python.exe -m alembic heads`：`0069_incident_email_template (head)`。

**5.2 用例覆盖**

| 场景 | 期望 |
| --- | --- |
| 未配置租户读取 | `template=null`，生效=内置默认，占位符与上限齐全 |
| 保存自定义模板 | 200，返回覆盖值与生效值 |
| 未知占位符 `{unknown}` | 422，已保存模板不被覆盖 |
| 格式错误 `x {` | 422 |
| 通知发送 | 主题/正文按租户模板渲染（中文严重程度、类别连接等） |
| `template=null` | 清除覆盖，回落默认 |
| 非管理员写入 | 403 |

**5.3 未覆盖**

- 前端设置页编辑入口尚未提供（下一 CR 补）；
- 无发送预览与测试发送；
- 模板只支持纯文本，占位符不做 HTML 转义。

## 6. 回滚方案

1. `alembic downgrade 0068_product_reviewer_note_ignored` 删除列；
2. `git revert <本 CR 提交>` 并重新部署后端；
3. 已保存的模板随列删除丢失，无额外清理。

## 7. 遗留与下一步

- 设置页需要新增「事件通知模板」编辑区块；
- 无模板预览、测试发送与 HTML 正文；
- 下一步补前端设置入口，并继续法规问答会话多轮等。

## 8. 决策记录

1. **模板与整改邮件模板分开存储**：事件通知字段与整改事件占位符不同，单独配置更直观；
2. **占位符白名单在路由层校验**：与整改模板的 pydantic 校验互补，错误信息更明确；
3. **通知发送时读库取模板**：不做进程内缓存，保证设置修改立即生效。
