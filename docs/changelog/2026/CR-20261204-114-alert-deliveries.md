# CR-20261204-114 · 通知投递记录与失败重试

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-114 |
| 项目版本 | v0.76.0 → v0.77.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（平台 / 通知） |
| 关联里程碑 | C4 合规运营（整改通知）与 C2 法规问答（来源告警） |
| 关联 CR | CR-20261204-111（整改 Webhook）；CR-20261204-112（法规来源告警） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

整改提醒（CR-111）与法规来源告警（CR-112）都已接入 Webhook，但发送是 best-effort：
失败只写一条审计与应用日志，没有投递记录，也没有自动重试。站点抖动或接收方短时不可用时，
通知会永久丢失，运维事后也无法回答「这条告警到底发没发、试了几次、下次什么时候再试」。
本条补三件事：每次发送落一条投递记录、失败按指数退避重试、提供可手动/定时执行的重投脚本。

## 2. 变更内容

**2.1 数据模型与迁移**

- 迁移 `0037_alert_deliveries` 新建 `alert_deliveries`：
  `tenant_id` / `channel`（webhook）/ `event` / `target`（发送时地址）/ `payload`（原始 JSON）/
  `payload_digest`（SHA-256）/ `status`（sent / failed）/ `attempts` / `last_error` /
  `related_id`（整改任务或法规来源 ID）/ `next_attempt_at` / 创建与更新时间；
- 索引 `(status, next_attempt_at)`、`(tenant_id, created_at)`、`tenant_id`。

**2.2 平台服务（`platform/alert_delivery.py`）**

| 函数 | 作用 |
| --- | --- |
| `retry_delay_seconds(attempts)` | 失败 n 次后的等待：`300 × 2^(n-1)` 秒，封顶 86400 秒 |
| `record_delivery(...)` | 发送后落一行：成功 `sent`、清空下次时间；失败 `failed`、写首次退避时间 |
| `list_due(...)` | 到期且未达上限的失败记录，按 `next_attempt_at` 正序，可限条数/租户 |
| `mark_attempt(...)` | 重投结果写回：`attempts+1`；成功或达到 5 次后停止自动重试 |
| `post_payload(...)` | 按记录里的地址重发 JSON，超时 5 秒，异常只返回错误不抛出 |
| `retry_due(...)` | 批量重投，支持 `dry_run` 与注入假 sender（测试不联网） |

常量：`MAX_ATTEMPTS=5`、`RETRY_BASE_SECONDS=300`、`RETRY_MAX_SECONDS=86400`。

**2.3 接入现有告警**

- `domains/compliance/remediation_watch.py`：`_notify` 在推送后落投递记录
  （`related_id=task_id`、`event` 为提醒/升级动作、目标地址取当前配置）；记录失败只记日志，
  不影响提醒/升级置位与原有审计；
- `domains/law/watch.py`：`notify_check_result` 新增可选 `session`，跨阈值失败/恢复推送后落记录
  （`related_id=source_id`、租户取默认租户）；进程内巡检与 `POST /law/sources/{id}/check` 共用。

**2.4 重试脚本与审计**

- `scripts/retry_alert_deliveries.py`：`--limit`（默认 50）/ `--dry-run`，缺表退出码 2；
- 实际重投过记录时写审计 `alert_delivery_retried`（到期/尝试/成功/失败条数，`actor_email=ops-script`）；
- 审计页新增「通知投递重试」筛选项。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`platform/alert_delivery.py`（新增）、`domains/compliance/remediation_watch.py`、`domains/law/watch.py`、`api/routers/law.py`、`alembic/versions/0037_*`、`scripts/retry_alert_deliveries.py`（新增） |
| 前端页面 | 是 | 审计页新增「通知投递重试」筛选项；无独立投递记录页 |
| 数据模型/迁移 | 是 | 迁移 0037 新建 `alert_deliveries` |
| 配置/环境变量 | 否 | 复用既有 Webhook URL/超时配置；退避与上限为模块常量 |
| 规则 DSL / Prompt | 否 | — |
| 部署清单 | 是 | 可增加 cron 调 `scripts/retry_alert_deliveries.py`；API 启动自动迁移到 0037 |
| 权限/安全 | 是 | 投递记录仅运维脚本与内部读取；载荷保存业务标题、责任人邮箱等内部信息，不含密钥；日志仍只记事件与目标 |

## 4. 兼容性与迁移

- 新表与新增内部行为，不影响既有接口响应与告警语义；
- 未配置 Webhook 时不会产生投递记录，行为等价 v0.76.0；
- 首次失败记录 `attempts=1`、`next_attempt_at=+300 秒`，最多再试 4 次；
- 回滚：`git revert <本 CR 提交>` 并 `alembic downgrade 0036_remediation_attachments`
  （删除投递记录；既有审计与告警配置不受影响）。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**380 passed + 6 skipped**（新增 7 项投递用例）；
- `ruff check src tests scripts`：通过；
- `alembic upgrade head` + `alembic check`：无漂移（迁移头 0037）；
- `cd apps/web && npx tsc --noEmit`：通过。

**5.2 用例覆盖（`tests/test_alert_deliveries.py`）**

| 场景 | 断言 |
| --- | --- |
| 退避公式 | 1 次 300 秒、2 次 600 秒、3 次 1200 秒，20 次封顶 86400 秒，0 次为 0 |
| 落库 | 成功 `sent` 且无下次时间；失败 `failed`、`attempts=1`、下次时间正确、摘要非空 |
| 重投 | 到期记录被重发、`attempts=2`、状态转 `sent`、下次时间清空 |
| dry-run | 只统计不发送，记录保持失败 |
| 上限 | 第 5 次失败后 `next_attempt_at` 清空，`list_due` 不再返回 |
| 整改联动 | 推送失败仍置位升级，并落一条 `failed` 投递记录（任务、事件、目标、租户正确） |
| 法规联动 | 跨阈值推送成功落一条 `sent` 记录，恢复时不重复 |

测试通过假 sender 与假 fetcher 注入，不发起真实网络请求。

## 6. 回滚方案

1. `git revert <本 CR 提交>`；
2. `alembic downgrade 0036_remediation_attachments` 删除投递记录表；
3. 如有 cron 任务，移除 `retry_alert_deliveries.py` 调度；
4. 重启 API 后回到「发送失败只写审计与日志」的行为，告警本身不受影响。

## 7. 遗留与下一步

- 投递记录无独立查询页面与 API，只能查库或看脚本输出；无按事件/状态/租户筛选；
- 载荷明文保存标题、责任人邮箱等内部信息，无加密与留存清理，建议补留存策略；
- 发送失败时错误摘要为通用「推送失败」（现有 `send_alert` 只返回布尔），重投失败才记录具体异常；
- 重试无抖动、无并发锁，多副本同时跑脚本可能重复投递；
- 未覆盖数据源同步告警（`domains/assets/alerts.py`），下一步可统一接入；
- 无按租户/按事件配置接收人与目标地址，仍为全局单 URL。

## 8. 决策记录

- **落库放到平台层**：整改与法规两套告警共用同一套退避与上限，避免各自实现分叉；
- **保存原始载荷而非摘要**：重试必须原样重发，摘要同时保留用于对账与去重；
- **重试目标取记录里的地址**：配置后来改了 URL 也不影响历史记录的投递语义，便于排障；
- **首次失败 attempts=1 并立即排 300 秒后重试**：与资产同步/审查队列的「首次失败即退避」保持一致，
  但通知对时效更敏感，基数取 5 分钟而非 30 分钟；
- **上限 5 次后停止**：避免接收方长期不可用时无限重试，保留记录供人工判断。
