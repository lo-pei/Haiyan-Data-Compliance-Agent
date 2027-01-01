# CR-20261231-011 · 离线迁移脚本（`alembic upgrade head --sql`）可在 PostgreSQL 目标下生成

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261231-011 |
| 项目版本 | v0.407.7 → v0.407.8 |
| 变更类型 | fix（离线迁移脚本生成；对应审核报告遗留问题与 CR-20261231-010 更正后的记录） |
| 日期 | 2026-12-31 |
| 责任人 | A（后端与数据模型维护） |
| 关联 CR | CR-20261227-003（`--sql` 版本列宽度）、CR-20261231-010（更正失败点诊断），审核报告 §5 迁移相关遗留 |
| Git commit | 见包含此文件的提交 |

## 1. 背景与目标

`alembic upgrade head --sql` 长期不可用，此前记录为「在 `0060_audit_log_trace_id` 失败」；CR-20261231-010 复现后更正为「SQLite 目标在 `0006_semantic` 的 batch 反射处失败」。本批继续定位出**两个不同的失败点**并分别处置：

| 目标方言 | 首个失败点 | 原因 | 处置 |
| --- | --- | --- | --- |
| SQLite（默认开发库） | `0006_semantic` | `batch_alter_table("findings")` 在 SQLite 方言下需要在线反射表结构，无连接时 Alembic 直接报错 | `env.py` 离线模式下对 sqlite URL 抛可执行提示（改用 PostgreSQL URL），不再抛出 Alembic 内部反射错误 |
| PostgreSQL（生产目标） | `0060_audit_log_trace_id` | 回填函数 `_backfill_trace_ids()` 用 `bind.execute(...).fetchall()` 读存量行，离线模式返回 `None` | 离线模式跳过数据回填并输出 SQL 注释；在线模式行为不变 |
| PostgreSQL | `0092_data_integrity` | 唯一约束前先用 `SELECT` 预检 `segments` 重复 `(document_id, index)`，离线无连接 | 离线模式跳过预检，改为直接输出 `ALTER TABLE ... ADD CONSTRAINT`，由脚本执行时的唯一冲突兜底；同文件里可离线执行的 `UPDATE` 回填保留在脚本中 |

**范围边界**：修改 `alembic/env.py` 的离线分支、`alembic/versions/0060_audit_log_trace_id.py` 与 `alembic/versions/0092_data_integrity.py` 的离线分支；不改在线迁移行为，不改表结构、模型、接口与测试数据。

## 2. 实现

- `alembic/env.py` → `run_migrations_offline()`：
  - 取 `_database_url()`；若以 `sqlite` 开头直接 `raise RuntimeError`，消息中给出 `IDCA_DATABASE_URL=postgresql+asyncpg://<user>:<pass>@<host>:5432/<db>` 的可复制示例。
  - 其余逻辑（`context.configure(url=...)` + `literal_binds` + `dialect_opts`）不变。
- `alembic/versions/0060_audit_log_trace_id.py`：引入 `alembic.context as alembic_context`；建完 `ix_audit_logs_trace_id` 后，`if alembic_context.is_offline_mode():` 输出一行 SQL 注释（提示迁移后按需回填 `detail.trace_id`）并 `return`，不调用 `_backfill_trace_ids()`。
- `alembic/versions/0092_data_integrity.py`：引入 `alembic.context as alembic_context`；把重复预检包进 `if not alembic_context.is_offline_mode():`（`segments` 的 `sa.table` 定义与 `raise RuntimeError` 一并移入），离线模式直接继续到 `batch.create_unique_constraint` 与 `alter_column`。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `alembic/env.py`、`alembic/versions/0060_audit_log_trace_id.py`、`alembic/versions/0092_data_integrity.py` |
| 接口 API | 否 | 无 |
| 数据模型/迁移 | 否 | 无新修订，head 仍 `0101_tenant_time_indexes`；仅离线分支逻辑 |
| 配置/环境变量 | 否 | 离线生成需显式提供 PostgreSQL 的 `IDCA_DATABASE_URL`（已有变量，无新增） |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 无 |
| 权限/安全 | 否 | 无 |
| 审计 | 否 | 无 |

## 4. 兼容性与迁移

- 在线迁移（SQLite/PG）行为完全不变：`0060` 与 `0092` 的跳过分支只在 `context.is_offline_mode()` 为真时生效。
- PostgreSQL 目标离线脚本：现在可完整生成到 `0101`（实测 1463 行），其中包含 `CREATE POLICY`、`ADD CONSTRAINT`、索引增删与 `UPDATE` 回填；两处无法离线执行的数据步骤以注释/省略呈现，需在应用脚本后人工确认。
- SQLite 目标离线脚本：从「Alembic 内部反射异常」变为一条明确的中文提示，指向 PostgreSQL URL 用法；SQLite 本就无法生成可重放脚本（batch 需反射）。
- 回滚：本 CR 无数据库状态变更，`git checkout` 三个文件即可。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| PostgreSQL 离线生成 | `IDCA_DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/idca` + `alembic upgrade head --sql` | **exit 0**，输出 1463 行，末尾为 `0101_tenant_time_indexes` 的索引变更与 `COMMIT` |
| 离线内容抽查 | 同上输出中检索关键语句 | 含 `CREATE POLICY tenant_isolation_documents/segments`、`-- audit_logs.trace_id 回填跳过…`、`ADD CONSTRAINT uq_segments_document_index UNIQUE (document_id, index)` |
| SQLite 离线提示 | 默认 SQLite URL + `alembic upgrade head --sql` | exit 1，仅输出一条中文 `RuntimeError`，要求改用 PostgreSQL URL |
| 在线迁移不受影响 | `alembic upgrade head`（SQLite） | 成功，`alembic current` = `0101_tenant_time_indexes (head)` |
| 模型/数据库一致 | `alembic check` | `No new upgrade operations detected.` |
| 后端回归 | `pytest tests/test_data_manifest.py tests/test_audit_query.py tests/test_audit_events.py -q` | **31 passed** |
| 变更日志 / 数据清单 | `scripts/check_changelog.py --mode all`、`scripts/build_data_manifest.py --generate/--check` | 变更日志校验通过；28/28 通过（版本 0.407.8、head `0101_tenant_time_indexes`） |

未覆盖：未把生成的 PostgreSQL 脚本在真实 PG 实例上执行验证（本机无 PG 环境）；未验证 `--sql` 输出在 psql 中逐句执行的幂等性。

## 6. 回滚方案

1. 代码：`git checkout -- alembic/env.py alembic/versions/0060_audit_log_trace_id.py alembic/versions/0092_data_integrity.py`。
2. 版本与记录：三处版本号回退到 `0.407.7`，删除本 CR，回退索引行、`STATE.md` 迁移行与审核报告进度行、计划表对应段落，并 `build_data_manifest.py --generate`。
3. 无数据库回滚步骤（无 schema 变更）。

## 7. 遗留与下一步

- PostgreSQL 离线脚本中仍有两处需人工介入：`audit_logs.trace_id` 回填（脚本内以注释标注）与 `segments` 重复预检（改为脚本执行时由唯一约束报错）。若要脚本完全自足，可把回填改写成纯 SQL（如 `UPDATE audit_logs SET trace_id = detail->>'trace_id'` 的 PostgreSQL 变体 + 长度截断），需单独设计方言分支。
- 代码审核余量（本批后）：medium 约 22 / low 约 18。
- 下一批建议：`globals.css` 界面连续性/可访问性 medium 项（#43–#49），或审核 low 余项清理。
- P1-B 仍余：站外通知投递（需产品确认渠道/收件人/隐私边界）、大租户限流、Action 按负责人限制。
- P1-A 仍余：任务状态/验收受控联动、整单确认更正/撤回、10 对脱敏试点与双复核（需产品确认 §7 Q1–Q3）。
- 真实 PostgreSQL 与 RLS 完整启用仍待环境。

## 8. 决策记录

1. **SQLite 离线模式直接给出可执行提示，而不是继续抛 Alembic 内部错误**：SQLite 的 batch 模式必须反射表结构，无连接时根本无法生成可重放脚本；继续深入只会得到与业务无关的堆栈。
2. **数据回填在离线脚本中以注释跳过，而不是硬失败**：DDL 是离线脚本的主要目的（DBA 审阅/受控执行），历史行 `trace_id` 缺失只影响历史检索精度，不应阻塞整份脚本生成。
3. **`0092` 的重复预检改为「脚本执行时兜底」**：唯一约束本身就是最终防线；离线脚本无法预检，失败会在 `ADD CONSTRAINT` 处显式暴露，语义等价。
4. **保留 `0092` 中可离线执行的 `UPDATE` 回填**：该语句是纯 SQL，写进脚本能让生产执行时一并修复历史 `document_filename` 空值，无需人工补跑。
5. **未新增修订号**：本次只改离线分支行为，不改变任何已应用迁移在在线模式下的效果，因此不需要新 revision，head 保持 `0101`。
