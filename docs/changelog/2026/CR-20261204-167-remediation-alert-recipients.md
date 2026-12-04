# CR-20261204-167 · 按严重度配置整改告警接收人（租户级）

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-167 |
| 项目版本 | v0.126.0 → v0.127.0 |
| 变更类型 | feat（租户级配置新列 + 设置接口 + 通知接收人解析，无接口契约破坏） |
| 日期 | 2026-12-04 |
| 责任人 | A（后端） |
| 关联里程碑 | M2 产品化 · 整改闭环 |
| 关联 CR | CR-20261204-165（租户级自动会签人，同构模式）、CR-20261204-111（整改提醒/升级 Webhook）、CR-20261204-133（整改告警邮件通道）、CR-20261204-114（投递记录与退避重试）、CR-20261204-166（转派通知，本 CR 调整其 `recipients` 来源） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

整改提醒/升级与转派通知的接收人此前只有部署级全局配置 `IDCA_REMEDIATION_ALERT_RECIPIENTS`（逗号分隔、不分租户、不分严重度）：STATE §7 如实记录「接收人只是载荷字段不按租户分流」，§8 下一步第 4 条一直列着「按严重度/租户配置接收人」。多租户部署时，所有租户的整改通知只能路由到同一组邮箱；高危任务与低危任务也无法分流到不同负责人。

CR-165 已为「自动会签人」建立了租户级按严重程度（high/medium/low）覆盖全局配置的模式（`tenant_settings` 新 JSON 列 + 设置接口 + 整表替换语义）。本 CR 用同一模式为整改告警接收人补齐租户级配置：

- 新列 `tenant_settings.remediation_alert_recipients_by_severity`（迁移 0049），NULL 回落全局；
- `GET/PUT /api/v1/settings/remediation-alert-recipients` 读写接口（与自动会签人同构）；
- 通知路径统一按「任务严重度 → 租户配置 → 全局配置」解析接收人：Webhook 载荷的 `recipients` 与提醒/升级邮件收件人都走新解析；转派邮件保持 CR-166 决策（固定新责任人）不变；
- 设置页新增「整改告警接收人」卡片，与自动会签人卡片同构。

## 2. 变更内容

### 2.1 数据模型与迁移

- `platform/models.py`：`TenantSettings` 新增 `remediation_alert_recipients_by_severity`（JSON nullable）。NULL 表示未配置、回落全局 `IDCA_REMEDIATION_ALERT_RECIPIENTS`（全局配置不分档，三档生效值相同）；非 NULL（含空对象）时整表替换全局：缺失的严重度没有接收人、不回落。
- 迁移 `alembic/versions/0049_tenant_remediation_alert_recipients.py`（`down_revision = 0048_tenant_remediation_approvers`），upgrade 加列、downgrade 删列。

### 2.2 服务层（`domains/settings/service.py`）

- 模块与 `TenantSettings` 的 docstring 补充告警接收人。
- `remediation_alert_recipients(tenant_id) -> (override, effective, global_map)`：与 `remediation_approvers` 同构；宽容解析（单字符串按逗号分隔、非法档位记 warning 并按空处理），归一复用 `remediation.normalize_approvers`（去空去重小写）。
- `update_remediation_alert_recipients(tenant_id, actor_email, by_severity=None)`：`None` 清除覆盖；非 `None` 只保留非空列表（整表替换）。
- `alert_recipients_for(tenant_id, severity) -> list[str]`：通知路径的统一入口，租户覆盖优先、未覆盖回落全局。

### 2.3 通知路径接入

- `domains/compliance/remediation_alerts.py`：
  - 新增常量 `ALERT_SEVERITIES = ("high", "medium", "low")` 与 `MAX_ALERT_RECIPIENTS = 10`（与自动会签人 `MAX_APPROVERS` 同口径）；
  - `email_recipients(owner_email, configured=None)` 增加可选参数：调用方传入已按租户/严重度解析好的接收人，缺省时保持旧行为（取全局配置）；「配置优先、为空回落责任人」的既有语义不变。
- `domains/compliance/remediation_watch.py`：`_notify` 的 `recipients` 改为 `SettingsService(session).alert_recipients_for(item.tenant_id, item.severity)`；邮件收件人改为 `email_recipients(item.owner_email, recipients)`。提醒/升级的幂等、审计、投递记录与重试行为不变。
- `domains/compliance/remediation_notify.py`：转派通知 Webhook 载荷的 `recipients` 同样改走 `alert_recipients_for`（未配置时回落全局，与旧行为兼容）；**邮件收件人仍固定为新责任人**（CR-166 决策不动，模块 docstring 同步更新）。

### 2.4 接口（`api/schemas.py`、`api/routers/settings.py`）

- 新 schema `RemediationAlertRecipientsRead / Update`（与会签人 schema 同构）：`by_severity`（null=未覆盖）、`effective_by_severity`、`global_by_severity`、`max_recipients`、`updated_by`、`updated_at`；Update 校验档位仅限 high/medium/low、每档 ≤ 10。
- 新端点 `GET/PUT /api/v1/settings/remediation-alert-recipients`：读权限 `SettingsReadUser`、写权限 `SettingsWriteUser`；PUT 写 `settings_updated` 审计（`section="remediation_alert_recipients"`、`overridden`、各档人数 `counts`）。

### 2.5 前端（`apps/web`）

- `lib/types.ts`：新增 `RemediationAlertRecipients` 类型；`lib/api.ts`：新增 `getRemediationAlertRecipients` / `updateRemediationAlertRecipients`。
- `app/settings/page.tsx`：新增「整改告警接收人」卡片（按严重度文本框、生效值展示、保存 / 清空覆盖 / 最近操作人），与会签人卡片同构；加载时并行读取。会签人与接收人共用的「覆盖值 ↔ 文本」helper 泛化为 `severityEmailsToText`。

### 2.6 测试

新增 `tests/test_settings_remediation_alert_recipients.py`（9 用例）：

- 未配置租户：`by_severity is None`，三档生效值等于全局配置（全局不分档）；
- 保存：去空/去重/小写归一，空列表不落库，medium 留空不回落全局；回读一致；
- 租户隔离：A 租户覆盖不影响 B 租户读取；
- 巡检集成：租户只配 high 时，高危任务的 Webhook 载荷 `recipients` 为租户值、中危任务为空列表（整表替换语义）；
- 转派集成：转派通知 Webhook 载荷的 `recipients` 为租户按严重度配置值；
- 邮件回落：该档无接收人时邮件收件人回落任务责任人（单元级）；
- 非法载荷：未知档位与单档超 10 人 → 422；
- 权限：reviewer/auditor/outsider 调用 PUT → 403；
- 审计：`section="remediation_alert_recipients"`、`overridden`、`counts` 正确。

既有 `tests/test_remediation_approver_settings.py` / `tests/test_remediation_alerts.py` / `tests/test_remediation_transfer_notify.py` 全部保持通过（通知路径改造由其回归兜底）。

### 2.7 文档

本 CR；`docs/changelog/README.md` 索引、`STATE.md`、`docs/下一步清单.md` 与三处版本号（0.127.0）同步。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 迁移 0049：`tenant_settings` 加列 `remediation_alert_recipients_by_severity`（nullable JSON，无需回填） |
| 接口 | 新增 `GET/PUT /api/v1/settings/remediation-alert-recipients`；既有整改任务接口契约不变 |
| 通知行为 | 未配置租户行为与旧版完全一致（回落全局）；配置覆盖后 Webhook `recipients` 与提醒/升级邮件收件人随任务严重度变化；转派邮件收件人不变（固定新责任人） |
| 前端 | 设置页新增接收人卡片；其它页面无改动 |
| 测试 | 新增 9 用例；既有整改通知与设置用例零改动通过 |
| 文档 | 本 CR、索引、STATE、下一步清单、版本号三处 |

## 4. 兼容性与迁移

- 迁移只加 nullable 列，存量租户 `NULL` → 回落全局配置，升级后行为不变。
- 全局 `IDCA_REMEDIATION_ALERT_RECIPIENTS` 继续作为默认值；租户覆盖是 opt-in。
- 转派通知（CR-166）Webhook 载荷 `recipients` 在未配置租户下与旧版相同；配置覆盖后会按严重度变化——接收方本来就应把 `recipients` 当作路由信息处理，无需改造。
- 回滚：downgrade 0049 删列即可，配置无害留存于全局项。

## 5. 验证方式与结果

**5.1 聚焦用例**：`pytest tests/test_settings_remediation_alert_recipients.py tests/test_remediation_approver_settings.py tests/test_remediation_alerts.py tests/test_remediation_transfer_notify.py -q` → **32 passed**（17.55s）。

**5.2 静态检查**：`ruff check`（改动文件）→ 「All checks passed!」；`tsc --noEmit`（apps/web）→ 无输出（通过）。

**5.3 迁移**：`alembic upgrade head` + `alembic check` → 「No new upgrade operations detected.」。

**5.4 全量回归**：`pytest -q` → **526 passed + 6 skipped**（SQLite 基线；新增 9 个用例）。

## 6. 回滚方案

1. `alembic downgrade 0048_tenant_remediation_approvers`（删除新列）。
2. 回退 `settings/service.py` 的三个方法、schemas 的两个模型与 settings router 的两个端点；回退 `remediation_alerts.email_recipients` 的可选参数与常量。
3. 回退 `remediation_watch._notify` 与 `remediation_notify.notify_transfer` 的接收人解析（恢复 `parse_recipients(全局配置)`）。
4. 前端回退设置页卡片与 api/types 增量；删除新测试文件；版本号回退 0.126.0，文档同步回退。

## 7. 遗留与下一步

- 全局配置仍不分严重度（部署级只有一份列表），租户级才有分档；后续若需要全局分档可复用同一 JSON 解析。
- 接收人只存邮箱字符串，不校验格式与租户成员关系；Webhook 路由仍由接收方按载荷决定。
- 重开审批与次数统计、批量转派、告警邮件模板化与短信通道仍未实现（STATE §8 第 4 条剩余项）。
- 短信通道需要外部服务商账号（外部阻塞），按既定规则跳过。

## 8. 决策记录

- **复用 CR-165 的租户配置模式而非新表**：同一张 `tenant_settings`、同一 JSON 列形态、同一「NULL 回落全局、非 NULL 整表替换」语义、同一设置页交互；新表会引入第二套读写与迁移成本，收益为零。
- **整表替换语义（缺失档位不回落全局）**：与自动会签人一致——租户显式配置即声明「我的分档规则」，部分档位留空表达「该档不通知任何人」，而不是悄悄回落全局；需要回落全局时用「清空覆盖」。
- **归一复用 `normalize_approvers`**：接收人与会签人的归一规则（去空、去重、小写、上限 10）完全一致，复制一份只会漂移；函数名不带会签语义（`normalize_approvers`），跨用无障碍。
- **`alert_recipients_for` 放 SettingsService**：解析需要读 `tenant_settings`，watch 与 notify 都需要同一逻辑；放 service 避免 `remediation_alerts ↔ settings.service` 的循环导入（service 已依赖 `remediation_alerts.parse_recipients`）。
- **邮件「配置优先、为空回落责任人」语义保留**：该语义是 CR-133 的既有决策（未配置接收人时至少让责任人知道），本 CR 只在「配置」上增加租户分档维度；转派邮件固定新责任人是 CR-166 的独立决策，不受本 CR 影响。
- **未配置时行为完全兼容**：新列 NULL、全局配置照旧，升级即生效、无迁移回填与行为突变。