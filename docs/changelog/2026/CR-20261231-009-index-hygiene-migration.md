# CR-20261231-009 · 索引卫生：迁移 0100 与模型索引对齐

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-009 |
| 项目版本 | v0.407.5 → v0.407.6 |
| 变更类型 | perf / fix（审核报告 low 4 条：#82 角色级联缺索引、#84 吊销令牌过期清理缺索引、#85 低区分度单列索引、#86 冗余前缀索引） |
| 日期 | 2026-12-31 |
| 责任人 | A（后端与数据模型维护） |
| 关联 CR | CR-20261227-001（审核报告入库），审核报告 low #82/#84/#85/#86 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

审核报告中的 4 条 low 均属数据库索引与真实查询路径不匹配。它们共同点是不改变表结构语义，只调整索引集合，因此合并为一个迁移 `0100_index_hygiene` 处理：

| 编号 | 表 / 位置 | 原问题 | 处置 |
| --- | --- | --- | --- |
| low #84 | `revoked_tokens`（0010） | 清理路径 `DELETE FROM revoked_tokens WHERE expires_at < ...` 没有 `expires_at` 索引，表增长后全表扫描 | `RevokedToken.expires_at` 加 `index=True`；迁移新建 `ix_revoked_tokens_expires_at` |
| low #85 | `review_jobs`（0012） | `status` 只有 4 个取值，单列索引区分度太低；worker 领取条件是 `status` + `next_run_at`、排序 `enqueued_at` | 去掉 `status` 单列索引，改复合索引 `ix_review_jobs_status_next_run_enqueued(status, next_run_at, enqueued_at)` |
| low #86 | `data_assets` / `data_fields`（0017） | `source_id`、`asset_id` 单列索引是唯一约束 `(source_id, name)`、`(asset_id, name)` 的最左前缀，属冗余索引 | 删除 `ix_data_assets_source_id`、`ix_data_fields_asset_id`，模型去掉 `index=True`；唯一约束继续覆盖按 source/asset 的前缀查询 |
| low #82 | `user_roles`（0002） | 主键 `(user_id, role_id)` 只覆盖 `user_id` 前缀，删除角色时的 `ON DELETE CASCADE` 需按 `role_id` 反查 | `UserRole.role_id` 加 `index=True`；迁移新建 `ix_user_roles_role_id` |

**范围边界**：新增迁移 1 个（head `0099` → `0100_index_hygiene`），修改 `src/idca/platform/models.py` 5 处索引声明；不改表结构、字段、业务查询、接口、响应与权限；不改历史迁移文件。

## 2. 实现

- `alembic/versions/0100_index_hygiene.py`（`revision = "0100_index_hygiene"`，`down_revision = "0099_revision_finding_dispositions"`）：
  - upgrade：`create_index(ix_revoked_tokens_expires_at)` → `drop_index(ix_review_jobs_status)` + `create_index(ix_review_jobs_status_next_run_enqueued)` → `drop_index(ix_data_assets_source_id)` + `drop_index(ix_data_fields_asset_id)` → `create_index(ix_user_roles_role_id)`。
  - downgrade：严格逆序恢复（含重建 `ix_review_jobs_status`、`ix_data_assets_source_id`、`ix_data_fields_asset_id`）。
- `src/idca/platform/models.py`：
  - `RevokedToken.expires_at` 改为 `mapped_column(DateTime(timezone=True), index=True)`。
  - `UserRole.role_id` 改为 `mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True, index=True)`。
  - `ReviewJob` 新增 `__table_args__ = (Index("ix_review_jobs_status_next_run_enqueued", "status", "next_run_at", "enqueued_at"),)`，`status` 去掉 `index=True`。
  - `DataAsset.source_id`、`DataField.asset_id` 去掉 `index=True`（外键约束与唯一约束不变）。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `src/idca/platform/models.py`、`alembic/versions/0100_index_hygiene.py` |
| 接口 API | 否 | 无字段/响应变化 |
| 数据模型/迁移 | 是 | 新增迁移 0100；仅增删索引，不改表结构与数据；head `0099_revision_finding_dispositions` → `0100_index_hygiene` |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 无 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 升级为纯索引操作，SQLite 与 PostgreSQL 均直接支持；无数据回填、无锁表时间风险（大表上 `CREATE INDEX` 仍可能短暂占写锁，生产建议低峰执行或后续按需改为 `CONCURRENTLY`）。
- 删除冗余索引后，按 `source_id` / `asset_id` 的等值与前缀查询仍由对应唯一约束索引覆盖，查询计划不变。
- 回滚：`alembic downgrade 0099_revision_finding_dispositions` 恢复原有索引集合；`alembic upgrade head` 可再次前滚，已实测往返通过。
- 模型与数据库需同时更新：只回滚代码不改数据库会让 `alembic check` 报漂移。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 升级 | `.\.venv\Scripts\python.exe -m alembic upgrade head` | 成功，`alembic current` = `0100_index_hygiene (head)` |
| 模型/数据库一致 | `.\.venv\Scripts\python.exe -m alembic check` | `No new upgrade operations detected.`（无漂移） |
| 回滚往返 | `alembic downgrade -1` → `alembic upgrade head` → `alembic check` | 两步均返回 0，回滚后无漂移 |
| 后端回归 | `pytest tests/test_auth.py tests/test_auth_account_deletion.py tests/test_review_lease.py tests/test_review_backoff.py tests/test_assets.py tests/test_data_manifest.py -q` | **68 passed**（覆盖吊销/角色、任务领取与退避、资产/字段查询、数据清单口径） |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.6、head `0100_index_hygiene`） |

未覆盖：未在 PostgreSQL 上实测 `CREATE INDEX` 耗时与执行计划（本机无 PG 环境）；未压测 `revoked_tokens` 清理语句的收益。

## 6. 回滚方案

1. 数据库：`alembic downgrade 0099_revision_finding_dispositions`（恢复被删索引、删除新增索引）。
2. 代码：`git checkout -- src/idca/platform/models.py` 并删除 `alembic/versions/0100_index_hygiene.py`。
3. 版本与记录：三处版本号回退到 `0.407.5`，删除本 CR，回退索引行、`STATE.md`、审核报告进度行与计划表对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
4. 无业务数据回滚步骤（未改表结构与数据）。

## 7. 遗留与下一步

- 代码审核余量（本批后）：low 约 20（含 #81 多表复合索引、#83 RLS 策略幂等、#87 33 字符 revision id 的处理说明等）。
- 下一批建议：low #81（多表 `(tenant_id, created_at)` 复合索引）与 #83（`0003_rls.py` 升级路径策略存在性判断），或 `alembic upgrade head --sql` 在 `0060_audit_log_trace_id` 的离线脚本问题。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **四项合并为一个迁移**：都只是索引增删、互不依赖，单独拆成 4 个 revision 会让版本链变长且无收益；合并后回滚只需一次 `downgrade -1`。
2. **保留 `(source_id, name)` 唯一约束而不额外建索引**：SQL 标准的最左前缀规则让唯一约束索引天然覆盖 `WHERE source_id = ?`，审核指出的是「重复建同一前缀索引」的浪费，删除单列索引即可，不影响外键校验。
3. **`review_jobs` 复合索引列序 `(status, next_run_at, enqueued_at)`**：等值条件在最左、范围条件居中、排序列在右，匹配 worker 的 `WHERE status='queued' AND (next_run_at IS NULL OR next_run_at <= now) ORDER BY enqueued_at` 访问路径，可避免额外排序。
4. **不以新迁移改写历史迁移**：0010/0012/0017 已在多个环境应用过，直接改历史迁移会让已升级的库与代码不一致；新增迁移前滚、`downgrade` 逆向恢复是 Alembic 的常规做法。
5. **生产索引并发创建留作后续**：`CREATE INDEX CONCURRENTLY` 需在事务外执行且 Alembic 默认包裹事务，会牵连迁移框架改造；当前数据量下普通创建足够，已在兼容性一节记为部署注意事项。
