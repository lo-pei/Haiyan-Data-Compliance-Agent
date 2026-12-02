# CR-20261202-074 · 告警 Webhook 通知与静默确认

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-074 |
| 项目版本 | v0.47.0 → v0.48.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M2 试点（C3） |
| 关联 CR | CR-20261202-071（同步历史与告警）、CR-20261202-072（历史留存）、CR-20261202-073（退避与告警阈值） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-20261202-071/073 让失败可见、可退避、可按阈值过滤，但告警只停留在页面：运维必须主动打开资产页才能发现，夜间或长周期故障会延迟响应；同一条持续故障也无法确认或临时静默，告警条会一直占据视线。本 CR 补三件事：跨阈值时主动推送 Webhook、页面可确认、可按小时静默。

## 2. 变更内容

**2.1 数据模型与迁移**

迁移 [0022_source_alert_ack.py](../../../alembic/versions/0022_source_alert_ack.py) 给 `datasources` 新增三列：

- `alert_acknowledged_at`（DateTime，可空）：确认时刻；
- `alert_acknowledged_by`（String(255)，默认 `""`）：确认人邮箱；
- `alert_silenced_until`（DateTime，可空）：静默截止时间。

[models.py](../../../src/idca/platform/models.py) 的 `DataSource` 同步新增；成功同步时三列一并清空（告警期结束，下一轮故障重新开始）。

**2.2 配置**

[config.py](../../../src/idca/platform/config.py) 新增：

- `asset_alert_webhook_url`（`IDCA_ASSET_ALERT_WEBHOOK_URL`，默认空 = 关闭）；
- `asset_alert_webhook_timeout_seconds`（`IDCA_ASSET_ALERT_WEBHOOK_TIMEOUT_SECONDS`，默认 `5.0`）。

**2.3 通知模块**

新增 [src/idca/domains/assets/alerts.py](../../../src/idca/domains/assets/alerts.py)：

- `should_notify(previous, current, threshold)`：只在跨阈值时返回 `sync_failed` / `sync_recovered`，阈值以上继续失败不重复推送；
- `build_payload(...)`：事件、租户、数据源、连续失败数、上次失败数、阈值、最近错误、尝试时间与发生时间；
- `send_alert(payload)`：URL 为空直接跳过；httpx POST，网络或远端异常只记 `warning` 并返回 `False`。

**2.4 服务与接口**

- `_record_sync`：提交前按「上次失败数 → 新失败数」判定事件并构造 payload，提交后 best-effort 推送；通知失败不影响同步结果与历史写入；
- `sync_alerts(..., include_silenced=False)`：默认排除静默期内的源，返回 `acknowledged_at/by`、`silenced_until` 与读时计算的 `silenced`；
- 新增 `acknowledge_alert(actor)` 与 `silence_alert(hours)`：无失败告警时拒绝；`hours=0` 解除静默，1–720 小时；跨租户按「不存在」处理；
- 新增两个接口（均 `asset:write`）：
  - `POST /api/v1/assets/sources/{id}/alert/ack`；
  - `POST /api/v1/assets/sources/{id}/alert/silence`，body `{hours: 0..720}`；
- `GET /api/v1/assets/sync-alerts` 新增 `include_silenced`；
- 审计新增 `data_source_alert_acked` / `data_source_alert_silenced`（含源、名称、失败次数或静默小时数）。

**2.5 前端**

- [assets/page.tsx](../../../apps/web/src/app/assets/page.tsx)：告警条逐条展示「已确认 · 操作者」「静默至 MM/DD HH:mm」，并提供「确认 / 静默 24 小时 / 取消静默」按钮；标题只统计未静默条数，静默条目弱化展示；操作后刷新总览；
- [types.ts](../../../apps/web/src/lib/types.ts) / [api.ts](../../../apps/web/src/lib/api.ts) 同步字段与三个方法；
- [audit/page.tsx](../../../apps/web/src/app/audit/page.tsx) 补「告警确认」「告警静默」筛选项与配色。

**2.6 测试**

新增 [tests/test_sync_alerts_notify.py](../../../tests/test_sync_alerts_notify.py) 6 项：阈值跨越判定、payload 构造、无 Webhook 时跳过、两次失败只发一条失败通知且恢复再发一条、确认/静默/解除/审计/恢复清空、跨租户拒绝。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | assets 通知模块、服务层、路由、前端资产页与审计页 |
| 接口 API | 是（兼容扩展） | 新增两个处理接口与 `include_silenced`；告警响应新增四个字段 |
| 数据模型/迁移 | 是 | 迁移 0022 新增三列 |
| 配置/环境变量 | 是（新增） | `IDCA_ASSET_ALERT_WEBHOOK_URL`、`IDCA_ASSET_ALERT_WEBHOOK_TIMEOUT_SECONDS` |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | 环境变量按需注入，compose 未内置 |
| 权限/安全 | 是（复用） | 处理接口需 `asset:write`；Webhook 只发源名称与错误摘要，不含业务数据 |

## 4. 兼容性与迁移

- 新增列均可空或带默认值，`alembic upgrade head` 即可；不改变既有同步行为。
- 告警接口默认行为不变（仍按阈值过滤）；新增的静默过滤只影响显式静默过的源。
- `sync_alerts` 响应新增字段为向后兼容扩展，旧前端忽略即可。
- Webhook 默认关闭；启用需部署侧配置 URL，接收方需能处理 `sync_failed` / `sync_recovered` 两类 JSON。
- 回滚：回滚代码后 `alembic downgrade 0021_sync_history` 删除三列；已发出的 Webhook 不可撤回。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic scripts` 通过；`npx tsc --noEmit` 通过 |
| 单元测试 | **217 passed, 6 skipped**（新增 6 项：阈值判定、payload、无 Webhook、失败/恢复通知、确认与静默、跨租户） |
| 迁移 | 0022 应用到 `var/demo.db` 与 `var/idca.db`，`alembic check` 无漂移 |
| 接口实测 | 两次失败（阈值 2）进入告警；确认后返回操作者；静默 24 小时后默认清单隐藏、`include_silenced=true` 可见；解除后恢复；恢复同步清空确认与静默 |
| 浏览器（1440 / 390） | 「确认」「静默 24 小时」「取消静默」全链路可用；确认与静默状态文案正确；两档横向溢出 0；仅登录页既有 `/auth/me`、`/auth/refresh` 401 |
| 清理 | 演示源与两条失败历史已删除，`sources=0 / syncs=0`；临时脚本删除，截图留在 `var/_shots` |

## 6. 回滚方案

1. 回滚代码提交；
2. `alembic downgrade 0021_sync_history` 删除三列（会丢失确认与静默状态）；
3. 移除 `IDCA_ASSET_ALERT_WEBHOOK_URL` 即停止推送，无需改库。

## 7. 关键决策

**D-1 只在跨阈值时通知**

每次失败都推送会在持续故障期间刷屏，且与「告警阈值」语义重复。以 `previous < threshold <= current` 与反向条件判定，保证一次故障期只推送进入与恢复各一条。

**D-2 提交后 best-effort 发送**

Webhook 属于旁路能力，不能在事务内等待外部服务。payload 在提交前用 ORM 值构造，提交后发送；异常在模块内吞掉并记日志，同步结果仍以数据库为准。

**D-3 成功同步清空确认与静默**

确认与静默是「针对当前这轮故障」的处理状态。恢复后保留会让下一轮故障显示过期的「已确认」，因此成功同步时一并清空，语义最简单。

**D-4 静默只影响默认清单**

静默不是关闭监控：数据源卡片仍显示连续失败与下次重试，`include_silenced=true` 仍可查询；页面用弱化样式展示静默条目并提供「取消静默」，避免静默后无法找回。

**D-5 `silenced` 由后端读时计算**

前端本地时区解析裸时间字符串容易偏差，静默是否生效统一由服务端按 UTC 计算后返回布尔值，前端只负责展示。

## 8. 已知限制

- Webhook 为单 URL、全局配置，不按租户或数据源分流；无签名、重试、去重与投递记录，接收方不可用时该次通知直接丢失。
- 通知只覆盖数据库源同步失败与恢复，不含 CSV 导入失败、审查失败等其它告警域。
- 确认只记录最后一次操作者，无处理备注与流转历史；静默最长 720 小时，到期后不会主动提醒，只能等页面重新出现。
- 确认与静默不改变退避与定时同步，静默期内仍会按退避继续尝试并在继续失败时累计次数。
- 页面操作后整页刷新总览，多标签页不同步；静默条目只按后端返回的 `silenced` 展示。
- `next_attempt_at` 仍为读时预测值；Webhook payload 中的时间不含时区偏移（沿用库内 UTC 裸时间）。

## 9. 下一步

1. 语义通道真实模型评测（STATE §8 第 1 项）。
2. 历史样例一次性脱敏脚本、矩阵版本化与自定义规则。
3. 导出趋势与告警、审查删除前归档。
