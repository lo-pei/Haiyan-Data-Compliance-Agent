# CR-20261204-133 · 整改告警邮件通道（SMTP）

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-133 |
| 项目版本 | v0.95.0 → v0.96.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（通知通道） |
| 关联里程碑 | M2 试点准备（通知可落地） |
| 关联 CR | CR-20261204-93（整改通知 Webhook）；CR-20261204-96（投递记录与重试）；CR-20261204-102（投递查询与手动重投） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

整改提醒与升级目前只能推 Webhook，试点环境没有现成的接收端，通知实际上「配了也没人收到」。
本条新增 SMTP 邮件通道，与 Webhook 并存或二选一；发送结果同样写 `alert_deliveries`，
失败记录可按通道重投，让整改通知在只有邮箱的客户环境也能闭环。

## 2. 变更内容

- `platform/config.py`：新增 `smtp_host` / `smtp_port`（587）/ `smtp_username` / `smtp_password` /
  `smtp_from`（留空回落账号）/ `smtp_starttls`（默认开）/ `smtp_timeout_seconds`（10）；
  `.env.example` 同步示例。
- 新增 `platform/email.py`：`smtp_configured`、`split_recipients`、`build_message`、
  `_send_sync`（`smtplib` + 可选 STARTTLS/登录）、`send_email`（`asyncio.to_thread` 包装，
  失败返回错误文本不抛出）、`payload_email`（主题 `[IDCA] 事件：标题`，正文为载荷 JSON）。
- `domains/compliance/remediation_alerts.py`：新增 `email_recipients(owner_email)`
  （配置的接收人优先，为空回落任务责任人）与 `send_email_alert(payload, owner_email)`。
- `domains/compliance/remediation_watch._notify`：Webhook 与邮件各自独立发送、各自落一条
  投递记录（`channel=webhook|email`）；任一通道成功即算通知成功，全部失败才写
  `remediation_task_notify_failed`；审计 `detail.channels` 记录逐通道结果，
  保留 `channel` 为成功/尝试通道的逗号串；两通道均未配置时仍只写审计。
- `platform/alert_delivery.dispatch`：自动重投与手动重投按 `channel` 分发，
  邮件通道把 `target` 按逗号拆成收件人后走 SMTP；`retry_due` / `retry_one` 共用该分发。
- 投递控制台无需改动：`/deliveries` 已展示 `channel` 字段。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/config.py`、`platform/email.py`（新增）、`platform/alert_delivery.py`、`domains/compliance/remediation_alerts.py`、`domains/compliance/remediation_watch.py` |
| 前端页面 | 否 | `/deliveries` 已显示通道标识 |
| 数据模型/迁移 | 否 | 复用 `alert_deliveries.channel` 与既有退避字段 |
| 配置/环境变量 | 是 | 新增 `IDCA_SMTP_*` 七项，默认空 = 关闭 |
| 规则 DSL / Prompt | 否 | — |
| 部署清单 | 是 | 需要出网访问 SMTP 服务器；`.env.example` 已补配置项 |
| 权限/安全 | 是 | SMTP 密码只从环境读取、不落库不出现在接口；审计只记收件人，不记邮件正文 |

## 4. 兼容性与迁移

- 未配置 `IDCA_SMTP_HOST` 时行为与旧版完全一致（仅 Webhook 或只写审计）；
- 已有 `channel=webhook` 的投递记录重投逻辑不变，旧记录无需迁移；
- 审计 `detail.channel` 原为固定 `"webhook"`，现为实际尝试通道的逗号串（单通道时值不变）；
- 回滚：revert 提交或清空 `IDCA_SMTP_*`，已落库的邮件投递记录保留但不再自动重投。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**418 passed + 6 skipped**；
- `tests/test_remediation_alerts.py` 与 `tests/test_alert_deliveries.py` 合计 **16 passed**（新增 4 条）；
- `ruff check src tests scripts`：通过；
- 无前端代码改动，`npx tsc --noEmit` 沿用上一版通过结果；
- 无迁移变更，迁移头仍为 `0040_law_qa_feedback`。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_email_recipients_prefers_configured_then_owner` | 配置接收人优先且去重；为空回落责任人；责任人也空则为空 |
| `test_email_channel_notifies_and_records_delivery` | 仅配 SMTP 时发送成功、主题含事件与标题、正文含任务编号；投递记录 `channel=email`、`target=收件人`、`status=sent`；审计 `channels={"email": true}` |
| `test_email_failure_is_recorded_for_retry` | SMTP 抛错时任务状态不变、投递记录 `failed` 且写入下次尝试时间、审计 `channels={"email": false}` |
| `test_retry_one_dispatches_email_channel` | 邮件通道手动重投按逗号拆收件人、主题与正文生成正确、记录置 `sent` |

## 6. 回滚方案

1. `git revert <本 CR 提交>`，重启 API；
2. 清空 `IDCA_SMTP_*` 即回到纯 Webhook 模式；
3. `alert_deliveries` 中 `channel=email` 的历史记录保留，旧版重投脚本会按 Webhook 处理，
   建议回滚后先清理或忽略这些记录。

## 7. 遗留与下一步

- 邮件仅接入整改提醒/升级，法规来源与同步告警仍只有 Webhook；
- 正文为 JSON 文本，无 HTML 模板、附件与品牌化；
- SMTP 密码为明文环境变量，未接入密钥管理；
- 收件人只来自配置或责任人，无用户级订阅/退订与发送频率限制；
- 无短信通道。

## 8. 决策记录

- **邮件与 Webhook 并列而非替代**：不同客户环境接入能力不同，二者可同时开启；
- **任一通道成功即算成功**：避免一个通道故障把已送达的通知标成失败、触发无意义重投；
- **投递记录按通道各落一行**：重投与排障能精确到通道，页面无需改结构即可区分；
- **正文用 JSON 而非模板**：与 Webhook 载荷同源，避免两套内容口径，后续再抽模板。
