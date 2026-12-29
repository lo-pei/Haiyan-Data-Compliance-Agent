# CR-20261227-003 · 迁移完整性：回填文档名、segments 唯一约束、去掉租户默认、离线版本表

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261227-003 |
| 项目版本 | v0.368.3 → v0.368.4 |
| 变更类型 | fix |
| 日期 | 2026-12-27 |
| 责任人 | A（代码质量） |
| 关联里程碑 | 阶段三「工程与交付」 |
| 关联 CR | CR-20261227-001（审核报告 medium 迁移簇）、CR-20261227-002（上一批 high） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

审核报告 medium 中迁移相关 5 条已读码确认：

1. `0005` 给 `reviews.document_filename` 加了 `NOT NULL + server_default=""`，历史行一直是空串，审查列表 / 报告上的文档名缺失；
2. `0001` 的 `segments` 缺 `(document_id, index)` 唯一约束，证据回跳可能错位；
3. `0012` 的 `review_jobs.tenant_id` 带 `server_default=""`，会掩盖漏传租户的插入；
4. `0021` 直接用 `op.add_column`，与其它迁移统一的 `batch_alter_table` 写法不一致（SQLite 上依赖隐式行为）；
5. `alembic/env.py` 的 `_ensure_version_table` 只在联机模式执行，`alembic upgrade --sql` 仍生成 `VARCHAR(32)` 版本列，33 字符 revision（`0026_classification_rule_versions`）在 PostgreSQL 上执行离线脚本会溢出。

另有验证时暴露的测试环境问题：本机 `.env` 开启 LLM 语义通道后，`tests/test_reviews.py` 的 `semantic_status == "disabled"` 断言会假失败，测试结果依赖开发者本机配置。

## 2. 变更内容

- 新增迁移 [0092_data_integrity.py](../../../alembic/versions/0092_data_integrity.py)（`down_revision = 0091_ui_background`）：
  - 用相关子查询从 `documents.filename` 回填 `reviews.document_filename` 为空串的行（找不到文档时保持空串）；
  - 先查 `segments` 的 `(document_id, index)` 重复并给出可读清单（用 SQLAlchemy Core 构造，避开 `index` 保留字的方言引号差异），再 `batch.create_unique_constraint("uq_segments_document_index")`；
  - `batch.alter_column("review_jobs.tenant_id", server_default=None)` 去掉库级默认；
  - `downgrade` 对称恢复租户默认并删除唯一约束（不回滚已更正的文档名）。
- [models.py](../../../src/idca/platform/models.py)：`Segment` 补 `UniqueConstraint("document_id", "index", name="uq_segments_document_index")`，保证 `alembic check` 与数据库一致。
- [0021_sync_history.py](../../../alembic/versions/0021_sync_history.py)：`datasources.consecutive_failures` 的增删列改用 `batch_alter_table`，与其它迁移一致（生成的 DDL 等价，revision 不变）。
- [env.py](../../../alembic/env.py)：覆盖 Alembic 1.14 起公开的 `version_table_impl` 钩子，把版本列统一加宽到 `VARCHAR(255)`。联机模式与既有 `_ensure_version_table` 一致，离线 `--sql` 也生成加宽后的 `CREATE TABLE alembic_version`。
- [conftest.py](../../../tests/conftest.py)：固定 `IDCA_LLM_ENABLED=false`，让测试与开发者本机 `.env` 解耦；需要语义的用例仍自行 monkeypatch。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | `platform/models.py`、`tests/conftest.py`、`alembic/env.py`、`0021`、新增 `0092` |
| 接口 API | 否 | 未改接口；仅数据回填与约束 |
| 数据模型/迁移 | 是 | 新迁移 0092：回填 + 唯一约束 + 去默认；模型同步唯一约束 |
| 配置/环境变量 | 否 | 无新增配置；测试环境变量在 conftest 内固定 |
| 规则 DSL / Prompt | 否 | 无 |
| 部署清单 | 否 | 容器启动自动 `alembic upgrade head`，无需改编排 |
| 权限/安全 | 否 | 无权限码、认证或 RLS 变更 |
| 审计 | 否 | 无新增审计事件 |

## 4. 兼容性与迁移

- **不修改已应用迁移的 revision**：存量库升级只执行 0092；`0005`/`0001`/`0012` 的历史文件保持原样，避免已应用库出现「同一 revision 两种 DDL」。
- **重复条款会阻断升级**：若某库 `segments` 已存在重复 `(document_id, index)`，0092 会抛出 `RuntimeError` 并列出前 5 条（`document_id#index×次数`），需先人工清理；本机 `var/idca.db` 实测无重复。
- **去掉 `review_jobs.tenant_id` 默认**：应用代码一直显式传 `tenant_id`；若存在绕过应用直接依赖库默认写队列的外部脚本，会改为报 NOT NULL 错误（这是期望行为）。
- **离线 `--sql`**：版本列已加宽；但 `0060_audit_log_trace_id` 等数据迁移在离线模式下会因无法查询而失败（既有问题，见 §7），生成的脚本只到该迁移之前。
- 回填只改 `document_filename` 为空串的行，已有值不动；降级不回滚该数据更正。

## 5. 验证方式与结果

| 验证项 | 命令 / 场景 | 结果 |
| --- | --- | --- |
| 全新库升级 | 临时 SQLite：`alembic upgrade head` | 到 `0092_data_integrity (head)` |
| 无漂移 | 同上库 `alembic check` | `No new upgrade operations detected.` |
| 降级往返 | `alembic downgrade 0091_ui_background` → `upgrade head` | 往返成功 |
| 回填 | 0091 建文档 + 空 `document_filename` 审查，升级后查询 | `隐私政策.docx` |
| 唯一约束 | 升级后读 `sqlite_master` 的 segments DDL | 含 `CONSTRAINT uq_segments_document_index UNIQUE (document_id, "index")` |
| 重复守卫 | 0091 插入两条同 `(document_id, index)` 后升级 | 报 `segments 存在重复的 (document_id, index)：doc-dup#0×2` |
| 租户默认 | 升级后 `pragma table_info(review_jobs)` 与省略 `tenant_id` 的插入 | 默认值为 `None`；插入被 `NOT NULL constraint failed` 拒绝 |
| 离线版本列 | `IDCA_DATABASE_URL=postgresql+asyncpg://… alembic upgrade head --sql` | `CREATE TABLE alembic_version (version_num VARCHAR(255) …)` |
| 静态检查 | `ruff check alembic/env.py alembic/versions/0021_sync_history.py alembic/versions/0092_data_integrity.py src/idca/platform/models.py` | 通过 |
| 相关用例 | `pytest tests/test_documents.py tests/test_reviews.py -q` | 24 passed（修复前因本机 `.env` 开 LLM，1 项 `semantic_status` 假失败） |
| 全量用例 | `pytest -q` | 981 passed, 6 skipped（7m15s） |

## 6. 回滚方案

1. 数据库：`alembic downgrade 0091_ui_background`（恢复 `review_jobs.tenant_id` 默认、删除 `uq_segments_document_index`）；如需撤销文档名回填，按需 `UPDATE reviews SET document_filename='' WHERE …`（无自动回滚）。
2. 代码：`git checkout -- src/idca/platform/models.py alembic/env.py alembic/versions/0021_sync_history.py tests/conftest.py`，删除 `alembic/versions/0092_data_integrity.py`。
3. 版本与记录：三处版本号回退到 `0.368.3`，删除本 CR，回退 `docs/changelog/README.md` 索引行与 `STATE.md` 对应段落。

## 7. 遗留与下一步

- **RLS 覆盖面**（审核 medium）：`reviews/findings/evidences` 等含原文摘录的表仍只有应用层租户过滤；与 CR-20261227-002 的「事务级租户上下文」一起做，否则切非超级用户会读不到数据。
- **离线迁移**：`0060_audit_log_trace_id` 等数据迁移在 `--sql` 模式下会因 `bind.execute(...).fetchall()` 返回 `None` 而中断；如需完整离线脚本，需逐个把这些迁移改为 `context.is_offline_mode()` 时跳过数据步骤并输出提示。
- 审核余下 medium / low 按报告 §5 继续分批：前端对比度与 880–980px 断点、PowerShell 启动器与分支保护脚本、E2E 清理与按域 Cookie、内置 skill CLI（curl `--`、超时、缓存竞态）。
- 全量 pytest：`981 passed, 6 skipped`（7m15s；6 项 skip 为 RLS/PG/MySQL 需外部数据库用例）；文档/审查定向用例 24 passed。

## 8. 决策记录

1. **新增 0092 而不是改历史迁移**：`0001/0005/0012` 可能已在其它库应用，改历史文件只影响新库且会造成「同 revision 不同 DDL」；0092 同时覆盖存量数据与新建库。
2. **重复数据硬失败**：不自动删条款、不静默跳过约束；迁移直接列出重复清单，避免在证据回跳数据上做不可逆操作。
3. **覆盖 `version_table_impl` 钩子**：Alembic 未提供版本列长度配置项，钩子是官方公开扩展点；只改列类型，不改变迁移执行逻辑。
4. **0021 仅统一写法**：`batch_alter_table` 在该场景生成的 DDL 与 `add_column` 等价，不改 revision，避免历史断点。
5. **conftest 固定语义通道关闭**：测试断言依赖「默认关闭」，固定环境变量比让每个用例自带 monkeypatch 更可靠，也与 CI 一致。
