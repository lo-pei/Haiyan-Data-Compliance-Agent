# CR-20261231-010 · 租户时间序复合索引（迁移 0101）与 RLS 策略幂等

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-010 |
| 项目版本 | v0.407.6 → v0.407.7 |
| 变更类型 | perf / fix（审核报告 low 2 条：#81 租户时间序表缺复合索引、#83 RLS 升级路径策略非幂等） |
| 日期 | 2026-12-31 |
| 责任人 | A（后端与数据模型维护） |
| 关联 CR | CR-20261227-001（审核报告入库）、CR-20261231-009（索引卫生迁移 0100），审核报告 low #81/#83 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

延续上一批的索引卫生，本批处理 001 号初始表遗留的两类问题：

| 编号 | 位置 | 原问题 | 处置 |
| --- | --- | --- | --- |
| low #81 | `documents`（0001）、`reviews`（0004） | 两表列表查询都是 `WHERE tenant_id = ? ORDER BY created_at DESC LIMIT/OFFSET`，但只建了单列 `tenant_id` 索引：过滤能走索引，排序与分页仍需额外排序 | 新增迁移 `0101_tenant_time_indexes`：建 `(tenant_id, created_at)` 复合索引，删除被其最左前缀覆盖的单列 `tenant_id` 索引；模型同步为 `__table_args__` 复合索引 |
| low #83 | `alembic/versions/0003_rls.py` | PostgreSQL 不支持 `CREATE POLICY IF NOT EXISTS`，升级路径未判存在性，而 `downgrade()` 用了 `DROP POLICY IF EXISTS`，两者不对称；策略若已存在会让整条迁移因 `DuplicateObject` 中断 | 新增 `_policy_exists()` 查询 `pg_policies`，在线模式下已存在则跳过创建；离线（`--sql`）模式无法查询系统表，按原样输出 `CREATE POLICY` |

**范围边界**：新增迁移 1 个（head `0100_index_hygiene` → `0101_tenant_time_indexes`），修改 `platform/models.py` 2 处 `tenant_id` 索引声明，修改历史迁移 `0003_rls.py` 的升级路径（不改其生成结果：全新库仍会创建同名策略）。不改表结构、字段、查询语句、接口与权限。

## 2. 实现

- `alembic/versions/0101_tenant_time_indexes.py`：
  - upgrade：按 `COMPOSITE_INDEXES` 建 `ix_documents_tenant_created`、`ix_reviews_tenant_created`，再按 `SINGLE_INDEXES` 删 `ix_documents_tenant_id`、`ix_reviews_tenant_id`（先建后删，避免中途无索引可用）。
  - downgrade：逆序恢复单列索引并删除复合索引。
- `src/idca/platform/models.py`：
  - `Document` 新增 `__table_args__ = (Index("ix_documents_tenant_created", "tenant_id", "created_at"),)`，`tenant_id` 去掉 `index=True`。
  - `Review` 同样新增 `__table_args__`（`ix_reviews_tenant_created`），`tenant_id` 去掉 `index=True`。
- `alembic/versions/0003_rls.py`：
  - 引入 `sqlalchemy as sa` 与 `alembic.context as alembic_context`；新增 `_policy_exists(bind, table)` 用 `SELECT 1 FROM pg_policies WHERE schemaname = current_schema() AND tablename = :table AND policyname = :policy` 判定。
  - `upgrade()` 中 `if not alembic_context.is_offline_mode() and _policy_exists(bind, table): continue`。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `src/idca/platform/models.py`、`alembic/versions/0101_tenant_time_indexes.py`、`alembic/versions/0003_rls.py` |
| 接口 API | 否 | 无字段/响应变化 |
| 数据模型/迁移 | 是 | 新增迁移 0101（仅增删索引）；head `0100_index_hygiene` → `0101_tenant_time_indexes`；0003 升级路径改为幂等，不改变全新库的最终策略集合 |
| 配置/环境变量 | 否 | 无 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | RLS 策略内容与谓词不变，仅增加存在性判断 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 0101 为纯索引操作，SQLite 与 PostgreSQL 均支持；`documents`/`reviews` 按 `tenant_id` 单列过滤仍命中复合索引最左前缀，查询计划不变且省掉排序。
- 0003 的改动对未来升级（新库或从未跑过 0003 的库）生效：策略已存在时跳过创建而非报错；已应用过 0003 的库不会重跑该修订，不受影响。
- 回滚：`alembic downgrade 0100_index_hygiene` 恢复单列索引；0003 的代码改动可用 `git checkout` 单独回退，不涉及数据库状态。
- `alembic check` 需与模型同步；只回滚代码不改数据库会报漂移。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 升级 | `.\.venv\Scripts\python.exe -m alembic upgrade head` | 成功，`alembic current` = `0101_tenant_time_indexes (head)` |
| 模型/数据库一致 | `.\.venv\Scripts\python.exe -m alembic check` | `No new upgrade operations detected.` |
| 回滚往返 | `alembic downgrade -1` → `alembic upgrade head` → `alembic check` | 均返回 0，无漂移 |
| 后端回归 | `pytest tests/test_reviews.py tests/test_batch_review.py tests/test_auth.py tests/test_data_manifest.py -q` | **55 passed**（覆盖审查列表分页排序、批量审查、认证与数据清单口径） |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.7、head `0101_tenant_time_indexes`） |

未覆盖：未在 PostgreSQL 上验证 `pg_policies` 存在性分支的实际跳过行为（本机无 PG 环境），该分支通过代码审读与 `alembic_context.is_offline_mode()` 保护确认；未用 `EXPLAIN` 对比复合索引前后的执行计划。

## 6. 回滚方案

1. 数据库：`alembic downgrade 0100_index_hygiene`（恢复 `ix_documents_tenant_id`、`ix_reviews_tenant_id`，删除两个复合索引）。
2. 代码：`git checkout -- src/idca/platform/models.py alembic/versions/0003_rls.py` 并删除 `alembic/versions/0101_tenant_time_indexes.py`。
3. 版本与记录：三处版本号回退到 `0.407.6`，删除本 CR，回退索引行、`STATE.md`、审核报告进度行与计划表对应段落，并 `build_data_manifest.py --generate` 还原数据清单与 README 徽章。
4. 无业务数据回滚步骤。

## 7. 遗留与下一步

- **更正既往记录**：此前 STATE 记录的「`alembic upgrade head --sql` 在 `0060_audit_log_trace_id` 失败」经本批复现为不准确——实际首个失败点是 `0006_semantic`：`op.batch_alter_table("findings")` 在 SQLite 方言的离线模式下需要反射表结构，报 "batch mode with dialect sqlite requires a live database connection"。修法是为相关迁移的 `batch_alter_table` 补 `copy_from` 完整表定义，或让离线脚本改用非 SQLite 目标方言，属独立改造。
- 代码审核余量（本批后）：low 约 18（含 #87 33 字符 revision id 的说明、离线 SQL 脚本等）。
- 下一批建议：离线 SQL 生成（`--sql`）的可执行化，或继续清理审核 low 余项（如 `globals.css` 相关的 medium 项 #43–#49 属于界面连续性改造，需视觉回归）。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **复合索引直接替代单列索引**：`(tenant_id, created_at)` 的最左前缀即 `tenant_id`，保留单列索引只会让写入维护两份索引而无查询收益，因此同一迁移内先建复合再删单列。
2. **先建后删的顺序**：即便迁移中途失败，也不会出现「已删旧索引、新索引未建」的窗口。
3. **0003 只在在线模式做存在性判断**：离线 `--sql` 模式无法执行 `SELECT` 查询系统表；若在离线模式也尝试查询会直接报错，反而破坏 `--sql` 输出。保护条件用 `alembic_context.is_offline_mode()` 显式表达。
4. **不新建修订去「修正」0003**：策略存在性只影响全新库或重跑场景，PAST 修订已被标记应用，新建修订无法回填这一行为；直接让 0003 幂等是最小且正确的修法（审核报告也是此建议）。
5. **未在本批处理 `--sql` 离线失败**：该问题需要为多处 `batch_alter_table` 补 `copy_from` 或切换目标方言，改动面与验证成本明显大于本批两个索引/幂等项，先更正记录再单独排期。
