# CR-20261202-071 · 数据源同步历史与失败告警

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-071 |
| 项目版本 | v0.44.1 → v0.45.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M2 试点（C3） |
| 关联 CR | CR-20261202-067（定时/增量同步）、CR-20261202-069（全量同步脚本）、CR-20261202-070（库结构前置校验） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

同步此前只有「当前状态」：`datasources.status/last_error/last_synced_at` 会被下一次尝试覆盖，运维无法回答「昨天那次同步为什么失败」「这个源连续失败了几次」，也没有可展示的告警面。STATE §7 已记录该限制（「无退避递增、告警与同步历史」）。

本 CR 补齐最小闭环：每次同步（手动 / 定时 / 脚本）都留一条历史，失败累计连续次数并提供告警清单与页面提示。

## 2. 变更内容

**2.1 数据模型与迁移**

- 迁移 0021 新建 `data_source_syncs`（`tenant_id` / `source_id` / `trigger` / `full` / `ok` / `started_at` / `duration_ms` / `error` / `counts`），`tenant_id`、`source_id` 建索引；
- `datasources` 新增 `consecutive_failures`（默认 0），成功清零、失败自增。

**2.2 服务层**

[src/idca/domains/assets/service.py](../../../src/idca/domains/assets/service.py)：

- `sync_source` 拆为「执行」与「收尾」：`_run_sync` 只做内省与 upsert；`_record_sync` 统一写状态、`last_attempt_at`、连续失败计数与历史行并提交；
- 成功与失败都写历史，失败记录错误摘要（截断 500 字符），成功记录计数快照（新增资产/字段、更新字段、跳过表、清理数、敏感字段）；
- 新增 `list_syncs(tenant_id, source_id, limit, offset)`（按开始时间倒序、租户内校验）与 `sync_alerts(tenant_id)`（连续失败源，按失败次数倒序）；
- `_source_read` 输出 `consecutive_failures`，数据地图同步带出。

**2.3 接口**

| 方法 | 路径 | 权限 | 说明 |
| --- | --- | --- | --- |
| GET | `/api/v1/assets/sources/{id}/syncs` | `asset:read` | 同步历史分页（`limit` 1–100 默认 20、`offset`），返回 `{items,total,limit,offset}` |
| GET | `/api/v1/assets/sync-alerts` | `asset:read` | 连续失败的数据源清单（名称、类型、次数、最近错误与时间） |

手动同步失败时新写审计 `data_source_sync_failed`（`trigger=manual`）；定时巡检与全量同步脚本的失败路径同样补写该事件（`trigger=auto` / `script`）。成功仍写 `data_source_synced`。

**2.4 前端**

[apps/web/src/app/assets/page.tsx](../../../apps/web/src/app/assets/page.tsx)：

- 顶部「同步失败告警」条：展示连续失败源数量、名称、次数与最近错误；
- 数据源卡片补「连续失败 N 次」徽标（与「同步失败」并列）；
- 数据库源工具栏新增「同步记录」开关，展开最近 5 次同步（成功/失败、时间、触发方式、全量标记、耗时、计数或错误）；
- 同步完成或失败后自动刷新告警与历史。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | assets 服务与路由、scheduler、前端数据资产页 |
| 接口 API | 是（新增） | 两个新 GET 接口；既有响应新增字段（向后兼容） |
| 数据模型/迁移 | 是 | 迁移 0021：新表 + `datasources.consecutive_failures` |
| 配置/环境变量 | 否 | — |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | 启动自动迁移即可 |
| 权限/安全 | 是（收窄可见性） | 新接口按 `asset:read` 与租户过滤；错误摘要截断，响应不含凭据（DSN 只报环境变量名） |

## 4. 兼容性与迁移

- 迁移只新增表与带默认值的列，历史数据无需回填；`consecutive_failures` 从 0 起算，旧失败状态不追溯计数。
- 既有 `POST /assets/sources/{id}/sync` 响应结构不变；`DataSourceRead` / `DataMapSource` 新增 `consecutive_failures`（前端可选读）。
- 回滚需先降级 0021（删表与列），历史记录随之丢失；业务功能不受影响。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic scripts` 通过；`npx tsc --noEmit` 通过 |
| 单元测试 | **204 passed, 6 skipped**（新增 3 项：失败留历史+告警+审计、成功后清零并追加历史、跨租户不可见） |
| 迁移 | `alembic upgrade head` 在 `var/demo.db` 与默认 `var/idca.db` 均到 `0021_sync_history (head)` |
| 接口实测 | 失败源 `POST .../sync` 返回 400，`GET /assets/sync-alerts` 返回该源 `consecutive_failures=1`，`GET .../syncs` 返回 `ok=false`、`trigger=manual`、`duration_ms=6` |
| 浏览器（1440 / 390） | 告警条、卡片徽标、「同步记录」列表（失败 · 手动 · 6 ms · 错误原文）均正确渲染；两档横向溢出 0；控制台仅登录页探测会话的 401 |
| 清理 | 演示源与历史已删除，`sources=0 / syncs=0`；临时校验脚本删除，截图留在 `var/_shots` |

## 6. 回滚方案

1. 回滚代码提交；2. `alembic downgrade 0020_classification_matrix` 删除新表与列；3. 前端告警条与历史列表依赖新接口，回滚后自动消失，不影响既有同步。

## 7. 关键决策

**D-1 历史放独立表而不是复用审计流水**

审计是合规证据，写入量大、字段固定；同步历史需要计数快照与耗时，且要按源分页查询。独立表可按源索引与保留策略单独清理，也不污染审计语义。

**D-2 连续失败计数落在 `datasources`**

告警列表要按次数排序、列表页要一次性展示，放主表避免对历史表做聚合；计数规则简单（成功清零、失败自增），无需窗口函数。

**D-3 失败也写审计**

此前失败只有应用日志与 `last_error`，事后无痕迹。补 `data_source_sync_failed` 后，告警可直接关联审计时间线。

**D-4 前端只展示最近 5 次，全量分页交给接口**

页面定位是「看出问题」，历史检索由接口承担，避免数据源页一次拉取过多。

## 8. 已知限制

- 历史表不自动清理：没有保留期与清理脚本，长期运行会持续增长。
- 只记录同步批次的汇总计数，无逐表明细与耗时分解；耗时含内省与写库，未区分阶段。
- 告警只看连续失败次数，无阈值配置、无通知渠道（邮件/Webhook）、无告警静默与确认；严重度仅靠前端红色文字。
- 定时同步失败仍等一个完整间隔再重试，无退避递增；`run_due_sources` 失败后不写 `data_source_synced`，只写失败审计与历史。
- 无源级并发锁：手动、定时、脚本可能同时写同一源，历史会出现交叉记录，`consecutive_failures` 以最后一次提交为准。
- 历史查询只按源，没有跨源「最近失败」列表与时间范围筛选；页面不展示分页，仅最近 5 条。
- `consecutive_failures` 从本 CR 上线开始累计，历史失败不追溯。

## 9. 下一步

1. 同步历史保留期与清理脚本（对齐审计/审查留存做法）。
2. 失败退避递增与告警阈值/通知渠道。
3. 语义通道真实模型评测（STATE §8 第 1 项）。
