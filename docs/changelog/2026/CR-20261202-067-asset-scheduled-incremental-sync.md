# CR-20261202-067 · 数据源定时与增量同步

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-067 |
| 项目版本 | v0.41.0 → v0.42.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（后端 / 前端） |
| 关联里程碑 | M2 试点（C3） |
| 关联 CR | CR-20261202-062（数据地图）、CR-20261202-063（MySQL 连接器）、CR-20261202-065（采样脱敏）、CR-20261202-066（台账分页） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

连接器此前只能手动点「同步元数据」：每次都会重新内省所有表并逐表采样，大库重复开销高；数据源一旦建好，远端新增表/字段不会自动反映；远端删表后平台仍保留旧资产。本次补三件事：

1. **增量同步**：为每张表计算结构指纹，指纹一致的表跳过采样与字段写入，只处理变化/新增表。
2. **远端删除清理**：表清单完整读取时，删除远端已不存在的资产与字段（含其分级记录），结果返回清理条数。
3. **定时同步**：数据源配置 `sync_interval_minutes`，进程内 worker 巡检到期源并自动同步，写审计 `trigger=auto`。

## 2. 变更内容

**2.1 数据模型与迁移**

- 迁移 `0019_asset_sync`：
  - `data_assets.meta_hash`（varchar(64)，默认空）：上次内省的表结构指纹；
  - `datasources.last_attempt_at`（timestamptz，可空）：上次同步尝试时刻，成功/失败都更新。
- [src/idca/platform/models.py](../../../src/idca/platform/models.py)：`DataAsset.meta_hash`、`DataSource.last_attempt_at`。

**2.2 连接器**

- [src/idca/domains/assets/connectors.py](../../../src/idca/domains/assets/connectors.py)：
  - `SourceField` 增加 `table_hash`；新增 `Introspection`（字段行 + 表指纹 + 是否截断）；
  - 表指纹 = 表名 + 表注释 + 列名/类型/注释的 SHA-256 前 32 位，数据行变化不影响；
  - `introspect(..., known_hashes=)`：指纹一致的表跳过采样；
  - `normalize_config` 校验并保存 `sync_interval_minutes`（0~1440，0 关闭）。

**2.3 服务层**

- [src/idca/domains/assets/service.py](../../../src/idca/domains/assets/service.py)：
  - `sync_source(..., trigger=)` 按表分组做增量：只 upsert 变化表，返回 `tables_skipped`；
  - 变化表删除远端已不存在的字段；表清单未被 `max_tables` 截断时删除远端已不存在的资产；
  - 删除字段时连带删除其分级记录；`_upsert_rows` 支持 `commit=False` 与写回 `meta_hash`；
  - 失败也更新 `last_attempt_at`，避免按巡检频率反复打远端。

**2.4 定时 worker**

- 新增 [src/idca/domains/assets/scheduler.py](../../../src/idca/domains/assets/scheduler.py)：
  - `is_due`：按 `last_attempt_at + sync_interval_minutes` 判断到期，从未尝试的源立即到期；
  - `run_due_sources`：跨租户批量执行到期源，单源失败只记日志，成功写审计 `data_source_synced`（`trigger=auto`、`actor_email=asset-sync`）；
  - `AssetSyncWorker`：进程内单循环，按 `IDCA_ASSET_SYNC_POLL_SECONDS`（默认 30 秒）巡检。
- [src/idca/api/main.py](../../../src/idca/api/main.py)：lifespan 启动/停止 `AssetSyncWorker`。

**2.5 接口与前端**

- [src/idca/api/schemas.py](../../../src/idca/api/schemas.py)：`DataSourceConfig.sync_interval_minutes`；`DataSourceRead.last_attempt_at`；同步结果增加 `tables_skipped` / `assets_removed` / `fields_removed` / `trigger`。
- [src/idca/api/routers/assets.py](../../../src/idca/api/routers/assets.py)：手动同步审计补充 `trigger=manual` 与增量计数。
- [apps/web/src/app/assets/page.tsx](../../../apps/web/src/app/assets/page.tsx)：数据库源创建表单新增「自动同步（分钟）」；同步提示展示跳过表数与清理条数；源状态显示「自动同步每 N 分钟 / 关闭」。
- [apps/web/src/lib/types.ts](../../../apps/web/src/lib/types.ts)、[apps/web/src/lib/api.ts](../../../apps/web/src/lib/api.ts)：同步结果与数据源类型补字段。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | assets connectors/service/scheduler、api main/schemas/router、数据资产页、前端 types/api |
| 接口 API | 是（向后兼容） | 同步结果新增计数字段；数据源响应新增 `last_attempt_at`；创建配置新增可选 `sync_interval_minutes` |
| 数据模型/迁移 | 是 | 迁移 `0019_asset_sync` 加两列，均有默认值/可空 |
| 配置/环境变量 | 是 | 新增 `IDCA_ASSET_SYNC_POLL_SECONDS`（默认 30）；源级间隔存在 `datasources.config` |
| 规则 DSL | 否 | 分级矩阵不变 |
| Prompt | 否 | — |
| 部署清单 | 否 | 多副本会各自巡检，需按部署规模评估重复同步 |
| 权限/安全 | 否 | 沿用 `asset:write`；自动同步无用户操作，审计记 `asset-sync` |

## 4. 兼容性与迁移

- 旧数据源没有 `sync_interval_minutes`，按 0 处理即关闭自动同步；手动同步行为不变，首次同步因 `meta_hash` 为空会全量处理。
- 同步结果只增字段，旧客户端可忽略；`DataSourceRead` 新增字段不影响既有调用。
- 升级执行 `alembic upgrade head`；回滚 `alembic downgrade 0018_datasource_connector` 会删除两列（结构指纹与尝试时刻丢失，下次同步回到全量）。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic scripts` 通过 |
| 单元测试 | **193 passed, 6 skipped**（新增 2 项：增量跳过/变化/删列/删表；定时到期、回拨重跑与 `trigger=auto` 审计） |
| 前端类型 | `npx tsc --noEmit` 通过 |
| 迁移 | `alembic upgrade head` 成功，`alembic check` 无漂移 |
| 浏览器验收 | SQLite 演示源创建后显示「自动同步每 1 分钟」；首次同步「新增资产 2 个、字段 8 个、跳过未变表 0 个」，再次同步「跳过未变表 2 个」；1440/390 无横向溢出、无控制台错误 |
| 定时端到端 | 间隔 1 分钟的演示源在下一巡检周期被 worker 自动同步，审计出现 `actor_email=asset-sync`、`detail.trigger=auto` 的记录 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`：移除 worker、增量逻辑与前端字段；
2. 执行 `alembic downgrade 0018_datasource_connector` 删除 `meta_hash` / `last_attempt_at`；
3. 手动同步恢复全量行为，无数据依赖。

## 7. 关键决策

**D-1 用表结构指纹而不是更新时间**

许多数据库不维护可靠的表更新时间；指纹只覆盖表名/注释/列名/类型/注释，数据行变化不影响，能稳定判定「是否需要重新采样与识别」。

**D-2 失败也记录尝试时刻**

只按 `last_synced_at` 排期时，连接异常会导致每个巡检周期反复重试；记录 `last_attempt_at` 后失败也等一个间隔，降低对远端的压力。

**D-3 截断时不清理**

`max_tables` 截断意味着表清单不完整，此时删除「未读到」的表会误删，因此只在完整读取时执行远端删除清理。

**D-4 远端删除即清理平台记录**

删表/删列后平台继续展示已不存在的字段会误导分级台账；选择跟随远端删除，人工确认记录一并删除，牺牲历史换取口径一致。

**D-5 进程内单循环而不是独立调度服务**

与审查 worker 一致，部署简单；多副本会各自巡检同一批源，当前接受重复同步，后续可加源级租约。

## 8. 已知限制

- 无源级锁：手动同步与定时同步可能并发，审计会各记一条，字段写入以最后一次为准。
- 多副本部署会重复巡检同一批源，当前未做租约或选举；单次巡检最多处理 20 个源。
- 远端删除会连带删除人工确认的分级，无归档、无软删除与变更历史。
- 指纹只看表结构，不感知样例数据变化；样例与识别结果不会因数据更新而刷新，除非表结构变化后重新同步。
- 定时同步失败后要等一个完整间隔再重试，无退避递增与告警；`last_error` 只保留最后一次。
- 自动同步间隔最小 1 分钟，实际触发时间受 `IDCA_ASSET_SYNC_POLL_SECONDS`（默认 30 秒）影响，不是精确定时。
- 采样仍会短暂读取远端原始值（识别需要），入库前才掩码；生产仍需最小权限只读账号。
- 地图与数据源列表不展示「上次尝试时刻」，只在数据源响应中返回；无同步历史记录与趋势。

## 9. 下一步

1. 分级矩阵模板切换与历史样例一次性脱敏脚本。
2. 同步历史（每次同步的计数、耗时、错误）与失败告警。
3. 语义通道真实模型评测（STATE §8 第 1 项）。
