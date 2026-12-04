# CR-20261204-166 · 整改转派时通知新责任人

## 元信息

| 项 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-166 |
| 项目版本 | v0.125.0 → v0.126.0 |
| 变更类型 | feat（新增通知行为，无接口契约破坏） |
| 日期 | 2026-12-04 |
| 责任人 | A（后端） |
| 关联里程碑 | M2 产品化 · 整改闭环 |
| 关联 CR | CR-20261204-117（整改任务转派与期限调整）、CR-20261204-111（整改提醒/升级 Webhook 通知）、CR-20261204-133（整改告警邮件通道）、CR-20261204-114（通知投递记录与指数退避重试） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

整改任务支持转派（CR-20261204-117：`PATCH /remediation/tasks/{id}` 改责任人），但转派只追加 `update` 事件与 `remediation_task_updated` 审计，**新责任人不会收到任何通知**——他只能在下次打开页面时才发现任务已转给自己。而提醒/升级通知（CR-111 的 Webhook 与 CR-133 的邮件）只覆盖「临近到期」与「逾期」两个时点，不覆盖转派。STATE §8 下一步第 4 条一直列着「转派通知与批量转派」，§7 也如实记录「无转派通知」。

本 CR 在转派成功（责任人实际变化）后通知新责任人，复用既有通知设施：Webhook 与邮件通道、`alert_deliveries` 投递记录与指数退避重试、`/deliveries` 页面手动重投——不新增配置项、不新增数据表。

## 2. 变更内容

### 2.1 新模块（`domains/compliance/remediation_notify.py`）

- 常量 `TRANSFER_EVENT = "remediation_task_transferred"`。
- `notify_transfer(session, item, *, previous_owner, actor_email, now=None, trace_id="")`：
  - 通道解析：Webhook 取 `IDCA_REMEDIATION_ALERT_WEBHOOK_URL`；邮件要求责任人邮箱非空且 `IDCA_SMTP_HOST` 已配置（`email.smtp_configured()`）。两者都不可用时**静默返回空字典**——不发送、不写投递记录、不写审计，与既有提醒链路的「未配置只静默」口径一致。
  - 载荷：复用 `remediation_alerts.build_payload`，`event=remediation_task_transferred`，附 `previous_owner` 与 `actor_email`；Webhook 载荷的 `recipients` 仍取全局 `IDCA_REMEDIATION_ALERT_RECIPIENTS`，供接收方自行路由。
  - 邮件：**收件人固定为新责任人**，不走 `email_recipients` 的「配置优先、责任人回落」链——转派通知的意图就是让接手人知道任务已转给自己，全局接收人配置属于「提醒/升级」的分流配置，不应劫持转派通知。
  - 每次发送按通道写一条 `alert_deliveries`（`event=remediation_task_transferred`，失败记录带错误并进入既有指数退避重试与 `/deliveries` 手动重投）。
  - 审计：复用 `remediation_task_notified` / `remediation_task_notify_failed`，detail 含 `notify_event`、`channels`、`recipients`、`email_recipients`、`previous_owner`；任一通道成功即算通知成功，全部失败写失败审计。
- `record_delivery_safely(...)`：从 `remediation_watch` 的私有 `_record_delivery` 提取为共享函数（语义不变：投递记录写入失败只记日志，不影响通知与审计），供 watch 与新模块共用。

### 2.2 载荷构造（`domains/compliance/remediation_alerts.py`）

- `build_payload` 新增可选参数 `previous_owner` / `actor_email`，仅非空时加入载荷——提醒/升级载荷保持原有键集不变。

### 2.3 通知钩子（`api/routers/remediation.py`）

- `update_task` 在读取任务后记录 `previous_owner`；既有 `remediation_task_updated` 审计之后，若 `previous_owner` 非空且 `item.owner_email != previous_owner`（责任人**实际变化**），调用 `remediation_notify.notify_transfer`，传请求 trace_id 与操作者邮箱。
- 调用包裹 `try/except Exception`（`noqa: BLE001`）：通知失败只记 warning 日志，不影响转派结果与响应。
- 仅调整期限、或显式把责任人传回原值，都不构成转派，不通知。

### 2.4 巡检模块去重（`domains/compliance/remediation_watch.py`）

- 删除本地 `_record_delivery`，改从 `remediation_notify` 导入 `record_delivery_safely`；调用点参数与语义不变（提醒/升级行为零变化）。

### 2.5 测试

新增 `tests/test_remediation_transfer_notify.py`（6 用例）：

- Webhook 通道：转派后推送一次，载荷 `event` / `previous_owner` / `actor_email` / `owner_email` / `recipients` / `task_id` 正确；投递记录 `channel=webhook`、`status=sent`；审计 detail 含 `notify_event` / `channels` / `previous_owner`；
- 仅调整期限、或显式传回原责任人（配合期限调整构成有效变更）：均不推送、无投递记录、无两种通知审计；
- 邮件通道：配置了全局接收人 `lead@…` 时，邮件收件人仍为**新责任人**（配置不劫持），主题前缀含 `remediation_task_transferred`，投递记录 target 为新责任人；
- 双通道：`channels == {"webhook": true, "email": true}`，投递记录 channel 集合为 `{webhook, email}`；
- 失败留痕：Webhook 发送失败时 PATCH 仍 200、owner 已更新，投递记录 `failed` 且 `next_attempt_at` 非空（可重投），审计写 `remediation_task_notify_failed`；
- 双通道均未配置：静默（无投递记录、无通知审计），转派本身正常。

另修复 `tests/test_remediation_alerts.py::test_webhook_disabled_only_writes_audit` 的既有断言：共享测试库中其他用例会写通知审计，全局计数 `notified_total == 0` 依赖文件执行顺序，改为按本任务 `task_id` 过滤。

### 2.6 文档

本 CR；`docs/changelog/README.md` 索引、`STATE.md`、`docs/下一步清单.md` 与三处版本号（0.126.0）同步。

## 3. 影响范围

| 维度 | 影响 |
| --- | --- |
| 数据库 | 无迁移；复用 `alert_deliveries`（新事件值 `remediation_task_transferred`） |
| 接口 | `PATCH /api/v1/remediation/tasks/{id}` 行为扩展（转派成功后发送通知）；请求/响应契约不变 |
| 配置 | 复用 `IDCA_REMEDIATION_ALERT_WEBHOOK_URL`、`IDCA_SMTP_HOST` 等既有项，无新增配置 |
| 测试 | 新增 `tests/test_remediation_transfer_notify.py` 6 用例；修 1 个既有用例的断言 |
| 文档 | 本 CR、索引、STATE、下一步清单、版本号三处 |

## 4. 兼容性与迁移

- 无迁移、无接口契约变化；未配置任何通知通道时行为与旧版完全一致（静默）。
- 审计复用既有事件名 `remediation_task_notified` / `remediation_task_notify_failed`，消费方按 `detail.notify_event` 区分转派事件；按事件筛选的既有页面无需改动。
- Webhook 接收方会看到新的 `event` 值 `remediation_task_transferred` 与两个新载荷键（`previous_owner` / `actor_email`），旧事件载荷保持不变。
- 主观行为变化：配置了通知通道时，转派会实际发出通知；若接收方暂不希望收到，清空 `IDCA_REMEDIATION_ALERT_WEBHOOK_URL` 与 `IDCA_SMTP_HOST` 即可回到静默。

## 5. 验证方式与结果

**5.1 聚焦用例**：`pytest tests/test_remediation_transfer_notify.py tests/test_remediation_alerts.py -q` → **29 passed**（16.17s）。

**5.2 静态检查**：`ruff check src tests` → 「All checks passed!」。

**5.3 迁移**：无迁移；`alembic check` → 「No new upgrade operations detected.」。

**5.4 全量回归**：`pytest -q` → **517 passed + 6 skipped**（SQLite 基线；新增 6 个用例）。

## 6. 回滚方案

1. 回退 `api/routers/remediation.py` 的通知块与 `previous_owner` 记录；删除 `domains/compliance/remediation_notify.py`。
2. 回退 `remediation_alerts.build_payload` 的两个可选参数；`remediation_watch` 恢复本地 `_record_delivery`（或保留共享函数，二者等价）。
3. 删除 `tests/test_remediation_transfer_notify.py`，恢复 `test_remediation_alerts.py` 的全局计数断言。
4. 版本号回退 0.125.0，STATE / 索引 / 下一步清单回退对应行；已写入的 `alert_deliveries` 转派记录可直接保留（不影响运行）或按需清理。

## 7. 遗留与下一步

- 仍无批量转派、按组织架构选人与转派审批；不校验新责任人是否为本租户成员。
- 重开、驳回、会签通过等其它状态变化不通知；自动带出的会签人同样不发通知。
- 通知在 PATCH 请求内同步 await（Webhook 有超时配置、SMTP 有连接超时），通道慢时会拉长转派响应；未做队列化或异步化。
- 邮件仅发给新责任人，无抄送/退订；Webhook 接收方路由仍依赖全局 `recipients` 字段。
- 通知失败只进投递记录重试，不告警；重试耗尽后仅留失败记录。

## 8. 决策记录

- **通知钩子放 router 而非 service**：转派判定需要「请求前责任人 vs 请求后责任人」的比较与请求 trace_id，且通知不是任务状态机的组成部分；放 router 让 `remediation` 服务保持纯业务，未来其它调用方（脚本、批量操作）可自行决定是否通知。通知失败用 try/except 包裹，不回滚转派。
- **邮件收件人固定为新责任人，不受全局接收人配置影响**：转派通知的语义是「告知接手人」，与提醒/升级的「按配置分流给负责人/主管」不同。若沿用 `email_recipients` 回落链，试点租户一配全局接收人，真正的接手人反而收不到自己的转派邮件（已有测试锁死该行为）。Webhook 载荷仍带全局 `recipients`，因为 Webhook 端点通常需要路由键，怎么路由由接收方决定。
- **仅责任人实际变化才通知**：期限调整不是转派；显式传回原责任人是 no-op 变更，不应打扰任何人。
- **复用 `alert_deliveries` 与既有审计事件名**：投递记录、退避重试、`/deliveries` 页面与审计筛选全部现成，用 `event` / `notify_event` 新取值区分来源，避免新增表、接口与页面成本。
- **双通道均未配置时静默而非写审计**：与提醒链路口径一致；没有通道的通知「尝试」没有信息量，写审计只会制造噪音。
- **`record_delivery_safely` 提取为共享函数**：watch 与新模块需要同一段「投递记录 best-effort、失败不影响主流程」逻辑，复制两份必然漂移；watch 行为不变，由既有 `test_remediation_alerts.py` 用例回归兜底。