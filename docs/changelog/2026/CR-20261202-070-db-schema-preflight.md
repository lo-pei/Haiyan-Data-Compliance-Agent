# CR-20261202-070 · 数据库缺表前置校验与默认库迁移

## 元信息

| 字段 | 内容 |
| --- | --- |
| CR 编号 | CR-20261202-070 |
| 项目版本 | v0.44.0 → v0.44.1 |
| 变更类型 | fix |
| 日期 | 2026-12-02 |
| 责任人 | A（后端 / 运维脚本） |
| 关联里程碑 | M1 内测 |
| 关联 CR | CR-20261202-069（全量同步脚本）、CR-20261202-056 / 057（记录默认 `var/idca.db` 空壳库问题） |
| Git commit | 见包含本文件的提交 |

## 1. 背景与动机

按 STATE §6 之外的路径执行运维脚本时漏设 `IDCA_DATABASE_URL`，脚本会落到默认库 `sqlite+aiosqlite:///./var/idca.db`。该文件在首次克隆后并不存在（或只是被 SQLAlchemy 建出的空文件），于是：

- 脚本直接抛 `sqlite3.OperationalError: no such table: datasources`，几十行 traceback 里没有任何「该做什么」的信息；
- `var/` 目录不存在时更早一步就报 `unable to open database file`，与「表缺失」难以区分；
- API 同样在 lifespan 里操作 `users` / `roles`，未迁移的库会让启动以方言相关的原生异常收场。

CR-056 / 057 已记录「默认库是 `create_all` 建的空壳会导致 `upgrade head` 重放 0001 报错」，属于同一类环境问题：库状态与迁移链是否一致，缺失统一的前置校验与提示。

## 2. 变更内容

**2.1 平台层新增库结构前置校验**

[src/idca/platform/db.py](../../../src/idca/platform/db.py)：

- 新增 `SchemaNotReadyError(RuntimeError)`：语义为「连接可用但迁移未执行」；
- 新增 `missing_tables(engine=None)`：用 `inspect().get_table_names()` 与 `Base.metadata.tables` 求差集，返回缺失表名（升序）；
- 新增 `require_schema(engine=None)`：无缺表直接返回，否则抛出带修复指引的中文异常，内容含缺失张数、前 6 张表名、当前连接（密码已隐藏）与「执行 `alembic upgrade head` 或改指已迁移库」两条出路；
- `get_engine()` 首次创建引擎前，对 SQLite 文件库补建父目录（`var/` 首次克隆不存在时不再报 `unable to open database file`）。

**2.2 API 启动前置校验**

[src/idca/api/main.py](../../../src/idca/api/main.py) 的 lifespan 在操作任何表之前调用 `await require_schema()`，库未迁移时启动直接失败并给出上述文案，而不是在 `sync_role_presets()` 里抛原生驱动异常。

**2.3 运维脚本统一拦截**

以下脚本在进入业务查询前调用 `require_schema()`，缺表时向 stderr 输出 `[错误] …` 并以 **退出码 2** 结束（区别于业务失败的 1）：

- [scripts/full_sync_after_matrix.py](../../../scripts/full_sync_after_matrix.py)
- [scripts/purge_audit_logs.py](../../../scripts/purge_audit_logs.py)
- [scripts/purge_reviews.py](../../../scripts/purge_reviews.py)
- [scripts/purge_review_jobs.py](../../../scripts/purge_review_jobs.py)

三个清理脚本把校验放在「保留天数为 0 则跳过」之后，无清理任务时不会因库未迁移而报错。

**2.4 本机默认库归位**

对默认 `var/idca.db` 执行 `alembic upgrade head`，`alembic current` 为 `0020_classification_matrix (head)`；此后不带 `IDCA_DATABASE_URL` 运行脚本不再报缺表。

## 3. 影响范围

| 维度 | 是否影响 | 说明 |
| --- | --- | --- |
| 代码模块 | 是 | platform/db 新增校验；api/main 启动增加一次探测；4 个脚本增加拦截 |
| 接口 API | 是（行为） | 库未迁移时启动失败，`/healthz` 不再可达；路径与响应结构不变 |
| 数据模型/迁移 | 否 | 无迁移，仅执行既有迁移链 |
| 配置/环境变量 | 是（语义澄清） | `IDCA_DATABASE_URL` 指向未迁移库时给出明确提示；新增自动补建 SQLite 父目录 |
| 规则 DSL | 否 | — |
| Prompt | 否 | — |
| 部署清单 | 否 | API 容器原本启动即迁移；新增校验只是把失败提前并说明原因 |
| 权限/安全 | 否 | 报错文案隐藏连接密码 |

## 4. 兼容性与迁移

- 纯新增校验，不改表结构、不引入迁移；已迁移环境行为不变（多一次元数据查询，约毫秒级）。
- 脚本退出码新增 `2`：调度方若只判「非 0 即失败」无需改动；若区分失败类型需补一档「环境未就绪」。
- API 在库未迁移时将启动失败而非带病运行，属预期收紧；回滚后恢复原行为。

## 5. 验证方式与结果

| 验证项 | 结果 |
| --- | --- |
| 静态检查 | `ruff check src tests alembic scripts` 通过 |
| 单元测试 | **201 passed, 6 skipped**（新增 3 项：已迁移库通过、空库列出缺失表并给出指引、CLI 空库退出码 2） |
| CLI 空库 | `IDCA_DATABASE_URL=…/var/_guard_check.db` 输出「[错误] 数据库未初始化：缺少 16 张表（audit_logs、classifications…）」退出码 2 |
| 默认库 | `alembic current` 为 `0020_classification_matrix (head)`；不带环境变量运行 `full_sync_after_matrix.py --dry-run` 输出「没有匹配的数据源。」退出码 0 |
| API 启动 | 指向空库执行 lifespan，抛 `SchemaNotReadyError: 数据库未初始化：缺少 16 张表…当前连接 …` |
| 演示库 | `var/demo.db` 上脚本仍为「没有匹配的数据源。」退出码 0，行为未变 |

## 6. 回滚方案

1. `git revert <本 CR 提交>`：移除校验与脚本拦截，`get_engine()` 恢复为直接建引擎；
2. 无需回滚数据；已迁移的 `var/idca.db` 可保留（回滚不影响其可用性）；
3. 若只想放宽 API 启动限制，删除 lifespan 中的 `require_schema()` 一行即可。

## 7. 关键决策

**D-1 校验而不自动建表/自动迁移**

自动 `create_all` 会造出无 `alembic_version` 的空壳库，正是 CR-056/057 记录的问题来源；自动跑迁移则把 DDL 权限与并发迁移锁引入运行时。选择「探测 + 明确指引」，把修复动作留给部署侧。

**D-2 退出码 2 表「环境未就绪」**

现网调度通常已区分 0/非 0；新增 2 让运维能一眼分辨「配置或迁移没做」与「业务执行失败（1）」，且不破坏既有判定。

**D-3 报错带当前连接与两条出路**

缺表根因多是 DSN 指错库；只写「表不存在」仍要人二次排查，因此把实际 DSN（隐藏密码）与 `alembic upgrade head` 一并输出。

**D-4 SQLite 父目录兜底放在 `get_engine()`**

目录缺失是首次克隆最常见的形态，放在建引擎处一次解决，脚本、API、测试共用同一路径。

## 8. 已知限制

- 只比对「表是否存在」，不校验列是否齐全、`alembic_version` 是否落后：迁移执行到一半中断时仍会通过校验。
- 未比对模型与库的列差异（那是 `alembic check` 的职责），校验不替代迁移漂移检查。
- PostgreSQL 连接权限不足、角色无权读 `information_schema` 时仍会抛驱动原生异常，不包装成本项目文案。
- 校验在校验时刻与首次查询之间仍有窗口，库被并发删除表时依旧会失败。
- API 遇到缺表直接启动失败，没有「降级启动 + `/healthz` 报 degraded」的形态。
- 各脚本的 `try/except` 为各自维护，新增脚本需自行接入；未抽公共 CLI 运行器。

## 9. 下一步

1. 同步历史（计数、耗时、错误）与失败告警（STATE §8 第 2 项）。
2. 历史样例一次性脱敏脚本。
3. 语义通道真实模型评测（STATE §8 第 1 项）。
