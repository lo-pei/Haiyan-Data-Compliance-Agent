# CR-20261202-072 · 同步历史保留期与清理脚本

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-072 |
| 项目版本 | v0.45.0 → v0.46.0 |
| 变更类型 | feat |
| 日期 | 2026-12-02 |
| 责任人 | A（后端 / 运维） |
| 关联里程碑 | M2 试点（C3） |
| 关联 CR | CR-20261202-071（同步历史与失败告警）、CR-20261202-050（审计留存）、CR-20261202-060（审查留存） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

CR-20261202-071 新增 `data_source_syncs` 后，每次手动 / 定时 / 脚本同步都会落一行，且没有任何保留期或清理手段。按 30 秒巡检、多源、长期运行的部署估算，这张表会无限增长，最终拖慢「按源分页查询」与备份恢复。

本 CR 按审计、审查留存的既有做法，为同步历史补上「配置保留期 + 运维清理脚本」，默认保留 90 天，0 表示长期保留。

## 2. 变更内容

**2.1 配置**

[src/idca/platform/config.py](../../../src/idca/platform/config.py) 新增 `asset_sync_history_retention_days`（环境变量 `IDCA_ASSET_SYNC_HISTORY_RETENTION_DAYS`，默认 `90`，`0` 关闭清理）。

**2.2 清理服务**

新增 [src/idca/domains/assets/retention.py](../../../src/idca/domains/assets/retention.py)：

- `purge_sync_history(session, retention_days, dry_run)`：按 `started_at < now - retention_days` 删除 `data_source_syncs`；
- `retention_days <= 0` 直接返回 0；`dry_run=True` 只统计命中条数，不提交；
- 只回收历史明细，不改 `datasources` 的 `status` / `last_error` / `last_attempt_at` / `consecutive_failures`，避免清理后告警口径与页面展示矛盾。

**2.3 运维脚本**

新增 [scripts/purge_sync_history.py](../../../scripts/purge_sync_history.py)：

- `--days` 覆盖配置值、`--dry-run` 只统计；保留天数为 0 时直接提示跳过；
- 复用 `require_schema()` 前置校验，缺表时输出中文修复指引并以退出码 2 结束。

**2.4 测试**

新增 [tests/test_sync_history_retention.py](../../../tests/test_sync_history_retention.py) 4 项：

- 过期记录删除、未过期保留（含失败记录）；
- dry-run 命中但不改库；
- 保留期 0 关闭清理；
- 未迁移库运行脚本退出码 2 且提示 `alembic upgrade head`。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | assets 留存模块、运维脚本、配置 |
| 接口 API | 否 | 无新增或变更接口 |
| 数据模型/迁移 | 否 | 复用迁移 0021 的 `data_source_syncs` |
| 配置/环境变量 | 是（新增） | `IDCA_ASSET_SYNC_HISTORY_RETENTION_DAYS`，默认 90，0 关闭 |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 是（新增运维动作） | 需由部署侧 cron 定时调用清理脚本 |
| 权限/安全 | 否 | 脚本为平台级运维工具，不经 API，不涉及租户权限 |

## 4. 兼容性与迁移

- 不涉及迁移；旧库升级无需额外步骤。
- 清理会真实删除历史行，不可恢复；先 `--dry-run` 预演，或调大 `--days`。
- 既有 `GET /assets/sources/{id}/syncs` 在清理后会少返回历史，但 `total` 与分页保持一致。
- 回滚：移除脚本与配置并回滚代码即可，已删除的历史无法恢复。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic scripts` 通过 |
| 单元测试 | **208 passed, 6 skipped**（新增 4 项：过期删除、dry-run、保留期 0、缺表退出码 2） |
| 脚本实测 | `python scripts/purge_sync_history.py --days 30 --dry-run` 输出命中条数且不删库 |
| 迁移 | 无新迁移，`alembic check` 无漂移 |

## 6. 回滚方案

1. 回滚代码提交（脚本、留存模块、配置、测试）；
2. 不影响数据库结构，无需 `alembic downgrade`；
3. 若已执行过清理，删除的历史行不可恢复，需按备份回补。

## 7. 关键决策

**D-1 默认 90 天，而不是像审查留存那样默认关闭**

同步历史是排障素材，价值随时间快速衰减；90 天足够覆盖「月度巡检发现问题」的周期，也能约束表体量。需要更久留证的部署可直接调大或设为 0。

**D-2 只清历史，不动源状态与连续失败计数**

告警口径依赖 `consecutive_failures`，如果清理同时重置状态，运维会误以为故障已恢复。历史是证据，状态是现状，两者分开。

**D-3 按 `started_at` 而不是 `id` / 写入顺序判断**

`started_at` 在服务层显式写入，与列表排序、页面展示口径一致；不依赖自增主键或提交时间。

## 8. 已知限制

- 脚本不自动调度，部署侧需自行接 cron / 计划任务；直接删除，无归档与回收站。
- 保留期为全局配置，不按租户或数据源区分；无法「只保留失败记录」。
- 清理与同步可能并发：删除的是历史行，不影响正在执行的同步；但同一时刻的分页查询可能看到总数变化。
- 只清理同步历史，`audit_logs` 中的 `data_source_synced` / `data_source_sync_failed` 仍按审计留存期单独处理。

## 9. 下一步

1. 失败退避递增与告警阈值/通知渠道（CR-073）。
2. 语义通道真实模型评测（STATE §8 第 1 项）。
3. 历史样例一次性脱敏脚本、矩阵版本化与自定义规则。
