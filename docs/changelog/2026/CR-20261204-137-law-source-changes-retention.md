# CR-20261204-137 · 法规来源变化历史留存清理

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261204-137 |
| 项目版本 | v0.99.0 → v0.100.0 |
| 变更类型 | feat |
| 日期 | 2026-12-04 |
| 责任人 | A（法规来源闭环） |
| 关联里程碑 | M2 试点准备（长期巡检的运维闭环） |
| 关联 CR | CR-20261204-136（来源变化历史表与接口）；CR-20261204-109（问答记录留存清理，同形脚本）；CR-20261204-104（投递记录留存清理，只删已送达） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

来源监听每次指纹变化都追加一条 `law_source_changes`，且设计上确认只置时间不删记录（CR-136）。
长期运行下历史只增不减：每日巡检 × 多个法规来源，一年后单表可达数万行，列表分页与备份体积都被拖累。
合规追溯需要历史可查，但也需要明确的留存边界——超过保留期的已确认记录没有继续保留的理由。

本条补上「按保留期清理」，口径与既有留存脚本一致：只删过期且已人工确认的记录，未确认的一律保留。
未确认记录代表「监管条文变了、还没人看过」，属于待办证据，清理不能替人判断。

## 2. 变更内容

- `src/idca/domains/law/retention.py`（新增）：
  - `purge_source_changes(session, *, days=180, dry_run=False, now=None)`：
    按 `detected_at < cutoff` 且 `acknowledged_at IS NOT NULL` 删除，返回删除（预演命中）条数；
    `days <= 0` 抛 `ValueError`，避免误清空；`dry_run` 只 `COUNT` 不删；
    `now` 可注入，便于用例测保留期边界；全租户共享表，不按租户拆分。
- `scripts/purge_law_source_changes.py`（新增）：`--days`（缺省取配置 `IDCA_LAW_SOURCE_CHANGE_RETENTION_DAYS`）、
  `--dry-run`；保留天数为 0 直接跳过；实际删除后写审计 `law_source_changes_purged`
  （`detail={days, deleted, scope: "acknowledged"}`，不记任何正文）；缺表或非法天数退出码 2。
- `src/idca/platform/config.py`：新增 `law_source_change_retention_days: int = 180`（0 关闭）。
- `.env.example`：补 `IDCA_LAW_SOURCE_CHANGE_RETENTION_DAYS=180` 与说明。
- `tests/test_law_source_changes_purge.py`（新增 4 条用例）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | 新增 `domains/law/retention.py`、`scripts/purge_law_source_changes.py`；`platform/config.py` 增配置 |
| 前端页面 | 否 | 无页面改动；清理后历史列表自然变短 |
| 接口 API | 否 | 不新增/修改接口 |
| 数据模型/迁移 | 否 | 复用迁移 0042 的 `law_source_changes`，无新迁移 |
| 配置/环境变量 | 是 | `IDCA_LAW_SOURCE_CHANGE_RETENTION_DAYS`（默认 180，0 关闭） |
| 规则 DSL / Prompt | 否 | 不涉及 |
| 部署清单 | 是 | 需部署侧 cron 调用清理脚本（不自动调度），`.env.example` 已补 |
| 权限/安全 | 是 | 脚本为运维动作，写审计 `law_source_changes_purged`；只删条号与指纹，不涉正文；仍无租户隔离 |

## 4. 兼容性与迁移

- 无表结构变更，`alembic check` 无漂移；不升级数据库也可部署（脚本读旧表结构）；
- 不清理时行为与 v0.99.0 完全一致：默认 180 天，且必须显式执行脚本才生效；
- 未确认记录永不自动删除，不改变「确认 → 保留」的既有语义；
- 回滚：revert 提交并删除 cron 条目即可，已删历史不可恢复（与其它留存清理一致，无归档）。

## 5. 验证方式与结果

**5.1 自动化门禁**

- `.venv\Scripts\python.exe -m pytest -q`：**432 passed + 6 skipped**（新增 4 条）；
- `tests/test_law_source_changes_purge.py`：**4 passed**；
- `ruff check src tests scripts`：通过；
- `alembic check`：无漂移（无新迁移，头仍为 `0042_law_source_changes`）；
- 本 CR 无前端改动，未重跑 `npx tsc --noEmit`。

**5.2 用例覆盖**

| 用例 | 断言 |
| --- | --- |
| `test_purges_only_old_acknowledged_changes` | 过期已确认删除；过期未确认保留；近期待确认保留；不同来源（全表、无租户维度）一并清理，返回条数准确 |
| `test_dry_run_counts_without_deleting` | 预演返回命中条数且记录仍在；随后实际执行同一条数并清空 |
| `test_keeps_record_exactly_on_cutoff` | 发现时间恰好等于截止时刻按「早于」判断保留；早一天的被删除 |
| `test_rejects_non_positive_days` | `days=0` 抛 `ValueError("保留天数必须大于 0")` |

## 6. 回滚方案

1. `git revert <本 CR 提交>`，重启无需操作（脚本为独立进程）；
2. 从部署侧 cron / 计划任务中移除 `python scripts/purge_law_source_changes.py`；
3. 已删记录不可恢复；如需保留证据，先停 cron，再用 `--dry-run` 确认命中范围后人工导出。

## 7. 遗留与下一步

- 只清理已确认记录：若长期无人确认，未确认历史仍会增长——这是有意为之（待办证据不自动删除），
  后续可在 `/law` 页面加「仅未确认」筛选与批量确认，让确认动作跟得上；
- 清理是直接删除，无归档与预演报告留存；需要审计级留存时应先导出；
- 不自动调度，多副本部署需保证 cron 只在一个节点执行（脚本本身幂等，重复执行无副作用）；
- 页面仍只展示最近 5 条历史，无按时间范围筛选与逐字 diff。

## 8. 决策记录

- **只删已确认记录，而非按时间全删**：未确认历史是「监管变化未复核」的待办证据，自动删除会让风险无声消失；
  代价是无人确认时仍会增长，用「筛选 + 批量确认」的后续能力补齐，而不是在清理侧妥协；
- **保留期取配置而非写死脚本参数**：与 `IDCA_AUDIT_RETENTION_DAYS`、`IDCA_ASSET_SYNC_HISTORY_RETENTION_DAYS`
  保持一致，运维改配置即生效，`--days` 仅用于一次性覆盖；
- **复用 `detected_at` 判断而非 `acknowledged_at`**：留存期衡量的是「变化发生多久了」，确认时间只决定是否有资格被清理；
- **独立 `retention.py` 而非塞进 `watch.py`**：与 `domains/assets/retention.py` 同构，巡检逻辑与运维清理解耦，便于脚本独立引用。
