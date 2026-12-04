# CR-20261204-171 · 租户级整改通知邮件模板

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-171 |
| 项目版本 | v0.130.0 → v0.131.0 |
| 变更类型 | feat（租户级整改通知邮件模板 + 设置接口 + 通知路径渲染，含迁移 0052） |
| 日期 | 2026-12-04 |
| 责任人 | A（后端 + 前端） |
| 关联里程碑 | M2 产品化 · 整改闭环 |
| 关联 CR | CR-20261204-115（整改告警邮件通道）、CR-20261204-149（投递详情与批量重投）、CR-20261204-164（租户级三值覆盖模式先例）、CR-20261204-166（整改转派通知）、CR-20261204-167（按严重度配置整改告警接收人） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

整改提醒、超期升级与转派三类通知在 Webhook 之外已可发邮件（CR-115 / CR-166），但邮件主题与正文一律由 `platform/email.payload_email` 生成：正文是载荷 JSON 文本，对收件人不可读，也无法按租户定制措辞。STATE §7「邮件通道……正文为 JSON 无 HTML 模板」与 §8 第 4 条「告警邮件模板化与短信通道」是遗留最久的一项。短信通道依赖外部服务商账号（外部阻塞，跳过）；本 CR 完成其中的邮件模板化。

方案要点：为三类事件定义**内置中文默认模板**（主题保持旧格式，正文改为可读文本），租户可在设置页按事件覆盖主题与正文；模板使用 `{{placeholder}}` 占位符，可用占位符按事件白名单校验；未覆盖或历史脏数据整体回落内置默认；未模板化的事件（法规来源告警等）仍回落原 JSON 正文，Webhook 载荷完全不变。

## 2. 变更内容

### 2.1 数据（迁移 0052）

- `tenant_settings.remediation_email_templates`（JSON，nullable）：租户级模板覆盖值；`NULL` 表示未覆盖、整体回落内置默认；非 `NULL` 时为按事件的 `{subject, body}` 字典，**按事件合并**——列出的事件用租户模板，未列出的事件沿用内置默认。

迁移 `0052_remediation_email_templates`（down_revision `0051_remediation_reopen_approval`）加列，downgrade 删列。

### 2.2 模板模型与渲染（`platform/email.py`）

- 模板事件 `TEMPLATE_EVENTS`：`remediation_task_reminded / remediation_task_escalated / remediation_task_transferred`，与巡检、转派通知实际发出的事件一致；
- 占位符按事件白名单：公共占位符 `event / tenant_id / task_id / title / status / severity / owner_email / due_at / checked_at / occurred_at`，`reminded` 另可用 `hours_left`，`escalated` 另可用 `overdue_hours`，`transferred` 另可用 `previous_owner / actor_email`；
- 内置中文默认模板 `DEFAULT_EMAIL_TEMPLATES`：三类事件均给出可读正文（任务编号/标题/状态/风险等级/责任人/截止时间 + 事件相关字段），主题保持旧版 `[IDCA] {{event}}：{{title}}`；
- `render_template` 按 `{{name}}` 渲染，未知占位符渲染为空串（避免残留原始花括号）；`template_values` 把载荷转字符串，`None` 跳过、列表以顿号连接；
- `validate_email_template(event, subject, body)`：事件白名单、主题/正文 strip 后非空、主题 ≤200 字符、正文 ≤4000 字符、占位符必须在该事件白名单内，不合法抛中文 ValueError；
- `email_content(payload, templates=None)`：租户模板优先（主题或正文为空的脏数据视同未配置）→ 内置默认 → 非模板化事件回落 `payload_email`。

### 2.3 设置接口

新增 `GET /api/v1/settings/remediation-email-templates`（`settings:read`）与 `PUT`（`settings:write`）：

- GET 返回 `templates`（租户覆盖原始值，可为 `null`）、`effective`（按事件合并后的生效模板）、`defaults`（内置默认）、`events`、`placeholders`（各事件可用占位符）、`max_subject_length / max_body_length` 与 `updated_by / updated_at`；
- PUT 载荷 `templates` 为 `{event: {subject, body}}` 或 `null`（清除覆盖、回落内置默认）；事件键用 `Literal` 限定为三个模板事件，未知事件 422；主题/正文长度由 pydantic 约束，空白、长度越界与未知/跨事件占位符统一 422（校验失败不落库）；
- 每次 PUT 写审计 `settings_updated`，detail 含 `section=remediation_email_templates / overridden / events`。

### 2.4 通知路径接入与缺陷修复

- `remediation_watch._notify`：按任务租户取生效模板，`send_email_alert` 以模板渲染主题与正文；Webhook 载荷不变；
- `remediation_notify.notify_transfer`：同样取租户模板渲染转派邮件；收件人仍固定为新责任人；
- 同一份载荷同时进 Webhook 与投递记录，程序化对接方行为不变；邮件正文不再与载荷 JSON 相同，排障时以 `/deliveries` 详情载荷为准；
- **顺带修复**：巡检 `_notify` 已按租户解析邮件收件人（CR-167），但 `send_email_alert` 内部仍重算全局接收人，导致租户级接收人配置对提醒/升级邮件不生效。本次给 `send_email_alert` 增加 `recipients` 关键字参数，由调用方传入已解析的收件人。

### 2.5 前端（apps/web）

- 设置页新增「整改通知邮件模板」区块：每个模板事件一张卡片，展示可用占位符与主题/正文长度上限；主题与正文输入（未配置时预填内置默认）、保存与清空覆盖按钮、最近操作人；
- `lib/types.ts` 新增 `RemediationEmailTemplate` / `RemediationEmailTemplates` 类型，`lib/api.ts` 新增 `getRemediationEmailTemplates` / `updateRemediationEmailTemplates`。

### 2.6 测试

新增 `tests/test_settings_remediation_email_templates.py` 10 个用例：未配置租户跟随内置默认（事件顺序、defaults==effective、占位符与长度上限）、部分覆盖按事件合并与持久化、租户隔离、非法模板 422（未知事件、未知占位符、跨事件占位符、空白主题、超长主题，且失败不落库）、清除覆盖回落默认、写权限（reviewer/auditor/outsider 403，只读可读）、审计写入、`email_content` 默认与自定义渲染及非模板化事件回落、巡检邮件按租户模板渲染与收件人回落责任人、转派邮件按租户模板渲染且收件人为新责任人。

## 3. 影响范围

| 范围 | 内容 |
| --- | --- |
| API | 新增 `GET/PUT /api/v1/settings/remediation-email-templates`；既有接口契约不变 |
| 数据 | 迁移 0052：`tenant_settings.remediation_email_templates` 列（nullable JSON） |
| 配置 | 无新增环境变量（模板为租户级设置，内置默认随代码发布） |
| 邮件 | 提醒/升级/转派邮件主题保持旧格式、正文由载荷 JSON 改为模板渲染的可读文本；其它事件不变 |
| Webhook | 载荷与发送逻辑不变 |
| 前端 | 设置页「整改通知邮件模板」区块；`lib/types.ts` / `lib/api.ts` 新增类型与两个函数 |
| 权限 | 沿用 `settings:read / settings:write` |
| 依赖 | 无新增第三方依赖 |

## 4. 兼容性与迁移

- 列与接口均为纯增量；`NULL` 默认，升级后不配置任何东西时：主题与旧版一致（`[IDCA] <事件>：<标题>`），正文由 JSON 文本变为中文可读文本——依赖邮件正文为 JSON 的外部脚本应改用 Webhook 或 `/deliveries` 详情载荷（载荷本身未变）；
- 租户覆盖按事件合并：只改一个事件不影响其它事件的默认文案；新增模板事件时未覆盖租户自动获得默认模板；
- 设置覆盖语义（`NULL` 回落）与 CR-164/165/167/169/170 的租户覆盖模式一致；
- 巡检邮件收件人修复后，配了租户级接收人的租户，提醒/升级邮件将按配置的接收人发送（此前实际回落全局/责任人）——这是对 CR-167 文档语义的兑现，属于缺陷修复；
- 脏数据（事件缺主题或正文）读取时告警并视同未配置，不影响邮件发送。

## 5. 验证方式与结果

### 5.1 聚焦用例

`pytest tests/test_settings_remediation_email_templates.py tests/test_settings_remediation_alert_recipients.py tests/test_remediation_transfer_notify.py tests/test_remediation_alerts.py`：33 passed（本 CR 新增 10 例）。

### 5.2 静态检查

- `ruff check src alembic tests`：All checks passed；
- `npx tsc --noEmit`（apps/web）：无错误；
- `python scripts/check_changelog.py --mode all`：通过。

### 5.3 迁移检查

`alembic upgrade head` 后 `alembic check`：无新迁移（No new upgrade operations detected）。

### 5.4 全量回归

`pytest`：565 passed + 6 skipped（本 CR 新增 10 例；跳过项为既有外部依赖用例）。

## 6. 回滚方案

- 代码回滚：还原 `platform/email.py`、`domains/settings/service.py`、`api/schemas.py`、`api/routers/settings.py`、`remediation_watch.py`、`remediation_notify.py` / `remediation_alerts.py` 与前端三处文件即可；设置端点为纯新增，回滚不影响既有数据；
- 数据回滚：`alembic downgrade 0051_remediation_reopen_approval` 删除模板列（租户已保存的模板随之丢失）；
- 审计不可删，`settings_updated`（section=remediation_email_templates）记录保留。

## 7. 遗留与下一步

- **短信通道仍未做**：依赖外部服务商账号，属外部阻塞项，需用户拍板后接入；
- 邮件仍为纯文本：无 HTML 正文、发送预览与测试发送；占位符不做转义（纯文本邮件无注入面）；
- 模板无版本历史与恢复，多事件只能整体保存（调用方可只传部分事件，但接口无逐事件 PATCH）；
- 仅覆盖三类整改事件：法规来源失败/恢复、自动建单失败、同步告警等邮件仍为载荷 JSON 正文；
- 主题/正文长度上限（200/4000）为代码常量，不可按租户调整；
- 模板按事件白名单，新增可模板化事件需改代码与校验表。

## 8. 决策记录

1. **邮件模板与 Webhook 载荷分离**：`build_payload` 继续产出完整 JSON 供 Webhook 与投递记录使用，仅邮件通道经 `email_content` 渲染；不把模板塞进载荷，避免改变既有对接契约。
2. **默认主题保持 `[IDCA] {{event}}：{{title}}`**：与旧版 `payload_email` 完全一致，既有邮件过滤规则与测试断言不受影响；只改正文是本次有意的可读性提升。
3. **按事件合并覆盖而非整表替换**：租户只改想改的事件，未列出事件自动沿用默认；新增事件时存量租户无需补配置。与 CR-167 的「整表替换、缺失档位不回落」不同——那里缺档位=显式关闭有业务含义，这里缺事件只是没自定义文案。
4. **占位符按事件白名单隔离**：`overdue_hours` 不能用在提醒模板、`hours_left` 不能用在升级模板；写入时 422 拒绝，渲染时未知占位符置空，双保险防脏数据残留花括号。
5. **空白/超长校验放在 schema 与平台函数两层**：pydantic 负责请求级 422 与长度上限，`validate_email_template` 是唯一事实来源，供服务层与未来脚本复用；错误文案中文、可直接展示。
6. **非模板化事件回落 `payload_email`**：其它邮件（法规来源告警等）行为零变化，模板化范围可逐步扩大。
7. **顺带修复巡检邮件收件人**：`send_email_alert` 增加 `recipients` 参数，调用方传入按租户解析结果；这是 CR-167 语义的兑现，不改变函数对既有调用方的默认行为（不传时仍按全局解析）。