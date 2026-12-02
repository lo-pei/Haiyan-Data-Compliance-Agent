# CR-20261202-073 · 失败退避递增与告警阈值

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-073 |
| 项目版本 | v0.46.0 → v0.47.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M2 试点（C3） |
| 关联 CR | CR-20261202-067（定时同步）、CR-20261202-071（同步历史与告警）、CR-20261202-072（历史留存） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-20261202-071 让失败可见，但重试策略仍是「失败后等一个完整间隔再试」：远端宕机或 DSN 配错时，每个间隔都会重新连接一次，既没有逐次拉长等待，也没有阈值 —— 单次瞬时抖动就会顶起告警条，运维面对噪音容易忽略真正的持续故障。

本 CR 补两件事：连续失败按 2 的幂倍增等待，且封顶；告警清单按可配置阈值过滤，并透出下次重试时间。

## 2. 变更内容

**2.1 配置**

[src/idca/platform/config.py](../../../src/idca/platform/config.py) 新增：

- `asset_sync_backoff_max_minutes`（`IDCA_ASSET_SYNC_BACKOFF_MAX_MINUTES`，默认 `360`）：退避上限，且不低于源自身间隔；
- `asset_sync_alert_threshold`（`IDCA_ASSET_SYNC_ALERT_THRESHOLD`，默认 `2`）：连续失败达到该次数才进入告警清单。

**2.2 退避计算**

新增 [src/idca/domains/assets/backoff.py](../../../src/idca/domains/assets/backoff.py)：

- `sync_interval_minutes(source)`：从源配置读取间隔（0~1440，非法按 0 关闭），从 `scheduler.py` 迁入；
- `retry_delay_minutes(interval, failures, max_minutes)`：`interval * 2^(failures-1)`，不超过上限、不低于原间隔；指数最多取 10，避免溢出；
- `next_attempt_at(source)`：`last_attempt_at + 重试等待`，未配置间隔或从未尝试返回 `None`。

[scheduler.py](../../../src/idca/domains/assets/scheduler.py) 的 `is_due` 改用它判断到期：一次失败仍按原间隔重试，连续失败逐次拉长（30 分钟源：30 → 60 → 120 → 240 → 360 封顶）。

**2.3 服务与接口**

- `_source_read` 新增 `next_attempt_at`，数据源列表 / 详情 / 数据地图同步带出；
- `sync_alerts(tenant_id, min_failures=None)` 过滤条件调整为 `consecutive_failures >= 阈值`，并返回 `next_attempt_at`；
- `GET /api/v1/assets/sync-alerts` 新增 `min_failures`（1–100）覆盖配置阈值，缺省取 `IDCA_ASSET_SYNC_ALERT_THRESHOLD`。

**2.4 前端**

[apps/web/src/app/assets/page.tsx](../../../apps/web/src/app/assets/page.tsx)：

- 告警条文案补充「失败后按 2 倍间隔退避重试」，每条告警显示「下次重试 MM/DD HH:mm」；
- 数据源卡片在「连续失败 N 次」后展示下次重试时间。

**2.5 测试**

- 新增 [tests/test_sync_backoff.py](../../../tests/test_sync_backoff.py) 3 项：退避倍增与封顶、`is_due` 按失败次数等待、告警阈值默认 2 与 `min_failures` 覆盖；
- [tests/test_sync_history.py](../../../tests/test_sync_history.py) 的告警断言改用 `min_failures=1`，匹配新的默认阈值。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | assets 退避模块、调度器、服务层、路由、前端资产页 |
| 接口 API | 是（兼容扩展） | `/assets/sync-alerts` 新增可选 `min_failures`；数据源响应新增 `next_attempt_at` |
| 数据模型/迁移 | 否 | 不新增列，退避按 `last_attempt_at + consecutive_failures` 实时计算 |
| 配置/环境变量 | 是（新增） | `IDCA_ASSET_SYNC_BACKOFF_MAX_MINUTES`、`IDCA_ASSET_SYNC_ALERT_THRESHOLD` |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | — |
| 权限/安全 | 否 | 沿用 `asset:read` 与租户过滤 |

## 4. 兼容性与迁移

- 无迁移；`next_attempt_at` 为响应新增字段，旧前端忽略即可。
- **行为变化**：告警清单默认只展示连续失败 ≥2 次的数据源。依赖「一次失败即告警」的调用方需显式传 `min_failures=1`。
- 退避只影响自动同步（`run_due_sources`）；手动同步与脚本不受限制，仍可立即重试。
- 回滚：回滚代码即可，无库结构变化；已产生的连续失败计数继续保留。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic scripts` 通过；`npx tsc --noEmit` 通过 |
| 单元测试 | **211 passed, 6 skipped**（新增 3 项：退避倍增/封顶、到期判断、阈值覆盖） |
| 迁移 | 无新迁移，`alembic check` 无漂移 |
| 接口实测 | 连续失败 2 次后默认告警返回该源（`consecutive_failures=2`、`next_attempt_at=+60 分钟`），`min_failures=1` 同样命中；详情页带出下次重试 |
| 浏览器（1440 / 390） | 告警条文案、「下次重试 12/02 22:02」与卡片徽标正确渲染；两档横向溢出 0；控制台无错误 |
| 清理 | 演示源与两条失败历史已删除，`sources=0 / syncs=0`；临时脚本删除，截图留在 `var/_shots` |

## 6. 回滚方案

1. 回滚代码提交；2. 无数据库变更，无需 `alembic downgrade`；3. 告警阈值恢复为 `>0` 即全量展示，退避恢复为固定间隔重试。

## 7. 关键决策

**D-1 用实时计算代替新增 `next_attempt_at` 列**

退避只依赖 `last_attempt_at` 与 `consecutive_failures`，两者已在主表；新增列需要迁移与每次同步回写，且多副本或手动改库时容易不一致。实时计算让「展示的下次时间」与调度器判断天然同源。

**D-2 首次失败仍按原间隔，第二次起倍增**

源间隔本身就是业务期望的同步节奏，首败即拉长会让正常抖动后的数据延迟翻倍；参考审查任务的退避语义（首次 30 秒、之后翻倍），这里把「原间隔」当作基值。

**D-3 上限不低于源间隔**

若源配置 1440 分钟而退避上限 360 分钟，直接取上限会让失败后的重试比正常节奏更频繁，与「退避」语义相反，因此取 `max(interval, cap)`。

**D-4 告警阈值默认 2 次**

单次失败多为网络抖动；连续两次才提示运维介入，能显著降低噪音。卡片徽标仍显示真实失败次数，信息不丢失。

## 8. 已知限制

- 只拉长等待，无随机抖动（jitter），多源同时恢复时仍可能同刻集中重试；也无告警通知渠道（邮件/Webhook）与确认/静默。
- 阈值与退避上限为全局配置，不按租户或数据源区分；`min_failures` 只影响查询，不改变调度。
- 退避只作用于自动同步；手动同步、脚本全量同步可随时重试，可能打断退避节奏。
- `next_attempt_at` 是读时计算的预测值，源被手动同步后立即变化，不保证与实际执行时刻完全一致。
- 多副本部署下各副本用同一公式判断，仍无源级锁与选举，可能重复触发同一源的同步。

## 9. 下一步

1. 语义通道真实模型评测（STATE §8 第 1 项）。
2. 告警通知渠道（邮件/Webhook）与静默/确认。
3. 历史样例一次性脱敏脚本、矩阵版本化与自定义规则。
