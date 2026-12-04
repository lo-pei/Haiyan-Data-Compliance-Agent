# CR-20261204-135 · 法规来源告警邮件通道

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-135 |
| 项目版本 | v0.97.0 → v0.98.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（法规来源闭环） |
| 关联里程碑 | M2 试点准备（告警可送达） |
| 关联 CR | CR-20261204-94（来源失败退避与告警）；CR-20261204-114（通知投递记录与重试）；CR-20261204-133（整改告警邮件通道） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

法规来源监听跨阈值失败与恢复时只有 Webhook 一个出口，客户环境没有事件网关时告警等于没有：
`alert_deliveries` 会一直堆失败记录，值班人员看不到「某个官方来源已连续抓不到」。
CR-133 已经把 SMTP 邮件通道与按通道重投做成了平台能力，本条把法规来源告警接上去，
邮件与 Webhook 并存、各落一条投递记录，复用同一条重试链路。

## 2. 变更内容

- `platform/config.py`：新增 `law_watch_alert_recipients`（`IDCA_LAW_WATCH_ALERT_RECIPIENTS`，默认空）；
  `.env.example` 同步补 `IDCA_LAW_WATCH_ALERT_WEBHOOK_URL` 与 `IDCA_LAW_WATCH_ALERT_RECIPIENTS` 示例。
- `domains/law/alerts.py`：
  - 新增 `parse_recipients`（逗号/分号分隔、去空去重、保持顺序，委托 `platform/email.split_recipients`）
    与 `email_recipients`（读配置、留空即不启用）；
  - 新增 `send_email_alert(payload, recipients)`：复用 `email.payload_email` 转主题与正文，
    收件人为空或 SMTP 未配置时返回 `(False, 原因)`，不抛出；
  - 模块文档补邮件通道说明。
- `domains/law/watch.py`：
  - 新增 `_record_alert_delivery`：投递记录写入失败只记日志，不影响来源状态与告警；
  - `notify_check_result` 改为按通道各发一次：Webhook 用 `alerts.send_alert`、邮件用
    `alerts.send_email_alert`，各自落一条 `alert_deliveries`（`channel=webhook` 时 `target` 为 URL，
    `channel=email` 时 `target` 为逗号连接的收件人）；任一成功即算通知成功，全失败保留 `failed`
    记录供 `scripts/retry_alert_deliveries.py` 按通道重投；未配置的通道不发送也不落记录。
- `tests/test_law_watch_alerts.py`：补 5 条用例（收件人解析、仅邮件、双通道、邮件失败留待重投、缺 SMTP 跳过）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `domains/law/alerts.py`、`domains/law/watch.py`、`platform/config.py`、`.env.example` |
| 前端页面 | 否 | `/law` 与 `/deliveries` 直接读取投递记录，无需改页面 |
| 数据模型/迁移 | 否 | 复用 `alert_deliveries` 既有列（`channel`/`target`/`status`），无迁移 |
| 配置/环境变量 | 是 | 新增 `IDCA_LAW_WATCH_ALERT_RECIPIENTS`，默认空即不启用邮件 |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 否 | 无迁移；启用邮件需同时配置 `IDCA_SMTP_*` |
| 权限/安全 | 是 | 无新增接口与权限；邮件正文为载荷 JSON，不含正文与凭据 |

## 4. 兼容性与迁移

- 未配置收件人时行为与 v0.97.0 一致：只发 Webhook（未配置 Webhook 则不发）；
- 配了收件人但 `IDCA_SMTP_HOST` 为空时，邮件通道静默跳过、不留失败记录，避免把「未部署邮件」当成告警失败；
- 投递记录数量变化：双通道开启时同一次事件落两条（`webhook` / `email`），`/deliveries` 页按通道区分；
- 回滚：revert 提交即可，`alert_deliveries` 中已有的 `channel=email` 记录仍可由重投脚本处理，无需清库。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**426 passed + 6 skipped**；
- `tests/test_law_watch_alerts.py`：**15 passed**（新增 5 条）；
- `ruff check src tests scripts`：通过；
- `npx tsc --noEmit`（`apps/web`）：通过；
- `alembic check`：迁移头 `0041`，无漂移。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_parse_recipients_splits_and_dedupes` | 空串返回空表；分号/逗号混用、空格与重复项被去掉且保持顺序 |
| `test_email_only_channel_sends_and_records` | 只配邮件时发一次、收件人去重、主题含事件名，落一条 `channel=email` 的 `sent` 记录且 `target` 为逗号收件人 |
| `test_webhook_and_email_record_both_channels` | 双通道各发一次，同一次事件落两条记录，`webhook` 目标为 URL、`email` 目标为收件人 |
| `test_email_failure_leaves_record_for_retry` | 邮件失败时留下 `failed` 记录、`attempts=1`、`next_attempt_at` 非空且错误含原因，可被重投脚本捞取 |
| `test_email_skipped_when_smtp_missing` | 配了收件人但无 SMTP 时既不发送也不留投递记录 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`，重启 API；告警退回只发 Webhook；
2. 无需迁移回滚；已产生的 `email` 投递记录可保留，重投脚本会按 SMTP 配置重发或失败退出；
3. 若只想临时停用邮件，清空 `IDCA_LAW_WATCH_ALERT_RECIPIENTS` 后重启即可。

## 7. 遗留与下一步

- 邮件正文为载荷 JSON，无 HTML 模板与分级标题；
- 收件人为全局配置，无租户级、无订阅/退订与发送频率限制；
- 同步告警（`domains/assets/alerts.py`）仍只有 Webhook，可按本条同样方式接入；
- SMTP 密码仍为明文环境变量，未接密钥管理。

## 8. 决策记录

- **按通道分记录**：一条记录对应一次发送，重投时才能只重发失败通道，不会把已成功的 Webhook 重复推送；
- **任一成功即算成功**：与整改告警口径一致，避免因一个通道抖动把已送达的告警判成失败；
- **SMTP 未配置时跳过邮件**：配置了收件人但服务器没部署时不留失败记录，防止重投队列被必然失败的记录占满；
- **不新增审计事件**：沿用 `law_source_failed` / `law_source_recovered` 的投递记录表达结果，避免审计事件膨胀。
